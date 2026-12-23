// n0ir_run - chroot into a staged iOS 6 root and exec an armv7 binary as a
// child, catching its first fatal Mach exception and reporting the faulting
// userland PC + fault address. Diagnostic for stage-4 bring-up: run an iOS 6
// userland binary as a NON-pid-1 process so a crash is an ordinary exception,
// not a kernel panic, and we can read exactly where it died.
//
// An armv7 iOS 6 binary faults in dyld immediately after exec, before a parent
// can install a task exception port (exec resets task-level ports, and Darwin
// gives no post-exec ptrace stop to seize on). So we install a HOST-level
// exception port before fork: host ports are not reset by exec and catch faults
// the target's (default/absent) task port doesn't, so the child's crash lands
// on our receive port with the fault address (code[1]). On a quiet ramdisk the
// child is the only faulting process. A task_for_pid loop feeds the same port
// as a second chance if the host port is denied.
//
// Build (arm64, ad-hoc signed, libSystem only):
//   xcrun -sdk iphoneos clang -arch arm64 -mios-version-min=8.0 \
//     -Os -Wl,-no_adhoc_codesign -o n0ir_run tools/n0ir_run.c
//   codesign -f -s - n0ir_run     (or: ldid -S n0ir_run)
//
// Usage (on the ramdisk, as root):  n0ir_run <newroot> <prog> [args...]
//
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <signal.h>
#include <sys/wait.h>
#include <mach/mach.h>
#include <mach/exception_types.h>
#include <mach/mach_traps.h>
#include <mach/mach_host.h>
#include <mach/arm/thread_status.h>

// <mach/mach_vm.h> is blocked in the iOS SDK; these are in libSystem.
typedef uint64_t mach_vm_address_t;
typedef uint64_t mach_vm_size_t;
extern kern_return_t mach_vm_region(vm_map_t, mach_vm_address_t *, mach_vm_size_t *,
                                    vm_region_flavor_t, vm_region_info_t,
                                    mach_msg_type_number_t *, mach_port_t *);
extern kern_return_t mach_vm_read_overwrite(vm_map_t, mach_vm_address_t, mach_vm_size_t,
                                            mach_vm_address_t, mach_vm_size_t *);

#pragma pack(4)
typedef struct {
    mach_msg_header_t          Head;
    mach_msg_body_t            msgh_body;
    mach_msg_port_descriptor_t thread;
    mach_msg_port_descriptor_t task;
    NDR_record_t               NDR;
    exception_type_t           exception;
    mach_msg_type_number_t     codeCnt;
    int64_t                    code[2];
    char                       pad[64];
} exc_msg_t;
#pragma pack()

static const exception_mask_t MASK =
    EXC_MASK_BAD_ACCESS | EXC_MASK_BAD_INSTRUCTION | EXC_MASK_BREAKPOINT;

