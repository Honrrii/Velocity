// Experiment V-001 C++ harness: shared definitions (task V-003).
//
// Executable form of experiments/V-001/PLAN.md for C++. The bit-exact oracle is
// experiments/V-001/reference.py; check.py compares this harness against it.
//
// Numeric policy (PLAN.md section 4, ADR-0002 Proposed): binary32 everywhere,
// round-to-nearest-even, no FTZ/DAZ, built with -ffp-contract=off and
// -fno-fast-math, fixed per-output operation order. Plain portable C++20: no
// intrinsics, no __restrict, no threads.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <new>
#include <vector>

namespace v001 {

// ---------------------------------------------------------------- inputs

// SplitMix64 (Steele, Lea & Flood 2014). Same constants and output as
// reference.splitmix64; checked against the Rosetta Code vector in the tests.
struct SplitMix64 {
    std::uint64_t state;
    explicit SplitMix64(std::uint64_t seed) : state(seed) {}
    std::uint64_t next() {
        state += 0x9E3779B97F4A7C15ULL;
        std::uint64_t z = state;
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        return z ^ (z >> 31);
    }
};

// Top 24 bits as a multiple of 2^-24 in [0, 1): exact in binary32.
// The int -> float conversion is exact because the value is < 2^24.
inline float unit_value(std::uint64_t z) {
    return static_cast<float>(z >> 40) * 0x1p-24f;
}

inline std::uint32_t bits_of(float v) {
    std::uint32_t b;
    std::memcpy(&b, &v, sizeof b);
    return b;
}

// ---------------------------------------------------------------- temporary-byte accounting

// Counters for live temporary bytes. Single-threaded by design (PLAN.md
// section 0, rule 1). Input and output buffers are NOT counted: the harness
// allocates them with the default allocator.
struct TempStats {
    std::size_t current = 0;
    std::size_t peak = 0;
    std::size_t allocations = 0;
};

inline TempStats& temp_stats() {
    static TempStats stats;
    return stats;
}

inline void reset_temp_stats() { temp_stats() = TempStats{}; }

// std::vector allocator that records current and peak live bytes. Kernels
// allocate every temporary through TempVec, so the harness can check the
// measured peak against the PLAN.md section 3 formula.
template <class T>
struct CountingAllocator {
    using value_type = T;
    CountingAllocator() noexcept = default;
    template <class U>
    CountingAllocator(const CountingAllocator<U>&) noexcept {}

