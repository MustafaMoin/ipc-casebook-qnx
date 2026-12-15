#include "queue.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>

int cb_queue_init(cb_queue *q, size_t capacity) {
    if (!q || capacity == 0 || capacity > 4096) return EINVAL;
    memset(q, 0, sizeof(*q));
    q->items = calloc(capacity, sizeof(*q->items));
    if (!q->items) return ENOMEM;
    q->capacity = capacity;
    int rc = pthread_mutex_init(&q->mutex, NULL);
    if (rc) { free(q->items); return rc; }
    rc = pthread_cond_init(&q->available, NULL);
    if (rc) { pthread_mutex_destroy(&q->mutex); free(q->items); }
    return rc;
}
int cb_queue_try_push(cb_queue *q, uint32_t item) {
    return cb_queue_try_push_observed(q, item, NULL, NULL);
}
int cb_queue_try_push_observed(cb_queue *q, uint32_t item,
                               void (*accepted)(void *, uint32_t), void *arg) {
    pthread_mutex_lock(&q->mutex);
    int rc = q->closed ? EPIPE : (q->count == q->capacity ? ENOBUFS : 0);
    if (!rc) {
        q->items[(q->head + q->count) % q->capacity] = item;
        q->count++;
        /* Instrument successful admission before publishing to the consumer. */
        if (accepted) accepted(arg, item);
        pthread_cond_signal(&q->available);
    }
    pthread_mutex_unlock(&q->mutex);
    return rc;
}
int cb_queue_pop(cb_queue *q, uint32_t *item) {
    pthread_mutex_lock(&q->mutex);
    while (q->count == 0 && !q->closed) pthread_cond_wait(&q->available, &q->mutex);
    if (q->count == 0) { pthread_mutex_unlock(&q->mutex); return 0; }
    *item = q->items[q->head];
    q->head = (q->head + 1) % q->capacity;
    q->count--;
    pthread_mutex_unlock(&q->mutex);
    return 1;
}
void cb_queue_close(cb_queue *q, uint64_t deadline) {
    pthread_mutex_lock(&q->mutex);
    if (!q->closed) { q->closed = 1; q->drain_deadline_ns = deadline; }
    pthread_cond_broadcast(&q->available);
    pthread_mutex_unlock(&q->mutex);
}
uint64_t cb_queue_deadline(cb_queue *q) {
    pthread_mutex_lock(&q->mutex);
    uint64_t result = q->drain_deadline_ns;
    pthread_mutex_unlock(&q->mutex);
    return result;
}
void cb_queue_destroy(cb_queue *q) {
    pthread_cond_destroy(&q->available);
    pthread_mutex_destroy(&q->mutex);
    free(q->items);
    memset(q, 0, sizeof(*q));
}
