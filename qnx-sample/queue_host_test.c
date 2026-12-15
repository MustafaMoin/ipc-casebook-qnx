/* This tests only portable queue behavior on the host, not QNX IPC. */
#include "queue.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>

static void *consume(void *arg) {
    cb_queue *q = arg;
    uint32_t value;
    assert(cb_queue_pop(q, &value) == 1 && value == 3);
    assert(cb_queue_pop(q, &value) == 1 && value == 4);
    assert(cb_queue_pop(q, &value) == 0);
    return NULL;
}
int main(void) {
    cb_queue q;
    uint32_t value;
    assert(cb_queue_init(&q, 0) == EINVAL);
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
    puts("PASS: portable queue admission, overflow, FIFO, close/drain and wakeup. QNX IPC NOT TESTED.");
    return 0;
}
