#include "metrics.h"

#include <cstdio>
#include <iostream>
#include <unistd.h>

namespace bench {
  int first_only = 0;

  void after_circuit() {
    if (!first_only) return;

    // Stop right after the first circuit. _exit skips freeing the search
    // trees, which can take a long time for millions of nodes.
    std::cout.flush();
    std::fflush(nullptr);
    _exit(0);
  }
}
