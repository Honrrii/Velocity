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
RAW_HEADER = ('schema,kernel,version,H,W,radius,seed,input,compiler,build_variant,build_id,launch,phase,call,'
              'block,position,seconds,minflt,peak_temp_bytes,expected_peak_temp_bytes,live_temp_bytes_after,'
              'temp_allocations,expected_temp_allocations,valid,invalid_reason')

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


def run_bin(path, *args):
    return subprocess.run([str(path), *map(str, args)], capture_output=True, text=True)


def info_of(path):
    return check.parse_status(run_bin(path, 'info').stdout)


def check_main(*args):
    """Run check.py's main() quietly; return (exit code, captured output)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check.main(list(args))
    return code, out.getvalue()


def build_copy(workdir, cxx, *build_args, mutations=None, src_name='harness', out_name='build'):
    """Build a copy of the harness sources (optionally mutated) with build.sh.

    Returns the directory holding v001_harness for ``cxx``. Mutations are
    (file, old, new) replacements; each ``old`` must occur exactly once.
    """
    src = Path(workdir) / src_name
    shutil.copytree(HARNESS, src, ignore=shutil.ignore_patterns('build', '__pycache__'))
    for fname, old, new in mutations or []:
        path = src / fname
        text = path.read_text()
        assert text.count(old) == 1, (fname, old)
        path.write_text(text.replace(old, new))
    out = Path(workdir) / out_name
    env = dict(os.environ, BUILD_DIR=str(out), COMPILERS=cxx)
    proc = subprocess.run([str(src / 'build.sh'), *build_args], env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(f'build failed: {proc.stderr}')
    suffix = {'': '', '--native': '-native', '--sanitize': '-sanitize'}[build_args[0] if build_args else '']
    return out / (cxx + suffix)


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
    def test_correctness_levels_1_2_5_and_large_window(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                code, out = check_main('--binary', str(binary(cxx)), '--levels', '1,2,5,large')
                self.assertEqual(code, 0, out)
                self.assertIn(' 0 failed', out)

    def test_correctness_level4_sampled_at_shapes_s_and_n(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                code, out = check_main('--binary', str(binary(cxx)), '--levels', '4', '--shapes', 'S,N')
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
                self.assertIn('schema: v001-build-2', info)
                self.assertIn('variant: primary', info)
                self.assertIn(f"build_id: {info_of(binary(cxx))['build_id']}", info)
                cmds = [line.strip() for line in info.splitlines() if line.startswith('  ')]
                self.assertEqual(len(cmds), 9)  # 7 compiles (kernels A, A+, B, driver, build_info, 2 poison units), 2 links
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
                ident = info_of(binary(cxx))
                for r in rows:
                    self.assertEqual(r['schema'], 'v001-raw-3')
                    self.assertEqual((r['temp_allocations'], r['expected_temp_allocations']), ('1', '1'))
                    self.assertEqual(r['input'], 'splitmix64')
                    self.assertEqual(r['build_variant'], 'primary')
                    self.assertEqual(r['build_id'], ident['build_id'])
                    self.assertRegex(r['build_id'], r'^[0-9a-f]{16}$')
                    expect = ref.k1_peak_temp_bytes('A', 64, 48, 1)
                    self.assertEqual(int(r['peak_temp_bytes']), expect)
                    self.assertEqual(int(r['expected_peak_temp_bytes']), expect)
                    self.assertEqual(r['live_temp_bytes_after'], '0')
                    self.assertEqual((r['valid'], r['invalid_reason']), ('1', ''))
                    self.assertGreater(float(r['seconds']), 0.0)
                    self.assertGreaterEqual(int(r['minflt']), 0)

    def test_rejects_invalid_requests(self):
        bad = [
            ['run', 'k1', '--shape', '9x9', '--version', 'C'],     # unknown version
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


@unittest.skipUnless(COMPILERS, 'no C++ compiler (clang++ or g++) installed; harness not built')
class ReviewRegressionTests(unittest.TestCase):
    """Regression tests for the owner's review of PR #3 (items 1-7)."""

    def test_selftest_passes(self):
        # Item 6 (ring vs full layout of the K1 vertical helper) and item 4 (overflow guards).
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                proc = run(cxx, 'selftest')
                self.assertEqual(proc.returncode, 0, proc.stdout)
                self.assertIn('selftest: ok', proc.stdout)

    def test_build_identity_distinguishes_variants_and_is_deterministic(self):
        # Item 1: primary and native builds carry different variants and ids;
        # rebuilding identical sources with identical flags gives the same id.
        cxx = COMPILERS[0]
        primary = info_of(binary(cxx))
        self.assertEqual(primary['build_variant'], 'primary')
        with tempfile.TemporaryDirectory() as d:
            native = info_of(build_copy(d, cxx, '--native') / 'v001_harness')
        with tempfile.TemporaryDirectory() as d:
            again = info_of(build_copy(d, cxx) / 'v001_harness')
        self.assertEqual(native['build_variant'], 'native')
        self.assertNotEqual(native['build_id'], primary['build_id'])
        self.assertEqual(again['build_id'], primary['build_id'])

    def test_build_id_changes_with_sources(self):
        cxx = COMPILERS[0]
        with tempfile.TemporaryDirectory() as d:
            changed = info_of(build_copy(d, cxx, mutations=[('kernels_a.cpp', '// Stage 1: horizontal sums', '// Stage one: horizontal sums')])
                              / 'v001_harness')
        self.assertNotEqual(changed['build_id'], info_of(binary(cxx))['build_id'])

    @unittest.skipUnless(shutil.which('g++'), 'g++ needed for the sanitizer build')
    def test_time_refuses_sanitizer_build(self):
        # Item 1: sanitizer builds cannot produce timing evidence; correctness runs still work.
        with tempfile.TemporaryDirectory() as d:
            exe = build_copy(d, 'g++', '--sanitize') / 'v001_harness'
            self.assertEqual(info_of(exe)['build_variant'], 'sanitize')
            self.assertEqual(info_of(exe)['sanitized'], '1')
            csv_path = Path(d) / 'raw.csv'
            proc = run_bin(exe, 'time', 'k1', '--shape', '16x16', '--csv', csv_path, '--warmup', 0, '--calls', 1)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('sanitize', proc.stderr)
            self.assertFalse(csv_path.exists())
            self.assertEqual(run_bin(exe, 'run', 'k1', '--shape', '16x16').returncode, 0)

    def test_invalid_calls_are_marked_and_fail_the_run(self):
        # Item 2: a peak mismatch (K1) and a live temporary after the call (K2)
        # are each detected per call, recorded with valid=0, and make the exit status 3.
        # Since PR #4 review item 1, a failure in the untimed pre-check aborts the run
        # without rows (tests/test_v004_aplus_b.py), so these mutations start failing
        # only from the second call on: the pre-check passes and every timed row is checked.
        mutations = [
            ('kernels_a.cpp', '    TempVec<float> hs(h * w_out);\n',
             '    TempVec<float> hs(h * w_out);\n    static int calls1 = 0;\n'
             '    if (++calls1 > 1) { TempVec<float> extra(1); }  // test mutation: +4 bytes peak\n'),
            ('kernels_a.cpp', '    release(s3);\n',
             '    release(s3);\n    static int calls2 = 0;\n'
             '    if (++calls2 > 1) (void)CountingAllocator<float>{}.allocate(4);  // test mutation: 16-byte leak\n'),
        ]
        cxx = COMPILERS[0]
        with tempfile.TemporaryDirectory() as d:
            exe = build_copy(d, cxx, mutations=mutations) / 'v001_harness'
            # Each mutation also adds an allocation, so the allocation-count check (V-004) fires too.
            for kernel, reason, live in (('k1', 'peak_mismatch;alloc_count_mismatch', '0'),
                                         ('k2', 'temp_leak;alloc_count_mismatch', '16')):
                with self.subTest(kernel=kernel):
                    path = Path(d) / f'{kernel}.csv'
                    proc = run_bin(exe, 'time', kernel, '--shape', '24x20', '--csv', path, '--warmup', 1,
                                   '--calls', 2)
                    self.assertEqual(proc.returncode, 3)
                    self.assertIn('run invalid', proc.stderr)
                    rows = list(csv.DictReader(path.read_text().splitlines()))
                    self.assertEqual(len(rows), 3)
                    for r in rows:  # every call is checked, warm-up included
                        self.assertEqual((r['valid'], r['invalid_reason']), ('0', reason))
                        self.assertEqual(r['live_temp_bytes_after'], live)
                    st = check.parse_status(run_bin(exe, 'run', kernel, '--shape', '24x20').stdout)
                    self.assertEqual(st['status'], 'ok')  # a single call is the first call: no failure yet

    def test_time_rejects_nonstandard_inputs(self):
        # Item 5: timing inputs are always the reproducible PLAN.md section 2 image.
        for cxx in COMPILERS:
            for extra in (['--fill', 'ones'], ['--inject', '1,1,nan'], ['--inject', '2,3,inf']):
                with self.subTest(compiler=cxx, extra=extra), tempfile.TemporaryDirectory() as d:
                    path = Path(d) / 'raw.csv'
                    proc = run(cxx, 'time', 'k1', '--shape', '9x9', '--csv', path, *extra)
                    self.assertEqual(proc.returncode, 2)
                    self.assertFalse(path.exists())

    def test_time_refuses_csv_with_another_header(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx), tempfile.TemporaryDirectory() as d:
                path = Path(d) / 'raw.csv'
                old = 'schema,kernel,version,H,W,radius,seed,compiler,launch,phase,call,seconds,minflt,peak_temp_bytes\n'
                path.write_text(old)
                self.assertEqual(run(cxx, 'time', 'k1', '--shape', '9x9', '--csv', path).returncode, 2)
                self.assertEqual(path.read_text(), old)

    def test_rejects_overflowing_dimensions_before_allocating(self):
        # Item 4. Each case would overflow size_t (or exceed PTRDIFF_MAX) in an
        # element or byte count; a quick exit 2 shows nothing was allocated.
        cases = [
            ['run', 'k1', '--shape', '4294967296x4294967296', '--radius', '0'],  # H*W = 2^64
            ['run', 'k1', '--shape', '4611686018427387904x1', '--radius', '0'],  # 4*H*W = 2^64
            ['run', 'k1', '--shape', '2305843009213693952x1', '--radius', '0'],  # 4*H*W = 2^63 > PTRDIFF_MAX
            ['run', 'k2', '--shape', '18446744073709551615x3'],                    # H + (H - 2) overflows
            ['run', 'k2', '--shape', '2305843009213693952x4'],                     # input bytes overflow
            ['time', 'k2', '--shape', '4294967296x4294967296', '--csv', '/dev/null'],
            ['gen', '1', '4294967296', '4294967296', '1'],                         # H*W overflows
        ]
        for cxx in COMPILERS:
            for args in cases:
                with self.subTest(compiler=cxx, args=args):
                    proc = run(cxx, *args)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertIn('overflow', proc.stderr)

    def test_build_and_run_with_spaces_in_paths(self):
        # Item 7: source directory, build directory and outputs all contain spaces.
        cxx = COMPILERS[0]
        with tempfile.TemporaryDirectory(prefix='v003 spaces ') as d:
            exe = build_copy(d, cxx, src_name='harness src', out_name='build out') / 'v001_harness'
            self.assertIn(' ', str(exe))
            self.assertEqual(run_bin(exe, 'selftest').returncode, 0)
            code, out = check_main('--binary', str(exe), '--levels', '1,large')
            self.assertEqual(code, 0, out)

    @unittest.skipUnless(shutil.which('git') and (ROOT / '.git').exists(), 'git checkout needed')
    def test_gitignore_tracks_results_but_not_binaries(self):
        # Item 3: experiments/V-001/results/ is tracked; binaries and other results/ dirs are not.
        expect = {
            'experiments/V-001/results/README.md': False,
            'experiments/V-001/results/2026-12-05-x/raw.csv': False,
            'experiments/V-001/results/2026-12-05-x/env.txt': False,
            'experiments/V-001/results/2026-12-05-x/BUILD_INFO-g++.txt': False,
            'experiments/V-001/results/2026-12-05-x/v001_harness': True,
            'experiments/V-001/results/2026-12-05-x/kernels_a.o': True,
            'experiments/V-001/harness/build/g++/v001_harness': True,
            'results/raw.csv': True,
            'experiments/V-002/results/raw.csv': True,
        }
        for path, ignored in expect.items():
            with self.subTest(path=path):
                proc = subprocess.run(['git', 'check-ignore', '-q', '--no-index', path], cwd=ROOT)
                self.assertEqual(proc.returncode == 0, ignored)


