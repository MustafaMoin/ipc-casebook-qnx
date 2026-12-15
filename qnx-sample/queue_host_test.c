/* These are real portable queue/atomic/signal tests. QNX IPC is not compiled. */
#define _POSIX_C_SOURCE 200809L
#include "queue.h"
#include "stop.h"
#include <assert.h>
#include <errno.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>

static void *consume(void *arg) {
    cb_queue *q = arg;
    uint32_t value;
    assert(cb_queue_pop(q, &value) == 1 && value == 3);
    assert(cb_queue_pop(q, &value) == 1 && value == 4);
    assert(cb_queue_pop(q, &value) == 0);
    return NULL;
}

enum { PER_PRODUCER = 2000, PRODUCERS = 2, TOTAL = PER_PRODUCER * PRODUCERS };
typedef struct {
    cb_queue queue;
    unsigned char admitted[TOTAL], seen[TOTAL];
} concurrent_case;
typedef struct { concurrent_case *test; uint32_t first; } producer_args;
static void admission(void *arg, uint32_t item) {
    concurrent_case *test = arg;
    assert(item < TOTAL && !test->admitted[item]);
    test->admitted[item] = 1;
}
static void *produce_many(void *arg) {
    producer_args *args = arg;
    for (uint32_t item = args->first; item < args->first + PER_PRODUCER; item++) {
        int rc;
        while ((rc = cb_queue_try_push_observed(&args->test->queue, item,
                                                admission, args->test)) == ENOBUFS) sched_yield();
        assert(rc == 0);
    }
    return NULL;
}
static void *consume_many(void *arg) {
    concurrent_case *test = arg;
    uint32_t item, next[PRODUCERS] = {0, PER_PRODUCER};
    while (cb_queue_pop(&test->queue, &item)) {
        assert(item < TOTAL && test->admitted[item] && !test->seen[item]);
        assert(item == next[item / PER_PRODUCER]++);
        test->seen[item] = 1;
    }
    return NULL;
}
static atomic_int waiters_ready = ATOMIC_VAR_INIT(0);
static void *wait_for_close(void *arg) {
    uint32_t item;
    atomic_fetch_add(&waiters_ready, 1);
    assert(cb_queue_pop(arg, &item) == 0);
    return NULL;
}
static cb_stop signal_stop = CB_STOP_INITIALIZER;
static void handle_signal(int signo) { cb_stop_request(&signal_stop, signo); }
static void *wait_for_signal(void *unused) {
    (void)unused;
    while (!cb_stop_requested(&signal_stop)) sched_yield();
    assert(cb_stop_signal(&signal_stop) == SIGTERM);
    return NULL;
}
int main(void) {
    cb_queue q;
    uint32_t value;
    assert(cb_queue_init(&q, 0) == EINVAL);
    assert(cb_queue_init(NULL, 1) == EINVAL);
    assert(cb_queue_init(&q, 4097) == EINVAL);
    assert(cb_queue_init(&q, 2) == 0);
    assert(cb_queue_try_push(&q, 1) == 0);
    assert(cb_queue_try_push(&q, 2) == 0);
    assert(cb_queue_try_push(&q, 999) == ENOBUFS);
    assert(cb_queue_pop(&q, &value) == 1 && value == 1);
    assert(cb_queue_pop(&q, &value) == 1 && value == 2);
    pthread_t worker;
    assert(pthread_create(&worker, NULL, consume, &q) == 0);
    assert(cb_queue_try_push(&q, 3) == 0);
    assert(cb_queue_try_push(&q, 4) == 0);
    cb_queue_close(&q, 12345);
    assert(cb_queue_try_push(&q, 5) == EPIPE);
    assert(cb_queue_deadline(&q) == 12345);
    cb_queue_close(&q, 99999);
    assert(cb_queue_deadline(&q) == 12345);
    assert(pthread_join(worker, NULL) == 0);
    cb_queue_destroy(&q);

    concurrent_case stress = {0};
    assert(cb_queue_init(&stress.queue, 7) == 0);
    pthread_t producers[PRODUCERS];
    producer_args args[PRODUCERS];
    assert(pthread_create(&worker, NULL, consume_many, &stress) == 0);
    for (uint32_t i = 0; i < PRODUCERS; i++) {
        args[i] = (producer_args){&stress, i * PER_PRODUCER};
        assert(pthread_create(&producers[i], NULL, produce_many, &args[i]) == 0);
    }
    for (uint32_t i = 0; i < PRODUCERS; i++) assert(pthread_join(producers[i], NULL) == 0);
    cb_queue_close(&stress.queue, 67890);
    assert(pthread_join(worker, NULL) == 0);
    for (uint32_t i = 0; i < TOTAL; i++) assert(stress.admitted[i] && stress.seen[i]);
    cb_queue_destroy(&stress.queue);

    assert(cb_queue_init(&q, 1) == 0);
    pthread_t waiters[3];
    for (size_t i = 0; i < 3; i++) assert(pthread_create(&waiters[i], NULL, wait_for_close, &q) == 0);
    while (atomic_load(&waiters_ready) != 3) sched_yield();
    cb_queue_close(&q, 1);
    for (size_t i = 0; i < 3; i++) assert(pthread_join(waiters[i], NULL) == 0);
    cb_queue_destroy(&q);

    cb_stop internal_stop = CB_STOP_INITIALIZER;
    cb_stop_request(&internal_stop, 0);
    assert(cb_stop_requested(&internal_stop) && cb_stop_signal(&internal_stop) == 0);
#ifdef _WIN32
    /* MinGW provides C signal() but does not provide POSIX sigaction(). */
    assert(signal(SIGTERM, handle_signal) != SIG_ERR);
#else
    struct sigaction action = {0};
    action.sa_handler = handle_signal;
    assert(sigemptyset(&action.sa_mask) == 0);
    assert(sigaction(SIGTERM, &action, NULL) == 0);
#endif
    assert(pthread_create(&worker, NULL, wait_for_signal, NULL) == 0);
    assert(raise(SIGTERM) == 0);
    assert(pthread_join(worker, NULL) == 0);
    /* An internal stop never clears the actual signal identity. */
    cb_stop_request(&signal_stop, 0);
    assert(cb_stop_signal(&signal_stop) == SIGTERM);
    puts("PASS: portable queue overflow, concurrent FIFO, admission-before-publication, close/drain/wakeup and lock-free signal stop. QNX IPC NOT TESTED.");
    return 0;
}
