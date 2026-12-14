"""Tests for the pre-registered RQ1 analysis (experiments/V-001/analysis/analyze.py).

All data here is synthetic, generated to follow (or deliberately break) the
harness's raw schema and call schedule. Nothing here is a measurement.
Owner review of PR #4, item 6: clear success, clear failure, inconclusive
results, missing launches, duplicate rows, mixed build identities, invalid
measurements and incorrect schedules; plus the rule details of items 2 and 3.
"""
from pathlib import Path
import contextlib
import csv
import importlib.util
import io
import json
import math
import random
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('v001_analyze', ROOT / 'experiments' / 'V-001' / 'analysis' / 'analyze.py')
an = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(an)

RESAMPLES = 300  # tests only; the pre-registered value is an.RESAMPLES
COMPILERS = {'clang 18.1.3': 'c1a2b3c4d5e6f708', 'gcc 13.3.0': '0a1b2c3d4e5f6071'}
GATE = [(kernel, h, w, compiler) for kernel in ('k1', 'k2') for (h, w) in an.GATE_SHAPES for compiler in COMPILERS]


def config_rows(kernel, h, w, compiler, base, noise=0.01, seed=0, block_sd=0.0, variant='primary', build_id=None,
                launch_base=None):
    """Synthetic rows for one configuration, following the pre-registered schedule.

    base: {version: typical seconds}; launch_base: optional {launch: base} override;
    noise: relative per-call noise; block_sd: relative noise shared by a measurement block.
    """
    rng = random.Random(f'{seed}:{kernel}:{h}:{compiler}:{variant}')
    seqs = an.order_sequences(3)
    radius = 2 if kernel == 'k1' else -1
    rows = []

    def measured(v):  # uncounted builds measure nothing (harness writes "na")
        return 'na' if variant == 'uncounted' else str(v)
    for launch in an.LAUNCHES:
        b_base = (launch_base or {}).get(launch, base)
        for b in range(an.WARMUP_BLOCKS + an.TIMED_CALLS):
            shared = max(0.05, 1 + block_sd * rng.gauss(0, 1))
            for pos, vi in enumerate(seqs[(b + launch) % an.CYCLE]):
                v = an.VERSIONS[vi]
                secs = max(1e-6, b_base[v] * shared * (1 + noise * rng.gauss(0, 1)))
                warm = b < an.WARMUP_BLOCKS
                rows.append({
                    'schema': an.SCHEMA, 'kernel': kernel, 'version': v, 'H': str(h), 'W': str(w),
                    'radius': str(radius), 'seed': '1', 'input': 'splitmix64',
                    'compiler': compiler, 'build_variant': variant,
                    'build_id': build_id or (COMPILERS[compiler] if variant == 'primary' else 'ffffffffffffff00'),
                    'launch': str(launch), 'phase': 'warmup' if warm else 'timed',
                    'call': str(b if warm else b - an.WARMUP_BLOCKS), 'block': str(b), 'position': str(pos),
                    'seconds': f'{secs:.9e}', 'minflt': '0',
                    'peak_temp_bytes': measured(an.expected_peak_bytes(kernel, v, h, w, radius)),
                    'expected_peak_temp_bytes': str(an.expected_peak_bytes(kernel, v, h, w, radius)),
                    'live_temp_bytes_after': measured(0),
                    'temp_allocations': measured(an.expected_allocations(kernel, v)),
                    'expected_temp_allocations': str(an.expected_allocations(kernel, v)),
                    'valid': '1', 'invalid_reason': ''})
    return rows


def launch_major(per_config):
    """Order rows as the formal runner writes them: launch 0 for every configuration, then 1, then 2."""
    return [r for launch in an.LAUNCHES for rows in per_config for r in rows if r['launch'] == str(launch)]


def dataset(base_k1, base_k2=None, extra=(), **kw):
    """The eight gate configurations (plus any extra per-configuration row lists), in launch-major order."""
    per_config = [config_rows(kernel, h, w, compiler, base_k1 if kernel == 'k1' else (base_k2 or base_k1), **kw)
                  for kernel, h, w, compiler in GATE]
    return launch_major(per_config + list(extra))


