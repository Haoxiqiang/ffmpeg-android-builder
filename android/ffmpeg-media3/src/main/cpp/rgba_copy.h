#pragma once

#include <algorithm>
#include <cstdint>
#include <cstring>

#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

namespace rgba {

// swscale writes to 64-byte aligned rows, including for cropped frames.
inline int stride(int width) {
  return (width * 4 + 63) & ~63;
}

// Width and height describe the rotated window. The decoder owns an unrotated buffer.
inline bool fits(int width, int height, int rotation, int64_t capacity) {
  if (width <= 0 || height <= 0 ||
      (rotation != 0 && rotation != 90 && rotation != 180 && rotation != 270)) return false;
  const bool transpose = rotation == 90 || rotation == 270;
  const int columns = transpose ? height : width;
  const int rows = transpose ? width : height;
  return columns <= (INT32_MAX - 63) / 4 &&
         static_cast<int64_t>(stride(columns)) * rows <= std::min<int64_t>(capacity, INT32_MAX);
}

#ifdef __ARM_NEON
// Four adjacent RGBA pixels are four lanes. Load whole rows before transposing.
inline uint32x4_t load4(const uint8_t* p) {
  return vreinterpretq_u32_u8(vld1q_u8(p));
}

inline void store4(uint8_t* p, uint32x4_t pixels) {
  vst1q_u8(p, vreinterpretq_u8_u32(pixels));
}

inline void transpose4(const uint8_t* src, size_t stride, uint8_t* dst, size_t pitch, bool clockwise) {
  auto a = load4(src);
  auto b = load4(src + stride);
  auto c = load4(src + 2 * stride);
  auto d = load4(src + 3 * stride);
  // Clockwise reverses source rows, counterclockwise reverses output rows.
  const auto ab = clockwise ? vtrnq_u32(d, c) : vtrnq_u32(a, b);
  const auto cd = clockwise ? vtrnq_u32(b, a) : vtrnq_u32(c, d);
  store4(dst + (clockwise ? 0 : 3 * pitch),
         vcombine_u32(vget_low_u32(ab.val[0]), vget_low_u32(cd.val[0])));
  store4(dst + (clockwise ? pitch : 2 * pitch),
         vcombine_u32(vget_low_u32(ab.val[1]), vget_low_u32(cd.val[1])));
  store4(dst + (clockwise ? 2 * pitch : pitch),
         vcombine_u32(vget_high_u32(ab.val[0]), vget_high_u32(cd.val[0])));
  store4(dst + (clockwise ? 3 * pitch : 0),
         vcombine_u32(vget_high_u32(ab.val[1]), vget_high_u32(cd.val[1])));
}
#endif

inline void copy(const uint8_t* source, uint8_t* target, size_t pitch,
                 int width, int height, int rotation) {
  const size_t rowBytes = stride(rotation == 90 || rotation == 270 ? height : width);
  if (rotation == 0) {
    const size_t visible = width * 4;
    if (pitch == visible && rowBytes == visible) {
      memcpy(target, source, visible * height);
    } else {
      for (int y = 0; y < height; ++y) {
        memcpy(target + y * pitch, source + y * rowBytes, visible);
      }
    }
    return;
  }
  if (rotation == 180) {
    for (int y = 0; y < height; ++y) {
      const uint8_t* row = source + (height - 1 - y) * rowBytes;
      int x = 0;
#ifdef __ARM_NEON
      for (; x + 4 <= width; x += 4) {
        auto pairs = vrev64q_u32(load4(row + (width - 4 - x) * 4));
        store4(target + y * pitch + x * 4, vextq_u32(pairs, pairs, 2));
      }
#endif
      for (; x < width; ++x) {
        memcpy(target + y * pitch + x * 4, row + (width - 1 - x) * 4, 4);
      }
    }
    return;
  }

  // Reuse the same cache lines across adjacent columns of the source.
  constexpr int tile = 16;
  for (int top = 0; top < height; top += tile) {
    for (int left = 0; left < width; left += tile) {
      const int bottom = std::min(top + tile, height);
      const int right = std::min(left + tile, width);
      int first = left;
#ifdef __ARM_NEON
      if (bottom - top == tile) {
        for (; first + 4 <= right; first += 4) {
          for (int y = top; y < bottom; y += 4) {
            const int sx = rotation == 90 ? y : height - 4 - y;
            const int sy = rotation == 90 ? width - 4 - first : first;
            transpose4(source + sy * rowBytes + sx * 4, rowBytes,
                       target + y * pitch + first * 4, pitch, rotation == 90);
          }
        }
      }
#endif
      if (first == right) continue;
      for (int y = top; y < bottom; ++y) {
        const int sx = rotation == 90 ? y : height - 1 - y;
        const uint8_t* column = source + sx * 4;
        uint8_t* row = target + y * pitch;
        for (int x = first; x < right; ++x) {
          const int sy = rotation == 90 ? width - 1 - x : x;
          memcpy(row + x * 4, column + sy * rowBytes, 4);
        }
      }
    }
  }
}

}  // namespace rgba
