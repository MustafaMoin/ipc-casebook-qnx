#!/bin/sh
# Run ON the QNX target, after native compilation and deployment.
# Runtime results are not yet verified by the authors. No SDK is redistributed.
set -eu
if [ "$#" -ne 4 ]; then
    echo "Usage: sh run_pair.sh /absolute/path/casebook_demo NEW_OUTPUT_PARENT SESSION_ID SOURCE_REVISION" >&2
    exit 2
fi
demo_binary=$1
capture_parent=$2
capture_session=$3
capture_revision=$4
mkdir "$capture_parent"
"$demo_binary" --mode baseline --out "$capture_parent/baseline" --run-id "${capture_session}-baseline" --session-id "$capture_session" --source-revision "$capture_revision" --requests 64 --queue-capacity 64 --delay-ms 20 --timeout-ms 1000 --drain-ms 10000
"$demo_binary" --mode async --out "$capture_parent/async" --run-id "${capture_session}-async" --session-id "$capture_session" --source-revision "$capture_revision" --requests 64 --queue-capacity 64 --delay-ms 20 --timeout-ms 1000 --drain-ms 10000
echo "Both captures completed. Copy the two directories to the host and package them separately."
