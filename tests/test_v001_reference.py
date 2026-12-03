"""Tests for the V-001 bit-exact reference oracle (experiments/V-001/reference.py).

These check the *specification* in experiments/V-001/PLAN.md: the input
generator, the binary32 emulation, that versions A and B of each kernel are
bit-identical under the fixed operation order, that tracked peak temporary
bytes match the analytic formulas, and that results stay within a
first-order rounding-error bound of a binary64 computation. They are not
benchmarks and say nothing about compiled-code performance.
"""
from pathlib import Path
import importlib.util
import math
import struct
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REF_PATH = ROOT / 'experiments' / 'V-001' / 'reference.py'
PLAN = ROOT / 'experiments' / 'V-001' / 'PLAN.md'

_spec = importlib.util.spec_from_file_location('v001_reference', REF_PATH)
ref = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ref)

U = 2.0 ** -24  # unit roundoff of binary32
SHAPES = [(9, 9), (12, 17), (23, 31), (31, 8)]


class GeneratorTests(unittest.TestCase):
    def test_splitmix64_reference_vector(self):
        # First five outputs for seed 1234567, as published in the Rosetta Code
        # "Pseudo-random numbers/Splitmix64" task (cited in PLAN.md).
        gen = ref.splitmix64(1234567)
        self.assertEqual([next(gen) for _ in range(5)],
                         [6457827717110365317, 3203168211198807973, 9817491932198370423,
                          4593380528125082431, 16408922859458223821])

    def test_image_golden_values(self):
        # Regression pins (produced by this reference) for the C++/Rust harness.
        img = ref.generate_image(1, 2, 4)
        self.assertEqual([[int(v * 2 ** 24) for v in row] for row in img],
                         [[9505325, 12512141, 16290722, 7455110],
                          [7453524, 12799243, 14719468, 8775611]])

    def test_values_are_exact_binary32_in_unit_interval(self):
        img = ref.generate_image(7, 16, 16)
        for v in (v for row in img for v in row):
            self.assertTrue(0.0 <= v < 1.0)
            self.assertEqual(ref.f32(v), v)
            self.assertEqual(v * 2 ** 24, int(v * 2 ** 24))

    def test_deterministic_and_seed_sensitive(self):
        self.assertEqual(ref.generate_image(3, 5, 6), ref.generate_image(3, 5, 6))
        self.assertNotEqual(ref.generate_image(3, 5, 6), ref.generate_image(4, 5, 6))

    def test_rejects_empty_shape(self):
        with self.assertRaises(ValueError):
            ref.generate_image(1, 0, 4)


class Binary32Tests(unittest.TestCase):
    def test_round_to_nearest_ties_to_even(self):
        one = 1.0
        self.assertEqual(ref.add(one, U), one)                      # tie -> even (down)
        self.assertEqual(ref.add(one + 2 * U, U), one + 4 * U)      # tie -> even (up)
        self.assertEqual(ref.add(one, 2 * U), one + 2 * U)          # exact

    def test_kernel_constants_are_binary32(self):
        # Every literal operand must already be a binary32 value, or the oracle
        # would compute with a constant the C++ code cannot hold.
        for c in (ref.K2_GAIN, ref.K2_BIAS, ref.K2_SCALE, 2.0):
            self.assertEqual(ref.f32(c), c)

    def test_equivalence_rule(self):
        self.assertTrue(ref.same_value(float('nan'), -float('nan')))
        self.assertFalse(ref.same_value(float('nan'), 1.0))
        self.assertFalse(ref.same_value(0.0, -0.0))
        self.assertTrue(ref.same_value(0.25, 0.25))


