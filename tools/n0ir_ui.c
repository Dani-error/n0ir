/* n0ir_ui: launchd runs this as the backboardd job. It proves the A8 GPU can draw, sets the drawing
 * mode, then becomes backboardd (exec keeps the pid, so the job's ports still work).
 * Software drawing is used when the GL stack is missing, its test fails or takes over 20 s, backboardd
 * keeps crashing (see keeps_crashing), or ui_software exists in the logs folder.
 * A program and not a script, because stock iOS 6 has no shell.
 * Build: tools/build_ios6_helpers.sh.  SPDX-License-Identifier: GPL-2.0-or-later */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static const char *logs;
static const char *in_logs(const char *name) {
    static char p[4][300];
    static int i;
    char *s = p[i = (i + 1) & 3];
    snprintf(s, 300, "%s/%s", logs, name);
    return s;
}
static const char *setting(const char *name, const char *otherwise) {
    const char *v = getenv(name);
    return v ? v : otherwise;
}
static void say(const char *s) { write(1, s, strlen(s)); }

static int read_file(const char *path, char *buf, int size) {
    int fd = open(path, O_RDONLY), n = 0, r;
    if (fd >= 0) {
        while (n < size - 1 && (r = (int)read(fd, buf + n, (size_t)(size - 1 - n))) > 0) n += r;
        close(fd);
    }
    buf[n] = 0;
    return n;
}
static long digits(const char **p) {                /* -1: not a number */
    long v = 0;
    const char *s = *p;
    while (*s >= '0' && *s <= '9') v = v * 10 + *s++ - '0';
    int ok = s != *p;
    *p = s;
    return ok ? v : -1;
}
/* Whether the interface keeps crashing. Resprings are quick starts, too, so a start counts as a crash only when iOS
 * wrote a crash report for backboardd since the start before. In case no reports get written, 10 starts within 30 s of
 * each other are enough as well. (Do not ask launchd how the last run ended: launch_msg takes the connection that
 * backboardd needs to start apps.) */
static int keeps_crashing(char *why, size_t size) {
    char b[64];
    struct stat st;
    long now = (long)time(NULL), crashes = 0, starts = 1;
    read_file(in_logs("ui_starts"), b, sizeof b);
    const char *p = b;
    long last = digits(&p), c = *p == ' ' ? (p++, digits(&p)) : -1, s = *p == ' ' ? (p++, digits(&p)) : -1;
    if (last >= 0 && c >= 0 && s >= 0 && now >= last) {
        if (now - last < 30) starts = s + 1;
        if (now - last < 60) crashes = c;           /* a respring in between does not count and does not reset */
        if (now - last < 60 && !stat(in_logs("CrashReporter/LatestCrash-backboardd.plist"), &st) && st.st_mtime >= last) crashes++;
    }
    int fd = open(in_logs("ui_starts"), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) {
        int k = snprintf(b, sizeof b, "%ld %ld %ld\n", now, crashes, starts);
        write(fd, b, (size_t)k);
        close(fd);
    }
    if (crashes >= 3) snprintf(why, size, "crashed %ld times in a row", crashes);
    else if (starts >= 10) snprintf(why, size, "started %ld times in a row", starts);
    return crashes >= 3 || starts >= 10;
}
/* Run the GL test until its shader step reads back the right pixel; the compiler may still be starting. */
static int gpu_works(const char *test) {
    static char out[8192];
    time_t end = time(NULL) + 20;
    while (time(NULL) < end) {
        pid_t pid = fork();
        if (!pid) {
            int fd = open(in_logs("ui_gltest"), O_WRONLY | O_CREAT | O_TRUNC, 0644);
            dup2(fd, 1);
            dup2(fd, 2);
            char *argv[] = {(char *)test, "6", NULL};
            execv(test, argv);
            _exit(127);
        }
        int status = 0;
        while (pid > 0 && !waitpid(pid, &status, WNOHANG)) {
            if (time(NULL) >= end) { kill(pid, SIGKILL); waitpid(pid, &status, 0); break; }
            usleep(200000);
        }
        read_file(in_logs("ui_gltest"), out, sizeof out);
        if (strstr(out, "\n  ff8000ff")) return 1;
        sleep(1);
    }
    return 0;
}

int main(int argc, char **argv) {
    (void)argc;
    const char *test = setting("N0IR_GLTEST", "/usr/libexec/n0ir_gltest"), *bb = setting("N0IR_BACKBOARDD", "/usr/libexec/backboardd");
    char why[64] = "";
    logs = setting("N0IR_LOGS", "/var/mobile/Library/Logs");
    mkdir(logs, 0755);                              /* a fresh system does not have it */
    int fd = open(in_logs("bb.log"), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) { dup2(fd, 1); dup2(fd, 2); if (fd > 2) close(fd); }
    int crashing = keeps_crashing(why, sizeof why);
    if (!access(in_logs("ui_software"), F_OK)) snprintf(why, sizeof why, "ui_software is set");
    else if (crashing) ;                            /* why is set */
    else if (access(test, X_OK) || access("/usr/lib/n0irgl/OpenGLES.framework/OpenGLES", F_OK)) snprintf(why, sizeof why, "no GL stack");
    else if (!gpu_works(test)) snprintf(why, sizeof why, "GPU test failed");
    if (!why[0]) {
        say("n0ir_ui: GPU drawing\n");
        setenv("CA_NO_ACCEL", "0", 1);
        setenv("CA_ENABLE_OGL", "1", 1);
        setenv("CA_ENABLE_TILING", "0", 1);
        setenv("CA_DISABLE_DETACHED", "1", 1);
        setenv("DYLD_FRAMEWORK_PATH", "/usr/lib/n0irgl", 1);
    } else {
        char line[120];
        snprintf(line, sizeof line, "n0ir_ui: software drawing (%s)\n", why);
        say(line);
        setenv("CA_NO_ACCEL", "1", 1);
        setenv("CA_ENABLE_OGL", "0", 1);
    }
    /* `n0ir ios6 debug` creates ui_trace: log every frame handed to the display. A missing library would stop backboardd. */
    if (!access(in_logs("ui_trace"), F_OK) && !access("/usr/lib/n0ir_frametrace.dylib", F_OK))
        setenv("DYLD_INSERT_LIBRARIES", "/usr/lib/n0ir_frametrace.dylib", 1);
    argv[0] = (char *)bb;
    execv(bb, argv);
    say("n0ir_ui: cannot start backboardd\n");
    return 1;
}
