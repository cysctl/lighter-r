#include "mitm.h"
#include "metrics.h"
#include "sbox_properties.h"
#include "affine_class.h"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <unistd.h>

// Only the GNU C library reports its version this way.
#ifdef __GLIBC__
#include <gnu/libc-version.h>
#endif

// The Makefile passes the commit of the source tree.
#ifndef LIGHTER_COMMIT
#define LIGHTER_COMMIT "unknown"
#endif

// State of the original tool.
extern long nodes_cmp;
extern long max_nodes;
extern string implementation_id;
extern string conf_file;
extern function_t unsorted_arrival;
extern int omp_nb_threads;

namespace bench {
  int first_only = 0;
  int metrics = 0;

  // The command line as it was given.
  static std::vector<std::string> args;

  // Number of circuit files written so far.
  static int circuits = 0;
  
  // Taken before main starts, so the wall time covers the whole run.
  static const auto started = std::chrono::steady_clock::now();
  
  void record_args(int argc, char *argv[]) {
    args.assign(argv, argv + argc);
  }

  // The target as a lookup table. Bit 15 - x of row j of the bit-sliced
  // form is bit 3 - j of s[x].
  static sbox::lut_t target_lut() {
    sbox::lut_t s{};
    for (int x = 0; x < 16; x++) {
      for (int j = 0; j < 4; j++) {
        s[x] |= ((unsorted_arrival.bit_slice[j] >> (15 - x)) & 1) << (3 - j);
      }
    }
    return s;
  }

