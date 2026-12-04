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
WILLIAMS = [('A', 'A+', 'B'), ('A+', 'B', 'A'), ('B', 'A', 'A+'), ('B', 'A+', 'A'), ('A', 'B', 'A+'), ('A+', 'A', 'B')]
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


def run_bin(path, *args):
    return subprocess.run([str(path), *map(str, args)], capture_output=True, text=True)


def check_main(*args):
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check.main(list(args))
    return code, out.getvalue()


def build_mutant(workdir, cxx, mutations):
    """Build a copy of the harness with (file, old, new) replacements; each old must occur once."""
    src = Path(workdir) / 'harness'
    shutil.copytree(HARNESS, src, ignore=shutil.ignore_patterns('build', '__pycache__'))
    for fname, old, new in mutations:
        path = src / fname
        text = path.read_text()
        assert text.count(old) == 1, (fname, old)
        path.write_text(text.replace(old, new))
    env = dict(os.environ, BUILD_DIR=str(Path(workdir) / 'build'), COMPILERS=cxx)
    proc = subprocess.run([str(src / 'build.sh')], env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr)
    return Path(workdir) / 'build' / cxx / 'v001_harness'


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
                code, out = check_main('--binary', str(binary(cxx)), '--levels', '1,2,3,5,large', '--shapes', 'S')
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
                        proc = run_bin(binary(cxx), *args)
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
            exe = build_mutant(d, COMPILERS[0], mutations)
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


if __name__ == '__main__':
    unittest.main()