class K1BoxFilterTests(unittest.TestCase):
    def test_versions_bit_identical(self):
        for seed, (h, w) in enumerate(SHAPES, start=1):
            img = ref.generate_image(seed, h, w)
            for radius in range(0, (min(h, w) - 1) // 2 + 1):
                with self.subTest(shape=(h, w), radius=radius):
                    a, _ = ref.k1_full(img, radius)
                    b, _ = ref.k1_rolling(img, radius)
                    self.assertTrue(ref.images_equivalent(a, b))

    def test_local_element_matches_full_output(self):
        img = ref.generate_image(2, 12, 17)
        out, _ = ref.k1_full(img, 2)
        for y, row in enumerate(out):
            for x, v in enumerate(row):
                self.assertTrue(ref.same_value(ref.k1_element(img, 2, y, x), v))

    def test_regression_pin(self):
        out, _ = ref.k1_full(ref.generate_image(1, 23, 31), 2)
        self.assertEqual(ref.f32_bits(out[0][0]), 0x3EF996B8)

    def test_within_rounding_bound_of_binary64_mean(self):
        img = ref.generate_image(5, 23, 31)
        for radius in (1, 2, 3):
            k = 2 * radius + 1
            out, _ = ref.k1_full(img, radius)
            for y, row in enumerate(out):
                for x, v in enumerate(row):
                    window = [img[y + dy][x + dx] for dy in range(k) for dx in range(k)]
                    exact = math.fsum(window) / (k * k)
                    # first-order bound: 2k additions in the longest chain, one division
                    tol = (2 * k * U * math.fsum(window)) / (k * k) + U * exact
                    self.assertLessEqual(abs(v - exact), tol)

    def test_peak_temp_bytes_match_formula(self):
        for h, w in SHAPES:
            img = ref.generate_image(1, h, w)
            for radius in (0, 1, 2):
                if 2 * radius + 1 > min(h, w):
                    continue
                with self.subTest(shape=(h, w), radius=radius):
                    _, pa = ref.k1_full(img, radius)
                    _, pb = ref.k1_rolling(img, radius)
                    self.assertEqual(pa, ref.k1_peak_temp_bytes('A', h, w, radius))
                    self.assertEqual(pb, ref.k1_peak_temp_bytes('B', h, w, radius))
                    self.assertLessEqual(pb, pa)

    def test_nan_and_inf_propagate_identically(self):
        img = ref.generate_image(9, 12, 13)
        img[4][5] = float('nan')
        img[9][1] = float('inf')
        radius = 1
        a, _ = ref.k1_full(img, radius)
        b, _ = ref.k1_rolling(img, radius)
        self.assertTrue(ref.images_equivalent(a, b))
        for y, row in enumerate(a):
            for x, v in enumerate(row):
                covers_nan = y <= 4 <= y + 2 and x <= 5 <= x + 2
                covers_inf = y <= 9 <= y + 2 and x <= 1 <= x + 2
                self.assertEqual(math.isnan(v), covers_nan, (y, x))
                if not covers_nan:
                    self.assertEqual(math.isinf(v), covers_inf, (y, x))

    def test_large_window_divisor_regression(self):
        # Owner-reported bug (PR #2 review, 2026-12-03): the oracle divided by the
        # unrounded binary64 k*k, skipping the binary32 rounding of (float)(k*k).
        # Case: all-ones image, r = 2048, k = 4097, k*k = 16785409 > 2**24.
        k = 4097
        hsum = 0.0
        for _ in range(k):
            hsum = ref.add(hsum, 1.0)
        acc = 0.0
        for _ in range(k):
            acc = ref.add(acc, hsum)
        self.assertEqual((hsum, acc), (4097.0, 16785408.0))
        self.assertEqual(ref.k1_divisor(k), 16785408.0)
        # 0x3F800000 is what clang++ 18 and g++ 13 (-O3 -ffp-contract=off
        # -fno-fast-math) print for acc / (float)(k*k), and numpy.float32 agrees.
        self.assertEqual(ref.f32_bits(ref.div(acc, ref.k1_divisor(k))), 0x3F800000)
        # The old, unrounded divisor gives a result one ulp lower, so this test
        # is sensitive to the bug it guards against.
        self.assertEqual(ref.f32_bits(ref.div(acc, float(k * k))), 0x3F7FFFFF)

    def test_large_window_end_to_end(self):
        # The same case through the real k1_element path (about 1.7e7 emulated
        # additions, a few seconds). All rows share one list object to save memory;
        # k1_element only reads the image.
        k = 4097
        row = [1.0] * k
        img = [row] * k
        self.assertEqual(ref.f32_bits(ref.k1_element(img, 2048, 0, 0)), 0x3F800000)

    def test_divisor_matches_int_to_float_conversion(self):
        def int_to_f32(n):
            # Independent integer round-to-nearest-even to 24 significant bits.
            if n < 2 ** 24:
                return float(n)
            shift = n.bit_length() - 24
            q, r = divmod(n, 1 << shift)
            half = 1 << (shift - 1)
            if r > half or (r == half and q & 1):
                q += 1
            return float(q << shift)

        for k in list(range(1, 40, 2)) + list(range(4091, 4111, 2)) + [5793, 8191, 46341, 65535]:
            with self.subTest(k=k):
                self.assertEqual(ref.k1_divisor(k), int_to_f32(k * k))
                self.assertEqual(ref.f32(ref.k1_divisor(k)), ref.k1_divisor(k))
                if k <= 4096:
                    self.assertEqual(ref.k1_divisor(k), float(k * k))

    def test_all_k1_paths_divide_by_k1_divisor(self):
        # With the divisor patched to 1.0, every K1 path must return the raw
        # window sums, so none of them can bypass k1_divisor.
        img = ref.generate_image(4, 9, 11)
        radius, k = 1, 3
        with mock.patch.object(ref, 'k1_divisor', side_effect=lambda kk: 1.0) as divisor:
            a, _ = ref.k1_full(img, radius)
            b, _ = ref.k1_rolling(img, radius)
            e = ref.k1_element(img, radius, 2, 3)
        self.assertTrue(divisor.called)
        self.assertTrue(all(call.args == (k,) for call in divisor.call_args_list))
        for out in (a, b):
            for y, row in enumerate(out):
                for x, v in enumerate(row):
                    acc = 0.0
                    for dy in range(k):
                        acc = ref.add(acc, ref._hsum(img[y + dy], x, k))
                    self.assertTrue(ref.same_value(v, acc), (y, x))
        self.assertTrue(ref.same_value(e, a[2][3]))

    def test_rejects_window_larger_than_image(self):
        img = ref.generate_image(1, 4, 9)
        with self.assertRaises(ValueError):
            ref.k1_full(img, 2)
        with self.assertRaises(ValueError):
            ref.k1_rolling(img, -1)


class K2BlurAffineSumTests(unittest.TestCase):
    def test_versions_bit_identical(self):
        for seed, (h, w) in enumerate(SHAPES, start=1):
            with self.subTest(shape=(h, w)):
                img = ref.generate_image(seed, h, w)
                ta, ra, _ = ref.k2_staged(img)
                tb, rb, _ = ref.k2_streaming(img)
                self.assertTrue(ref.same_value(ta, tb))
                self.assertEqual([ref.f32_bits(v) for v in ra], [ref.f32_bits(v) for v in rb])

    def test_local_row_and_total_from_row_sums(self):
        img = ref.generate_image(4, 12, 17)
        total, rows, _ = ref.k2_staged(img)
        for y, v in enumerate(rows):
            self.assertTrue(ref.same_value(ref.k2_row(img, y), v))
        self.assertTrue(ref.same_value(ref.k2_total(rows), total))

    def test_regression_pin(self):
        total, _, _ = ref.k2_staged(ref.generate_image(1, 23, 31))
        self.assertEqual(ref.f32_bits(total), 0x43903DDE)

    def test_affine_rounds_twice_not_fused(self):
        """PLAN.md section 4: no FMA contraction. 0x3F3DD732 is an input where it matters."""
        v = struct.unpack('<f', struct.pack('<I', 0x3F3DD732))[0]
        fused = ref.f32(v * 1.5 - 0.25)  # exact in binary64, so this is the FMA result
        self.assertEqual(ref.f32_bits(fused), 0x3F5CC2CB)
        self.assertEqual(ref.f32_bits(ref._affine(v)), 0x3F5CC2CC)

    def test_lane_sum_matches_independent_implementation(self):
        """The 8-lane order is part of the spec; check it against a separate implementation."""
        def lanes_sum(values):
            lanes = []
            for lane in range(8):
                acc = 0.0
                for v in values[lane::8]:
                    acc = ref.f32(acc + v)
                lanes.append(acc)
            pair = [ref.f32(lanes[i] + lanes[i + 1]) for i in (0, 2, 4, 6)]
            return ref.f32(ref.f32(pair[0] + pair[1]) + ref.f32(pair[2] + pair[3]))

        def sequential(values):
            acc = 0.0
            for v in values:
                acc = ref.f32(acc + v)
            return acc

        gen = ref.splitmix64(99)
        order_mattered = 0
        for n in (1, 7, 8, 9, 15, 16, 17, 40, 63, 64, 65):
            for _ in range(20):
                # mixed magnitudes (2**-12 .. 2**12) so that summation order changes results
                values = [ref.f32(((z := next(gen)) >> 40) * 2.0 ** -24 * 2.0 ** ((z & 0xFF) % 25 - 12))
                          for _ in range(n)]
                with self.subTest(n=n):
                    self.assertEqual(ref.f32_bits(ref.k2_row_sum(values)),
                                     ref.f32_bits(lanes_sum(values)))
                order_mattered += ref.f32_bits(sequential(values)) != ref.f32_bits(lanes_sum(values))
        self.assertGreater(order_mattered, 0, 'test data too weak to detect order changes')

    def test_within_rounding_bound_of_binary64(self):
        for seed, (h, w) in enumerate(SHAPES, start=1):
            img = ref.generate_image(seed, h, w)
            total, _, _ = ref.k2_staged(img)
            vals = []
            for y in range(h - 2):
                for x in range(w - 2):
                    v = sum((1, 2, 1)[dy] * (1, 2, 1)[dx] * img[y + dy][x + dx]
                            for dy in range(3) for dx in range(3)) / 16.0
                    vals.append((v * 1.5 - 0.25, abs(v * 1.5) + 0.25))
            exact = math.fsum(p for p, _ in vals)
            scale = math.fsum(m for _, m in vals)
            # longest addition chain: lane (ceil(w_out/8)) + 3 lane merges + rows (h_out),
            # plus up to 6 rounded ops per element before summation
            chain = math.ceil((w - 2) / 8) + 3 + (h - 2) + 6
            with self.subTest(shape=(h, w)):
                self.assertLessEqual(abs(total - exact), chain * U * scale)

    def test_peak_temp_bytes_match_formula(self):
        for h, w in SHAPES:
            with self.subTest(shape=(h, w)):
                img = ref.generate_image(1, h, w)
                _, _, pa = ref.k2_staged(img)
                _, _, pb = ref.k2_streaming(img)
                self.assertEqual(pa, ref.k2_peak_temp_bytes('A', h, w))
                self.assertEqual(pb, ref.k2_peak_temp_bytes('B', h, w))

    def test_rejects_too_small_image(self):
        with self.assertRaises(ValueError):
            ref.k2_staged(ref.generate_image(1, 2, 9))


class PlanDocumentTests(unittest.TestCase):
    """V-002 acceptance: PLAN.md specifies each required element, with no benchmark claims."""

    def test_plan_has_required_sections(self):
        text = PLAN.read_text(encoding='utf-8')
        for heading in ['## 1. Pipelines', '## 2. Input generation', '## 3. Shapes',
                        '## 4. Floating-point semantics', '## 5. Correctness oracle',
                        '## 6. Measurement requirements', '## 7. Failure criteria']:
            with self.subTest(heading=heading):
                self.assertIn(heading, text)

    def test_plan_makes_no_measurement_claims(self):
        text = PLAN.read_text(encoding='utf-8')
        self.assertIn('**No measurements have been taken.**', text)
        self.assertIn('Proposed', text)

    def test_rq1_success_requires_runtime_on_one_kernel(self):
        """Owner decision (PR #2 review, 2026-12-03): memory alone cannot pass RQ1."""
        plan = PLAN.read_text(encoding='utf-8')
        adr = (ROOT / 'docs' / 'decisions' / '0002-rq1-numeric-policy-and-scoring.md').read_text(encoding='utf-8')
        section7 = plan.split('## 7. Failure criteria', 1)[1].split('\n## ', 1)[0]
        for text in (section7, adr):
            self.assertIn('succeeds only if at least one preselected kernel', text)
            self.assertNotIn('This plan does not choose', text)
            self.assertNotIn('This ADR does not choose', text)
        self.assertIn('**reported for both kernels**', section7)
        self.assertIn('Status: **Proposed**', adr)

    def test_plan_peak_formulas_match_reference(self):
        """The predicted ratios table in PLAN.md must agree with the reference formulas."""
        text = PLAN.read_text(encoding='utf-8')
        for (h, w) in [(2048, 2048), (8192, 8192)]:
            a = ref.k1_peak_temp_bytes('A', h, w, 2)
            b = ref.k1_peak_temp_bytes('B', h, w, 2)
            self.assertIn(f'{a:,}', text)
            self.assertIn(f'{b:,}', text)
            a2 = ref.k2_peak_temp_bytes('A', h, w)
            b2 = ref.k2_peak_temp_bytes('B', h, w)
            self.assertIn(f'{a2:,}', text)
            self.assertIn(f'{b2:,}', text)


if __name__ == '__main__':
    unittest.main()
