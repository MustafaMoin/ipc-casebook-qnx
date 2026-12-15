# Native targets must be selected from this installation's `qcc -V` output.
QCC ?= qcc
TARGET ?=
HOST_CC ?= cc
CFLAGS ?= -std=c11 -D_QNX_SOURCE=1 -Wall -Wextra -O2 -g

.PHONY: all targets host-test clean
all: build/casebook_demo

targets:
	$(QCC) -V

build:
	mkdir -p build

build/casebook_demo: casebook_demo.c queue.c queue.h stop.h | build
	@test -n "$(TARGET)" || (echo "Set TARGET to a target listed by qcc -V, e.g. gcc_ntox86_64 if installed."; exit 2)
	$(QCC) -V$(TARGET) $(CFLAGS) casebook_demo.c queue.c -o $@

# This is a portable queue test only; it does not compile casebook_demo.c.
host-test: | build
	$(HOST_CC) -std=c11 -Wall -Wextra -Werror -pthread queue.c queue_host_test.c -o build/queue_host_test
	./build/queue_host_test

clean:
	rm -f build/casebook_demo build/queue_host_test
