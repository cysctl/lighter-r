#include "sbox_properties.h"

#include <algorithm>
#include <cstdlib>
#include <vector>

namespace sbox {
  bool is_even(const lut_t &s) {
    int n = s.size();

    std::vector<bool> used(n, false);
    std::vector<std::vector<int>> cycles;

    for (int start = 0; start < n; ++start) {
      if (!used[start]) {
        std::vector<int> cycle;
        int curr = start;
        while (!used[curr]) {
          used[curr] = true;
          cycle.push_back(curr);
          curr = s[curr];
        }
        cycles.push_back(cycle);
      }
    }

    int parity = 0;
    for (const auto &cycle : cycles) {
      parity += (cycle.size() - 1);
    }

    return (parity % 2) == 0;
  }

  table_t ddt(const lut_t &s) {
    int n = s.size();
    table_t ddt_table{};

    for (int dx = 0; dx < n; ++dx) {
      for (int x1 = 0; x1 < n; ++x1) {
        int x2 = x1 ^ dx;
        int dy = s[x1] ^ s[x2];
        ddt_table[dx][dy] += 1;
      }
    }

    return ddt_table;
  }

  int differential_uniformity(const table_t &table) {
    int rows = table.size();
    int cols = table[0].size();
    int diff_s = 0;

    for (int dx = 0; dx < rows; ++dx) {
      if (dx == 0) {
        continue;
      }

      for (int dy = 0; dy < cols; ++dy) {
        diff_s = std::max(diff_s, table[dx][dy]);
      }
    }

    return diff_s;
  }

  table_t lat(const lut_t &s) {
    int n = s.size();
    int m = 4;
    table_t lat_table{};

    for (int gx = 0; gx < n; ++gx) {
      for (int gy = 0; gy < n; ++gy) {
        int count = 0;

        for (int x = 0; x < n; ++x) {
          int y = s[x];
          int u = 0;
          int v = 0;

          for (int i = 0; i < m; ++i) {
            u ^= ((gx >> i) & 1) & ((x >> i) & 1);
            v ^= ((gy >> i) & 1) & ((y >> i) & 1);
          }

          if (u == v) {
            count += 1;
          }
        }

        lat_table[gx][gy] = count - n / 2;
      }
    }

    return lat_table;
  }

  int linearity(const table_t &table) {
    int rows = table.size();
    int cols = table[0].size();
    int lin_s = 0;

    for (int gx = 0; gx <  rows; ++gx) {
      for (int gy = 1; gy < cols; ++gy) {
        lin_s = std::max(lin_s, std::abs(table[gx][gy]));
      }
    }

    // |Walsh Coefficient| = 2 * |LAT|
    return 2 * lin_s;
  }

  int algebraic_degree(const lut_t &s) {
    int degree = 0;
    int n = s.size();

    for (int bit_pos = 0; bit_pos <  4; ++bit_pos) {
      // Truth tables
      std::vector<int> tts;
      for (int val : s) {
        int bit = (val >> bit_pos) & 1;
        tts.push_back(bit);
      }

      // Fast Mobius Transform
      int step = 1;
      while (step < n) {
        for (int i = 0; i < n; i += step * 2) {
          for (int j = 0; j < step; ++j) {
            tts[i + j + step] ^= tts[i + j];
          }
        }

        step *= 2;
      }

      for (int idx = 0; idx < static_cast<int>(tts.size()); ++idx) {
        // ANF Coeff
        int coeff = tts[idx];
        if (coeff == 0) {
          continue;
        }

        int weight = 0;
        for (int b = 0; b < 4; ++b) {
          weight += (idx >> b) & 1;
        }

        degree = std::max(weight, degree);
      }
    }

    return degree;
  }
}
