#include "rgba_copy.h"

#include <cassert>
#include <vector>

// Project source coordinates into the destination, independent of the renderer's inverse mapping.
static void check(int width, int height, int rotation, int padding) {
  const bool swap = rotation == 90 || rotation == 270;
  const int w = swap ? height : width, h = swap ? width : height;
  const int pitch = (w + padding) * 4;
  const int stride = (width * 4 + 63) / 64 * 64;
  std::vector<uint8_t> src(stride * height, 0xcc), out(pitch * h, 0xee);
  auto expected = out;
  for (int y = 0; y < height; ++y) {
    for (int x = 0; x < width; ++x) {
      int dx = x, dy = y;
      if (rotation == 90) { dx = height - 1 - y; dy = x; }
      if (rotation == 180) { dx = width - 1 - x; dy = height - 1 - y; }
      if (rotation == 270) { dx = y; dy = width - 1 - x; }
      const uint32_t value = 0xff000000 + y * width + x;
      memcpy(src.data() + y * stride + x * 4, &value, 4);
      memcpy(expected.data() + dy * pitch + dx * 4, &value, 4);
    }
  }
  assert(rgba::fits(w, h, rotation, src.size()));
  assert(!rgba::fits(w, h, rotation, src.size() - 1));
  rgba::copy(src.data(), out.data(), pitch, w, h, rotation);
  assert(out == expected);
}

int main() {
  for (int rotation : {0, 90, 180, 270}) {
    for (int padding : {0, 7}) {
      for (int w : {1, 3, 15, 16, 17, 63, 64, 65}) {
        for (int h : {1, 15, 16, 17, 33}) check(w, h, rotation, padding);
      }
      check(854, 480, rotation, padding);
      check(1280, 720, rotation, padding);
    }
  }
  assert(!rgba::fits(0, 8, 0, 1024));
  assert(!rgba::fits(8, -1, 0, 1024));
  assert(!rgba::fits(8, 8, 45, 1024));
  assert(!rgba::fits(INT32_MAX, 1, 0, INT64_MAX));
  assert(!rgba::fits(1, INT32_MAX, 0, INT64_MAX));
}
