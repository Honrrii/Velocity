// Experiment V-001, version B of K1 and K2 (task V-004; PLAN.md section 1,
// ADR-0003 Proposed): hand-tuned memory plan with rolling buffers.
//
// Same per-element operation order as versions A and A+ (PLAN.md section 4),
// so outputs must be bit-identical to theirs and to reference.py. Temporaries
// are TempVecNoInit, like A+, so B vs A+ compares memory plans with
// initialization held equal. Every ring slot is written before it is read:
// the prologue fills slots 0 .. n-2, and each step writes the newest slot
// before reading the window (RingCursor in v001.hpp; audited by selftest).
#include "v001.hpp"

namespace v001 {

// K1: ring of k rows of horizontal sums. Peak temporary 4 * k * (w - k + 1)
// bytes, one allocation. Output row y reads ring rows for input rows
// y .. y + k - 1 through k1_vsum_row (slots = k, first_slot = cursor.first).
void k1_b(const float* in, std::size_t h, std::size_t w, int radius, float* out) {
    const int k = 2 * radius + 1;
    const std::size_t ku = static_cast<std::size_t>(k);
    const std::size_t h_out = h - ku + 1;
    const std::size_t w_out = w - ku + 1;

    TempVecNoInit<float> ring(ku * w_out);
    // Prologue: input rows 0 .. k-2 into slots 0 .. k-2 (empty when k == 1).
    for (std::size_t y = 0; y + 1 < ku; ++y) k1_hsum_row(in + y * w, w_out, k, ring.data() + y * w_out);

    const float norm = k1_divisor(k);
    RingCursor c(ku);
    for (std::size_t y = 0; y < h_out; ++y) {
        // Input row y + k - 1 replaces input row y - 1, whose last reader was output row y - 1.
        k1_hsum_row(in + (y + ku - 1) * w, w_out, k, ring.data() + c.newest * w_out);
        k1_vsum_row(ring.data(), ku, c.first, k, w_out, norm, out + y * w_out);
        c.advance();
    }
}

// K2: ring of 3 rows of s1 (horizontal blur). Vertical blur, affine map and
// 8-lane row sum are fused per output row (k2_fused_row_sum), so s2 and the
// affine stage are never stored. Peak temporary 4 * 3 * (w - 2) bytes, one
// allocation. The total is the same sequential sum over row sums as in A.
float k2_b(const float* in, std::size_t h, std::size_t w, float* row_sums) {
    const std::size_t h_out = h - 2;
    const std::size_t w_out = w - 2;

    TempVecNoInit<float> ring(3 * w_out);
    k2_blur_x_row(in, w_out, ring.data());              // input row 0 -> slot 0
    k2_blur_x_row(in + w, w_out, ring.data() + w_out);  // input row 1 -> slot 1

    RingCursor c(3);
    for (std::size_t y = 0; y < h_out; ++y) {
        k2_blur_x_row(in + (y + 2) * w, w_out, ring.data() + c.newest * w_out);
        row_sums[y] = k2_fused_row_sum(ring.data() + c.at(0) * w_out, ring.data() + c.at(1) * w_out,
                                       ring.data() + c.at(2) * w_out, w_out);
        c.advance();
    }
    release(ring);

    float total = 0.0f;
    for (std::size_t y = 0; y < h_out; ++y) total += row_sums[y];
    return total;
}

}  // namespace v001
