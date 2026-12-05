// Experiment V-001, version A+ of K1 and K2 (task V-004, ADR-0003 Proposed).
//
// A copy of kernels_a.cpp in which every temporary is a TempVecNoInit (the
// default-initializing counting allocator) instead of a TempVec, so nothing is
// zero-filled. Stages, loop structure, row helpers, allocation and release
// points are identical to version A. tests/test_v004_aplus_b.py checks that
// this file equals kernels_a.cpp after renaming the vector type and the two
// kernel functions and removing comments; keep it that way.
#include "v001.hpp"

namespace v001 {

void k1_aplus(const float* in, std::size_t h, std::size_t w, int radius, float* out) {
    const int k = 2 * radius + 1;
    const std::size_t ku = static_cast<std::size_t>(k);
    const std::size_t h_out = h - ku + 1;
    const std::size_t w_out = w - ku + 1;

    // Stage 1: horizontal sums for every input row (full H x w_out image).
    TempVecNoInit<float> hs(h * w_out);
    for (std::size_t y = 0; y < h; ++y) k1_hsum_row(in + y * w, w_out, k, hs.data() + y * w_out);

    // Stage 2: vertical sums and one division per output element.
    const float norm = k1_divisor(k);
    for (std::size_t y = 0; y < h_out; ++y) k1_vsum_row(hs.data(), h, y, k, w_out, norm, out + y * w_out);  // no wrap: y + k <= h
}

float k2_aplus(const float* in, std::size_t h, std::size_t w, float* row_sums) {
    const std::size_t h_out = h - 2;
    const std::size_t w_out = w - 2;

    // Stage 1: horizontal blur of every input row.
    TempVecNoInit<float> s1(h * w_out);
    for (std::size_t y = 0; y < h; ++y) k2_blur_x_row(in + y * w, w_out, s1.data() + y * w_out);

    // Stage 2: vertical blur and 1/16 scaling; s1 is dead afterwards.
    TempVecNoInit<float> s2(h_out * w_out);
    for (std::size_t y = 0; y < h_out; ++y) {
        const float* r = s1.data() + y * w_out;
        k2_blur_y_row(r, r + w_out, r + 2 * w_out, w_out, s2.data() + y * w_out);
    }
    release(s1);

    // Stage 3: affine map; s2 is dead afterwards.
    TempVecNoInit<float> s3(h_out * w_out);
    for (std::size_t y = 0; y < h_out; ++y) k2_affine_row(s2.data() + y * w_out, w_out, s3.data() + y * w_out);
    release(s2);

    // Stage 4: 8-lane row sums, then the sequential total.
    for (std::size_t y = 0; y < h_out; ++y) row_sums[y] = k2_row_sum(s3.data() + y * w_out, w_out);
    release(s3);

    float total = 0.0f;
    for (std::size_t y = 0; y < h_out; ++y) total += row_sums[y];
    return total;
}

}  // namespace v001
