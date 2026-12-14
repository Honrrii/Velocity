"""Pre-registered RQ1 analysis of V-001 raw timing results (ADR-0003, Proposed).

Reads one or more raw CSV files written by `v001_harness time` (schema
v001-raw-3), validates them, and applies the pre-registered decision rules.
Written and tested on synthetic data **before** any formal measurement
(owner review of PR #4, item 6). Standard library only.

Usage:
    python experiments/V-001/analysis/analyze.py RAW.csv [--out report.json]
    python experiments/V-001/analysis/analyze.py --validate-only RAW.csv ...

Exit status: 0 = analysis completed (the outcome is in the report, and may be
"success", "falsified", "inconclusive" or "invalid"); 2 = the input was
refused (integrity or schedule errors; listed on stderr and in the report).
`--resamples` other than the pre-registered 10,000 is for tests only and is
recorded as `preregistered: false` in the report.

Pre-registered method (ADR-0003 sections 5-7, revised 2026-12-04):

* Gate configurations: kernels k1 (radius 2) and k2; shapes 2048x2048 (M)
  and 8192x8192 (L); compilers "clang 18.*" and "gcc 13.*"; build variant
  "primary"; launches 0, 1, 2; 3 warm-up blocks and 24 timed calls per
  version per launch, in the schedule of `order_sequences` below.
* Statistic: rho(X/Y) = median of X's timed calls / median of Y's, pooled
  over the three launches.
* Historical rule (ADR-0002, preserved): B vs A passes in a configuration if
  the 97.5th percentile of an unpaired bootstrap (calls resampled with
  replacement within each (version, launch) stratum) is <= 0.90 and every
  launch's own median ratio is <= 0.90.
* ADR-0003 rule: for X in {A, A+}, B vs X passes if the upper bound of the
  multiplicity-adjusted interval from a **paired, launch-stratified circular
  block bootstrap** is <= 0.90 and every launch's median ratio is <= 0.90.
  Resampling unit: a measurement block (one call of each version, adjacent in
  time), so the three versions stay paired. Within each launch, the 24 timed
  blocks are resampled as 4 circular runs of 6 consecutive blocks (one
  schedule cycle), which keeps short-range serial dependence (drift, thermal
  and frequency effects) and the schedule's balance inside each run. The
  multiplicity adjustment is Bonferroni over the two kernels ("K1 or K2"):
  alpha = 0.05 / 2, i.e. the interval [1.25 %, 98.75 %] percentiles.
* A kernel passes RQ1 if, in all four of its gate configurations, the
  historical rule and the ADR-0003 rule for both A and A+ pass. RQ1 succeeds
  if at least one kernel passes. Otherwise it is "inconclusive" if any
  decision interval of a non-passing kernel is wider than 0.10, else
  "falsified". It is "invalid" if any gate configuration contains a row with
  valid=0 (PLAN.md section 7: an invalid run allows no conclusion).
* Bootstrap: 10,000 resamples, Python `random.Random` seeded with the string
  "20261202:<configuration key>", draws in the order coded below.
* Native and uncounted rows are summarized as supplementary evidence only.
* Raw accounting is re-checked, not trusted: expected peak bytes and
  allocation counts must equal the formulas in this file; in counted builds
  the measured fields must imply exactly the row's invalid reasons (valid=1
  only with none); uncounted rows must carry "na"; every row must use the
  pre-registered input seed 1. Violations refuse the input.
* Input hardening (review of PR #4 revision 3): the CSV is parsed strictly
  (malformed quoting is refused with file and line); build ids must be 16
  lowercase hex digits and compiler labels "clang X.Y.Z" or "gcc X.Y.Z", and
  gate compilers are matched by parsed family and major version (clang 18,
  gcc 13), not by text prefix; a formal analysis takes exactly one session
  CSV, whose row order is verified as written (each configuration's launch is
  one contiguous run in block/position order, launches in launch-major order,
  the same configuration order in every launch pass); if any gate
  configuration contains an invalid row, nothing is scored (outcome "invalid",
  no historical conclusion, diagnostics only); medians use an overflow-safe
  midpoint and every derived ratio must be finite and positive.
* Reported separately from the gate: a statistical interpretation per kernel
  and overall ("improvement supported", "improvement excluded" when a decision
  interval lies wholly above 0.90, else "undetermined"). The gate label
  "falsified" is not, by itself, a statistical demonstration of no effect.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import sys
from collections import defaultdict

SCHEMA = 'v001-raw-3'
HEADER = ('schema,kernel,version,H,W,radius,seed,input,compiler,build_variant,build_id,launch,phase,call,block,'
          'position,seconds,minflt,peak_temp_bytes,expected_peak_temp_bytes,live_temp_bytes_after,temp_allocations,'
          'expected_temp_allocations,valid,invalid_reason').split(',')
VERSIONS = ('A', 'A+', 'B')
LAUNCHES = (0, 1, 2)
WARMUP_BLOCKS = 3
TIMED_CALLS = 24
CYCLE = 6
THRESHOLD = 0.90
MAX_WIDTH = 0.10
RESAMPLES = 10_000
SEED = 20261202  # bootstrap RNG seed
PREREGISTERED_SEED = 1  # input seed for every timing row (PLAN.md section 2)
KNOWN_REASONS = {'peak_mismatch', 'temp_leak', 'alloc_count_mismatch', 'output_mismatch'}
BUILD_ID_RE = re.compile(r'[0-9a-f]{16}')
COMPILER_RE = re.compile(r'(clang|gcc) (\d+)\.(\d+)\.(\d+)')  # the harness's compiler_id() format
GATE_FAMILIES = (('clang', 18), ('gcc', 13))
ALPHA = 0.05
N_KERNELS = 2  # Bonferroni family for "K1 or K2" (ADR-0003 section 7)
GATE_SHAPES = ((2048, 2048), (8192, 8192))
GATE_K1_RADIUS = 2
TIMING_VARIANTS = ('primary', 'native', 'uncounted')


def order_sequences(n_versions):
    """The harness's block orders (harness.cpp, order_sequences); indices into the version list."""
    if n_versions == 1:
        return [(0,)]
    if n_versions == 2:
        return [(0, 1), (1, 0)]
    return [(0, 1, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0), (1, 0, 2), (0, 2, 1)]


