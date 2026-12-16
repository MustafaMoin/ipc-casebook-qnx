#define main casebook_demo_entry
#include "casebook_demo.c"
#undef main

typedef struct {
    int coid;
    int error;
    response reply;
} probe_sender;

static void *send_probe_request(void *argument) {
    probe_sender *sender = argument;
    const message request = {MSG_MAGIC, sizeof(message), CMD_CONTROL, 7, 7};
    sender->error = raw_send(sender->coid, &request, &sender->reply, UINT64_C(2000000000));
    return NULL;
}

int main(void) {
    int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    if (chid == -1) die("ChannelCreate");
    probe_sender sender = {.coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0)};
    if (sender.coid == -1) die("ConnectAttach");
    if (MsgSendPulse(sender.coid, -1, _PULSE_CODE_MINAVAIL, 7) == -1) die("MsgSendPulse");

    pthread_t thread;
    int error = pthread_create(&thread, NULL, send_probe_request, &sender);
    if (error) { errno = error; die("pthread_create"); }
    trace received;
    trace_init(&received, "native-receive-probe", 1);
    receive_buffer buffer;
    rcvid_t rcvid = receive_one(chid, &buffer, &received);
    if (rcvid == (rcvid_t)-1) die("receive_one");
    const response reply = {MSG_MAGIC, 15, 1, 0};
    reply_one(&received, rcvid, buffer.message.request, 0, &reply);
    error = pthread_join(thread, NULL);
    if (error) { errno = error; die("pthread_join"); }

    if (received.pulse_count != 1 || received.receive_errors || received.reply_errors ||
        buffer.message.request != 7 || sender.error || sender.reply.value != 15 ||
        sender.reply.accepted != 1) {
        fputs("FAIL: pulse or request/reply contract\n", stderr);
        return 1;
    }
    puts("PASS: receive_one consumed one native pulse and returned the next ordinary request");

    if (ConnectDetach(sender.coid) == -1) die("ConnectDetach");
    if (ChannelDestroy(chid) == -1) die("ChannelDestroy");
    rcvid_t failed = receive_one(-1, &buffer, &received);
    int receive_error = errno;
    if (failed != (rcvid_t)-1 || !receive_error || received.receive_errors != 1 ||
        !cb_stop_requested(&stop_state)) {
        fputs("FAIL: receive error did not stop the receiver\n", stderr);
        return 1;
    }
    printf("PASS: invalid native channel counted one receive error and requested shutdown (errno=%d)\n", receive_error);
    free(received.events);
    return 0;
}
