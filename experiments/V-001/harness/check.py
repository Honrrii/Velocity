"""Correctness checks of the V-001 C++ harness against the Python oracle (tasks V-003, V-004).

Implements PLAN.md section 5 levels 1-5 for every requested version (A, A+,
B; ADR-0003 Proposed), plus the large-window divisor case (backlog note of
2026-12-03). Every kernel run uses --poison, so a read of an uninitialized
temporary element would propagate NaN into a checked output. Every run's
status line is checked against independent Python formulas for the peak
temporary bytes (reference.py) and the allocation count. Level 3 (A == A+ ==
B) uses the harness's in-process `compare` command. Level 6 is covered by
tests/test_v001_reference.py; level 7 (flag audit) is BUILD_INFO.txt.

Poisoning needs the correctness binary v001_check; with the timing binary
v001_harness the same checks run without it (both must pass before timing).
For an uncounted build (accounting=off) the memory formulas cannot be checked
and only outputs are compared. The binary's capabilities are read from `info`.

Usage:
    python experiments/V-001/harness/check.py --binary BUILD/clang++/v001_harness \
        [--levels 1,2,3,4,5,large] [--shapes S,N] [--versions A,A+,B]

Exits 0 if every requested check passes, 1 otherwise. Nothing here is timed.
"""
from __future__ import annotations

import argparse
import importlib.util
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REF_PATH = HERE.parent / 'reference.py'

_spec = importlib.util.spec_from_file_location('v001_reference', REF_PATH)
ref = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ref)

MASK64 = ref.MASK64
GAMMA = 0x9E3779B97F4A7C15
SAMPLE_SEED = 0xC0FFEE
K1_SAMPLES = 1000
K2_SAMPLE_ROWS = 64

# PLAN.md section 3 and section 5 level 2.
SHAPES = {'S': (256, 256), 'M': (2048, 2048), 'L': (8192, 8192), 'N': (1999, 3001)}
SMALL_SHAPES = [(9, 9), (12, 17), (23, 31), (31, 8), (64, 64)]
SEEDS = (1, 2, 3)


# --------------------------------------------------------------------------- helpers

def bits_to_f32(word: str) -> float:
    return struct.unpack('<f', struct.pack('<I', int(word, 16)))[0]


def _mix(z: int) -> int:
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
    return z ^ (z >> 31)


def splitmix64_at(seed: int, n: int) -> int:
    """The n-th (0-based) SplitMix64 output for ``seed``, without iterating.

    SplitMix64's state after n+1 steps is seed + (n+1)*gamma mod 2^64, so any
    output can be computed directly (tested against ``ref.splitmix64``).
    """
    return _mix((seed + (n + 1) * GAMMA) & MASK64)


class _LazyRow:
    def __init__(self, img, y):
        self.img, self.y = img, y

    def __len__(self):
        return self.img.width

    def __getitem__(self, x):
        if not 0 <= x < self.img.width:
            raise IndexError(x)
        return self.img.value(self.y, x)


class LazyImage:
    """Input image whose values are computed on demand (for large shapes).

    Indexing ``img[y][x]`` gives the same value as ``ref.generate_image`` would,
    so the reference's local functions (``k1_element``, ``k2_row``) can be used
    at shapes too large to materialize in Python.
    """

    def __init__(self, seed, height, width):
        self.seed, self.height, self.width = seed, height, width

    def value(self, y, x):
        return (splitmix64_at(self.seed, y * self.width + x) >> 40) * 2.0 ** -24

    def __len__(self):
        return self.height

    def __getitem__(self, y):
        if not 0 <= y < self.height:
            raise IndexError(y)
        return _LazyRow(self, y)


def run_harness(binary, *args):
    """Run the harness and return its stdout.

    Exit status 3 (measured peak temporary bytes differ from the formula) is
    returned normally, so ``_status_ok`` records it as a failed check and the
    output comparison still runs. Any other non-zero status raises.
    """
    proc = subprocess.run([str(binary), *map(str, args)], capture_output=True, text=True)
    if proc.returncode not in (0, 3):
        raise RuntimeError(f'{binary} {" ".join(map(str, args))} exited {proc.returncode}: {proc.stderr.strip()}')
    return proc.stdout


def parse_status(stdout):
    """Parse the harness's ``key=value`` status line."""
    fields = {}
    for tok in stdout.split():
        if '=' in tok:
            key, val = tok.split('=', 1)
            fields[key] = val.strip('"')
    return fields


def read_lines(path):
    with open(path, encoding='ascii') as f:
        lines = f.read().splitlines()
    if not lines or not lines[0].startswith('# '):
        raise ValueError(f'{path}: missing header')
    return lines[0], lines[1:]