def write(rows, d, name='raw.csv'):
    path = Path(d) / name
    with open(path, 'w', newline='', encoding='ascii') as f:
        w = csv.DictWriter(f, fieldnames=an.HEADER)
        w.writeheader()
        w.writerows(rows)
    return path


def run(rows, *extra):
    """Run the CLI on rows; return (exit code, report dict or None, stderr)."""
    import json
    with tempfile.TemporaryDirectory() as d:
        path = write(rows, d)
        out = Path(d) / 'report.json'
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = an.main([str(path), '--resamples', str(RESAMPLES), '--out', str(out), *extra])
        report = json.loads(out.read_text()) if out.exists() else None
    return code, report, err.getvalue()


SUCCESS = {'A': 1.0, 'A+': 0.95, 'B': 0.70}
NULL = {'A': 1.0, 'A+': 1.0, 'B': 1.0}


class OutcomeTests(unittest.TestCase):
    def test_clear_success(self):
        code, rep, err = run(dataset(SUCCESS, noise=0.01))
        self.assertEqual(code, 0, err)
        self.assertEqual(rep['outcome'], 'success')
        self.assertTrue(rep['kernels']['k1']['pass'] and rep['kernels']['k2']['pass'])
        self.assertEqual(rep['historical_rule_outcome'], 'pass')
        self.assertFalse(rep['preregistered'])  # test resample count, recorded honestly

    def test_success_needs_only_one_kernel(self):
        code, rep, _ = run(dataset(SUCCESS, NULL, noise=0.005))
        self.assertEqual((code, rep['outcome']), (0, 'success'))
        self.assertTrue(rep['kernels']['k1']['pass'])
        self.assertFalse(rep['kernels']['k2']['pass'])

    def test_clear_failure_is_falsified(self):
        code, rep, _ = run(dataset(NULL, noise=0.005))
        self.assertEqual((code, rep['outcome']), (0, 'falsified'))
        self.assertEqual(rep['historical_rule_outcome'], 'fail')

    def test_noisy_data_is_inconclusive(self):
        code, rep, _ = run(dataset({'A': 1.0, 'A+': 0.97, 'B': 0.88}, noise=0.40))
        self.assertEqual((code, rep['outcome']), (0, 'inconclusive'))
        self.assertGreater(max(k['widest_interval'] for k in rep['kernels'].values()), an.MAX_WIDTH)

    def test_beating_a_but_not_aplus_is_not_success(self):
        # The historical rule passes, but rule 7.1 also needs B to beat A+.
        code, rep, _ = run(dataset({'A': 1.0, 'A+': 0.75, 'B': 0.72}, noise=0.005))
        self.assertEqual((code, rep['outcome']), (0, 'falsified'))
        self.assertEqual(rep['historical_rule_outcome'], 'pass')
        c = next(iter(rep['configs'].values()))
        self.assertTrue(c['comparisons']['B/A']['adr0003_pass'])
        self.assertFalse(c['comparisons']['B/A+']['adr0003_pass'])

    def test_one_slow_launch_fails_the_per_launch_rule(self):
        # Pooled medians and intervals look fine; launch 2 alone is at 0.97.
        slow = {'A': 1.0, 'A+': 0.95, 'B': 0.97}
        rows = dataset(SUCCESS, noise=0.005, launch_base={2: slow})
        code, rep, _ = run(rows)
        self.assertEqual((code, rep['outcome']), (0, 'falsified'))
        c = next(iter(rep['configs'].values()))
        self.assertLessEqual(c['comparisons']['B/A']['paired_interval'][1], an.THRESHOLD)
        self.assertGreater(c['comparisons']['B/A']['per_launch'][2], an.THRESHOLD)

    def test_invalid_measurement_makes_outcome_invalid(self):
        rows = dataset(SUCCESS, noise=0.01)
        rows[100]['valid'] = '0'
        rows[100]['invalid_reason'] = 'peak_mismatch'
        rows[100]['peak_temp_bytes'] = str(int(rows[100]['expected_peak_temp_bytes']) + 4)  # consistent with the reason
        code, rep, _ = run(rows)
        self.assertEqual((code, rep['outcome']), (0, 'invalid'))

    def test_supplementary_rows_do_not_enter_the_gate(self):
        extra = [config_rows('k1', 2048, 2048, 'gcc 13.3.0', SUCCESS, variant='native'),
                 config_rows('k1', 2048, 2048, 'gcc 13.3.0', SUCCESS, variant='uncounted')]
        code, rep, _ = run(dataset(NULL, noise=0.005, extra=extra))
        self.assertEqual((code, rep['outcome']), (0, 'falsified'))
        self.assertEqual(len(rep['supplementary']), 2)
        self.assertEqual(len(rep['configs']), 8)

    def test_deterministic(self):
        rows = dataset(SUCCESS, noise=0.02)
        self.assertEqual(run(rows)[1], run(rows)[1])


