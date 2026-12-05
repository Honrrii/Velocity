"""Pre-registered RQ1 analysis of V-001 raw timing results (ADR-0003, Proposed).

Reads one or more raw CSV files written by `v001_harness time` (schema
v001-raw-3), validates them, and applies the pre-registered decision rules.
Written and tested on synthetic data **before** any formal measurement
(owner review of PR #4, item 6). Standard library only.

Usage:
    python experiments/V-001/analysis/analyze.py RAW.csv [RAW2.csv ...] [--out report.json]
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
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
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
SEED = 20261202
ALPHA = 0.05
N_KERNELS = 2  # Bonferroni family for "K1 or K2" (ADR-0003 section 7)
GATE_SHAPES = ((2048, 2048), (8192, 8192))
GATE_COMPILERS = ('clang 18.', 'gcc 13.')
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
    rows, problems = [], []
    for path in paths:
        with open(path, newline='', encoding='ascii') as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header != HEADER:
                problems.append(f'{path}: header is not schema {SCHEMA}')
                continue
            for n, rec in enumerate(reader, start=2):
                if len(rec) != len(HEADER):
                    problems.append(f'{path}:{n}: {len(rec)} fields, expected {len(HEADER)}')
                    continue
                r = dict(zip(HEADER, rec))
                r['_where'] = f'{path}:{n}'
                rows.append(r)
    if problems:
        raise Refused(problems)
    return rows


def config_key(r):
    return (r['kernel'], int(r['H']), int(r['W']), int(r['radius']), r['compiler'], r['build_variant'])


def key_str(key):
    kernel, h, w, radius, compiler, variant = key
    return f'{kernel} {h}x{w} r={radius} {compiler} {variant}'


def validate(rows):
    """Integrity and schedule checks. Raises Refused with every problem found."""
    problems = []
    typed = []
    for r in rows:
        try:
            t = dict(r)
            for k in ('H', 'W', 'radius', 'seed', 'launch', 'call', 'block', 'position', 'valid'):
                t[k] = int(r[k])
            t['seconds'] = float(r['seconds'])
        except ValueError:
            problems.append(f'{r["_where"]}: non-numeric field')
            continue
        if r['schema'] != SCHEMA:
            problems.append(f'{r["_where"]}: schema {r["schema"]!r}')
        if r['input'] != 'splitmix64':
            problems.append(f'{r["_where"]}: input {r["input"]!r} is not the PLAN.md input')
        if r['build_variant'] not in TIMING_VARIANTS:
            problems.append(f'{r["_where"]}: build variant {r["build_variant"]!r} may not produce timing evidence')
        if r['version'] not in VERSIONS:
            problems.append(f'{r["_where"]}: unknown version {r["version"]!r}')
        if r['phase'] not in ('warmup', 'timed'):
            problems.append(f'{r["_where"]}: unknown phase {r["phase"]!r}')
        if t['valid'] not in (0, 1):
            problems.append(f'{r["_where"]}: valid must be 0 or 1')
        if not (t['seconds'] > 0 and math.isfinite(t['seconds'])):
            problems.append(f'{r["_where"]}: seconds must be positive and finite')
        typed.append(t)
    if problems:
        raise Refused(problems)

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


def ratio(blocks_by_launch, x, y):
    xs = [blk[x] for launch in LAUNCHES for blk in blocks_by_launch[launch]]
    ys = [blk[y] for launch in LAUNCHES for blk in blocks_by_launch[launch]]
    return statistics.median(xs) / statistics.median(ys)


def per_launch_ratios(blocks_by_launch, x, y):
    return [statistics.median(blk[x] for blk in blocks_by_launch[launch])
            / statistics.median(blk[y] for blk in blocks_by_launch[launch]) for launch in LAUNCHES]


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
        med = {v: statistics.median(pooled[v]) for v in versions}
        for x, y in pairs:
            dist[(x, y)].append(med[x] / med[y])
    return {p: sorted(d) for p, d in dist.items()}


def unpaired_bootstrap(blocks_by_launch, x, y, resamples, rng):
    """ADR-0002's bootstrap: calls resampled independently within each (version, launch) stratum."""
    out = []
    strata = {(v, launch): [blk[v] for blk in blocks_by_launch[launch]] for v in (x, y) for launch in LAUNCHES}
    for _ in range(resamples):
        pooled = {x: [], y: []}
        for (v, launch), vals in strata.items():
            pooled[v].extend(rng.choice(vals) for _ in range(len(vals)))
        out.append(statistics.median(pooled[x]) / statistics.median(pooled[y]))
    return sorted(out)


