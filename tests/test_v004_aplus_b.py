"""Tests for versions A+ and B of the V-001 kernels (task V-004, ADR-0003 Proposed).

Builds experiments/V-001/harness for every available C++ compiler and checks:
A+ is version A with default-initialized temporaries and nothing else changed;
A, A+ and B are bit-identical to each other and to the Python oracle at
small, boundary, non-square and full shapes, with NaN/Inf and the large
window; every call's peak temporary bytes and allocation count match
independent formulas; poisoned allocation exposes uninitialized reads; the
ring schedule never overwrites a row before its last use; the three-version
timing order is a balanced Williams design; and output disagreement
invalidates a timing run. Nothing here measures or asserts performance.
"""
from pathlib import Path
import csv
import hashlib
import importlib.util
import itertools
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / 'experiments' / 'V-001' / 'harness'
ADR = ROOT / 'docs' / 'decisions' / '0003-three-way-rq1-comparison.md'

_spec = importlib.util.spec_from_file_location('v001_check_v004', HARNESS / 'check.py')
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)
ref = check.ref

COMPILERS = [c for c in ('clang++', 'g++') if shutil.which(c)]
# Block orders in schedule order (revised after the PR #4 review, item 7: balanced across block boundaries too).
WILLIAMS = [('A', 'A+', 'B'), ('A+', 'B', 'A'), ('B', 'A', 'A+'), ('B', 'A+', 'A'), ('A+', 'A', 'B'), ('A', 'B', 'A+')]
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
    """The timing binary (ordinary allocation functions)."""
    return Path(_build_dir.name) / cxx / 'v001_harness'


def check_binary(cxx):
    """The correctness-only binary (poisoned allocation available)."""
    return Path(_build_dir.name) / cxx / 'v001_check'


def run_bin(path, *args):
    return subprocess.run([str(path), *map(str, args)], capture_output=True, text=True)


def check_main(*args):
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check.main(list(args))
    return code, out.getvalue()


def build_mutant(workdir, cxx, mutations, *build_args, exe='v001_check'):
    """Build a copy of the harness with (file, old, new) replacements; each old must occur once."""
    src = Path(workdir) / 'harness'
    shutil.copytree(HARNESS, src, ignore=shutil.ignore_patterns('build', '__pycache__'))
    for fname, old, new in mutations:
        path = src / fname
        text = path.read_text()
        assert text.count(old) == 1, (fname, old)
        path.write_text(text.replace(old, new))
    env = dict(os.environ, BUILD_DIR=str(Path(workdir) / 'build'), COMPILERS=cxx)
    proc = subprocess.run([str(src / 'build.sh'), *build_args], env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr)
    suffix = {'': '', '--native': '-native', '--sanitize': '-sanitize', '--uncounted': '-uncounted'}[
        build_args[0] if build_args else '']
    return Path(workdir) / 'build' / (cxx + suffix) / exe


def strip_comments(text):
    lines = []
    for line in text.splitlines():
        line = re.sub(r'//.*$', '', line).rstrip()
        if line:
            lines.append(line)
    return lines


class SourceTests(unittest.TestCase):
    def test_aplus_equals_a_except_initialization(self):
        # ADR-0003 section 1: A+ differs from A only in the allocator's construct.
        a = (HARNESS / 'kernels_a.cpp').read_text()
        aplus = (HARNESS / 'kernels_aplus.cpp').read_text()
        normalized = (aplus.replace('TempVecNoInit<', 'TempVec<')
                      .replace('void k1_aplus(', 'void k1_a(').replace('float k2_aplus(', 'float k2_a('))
        self.assertEqual(strip_comments(normalized), strip_comments(a))
        self.assertEqual(aplus.count('TempVecNoInit<float>'), 4)
        self.assertNotIn('TempVecNoInit', a)

    def test_version_a_source_unchanged_since_pr3(self):
        # Version A is the preserved historical baseline (ADR-0003). Changing it needs an ADR.
        digest = hashlib.sha256((HARNESS / 'kernels_a.cpp').read_bytes()).hexdigest()
        self.assertEqual(digest[:16], 'abaf8d2718b28b96', 'kernels_a.cpp changed: version A must stay as merged in PR #3')

    def test_b_uses_no_zero_fill_and_shared_helpers(self):
        b = (HARNESS / 'kernels_b.cpp').read_text()
        self.assertIn('TempVecNoInit<float> ring(ku * w_out)', b)
        self.assertIn('TempVecNoInit<float> ring(3 * w_out)', b)
        self.assertNotIn('TempVec<float>', b)
        for helper in ('k1_hsum_row', 'k1_vsum_row', 'k2_blur_x_row', 'k2_fused_row_sum', 'RingCursor'):
            self.assertIn(helper, b)


