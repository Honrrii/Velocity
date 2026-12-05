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
    rows = []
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
                    'radius': '2' if kernel == 'k1' else '-1', 'seed': '1', 'input': 'splitmix64',
                    'compiler': compiler, 'build_variant': variant,
                    'build_id': build_id or (COMPILERS[compiler] if variant == 'primary' else 'ffffffffffffff00'),
                    'launch': str(launch), 'phase': 'warmup' if warm else 'timed',
                    'call': str(b if warm else b - an.WARMUP_BLOCKS), 'block': str(b), 'position': str(pos),
                    'seconds': f'{secs:.9e}', 'minflt': '0', 'peak_temp_bytes': '0', 'expected_peak_temp_bytes': '0',
                    'live_temp_bytes_after': '0', 'temp_allocations': '1', 'expected_temp_allocations': '1',
                    'valid': '1', 'invalid_reason': ''})
    return rows


def dataset(base_k1, base_k2=None, **kw):
    rows = []
    for kernel, h, w, compiler in GATE:
        rows += config_rows(kernel, h, w, compiler, base_k1 if kernel == 'k1' else (base_k2 or base_k1), **kw)
    return rows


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
        code, rep, _ = run(rows)
        self.assertEqual((code, rep['outcome']), (0, 'invalid'))

    def test_supplementary_rows_do_not_enter_the_gate(self):
        base = dataset(NULL, noise=0.005)
        extra = config_rows('k1', 2048, 2048, 'gcc 13.3.0', SUCCESS, variant='native')
        extra += config_rows('k1', 2048, 2048, 'gcc 13.3.0', SUCCESS, variant='uncounted')
        for r in extra[len(extra) // 2:]:
            r['peak_temp_bytes'] = r['live_temp_bytes_after'] = r['temp_allocations'] = 'na'
        code, rep, _ = run(base + extra)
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


def rows_with_where(rows):
    return [dict(r, _where=f'synthetic:{i}') for i, r in enumerate(rows)]


if __name__ == '__main__':
    unittest.main()