def analyze_config(key, rs, resamples):
    blocks = timed_blocks(rs)
    rng = random.Random(f'{SEED}:{key_str(key)}')
    q_lo, q_hi = decision_quantiles()
    pairs = [('B', 'A'), ('B', 'A+'), ('A+', 'A')]
    boot = paired_block_bootstrap(blocks, pairs, resamples, rng)
    res = {'config': key_str(key), 'valid': all(t['valid'] == 1 for t in rs),
           'invalid_rows': sum(1 for t in rs if t['valid'] != 1), 'comparisons': {}}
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
        res['comparisons'][f'{x}/{y}'] = c
    hist = unpaired_bootstrap(blocks, 'B', 'A', resamples, rng)
    h_lo, h_hi = quantile(hist, 0.025), quantile(hist, 0.975)
    res['historical'] = {'rho': ratio(blocks, 'B', 'A'), 'interval_95': [h_lo, h_hi], 'width': h_hi - h_lo,
                         'per_launch': per_launch_ratios(blocks, 'B', 'A')}
    res['historical']['pass'] = h_hi <= THRESHOLD and all(r <= THRESHOLD for r in res['historical']['per_launch'])
    return res


def gate_keys(present_keys):
    """The eight gate configurations, matched against the keys present (compiler by family prefix)."""
    found, missing = [], []
    for kernel in ('k1', 'k2'):
        radius = GATE_K1_RADIUS if kernel == 'k1' else -1
        for (h, w) in GATE_SHAPES:
            for family in GATE_COMPILERS:
                m = [k for k in present_keys if k[0] == kernel and (k[1], k[2]) == (h, w) and k[3] == radius
                     and k[4].startswith(family) and k[5] == 'primary']
                if len(m) == 1:
                    found.append(m[0])
                else:
                    missing.append(f'{kernel} {h}x{w} {family}* primary' + (' (ambiguous)' if m else ''))
    return found, missing


def analyze(rows, resamples=RESAMPLES):
    typed = validate(rows)
    by_config = defaultdict(list)
    for t in typed:
        by_config[config_key(t)].append(t)
    gate, missing = gate_keys(list(by_config))
    if missing:
        raise Refused([f'missing gate configuration: {m}' for m in missing])
    report = {'preregistered': resamples == RESAMPLES, 'resamples': resamples, 'threshold': THRESHOLD,
              'decision_quantiles': list(decision_quantiles()), 'configs': {}, 'supplementary': {}}
    for key in gate:
        report['configs'][key_str(key)] = analyze_config(key, by_config[key], resamples)
    for key in sorted(set(by_config) - set(gate)):
        blocks = timed_blocks(by_config[key])
        report['supplementary'][key_str(key)] = {
            'valid': all(t['valid'] == 1 for t in by_config[key]),
            'rho': {f'{x}/{y}': ratio(blocks, x, y) for x, y in (('B', 'A'), ('B', 'A+'), ('A+', 'A'))}}

    kernels = {}
    for kernel in ('k1', 'k2'):
        cs = [report['configs'][key_str(k)] for k in gate if k[0] == kernel]
        passed = all(c['historical']['pass'] and c['comparisons']['B/A']['adr0003_pass']
                     and c['comparisons']['B/A+']['adr0003_pass'] for c in cs)
        widest = max(max(c['comparisons']['B/A']['paired_width'], c['comparisons']['B/A+']['paired_width'],
                         c['historical']['width']) for c in cs)
        kernels[kernel] = {'pass': passed, 'historical_pass': all(c['historical']['pass'] for c in cs),
                           'widest_interval': widest, 'valid': all(c['valid'] for c in cs)}
    report['kernels'] = kernels
    if not all(k['valid'] for k in kernels.values()):
        outcome = 'invalid'
    elif any(k['pass'] for k in kernels.values()):
        outcome = 'success'
    elif any(k['widest_interval'] > MAX_WIDTH for k in kernels.values()):
        outcome = 'inconclusive'
    else:
        outcome = 'falsified'
    report['outcome'] = outcome
    report['historical_rule_outcome'] = 'pass' if any(k['historical_pass'] for k in kernels.values()) else 'fail'
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('csv', nargs='+')
    ap.add_argument('--out')
    ap.add_argument('--resamples', type=int, default=RESAMPLES)
    ap.add_argument('--validate-only', action='store_true', help='integrity and schedule checks only')
    args = ap.parse_args(argv)
    try:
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
    print(f'outcome: {report["outcome"]} (historical rule: {report["historical_rule_outcome"]}; '
          f'preregistered settings: {report["preregistered"]})')
    for k, v in report['kernels'].items():
        print(f'  {k}: pass={v["pass"]} historical={v["historical_pass"]} valid={v["valid"]} '
              f'widest interval={v["widest_interval"]:.4f}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