    T* allocate(std::size_t n) {
        T* p = std::allocator<T>{}.allocate(n);
        TempStats& s = temp_stats();
        s.current += n * sizeof(T);
        if (s.current > s.peak) s.peak = s.current;
        ++s.allocations;
        return p;
    }
    void deallocate(T* p, std::size_t n) noexcept {
        temp_stats().current -= n * sizeof(T);
        std::allocator<T>{}.deallocate(p, n);
    }
    template <class U>
    bool operator==(const CountingAllocator<U>&) const noexcept { return true; }
};

template <class T>
using TempVec = std::vector<T, CountingAllocator<T>>;

// Release a temporary's storage now (idiomatic early free in a staged program).
template <class T>
void release(TempVec<T>& v) { TempVec<T>().swap(v); }

// ---------------------------------------------------------------- row helpers
//
// Each helper computes one row of one stage with exactly the operation order
// of PLAN.md section 1. Loops run over x innermost (rule 2 of section 0 allows
// this: every output element still sees the specified sequence of rounded
// operations). Version A (kernels_a.cpp) and the future version B (V-004) are
// meant to call the same helpers, so that the only A/B difference is the
// memory plan and loop structure across rows, not the per-row code.

// K1 horizontal window sums: dst[x] = ((0 + row[x]) + row[x+1]) + ... + row[x+k-1].
inline void k1_hsum_row(const float* row, std::size_t w_out, int k, float* dst) {
    for (std::size_t x = 0; x < w_out; ++x) dst[x] = 0.0f;
    for (int dx = 0; dx < k; ++dx) {
        const float* src = row + dx;
        for (std::size_t x = 0; x < w_out; ++x) dst[x] += src[x];
    }
}

// The K1 divisor (float)(k*k), computed in 64-bit integers first (PLAN.md
// section 1; a 32-bit int overflows for k >= 46341). Rounded for k >= 4097.
inline float k1_divisor(int k) {
    return static_cast<float>(static_cast<std::int64_t>(k) * static_cast<std::int64_t>(k));
}

// K1 vertical sum and normalization for output row y. Horizontal-sum rows are
// stored in `slots` rows of w_out floats starting at `base`; input row y + dy
// is in slot (y + dy) % slots. Version A passes slots = H (a full image, no
// wrap-around); version B (V-004) passes slots = k (a ring buffer). dst is the
// output row and is used as the accumulator:
// dst[x] = (((0 + hs[y][x]) + hs[y+1][x]) + ... + hs[y+k-1][x]) / norm.
inline void k1_vsum_row(const float* base, std::size_t slots, std::size_t y, int k,
                        std::size_t w_out, float norm, float* dst) {
    for (std::size_t x = 0; x < w_out; ++x) dst[x] = 0.0f;
    for (int dy = 0; dy < k; ++dy) {
        const float* src = base + ((y + static_cast<std::size_t>(dy)) % slots) * w_out;
        for (std::size_t x = 0; x < w_out; ++x) dst[x] += src[x];
    }
    for (std::size_t x = 0; x < w_out; ++x) dst[x] /= norm;
}

inline constexpr float kK2Gain = 1.5f;
inline constexpr float kK2Bias = -0.25f;
inline constexpr float kK2Scale = 0.0625f;  // 1/16, exact
inline constexpr int kK2Lanes = 8;

// K2 horizontal blur: dst[x] = (row[x] + 2*row[x+1]) + row[x+2].
inline void k2_blur_x_row(const float* row, std::size_t w_out, float* dst) {
    for (std::size_t x = 0; x < w_out; ++x) dst[x] = (row[x] + 2.0f * row[x + 1]) + row[x + 2];
}

// K2 vertical blur: dst[x] = ((r0[x] + 2*r1[x]) + r2[x]) * 1/16.
inline void k2_blur_y_row(const float* r0, const float* r1, const float* r2, std::size_t w_out, float* dst) {
    for (std::size_t x = 0; x < w_out; ++x) dst[x] = ((r0[x] + 2.0f * r1[x]) + r2[x]) * kK2Scale;
}

// K2 affine map, two roundings (no FMA: requires -ffp-contract=off).
inline void k2_affine_row(const float* src, std::size_t w_out, float* dst) {
    for (std::size_t x = 0; x < w_out; ++x) dst[x] = src[x] * kK2Gain + kK2Bias;
}

// K2 row sum: element x goes to lane x % 8; each lane starts at +0 and adds in
// increasing x; lanes combine as ((l0+l1)+(l2+l3)) + ((l4+l5)+(l6+l7)).
inline float k2_row_sum(const float* p, std::size_t n) {
    float l[kK2Lanes] = {0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
    std::size_t x = 0;
    for (; x + kK2Lanes <= n; x += kK2Lanes)
        for (int j = 0; j < kK2Lanes; ++j) l[j] += p[x + j];
    for (int j = 0; x + j < n; ++j) l[j] += p[x + j];
    return ((l[0] + l[1]) + (l[2] + l[3])) + ((l[4] + l[5]) + (l[6] + l[7]));
}

// ---------------------------------------------------------------- analytic peaks (PLAN.md section 3)

inline std::size_t k1_peak_temp_bytes(char version, std::size_t h, std::size_t w, int radius) {
    const std::size_t k = 2 * static_cast<std::size_t>(radius) + 1;
    const std::size_t w_out = w - k + 1;
    return (version == 'A' ? h : k) * w_out * sizeof(float);
}

inline std::size_t k2_peak_temp_bytes(char version, std::size_t h, std::size_t w) {
    const std::size_t w_out = w - 2;
    return (version == 'A' ? (h + (h - 2)) : 3) * w_out * sizeof(float);
}

// ---------------------------------------------------------------- kernels (kernels_a.cpp)

// K1 version A. in: h x w row-major; out: (h-k+1) x (w-k+1). Requires
// k = 2*radius + 1 <= min(h, w). in and out must not overlap.
void k1_a(const float* in, std::size_t h, std::size_t w, int radius, float* out);

// K2 version A. in: h x w; row_sums: h-2 values. Returns the total. Requires
// h >= 3 and w >= 3. in and row_sums must not overlap.
float k2_a(const float* in, std::size_t h, std::size_t w, float* row_sums);

}  // namespace v001
