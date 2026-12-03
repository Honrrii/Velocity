"""Bit-exact pure-Python reference for experiment V-001 (spec oracle, not a benchmark).

This module is the executable form of the numeric rules in
``experiments/V-001/PLAN.md``. It defines:

* the deterministic input generator (SplitMix64 -> 24-bit f32 values in [0, 1));
* kernel K1, the separable moving average (box filter), in two versions:
  ``k1_full`` (version A, full intermediate image) and ``k1_rolling``
  (version B, ring buffer of k rows);
* kernel K2, separable 3x3 binomial blur -> affine map -> sum, in two versions:
  ``k2_staged`` (version A, materialized stages) and ``k2_streaming``
  (version B, ring buffer of 3 rows, fused);
* a live-temporary-byte tracker that records what each version allocates.

IEEE-754 binary32 arithmetic is emulated: every +, * and / is done in binary64
and then rounded to binary32 with ``struct`` (round-to-nearest-even). For +, -,
* and / of two binary32 operands this gives the correctly rounded binary32
result: double rounding is innocuous for addition when the wider format has
at least 2p+1 significand bits and for multiplication/division at least 2p
(Martin-Dorel, Melquiond & Muller, BIT 2013, attributing the conditions to
Figueroa); binary64 has 53 >= 2*24+1. See PLAN.md, section 4. No fused
multiply-add is ever used. Every summation order below is part of the
specification.

Every operand is a binary32 value. Integers converted to float are rounded to
binary32 first, as C++'s ``(float)`` conversion does: the K1 divisor ``k*k``
goes through ``k1_divisor``, which matters once ``k*k > 2**24`` (``k >= 4097``).

Python floats hold the binary32 values. Images are lists of rows (row-major).
Speed is irrelevant here; use small shapes.
"""
from __future__ import annotations

import struct

MASK64 = (1 << 64) - 1
F32_BYTES = 4

_F32 = struct.Struct('<f')


# --------------------------------------------------------------------------- binary32

def f32(x: float) -> float:
    """Round a binary64 value to the nearest binary32 value (ties to even)."""
    return _F32.unpack(_F32.pack(x))[0]


def f32_bits(x: float) -> int:
    """Return the 32-bit pattern of a binary32 value (for bitwise comparison)."""
    return struct.unpack('<I', _F32.pack(x))[0]


def add(a: float, b: float) -> float:
    return f32(a + b)


def mul(a: float, b: float) -> float:
    return f32(a * b)


def div(a: float, b: float) -> float:
    return f32(a / b)


# --------------------------------------------------------------------------- inputs

def splitmix64(state: int):
    """Yield SplitMix64 outputs (Steele, Lea & Flood 2014; Vigna's C reference)."""
    state &= MASK64
    while True:
        state = (state + 0x9E3779B97F4A7C15) & MASK64
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        yield z ^ (z >> 31)


def generate_image(seed: int, height: int, width: int):
    """Deterministic H x W image, filled row-major.

    Each value is ``(z >> 40) * 2**-24`` for the next SplitMix64 output ``z``:
    an integer multiple of 2**-24 in [0, 1), exactly representable in binary32.
    """
    if height <= 0 or width <= 0:
        raise ValueError('image dimensions must be positive')
    gen = splitmix64(seed)
    scale = 2.0 ** -24
    return [[(next(gen) >> 40) * scale for _ in range(width)] for _ in range(height)]


# --------------------------------------------------------------------------- memory accounting

class TempTracker:
    """Tracks live temporary bytes (buffers other than input and output)."""

    def __init__(self):
        self.live = {}
        self.current = 0
        self.peak = 0

    def alloc(self, name: str, n_floats: int):
        assert name not in self.live, name
        self.live[name] = n_floats * F32_BYTES
        self.current += self.live[name]
        self.peak = max(self.peak, self.current)

    def free(self, name: str):
        self.current -= self.live.pop(name)


# --------------------------------------------------------------------------- K1: box filter

def _k1_dims(img, radius):
    if radius < 0:
        raise ValueError('radius must be >= 0')
    height, width = len(img), len(img[0])
    k = 2 * radius + 1
    if k > height or k > width:
        raise ValueError('window larger than image')
    return height, width, k, height - k + 1, width - k + 1


