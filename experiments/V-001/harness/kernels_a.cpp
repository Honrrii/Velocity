// Experiment V-001, version A of K1 and K2 (task V-003): idiomatic staged code.
//
// Each stage writes a full intermediate image held in a TempVec (a
// std::vector with a counting allocator). Temporaries are allocated inside the
// kernel, as a real program would (PLAN.md section 0, rule 3). Per-row work is
// done by the shared helpers in v001.hpp so that version B (V-004) differs only
// in the memory plan.
#include "v001.hpp"

namespace v001 {

void k1_a(const float* in, std::size_t h, std::size_t w, int radius, float* out) {
    const int k = 2 * radius + 1;
    const std::size_t ku = static_cast<std::size_t>(k);
    const std::size_t h_out = h - ku + 1;
    const std::size_t w_out = w - ku + 1;

    // Stage 1: horizontal sums for every input row (full H x w_out image).
    TempVec<float> hs(h * w_out);
    for (std::size_t y = 0; y < h; ++y) k1_hsum_row(in + y * w, w_out, k, hs.data() + y * w_out);

    // Stage 2: vertical sums and one division per output element.
    const float norm = k1_divisor(k);
    for (std::size_t y = 0; y < h_out; ++y) k1_vsum_row(hs.data(), h, y, k, w_out, norm, out + y * w_out);  // no wrap: y + k <= h
}

float k2_a(const float* in, std::size_t h, std::size_t w, float* row_sums) {
    const std::size_t h_out = h - 2;
    const std::size_t w_out = w - 2;

    // Stage 1: horizontal blur of every input row.
    TempVec<float> s1(h * w_out);
    for (std::size_t y = 0; y < h; ++y) k2_blur_x_row(in + y * w, w_out, s1.data() + y * w_out);

    // Stage 2: vertical blur and 1/16 scaling; s1 is dead afterwards.
    TempVec<float> s2(h_out * w_out);
    for (std::size_t y = 0; y < h_out; ++y) {
        const float* r = s1.data() + y * w_out;
        k2_blur_y_row(r, r + w_out, r + 2 * w_out, w_out, s2.data() + y * w_out);
    }
    release(s1);

    // Stage 3: affine map; s2 is dead afterwards.
    TempVec<float> s3(h_out * w_out);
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
