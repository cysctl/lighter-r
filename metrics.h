// Benchmark options added to LIGHTER-R. Each one is off by default, so the
// too beahves exactly like the original unless a new option is given.

#ifndef METRICS_H
#define METRICS_H

namespace bench {
  // Set to 1 by --first-only.
  extern int first_only;

  // Called right after a circuit file is written and closed.
  void after_circuit();
}

#endif