  // A lookup table as 16 hex digits, for example C56B90AD3EF84712.
  static std::string lut_text(const sbox::lut_t &s) {
    std::string text;
    for (int x = 0; x < 16; x++) {
      text += "0123456789ABCDEF"[s[x]];
    }
    return text;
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

  // The command line with the program name only, without its folder.
  // Arguments with spaces are put in quotes.
  static std::string command_line() {
    std::string text;
    for (size_t i=0; i < args.size(); i++) {
      std::string arg = args[i];
      if (i == 0) {
        arg = arg.substr(arg.rfind('/') + 1);
      }
      if (arg.find(' ') != std::string::npos) {
        arg = "\"" + arg + "\"";
      }
      text += (i == 0 ? "" : " ") + arg;
    }
    return text;
  }

  // The first line of a file, or "unknown" if it cannot be read.
  static std::string first_line(const char *path) {
    std::ifstream file(path);
    std::string line;
    if (!std::getline(file, line) || line.empty()) {
      return "unknown";
    }
    return line;
  }

  // The value of the first line that starts with key, such as the CPU model
  // in /proc/cpuinfo. Spaces and quotes around the value are removed.
  static std::string file_value(const char *path, const std::string &key, char separator) {
    std::ifstream file(path);
    for (std::string line; std::getline(file, line);) {
      size_t at = line.find(separator);
      if (line.rfind(key, 0) != 0 || at == std::string::npos) {
        continue;
      }
      size_t begin = line.find_first_not_of(" \t\"", at + 1);
      size_t end = line.find_last_not_of(" \t\"");
      if (begin == std::string::npos || end < begin) {
        return "unknown";
      }
      return line.substr(begin, end - begin + 1);
    }
    return "unknown";
  }

  // The machine, CPU, operating system, kernel and C library. The first
  // three come from Linux files and are unknown on other systems.
  static std::string host() {
    struct utsname name;
    std::string kernel = "unknown";
    if (uname(&name) == 0) {
      kernel = std::string(name.sysname) + " " + name.release + " " + name.machine;
    }
    std::string text = first_line("/sys/devices/virtual/dmi/id/product_name") + ", "
                     + file_value("/proc/cpuinfo", "model name", ':') + ", "
                     + file_value("/etc/os-release", "PRETTY_NAME", '=') + ", "
                     + kernel;

#ifdef __GLIBC__
  text += std::string(", glibc ") + gnu_get_libc_version();
#endif
      return text;
  }

  // The current time in UTC.
  static std::string utc_now() {
    std::time_t now = std::time(nullptr);
    char text[32];
    std::strftime(text, sizeof(text), "%Y-%m-%dT%H:%M:%SZ", std::gmtime(&now));
    return text;
  }

  // Time spent on finding the affine class. It is not part of the search,
  // so the wall and CPU times in the metrics block leave it out.
  static double class_wall = 0;
  static double class_cpu = 0;

  // CPU time of the whole process so far, in seconds.
  static double cpu_seconds() {
    struct rusage usage;
    getrusage(RUSAGE_SELF, &usage);
    return usage.ru_utime.tv_sec + usage.ru_stime.tv_sec
         + (usage.ru_utime.tv_usec + usage.ru_stime.tv_usec) / 1e6;
  }

  // The affine class of the target as text. It is found only once, because
  // the search for it can take a few seconds.
  static std::string affine_class_text(const sbox::lut_t &s) {
    static std::string text;
    if (text.empty()) {
      auto wall_start = std::chrono::steady_clock::now();
      double cpu_start = cpu_seconds();
      sbox::lut_t representative{};
      bool found = sbox::affine_class(s, representative);
      text = found ? lut_text(representative) : "-";
      class_wall = std::chrono::duration<double>(std::chrono::steady_clock::now() - wall_start).count();
      class_cpu = cpu_seconds() - cpu_start;
    }
    return text;
  }

  // The metrics block that circuit files and N/A records start with.
  static std::string block(const std::string &result, const std::string &reason, const std::string &split) {
    std::chrono::duration<double> wall = std::chrono::steady_clock::now() - started;
    struct rusage usage;
    getrusage(RUSAGE_SELF, &usage);
    double cpu = usage.ru_utime.tv_sec + usage.ru_stime.tv_sec + (usage.ru_utime.tv_usec + usage.ru_stime.tv_usec) / 1e6;

    // Linux gives the peak RSS in KiB and macOS gives it in bytes.
#ifdef __APPLE__
  long peak_kib = usage.ru_maxrss / 1024;
#else
  long peak_kib = usage.ru_maxrss;
#endif

    // The times are taken first, so the search for the affine class below
    // does not count in this block either.
    double wall_s = wall.count() - class_wall;
    double cpu_s = cpu - class_cpu;
    sbox::lut_t s = target_lut();
    std::string affine = affine_class_text(s);

    std::ostringstream out;
    out << std::fixed << std::setprecision(3)
        << "// --- METRICS BEGIN ---\n"
        << "// Format version   : 1\n"
        << "// Algorithm        : " << algorithm() << "\n"
        << "// LUT              : " << lut_text(s) << "\n"
        << "// Bit-sliced       : " << bit_sliced() << "\n"
        << "// Parity           : " << (sbox::is_even(s) ? "even" : "odd") << "\n"
        << "// Diff. Uniformity : " << sbox::differential_uniformity(sbox::ddt(s)) << "\n"
        << "// Linearity        : " << sbox::linearity(sbox::lat(s)) << "\n"
        << "// Algebraic Degree : " << sbox::algebraic_degree(s) << "\n"
        << "// Affine Class     : " << affine << "\n"
        << "// Library          : " << library() << "\n"
        << "// Result           : " << result << "\n"
        << "// Reason           : " << reason << "\n"
        << "// Meeting split    : " << split << "\n"
        << "// Nodes total      : " << nodes_cmp << "\n"
        << "// Wall time (s)    : " << wall_s << "\n"
        << "// CPU time (s)     : " << cpu_s << "\n"
        << "// Peak RSS (KiB)   : " << peak_kib << "\n"
        << "// Threads          : " << omp_nb_threads << "\n"
        << "// Command line     : " << command_line() << "\n"
        << "// Build            : commit " << LIGHTER_COMMIT << ", g++ " << __VERSION__ << "\n"
        << "// Host             : " << host() << "\n"
        << "// Date (UTC)       : " << utc_now() << "\n"
        << "// --- METRICS END ---\n\n";
  return out.str();
  }

  std::string header(int cost_1, int cost_2, bool start_first) {
    if (!metrics) return "";

    std::string split = "start " + std::to_string(start_first ? cost_1 : cost_2)
                      + " + target " + std::to_string(start_first ? cost_2 : cost_1);
    return block("FOUND", "-", split);
  }

  // Runs when the tool exits. If no circuit was found, it writes an N/A
  // record and sets the exit code to 12 for the node limit of -r or to 13
  // for the cost limit of -l.
  static void after_search(){
    if(circuits > 0) return;

    bool node_limit = nodes_cmp == max_nodes;
    std::ofstream record(output_path("implementation" + implementation_id + "NA.c"));
    record << block("N/A", node_limit ? "node limit" : "cost limit", "-");
    record.close();

    // _exit sets the exit code and skips freeing the search trees.
    std::cout.flush();
    std::fflush(nullptr);
    _exit(node_limit ? 12 : 13);
  }

  void before_search() {
    if (metrics && omp_nb_threads != 1) {
      std::cerr << "warning: with -p " << omp_nb_threads
                << " the circuits and node counts may differ from run to run.\n";
    }
    if (metrics) {
      std::atexit(after_search);
    }
  }
  
  void after_circuit() {
    circuits++;
    if (!first_only) return;

    // Stop right after the first circuit. _exit skips freeing the search
    // trees, which can take a long time for millions of nodes.
    std::cout.flush();
    std::fflush(nullptr);
    _exit(0);
  }

  std::string output_path(const std::string &name) {
    // A folder that cannot be written to is skipped, so the circuit is
    // never lost.
    struct stat info;
    if (stat("outputs", &info) == 0 && S_ISDIR(info.st_mode) && access("outputs", W_OK) == 0) {
      return "outputs/" + name;
    }
    return name;
  }
}
