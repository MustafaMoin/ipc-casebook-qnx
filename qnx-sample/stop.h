#ifndef CASEBOOK_STOP_H
#define CASEBOOK_STOP_H
#include <stdatomic.h>

/* A signal handler and several pthreads share this state. volatile sig_atomic_t
 * alone does not provide inter-thread synchronization. Lock-free C11 atomic
 * stores are signal-safe; refuse a toolchain where that guarantee is absent. */
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "Casebook requires always-lock-free atomic int");
typedef struct {
    atomic_int requested;
    atomic_int signal_number;
} cb_stop;
#define CB_STOP_INITIALIZER {ATOMIC_VAR_INIT(0), ATOMIC_VAR_INIT(0)}

static inline void cb_stop_request(cb_stop *state, int signal_number) {
    if (signal_number) atomic_store_explicit(&state->signal_number, signal_number, memory_order_relaxed);
    atomic_store_explicit(&state->requested, 1, memory_order_release);
}
static inline int cb_stop_requested(const cb_stop *state) {
    return atomic_load_explicit(&state->requested, memory_order_acquire);
}
static inline int cb_stop_signal(const cb_stop *state) {
    return atomic_load_explicit(&state->signal_number, memory_order_relaxed);
}
#endif
