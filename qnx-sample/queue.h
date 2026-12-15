#ifndef CASEBOOK_QUEUE_H
#define CASEBOOK_QUEUE_H
#include <pthread.h>
#include <stdint.h>
#include <stddef.h>

/* Portable fixed-capacity queue; the caller owns work-item identity/accounting. */
typedef struct {
    uint32_t *items;
    size_t capacity, head, count;
    int closed;
    uint64_t drain_deadline_ns;
    pthread_mutex_t mutex;
    pthread_cond_t available;
} cb_queue;

int cb_queue_init(cb_queue *q, size_t capacity);
int cb_queue_try_push(cb_queue *q, uint32_t item);
/* accepted runs while holding q->mutex, before a consumer can observe the item.
 * It must not reenter this queue or perform a potentially blocking operation. */
int cb_queue_try_push_observed(cb_queue *q, uint32_t item,
                               void (*accepted)(void *, uint32_t), void *arg);
int cb_queue_pop(cb_queue *q, uint32_t *item); /* 1=item, 0=closed+empty */
void cb_queue_close(cb_queue *q, uint64_t drain_deadline_ns);
uint64_t cb_queue_deadline(cb_queue *q);
void cb_queue_destroy(cb_queue *q);
#endif