def read_k1_dump(path):
    _, body = read_lines(path)
    return [[bits_to_f32(w) for w in line.split()] for line in body]


def read_k2_dump(path):
    _, body = read_lines(path)
    rows, total = [], None
    for line in body:
        parts = line.split()
        if parts[0] == 'row':
            if int(parts[1]) != len(rows):
                raise ValueError('row sums out of order')
            rows.append(bits_to_f32(parts[2]))
        elif parts[0] == 'total':
            total = bits_to_f32(parts[1])
    return rows, total


def sample_positions_k1(h_out, w_out):
    gen = ref.splitmix64(SAMPLE_SEED)
    out = []
    for _ in range(K1_SAMPLES):
        z = next(gen)
        out.append((z % h_out, (z >> 32) % w_out))
    return out


def sample_rows_k2(h_out):
    gen = ref.splitmix64(SAMPLE_SEED)
    return [next(gen) % h_out for _ in range(K2_SAMPLE_ROWS)]


class Report:
    def __init__(self):
        self.failures = []
        self.passed = 0

    def check(self, ok, label):
        if ok:
            self.passed += 1
        else:
            self.failures.append(label)
            print(f'FAIL {label}', flush=True)

    def summary(self):
        return f'{self.passed} passed, {len(self.failures)} failed'


VERSIONS = ('A', 'A+', 'B')

# Capabilities of the binary under test, read from `info` in main().
CAPS = {'poison': True, 'accounting': True}


def read_caps(binary):
    info = parse_status(run_harness(binary, 'info'))
    return {'poison': info.get('poison_supported') == '1', 'accounting': info.get('accounting', 'on') == 'on'}


def expected_peak(kernel, version, h, w, radius):
    """Independent analytic peak (reference.py formulas); A+ has A's memory plan (ADR-0003)."""
    plan = 'B' if version == 'B' else 'A'
    return ref.k1_peak_temp_bytes(plan, h, w, radius) if kernel == 'k1' else ref.k2_peak_temp_bytes(plan, h, w)


def expected_allocations(kernel, version):
    """ADR-0003 section 1: K1 one temporary in every version; K2 three in A and A+, one in B."""
    return 1 if kernel == 'k1' or version == 'B' else 3


def _status_ok(stdout, rep, label):
    """Check one `run` (or `compare` call) status line against the formulas computed here."""
    st = parse_status(stdout)
    kernel, version = st.get('kernel'), st.get('version')
    h, w, radius = int(st.get('H', 0)), int(st.get('W', 0)), int(st.get('radius', -1))
    ok = (st.get('status') == 'ok' and kernel in ('k1', 'k2') and version in VERSIONS
          and st.get('poison') == ('1' if CAPS['poison'] else '0')
          and int(st.get('expected_peak_temp_bytes', -1)) == expected_peak(kernel, version, h, w, radius))
    if CAPS['accounting']:
        ok = ok and (st.get('accounting') == 'on' and st.get('leaked_temp_bytes') == '0'
                     and int(st.get('peak_temp_bytes', -1)) == expected_peak(kernel, version, h, w, radius)
                     and int(st.get('temp_allocations', -1)) == expected_allocations(kernel, version))
        rep.check(ok, f'{label}: peak bytes, allocations and leak match the independent formulas')
    else:
        rep.check(ok and st.get('accounting') == 'off', f'{label}: status ok (uncounted build: no accounting)')
    return st


def run_version(binary, version, *args):
    return run_harness(binary, 'run', *args, '--version', version, *(['--poison'] if CAPS['poison'] else []))


# --------------------------------------------------------------------------- levels

def level1(binary, rep):
    """Generator check: the harness's values equal the reference's, seeds 1-3."""
    for seed in SEEDS:
        h, w = 3, 5
        words = run_harness(binary, 'gen', seed, h, w, h * w).split()
        expect = [ref.f32_bits(v) for row in ref.generate_image(seed, h, w) for v in row]
        rep.check([int(x, 16) for x in words] == expect, f'level1 seed={seed}')