class AdrTests(unittest.TestCase):
    def test_adr_is_proposed_and_preserves_historical_rule(self):
        text = ADR.read_text(encoding='utf-8')
        self.assertIn('Status: **Proposed**', text)
        self.assertIn('The historical rule is preserved verbatim', text)
        self.assertIn('both A and A+', text)
        self.assertIn('**No timing measurement has been taken.**', text)
        self.assertIn('Pre-registration', text)
        for seq in WILLIAMS:
            self.assertIn('(' + ', '.join(seq) + ')', text)

    def test_adr_memory_tables_match_formulas(self):
        text = ADR.read_text(encoding='utf-8')
        shapes = {'S': (256, 256), 'M': (2048, 2048), 'L': (8192, 8192), 'N': (1999, 3001)}
        k1 = text[text.index('K1 (box filter), r = 2:'):text.index('K1 at M with other radii')]
        k2 = text[text.index('K2 (blur → affine → sum):'):text.index('Formulas:')]
        for sid, (h, w) in shapes.items():
            with self.subTest(shape=sid):
                row1 = next(line for line in k1.splitlines() if line.startswith(f'| {sid} '))
                nums1 = [int(c.replace(',', '')) for c in re.findall(r'\| ([\d,]+) ', row1 + ' ')]
                self.assertEqual(nums1[:2], [ref.k1_peak_temp_bytes('A', h, w, 2), ref.k1_peak_temp_bytes('B', h, w, 2)])
                row2 = next(line for line in k2.splitlines() if line.startswith(f'| {sid} '))
                nums2 = [int(c.replace(',', '')) for c in re.findall(r'\| ([\d,]+) ', row2 + ' ')]
                total_a = 4 * (h * (w - 2) + 2 * (h - 2) * (w - 2))
                self.assertEqual(nums2, [ref.k2_peak_temp_bytes('A', h, w), ref.k2_peak_temp_bytes('B', h, w),
                                         total_a, total_a])


