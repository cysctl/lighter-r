// Affine equivalence class of a 4-bit S-Box.

#ifndef AFFINE_CLASS_H
#define AFFINE_CLASS_H

#include "sbox_properties.h"

namespace sbox {
  // The position of the representative in representatives.hpp that is
  // affine equivalent to s, or -1 if there is none.
  int affine_class(const lut_t &s);
}

#endif