def _hsum(row, x, k):
    """Horizontal window sum: acc = +0.0, then add row[x], row[x+1], ... in order."""
    acc = 0.0
    for dx in range(k):
        acc = add(acc, row[x + dx])
    return acc


def k1_divisor(k: int) -> float:
    """The K1 normalization divisor ``(float)(k*k)``: ``k*k`` rounded to binary32.

    Exact for ``k <= 4096``. For ``k >= 4097``, ``k*k > 2**24`` may not be
    representable and rounds to nearest-even, as an int-to-float conversion
    does in C++. Dividing by the unrounded binary64 ``k*k`` is a different
    operation and can differ by one ulp (regression test
    ``test_large_window_divisor_regression``).
    """
    return f32(float(k * k))


def k1_element(img, radius, y, x):
    """One K1 output element, computed locally (for sampled checks at any shape)."""
    _, _, k, _, _ = _k1_dims(img, radius)
    acc = 0.0
    for dy in range(k):
        acc = add(acc, _hsum(img[y + dy], x, k))
    return div(acc, k1_divisor(k))


def k1_full(img, radius):
    """Version A: write the full H x (W-k+1) image of horizontal sums, then the vertical pass.

    Returns ``(out, peak_temp_bytes)``.
    """
    height, _, k, h_out, w_out = _k1_dims(img, radius)
    t = TempTracker()
    t.alloc('hsum', height * w_out)
    hs = [[_hsum(img[y], x, k) for x in range(w_out)] for y in range(height)]
    norm = k1_divisor(k)
    out = []
    for y in range(h_out):
        row = []
        for x in range(w_out):
            acc = 0.0
            for dy in range(k):
                acc = add(acc, hs[y + dy][x])
            row.append(div(acc, norm))
        out.append(row)
    t.free('hsum')
    return out, t.peak


def k1_rolling(img, radius):
    """Version B: keep only the k rows of horizontal sums the vertical pass still needs.

    Input row ``y``'s horizontal sums live in ring slot ``y % k``. The summation
    order is identical to ``k1_full``, so the output must be bit-identical.
    Returns ``(out, peak_temp_bytes)``.
    """
    _, _, k, h_out, w_out = _k1_dims(img, radius)
    t = TempTracker()
    t.alloc('ring', k * w_out)
    ring = [None] * k
    for y in range(k - 1):
        ring[y % k] = [_hsum(img[y], x, k) for x in range(w_out)]
    norm = k1_divisor(k)
    out = []
    for y in range(h_out):
        newest = y + k - 1
        ring[newest % k] = [_hsum(img[newest], x, k) for x in range(w_out)]
        row = []
        for x in range(w_out):
            acc = 0.0
            for dy in range(k):
                acc = add(acc, ring[(y + dy) % k][x])
            row.append(div(acc, norm))
        out.append(row)
    t.free('ring')
    return out, t.peak


def k1_peak_temp_bytes(version: str, height: int, width: int, radius: int) -> int:
    """Analytic peak live temporary bytes for K1 (must match the trackers above)."""
    k = 2 * radius + 1
    w_out = width - k + 1
    rows = {'A': height, 'B': k}[version]
    return rows * w_out * F32_BYTES


# --------------------------------------------------------------------------- K2: blur -> affine -> sum

K2_GAIN = 1.5
K2_BIAS = -0.25
K2_SCALE = 0.0625  # 1/16, exact in binary32
K2_LANES = 8


def _k2_dims(img):
    height, width = len(img), len(img[0])
    if height < 3 or width < 3:
        raise ValueError('K2 needs at least a 3 x 3 image')
    return height, width, height - 2, width - 2


def _blur_x(row, x):
    """(row[x] + 2*row[x+1]) + row[x+2]; multiplication by 2 is exact."""
    return add(add(row[x], mul(2.0, row[x + 1])), row[x + 2])


def _blur_y(r0, r1, r2, x):
    """((r0 + 2*r1) + r2) * 1/16, the vertical pass of the binomial blur."""
    return mul(add(add(r0[x], mul(2.0, r1[x])), r2[x]), K2_SCALE)


def _affine(v):
    """v * 1.5 + (-0.25), rounded after the multiply and after the add (no FMA)."""
    return add(mul(v, K2_GAIN), K2_BIAS)


