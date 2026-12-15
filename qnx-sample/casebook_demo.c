/*
 * IPC Casebook for QNX: genuine native message passing, NOT YET QNX-VERIFIED.
 * One process; role threads use separate private QNX channels. No isolation claim.
 * The QNX SDK is required. Do not substitute POSIX sockets and call that a QNX test.
 */
#ifndef __QNXNTO__
#error "Native QNX 8 source. Use qcc; only queue_host_test.c is a portable host test."
#endif
#define _QNX_SOURCE 1
#include <sys/neutrino.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <unistd.h>
#include <process.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <time.h>
#include <ctype.h>
#include "queue.h"
#include "stop.h"

/* Keep this producer's verbose JSON below the host's 50 MiB capture limit.
   Larger experiments should use several complete runs, not truncated files. */
#define MAX_REQUESTS 1024u
#define MSG_MAGIC UINT32_C(0x43424b31)
enum { CMD_CONTROL=1, CMD_TELEMETRY=2, CMD_STOP=3 };
typedef struct { uint32_t magic, bytes, command, request; int32_t value; } message;
typedef struct { uint32_t magic; int32_t value, accepted, error; } response;
typedef union { struct _pulse pulse; message message; } receive_buffer;
typedef struct {
    uint64_t ts, sequence;
    const char *type, *status, *function;
    uint32_t request;
    int span_kind, error, value, line;
    int64_t qnx_id;
} event;
typedef struct {
    const char *role;
    event *events;
    size_t used, capacity;
    uint64_t next_sequence, dropped;
    int tid, pulse_count, receive_errors, reply_errors;
} trace;
typedef struct {
    int async;
    uint32_t requests, capacity, delay_ms, timeout_ms, drain_ms;
    const char *out, *run_id, *session_id, *revision;
} options;
typedef struct {
    options opt;
    trace client, controller, telemetry, worker;
    cb_queue queue;
    int controller_chid, telemetry_chid;
    pthread_t controller_thread, telemetry_thread, worker_thread;
    unsigned char *accepted, *rejected, *completed, *failed;
    uint32_t *sink_count;
    int32_t *sink_value;
    response *responses;
    int *transport_errors;
    unsigned char *attempted;
    uint64_t drain_elapsed_ns;
    int drain_expired, controller_ok, telemetry_ok;
} context;
static cb_stop stop_state = CB_STOP_INITIALIZER;
static void on_signal(int signal_number) { cb_stop_request(&stop_state, signal_number); }

static void die(const char *what) { perror(what); exit(2); }
static uint64_t monotonic_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) die("clock_gettime");
    return (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
}
static void trace_init(trace *t, const char *role, uint32_t count) {
    memset(t, 0, sizeof(*t)); t->role = role; t->capacity = (size_t)count * 8u + 32u;
    t->events = calloc(t->capacity, sizeof(event));
    if (!t->events) die("allocate trace buffer");
}
static void emit(trace *t, const char *type, uint32_t request, int span_kind,
                 const char *status, int error, int value, int64_t qnx_id,
                 const char *function, int line) {
    uint64_t sequence = t->next_sequence++;
    if (!t->tid) t->tid = gettid();
    if (t->used == t->capacity) { t->dropped++; return; }
    event *e = &t->events[t->used++];
    *e = (event){monotonic_ns(), sequence, type, status, function, request,
                 span_kind, error, value, line, qnx_id};
}
#define RECORD(t,type,req,kind,status,err,val,qid) \
    emit((t),(type),(req),(kind),(status),(err),(val),(qid),__func__,__LINE__)
static const char *status_for(int error) {
    return error == 0 ? "ok" : error == ETIMEDOUT ? "timeout" : "error";
}