static void report(exc_msg_t *msg) {
    const char *kind =
        msg->exception == EXC_BAD_ACCESS      ? "EXC_BAD_ACCESS" :
        msg->exception == EXC_BAD_INSTRUCTION ? "EXC_BAD_INSTRUCTION" :
        msg->exception == EXC_BREAKPOINT      ? "EXC_BREAKPOINT" : "EXC_?";
    printf("EXCEPTION: %s (%d)  code0=0x%llx  faultaddr=0x%llx\n",
           kind, msg->exception, (unsigned long long)msg->code[0],
           (unsigned long long)msg->code[1]);
    arm_thread_state_t ts; mach_msg_type_number_t cnt = ARM_THREAD_STATE_COUNT;
    if (thread_get_state(msg->thread.name, ARM_THREAD_STATE, (thread_state_t)&ts, &cnt) == KERN_SUCCESS) {
        printf("THREAD: pc=0x%08x lr=0x%08x sp=0x%08x cpsr=0x%08x\n", ts.__pc, ts.__lr, ts.__sp, ts.__cpsr);
        printf("REGS: r0=0x%08x r1=0x%08x r2=0x%08x r3=0x%08x r7=0x%08x r9=0x%08x r12=0x%08x\n",
               ts.__r[0], ts.__r[1], ts.__r[2], ts.__r[3], ts.__r[7], ts.__r[9], ts.__r[12]);
    } else {
        printf("THREAD: (thread_get_state failed)\n");
    }
    // If we trapped at the injected trap after syscall-438 (pc = 0x2fe05522 + slide),
    // read dyld's errno global (unslid 0x2fe4a6fc) to recover the kernel error code.
    mach_port_t task = msg->task.name;
    {
        uint32_t pc = ts.__pc;
        long slide = (long)pc - 0x2fe05522L;   // dyld unslid syscall-ret VA
        mach_vm_address_t errno_addr = 0x2fe4a6fcULL + slide;
        uint32_t ev = 0; mach_vm_size_t got = 0;
        kern_return_t k = mach_vm_read_overwrite(task, errno_addr, 4,
                                                 (mach_vm_address_t)(uintptr_t)&ev, &got);
        if (k == KERN_SUCCESS)
            printf("SYSCALL438: slide=0x%lx dyld_errno@0x%llx = %u (0x%x)\n",
                   slide, (unsigned long long)errno_addr, ev, ev);
        else
            printf("SYSCALL438: errno read failed kr=0x%x (slide=0x%lx)\n", k, slide);
        // Recover the 438 args stored at [sp],[sp+4],[sp+8] = slide,slide_start,slide_size
        uint32_t stk[6]; mach_vm_size_t sg = 0;
        if (mach_vm_read_overwrite(task, ts.__sp, 24,
                                   (mach_vm_address_t)(uintptr_t)stk, &sg) == KERN_SUCCESS) {
            printf("438 ARGS: fd=r5=0x%x count=r6=0x%x mappings=r4=0x%x | slide=[sp]=0x%x slide_start=[sp+4]=0x%x slide_size=[sp+8]=0x%x\n",
                   ts.__r[5], ts.__r[6], ts.__r[4], stk[0], stk[1], stk[2]);
            // Dump the mapping array (count * 32 bytes): addr(8) size(8) foff(8) maxp(4) initp(4)
            uint32_t n = ts.__r[6]; if (n > 8) n = 8;
            uint32_t mp[8*8]; mach_vm_size_t mg = 0;
            if (mach_vm_read_overwrite(task, ts.__r[4], n*32,
                                       (mach_vm_address_t)(uintptr_t)mp, &mg) == KERN_SUCCESS) {
                for (uint32_t j = 0; j < n; j++) {
                    uint32_t *m = mp + j*8;
                    printf("  map[%u] addr=0x%x_%08x size=0x%x_%08x foff=0x%x_%08x maxp=%u initp=%u\n",
                           j, m[1],m[0], m[3],m[2], m[5],m[4], m[6], m[7]);
                }
            }
        }
    }

    for (mach_vm_address_t probe = 0x30000000ULL, i = 0; i < 1; i++, probe = 0x30000000ULL) {
        char buf[16]; mach_vm_size_t got = 0;
        kern_return_t k = mach_vm_read_overwrite(task, probe, 16,
                                                 (mach_vm_address_t)(uintptr_t)buf, &got);
        if (k == KERN_SUCCESS) {
            printf("CACHE@0x30000000: ");
            for (int j = 0; j < 16; j++) printf("%c", (buf[j]>=32&&buf[j]<127)?buf[j]:'.');
            printf("  (mapped)\n");
        } else {
            printf("CACHE@0x30000000: NOT MAPPED (mach_vm_read kr=0x%x)\n", k);
        }
    }

    mach_vm_address_t a = 0x1000ULL;
    int nreg = 0;
    printf("VMMAP (full):\n");
    while (a < 0xFFFFFFFFULL && nreg++ < 80) {
        mach_vm_size_t sz = 0;
        vm_region_basic_info_data_64_t info;
        mach_msg_type_number_t c = VM_REGION_BASIC_INFO_COUNT_64;
        mach_port_t obj = MACH_PORT_NULL;
        if (mach_vm_region(task, &a, &sz, VM_REGION_BASIC_INFO_64,
                           (vm_region_info_t)&info, &c, &obj) != KERN_SUCCESS) break;
        printf("  %08llx-%08llx  prot=%d/%d\n",
               (unsigned long long)a, (unsigned long long)(a + sz),
               info.protection, info.max_protection);
        a += sz;
    }
}

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: %s <newroot> <prog> [args...]\n", argv[0]); return 64; }
    const char *newroot = argv[1];
    const char *prog = argv[2];

    mach_port_t exc_port = MACH_PORT_NULL;
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &exc_port);
    mach_port_insert_right(mach_task_self(), exc_port, exc_port, MACH_MSG_TYPE_MAKE_SEND);

    // Host-level exception port (survives the child's exec).
    mach_port_t hp = MACH_PORT_NULL;
    kern_return_t khp = host_get_host_priv_port(mach_host_self(), &hp);
    if (khp == KERN_SUCCESS) {
        kern_return_t ks = host_set_exception_ports(hp, MASK, exc_port,
            EXCEPTION_DEFAULT | MACH_EXCEPTION_CODES, ARM_THREAD_STATE);
        printf("host_set_exception_ports kr=0x%x\n", ks);
    } else {
        printf("host_get_host_priv_port kr=0x%x (no host-level catch)\n", khp);
    }

    pid_t pid = fork();
    if (pid < 0) { fprintf(stderr, "fork: %s\n", strerror(errno)); return 70; }
    if (pid == 0) {
        if (chroot(newroot) != 0) { fprintf(stderr, "chroot(%s): %s\n", newroot, strerror(errno)); _exit(90); }
        if (chdir("/") != 0)     { fprintf(stderr, "chdir(/): %s\n", strerror(errno)); _exit(91); }
        execv(prog, &argv[2]);
        fprintf(stderr, "execv(%s): %s\n", prog, strerror(errno));
        _exit(92);
    }

    // Second chance: race to install a task exception port on the child.
    for (int i = 0; i < 200; i++) {
        mach_port_t ctask = MACH_PORT_NULL;
        if (task_for_pid(mach_task_self(), pid, &ctask) == KERN_SUCCESS) {
            task_set_exception_ports(ctask, MASK, exc_port,
                EXCEPTION_DEFAULT | MACH_EXCEPTION_CODES, ARM_THREAD_STATE);
            break;
        }
    }

    exc_msg_t msg; memset(&msg, 0, sizeof msg);
    kern_return_t kr = mach_msg(&msg.Head, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0,
                                sizeof msg, exc_port, 10000, MACH_PORT_NULL);
    if (kr == KERN_SUCCESS && msg.Head.msgh_id != 0) {
        report(&msg);
        kill(pid, SIGKILL);
        int st; waitpid(pid, &st, 0);
        return 0;
    }

    printf("no exception caught (mach_msg kr=0x%x); waiting for signal\n", kr);
    int st = 0;
    waitpid(pid, &st, 0);
    if (WIFSIGNALED(st)) printf("RESULT: killed by signal %d\n", WTERMSIG(st));
    else if (WIFEXITED(st)) printf("RESULT: exited code=%d\n", WEXITSTATUS(st));
    return 0;
}