class _LaneSum:
    """Row sum with 8 interleaved lanes; element x goes to lane x % 8.

    Each lane starts at +0.0 and adds its elements in increasing x. Lanes are
    combined as ((l0+l1)+(l2+l3)) + ((l4+l5)+(l6+l7)).
    """

    def __init__(self):
        self.lanes = [0.0] * K2_LANES
        self.n = 0

    def push(self, v):
        lane = self.n % K2_LANES
        self.lanes[lane] = add(self.lanes[lane], v)
        self.n += 1

    def result(self):
        l = self.lanes
        return add(add(add(l[0], l[1]), add(l[2], l[3])),
                   add(add(l[4], l[5]), add(l[6], l[7])))


def k2_row_sum(values):
    s = _LaneSum()
    for v in values:
        s.push(v)
    return s.result()


def k2_total(row_sums):
    """Total = +0.0 plus each row sum in increasing y."""
    total = 0.0
    for r in row_sums:
        total = add(total, r)
    return total


def k2_row(img, y):
    """Row sum of output row ``y``, computed locally (for sampled checks at any shape)."""
    _, _, _, w_out = _k2_dims(img)
    rows = [[_blur_x(img[y + d], x) for x in range(w_out)] for d in range(3)]
    return k2_row_sum(_affine(_blur_y(rows[0], rows[1], rows[2], x)) for x in range(w_out))


def k2_staged(img):
    """Version A: materialize each stage; free each temporary after its last consumer.

    Early release is the conservative choice: it gives A the smallest peak an
    idiomatic staged program can have. Returns ``(total, row_sums, peak_temp_bytes)``.
    """
    height, _, h_out, w_out = _k2_dims(img)
    t = TempTracker()
    t.alloc('s1', height * w_out)
    s1 = [[_blur_x(img[y], x) for x in range(w_out)] for y in range(height)]
    t.alloc('s2', h_out * w_out)
    s2 = [[_blur_y(s1[y], s1[y + 1], s1[y + 2], x) for x in range(w_out)] for y in range(h_out)]
    t.free('s1')
    t.alloc('s3', h_out * w_out)
    s3 = [[_affine(v) for v in row] for row in s2]
    t.free('s2')
    row_sums = [k2_row_sum(row) for row in s3]
    t.free('s3')
    return k2_total(row_sums), row_sums, t.peak


def k2_streaming(img):
    """Version B: ring buffer of 3 rows of s1; blur, affine and row sum fused per row.

    Same operations in the same order as ``k2_staged``, so results must be
    bit-identical. Returns ``(total, row_sums, peak_temp_bytes)``.
    """
    _, _, h_out, w_out = _k2_dims(img)
    t = TempTracker()
    t.alloc('ring', 3 * w_out)
    ring = [None] * 3
    for y in range(2):
        ring[y] = [_blur_x(img[y], x) for x in range(w_out)]
    row_sums = []
    for y in range(h_out):
        ring[(y + 2) % 3] = [_blur_x(img[y + 2], x) for x in range(w_out)]
        r0, r1, r2 = ring[y % 3], ring[(y + 1) % 3], ring[(y + 2) % 3]
        s = _LaneSum()
        for x in range(w_out):
            s.push(_affine(_blur_y(r0, r1, r2, x)))
        row_sums.append(s.result())
    t.free('ring')
    return k2_total(row_sums), row_sums, t.peak


def k2_peak_temp_bytes(version: str, height: int, width: int) -> int:
    """Analytic peak live temporary bytes for K2 (must match the trackers above)."""
    w_out = width - 2
    if version == 'A':
        # peak while s1 and s2 are both live (s2 + s3 later is smaller since H-2 < H)
        return (height + (height - 2)) * w_out * F32_BYTES
    if version == 'B':
        return 3 * w_out * F32_BYTES
    raise ValueError(version)


# --------------------------------------------------------------------------- equivalence rule

def same_value(a: float, b: float) -> bool:
    """PLAN.md equivalence: identical bit patterns, except any NaN equals any NaN."""
    if a != a or b != b:
        return a != a and b != b
    return f32_bits(a) == f32_bits(b)


def images_equivalent(a, b) -> bool:
    if len(a) != len(b):
        return False
    return all(len(ra) == len(rb) and all(same_value(x, y) for x, y in zip(ra, rb))
               for ra, rb in zip(a, b))
