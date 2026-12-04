"""Tests for the V-001 C++ harness, version A (task V-003).

Builds experiments/V-001/harness with build.sh for every available C++
compiler (clang++, g++) using the PLAN.md section 6 flags, then runs the
correctness checks of experiments/V-001/harness/check.py against the Python
oracle. Compiler-dependent tests are skipped, and say so, when no compiler is
installed. Nothing here measures or asserts performance.
"""
from pathlib import Path
import contextlib
import csv
import importlib.util
import io
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / 'experiments' / 'V-001' / 'harness'
PLAN_FLAGS = '-std=c++20 -O3 -ffp-contract=off -fno-fast-math'
RAW_HEADER = 'schema,kernel,version,H,W,radius,seed,compiler,launch,phase,call,seconds,minflt,peak_temp_bytes'

_spec = importlib.util.spec_from_file_location('v001_check', HARNESS / 'check.py')
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)
ref = check.ref

COMPILERS = [c for c in ('clang++', 'g++') if shutil.which(c)]
_build_dir = None


def setUpModule():
    global _build_dir
    if not COMPILERS:
        return
    _build_dir = tempfile.TemporaryDirectory()
    env = dict(os.environ, BUILD_DIR=_build_dir.name, COMPILERS=' '.join(COMPILERS))
    subprocess.run([str(HARNESS / 'build.sh')], check=True, env=env, capture_output=True, text=True)


def tearDownModule():
    if _build_dir is not None:
        _build_dir.cleanup()


def binary(cxx):
    return Path(_build_dir.name) / cxx / 'v001_harness'


def run(cxx, *args):
    return subprocess.run([str(binary(cxx)), *map(str, args)], capture_output=True, text=True)


class CheckerHelperTests(unittest.TestCase):
    """The Python side of the checker (no compiler needed)."""

    def test_splitmix64_closed_form_matches_sequence(self):
        for seed in (0, 1, 1234567, 2 ** 64 - 1):
            gen = ref.splitmix64(seed)
            seq = [next(gen) for _ in range(50)]
            self.assertEqual([check.splitmix64_at(seed, n) for n in range(50)], seq)

    def test_lazy_image_matches_generated_image(self):
        img = ref.generate_image(2, 7, 11)
        lazy = check.LazyImage(2, 7, 11)
        self.assertEqual((len(lazy), len(lazy[0])), (7, 11))
        self.assertEqual([[lazy[y][x] for x in range(11)] for y in range(7)], img)
        with self.assertRaises(IndexError):
            lazy[7]
        with self.assertRaises(IndexError):
            lazy[0][11]

    def test_lazy_image_works_with_reference_local_functions(self):
        img = ref.generate_image(3, 12, 17)
        lazy = check.LazyImage(3, 12, 17)
        self.assertTrue(ref.same_value(ref.k1_element(lazy, 2, 4, 6), ref.k1_element(img, 2, 4, 6)))
        self.assertTrue(ref.same_value(ref.k2_row(lazy, 5), ref.k2_row(img, 5)))

    def test_sample_draws_are_deterministic_and_in_range(self):
        pos = check.sample_positions_k1(2044, 2044)
        self.assertEqual(len(pos), 1000)
        self.assertEqual(pos, check.sample_positions_k1(2044, 2044))
        self.assertTrue(all(0 <= y < 2044 and 0 <= x < 2044 for y, x in pos))
        rows = check.sample_rows_k2(8190)
        self.assertEqual(len(rows), 64)
        self.assertTrue(all(0 <= y < 8190 for y in rows))

    def test_bits_round_trip(self):
        for v in (0.0, -0.0, 1.0, 0.1, float('inf')):
            self.assertEqual(check.bits_to_f32(format(ref.f32_bits(ref.f32(v)), '08x')), ref.f32(v))