def decision_quantiles(alpha=ALPHA, family=N_KERNELS):
    """Two-sided percentile interval with a Bonferroni-adjusted level."""
    a = alpha / family
    return a / 2, 1 - a / 2


def quantile(sorted_values, q):
    """Percentile with linear interpolation between order statistics (type 7)."""
    n = len(sorted_values)
    if n == 1:
        return sorted_values[0]
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, n - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


class Refused(Exception):
    """Input that must not be analyzed (integrity or schedule errors)."""

    def __init__(self, problems):
        super().__init__('; '.join(problems))
        self.problems = problems


# --------------------------------------------------------------------------- loading and validation

def load_rows(paths):
    """Read raw CSV files strictly. Each row keeps its file and position in the file."""
    rows, problems = [], []
    for path in paths:
        try:
            with open(path, newline='', encoding='ascii') as f:
                reader = csv.reader(f, strict=True)
                try:
                    header = next(reader, None)
                    if header != HEADER:
                        problems.append(f'{path}: header is not schema {SCHEMA}')
                        continue
                    for seq, rec in enumerate(reader):
                        n = reader.line_num
                        if len(rec) != len(HEADER):
                            problems.append(f'{path}:{n}: {len(rec)} fields, expected {len(HEADER)}')
                            continue
                        r = dict(zip(HEADER, rec))
                        r['_where'], r['_file'], r['_seq'] = f'{path}:{n}', str(path), seq
                        rows.append(r)
                except csv.Error as e:
                    problems.append(f'{path}:{reader.line_num}: malformed CSV ({e})')
        except UnicodeDecodeError as e:
            problems.append(f'{path}: not ASCII ({e.reason} at byte {e.start})')
        except OSError as e:
            problems.append(f'{path}: cannot read ({e.strerror})')
    if problems:
        raise Refused(problems)
    return rows


def config_key(r):
    return (r['kernel'], int(r['H']), int(r['W']), int(r['radius']), r['compiler'], r['build_variant'])


def key_str(key):
    kernel, h, w, radius, compiler, variant = key
    return f'{kernel} {h}x{w} r={radius} {compiler} {variant}'


