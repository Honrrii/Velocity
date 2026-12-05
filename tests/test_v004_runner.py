"""Tests for the formal RQ1 runner (experiments/V-001/run_formal.py).

Owner review of PR #4 revision 2, item 6: the runner is prepared but must not
measure before the owner accepts ADR-0003. These tests only use --dry-run and
the refusal paths; nothing is built or timed.
"""
from pathlib import Path
import argparse
import contextlib
import importlib.util
import io
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('v001_run_formal', ROOT / 'experiments' / 'V-001' / 'run_formal.py')
rf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rf)
_aspec = importlib.util.spec_from_file_location('v001_an_rf', ROOT / 'experiments' / 'V-001' / 'analysis' / 'analyze.py')
an = importlib.util.module_from_spec(_aspec)
_aspec.loader.exec_module(an)


def args(**kw):
    base = dict(label='t', dry_run=True, authorize=None, cpu=1, max_load=0.5, min_free_gib=3.0, with_native=False)
    base.update(kw)
    return argparse.Namespace(**base)


def main_quiet(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = rf.main(argv)
    return code, out.getvalue(), err.getvalue()


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.evidence = Path('/nonexistent/evidence')
        self.build = Path('/nonexistent/build')
        self.steps = rf.plan(args(), self.evidence, self.build)
        self.times = [s for s in self.steps if s[0].startswith('time')]

    def test_correctness_gate_precedes_all_timing(self):
        names = [s[0] for s in self.steps]
        first_time = names.index('time launch 0')
        for required in ('build', 'selftest', 'check', 'memcheck'):
            self.assertIn(required, names[:first_time])
            self.assertNotIn(required, names[first_time:])
        self.assertEqual(names[-1], 'analyze')
        checks = [s[1] for s in self.steps if s[0] == 'check']
        for cxx in rf.COMPILERS:
            for exe in ('v001_check', 'v001_harness'):  # both primary binaries checked at all four shapes
                self.assertTrue(any(str(self.build / cxx / exe) in a and 'S,M,L,N' in a for a in checks), (cxx, exe))
        memchecks = [s[1] for s in self.steps if s[0] == 'memcheck']
        self.assertEqual(sorted(m[1] for m in memchecks), sorted(str(self.build / c / 'v001_harness') for c in rf.COMPILERS))

    def test_launch_major_order_with_fixed_configuration_order(self):
        per_launch = len(rf.CONFIGS)
        self.assertEqual(len(self.times), 3 * per_launch)
        for i, step in enumerate(self.times):
            self.assertEqual(step[0], f'time launch {i // per_launch}')
        strip = [[a for a in s[1] if a not in ('0', '1', '2')] for s in self.times]
        self.assertEqual(strip[:per_launch], strip[per_launch:2 * per_launch])
        self.assertEqual(strip[:per_launch], strip[2 * per_launch:])

    def test_every_timing_command_is_pinned_and_preregistered(self):
        for name, argv, env, out, policy in self.times:
            cmd = shlex.join(argv)
            self.assertEqual(argv[:3], ['taskset', '-c', '1'])
            self.assertTrue(argv[3].endswith('/v001_harness'), cmd)  # never the correctness binary
            self.assertNotIn('v001_check', cmd)
            self.assertNotIn('--poison', cmd)
            for flag in ('--seed 1', '--versions A,A+,B', '--warmup 3', '--calls 24'):
                self.assertIn(flag, cmd)
            self.assertIn(f'--csv {self.evidence / "raw.csv"}', cmd)
            self.assertEqual(policy, 'continue-on-3')

    def test_all_gate_configurations_are_planned(self):
        # The analysis's eight gate configurations (primary build = a directory named after the compiler).
        gate = set()
        for _, argv, _, _, _ in self.times:
            build_dir = Path(argv[3]).parent.name
            if build_dir not in rf.COMPILERS:
                continue
            kernel = argv[5]
            h, w = map(int, argv[argv.index('--shape') + 1].split('x'))
            radius = int(argv[argv.index('--radius') + 1]) if '--radius' in argv else -1
            if (h, w) in an.GATE_SHAPES and (kernel == 'k2' or radius == an.GATE_K1_RADIUS):
                gate.add((build_dir, kernel, h, w))
        expected = {(cxx, k, h, w) for cxx in rf.COMPILERS for k in ('k1', 'k2') for (h, w) in an.GATE_SHAPES}
        self.assertEqual(gate, expected)

    def test_native_only_on_request(self):
        self.assertFalse(any('-native/' in shlex.join(s[1]) for s in self.steps))
        with_native = rf.plan(args(with_native=True), self.evidence, self.build)
        self.assertTrue(any('-native/v001_harness' in shlex.join(s[1]) for s in with_native if s[0].startswith('time')))

    def test_memory_estimate(self):
        self.assertEqual(rf.process_bytes('k1', 8192, 8192, 2), 4 * (8192 * 8192 + 3 * 8188 * 8188 + 8192 * 8188))


class GuardTests(unittest.TestCase):
    def test_dry_run_writes_nothing(self):
        before = sorted(p.name for p in (ROOT / 'experiments' / 'V-001' / 'results').iterdir())
        code, out, _ = main_quiet(['--label', 'unit-test-dry', '--dry-run'])
        self.assertEqual(code, 0)
        self.assertIn('dry run: nothing was built, measured or written', out)
        self.assertIn('[time launch 2]', out)
        self.assertEqual(sorted(p.name for p in (ROOT / 'experiments' / 'V-001' / 'results').iterdir()), before)
        self.assertFalse((ROOT / 'experiments' / 'V-001' / 'harness' / 'build' / 'formal-unit-test-dry').exists())

    def test_formal_run_refused_without_authorization(self):
        code, _, err = main_quiet(['--label', 'unit-test-noauth'])
        self.assertEqual(code, 2)
        self.assertIn('--authorize', err)

    def test_formal_run_refused_while_adr_not_accepted(self):
        self.assertEqual(rf.adr_status(), 'Proposed')  # update this test when the owner accepts ADR-0003
        code, out, err = main_quiet(['--label', 'unit-test-auth', '--authorize', 'unit test'])
        self.assertEqual(code, 2)
        self.assertIn('[FAIL] ADR-0003 accepted by the owner: status: Proposed', out)
        self.assertIn('refused: preflight failed', err)
        self.assertFalse(any(p.name.endswith('unit-test-auth')
                             for p in (ROOT / 'experiments' / 'V-001' / 'results').iterdir()))

    def test_label_is_validated(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                rf.main(['--label', '../escape', '--dry-run'])


if __name__ == '__main__':
    unittest.main()
