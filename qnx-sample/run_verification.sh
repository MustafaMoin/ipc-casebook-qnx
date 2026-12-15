#!/bin/sh
# Run only on the authorized QNX 8 target. This records outcomes; it cannot attest
# the target's authenticity. The host verifier inspects every positive/negative case.
set -eu
LC_ALL=C
export LC_ALL

if [ "$#" -ne 3 ]; then
    echo "Usage: sh run_verification.sh DEPLOYED_BUILD_DIR NEW_OUTPUT_PARENT SESSION_ID" >&2
    exit 2
fi
case "$(uname -s):$(uname -r)" in
    QNX:8.*) ;;
    *) echo "This suite must run on QNX 8.x. No host simulation is accepted." >&2; exit 2 ;;
esac
build_dir=$(CDPATH= cd "$1" && pwd -P)
capture_parent=$2
capture_session=$3
case "$capture_parent" in /*) ;; *) capture_parent="./$capture_parent" ;; esac
case "$capture_session" in
    ''|.|..|*[!A-Za-z0-9_.-]*) echo "Use a simple ASCII session ID." >&2; exit 2 ;;
esac
if [ "${#capture_session}" -gt 40 ]; then
    echo "Session IDs are limited to 40 characters for the scenario suffixes." >&2
    exit 2
fi
IFS= read -r capture_revision < "$build_dir/source_revision.txt"
case "$capture_revision" in
    ''|.|..|*[!A-Za-z0-9_.-]*) echo "Invalid source_revision.txt." >&2; exit 2 ;;
esac
if [ "${#capture_revision}" -gt 60 ] || [ ! -x "$build_dir/casebook_demo" ] || [ ! -f "$build_dir/build.json" ]; then
    echo "Deploy the complete recorded build (executable, build.json and source_revision.txt)." >&2
    exit 2
fi
mkdir "$capture_parent"
capture_parent=$(CDPATH= cd "$capture_parent" && pwd -P)
mkdir "$capture_parent/logs"
cp "$build_dir/casebook_demo" "$capture_parent/executed_casebook_demo"
chmod u+x "$capture_parent/executed_casebook_demo"
cp "$build_dir/build.json" "$capture_parent/build.json"
cp "$build_dir/compiler.log" "$capture_parent/compiler.log"
cp "$build_dir/source_revision.txt" "$capture_parent/source_revision.txt"
cp "$build_dir/run_verification.sh" "$capture_parent/run_verification.sh"
uname -s > "$capture_parent/target_os.txt"
uname -r > "$capture_parent/target_release.txt"
uname -m > "$capture_parent/target_architecture.txt"
uname -a > "$capture_parent/target_uname.txt"
date -u > "$capture_parent/started_utc.txt"
printf '%s\n' "$capture_session" > "$capture_parent/session_id.txt"
printf '%s\n' 'casebook.native-suite.v1' > "$capture_parent/suite_version.txt"
printf 'scenario\texit_code\texpected_exit_code\n' > "$capture_parent/results.tsv"

active_pid=
trap 'if [ -n "$active_pid" ]; then kill -TERM "$active_pid" 2>/dev/null || :; fi; exit 130' INT TERM
collection_error=0
run_case() {
    case_name=$1
    expected_exit=$2
    inject_signal=$3
    shift 3
    log_dir="$capture_parent/logs/$case_name"
    mkdir "$log_dir"
    # One actual argv element per line. This is a record, not shell input.
    printf '%s\n' "$capture_parent/executed_casebook_demo" \
        --out "$capture_parent/$case_name" --run-id "$capture_session-$case_name" \
        --session-id "$capture_session" --source-revision "$capture_revision" "$@" > "$log_dir/argv.txt"
    date -u > "$log_dir/started_utc.txt"
    "$capture_parent/executed_casebook_demo" \
        --out "$capture_parent/$case_name" --run-id "$capture_session-$case_name" \
        --session-id "$capture_session" --source-revision "$capture_revision" "$@" \
        > "$log_dir/stdout.log" 2> "$log_dir/stderr.log" &
    active_pid=$!
    # The suite imposes an outer diagnostic limit, not a real-time guarantee.
    # If it fires, preserve the log and let verification fail on missing evidence.
    (
        sleep 30
        if kill -0 "$active_pid" 2>/dev/null; then
            printf '%s\n' 'Watchdog expired after 30 seconds; sent SIGTERM.' > "$log_dir/watchdog.txt"
            kill -TERM "$active_pid" 2>/dev/null || :
            sleep 5
            kill -KILL "$active_pid" 2>/dev/null || :
        fi
    ) &
    watchdog_pid=$!
    signal_pid=
    if [ "$inject_signal" = yes ]; then
        (
            sleep 1
            printf '%s\n' 'About to send SIGTERM to the active child.' > "$log_dir/signal_attempt.txt"
            if kill -TERM "$active_pid" 2>/dev/null; then
                printf '%s\n' SIGTERM > "$log_dir/injected_signal.txt"
            else
                printf '%s\n' NOT_SENT > "$log_dir/injected_signal.txt"
            fi
        ) &
        signal_pid=$!
    fi
    if wait "$active_pid"; then actual_exit=0; else actual_exit=$?; fi
    active_pid=
    kill "$watchdog_pid" 2>/dev/null || :
    wait "$watchdog_pid" 2>/dev/null || :
    if [ -n "$signal_pid" ]; then
        # Once injection starts, let its short write finish; otherwise an early
        # application exit cancels the sleeping injector before PID reuse.
        if [ ! -f "$log_dir/signal_attempt.txt" ]; then kill "$signal_pid" 2>/dev/null || :; fi
        wait "$signal_pid" 2>/dev/null || :
    fi
    date -u > "$log_dir/finished_utc.txt"
    printf '%s\t%s\t%s\n' "$case_name" "$actual_exit" "$expected_exit" >> "$capture_parent/results.tsv"
    if [ "$actual_exit" -ne "$expected_exit" ] || [ -f "$log_dir/watchdog.txt" ] || [ ! -f "$capture_parent/$case_name/run_meta.json" ]; then
        collection_error=1
    fi
}

run_case baseline 0 no --mode baseline --requests 64 --queue-capacity 64 --delay-ms 20 --timeout-ms 1000 --drain-ms 10000
run_case async 0 no --mode async --requests 64 --queue-capacity 64 --delay-ms 20 --timeout-ms 1000 --drain-ms 10000
run_case queue-full 1 no --mode async --requests 64 --queue-capacity 1 --delay-ms 500 --timeout-ms 2000 --drain-ms 10000
run_case timeout 1 no --mode async --requests 8 --queue-capacity 8 --delay-ms 200 --timeout-ms 10 --drain-ms 2000
run_case drain-expiry 1 no --mode async --requests 32 --queue-capacity 32 --delay-ms 100 --timeout-ms 1000 --drain-ms 1
run_case interrupt 1 yes --mode async --requests 64 --queue-capacity 64 --delay-ms 100 --timeout-ms 2000 --drain-ms 10000

date -u > "$capture_parent/finished_utc.txt"
printf '%s\n' complete > "$capture_parent/suite_complete.txt"
printf '%s\n' "$collection_error" > "$capture_parent/collection_exit_code.txt"
echo "Collection finished: $capture_parent"
echo "Copy this entire directory to the host and run scripts/verify_qnx_capture.py."
echo "Expected exit codes alone do not establish valid outcomes or authentic QNX execution."
exit "$collection_error"