@unittest.skipUnless(COMPILERS, 'no C++ compiler (clang++ or g++) installed; harness not built')
class CorrectnessTests(unittest.TestCase):
    def test_selftest_ring_audit_fused_helper_and_williams(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                proc = run_bin(binary(cxx), 'selftest')
                self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_all_versions_match_reference_levels_1_2_3_5_and_large_window(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                for exe in (check_binary(cxx), binary(cxx)):  # with and without poisoning
                    code, out = check_main('--binary', str(exe), '--levels', '1,2,3,5,large', '--shapes', 'S')
                    self.assertEqual(code, 0, out)

    def test_levels_3_and_4_at_shape_n(self):
        # N = 1999 x 3001: odd, non-square; many ring wrap-arounds; vector remainders.
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                code, out = check_main('--binary', str(binary(cxx)), '--levels', '3,4', '--shapes', 'N')
                self.assertEqual(code, 0, out)

    def test_peak_bytes_and_allocations_per_version(self):
        cases = [('k1', 64, 64, 0), ('k1', 64, 64, 2), ('k1', 31, 8, 3), ('k1', 9, 40, 4), ('k1', 1, 1, 0),
                 ('k2', 23, 31, None), ('k2', 3, 3, None), ('k2', 200, 5, None)]
        for cxx in COMPILERS:
            for kernel, h, w, r in cases:
                for v in check.VERSIONS:
                    with self.subTest(compiler=cxx, kernel=kernel, shape=(h, w), radius=r, version=v):
                        args = ['run', kernel, '--shape', f'{h}x{w}', '--version', v, '--poison']
                        args += ['--radius', r] if r is not None else []
                        proc = run_bin(check_binary(cxx), *args)
                        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                        st = check.parse_status(proc.stdout)
                        self.assertEqual(int(st['peak_temp_bytes']),
                                         check.expected_peak(kernel, v, h, w, r if r is not None else -1))
                        self.assertEqual(int(st['temp_allocations']), check.expected_allocations(kernel, v))
                        self.assertEqual(st['leaked_temp_bytes'], '0')

    def test_b_peak_is_window_rows_not_image_rows(self):
        # Analytic memory comparison, measured: B's peak scales with k (K1) or 3 (K2), not with H.
        cxx = COMPILERS[0]
        for h in (16, 64, 256):
            st = check.parse_status(run_bin(binary(cxx), 'run', 'k1', '--shape', f'{h}x40', '--radius', 3,
                                            '--version', 'B').stdout)
            self.assertEqual(int(st['peak_temp_bytes']), 4 * 7 * (40 - 6))
            st = check.parse_status(run_bin(binary(cxx), 'run', 'k2', '--shape', f'{h}x40', '--version', 'B').stdout)
            self.assertEqual(int(st['peak_temp_bytes']), 4 * 3 * 38)


@unittest.skipUnless(COMPILERS, 'no C++ compiler (clang++ or g++) installed; harness not built')
class TimingProtocolTests(unittest.TestCase):
    """Format and protocol only: no timing value is examined beyond being positive."""

    def _rows(self, cxx, *args):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'raw.csv'
            proc = run_bin(binary(cxx), 'time', *args, '--csv', path)
            rows = list(csv.DictReader(path.read_text().splitlines())) if path.exists() else None
        return proc, rows

    def test_three_versions_follow_williams_design(self):
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                proc, rows = self._rows(cxx, 'k2', '--shape', '20x24', '--versions', 'A,A+,B', '--warmup', 0,
                                        '--calls', 12)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                blocks = {}
                for r in rows:
                    blocks.setdefault(int(r['block']), []).append((int(r['position']), r['version']))
                seqs = [tuple(v for _, v in sorted(blocks[b])) for b in sorted(blocks)]
                self.assertEqual(seqs, WILLIAMS * 2)
                for v in check.VERSIONS:
                    mine = [r for r in rows if r['version'] == v]
                    self.assertEqual(len(mine), 12)
                    self.assertEqual(sorted(int(r['call']) for r in mine), list(range(12)))
                    positions = [int(r['position']) for r in mine]
                    self.assertEqual([positions.count(p) for p in range(3)], [4, 4, 4])
                pairs = {}
                for seq in seqs:
                    for a, b in zip(seq, seq[1:]):
                        pairs[(a, b)] = pairs.get((a, b), 0) + 1
                self.assertEqual(pairs, {pair: 4 for pair in itertools.permutations(check.VERSIONS, 2)})
                for r in rows:
                    self.assertEqual((r['valid'], r['invalid_reason']), ('1', ''))
                    self.assertEqual(int(r['temp_allocations']), check.expected_allocations('k2', r['version']))
                    self.assertEqual(int(r['peak_temp_bytes']), check.expected_peak('k2', r['version'], 20, 24, -1))
                    self.assertGreater(float(r['seconds']), 0.0)

    def test_default_calls_is_24_for_three_versions_and_21_otherwise(self):
        cxx = COMPILERS[0]
        _, rows = self._rows(cxx, 'k1', '--shape', '12x12', '--versions', 'A,A+,B', '--warmup', 0)
        self.assertEqual(len(rows), 3 * 24)
        _, rows = self._rows(cxx, 'k1', '--shape', '12x12', '--versions', 'A,B', '--warmup', 0)
        self.assertEqual(len(rows), 2 * 21)
        self.assertEqual([r['version'] for r in rows[:4]], ['A', 'B', 'B', 'A'])  # ABBA kept for two versions

    def test_three_version_calls_must_be_whole_cycles(self):
        for calls in (1, 7, 21, 25):
            with self.subTest(calls=calls):
                proc, rows = self._rows(COMPILERS[0], 'k1', '--shape', '12x12', '--versions', 'A,A+,B', '--calls', calls)
                self.assertEqual(proc.returncode, 2)
                self.assertIsNone(rows)

    def test_time_rejects_poison_and_bad_version_lists(self):
        cxx = COMPILERS[0]
        for extra in (['--poison'], ['--versions', 'A,A'], ['--versions', 'A,C'], ['--versions', '']):
            with self.subTest(extra=extra):
                proc, rows = self._rows(cxx, 'k1', '--shape', '12x12', *extra)
                self.assertEqual(proc.returncode, 2)
                self.assertIsNone(rows)


@unittest.skipUnless(COMPILERS, 'no C++ compiler (clang++ or g++) installed; harness not built')
class MutationTests(unittest.TestCase):
    """Defects injected into scratch copies must be detected."""

    def test_poison_exposes_uninitialized_reads(self):
        # B without its K1 prologue reads ring slots never written; A+ without
        # the first s1 row reads an unwritten row. Poison turns both into NaN.
        mutations = [
            ('kernels_b.cpp', 'for (std::size_t y = 0; y + 1 < ku; ++y) k1_hsum_row(',
             'for (std::size_t y = 1; y + 1 < ku; ++y) k1_hsum_row('),
            ('kernels_aplus.cpp', 'for (std::size_t y = 0; y < h; ++y) k2_blur_x_row(',
             'for (std::size_t y = 1; y < h; ++y) k2_blur_x_row('),
        ]
        with tempfile.TemporaryDirectory() as d:
            exe = build_mutant(d, COMPILERS[0], mutations)
            for args in (['k1', '--shape', '20x20', '--radius', 2, '--versions', 'A,B'],
                         ['k2', '--shape', '20x20', '--versions', 'A,A+']):
                with self.subTest(args=args):
                    proc = run_bin(exe, 'compare', *args, '--poison')
                    self.assertEqual(proc.returncode, 3, proc.stdout)
                    self.assertIn('status=FAILED', proc.stdout)

    def test_ring_overwrite_before_use_is_detected(self):
        # Writing the newest row into the *first* slot destroys a row still needed.
        mutations = [('kernels_b.cpp', 'ring.data() + c.newest * w_out);\n        k1_vsum_row',
                      'ring.data() + c.first * w_out);\n        k1_vsum_row')]
        with tempfile.TemporaryDirectory() as d:
            exe = build_mutant(d, COMPILERS[0], mutations)
            proc = run_bin(exe, 'compare', 'k1', '--shape', '20x20', '--radius', 2, '--poison')
            self.assertEqual(proc.returncode, 3, proc.stdout)
            code, out = check_main('--binary', str(exe), '--levels', '2', '--versions', 'B')
            self.assertEqual(code, 1, out)

    def test_output_mismatch_invalidates_timing(self):
        # K1 B differs from the first call: the pre-check aborts before any row.
        # K2 B starts to differ after two calls: the post-check marks every row.
        mutations = [
            ('kernels_b.cpp', '        c.advance();\n    }\n}\n\n// K2',
             '        c.advance();\n    }\n    out[0] += 1.0f;\n}\n\n// K2'),
            ('kernels_b.cpp', '    for (std::size_t y = 0; y < h_out; ++y) total += row_sums[y];\n    return total;',
             '    for (std::size_t y = 0; y < h_out; ++y) total += row_sums[y];\n'
             '    static int calls = 0;\n    if (++calls > 2) total += 1.0f;\n    return total;'),
        ]
        with tempfile.TemporaryDirectory() as d:
            exe = build_mutant(d, COMPILERS[0], mutations, exe='v001_harness')
            path = Path(d) / 'k1.csv'
            proc = run_bin(exe, 'time', 'k1', '--shape', '16x16', '--versions', 'A,A+,B', '--csv', path,
                           '--warmup', 0, '--calls', 6)
            self.assertEqual(proc.returncode, 3)
            self.assertIn('no rows written', proc.stderr)
            self.assertFalse(path.exists())
            path = Path(d) / 'k2.csv'
            proc = run_bin(exe, 'time', 'k2', '--shape', '16x16', '--versions', 'A,A+,B', '--csv', path,
                           '--warmup', 0, '--calls', 6)
            self.assertEqual(proc.returncode, 3)
            rows = list(csv.DictReader(path.read_text().splitlines()))
            self.assertEqual(len(rows), 18)
            for r in rows:
                self.assertEqual(r['valid'], '0')
                self.assertIn('output_mismatch', r['invalid_reason'])


@unittest.skipUnless(COMPILERS, 'no C++ compiler (clang++ or g++) installed; harness not built')
class Pr4ReviewTests(unittest.TestCase):
    """Regression tests for the owner's review of PR #4 (items 1, 4, 5, 7, 8)."""

    def test_precheck_failure_writes_no_rows(self):
        # Item 1: an accounting failure in the untimed pre-check aborts the run.
        mutations = [('kernels_b.cpp', '    TempVecNoInit<float> ring(ku * w_out);\n',
                      '    TempVecNoInit<float> ring(ku * w_out);\n    { TempVecNoInit<float> extra(1); }\n')]
        with tempfile.TemporaryDirectory() as d:
            exe = build_mutant(d, COMPILERS[0], mutations, exe='v001_harness')
            path = Path(d) / 'raw.csv'
            proc = run_bin(exe, 'time', 'k1', '--shape', '16x16', '--versions', 'A,A+,B', '--csv', path,
                           '--warmup', 0, '--calls', 6)
            self.assertEqual(proc.returncode, 3)
            self.assertIn('pre-check call of B failed (peak_mismatch;alloc_count_mismatch); no rows written', proc.stderr)
            self.assertFalse(path.exists())

    def test_poisoning_is_confined_to_the_correctness_binary(self):
        # Item 4: v001_harness keeps the library's allocation functions and cannot poison;
        # v001_check can poison and cannot time.
        for cxx in COMPILERS:
            with self.subTest(compiler=cxx):
                self.assertEqual(check.parse_status(run_bin(binary(cxx), 'info').stdout)['poison_supported'], '0')
                self.assertEqual(check.parse_status(run_bin(check_binary(cxx), 'info').stdout)['poison_supported'], '1')
                self.assertEqual(run_bin(binary(cxx), 'run', 'k1', '--shape', '9x9', '--poison').returncode, 2)
                with tempfile.TemporaryDirectory() as d:
                    path = Path(d) / 'raw.csv'
                    proc = run_bin(check_binary(cxx), 'time', 'k1', '--shape', '9x9', '--csv', path)
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn('correctness binary', proc.stderr)
                    self.assertFalse(path.exists())
                if shutil.which('nm'):
                    defined = subprocess.run(['nm', '-C', '--defined-only', str(binary(cxx))], capture_output=True,
                                             text=True).stdout
                    self.assertNotIn('operator new', defined)
                    defined = subprocess.run(['nm', '-C', '--defined-only', str(check_binary(cxx))],
                                             capture_output=True, text=True).stdout
                    self.assertIn('operator new(unsigned long)', defined)
                info = (Path(_build_dir.name) / cxx / 'BUILD_INFO.txt').read_text()
                links = [line for line in info.splitlines() if ' -o ' in line and '.o ' in line and ' -c ' not in line]
                self.assertEqual(len(links), 2)
                self.assertTrue(any('poison_none.o' in line and 'v001_harness' in line for line in links))
                self.assertTrue(any('poison_alloc.o' in line and 'v001_check' in line for line in links))

    def test_schedule_is_balanced_across_blocks_and_rotated_by_launch(self):
        # Item 7, from the harness's own CSV: within the timed stream of each launch
        # (taken cyclically), every ordered pair of different versions is adjacent
        # equally often, a version never follows itself, and launches start differently.
        cxx = COMPILERS[0]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'raw.csv'
            for launch in (0, 1, 2):
                proc = run_bin(binary(cxx), 'time', 'k1', '--shape', '12x14', '--versions', 'A,A+,B', '--csv', path,
                               '--launch', launch)
                self.assertEqual(proc.returncode, 0, proc.stderr)
            rows = list(csv.DictReader(path.read_text().splitlines()))
        firsts = []
        for launch in '012':
            mine = sorted((r for r in rows if r['launch'] == launch), key=lambda r: (int(r['block']), int(r['position'])))
            firsts.append(mine[0]['version'])
            timed = [r['version'] for r in mine if r['phase'] == 'timed']
            self.assertEqual(len(timed), 72)
            pairs = {}
            for a, b in zip(timed, timed[1:] + timed[:1]):
                pairs[(a, b)] = pairs.get((a, b), 0) + 1
            self.assertEqual(pairs, {pair: 12 for pair in itertools.permutations(check.VERSIONS, 2)})
        self.assertEqual(sorted(firsts), sorted(check.VERSIONS))

    def test_harness_output_passes_the_analysis_schedule_validator(self):
        spec = importlib.util.spec_from_file_location('v001_an', ROOT / 'experiments' / 'V-001' / 'analysis' / 'analyze.py')
        an = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(an)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'raw.csv'
            for launch in (0, 1, 2):  # launch-major, as the formal runner writes
                for kernel in (['k1', '--radius', 2], ['k2']):
                    proc = run_bin(binary(COMPILERS[0]), 'time', *kernel, '--shape', '14x15', '--versions', 'A,A+,B',
                                   '--csv', path, '--launch', launch)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(an.validate(an.load_rows([str(path)]))), 2 * 3 * 27 * 3)

    def test_uncounted_variant_is_supplementary_only(self):
        # Item 8: counters compiled out; outputs still checked; rows marked "uncounted" with "na" accounting.
        cxx = COMPILERS[0]
        with tempfile.TemporaryDirectory() as d:
            exe = build_mutant(d, cxx, [], '--uncounted', exe='v001_harness')
            info = check.parse_status(run_bin(exe, 'info').stdout)
            self.assertEqual((info['build_variant'], info['accounting']), ('uncounted', 'off'))
            self.assertNotEqual(info['build_id'], check.parse_status(run_bin(binary(cxx), 'info').stdout)['build_id'])
            code, out = check_main('--binary', str(exe), '--levels', '2,3', '--versions', 'A,A+,B')
            self.assertEqual(code, 0, out)
            path = Path(d) / 'raw.csv'
            proc = run_bin(exe, 'time', 'k2', '--shape', '20x24', '--versions', 'A,A+,B', '--csv', path,
                           '--warmup', 0, '--calls', 6)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rows = list(csv.DictReader(path.read_text().splitlines()))
            self.assertEqual(len(rows), 18)
            for r in rows:
                self.assertEqual(r['build_variant'], 'uncounted')
                self.assertEqual((r['peak_temp_bytes'], r['live_temp_bytes_after'], r['temp_allocations']),
                                 ('na', 'na', 'na'))
                self.assertEqual(r['valid'], '1')
            build_sh = (HARNESS / 'build.sh').read_text()
            self.assertIn('extra=(-DV001_UNCOUNTED=1)', build_sh)
            # The analysis accepts real uncounted rows (na accounting) once the schedule is complete.
            spec = importlib.util.spec_from_file_location('v001_an_u', ROOT / 'experiments' / 'V-001' / 'analysis' /
                                                          'analyze.py')
            an = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(an)
            full = Path(d) / 'full.csv'
            for launch in (0, 1, 2):
                self.assertEqual(run_bin(exe, 'time', 'k2', '--shape', '20x24', '--versions', 'A,A+,B', '--csv', full,
                                         '--launch', launch).returncode, 0)
            self.assertEqual(len(an.validate(an.load_rows([str(full)]))), 3 * 27 * 3)

    @unittest.skipUnless(shutil.which('valgrind') or os.environ.get('V001_REQUIRE_VALGRIND') == '1',
                         'valgrind not installed (CI sets V001_REQUIRE_VALGRIND=1, so there this test cannot skip)')
    def test_valgrind_memcheck_clean_and_detects_uninitialized_reads(self):
        # Item 5: independent of NaN poisoning; runs on the ordinary timing binary.
        # Approved as a correctness-only CI dependency (owner review of PR #4 revision 2, item 4).
        self.assertIsNotNone(shutil.which('valgrind'), 'V001_REQUIRE_VALGRIND=1 but valgrind is not installed')
        cxx = COMPILERS[0]
        proc = subprocess.run([str(HARNESS / 'memcheck.sh'), str(binary(cxx)), '--quick'], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        mutations = [('kernels_aplus.cpp', 'for (std::size_t y = 0; y < h; ++y) k2_blur_x_row(',
                      'for (std::size_t y = 1; y < h; ++y) k2_blur_x_row(')]
        with tempfile.TemporaryDirectory() as d:
            exe = build_mutant(d, cxx, mutations, exe='v001_harness')
            proc = subprocess.run([str(HARNESS / 'memcheck.sh'), str(exe), '--quick'], capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('uninitialised', proc.stderr)


if __name__ == '__main__':
    unittest.main()
