#include "mitm.h"
#include "metrics.h"

#include <cstdio>
#include <iostream>
#include <sstream>
#include <unistd.h>

// State of the original tool.
extern long nodes_cmp;
extern string implementation_id;
extern string conf_file;
extern function_t unsorted_arrival;

namespace bench {
  int first_only = 0;
  int metrics = 0;

  // The comamnd line as it was given.
  static std::vector<std::string> args;

  void record_args(int argc, char *argv[]) {
    args.assign(argv, argv + argc);
  }

  // The last value of -o, which getopt also takes. It is a LUT only when
  // it has 16 characters, otherwise the target was given bit-sliced.
  static std::string lut() {
    std::string value;
    for(size_t i = 1; i < args.size(); i++){
      if (args[i] == "-o" && i + 1 < args.size()) {
        value = args[i + 1];
      }
      else if (args[i].rfind("-o", 0) == 0 && args[i].size() > 2) {
        value = args[i].substr(2);
      }
    }
    return value.size() == 16 ? value : "-";
  }

  // The -s label without the underscores that the tool adds around it.
  static std::string algorithm() {
    std::string id = implementation_id;
    if (!id.empty() && id.front() == '_') id.erase(0, 1);
    if (!id.empty() && id.back() == '_') id.pop_back();
    return id.empty() ? "-" : id;
  }

  // The library file name without folder and extension, as in the
  // "Logic Library" line of the original output.
  static std::string library() {
    size_t begin = conf_file.rfind('/');
    begin = (begin == std::string::npos) ? 0 : begin + 1;
    size_t end = conf_file.rfind('.');
    if (end == std::string::npos || end < begin) end = conf_file.size();
    return conf_file.substr(begin, end - begin);
  }

  // The target as the tool stores it, without the trailing space.
  static std::string bit_sliced() {
    std::string text = unsorted_arrival.to_string();
    while (!text.empty() && text.back() == ' ') {
      text.pop_back();
    }
    return text;
  }

  std::string header(int cost_1, int cost_2, bool start_first) {
    if (!metrics) return "";

    std::ostringstream out;
    out << "// --- METRICS BEGIN ---\n"
        << "// Format version   : 1\n"
        << "// Algorithm        : " << algorithm() << "\n"
        << "// LUT              : " << lut() << "\n"
        << "// Bit-sliced       : " << bit_sliced() << "\n"
        << "// Library          : " << library() << "\n"
        << "// Result           : FOUND\n"
        << "// Meeting split    : start " << (start_first ? cost_1 : cost_2)
        << " + target " << (start_first ? cost_2 : cost_1) << "\n"
        << "// Nodes total      : " << nodes_cmp << "\n"
        << "// --- METRICS END ---\n";
    return out.str();
  }
  
  void after_circuit() {
    if (!first_only) return;

    // Stop right after the first circuit. _exit skips freeing the search
    // trees, which can take a long time for millions of nodes.
    std::cout.flush();
    std::fflush(nullptr);
    _exit(0);
  }
}
