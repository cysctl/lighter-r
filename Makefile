CC=g++ -fopenmp
CFLAGS= -std=c++14 -O3 -Wall -Wextra -pedantic -Wno-unused-variable -Wno-unused-result
LDFLAGS=
EXEC=non-lin-search

# Commit of the source tree for the metrics header. A trailing -dirty means
# that the tree had changes that were not committed.
COMMIT ?= $(shell git describe --always --dirty --match=NONE --abbrev=12 2>/dev/null || echo unknown)

all: $(EXEC)

non-lin-search: main.o mitm.o bool_op.o string_bool_op.o utils.o impl_info.o metrics.o sbox_properties.o affine_class.o
	$(CC) -o $@ $^ $(LDFLAGS)

main.o: main.cpp mitm.h metrics.h
	$(CC) -o $@ -c $< $(CFLAGS)

mitm.o: mitm.cpp mitm.h
	$(CC) -o $@ -c $< $(CFLAGS)

bool_op.o: bool_op.cpp mitm.h
	$(CC) -o $@ -c $< $(CFLAGS)

string_bool_op.o: string_bool_op.cpp mitm.h
	$(CC) -o $@ -c $< $(CFLAGS)

utils.o: utils.cpp mitm.h
	$(CC) -o $@ -c $< $(CFLAGS)

impl_info.o: impl_info.cpp mitm.h metrics.h
	$(CC) -o $@ -c $< $(CFLAGS)

# Built on every make, so the commit in the header is never out of date.
metrics.o: metrics.cpp metrics.h mitm.h sbox_properties.h affine_class.h FORCE
	$(CC) -o $@ -c $< $(CFLAGS) -DLIGHTER_COMMIT=\"$(COMMIT)\"

sbox_properties.o: sbox_properties.cpp sbox_properties.h
	$(CC) -o $@ -c $< $(CFLAGS)

affine_class.o: affine_class.cpp affine_class.h sbox_properties.h representatives.hpp
	$(CC) -o $@ -c $< $(CFLAGS) -std=c++17

FORCE:

.PHONY: FORCE

clean:
	rm -rf *.o

mrproper: clean
	rm -rf $(EXEC)
	rm test

check:
	gcc test.c -o test && ./test