class RefusalTests(unittest.TestCase):
    def assertRefused(self, rows, fragment):
        code, rep, err = run(rows)
        self.assertEqual(code, 2, err)
        self.assertEqual(rep['outcome'], 'refused')
        self.assertTrue(any(fragment in p for p in rep['problems']), rep['problems'])

    def test_missing_launch(self):
        rows = [r for r in dataset(SUCCESS) if not (r['kernel'] == 'k2' and r['H'] == '8192' and r['launch'] == '2')]
        self.assertRefused(rows, 'launches')

    def test_missing_gate_configuration(self):
        rows = [r for r in dataset(SUCCESS) if not (r['kernel'] == 'k1' and r['compiler'].startswith('clang'))]
        self.assertRefused(rows, 'missing gate configuration')

    def test_duplicate_rows(self):
        rows = dataset(SUCCESS)
        rows.append(dict(rows[500]))
        self.assertRefused(rows, 'duplicate')

    def test_mixed_build_identities(self):
        rows = dataset(SUCCESS)
        for r in rows:
            if r['kernel'] == 'k2' and r['compiler'] == 'gcc 13.3.0':
                r['build_id'] = 'deadbeefdeadbeef'
        self.assertRefused(rows, 'mixed build_id')

    def test_wrong_order_within_a_block(self):
        rows = dataset(SUCCESS)
        i = next(n for n, r in enumerate(rows) if r['block'] == '10' and r['position'] == '0')
        rows[i]['position'], rows[i + 1]['position'] = '1', '0'
        self.assertRefused(rows, 'schedule')

    def test_launch_without_rotation(self):
        rows = dataset(SUCCESS)
        launch0 = [r for r in rows if r['launch'] == '0' and r['kernel'] == 'k1' and r['H'] == '2048'
                   and r['compiler'] == 'gcc 13.3.0']
        relabeled = [dict(r, launch='1') for r in launch0]
        rows = [r for r in rows if not (r['launch'] == '1' and r['kernel'] == 'k1' and r['H'] == '2048'
                                        and r['compiler'] == 'gcc 13.3.0')] + relabeled
        self.assertRefused(rows, 'schedule')

    def test_missing_timed_call(self):
        rows = dataset(SUCCESS)
        del rows[300]
        self.assertRefused(rows, 'schedule')

    def test_wrong_number_of_calls(self):
        rows = [r for r in dataset(SUCCESS) if int(r['block']) < an.WARMUP_BLOCKS + 21]  # 21 timed, not 24
        self.assertRefused(rows, 'blocks')

    def test_sanitizer_rows(self):
        rows = dataset(SUCCESS) + config_rows('k1', 64, 64, 'gcc 13.3.0', SUCCESS, variant='sanitize')
        self.assertRefused(rows, 'may not produce timing evidence')

    def test_more_than_one_seed(self):
        rows = dataset(SUCCESS)
        rows[0]['seed'] = '2'
        self.assertRefused(rows, 'seed')

    def test_nonpositive_time_and_wrong_input(self):
        rows = dataset(SUCCESS)
        rows[5]['seconds'] = '0'
        rows[6]['input'] = 'ones'
        code, rep, _ = run(rows)
        self.assertEqual(code, 2)
        self.assertEqual(len(rep['problems']), 2)

    def test_wrong_header(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'raw.csv'
            path.write_text('schema,kernel\nv001-raw-2,k1\n')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(an.main([str(path)]), 2)


class MethodTests(unittest.TestCase):
    def test_decision_quantiles_are_bonferroni_over_two_kernels(self):
        lo, hi = an.decision_quantiles()
        self.assertAlmostEqual(lo, 0.0125)
        self.assertAlmostEqual(hi, 0.9875)
        self.assertEqual((an.THRESHOLD, an.MAX_WIDTH, an.RESAMPLES, an.SEED), (0.90, 0.10, 10_000, 20261202))

    def test_paired_block_bootstrap_removes_shared_block_noise(self):
        # Large noise shared by the three calls of a block (e.g. frequency drift)
        # with a stable within-block ratio: the paired interval stays narrow,
        # ADR-0002's unpaired interval does not.
        rows = config_rows('k1', 2048, 2048, 'gcc 13.3.0', {'A': 1.0, 'A+': 0.95, 'B': 0.80},
                           noise=0.002, block_sd=0.25)
        typed = an.validate(rows_with_where(rows))
        res = an.analyze_config(an.config_key(typed[0]), typed, 400)
        self.assertLess(res['comparisons']['B/A']['paired_width'], 0.05)
        self.assertGreater(res['historical']['width'], 3 * res['comparisons']['B/A']['paired_width'])

    def test_bootstrap_resamples_whole_cycles_within_launches(self):
        blocks = {launch: [{'A': float(launch * 100 + i), 'B': float(launch * 100 + i)} for i in range(24)]
                  for launch in an.LAUNCHES}
        captured = []

        class Spy(random.Random):
            def randrange(self, n):
                v = super().randrange(n)
                captured.append((n, v))
                return v
        an.paired_block_bootstrap(blocks, [('B', 'A')], 1, Spy(1))
        self.assertEqual(len(captured), 3 * 4)  # 4 runs of 6 blocks per launch
        self.assertTrue(all(n == 24 for n, _ in captured))

    def test_quantile_interpolation(self):
        self.assertEqual(an.quantile([1.0, 2.0, 3.0, 4.0], 0.5), 2.5)
        self.assertEqual(an.quantile([5.0], 0.9), 5.0)

    def test_schedule_matches_harness_definition(self):
        src = (ROOT / 'experiments' / 'V-001' / 'harness' / 'harness.cpp').read_text()
        self.assertIn('return {{0, 1, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}, {1, 0, 2}, {0, 2, 1}};', src)
        self.assertEqual(an.order_sequences(3), [(0, 1, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0), (1, 0, 2), (0, 2, 1)])
        self.assertIn('seqs[(b + o.launch) % seqs.size()]', src)


def pick(rows, **match):
    """Index of the first row whose fields equal match (string values)."""
    return next(i for i, r in enumerate(rows) if all(r[k] == v for k, v in match.items()))


class AccountingValidationTests(unittest.TestCase):
    """Owner review of PR #4 revision 2, items 1, 2 and 5: raw fields are re-checked, not trusted."""

    def assertRefused(self, rows, fragment):
        code, rep, err = run(rows)
        self.assertEqual(code, 2, err)
        self.assertTrue(any(fragment in p for p in rep['problems']), rep['problems'][:5])

    def test_formulas_match_reference_oracle(self):
        ref_spec = importlib.util.spec_from_file_location('v001_ref', ROOT / 'experiments' / 'V-001' / 'reference.py')
        ref = importlib.util.module_from_spec(ref_spec)
        ref_spec.loader.exec_module(ref)
        for h, w in ((3, 3), (9, 40), (256, 256), (2048, 2048), (8192, 8192), (1999, 3001)):
            for v in an.VERSIONS:
                plan = 'B' if v == 'B' else 'A'
                self.assertEqual(an.expected_peak_bytes('k2', v, h, w, -1), ref.k2_peak_temp_bytes(plan, h, w))
                for r in range(0, (min(h, w) - 1) // 2 + 1, max(1, min(h, w) // 7)):
                    self.assertEqual(an.expected_peak_bytes('k1', v, h, w, r), ref.k1_peak_temp_bytes(plan, h, w, r))

    def test_valid_row_with_peak_mismatch(self):
        rows = dataset(SUCCESS)
        i = pick(rows, version='B', kernel='k1')
        rows[i]['peak_temp_bytes'] = str(int(rows[i]['peak_temp_bytes']) + 4)
        self.assertRefused(rows, 'accounting fields imply')

    def test_valid_row_with_live_bytes(self):
        rows = dataset(SUCCESS)
        rows[pick(rows, version='A+')]['live_temp_bytes_after'] = '16'
        self.assertRefused(rows, "imply ['temp_leak']")

    def test_valid_row_with_wrong_allocation_count(self):
        rows = dataset(SUCCESS)
        rows[pick(rows, version='A', kernel='k2')]['temp_allocations'] = '2'
        self.assertRefused(rows, "imply ['alloc_count_mismatch']")

    def test_expected_fields_must_match_the_formulas(self):
        rows = dataset(SUCCESS)
        i = pick(rows, version='A', kernel='k1')
        rows[i]['expected_peak_temp_bytes'] = rows[i]['peak_temp_bytes'] = '1000'  # self-consistent but wrong
        self.assertRefused(rows, 'is not the analytic')
        rows = dataset(SUCCESS)
        i = pick(rows, version='B', kernel='k2')
        rows[i]['expected_temp_allocations'] = rows[i]['temp_allocations'] = '3'
        self.assertRefused(rows, 'expected_temp_allocations 3 is not 1')

    def test_valid_flag_and_reason_must_agree(self):
        rows = dataset(SUCCESS)
        rows[10]['valid'] = '0'  # no reason given
        self.assertRefused(rows, 'inconsistent with invalid_reason')
        rows = dataset(SUCCESS)
        rows[10]['invalid_reason'] = 'temp_leak'  # valid=1 with a reason, fields clean
        self.assertRefused(rows, 'inconsistent with invalid_reason')
        rows = dataset(SUCCESS)
        rows[10]['valid'], rows[10]['invalid_reason'] = '0', 'temp_leak'  # reason not backed by the fields
        self.assertRefused(rows, 'accounting fields imply no problem')
        rows = dataset(SUCCESS)
        rows[10]['valid'], rows[10]['invalid_reason'] = '0', 'cosmic_ray'
        self.assertRefused(rows, 'known reasons')

    def test_output_mismatch_must_cover_the_whole_launch(self):
        rows = dataset(SUCCESS)
        rows[0]['valid'], rows[0]['invalid_reason'] = '0', 'output_mismatch'
        self.assertRefused(rows, 'output_mismatch on some rows but not all')
        rows = dataset(SUCCESS)
        for r in rows:
            if r['kernel'] == 'k1' and r['H'] == '2048' and r['compiler'] == 'gcc 13.3.0' and r['launch'] == '1':
                r['valid'], r['invalid_reason'] = '0', 'output_mismatch'
        code, rep, _ = run(rows)
        self.assertEqual((code, rep['outcome']), (0, 'invalid'))

    def test_uncounted_rows_must_carry_na(self):
        extra = config_rows('k1', 2048, 2048, 'gcc 13.3.0', SUCCESS, variant='uncounted')
        extra[0]['peak_temp_bytes'] = '40880'
        self.assertRefused(dataset(SUCCESS) + extra, 'must write na')
        extra = config_rows('k1', 2048, 2048, 'gcc 13.3.0', SUCCESS, variant='uncounted')
        extra[0]['valid'], extra[0]['invalid_reason'] = '0', 'peak_mismatch'
        self.assertRefused(dataset(SUCCESS) + extra, 'uncounted build cannot report')

    def test_counted_rows_cannot_carry_na(self):
        rows = dataset(SUCCESS)
        rows[3]['temp_allocations'] = 'na'
        self.assertRefused(rows, 'is not an integer')

    def test_invalid_numeric_values(self):
        cases = [('seconds', 'nan', 'positive and finite'), ('seconds', 'inf', 'positive and finite'),
                 ('seconds', '-1e-3', 'positive and finite'), ('seconds', 'fast', 'not a number'),
                 ('minflt', '-1', 'below 0'), ('minflt', '3.5', 'not an integer'), ('H', '2048.0', 'not an integer'),
                 ('block', '', 'not an integer'), ('valid', '2', 'valid must be 0 or 1'),
                 ('radius', '5000', 'does not fit')]
        for field, value, fragment in cases:
            with self.subTest(field=field, value=value):
                rows = dataset(SUCCESS)
                rows[pick(rows, kernel='k1')][field] = value
                self.assertRefused(rows, fragment)

    def test_seed_must_be_the_preregistered_seed_everywhere(self):
        rows = dataset(SUCCESS)
        for r in rows:
            r['seed'] = '2'  # consistent, but not the pre-registered timing seed
        self.assertRefused(rows, 'not the pre-registered timing seed 1')
        rows = dataset(SUCCESS)
        for r in rows:
            if r['compiler'].startswith('clang'):
                r['seed'] = '7'  # one compiler on another input
        self.assertRefused(rows, 'pre-registered timing seed')


class InterpretationTests(unittest.TestCase):
    """Owner review of PR #4 revision 2, item 3: gate classification and statistical reading are separate."""

    def test_narrow_interval_crossing_threshold_is_not_evidence_of_absence(self):
        # Ratio about 0.90 with little noise: narrow intervals that contain 0.90.
        code, rep, _ = run(dataset({'A': 1.0, 'A+': 1.0, 'B': 0.90}, noise=0.003))
        self.assertEqual(code, 0)
        self.assertEqual((rep['outcome'], rep['gate']), ('falsified', 'not met'))  # historical classification kept
        self.assertEqual(rep['statistical_interpretation'], 'undetermined')
        self.assertLessEqual(max(k['widest_interval'] for k in rep['kernels'].values()), an.MAX_WIDTH)
        positions = {c['comparisons']['B/A']['interval_position'] for c in rep['configs'].values()}
        self.assertIn('straddles', positions)

    def test_interval_wholly_above_threshold_excludes_the_improvement(self):
        code, rep, _ = run(dataset({'A': 1.0, 'A+': 1.0, 'B': 0.97}, noise=0.003))
        self.assertEqual((rep['outcome'], rep['statistical_interpretation']), ('falsified', 'improvement excluded'))
        self.assertTrue(all(k['statistical_interpretation'] == 'improvement excluded' for k in rep['kernels'].values()))

    def test_one_kernel_undetermined_keeps_overall_undetermined(self):
        code, rep, _ = run(dataset({'A': 1.0, 'A+': 1.0, 'B': 0.97}, {'A': 1.0, 'A+': 1.0, 'B': 0.90}, noise=0.003))
        self.assertEqual(rep['kernels']['k1']['statistical_interpretation'], 'improvement excluded')
        self.assertEqual(rep['kernels']['k2']['statistical_interpretation'], 'undetermined')
        self.assertEqual(rep['statistical_interpretation'], 'undetermined')

    def test_success_and_invalid_readings(self):
        _, rep, _ = run(dataset(SUCCESS))
        self.assertEqual((rep['gate'], rep['statistical_interpretation']), ('met', 'improvement supported'))
        rows = dataset(SUCCESS)
        rows[7]['valid'], rows[7]['invalid_reason'] = '0', 'alloc_count_mismatch'
        rows[7]['temp_allocations'] = str(int(rows[7]['expected_temp_allocations']) + 1)
        _, rep, _ = run(rows)
        self.assertEqual((rep['outcome'], rep['gate'], rep['statistical_interpretation']),
                         ('invalid', 'no conclusion', 'no conclusion (invalid data)'))

    def test_interval_position(self):
        self.assertEqual(an.position((0.80, 0.90)), 'meets')
        self.assertEqual(an.position((0.9001, 0.95)), 'excludes')
        self.assertEqual(an.position((0.89, 0.91)), 'straddles')


class ReviewFindingsTests(unittest.TestCase):
    """Regression tests for the review of PR #4 revision 3 (findings 1-5): malformed input must not succeed."""

    def assertRefused(self, rows, fragment):
        code, rep, err = run(rows)
        self.assertEqual(code, 2, err)
        self.assertTrue(any(fragment in p for p in rep['problems']), rep['problems'][:5])

    # Finding 1: build metadata
    def test_blank_build_id_and_bad_compiler_label_are_refused(self):
        rows = dataset(SUCCESS)
        for r in rows:
            if r['compiler'].startswith('clang'):
                r['build_id'], r['compiler'] = '', 'clang 18.not-a-version'
        code, rep, _ = run(rows)
        self.assertEqual(code, 2)
        self.assertTrue(any('build_id' in p for p in rep['problems']))
        self.assertTrue(any('compiler label' in p for p in rep['problems']))

    def test_build_id_format(self):
        for bad in ('', 'C1A2B3C4D5E6F708', 'c1a2b3c4d5e6f70', 'c1a2b3c4d5e6f7080', 'g1a2b3c4d5e6f708', ' c1a2b3c4d5e6f70'):
            with self.subTest(build_id=bad):
                rows = dataset(SUCCESS)
                for r in rows:
                    if r['compiler'].startswith('clang'):
                        r['build_id'] = bad
                self.assertRefused(rows, 'is not 16 lowercase hexadecimal digits')

    def test_compiler_label_format(self):
        for bad in ('clang 18.1', 'clang 18.1.3x', 'Clang 18.1.3', 'clang  18.1.3', 'icx 18.1.3', 'clang 18.1.3 '):
            with self.subTest(label=bad):
                rows = dataset(SUCCESS)
                for r in rows:
                    if r['compiler'].startswith('clang'):
                        r['compiler'] = bad
                self.assertRefused(rows, 'compiler label')

    def test_gate_matches_major_version_not_text_prefix(self):
        for label in ('clang 19.1.0', 'clang 180.1.0', 'gcc 18.1.3'):
            with self.subTest(label=label):
                rows = dataset(SUCCESS)
                for r in rows:
                    if r['compiler'].startswith('clang'):
                        r['compiler'] = label
                self.assertRefused(rows, 'missing gate configuration: k1 2048x2048 clang 18.x primary')

    # Finding 2: recorded order
    def test_reversed_csv_is_refused(self):
        self.assertRefused(list(reversed(dataset(SUCCESS))), '(order)')

    def test_configuration_major_order_is_refused(self):
        rows = sorted(dataset(SUCCESS), key=lambda r: (r['kernel'], r['H'], r['compiler']))  # stable: launches kept
        self.assertRefused(rows, 'launch-major order')

    def test_interleaved_runs_are_refused(self):
        rows = dataset(SUCCESS)
        rows[10], rows[100] = rows[100], rows[10]  # rows of two runs swapped
        self.assertRefused(rows, '(order)')

    def test_rows_out_of_order_within_a_run_are_refused(self):
        rows = dataset(SUCCESS)
        rows[30], rows[31] = rows[31], rows[30]  # still a valid schedule after sorting, but not as written
        self.assertRefused(rows, 'as written (order)')

    def test_configuration_order_must_be_the_same_in_every_launch_pass(self):
        per_config = [config_rows(kernel, h, w, compiler, SUCCESS) for kernel, h, w, compiler in GATE]
        rows = [r for launch in an.LAUNCHES
                for rs in (per_config if launch != 2 else list(reversed(per_config)))
                for r in rs if r['launch'] == str(launch)]
        self.assertRefused(rows, 'configuration order differs between launch passes')

    def test_analysis_takes_exactly_one_csv(self):
        rows = dataset(SUCCESS)
        with tempfile.TemporaryDirectory() as d:
            first = write(rows[:len(rows) // 2], d, 'a.csv')
            second = write(rows[len(rows) // 2:], d, 'b.csv')
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = an.main([str(first), str(second), '--resamples', str(RESAMPLES)])
        self.assertEqual(code, 2)
        self.assertIn('exactly one session CSV', err.getvalue())

    def test_analysis_refuses_header_only_extra_csv(self):
        with tempfile.TemporaryDirectory() as d:
            session = write(dataset(SUCCESS), d, 'session.csv')
            extra = write([], d, 'header-only.csv')
            out = Path(d) / 'report.json'
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = an.main([str(session), str(extra), '--resamples', str(RESAMPLES),
                                '--out', str(out)])
            self.assertEqual(code, 2)
            self.assertIn('exactly one session CSV', stderr.getvalue())
            self.assertEqual(stdout.getvalue(), '')
            self.assertEqual(json.loads(out.read_text())['outcome'], 'refused')

    # Finding 3: invalid runs are not scored
    def test_invalid_gate_is_not_scored(self):
        rows = dataset(SUCCESS)
        i = pick(rows, kernel='k1', version='B')
        rows[i]['valid'], rows[i]['invalid_reason'], rows[i]['live_temp_bytes_after'] = '0', 'temp_leak', '16'
        code, rep, _ = run(rows)
        self.assertEqual(code, 0)
        self.assertEqual((rep['outcome'], rep['gate'], rep['historical_rule_outcome'], rep['statistical_interpretation']),
                         ('invalid', 'no conclusion', 'no conclusion', 'no conclusion (invalid data)'))
        for c in rep['configs'].values():
            self.assertNotIn('comparisons', c)
            self.assertNotIn('historical', c)
        self.assertEqual(sum(c['invalid_rows'] for c in rep['configs'].values()), 1)
        self.assertEqual(sum(c['invalid_reasons'].get('temp_leak', 0) for c in rep['configs'].values()), 1)
        for k in rep['kernels'].values():
            self.assertNotIn('pass', k)
            self.assertNotIn('historical_pass', k)

    def test_invalid_supplementary_run_gets_diagnostics_only(self):
        extra = config_rows('k1', 2048, 2048, 'gcc 13.3.0', SUCCESS, variant='native')
        extra[5]['valid'], extra[5]['invalid_reason'] = '0', 'temp_leak'
        extra[5]['live_temp_bytes_after'] = '16'
        code, rep, _ = run(dataset(SUCCESS, extra=[extra]))
        self.assertEqual((code, rep['outcome']), (0, 'success'))
        entry = next(iter(rep['supplementary'].values()))
        self.assertFalse(entry['valid'])
        self.assertNotIn('rho', entry)

    # Finding 4: numerical safety
    def test_huge_finite_times_do_not_overflow_the_median(self):
        code, rep, _ = run(dataset({'A': 9.1e307, 'A+': 9.1e307, 'B': 8.9e307}, noise=0.001))
        self.assertEqual(code, 0)
        self.assertNotEqual(rep['outcome'], 'success')
        for c in rep['configs'].values():
            self.assertAlmostEqual(c['comparisons']['B/A']['rho'], 8.9 / 9.1, delta=0.01)
        self.assertEqual(an.median([1.7e308, 1.7e308]), 1.7e308)
        self.assertEqual(an.median([1.0, 3.0, 2.0, 4.0]), 2.5)

    def test_nonfinite_derived_ratio_is_refused(self):
        # Finite inputs whose ratio overflows: B near 1e308 s, A clamped to 1e-6 s by the generator.
        self.assertRefused(dataset({'A': 1e-9, 'A+': 1e-9, 'B': 1e308}, noise=0.001), 'not finite and positive')
        for num, den in ((1e-300, 1e300), (1e308, 1e-308), (1.0, 0.0), (math.nan, 1.0)):
            with self.subTest(num=num, den=den):
                with self.assertRaises(an.Refused):
                    an.checked_ratio(num, den, 'test')
        self.assertEqual(an.checked_ratio(8.9e307, 9.1e307, 'test'), 8.9e307 / 9.1e307)

    # Finding 5: strict CSV
    def test_malformed_quoting_is_refused_with_file_and_line(self):
        rows = dataset(SUCCESS)
        with tempfile.TemporaryDirectory() as d:
            path = write(rows, d)
            path.write_text(path.read_text().replace('clang 18.1.3', '"clang "18.1.3', 1))
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = an.main([str(path), '--resamples', str(RESAMPLES)])
        self.assertEqual(code, 2)
        self.assertRegex(err.getvalue(), r'raw\.csv:\d+: malformed CSV')

    def test_non_ascii_bytes_are_refused(self):
        rows = dataset(SUCCESS)
        with tempfile.TemporaryDirectory() as d:
            path = write(rows, d)
            path.write_bytes(path.read_bytes().replace(b'gcc 13.3.0', b'gcc 13.3.\xc2\xb0', 1))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(an.main([str(path), '--resamples', str(RESAMPLES)]), 2)


def rows_with_where(rows):
    return [dict(r, _where=f'synthetic:{i}') for i, r in enumerate(rows)]


if __name__ == '__main__':
    unittest.main()