def level2(binary, rep, tmp, versions):
    """Full bit-exact check vs the reference at small shapes, seeds 1-3, all K1 radii; K2."""
    for (h, w) in SMALL_SHAPES:
        for seed in SEEDS:
            img = ref.generate_image(seed, h, w)
            for radius in range((min(h, w) - 1) // 2 + 1):
                expect, _ = ref.k1_full(img, radius)
                for v in versions:
                    dump = tmp / 'k1.txt'
                    st = run_version(binary, v, 'k1', '--shape', f'{h}x{w}', '--seed', seed, '--radius', radius,
                                     '--dump', dump)
                    label = f'level2 k1 {v} {h}x{w} seed={seed} r={radius}'
                    _status_ok(st, rep, label)
                    rep.check(ref.images_equivalent(read_k1_dump(dump), expect), label)
            total, rows, _ = ref.k2_staged(img)
            for v in versions:
                dump = tmp / 'k2.txt'
                st = run_version(binary, v, 'k2', '--shape', f'{h}x{w}', '--seed', seed, '--dump', dump)
                label = f'level2 k2 {v} {h}x{w} seed={seed}'
                _status_ok(st, rep, label)
                got_rows, got_total = read_k2_dump(dump)
                rep.check(ref.images_equivalent([got_rows], [rows]) and ref.same_value(got_total, total), label)


def _compare(binary, rep, label, versions, *args):
    out = run_harness(binary, 'compare', *args, '--versions', ','.join(versions),
                      *(['--poison'] if CAPS['poison'] else []))
    lines = out.strip().splitlines()
    for line in lines:
        if line.startswith('call '):
            _status_ok(line[len('call '):], rep, f'{label} call')
    final = parse_status(lines[-1]) if lines else {}
    rep.check(final.get('status') == 'ok' and final.get('mismatches') == '0', f'{label}: outputs identical')


def level3(binary, rep, shape_ids, versions):
    """A == A+ == B, every element, in-process (PLAN.md level 3, ADR-0003 section 4)."""
    if len(versions) < 2:
        return
    for (h, w) in SMALL_SHAPES:
        for seed in SEEDS:
            for radius in range((min(h, w) - 1) // 2 + 1):
                _compare(binary, rep, f'level3 k1 {h}x{w} seed={seed} r={radius}', versions,
                         'k1', '--shape', f'{h}x{w}', '--seed', seed, '--radius', radius)
            _compare(binary, rep, f'level3 k2 {h}x{w} seed={seed}', versions, 'k2', '--shape', f'{h}x{w}', '--seed', seed)
    # Boundary and non-square shapes: k = H, k = W, a single output row/column, tall and wide images.
    for (h, w, radius) in [(5, 40, 2), (40, 5, 2), (7, 7, 3), (3, 3, 1), (1, 9, 0), (9, 1, 0), (2, 50, 0),
                           (100, 3, 1), (3, 100, 1), (17, 23, 8)]:
        _compare(binary, rep, f'level3 k1 boundary {h}x{w} r={radius}', versions,
                 'k1', '--shape', f'{h}x{w}', '--radius', radius)
    for (h, w) in [(3, 3), (3, 50), (50, 3), (4, 11), (11, 4), (3, 9), (5, 8), (5, 16), (5, 17)]:
        _compare(binary, rep, f'level3 k2 boundary {h}x{w}', versions, 'k2', '--shape', f'{h}x{w}')
    for sid in shape_ids:
        h, w = SHAPES[sid]
        _compare(binary, rep, f'level3 k1 {sid} r=2', versions, 'k1', '--shape', f'{h}x{w}', '--radius', 2)
        _compare(binary, rep, f'level3 k2 {sid}', versions, 'k2', '--shape', f'{h}x{w}')


def level4(binary, rep, tmp, shape_ids, versions, radius=2):
    """Sampled reference check at full shapes (K1: 1,000 elements; K2: 64 rows + total)."""
    for sid in shape_ids:
        h, w = SHAPES[sid]
        img = LazyImage(1, h, w)
        k = 2 * radius + 1
        positions = sample_positions_k1(h - k + 1, w - k + 1)
        k1_expect = {(y, x): ref.k1_element(img, radius, y, x) for y, x in positions}
        rows_k2 = sample_rows_k2(h - 2)
        k2_expect = {y: ref.k2_row(img, y) for y in set(rows_k2)}
        for v in versions:
            samples = tmp / 'k1s.txt'
            st = run_version(binary, v, 'k1', '--shape', f'{h}x{w}', '--seed', 1, '--radius', radius,
                             '--samples', samples)
            label = f'level4 k1 {v} {sid} r={radius}'
            _status_ok(st, rep, label)
            _, body = read_lines(samples)
            got = [(int(a), int(b), bits_to_f32(c)) for a, b, c in (line.split() for line in body)]
            rep.check([(y, x) for y, x, _ in got] == positions, f'{label}: sample positions match the PLAN.md draw')
            rep.check(all(ref.same_value(val, k1_expect[(y, x)]) for y, x, val in got), label)

            samples, dump = tmp / 'k2s.txt', tmp / 'k2d.txt'
            st = run_version(binary, v, 'k2', '--shape', f'{h}x{w}', '--seed', 1, '--samples', samples,
                             '--dump', dump)
            label = f'level4 k2 {v} {sid}'
            _status_ok(st, rep, label)
            _, body = read_lines(samples)
            got = [(int(a), bits_to_f32(b)) for a, b in (line.split() for line in body)]
            rep.check([y for y, _ in got] == rows_k2, f'{label}: sample rows match the PLAN.md draw')
            rep.check(all(ref.same_value(val, k2_expect[y]) for y, val in got), f'{label}: sampled rows')
            rows, total = read_k2_dump(dump)
            rep.check(len(rows) == h - 2 and all(ref.same_value(rows[y], val) for y, val in got),
                      f'{label}: dump agrees with samples')
            rep.check(ref.same_value(total, ref.k2_total(rows)), f'{label}: total from exported row sums')


def level5(binary, rep, tmp, versions):
    """Special values: a NaN and a +Inf injected; every version must match the reference bitwise."""
    h, w = 12, 17
    injects = [(3, 4, math.nan), (8, 10, math.inf)]
    img = ref.generate_image(1, h, w)
    for y, x, val in injects:
        img[y][x] = val
    flags = []
    for y, x, val in injects:
        flags += ['--inject', f'{y},{x},{"nan" if math.isnan(val) else "inf"}']
    for radius in (0, 1, 2, 5):
        expect, _ = ref.k1_full(img, radius)
        for v in versions:
            dump = tmp / 'k1.txt'
            _status_ok(run_version(binary, v, 'k1', '--shape', f'{h}x{w}', '--radius', radius, '--dump', dump,
                                   *flags), rep, f'level5 k1 {v} r={radius}')
            got = read_k1_dump(dump)
            has_special = any(math.isnan(x) for row in got for x in row) and any(
                math.isinf(x) for row in got for x in row)
            rep.check(ref.images_equivalent(got, expect) and has_special, f'level5 k1 {v} r={radius}')
    e_total, e_rows, _ = ref.k2_staged(img)
    for v in versions:
        dump = tmp / 'k2.txt'
        _status_ok(run_version(binary, v, 'k2', '--shape', f'{h}x{w}', '--dump', dump, *flags), rep, f'level5 k2 {v}')
        rows, total = read_k2_dump(dump)
        rep.check(ref.images_equivalent([rows], [e_rows]) and ref.same_value(total, e_total)
                  and math.isnan(total), f'level5 k2 {v}')


def large_window(binary, rep, tmp, versions):
    """All-ones 4097 x 4097 image, r = 2048: one output, expected 0x3F800000 (k*k rounded).

    For version B this is also the largest ring (4097 rows of one element each).
    """
    for v in versions:
        dump = tmp / 'big.txt'
        _status_ok(run_version(binary, v, 'k1', '--shape', '4097x4097', '--radius', 2048, '--fill', 'ones',
                               '--dump', dump), rep, f'large-window {v}')
        _, body = read_lines(dump)
        rep.check(body == ['3f800000'], f'large-window {v} k=4097 divisor rounding')


LEVELS = {'1', '2', '3', '4', '5', 'large'}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--binary', required=True, type=Path)
    ap.add_argument('--levels', default='1,2,3,4,5,large')
    ap.add_argument('--shapes', default='S,N', help='level 3 and 4 shapes, from S, M, L, N')
    ap.add_argument('--versions', default='A,A+,B')
    args = ap.parse_args(argv)
    levels = args.levels.split(',')
    shapes = args.shapes.split(',')
    versions = args.versions.split(',')
    if not set(levels) <= LEVELS or not set(shapes) <= set(SHAPES) or not set(versions) <= set(VERSIONS):
        ap.error('unknown level, shape or version')
    rep = Report()
    CAPS.update(read_caps(args.binary))
    print(f'{args.binary}: poison={"on" if CAPS["poison"] else "off"}, '
          f'accounting={"on" if CAPS["accounting"] else "off"}', flush=True)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for lv in levels:
            t0 = time.monotonic()
            if lv == '1':
                level1(args.binary, rep)
            elif lv == '2':
                level2(args.binary, rep, tmp, versions)
            elif lv == '3':
                level3(args.binary, rep, shapes, versions)
            elif lv == '4':
                level4(args.binary, rep, tmp, shapes, versions)
            elif lv == '5':
                level5(args.binary, rep, tmp, versions)
            else:
                large_window(args.binary, rep, tmp, versions)
            print(f'level {lv}: done in {time.monotonic() - t0:.1f} s ({rep.summary()} so far)', flush=True)
    print(f'{args.binary}: {rep.summary()}')
    return 0 if not rep.failures else 1


if __name__ == '__main__':
    sys.exit(main())