class DocumentationTests(unittest.TestCase):
    def test_readme_matches_harness_and_claims_no_results(self):
        readme = (HARNESS / 'README.md').read_text(encoding='utf-8')
        self.assertIn(RAW_HEADER, readme)
        self.assertIn(PLAN_FLAGS, readme)
        self.assertIn('No timing results exist', readme)
        self.assertIn(RAW_HEADER, (HARNESS / 'harness.cpp').read_text(encoding='utf-8'))
        self.assertIn(f'plan_flags=({PLAN_FLAGS})', (HARNESS / 'build.sh').read_text(encoding='utf-8'))

    def test_review_item8_costs_documented_without_overclaiming(self):
        readme = (HARNESS / 'README.md').read_text(encoding='utf-8')
        self.assertIn('Value-initialization', readme)
        self.assertIn('instrumentation', readme)
        self.assertIn('must not be attributed solely to memory planning', readme)
        backlog = (ROOT / 'tasks' / 'BACKLOG.md').read_text(encoding='utf-8')
        self.assertIn('stronger C++ control', backlog)

    def test_results_readme_states_no_results(self):
        text = (ROOT / 'experiments' / 'V-001' / 'results' / 'README.md').read_text(encoding='utf-8')
        self.assertIn('No timing results exist yet', text)
        self.assertIn('valid=0', text)


if __name__ == '__main__':
    unittest.main()