/* No intervening kernel call occurs between TimerTimeout and MsgSend. */
static int raw_send(int coid, const message *msg, response *reply, uint64_t timeout_ns) {
    memset(reply, 0, sizeof(*reply));
    if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY,
                     NULL, &timeout_ns, NULL) == -1) return errno;
    if (MsgSend(coid, msg, sizeof(*msg), reply, sizeof(*reply)) == -1) return errno;
    if (reply->magic != MSG_MAGIC) return EPROTO;
    return 0;
}
static int traced_send(context *c, trace *t, int coid, uint32_t request,
                       int kind, response *reply, uint64_t timeout_ns) {
    message msg = {MSG_MAGIC, sizeof(message), kind ? CMD_TELEMETRY : CMD_CONTROL,
                   request, (int32_t)request};
    RECORD(t, "ipc.send.enter", request, kind, NULL, 0, 0, coid);
    int err = raw_send(coid, &msg, reply, timeout_ns);
    int outcome = err ? err : reply->error;
    RECORD(t, "ipc.send.return", request, kind, status_for(outcome), outcome,
           err ? 0 : reply->value, coid);
    (void)c;
    return err;
}
static rcvid_t receive_one(int chid, receive_buffer *buffer, trace *t) {
    for (;;) {
        if (cb_stop_requested(&stop_state)) { errno = ECANCELED; return (rcvid_t)-1; }
        uint64_t timeout_ns = UINT64_C(500000000);
        struct _msg_info info;
        memset(buffer, 0, sizeof(*buffer));
        if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE,
                         NULL, &timeout_ns, NULL) == -1) {
            t->receive_errors++;
            cb_stop_request(&stop_state, 0);
            return (rcvid_t)-1;
        }
        rcvid_t rcvid = MsgReceive(chid, buffer, sizeof(*buffer), &info);
        if (rcvid == (rcvid_t)-1) {
            if (errno == ETIMEDOUT || errno == EINTR) continue;
            t->receive_errors++;
            cb_stop_request(&stop_state, 0);
            return rcvid;
        }
        if (rcvid == 0) {
            /* A pulse has no ordinary-message reply. The private channels do not
               request UNBLOCK, so sender timeouts can unblock independently. */
            t->pulse_count++;
            if (buffer->pulse.code == _PULSE_CODE_DISCONNECT)
                ConnectDetach(buffer->pulse.scoid);
            continue;
        }
        if (info.msglen != sizeof(message) || info.srcmsglen != sizeof(message) ||
            buffer->message.magic != MSG_MAGIC || buffer->message.bytes != sizeof(message)) {
            if (MsgError(rcvid, EPROTO) == -1) t->reply_errors++;
            t->receive_errors++;
            continue;
        }
        return rcvid;
    }
}
static void reply_one(trace *t, rcvid_t rcvid, uint32_t request, int kind, const response *reply) {
    RECORD(t, "ipc.reply.enter", request, kind, NULL, 0, reply->value, (int64_t)rcvid);
    int err = MsgReply(rcvid, 0, reply, sizeof(*reply)) == -1 ? errno : 0;
    if (err) t->reply_errors++;
    RECORD(t, "ipc.reply.return", request, kind, status_for(err), err, reply->value, (int64_t)rcvid);
}
static int delay_ms(uint32_t ms) {
    /* A process-directed signal may run in a different role thread. Check the
       atomic stop request between short sleeps as well as after EINTR. */
    while (ms) {
        if (cb_stop_requested(&stop_state)) return ECANCELED;
        uint32_t part = ms > 25u ? 25u : ms;
        struct timespec remaining = {0, (long)part * 1000000L};
        while (nanosleep(&remaining, &remaining) == -1) {
            int err = errno;
            if (err != EINTR) return err;
            if (cb_stop_requested(&stop_state)) return ECANCELED;
        }
        ms -= part;
    }
    return cb_stop_requested(&stop_state) ? ECANCELED : 0;
}