def expected_peak_bytes(kernel, version, h, w, radius):
    """Analytic peak live temporary bytes (PLAN.md section 3; ADR-0003 section 8), computed here
    independently of the harness. A+ has A's memory plan."""
    full = version != 'B'
    if kernel == 'k1':
        k = 2 * radius + 1
        return 4 * (h if full else k) * (w - k + 1)
    return 4 * ((2 * h - 2) if full else 3) * (w - 2)


def expected_allocations(kernel, version):
    """ADR-0003 section 1: K1 one temporary in every version; K2 three in A and A+, one in B."""
    return 1 if kernel == 'k1' or version == 'B' else 3


def _int(value, where, name, problems, minimum=None):
    try:
        v = int(value)
    except (TypeError, ValueError):
        problems.append(f'{where}: {name}={value!r} is not an integer')
        return None
    if minimum is not None and v < minimum:
        problems.append(f'{where}: {name}={v} is below {minimum}')
        return None
    return v


def check_row(r, problems):
    """Type, range and accounting checks for one row (owner review of PR #4 revision 2, item 1).

    The harness's `valid` flag is not trusted: the expected peak and allocation
    count must equal the formulas above, and in counted builds the measured
    fields must justify exactly the reasons given (and `valid=1` only when
    there are none). Uncounted builds must carry "na" in the measured fields.
    Returns the typed row, or None if a field could not be parsed.
    """
    where = r['_where']
    n0 = len(problems)
    t = dict(r)
    for k in ('H', 'W', 'launch', 'call', 'block', 'position', 'expected_peak_temp_bytes',
              'expected_temp_allocations', 'minflt'):
        t[k] = _int(r[k], where, k, problems, minimum=0)
    for k in ('radius', 'seed'):
        t[k] = _int(r[k], where, k, problems)
    t['valid'] = _int(r['valid'], where, 'valid', problems)
    try:
        t['seconds'] = float(r['seconds'])
    except ValueError:
        problems.append(f'{where}: seconds={r["seconds"]!r} is not a number')
        t['seconds'] = None
    if len(problems) > n0:
        return None
    if r['schema'] != SCHEMA:
        problems.append(f'{where}: schema {r["schema"]!r}')
    if r['input'] != 'splitmix64':
        problems.append(f'{where}: input {r["input"]!r} is not the PLAN.md input')
    if t['seed'] != PREREGISTERED_SEED:
        problems.append(f'{where}: seed {t["seed"]} is not the pre-registered timing seed {PREREGISTERED_SEED}')
    if r['build_variant'] not in TIMING_VARIANTS:
        problems.append(f'{where}: build variant {r["build_variant"]!r} may not produce timing evidence')
    if not BUILD_ID_RE.fullmatch(r['build_id']):
        problems.append(f'{where}: build_id {r["build_id"]!r} is not 16 lowercase hexadecimal digits')
    if not COMPILER_RE.fullmatch(r['compiler']):
        problems.append(f'{where}: compiler label {r["compiler"]!r} is not "clang X.Y.Z" or "gcc X.Y.Z"')
    if r['version'] not in VERSIONS:
        problems.append(f'{where}: unknown version {r["version"]!r}')
    if r['kernel'] not in ('k1', 'k2'):
        problems.append(f'{where}: unknown kernel {r["kernel"]!r}')
    if r['phase'] not in ('warmup', 'timed'):
        problems.append(f'{where}: unknown phase {r["phase"]!r}')
    if t['valid'] not in (0, 1):
        problems.append(f'{where}: valid must be 0 or 1')
    if not (math.isfinite(t['seconds']) and t['seconds'] > 0):
        problems.append(f'{where}: seconds must be positive and finite')
    if len(problems) > n0:
        return t
    h, w, radius, kernel, version = t['H'], t['W'], t['radius'], r['kernel'], r['version']
    if kernel == 'k1' and not (radius >= 0 and 2 * radius + 1 <= min(h, w)):
        problems.append(f'{where}: k1 radius {radius} does not fit {h}x{w}')
        return t
    if kernel == 'k2' and not (radius == -1 and h >= 3 and w >= 3):
        problems.append(f'{where}: k2 needs radius -1 and at least 3x3')
        return t
    if t['expected_peak_temp_bytes'] != expected_peak_bytes(kernel, version, h, w, radius):
        problems.append(f'{where}: expected_peak_temp_bytes {t["expected_peak_temp_bytes"]} is not the analytic '
                        f'{expected_peak_bytes(kernel, version, h, w, radius)}')
    if t['expected_temp_allocations'] != expected_allocations(kernel, version):
        problems.append(f'{where}: expected_temp_allocations {t["expected_temp_allocations"]} is not '
                        f'{expected_allocations(kernel, version)}')
    reasons = [x for x in r['invalid_reason'].split(';') if x] if r['invalid_reason'] else []
    if len(set(reasons)) != len(reasons) or not set(reasons) <= KNOWN_REASONS:
        problems.append(f'{where}: invalid_reason {r["invalid_reason"]!r} is not a set of known reasons')
    if (t['valid'] == 1) != (not reasons):
        problems.append(f'{where}: valid={t["valid"]} is inconsistent with invalid_reason {r["invalid_reason"]!r}')
    measured = ('peak_temp_bytes', 'live_temp_bytes_after', 'temp_allocations')
    if r['build_variant'] == 'uncounted':
        for k in measured:
            if r[k] != 'na':
                problems.append(f'{where}: uncounted build must write na in {k}, found {r[k]!r}')
        if set(reasons) - {'output_mismatch'}:
            problems.append(f'{where}: uncounted build cannot report {r["invalid_reason"]!r}')
        return t
    for k in measured:
        t[k] = _int(r[k], where, k, problems, minimum=0)
    if any(t[k] is None for k in measured):
        return t
    implied = set()
    if t['peak_temp_bytes'] != t['expected_peak_temp_bytes']:
        implied.add('peak_mismatch')
    if t['live_temp_bytes_after'] != 0:
        implied.add('temp_leak')
    if t['temp_allocations'] != t['expected_temp_allocations']:
        implied.add('alloc_count_mismatch')
    if implied != set(reasons) - {'output_mismatch'}:
        problems.append(f'{where}: accounting fields imply {sorted(implied) or "no problem"} but the row reports '
                        f'{r["invalid_reason"]!r} (valid={t["valid"]})')
    return t


