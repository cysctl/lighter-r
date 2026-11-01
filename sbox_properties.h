// Cryptographic properties of a 4-bit S-Box. The functions only compute.
// They do not print and do not touch the state of the search.

#ifndef SBOX_PROPERTIES_H
#define SBOX_PROPERTIES_H

#include <array>

namespace sbox {
  // The S-Box as a lookup table. s[x] is the output for the input x.
  typedef std::array<int, 16> lut_t;

  // A 16 by 16 table such as the DDT or the LAT. t[a][b] is the entry for
  // the input difference or mask a and the output difference or mask b.
  typedef std::array<std::array<int, 16>, 16> table_t;

  // True if the S-Box is an even permutation.
  bool is_even(const lut_t &s);

  // The difference distribution table.
  table_t ddt(const lut_t &s);

  // The differential uniformity, read from the DDT.
  int differential_uniformity(const table_t &table);

  // The linear approximation table.
  table_t lat(const lut_t &s);

  // The linearity, read from the LAT.
  int linearity(const table_t &table);

  // The algebraic degree, from the truth tables of the coordinate
  // functions and the fast Moebius transform.
  // To be added later.
  // int algebraic_degree(const lut_t &s);
}

#endif