static void *telemetry_main(void *arg) {
    context *c = arg; trace *t = &c->telemetry; t->tid = gettid();
    for (;;) {
        receive_buffer buffer;
        rcvid_t rcvid = receive_one(c->telemetry_chid, &buffer, t);
        if (rcvid == (rcvid_t)-1) break;
        message *msg = &buffer.message;
        response reply = {MSG_MAGIC, 0, 0, 0};
        if (msg->command == CMD_STOP) {
            if (MsgReply(rcvid, 0, &reply, sizeof(reply)) == -1) t->reply_errors++;
            c->telemetry_ok = 1; break;
        }
        if (msg->command != CMD_TELEMETRY || msg->request == 0 || msg->request > c->opt.requests || msg->value != (int32_t)msg->request) {
            if (MsgError(rcvid, EINVAL) == -1) t->reply_errors++;
            t->receive_errors++; continue;
        }
        uint32_t index = msg->request - 1;
        RECORD(t, "ipc.receive.return", msg->request, 1, "ok", 0, msg->value, (int64_t)rcvid);
        reply.error = delay_ms(c->opt.delay_ms); /* Deliberate fixture workload. */
        if (!reply.error) { c->sink_count[index]++; c->sink_value[index] = msg->value; reply.accepted = 1; }
        reply.value = msg->value;
        reply_one(t, rcvid, msg->request, 1, &reply);
    }
    return NULL;
}
static int deliver_item(context *c, trace *t, int coid, uint32_t request, uint64_t timeout_ns) {
    response reply;
    int err;
    if (coid == -1) err = ENOTCONN;
    else {
        err = traced_send(c, t, coid, request, 1, &reply, timeout_ns);
        if (!err) err = reply.error ? reply.error :
            (reply.value != (int32_t)request || reply.accepted != 1 ? EPROTO : 0);
    }
    if (err) c->failed[request - 1] = 1;
    else c->completed[request - 1] = 1;
    RECORD(t, err ? "telemetry.failed" : "telemetry.complete", request, 1,
           status_for(err), err, (int)request, coid);
    return err;
}
static void *worker_main(void *arg) {
    context *c = arg; trace *t = &c->worker; t->tid = gettid();
    int coid = ConnectAttach(0, 0, c->telemetry_chid, _NTO_SIDE_CHANNEL, 0);
    uint32_t request;
    while (cb_queue_pop(&c->queue, &request)) {
        RECORD(t, "telemetry.dequeue", request, 1, "ok", 0, (int)request, coid);
        uint64_t deadline = cb_queue_deadline(&c->queue);
        uint64_t now = monotonic_ns();
        uint64_t timeout_ns = (uint64_t)c->opt.timeout_ms * UINT64_C(1000000);
        int stopping = cb_stop_requested(&stop_state);
        if (stopping || (deadline && now >= deadline)) {
            c->failed[request - 1] = 1;
            if (deadline && now >= deadline) c->drain_expired = 1;
            int err = stopping ? ECANCELED : ETIMEDOUT;
            RECORD(t, "telemetry.failed", request, 1, status_for(err), err, (int)request, coid);
            continue;
        }
        if (deadline && timeout_ns > deadline - now) timeout_ns = deadline - now;
        deliver_item(c, t, coid, request, timeout_ns);
    }
    if (coid != -1) ConnectDetach(coid);
    return NULL;
}
static void drain_worker(context *c) {
    if (!c->opt.async) return;
    uint64_t started = monotonic_ns();
    cb_queue_close(&c->queue, started + (uint64_t)c->opt.drain_ms * UINT64_C(1000000));
    int err = pthread_join(c->worker_thread, NULL);
    if (err) { errno = err; die("join worker"); }
    c->drain_elapsed_ns = monotonic_ns() - started;
    if (c->drain_elapsed_ns > (uint64_t)c->opt.drain_ms * UINT64_C(1000000)) c->drain_expired = 1;
}
static void admission_record(void *arg, uint32_t request) {
    context *c=arg;
    c->accepted[request-1]=1;
    RECORD(&c->controller,"telemetry.enqueue",request,1,"ok",0,(int)request,0);
}
static void *controller_main(void *arg) {
    context *c = arg; trace *t = &c->controller; t->tid = gettid();
    int coid = c->opt.async ? -1 : ConnectAttach(0, 0, c->telemetry_chid, _NTO_SIDE_CHANNEL, 0);
    for (;;) {
        receive_buffer buffer;
        rcvid_t rcvid = receive_one(c->controller_chid, &buffer, t);
        if (rcvid == (rcvid_t)-1) { drain_worker(c); break; }
        message *msg = &buffer.message;
        response reply = {MSG_MAGIC, 0, 0, 0};
        if (msg->command == CMD_STOP) {
            drain_worker(c);
            if (MsgReply(rcvid, 0, &reply, sizeof(reply)) == -1) t->reply_errors++;
            c->controller_ok = 1; break;
        }
        if (msg->command != CMD_CONTROL || msg->request == 0 || msg->request > c->opt.requests || msg->value != (int32_t)msg->request) {
            if (MsgError(rcvid, EINVAL) == -1) t->reply_errors++;
            t->receive_errors++; continue;
        }
        uint32_t request = msg->request, index = request - 1;
        RECORD(t, "ipc.receive.return", request, 0, "ok", 0, msg->value, (int64_t)rcvid);
        reply.value = msg->value * 2 + 1;
        int err = c->opt.async ? cb_queue_try_push_observed(&c->queue, request, admission_record, c) : 0;
        if (err) {
            c->rejected[index] = 1; reply.error = err;
            RECORD(t, "telemetry.rejected", request, 1, "error", err, msg->value, 0);
        } else {
            reply.accepted = 1;
            if (!c->opt.async) {
                admission_record(c, request);
                RECORD(t, "telemetry.dequeue", request, 1, "ok", 0, msg->value, 0);
                reply.error = deliver_item(c, t, coid, request,
                    (uint64_t)c->opt.timeout_ms * UINT64_C(1000000));
            }
        }
        reply_one(t, rcvid, request, 0, &reply);
    }
    if (coid != -1) ConnectDetach(coid);
    return NULL;
}