def validate(rows):
    """Integrity, accounting and schedule checks. Raises Refused with every problem found."""
    problems = []
    typed = []
    for r in rows:
        t = check_row(r, problems)
        if t is not None:
            typed.append(t)
    if problems:
        raise Refused(problems)

    problems += check_row_order(typed)

    # One build identity per (compiler, variant).
    ids = defaultdict(set)
    for t in typed:
        ids[(t['compiler'], t['build_variant'])].add(t['build_id'])
    for (compiler, variant), s in sorted(ids.items()):
        if len(s) > 1:
            problems.append(f'mixed build_id for {compiler} {variant}: {sorted(s)}')

    # Duplicates.
    seen = {}
    for t in typed:
        k = config_key(t) + (t['launch'], t['phase'], t['version'], t['call'])
        if k in seen:
            problems.append(f'duplicate row {t["_where"]} (same as {seen[k]})')
        else:
            seen[k] = t['_where']

    # Per configuration: one seed, all launches, the exact schedule.
    by_config = defaultdict(list)
    for t in typed:
        by_config[config_key(t)].append(t)
    for key, rs in sorted(by_config.items()):
        name = key_str(key)
        if len({t['seed'] for t in rs}) != 1:
            problems.append(f'{name}: more than one seed')
        launches = sorted({t['launch'] for t in rs})
        for launch in launches:
            # The harness marks every row of a run output_mismatch, or none.
            flags = {'output_mismatch' in t['invalid_reason'].split(';') for t in rs if t['launch'] == launch}
            if len(flags) > 1:
                problems.append(f'{name} launch {launch}: output_mismatch on some rows but not all')
        if tuple(launches) != LAUNCHES:
            problems.append(f'{name}: launches {launches}, expected {list(LAUNCHES)}')
        versions = sorted({t['version'] for t in rs})
        if versions != sorted(VERSIONS):
            problems.append(f'{name}: versions {versions}, expected A, A+, B')
            continue
        for launch in launches:
            problems += check_schedule(name, launch, [t for t in rs if t['launch'] == launch])
    if problems:
        raise Refused(problems)
    return typed


