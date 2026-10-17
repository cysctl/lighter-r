// Benchmark options added to LIGHTER-R. Each one is off by default, so the
// tool behaves exactly like the original unless a new option is given.

#ifndef METRICS_H
#define METRICS_H

#include <string>

namespace bench {
  // Set to 1 by --first-only.
  extern int first_only;

  // Set to 1 by --metrics.
  extern int metrics;
  
  // Keeps the command line before getopt reorders it.
  void record_args(int argc, char *argv[]);

  // Called once after the options are read and before the search starts.
  // With --metrics it also arranges fro an N/A record when no circuit is
  // found.
  void before_search();
  
  // The metrics block for the top of a circuit file, or an empty string
  // without --metrics. cost_1 and cost_2 are the two halves of the circuit
  // as the tool prints them. start_first tells if cost_1 comes from the
  // start side of the search.
  std::string header(int cost_1, int cost_2, bool start_first);

  // Called right after a circuit file is written and closed.
  void after_circuit();

  // The path of a circuit file. It is inside the outputs folder when the
  // current folder has one, otherwise the file stays where the original
  // tool writes it.
  std::string output_path(const std::string &name);
}

#endif
