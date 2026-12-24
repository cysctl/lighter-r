// Affine equivalence class of a 4-bit S-Box.

#ifndef AFFINE_CLASS_H
#define AFFINE_CLASS_H

#include "sbox_properties.h"

namespace sbox {
  // Finds the representative in representatives.hpp that is affine
  // equivalent to s. Returns false if there is none.
  bool affine_class(const lut_t &s, lut_t &representative);
}

#endif
