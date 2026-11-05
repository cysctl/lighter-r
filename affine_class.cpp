#include <array>
#include <cstdint>
#include <optional>
#include <utility>
#include <vector>

#include "representatives.hpp"

// Number of input bits of the S-Box.
constexpr int M = 4;
// Size of the S-Box.
constexpr int N = 1 << M;

SBox compose(const SBox& f, const SBox& g) {
  SBox r{};
  for (int x = 0; x < N; ++x) {
    r[x] = f[g[x]];
  }
  return r;
}

SBox inverse(const SBox& T) {
  SBox inv{};
  for (int x = 0; x < N; ++x) {
    inv[T[x]] = static_cast<std::uint8_t>(x);
  }
  return inv;
}

// All invertible 4x4 matrices over GF(2) as lookup tables.
std::vector<SBox> all_linear() {
  std::vector<SBox> result;
  result.reserve(20160);
  for (int a0 = 1; a0 < N; ++a0)
  for (int a1 = 1; a1 < N; ++a1)
  for (int a2 = 1; a2 < N; ++a2)
  for (int a3 = 1; a3 < N; ++a3) {
    const int imgs[M] = {a0, a1, a2, a3};
    SBox table{};
    unsigned seen = 0;
    for (int x = 0; x < N; ++x) {
      int v = 0;
      for (int i = 0; i< M; ++i) {
        if ((x >> i) & 1) {
          v ^= imgs[i];
        }
      }
      table[x] = static_cast<std::uint8_t>(v);
      seen |= 1u << v;
    }
    if (seen == 0xFFFFu) {
      result.push_back(table);
    }
  }
  return result;
}

bool is_linear(const SBox& T) {
  for (int x = 0; x < N; ++x) {
    for (int y = 0; y < N; ++y) {
      if ((T[x] ^ T[y]) != T[x ^ y]) {
        return false;
      }
    }
  }
  return true;
}

static const std::vector<SBox>& LIN() {
  static const std::vector<SBox> lin = all_linear();
  return lin;
}

std::optional<std::pair<SBox, SBox>> linear_equivalent(const SBox& S1, const SBox& S2) {
  const SBox S1_inv = inverse(S1);
  for (const SBox& A : LIN()) {
    SBox B = compose(S2, compose(A, S1_inv));
    if (is_linear(B)) {
      return std::make_pair(A, B);
    }
  }
  return std::nullopt;
}

std::optional<std::pair<int, int>> affine_equivalent(const SBox& S1, const SBox& S2) {
  for (int a = 0; a < N; ++a) {
    for (int b = 0; b < N; ++b) {
      SBox S1_prime{}, S2_prime{};
      for (int x = 0; x < N; ++x) {
        S1_prime[x] = static_cast<std::uint8_t>(S1[x] ^ b);
        S2_prime[x] = S2[x ^ a];
      }
      if (linear_equivalent(S1_prime, S2_prime)) {
        return std::make_pair(a, b);
      }
    }
  }
  return std::nullopt;
}