/* JSON is serialized only after the role threads have finished. */
static void json_string(FILE *f, const char *value) {
    if (!value) { fputs("null", f); return; }
    fputc('"', f);
    for (const unsigned char *p = (const unsigned char *)value; *p; ++p) {
        if (*p == '"' || *p == '\\') { fputc('\\', f); fputc(*p, f); }
        else if (*p < 0x20) fprintf(f, "\\u%04x", (unsigned)*p);
        else fputc(*p, f);
    }
    fputc('"', f);
}
static FILE *output_file(context *c, const char *name) {
    char path[1024];
    if (snprintf(path, sizeof(path), "%s/%s", c->opt.out, name) >= (int)sizeof(path)) { errno=ENAMETOOLONG; die("capture path"); }
    FILE *f = fopen(path, "wx");
    if (!f) die("create capture file");
    return f;
}
static void close_output(FILE *f) {
    if (ferror(f) || fflush(f) != 0 || fclose(f) != 0) die("flush capture file");
}
static void write_event(FILE *f, context *c, trace *t, const event *e, int summary) {
    char id[128], instance[128], clock_id[128];
    snprintf(id, sizeof(id), "%s.%s.%" PRIu64, c->opt.run_id, t->role, e->sequence);
    snprintf(instance, sizeof(instance), "%s.pid%ld", c->opt.run_id, (long)getpid());
    snprintf(clock_id, sizeof(clock_id), "%s:CLOCK_MONOTONIC", c->opt.session_id);
    fputs("{\"schema_version\":\"casebook.capture.v1\",\"event_id\":", f); json_string(f, id);
    fputs(",\"run_id\":",f);json_string(f,c->opt.run_id);
    fputs(",\"target_session_id\":",f);json_string(f,c->opt.session_id);
    fputs(",\"clock_domain_id\":",f);json_string(f,clock_id);
    fputs(",\"producer_id\":",f);json_string(f,t->role);
    fputs(",\"process_instance_id\":",f);json_string(f,instance);
    fprintf(f,",\"sequence\":%" PRIu64 ",\"ts_ns\":\"%" PRIu64 "\",\"pid\":%ld,\"tid\":%d,\"process_name\":\"casebook_demo\",\"event_type\":",e->sequence,e->ts,(long)getpid(),t->tid);
    json_string(f,e->type);
    if (e->request) {
        fprintf(f,",\"request_id\":\"req%06u\",\"span_id\":\"req%06u.%s\",\"work_item_id\":\"item%06u\"",e->request,e->request,e->span_kind?"telemetry":"client",e->request);
        fputs(",\"parent_span_id\":",f);
        if(e->span_kind && !c->opt.async)fprintf(f,"\"req%06u.client\"",e->request);else fputs("null",f);
        fputs(",\"linked_request_id\":",f);
        if(e->span_kind && c->opt.async)fprintf(f,"\"req%06u\"",e->request);else fputs("null",f);
    } else fputs(",\"request_id\":null,\"span_id\":null,\"work_item_id\":null,\"parent_span_id\":null,\"linked_request_id\":null",f);
    fputs(",\"operation\":",f);json_string(f,e->request?(e->span_kind?"telemetry.write":"control.request"):"capture");
    fputs(",\"status\":",f);json_string(f,e->status);
    fputs(",\"error_code\":",f);if(e->error)fprintf(f,"%d",e->error);else fputs("null",f);
    fprintf(f,",\"result\":%d,\"qnx_context\":{\"scoped_id\":%" PRId64 "},\"code_location\":{\"path\":\"qnx-sample/casebook_demo.c\",\"function\":",e->value,e->qnx_id);
    json_string(f,e->function);fprintf(f,",\"line\":%d,\"revision\":",e->line);json_string(f,c->opt.revision);fputs("},\"attributes\":{\"role\":",f);json_string(f,t->role);
    if(summary)fprintf(f,",\"dropped_events\":%" PRIu64 ",\"flush_complete\":true,\"recorded_events\":%zu,\"pulse_count\":%d,\"receive_errors\":%d,\"reply_errors\":%d",t->dropped,t->used,t->pulse_count,t->receive_errors,t->reply_errors);
    fputs("}}\n",f);
}
static void flush_trace(context *c, trace *t) {
    char filename[64];snprintf(filename,sizeof(filename),"%s.events.jsonl",t->role);
    FILE *f=output_file(c,filename);
    for(size_t i=0;i<t->used;i++)write_event(f,c,t,&t->events[i],0);
    if(fflush(f)!=0)die("flush event records");
    event summary={0};summary.ts=monotonic_ns();summary.sequence=t->next_sequence++;
    summary.type="capture.summary";summary.status="ok";summary.function="flush_trace";
    write_event(f,c,t,&summary,1);close_output(f);
}
static void id_array(FILE *f, const unsigned char *flags, uint32_t n, int all) {
    fputc('[',f);int comma=0;
    for(uint32_t i=0;i<n;i++)if(all||flags[i]){if(comma++)fputc(',',f);fprintf(f,"\"item%06u\"",i+1);}
    fputc(']',f);
}
static void write_evidence(context *c, int run_error) {
    FILE *f=output_file(c,"responses.json");fputc('[',f);
    for(uint32_t i=0;i<c->opt.requests;i++) {
        if(i)fputc(',',f);
        response *r=&c->responses[i];int err=c->transport_errors[i]?c->transport_errors[i]:r->error;
        if(!c->attempted[i])err=ECANCELED;
        fprintf(f,"{\"request_id\":\"req%06u\",\"expected\":{\"value\":%u,\"telemetry_accepted\":true},\"actual\":",i+1,(i+1)*2+1);
        if(!c->attempted[i]||c->transport_errors[i])fputs("null",f);
        else fprintf(f,"{\"value\":%d,\"telemetry_accepted\":%s}",r->value,r->accepted?"true":"false");
        fputs(",\"status\":",f);json_string(f,status_for(err));fprintf(f,",\"error_code\":%d}",err);
    }
    fputs("]\n",f);close_output(f);
    unsigned accepted=0,completed=0,failed=0;
    for(uint32_t i=0;i<c->opt.requests;i++){accepted+=c->accepted[i];completed+=c->completed[i];failed+=c->failed[i];}
    f=output_file(c,"telemetry.json");fputs("{\"expected_ids\":",f);id_array(f,NULL,c->opt.requests,1);
    fputs(",\"accepted_ids\":",f);id_array(f,c->accepted,c->opt.requests,0);
    fputs(",\"completed_ids\":",f);id_array(f,c->completed,c->opt.requests,0);
    fputs(",\"failed_ids\":",f);id_array(f,c->failed,c->opt.requests,0);
    fputs(",\"rejected_ids\":",f);id_array(f,c->rejected,c->opt.requests,0);
    fprintf(f,",\"drain_complete\":%s,\"queue_capacity\":%u,\"overflow_policy\":\"reject_new_with_explicit_error\",\"drain_elapsed_ns\":\"%" PRIu64 "\",\"drain_expired\":%s,\"sink_records\":[",(!c->drain_expired&&accepted==completed&&failed==0)?"true":"false",c->opt.async?c->opt.capacity:1,c->drain_elapsed_ns,c->drain_expired?"true":"false");
    int comma=0;
    for(uint32_t i=0;i<c->opt.requests;i++)if(c->sink_count[i]){if(comma++)fputc(',',f);fprintf(f,"{\"work_item_id\":\"item%06u\",\"expected_value\":%u,\"actual_value\":%d,\"deliveries\":%u}",i+1,i+1,c->sink_value[i],c->sink_count[i]);}
    fputs("]}\n",f);close_output(f);
    struct utsname uts;if(uname(&uts)!=0)die("uname");
    f=output_file(c,"run_meta.json");
    fputs("{\"run_id\":",f);json_string(f,c->opt.run_id);
    fputs(",\"label\":",f);json_string(f,c->opt.async?"QNX application capture: deferred telemetry":"QNX application capture: synchronous telemetry");
    fputs(",\"source_kind\":\"qnx_app_capture\",\"target_session_id\":",f);json_string(f,c->opt.session_id);
    char clockid[128];snprintf(clockid,sizeof(clockid),"%s:CLOCK_MONOTONIC",c->opt.session_id);
    fputs(",\"clock_domain_id\":",f);json_string(f,clockid);
    fputs(",\"target\":{\"os\":",f);json_string(f,uts.sysname);
    fputs(",\"version\":",f);json_string(f,uts.release);
    fputs(",\"architecture\":",f);json_string(f,uts.machine);
    fputs(",\"profile\":\"one-process-private-native-channels\"},\"workload_id\":",f);
    char workload[128];snprintf(workload,sizeof(workload),"control.v1.n%u.delay%u.timeout%u",c->opt.requests,c->opt.delay_ms,c->opt.timeout_ms);json_string(f,workload);
    fputs(",\"response_contract\":\"control.response.v1:value=2*request+1;telemetry_accepted=true\",\"instrumentation_version\":\"buffered-app-spans.v1\",\"source_revision\":",f);json_string(f,c->opt.revision);
    fputs(",\"provenance_note\":\"Application-emitted QNX record. One process and distinct role threads; no process-isolation claim. Operator provenance is not cryptographic attestation.\",\"expected_producers\":[\"client\",\"controller\",\"telemetry\"",f);
    if(c->opt.async)fputs(",\"worker\"",f);
    fputs("],\"event_files\":[\"client.events.jsonl\",\"controller.events.jsonl\",\"telemetry.events.jsonl\"",f);
    if(c->opt.async)fputs(",\"worker.events.jsonl\"",f);
    int signal_number = cb_stop_signal(&stop_state);
    const char *signal_name = signal_number==SIGTERM ? "\"SIGTERM\"" : signal_number==SIGINT ? "\"SIGINT\"" : "null";
    fprintf(f,"],\"scenario\":{\"mode\":\"%s\",\"requests\":%u,\"delay_ms\":%u,\"timeout_ms\":%u,\"drain_ms\":%u,\"queue_capacity\":%u},\"capture_status\":{\"run_error\":%d,\"interrupted\":%s,\"signal_number\":%d,\"signal_name\":%s,\"shutdown_requested\":%s},\"runtime\":{\"process_model\":\"one process; role threads\",\"clock\":\"CLOCK_MONOTONIC\",\"session_method\":\"operator-assigned session ID\"},\"policy\":{\"operation\":\"control.request\",\"budget_ns\":\"10000000\"}}\n",c->opt.async?"async":"baseline",c->opt.requests,c->opt.delay_ms,c->opt.timeout_ms,c->opt.drain_ms,c->opt.capacity,run_error,signal_number?"true":"false",signal_number,signal_name,cb_stop_requested(&stop_state)?"true":"false");
    close_output(f);
}
static uint32_t number(const char *s,uint32_t min,uint32_t max) {
    if(!s||!*s||strspn(s,"0123456789")!=strlen(s)){fprintf(stderr,"Invalid numeric option\n");exit(2);}
    char *end;errno=0;unsigned long v=strtoul(s,&end,10);
    if(errno||!*s||*end||v<min||v>max){fprintf(stderr,"Invalid numeric option: %s\n",s);exit(2);}return(uint32_t)v;
}
static int valid_id(const char *s) {
    if(!s||!*s||strlen(s)>60||!strcmp(s,".")||!strcmp(s,".."))return 0;
    for(const unsigned char *p=(const unsigned char*)s;*p;p++)if(!isalnum(*p)&&*p!='_'&&*p!='-'&&*p!='.')return 0;
    return 1;
}
static void usage(const char *name) {
    fprintf(stderr,"Usage: %s --mode baseline|async --out NEW_DIR --run-id ID --session-id ID --source-revision ID [--requests 64] [--queue-capacity 64] [--delay-ms 20] [--timeout-ms 1000] [--drain-ms 10000]\n",name);
}
int main(int argc,char **argv) {
    context c;memset(&c,0,sizeof(c));
    c.opt=(options){0,64,64,20,1000,10000,NULL,NULL,NULL,NULL};
    for(int i=1;i<argc;i++) {
        if(!strcmp(argv[i],"--help")){usage(argv[0]);return 0;}
        if(i+1>=argc){usage(argv[0]);return 2;}
        const char *key=argv[i],*value=argv[++i];
        if(!strcmp(key,"--mode")){if(strcmp(value,"baseline")&&strcmp(value,"async")){usage(argv[0]);return 2;}c.opt.async=!strcmp(value,"async");}
        else if(!strcmp(key,"--out"))c.opt.out=value;
        else if(!strcmp(key,"--run-id"))c.opt.run_id=value;
        else if(!strcmp(key,"--session-id"))c.opt.session_id=value;
        else if(!strcmp(key,"--source-revision"))c.opt.revision=value;
        else if(!strcmp(key,"--requests"))c.opt.requests=number(value,1,MAX_REQUESTS);
        else if(!strcmp(key,"--queue-capacity"))c.opt.capacity=number(value,1,MAX_REQUESTS);
        else if(!strcmp(key,"--delay-ms"))c.opt.delay_ms=number(value,0,5000);
        else if(!strcmp(key,"--timeout-ms"))c.opt.timeout_ms=number(value,1,10000);
        else if(!strcmp(key,"--drain-ms"))c.opt.drain_ms=number(value,1,60000);
        else{usage(argv[0]);return 2;}
    }
    if(!c.opt.out||strlen(c.opt.out)>800||!valid_id(c.opt.run_id)||!valid_id(c.opt.session_id)||!valid_id(c.opt.revision)){usage(argv[0]);return 2;}
    struct utsname uts;if(uname(&uts)!=0)die("uname");
    if(strncmp(uts.release,"8.",2)){fprintf(stderr,"This sample targets QNX 8.x; observed %s.\n",uts.release);return 2;}
    if(mkdir(c.opt.out,0700)!=0)die("create fresh output directory");
    size_t n=c.opt.requests;
    c.accepted=calloc(n,1);c.rejected=calloc(n,1);c.completed=calloc(n,1);c.failed=calloc(n,1);
    c.sink_count=calloc(n,sizeof(*c.sink_count));c.sink_value=calloc(n,sizeof(*c.sink_value));
    c.responses=calloc(n,sizeof(*c.responses));c.transport_errors=calloc(n,sizeof(*c.transport_errors));c.attempted=calloc(n,1);
    if(!c.accepted||!c.rejected||!c.completed||!c.failed||!c.sink_count||!c.sink_value||!c.responses||!c.transport_errors||!c.attempted)die("allocate evidence");
    trace_init(&c.client,"client",c.opt.requests);trace_init(&c.controller,"controller",c.opt.requests);
    trace_init(&c.telemetry,"telemetry",c.opt.requests);trace_init(&c.worker,"worker",c.opt.requests);
    int err=cb_queue_init(&c.queue,c.opt.capacity);if(err){errno=err;die("queue init");}
    /* No public-channel permission is required for same-process private channels.
       Deliberately omit _NTO_CHF_UNBLOCK so a client timeout can unblock itself. */
    c.controller_chid=ChannelCreate(_NTO_CHF_PRIVATE);if(c.controller_chid==-1)die("controller ChannelCreate");
    c.telemetry_chid=ChannelCreate(_NTO_CHF_PRIVATE);if(c.telemetry_chid==-1)die("telemetry ChannelCreate");
    struct sigaction sa;memset(&sa,0,sizeof(sa));sa.sa_handler=on_signal;sigemptyset(&sa.sa_mask);
    sigaddset(&sa.sa_mask,SIGINT);sigaddset(&sa.sa_mask,SIGTERM);
    if(sigaction(SIGINT,&sa,NULL)||sigaction(SIGTERM,&sa,NULL))die("sigaction");
    RECORD(&c.client,"run.start",0,0,"ok",0,0,0);
    if((err=pthread_create(&c.telemetry_thread,NULL,telemetry_main,&c))){errno=err;die("telemetry thread");}
    if(c.opt.async&&(err=pthread_create(&c.worker_thread,NULL,worker_main,&c))){errno=err;die("worker thread");}
    if((err=pthread_create(&c.controller_thread,NULL,controller_main,&c))){errno=err;die("controller thread");}
    int controller_coid=ConnectAttach(0,0,c.controller_chid,_NTO_SIDE_CHANNEL,0);
    if(controller_coid==-1)die("client ConnectAttach");
    int run_error=0;
    for(uint32_t request=1;request<=c.opt.requests&&!cb_stop_requested(&stop_state);request++) {
        c.attempted[request-1]=1;
        int send_error=traced_send(&c,&c.client,controller_coid,request,0,&c.responses[request-1],(uint64_t)c.opt.timeout_ms*UINT64_C(1000000));
        c.transport_errors[request-1]=send_error;
        if(send_error||c.responses[request-1].error||c.responses[request-1].accepted!=1||
           c.responses[request-1].value!=(int32_t)(request*2+1))run_error=1;
    }
    message stop={MSG_MAGIC,sizeof(message),CMD_STOP,0,0};response stop_reply;
    uint64_t stop_timeout=((uint64_t)c.opt.drain_ms+c.opt.timeout_ms+1000u)*UINT64_C(1000000);
    /* On interruption the receive loops already leave and the controller closes
       the queue. Do not send STOP to a receiver that may have exited. */
    if(!cb_stop_requested(&stop_state)&&raw_send(controller_coid,&stop,&stop_reply,stop_timeout)){
        run_error=1;cb_stop_request(&stop_state,0);
    }
    ConnectDetach(controller_coid);
    if((err=pthread_join(c.controller_thread,NULL))){errno=err;die("join controller");}
    int telemetry_coid=-1;
    if(!cb_stop_requested(&stop_state)) {
        telemetry_coid=ConnectAttach(0,0,c.telemetry_chid,_NTO_SIDE_CHANNEL,0);
        if(telemetry_coid==-1||raw_send(telemetry_coid,&stop,&stop_reply,((uint64_t)c.opt.delay_ms+c.opt.timeout_ms+1000u)*UINT64_C(1000000))){
            run_error=1;cb_stop_request(&stop_state,0);
        }
    }
    if(telemetry_coid!=-1)ConnectDetach(telemetry_coid);
    if((err=pthread_join(c.telemetry_thread,NULL))){errno=err;die("join telemetry");}
    if(!c.controller_ok||!c.telemetry_ok||cb_stop_requested(&stop_state)||c.drain_expired||
       c.client.dropped||c.controller.dropped||c.telemetry.dropped||c.worker.dropped||
       c.controller.receive_errors||c.controller.reply_errors||c.telemetry.receive_errors||c.telemetry.reply_errors)run_error=1;
    for(uint32_t i=0;i<c.opt.requests;i++)if(c.failed[i]||c.rejected[i]||!c.completed[i]||c.sink_count[i]!=1||c.sink_value[i]!=(int32_t)(i+1))run_error=1;
    RECORD(&c.client,"run.end",0,0,run_error?"error":"ok",run_error?EIO:0,0,0);
    flush_trace(&c,&c.client);flush_trace(&c,&c.controller);flush_trace(&c,&c.telemetry);
    if(c.opt.async)flush_trace(&c,&c.worker);
    write_evidence(&c,run_error);
    ChannelDestroy(c.controller_chid);ChannelDestroy(c.telemetry_chid);cb_queue_destroy(&c.queue);
    free(c.client.events);free(c.controller.events);free(c.telemetry.events);free(c.worker.events);
    free(c.accepted);free(c.rejected);free(c.completed);free(c.failed);free(c.sink_count);free(c.sink_value);
    free(c.responses);free(c.transport_errors);free(c.attempted);
    printf("Capture saved to %s. Result: %s. Package on the host; inspect all evidence.\n",c.opt.out,run_error?"ERROR (preserved for diagnosis)":"completed");
    return run_error?1:0;
}