def check_row_order(typed):
    """Verify the order in which rows were written, per file, before anything is regrouped.

    The harness appends one (configuration, launch) run at a time, in block and
    position order, and the formal runner makes launch passes 0, 1, 2 over the
    same fixed configuration order (ADR-0003 section 5). So in each file:
    every run is one contiguous segment, its i-th row is block i // 3 and
    position i % 3, the segments' launches never decrease, and each launch
    pass lists the configurations in the same order.
    """
    problems = []
    by_file = defaultdict(list)
    for t in typed:
        by_file[t.get('_file', '')].append(t)
    for path, rs in by_file.items():
        rs = sorted(rs, key=lambda t: t.get('_seq', 0))
        segments = []
        for t in rs:
            run = (config_key(t), t['launch'])
            if segments and segments[-1][0] == run:
                segments[-1][1].append(t)
            else:
                segments.append((run, [t]))
        seen = set()
        for run, seg in segments:
            name = f'{key_str(run[0])} launch {run[1]}'
            if run in seen:
                problems.append(f'{path}: rows of {name} are not contiguous (order)')
            seen.add(run)
            for i, t in enumerate(seg):
                if (t['block'], t['position']) != (i // len(VERSIONS), i % len(VERSIONS)):
                    problems.append(f'{t["_where"]}: row {i} of {name} has block/position {t["block"]}/{t["position"]},'
                                    f' expected {i // len(VERSIONS)}/{i % len(VERSIONS)} as written (order)')
                    break
        launches = [run[1] for run, _ in segments]
        if launches != sorted(launches):
            problems.append(f'{path}: launches are not in launch-major order (all launch 0, then 1, then 2) (order)')
        passes = [[run[0] for run, _ in segments if run[1] == launch] for launch in LAUNCHES]
        present = [p for p in passes if p]
        if any(p != present[0] for p in present[1:]):
            problems.append(f'{path}: the configuration order differs between launch passes (order)')
    return problems


def check_schedule(name, launch, rs):
    """The rows of one (configuration, launch) must follow the pre-registered schedule exactly."""
    problems = []
    seqs = order_sequences(len(VERSIONS))
    n_blocks = WARMUP_BLOCKS + TIMED_CALLS
    blocks = defaultdict(list)
    for t in rs:
        blocks[t['block']].append(t)
    if sorted(blocks) != list(range(n_blocks)):
        return [f'{name} launch {launch}: blocks {min(blocks, default=None)}..{max(blocks, default=None)} '
                f'({len(blocks)} blocks), expected 0..{n_blocks - 1}']
    for b in range(n_blocks):
        got = sorted(blocks[b], key=lambda t: t['position'])
        expect = [VERSIONS[i] for i in seqs[(b + launch) % CYCLE]]
        if [t['position'] for t in got] != [0, 1, 2] or [t['version'] for t in got] != expect:
            problems.append(f'{name} launch {launch} block {b}: order '
                            f'{[(t["position"], t["version"]) for t in got]}, expected {expect} (schedule)')
            continue
        phase = 'warmup' if b < WARMUP_BLOCKS else 'timed'
        call = b if b < WARMUP_BLOCKS else b - WARMUP_BLOCKS
        for t in got:
            if t['phase'] != phase or t['call'] != call:
                problems.append(f'{t["_where"]}: phase/call {t["phase"]}/{t["call"]}, expected {phase}/{call} '
                                f'(schedule)')
    return problems


# --------------------------------------------------------------------------- statistics

def timed_blocks(rs):
    """{launch: [ {version: seconds} for each timed block in order ]}."""
    out = {}
    for launch in LAUNCHES:
        blocks = defaultdict(dict)
        for t in rs:
            if t['launch'] == launch and t['phase'] == 'timed':
                blocks[t['block']][t['version']] = t['seconds']
        out[launch] = [blocks[b] for b in sorted(blocks)]
    return out


def median(values):
    """Median with an overflow-safe midpoint: lo + (hi - lo) / 2 never exceeds hi."""
    v = sorted(values)
    n = len(v)
    if n == 0:
        raise Refused(['median of no values'])
    mid = n // 2
    return v[mid] if n % 2 else v[mid - 1] + (v[mid] - v[mid - 1]) / 2


def checked_ratio(num, den, what):
    """A derived ratio, refused unless finite and positive (no overflow, underflow or division by zero)."""
    r = num / den if den else math.inf
    if not (math.isfinite(r) and r > 0):
        raise Refused([f'{what}: derived ratio {num!r} / {den!r} is not finite and positive'])
    return r


def ratio(blocks_by_launch, x, y):
    xs = [blk[x] for launch in LAUNCHES for blk in blocks_by_launch[launch]]
    ys = [blk[y] for launch in LAUNCHES for blk in blocks_by_launch[launch]]
    return checked_ratio(median(xs), median(ys), f'rho({x}/{y})')


def per_launch_ratios(blocks_by_launch, x, y):
    return [checked_ratio(median([blk[x] for blk in blocks_by_launch[launch]]),
                          median([blk[y] for blk in blocks_by_launch[launch]]), f'rho({x}/{y}) launch {launch}')
            for launch in LAUNCHES]


def paired_block_bootstrap(blocks_by_launch, pairs, resamples, rng, run_length=CYCLE):
    """Paired, launch-stratified circular block bootstrap of median ratios.

    Within each launch, draws ceil(n / run_length) start indices uniformly and
    takes run_length consecutive measurement blocks from each (circularly),
    truncated to n blocks. Every measurement block carries all versions, so the
    ratios are computed on paired data. Returns {(x, y): sorted list of ratios}.
    """
    dist = {p: [] for p in pairs}
    versions = sorted({v for p in pairs for v in p})
    for _ in range(resamples):
        pooled = {v: [] for v in versions}
        for launch in LAUNCHES:
            blks = blocks_by_launch[launch]
            n = len(blks)
            taken = 0
            while taken < n:
                start = rng.randrange(n)
                for i in range(run_length):
                    if taken == n:
                        break
                    blk = blks[(start + i) % n]
                    for v in versions:
                        pooled[v].append(blk[v])
                    taken += 1
        med = {v: median(pooled[v]) for v in versions}
        for x, y in pairs:
            dist[(x, y)].append(checked_ratio(med[x], med[y], f'bootstrap rho({x}/{y})'))
    return {p: sorted(d) for p, d in dist.items()}


def unpaired_bootstrap(blocks_by_launch, x, y, resamples, rng):
    """ADR-0002's bootstrap: calls resampled independently within each (version, launch) stratum."""
    out = []
    strata = {(v, launch): [blk[v] for blk in blocks_by_launch[launch]] for v in (x, y) for launch in LAUNCHES}
    for _ in range(resamples):
        pooled = {x: [], y: []}
        for (v, launch), vals in strata.items():
            pooled[v].extend(rng.choice(vals) for _ in range(len(vals)))
        out.append(checked_ratio(median(pooled[x]), median(pooled[y]), f'historical bootstrap rho({x}/{y})'))
    return sorted(out)


def position(interval):
    """Where a decision interval lies relative to the 0.90 threshold (statistical reading only)."""
    lo, hi = interval
    if hi <= THRESHOLD:
        return 'meets'      # a >= 10 % improvement is supported at the interval's level
    if lo > THRESHOLD:
        return 'excludes'   # a >= 10 % improvement is ruled out at the interval's level
    return 'straddles'      # the threshold is inside the interval: neither shown nor ruled out


def analyze_config(key, rs, resamples):
    blocks = timed_blocks(rs)
    rng = random.Random(f'{SEED}:{key_str(key)}')
    q_lo, q_hi = decision_quantiles()
    pairs = [('B', 'A'), ('B', 'A+'), ('A+', 'A')]
    boot = paired_block_bootstrap(blocks, pairs, resamples, rng)
    res = {'config': key_str(key), 'valid': True, 'invalid_rows': 0, 'comparisons': {}}
    for x, y in pairs:
        d = boot[(x, y)]
        launch_r = per_launch_ratios(blocks, x, y)
        lo, hi = quantile(d, q_lo), quantile(d, q_hi)
        c = {'rho': ratio(blocks, x, y), 'per_launch': launch_r,
             'paired_interval': [lo, hi], 'paired_width': hi - lo,
             'paired_95': [quantile(d, 0.025), quantile(d, 0.975)],
             'slower': quantile(d, 0.025) > 1.0}
        if (x, y) != ('A+', 'A'):
            c['adr0003_pass'] = hi <= THRESHOLD and all(r <= THRESHOLD for r in launch_r)
            c['interval_position'] = position((lo, hi))
        res['comparisons'][f'{x}/{y}'] = c
    hist = unpaired_bootstrap(blocks, 'B', 'A', resamples, rng)
    h_lo, h_hi = quantile(hist, 0.025), quantile(hist, 0.975)
    res['historical'] = {'rho': ratio(blocks, 'B', 'A'), 'interval_95': [h_lo, h_hi], 'width': h_hi - h_lo,
                         'per_launch': per_launch_ratios(blocks, 'B', 'A')}
    res['historical']['pass'] = h_hi <= THRESHOLD and all(r <= THRESHOLD for r in res['historical']['per_launch'])
    res['historical']['interval_position'] = position((h_lo, h_hi))
    return res


def compiler_family(label):
    """("clang", 18) from "clang 18.1.3"; None for anything else (labels are validated earlier)."""
    m = COMPILER_RE.fullmatch(label)
    return (m.group(1), int(m.group(2))) if m else None


def gate_keys(present_keys):
    """The eight gate configurations, matched by parsed compiler family and major version."""
    found, missing = [], []
    for kernel in ('k1', 'k2'):
        radius = GATE_K1_RADIUS if kernel == 'k1' else -1
        for (h, w) in GATE_SHAPES:
            for family in GATE_FAMILIES:
                m = [k for k in present_keys if k[0] == kernel and (k[1], k[2]) == (h, w) and k[3] == radius
                     and compiler_family(k[4]) == family and k[5] == 'primary']
                if len(m) == 1:
                    found.append(m[0])
                else:
                    missing.append(f'{kernel} {h}x{w} {family[0]} {family[1]}.x primary' + (' (ambiguous)' if m else ''))
    return found, missing


def diagnostics(key, rs):
    """Validity summary of one configuration (no statistics)."""
    bad = [t for t in rs if t['valid'] != 1]
    reasons = defaultdict(int)
    for t in bad:
        for x in t['invalid_reason'].split(';'):
            reasons[x] += 1
    return {'config': key_str(key), 'valid': not bad, 'invalid_rows': len(bad), 'invalid_reasons': dict(reasons)}


def analyze(rows, resamples=RESAMPLES):
    if len({r.get('_file') for r in rows}) > 1:
        raise Refused(['a formal analysis takes exactly one session CSV: launch-major order cannot be verified '
                       'across files'])
    typed = validate(rows)
    by_config = defaultdict(list)
    for t in typed:
        by_config[config_key(t)].append(t)
    gate, missing = gate_keys(list(by_config))
    if missing:
        raise Refused([f'missing gate configuration: {m}' for m in missing])
    report = {'preregistered': resamples == RESAMPLES, 'resamples': resamples, 'threshold': THRESHOLD,
              'decision_quantiles': list(decision_quantiles()), 'configs': {}, 'supplementary': {}}

    # Invalid runs are excluded from every statistic (PLAN.md section 7; results/README.md). If any gate
    # configuration is invalid, nothing is scored: no gate, historical or statistical conclusion.
    diag = {key: diagnostics(key, rs) for key, rs in by_config.items()}
    if not all(diag[k]['valid'] for k in gate):
        report['configs'] = {key_str(k): diag[k] for k in gate}
        report['supplementary'] = {key_str(k): diag[k] for k in sorted(set(by_config) - set(gate))}
        report['kernels'] = {kernel: {'valid': all(diag[k]['valid'] for k in gate if k[0] == kernel)}
                             for kernel in ('k1', 'k2')}
        report.update({'outcome': 'invalid', 'gate': 'no conclusion', 'historical_rule_outcome': 'no conclusion',
                       'statistical_interpretation': 'no conclusion (invalid data)'})
        return report
    for key in gate:
        report['configs'][key_str(key)] = analyze_config(key, by_config[key], resamples)
    for key in sorted(set(by_config) - set(gate)):
        entry = diag[key]
        if entry['valid']:  # invalid supplementary runs get diagnostics only
            blocks = timed_blocks(by_config[key])
            entry = dict(entry, rho={f'{x}/{y}': ratio(blocks, x, y) for x, y in (('B', 'A'), ('B', 'A+'), ('A+', 'A'))})
        report['supplementary'][key_str(key)] = entry

    kernels = {}
    for kernel in ('k1', 'k2'):
        cs = [report['configs'][key_str(k)] for k in gate if k[0] == kernel]
        passed = all(c['historical']['pass'] and c['comparisons']['B/A']['adr0003_pass']
                     and c['comparisons']['B/A+']['adr0003_pass'] for c in cs)
        widest = max(max(c['comparisons']['B/A']['paired_width'], c['comparisons']['B/A+']['paired_width'],
                         c['historical']['width']) for c in cs)
        positions = [p for c in cs for p in (c['historical']['interval_position'],
                                             c['comparisons']['B/A']['interval_position'],
                                             c['comparisons']['B/A+']['interval_position'])]
        if passed:
            reading = 'improvement supported'
        elif 'excludes' in positions:
            reading = 'improvement excluded'
        else:
            reading = 'undetermined'
        kernels[kernel] = {'pass': passed, 'historical_pass': all(c['historical']['pass'] for c in cs),
                           'widest_interval': widest, 'valid': all(c['valid'] for c in cs),
                           'statistical_interpretation': reading}
    report['kernels'] = kernels
    if any(k['pass'] for k in kernels.values()):
        outcome = 'success'
    elif any(k['widest_interval'] > MAX_WIDTH for k in kernels.values()):
        outcome = 'inconclusive'
    else:
        outcome = 'falsified'
    report['outcome'] = outcome
    report['gate'] = {'success': 'met', 'invalid': 'no conclusion'}.get(outcome, 'not met')
    report['historical_rule_outcome'] = 'pass' if any(k['historical_pass'] for k in kernels.values()) else 'fail'
    # Statistical reading, reported separately from the gate classification (owner review of PR #4
    # revision 2, item 3). "falsified" above is the gate label (RQ1 not met, all decision intervals
    # at most 0.10 wide); it does not by itself show that a >= 10 % improvement is absent. That needs
    # a decision interval lying wholly above 0.90 ("improvement excluded") for every kernel.
    readings = [k['statistical_interpretation'] for k in kernels.values()]
    if 'improvement supported' in readings:
        report['statistical_interpretation'] = 'improvement supported'
    elif all(r == 'improvement excluded' for r in readings):
        report['statistical_interpretation'] = 'improvement excluded'
    else:
        report['statistical_interpretation'] = 'undetermined'
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('csv', nargs='+')
    ap.add_argument('--out')
    ap.add_argument('--resamples', type=int, default=RESAMPLES)
    ap.add_argument('--validate-only', action='store_true', help='integrity and schedule checks only')
    args = ap.parse_args(argv)
    try:
        if not args.validate_only and len(args.csv) != 1:
            raise Refused(['a formal analysis takes exactly one session CSV'])
        rows = load_rows(args.csv)
        if args.validate_only:
            validate(rows)
            print(f'valid: {len(rows)} rows')
            return 0
        report = analyze(rows, args.resamples)
    except Refused as e:
        for p in e.problems:
            print(f'refused: {p}', file=sys.stderr)
        if args.out:
            with open(args.out, 'w', encoding='utf-8') as f:
                json.dump({'outcome': 'refused', 'problems': e.problems}, f, indent=2)
        return 2
    text = json.dumps(report, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(text + '\n')
    print(f'gate outcome: {report["outcome"]} (gate {report["gate"]}; historical rule: '
          f'{report["historical_rule_outcome"]}; preregistered settings: {report["preregistered"]})')
    print(f'statistical interpretation (separate from the gate): {report["statistical_interpretation"]}')
    for k, v in report['kernels'].items():
        if 'pass' not in v:  # invalid gate: nothing was scored
            print(f'  {k}: valid={v["valid"]} (not scored)')
            continue
        print(f'  {k}: pass={v["pass"]} historical={v["historical_pass"]} '
              f'widest interval={v["widest_interval"]:.4f} reading={v["statistical_interpretation"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
