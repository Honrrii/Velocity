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
#include <limits>
#include <new>
#include <optional>
#include <type_traits>
#include <utility>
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
//
// V001_UNCOUNTED (build.sh --uncounted; ADR-0003 section 3.2) compiles the
// counter updates out of the allocators, to bound the cost of the
// instrumentation. Such builds cannot validate peaks or allocation counts;
// they are supplementary evidence only and never enter the RQ1 gate. All
// other builds leave the macro undefined, so their code is unaffected.
#ifndef V001_UNCOUNTED
#define V001_UNCOUNTED 0
#endif
inline constexpr bool kAccounting = !V001_UNCOUNTED;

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
#if !V001_UNCOUNTED
        TempStats& s = temp_stats();
        s.current += n * sizeof(T);
        if (s.current > s.peak) s.peak = s.current;
        ++s.allocations;
#endif
        return p;
    }
    void deallocate(T* p, std::size_t n) noexcept {
#if !V001_UNCOUNTED
        temp_stats().current -= n * sizeof(T);
#endif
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

// Versions A+ and B (ADR-0003, Proposed): the same counting allocator, but
// elements are default-initialized instead of value-initialized, so
// TempVecNoInit<float>(n) does not zero-fill. This is legal only because every
// element is written before it is read; correctness runs check that with
// poisoned allocations (harness.cpp, --poison). Version A does not use this.
template <class T>
struct DefaultInitAllocator : CountingAllocator<T> {
    using value_type = T;
    DefaultInitAllocator() noexcept = default;
    template <class U>
    DefaultInitAllocator(const DefaultInitAllocator<U>&) noexcept {}
    template <class U>
    struct rebind {
        using other = DefaultInitAllocator<U>;
    };

    template <class U>
    void construct(U* p) noexcept(std::is_nothrow_default_constructible_v<U>) {
        ::new (static_cast<void*>(p)) U;  // default-initialization: no zero-fill for float
    }
    template <class U, class... Args>
    void construct(U* p, Args&&... args) {
        ::new (static_cast<void*>(p)) U(std::forward<Args>(args)...);
    }
    template <class U>
    bool operator==(const DefaultInitAllocator<U>&) const noexcept { return true; }
};

template <class T>
using TempVecNoInit = std::vector<T, DefaultInitAllocator<T>>;

template <class T>
void release(TempVecNoInit<T>& v) { TempVecNoInit<T>().swap(v); }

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

// K1 vertical sum and normalization for one output row. Horizontal-sum rows
// are stored in `slots` rows of w_out floats starting at `base`. The k rows
// summed are slots first_slot, first_slot + 1, ..., wrapping from slots - 1 to
// 0. Version A passes slots = H and first_slot = y (a full image; the wrap
// never happens); version B (V-004) is to pass slots = k and first_slot = y % k
// (a ring buffer). The wrap is a compare per row of hs, not a division
// (owner review of PR #3, item 6). Requires first_slot < slots and k <= slots.
// dst is the output row and is used as the accumulator:
// dst[x] = (((0 + hs[y][x]) + hs[y+1][x]) + ... + hs[y+k-1][x]) / norm.
inline void k1_vsum_row(const float* base, std::size_t slots, std::size_t first_slot, int k,
                        std::size_t w_out, float norm, float* dst) {
    for (std::size_t x = 0; x < w_out; ++x) dst[x] = 0.0f;
    std::size_t slot = first_slot;
    for (int dy = 0; dy < k; ++dy) {
        const float* src = base + slot * w_out;
        for (std::size_t x = 0; x < w_out; ++x) dst[x] += src[x];
        if (++slot == slots) slot = 0;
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

// ---------------------------------------------------------------- version B helpers (ADR-0003)
//
// Element-level K2 operations with exactly the expressions of the row helpers
// above, for the fused per-row computation of version B. The row helpers are
// left untouched so that version A's object code does not change; selftest
// checks that the fused helper equals the unfused chain bitwise.

inline float k2_blur_y_elem(float a, float b, float c) { return ((a + 2.0f * b) + c) * kK2Scale; }
inline float k2_affine_elem(float v) { return v * kK2Gain + kK2Bias; }
inline float k2_lane_combine(const float* l) { return ((l[0] + l[1]) + (l[2] + l[3])) + ((l[4] + l[5]) + (l[6] + l[7])); }

// Version B's fused K2 row: for x in [0, n), v = affine(blur_y(r0[x], r1[x],
// r2[x])) goes to lane x % 8, with the same lane order and combine as
// k2_row_sum. Equals k2_row_sum(affine_row(blur_y_row(r0, r1, r2))) bitwise,
// without the two row temporaries.
inline float k2_fused_row_sum(const float* r0, const float* r1, const float* r2, std::size_t n) {
    float l[kK2Lanes] = {0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
    std::size_t x = 0;
    for (; x + kK2Lanes <= n; x += kK2Lanes)
        for (int j = 0; j < kK2Lanes; ++j) l[j] += k2_affine_elem(k2_blur_y_elem(r0[x + j], r1[x + j], r2[x + j]));
    for (int j = 0; x + j < n; ++j) l[j] += k2_affine_elem(k2_blur_y_elem(r0[x + j], r1[x + j], r2[x + j]));
    return k2_lane_combine(l);
}

// Slot bookkeeping for a ring of `slots` rows (version B). At output step y,
// slot at(i) holds the stage row for input row y + i (0 <= i < slots), first
// is at(0) and newest is at(slots - 1). Before step y's reads, the caller
// writes input row y + slots - 1 into newest; that slot last held input row
// y - 1, whose last reader was output row y - 1, so the overwrite is safe.
// The prologue fills slots 0 .. slots-2 with input rows 0 .. slots-2.
// advance() moves to step y + 1. No division: wrap-around is a compare.
// selftest audits this schedule (owner requirement: overwrite safety).
struct RingCursor {
    std::size_t slots, first, newest;
    explicit RingCursor(std::size_t n) : slots(n), first(0), newest(n - 1) {}
    std::size_t at(std::size_t i) const {
        const std::size_t s = first + i;
        return s >= slots ? s - slots : s;
    }
    void advance() {
        if (++first == slots) first = 0;
        if (++newest == slots) newest = 0;
    }
};

// ---------------------------------------------------------------- checked arithmetic
//
// Owner review of PR #3, item 4: every size derived from user-supplied
// dimensions is computed with overflow checks before anything is allocated or
// indexed. A byte count is valid only if it also fits in std::ptrdiff_t, the
// largest object size std::vector and pointer arithmetic can address.

inline std::optional<std::size_t> checked_mul(std::size_t a, std::size_t b) {
    if (a != 0 && b > std::numeric_limits<std::size_t>::max() / a) return std::nullopt;
    return a * b;
}

inline std::optional<std::size_t> checked_add(std::size_t a, std::size_t b) {
    if (b > std::numeric_limits<std::size_t>::max() - a) return std::nullopt;
    return a + b;
}

// Bytes of n floats, or nullopt if that overflows or exceeds PTRDIFF_MAX.
inline std::optional<std::size_t> float_bytes(std::size_t n) {
    const auto b = checked_mul(n, sizeof(float));
    if (!b || *b > static_cast<std::size_t>(std::numeric_limits<std::ptrdiff_t>::max())) return std::nullopt;
    return b;
}

// ---------------------------------------------------------------- analytic peaks (PLAN.md section 3)
//
// nullopt means the dimensions are invalid (window larger than the image, K2
// smaller than 3 x 3, an unknown version) or a size overflows.

inline std::optional<std::size_t> k1_peak_temp_bytes(char version, std::size_t h, std::size_t w, int radius) {
    if (radius < 0 || (version != 'A' && version != 'B')) return std::nullopt;
    const auto k2 = checked_mul(2, static_cast<std::size_t>(radius));
    const auto k = k2 ? checked_add(*k2, 1) : std::nullopt;
    if (!k || *k > h || *k > w) return std::nullopt;
    const std::size_t w_out = w - *k + 1;
    const auto n = checked_mul(version == 'A' ? h : *k, w_out);
    return n ? float_bytes(*n) : std::nullopt;
}

inline std::optional<std::size_t> k2_peak_temp_bytes(char version, std::size_t h, std::size_t w) {
    if (h < 3 || w < 3 || (version != 'A' && version != 'B')) return std::nullopt;
    const std::size_t w_out = w - 2;
    const auto rows = version == 'A' ? checked_add(h, h - 2) : std::optional<std::size_t>(3);
    const auto n = rows ? checked_mul(*rows, w_out) : std::nullopt;
    return n ? float_bytes(*n) : std::nullopt;
}

// Temporary allocations per call (ADR-0003 section 1; checked on every call).
inline std::size_t expected_temp_allocations(bool k1, char plan) { return k1 ? 1 : (plan == 'A' ? 3 : 1); }

// ---------------------------------------------------------------- kernels (kernels_a.cpp, kernels_aplus.cpp, kernels_b.cpp)

// K1 version A. in: h x w row-major; out: (h-k+1) x (w-k+1). Requires
// k = 2*radius + 1 <= min(h, w), h*w*4 bytes addressable (the harness checks
// this with the functions above before calling), and in, out disjoint.
void k1_a(const float* in, std::size_t h, std::size_t w, int radius, float* out);

// K2 version A. in: h x w; row_sums: h-2 values. Returns the total. Requires
// h >= 3, w >= 3, the peak size representable (checked by the harness), and
// in, row_sums disjoint.
float k2_a(const float* in, std::size_t h, std::size_t w, float* row_sums);

// Version A+ (ADR-0003): identical to A except that temporaries are
// default-initialized (no zero-fill). Same preconditions as A.
void k1_aplus(const float* in, std::size_t h, std::size_t w, int radius, float* out);
float k2_aplus(const float* in, std::size_t h, std::size_t w, float* row_sums);

// Version B (PLAN.md section 1, ADR-0003): rolling buffers. K1 keeps k rows of
// horizontal sums; K2 keeps 3 rows of s1 and fuses blur, affine and lane sums
// per output row. Same operation order as A; same preconditions as A.
void k1_b(const float* in, std::size_t h, std::size_t w, int radius, float* out);
float k2_b(const float* in, std::size_t h, std::size_t w, float* row_sums);

}  // namespace v001
