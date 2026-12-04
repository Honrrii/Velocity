"""Correctness checks of the V-001 C++ harness against the Python oracle (task V-003).

Implements PLAN.md section 5 levels 1, 2, 4 and 5 for version A, plus the
large-window divisor case (backlog note of 2026-12-03). Level 3 (A == B) needs
version B (task V-004). Level 6 is covered by tests/test_v001_reference.py.
Level 7 (flag audit) is the BUILD_INFO.txt written by build.sh.

Usage:
    python experiments/V-001/harness/check.py --binary BUILD/clang++/v001_harness \
        [--levels 1,2,4,5,large] [--shapes S,N]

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


def _status_ok(stdout, rep, label):
    st = parse_status(stdout)
    rep.check(st.get('status') == 'ok' and st.get('peak_temp_bytes') == st.get('expected_peak_temp_bytes')
              and st.get('leaked_temp_bytes') == '0', f'{label}: peak temporary bytes match formula')
    return st


# --------------------------------------------------------------------------- levels

def level1(binary, rep):
    """Generator check: the harness's values equal the reference's, seeds 1-3."""
    for seed in SEEDS:
        h, w = 3, 5
        words = run_harness(binary, 'gen', seed, h, w, h * w).split()
        expect = [ref.f32_bits(v) for row in ref.generate_image(seed, h, w) for v in row]
        rep.check([int(x, 16) for x in words] == expect, f'level1 seed={seed}')


def level2(binary, rep, tmp):
    """Full bit-exact check at small shapes, seeds 1-3, all K1 radii; K2."""
    for (h, w) in SMALL_SHAPES:
        for seed in SEEDS:
            img = ref.generate_image(seed, h, w)
            for radius in range((min(h, w) - 1) // 2 + 1):
                dump = tmp / 'k1.txt'
                st = run_harness(binary, 'run', 'k1', '--shape', f'{h}x{w}', '--seed', seed,
                                 '--radius', radius, '--dump', dump)
                label = f'level2 k1 {h}x{w} seed={seed} r={radius}'
                _status_ok(st, rep, label)
                expect, _ = ref.k1_full(img, radius)
                rep.check(ref.images_equivalent(read_k1_dump(dump), expect), label)
            dump = tmp / 'k2.txt'
            st = run_harness(binary, 'run', 'k2', '--shape', f'{h}x{w}', '--seed', seed, '--dump', dump)
            label = f'level2 k2 {h}x{w} seed={seed}'
            _status_ok(st, rep, label)
            total, rows, _ = ref.k2_staged(img)
            got_rows, got_total = read_k2_dump(dump)
            rep.check(ref.images_equivalent([got_rows], [rows]) and ref.same_value(got_total, total), label)


def level4(binary, rep, tmp, shape_ids, radius=2):
    """Sampled reference check at full shapes (K1: 1,000 elements; K2: 64 rows + total)."""
    for sid in shape_ids:
        h, w = SHAPES[sid]
        img = LazyImage(1, h, w)
        # K1
        samples = tmp / 'k1s.txt'
        st = run_harness(binary, 'run', 'k1', '--shape', f'{h}x{w}', '--seed', 1, '--radius', radius,
                         '--samples', samples)
        label = f'level4 k1 {sid} r={radius}'
        _status_ok(st, rep, label)
        _, body = read_lines(samples)
        got = [(int(a), int(b), bits_to_f32(c)) for a, b, c in (line.split() for line in body)]
        k = 2 * radius + 1
        rep.check([(y, x) for y, x, _ in got] == sample_positions_k1(h - k + 1, w - k + 1),
                  f'{label}: sample positions match the PLAN.md draw')
        rep.check(all(ref.same_value(v, ref.k1_element(img, radius, y, x)) for y, x, v in got), label)
        # K2
        samples, dump = tmp / 'k2s.txt', tmp / 'k2d.txt'
        st = run_harness(binary, 'run', 'k2', '--shape', f'{h}x{w}', '--seed', 1, '--samples', samples,
                         '--dump', dump)
        label = f'level4 k2 {sid}'
        _status_ok(st, rep, label)
        _, body = read_lines(samples)
        got = [(int(a), bits_to_f32(b)) for a, b in (line.split() for line in body)]
        rep.check([y for y, _ in got] == sample_rows_k2(h - 2), f'{label}: sample rows match the PLAN.md draw')
        rep.check(all(ref.same_value(v, ref.k2_row(img, y)) for y, v in got), f'{label}: sampled rows')
        rows, total = read_k2_dump(dump)
        rep.check(len(rows) == h - 2 and all(ref.same_value(rows[y], v) for y, v in got),
                  f'{label}: dump agrees with samples')
        rep.check(ref.same_value(total, ref.k2_total(rows)), f'{label}: total from exported row sums')


def level5(binary, rep, tmp):
    """Special values: a NaN and a +Inf injected; output must match the reference bitwise."""
    h, w = 12, 17
    injects = [(3, 4, math.nan), (8, 10, math.inf)]
    img = ref.generate_image(1, h, w)
    for y, x, v in injects:
        img[y][x] = v
    flags = []
    for y, x, v in injects:
        flags += ['--inject', f'{y},{x},{"nan" if math.isnan(v) else "inf"}']
    for radius in (0, 1, 2):
        dump = tmp / 'k1.txt'
        _status_ok(run_harness(binary, 'run', 'k1', '--shape', f'{h}x{w}', '--radius', radius, '--dump', dump,
                               *flags), rep, f'level5 k1 r={radius}')
        got = read_k1_dump(dump)
        expect, _ = ref.k1_full(img, radius)
        has_special = any(math.isnan(v) for row in got for v in row) and any(
            math.isinf(v) for row in got for v in row)
        rep.check(ref.images_equivalent(got, expect) and has_special, f'level5 k1 r={radius}')
    dump = tmp / 'k2.txt'
    _status_ok(run_harness(binary, 'run', 'k2', '--shape', f'{h}x{w}', '--dump', dump, *flags), rep, 'level5 k2')
    rows, total = read_k2_dump(dump)
    e_total, e_rows, _ = ref.k2_staged(img)
    rep.check(ref.images_equivalent([rows], [e_rows]) and ref.same_value(total, e_total)
              and math.isnan(total), 'level5 k2')


def large_window(binary, rep, tmp):
    """All-ones 4097 x 4097 image, r = 2048: one output, expected 0x3F800000 (k*k rounded)."""
    dump = tmp / 'big.txt'
    _status_ok(run_harness(binary, 'run', 'k1', '--shape', '4097x4097', '--radius', 2048, '--fill', 'ones',
                           '--dump', dump), rep, 'large-window')
    _, body = read_lines(dump)
    rep.check(body == ['3f800000'], 'large-window k=4097 divisor rounding')


LEVELS = {'1', '2', '4', '5', 'large'}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--binary', required=True, type=Path)
    ap.add_argument('--levels', default='1,2,4,5,large')
    ap.add_argument('--shapes', default='S,N', help='level 4 shapes, from S, M, L, N')
    args = ap.parse_args(argv)
    levels = args.levels.split(',')
    shapes = args.shapes.split(',')
    if not set(levels) <= LEVELS or not set(shapes) <= set(SHAPES):
        ap.error('unknown level or shape')
    rep = Report()
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for lv in levels:
            t0 = time.monotonic()
            if lv == '1':
                level1(args.binary, rep)
            elif lv == '2':
                level2(args.binary, rep, tmp)
            elif lv == '4':
                level4(args.binary, rep, tmp, shapes)
            elif lv == '5':
                level5(args.binary, rep, tmp)
            else:
                large_window(args.binary, rep, tmp)
            print(f'level {lv}: done in {time.monotonic() - t0:.1f} s ({rep.summary()} so far)', flush=True)
    print(f'{args.binary}: {rep.summary()}')
    return 0 if not rep.failures else 1


if __name__ == '__main__':
    sys.exit(main())