@unittest.skipUnless(COMPILERS, 'no C++ compiler (clang++ or g++) installed; harness not built')
class HarnessTests(unittest.TestCase):
    def _check_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check.main(list(args))
        return code, out.getvalue()

    def test_correctness_levels_1_2_5_and_large_window(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                code, out = self._check_main('--binary', str(binary(cxx)), '--levels', '1,2,5,large')
                self.assertEqual(code, 0, out)
                self.assertIn(' 0 failed', out)

    def test_correctness_level4_sampled_at_shapes_s_and_n(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                code, out = self._check_main('--binary', str(binary(cxx)), '--levels', '4', '--shapes', 'S,N')
                self.assertEqual(code, 0, out)

    def test_generator_golden_values(self):
        # The pins in tests/test_v001_reference.py (seed 1, 2 x 4), as binary32 bit patterns.
        pinned = [9505325, 12512141, 16290722, 7455110, 7453524, 12799243, 14719468, 8775611]
        expect = ' '.join(format(ref.f32_bits(v * 2.0 ** -24), '08x') for v in pinned)
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                self.assertEqual(run(cxx, 'gen', 1, 2, 4, 8).stdout.strip(), expect)

    def test_peak_temp_bytes_match_reference_formula(self):
        cases = [('k1', 64, 64, 0), ('k1', 64, 64, 2), ('k1', 31, 8, 3), ('k2', 23, 31, None), ('k2', 3, 3, None)]
        for cxx in COMPILERS:
            for kernel, h, w, r in cases:
                with self.subTest(compiler=cxx, kernel=kernel, shape=(h, w), radius=r):
                    args = ['run', kernel, '--shape', f'{h}x{w}'] + (['--radius', r] if r is not None else [])
                    proc = run(cxx, *args)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    st = check.parse_status(proc.stdout)
                    expect = (ref.k1_peak_temp_bytes('A', h, w, r) if kernel == 'k1'
                              else ref.k2_peak_temp_bytes('A', h, w))
                    self.assertEqual(int(st['peak_temp_bytes']), expect)
                    self.assertEqual(st['leaked_temp_bytes'], '0')
                    self.assertEqual(int(st['temp_allocations']), 1 if kernel == 'k1' else 3)

    def test_build_info_records_plan_flags_for_every_command(self):
        # PLAN.md section 5 level 7: kernels and driver built with identical flags.
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                info = (Path(_build_dir.name) / cxx / 'BUILD_INFO.txt').read_text()
                self.assertIn('schema: v001-build-1', info)
                cmds = [line.strip() for line in info.splitlines() if line.startswith('  ')]
                self.assertEqual(len(cmds), 3)
                flags = {c.split(' -c ')[0] if ' -c ' in c else None for c in cmds} - {None}
                self.assertEqual(len(flags), 1, 'kernel and driver compiled with different flags')
                for c in cmds:
                    self.assertIn(PLAN_FLAGS, c)
                    self.assertNotIn('fast-math ', c.replace('-fno-fast-math', ''))
                    self.assertNotIn('-march', c)

    def test_time_writes_raw_csv_schema(self):
        # Format smoke test only: no timing value is checked beyond being positive.
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx), tempfile.TemporaryDirectory() as d:
                path = Path(d) / 'raw.csv'
                for launch in (0, 1):
                    proc = run(cxx, 'time', 'k1', '--shape', '64x48', '--radius', 1, '--csv', path,
                               '--launch', launch, '--warmup', 2, '--calls', 3)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                lines = path.read_text().splitlines()
                self.assertEqual(lines[0], RAW_HEADER)
                rows = list(csv.DictReader(lines))
                self.assertEqual(len(rows), 2 * (2 + 3))
                self.assertEqual([r['phase'] for r in rows[:5]], ['warmup'] * 2 + ['timed'] * 3)
                self.assertEqual([r['call'] for r in rows[:5]], ['0', '1', '0', '1', '2'])
                self.assertEqual({r['launch'] for r in rows}, {'0', '1'})
                for r in rows:
                    self.assertEqual(r['schema'], 'v001-raw-1')
                    self.assertEqual(int(r['peak_temp_bytes']), ref.k1_peak_temp_bytes('A', 64, 48, 1))
                    self.assertGreater(float(r['seconds']), 0.0)
                    self.assertGreaterEqual(int(r['minflt']), 0)

    def test_rejects_invalid_requests(self):
        bad = [
            ['run', 'k1', '--shape', '9x9', '--version', 'B'],     # version B is V-004
            ['run', 'k1', '--shape', '9x9', '--radius', '5'],      # window larger than image
            ['run', 'k2', '--shape', '2x5'],                       # K2 needs 3 x 3
            ['run', 'k3', '--shape', '9x9'],
            ['run', 'k1', '--shape', '9x9', '--inject', '9,0,nan'],
            ['run', 'k1', '--shape', '9x9', '--seed', '-1'],
            ['gen', '1', '2', '2', '5'],
        ]
        for cxx in COMPILERS:
            for args in bad:
                with self.subTest(compiler=cxx, args=args):
                    self.assertEqual(run(cxx, *args).returncode, 2)


class DocumentationTests(unittest.TestCase):
    def test_readme_matches_harness_and_claims_no_results(self):
        readme = (HARNESS / 'README.md').read_text(encoding='utf-8')
        self.assertIn(RAW_HEADER, readme)
        self.assertIn(PLAN_FLAGS, readme)
        self.assertIn('No timing results exist', readme)
        self.assertIn(RAW_HEADER, (HARNESS / 'harness.cpp').read_text(encoding='utf-8'))
        self.assertIn(PLAN_FLAGS, (HARNESS / 'build.sh').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
