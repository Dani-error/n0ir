/* See darwin.h. SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef N0IR_MACH_H
#define N0IR_MACH_H
#include "../darwin.h"
typedef int kern_return_t, integer_t;
typedef unsigned natural_t, mach_port_t, mach_port_name_t, mach_port_right_t, mach_msg_type_number_t, task_flavor_t,
    mach_msg_bits_t, mach_msg_size_t;
typedef mach_port_t task_t, task_name_t, ipc_space_t;
typedef int mach_port_delta_t, mach_msg_id_t, mach_msg_option_t, mach_msg_return_t;
typedef unsigned mach_msg_timeout_t, mach_msg_type_name_t;
typedef integer_t *task_info_t;

typedef struct {
    mach_msg_bits_t msgh_bits;
    mach_msg_size_t msgh_size;
    mach_port_t msgh_remote_port, msgh_local_port, msgh_voucher_port;
    mach_msg_id_t msgh_id;
} mach_msg_header_t;

#define KERN_SUCCESS                  0
#define MACH_PORT_NULL                0
#define MACH_PORT_RIGHT_SEND          0
#define MACH_PORT_RIGHT_RECEIVE       1
#define MACH_MSG_TYPE_MOVE_SEND       17
#define MACH_MSG_TYPE_MOVE_SEND_ONCE  18
#define MACH_MSG_TYPE_COPY_SEND       19
#define MACH_MSG_TYPE_MAKE_SEND       20
#define MACH_MSG_TYPE_MAKE_SEND_ONCE  21
#define MACH_SEND_MSG                 1
#define MACH_RCV_MSG                  2
#define MACH_SEND_TIMEOUT             0x10
#define MACH_RCV_TIMEOUT              0x100
#define MACH_MSGH_BITS(remote, local) ((remote) | (local) << 8)
#define MACH_MSGH_BITS_COMPLEX        0x80000000u
extern mach_port_t mach_task_self_;
#define mach_task_self() mach_task_self_
kern_return_t mach_port_allocate(ipc_space_t, mach_port_right_t, mach_port_name_t *),
    mach_port_deallocate(ipc_space_t, mach_port_name_t);
kern_return_t mach_port_mod_refs(ipc_space_t, mach_port_name_t, mach_port_right_t, mach_port_delta_t);
kern_return_t mach_port_insert_right(ipc_space_t, mach_port_name_t, mach_port_t, mach_msg_type_name_t);
kern_return_t task_info(task_name_t, task_flavor_t, task_info_t, mach_msg_type_number_t *),
    task_name_for_pid(mach_port_t, int, mach_port_t *);
mach_msg_return_t mach_msg(mach_msg_header_t *, mach_msg_option_t, mach_msg_size_t, mach_msg_size_t, mach_port_t,
                           mach_msg_timeout_t, mach_port_t);
void mach_msg_destroy(mach_msg_header_t *);
#endif
