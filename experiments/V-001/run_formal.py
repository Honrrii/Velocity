"""Formal RQ1 benchmark runner for experiment V-001 (ADR-0003; prepared, **not yet executed**).

Owner review of PR #4 revision 2, item 6: a reproducible runner with an
environment checklist. It refuses to measure until the owner has accepted
ADR-0003 AND passes an explicit authorization note:

    python experiments/V-001/run_formal.py --label LABEL --dry-run
    python experiments/V-001/run_formal.py --label LABEL --authorize "owner: <note>"

--dry-run performs the read-only environment checks and prints the exact
plan (builds, correctness gate, launch-major timing commands, analysis). It
builds nothing, times nothing and writes nothing.

A formal run, in order:
 1. Preflight: ADR-0003 Accepted; a clean git tree; clang++ 18 and g++ 13;
    valgrind and taskset present; the pinned CPU allowed; enough available
    memory; 1-minute load average at most --max-load. It also records CPU
    model, frequency governor, boost/turbo state and current MHz (or "not
    exposed"), kernel, memory, tool versions and the git commit. Any failed
    check aborts before anything is built.
 2. Builds into experiments/V-001/harness/build/formal-<label>/ (primary and
    uncounted; native with --with-native); BUILD_INFO copies go to the
    evidence directory.
 3. Correctness gate, all of which must pass before any timing: selftest on
    every build; check.py at S, M, L, N on v001_check and v001_harness for
    both primary compilers; default check.py on the other builds; memcheck.sh
    on both primary v001_harness binaries.
 4. Timing, launch-major (ADR-0003 section 5): for launch 0, 1, 2, every
    configuration in the fixed order of CONFIGS, each pinned with
    `taskset -c CPU`, with v001_harness only, `--seed 1 --warmup 3 --calls 24
    --versions A,A+,B`. Load average and CPU MHz are logged after each launch
    pass. An exit status of 3 (invalid run) is recorded and the run goes on;
    any other failure stops it.
 5. Analysis: analyze.py at the pre-registered settings -> report.json.
 6. Retention: commands.txt (every command, start time, exit status),
    env.txt, env-during.txt, check.txt, memcheck.txt, raw.csv, report.json,
    BUILD_INFO-*.txt and MANIFEST.sha256. The evidence directory is
    experiments/V-001/results/<date>-<label>/ (git-tracked); it must not
    already exist; nothing is deleted, invalid runs included.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / 'experiments' / 'V-001'
HARNESS = EXP / 'harness'
ADR = ROOT / 'docs' / 'decisions' / '0003-three-way-rq1-comparison.md'
COMPILERS = ('clang++', 'g++')
SHAPES = {'S': (256, 256), 'M': (2048, 2048), 'L': (8192, 8192), 'N': (1999, 3001)}

# Fixed configuration order for every launch pass. Gate configurations first
# (primary build, M and L, K1 r = 2 and K2), then the reported-only ones
# (PLAN.md section 6: S, N, K1 r = 1 and r = 8 at M; ADR-0003: uncounted at M, L).
CONFIGS = (
    [('primary', cxx, kernel, shape, 2 if kernel == 'k1' else None)
     for shape in ('M', 'L') for kernel in ('k1', 'k2') for cxx in COMPILERS]
    + [('primary', cxx, kernel, shape, 2 if kernel == 'k1' else None)
       for shape in ('S', 'N') for kernel in ('k1', 'k2') for cxx in COMPILERS]
    + [('primary', cxx, 'k1', 'M', r) for r in (1, 8) for cxx in COMPILERS]
    + [('uncounted', cxx, kernel, shape, 2 if kernel == 'k1' else None)
       for shape in ('M', 'L') for kernel in ('k1', 'k2') for cxx in COMPILERS]
)
NATIVE_CONFIGS = [('native', cxx, kernel, shape, 2 if kernel == 'k1' else None)
                  for shape in ('M', 'L') for kernel in ('k1', 'k2') for cxx in COMPILERS]


def adr_status():
    m = re.search(r'^- Status: \*\*(\w+)\*\*', ADR.read_text(encoding='utf-8'), re.M)
    return m.group(1) if m else 'unknown'


def build_dir_name(variant, cxx):
    return cxx + ('' if variant == 'primary' else f'-{variant}')


def process_bytes(kernel, h, w, radius):
    """Rough peak bytes of one `time` process with three versions: input, three outputs, A's peak temporary."""
    if kernel == 'k1':
        k = 2 * radius + 1
        out = (h - k + 1) * (w - k + 1)
        temp = h * (w - k + 1)
    else:
        out = h - 2
        temp = (2 * h - 2) * (w - 2)
    return 4 * (h * w + 3 * out + temp)


# --------------------------------------------------------------------------- environment

def read(path):
    try:
        return Path(path).read_text(encoding='utf-8', errors='replace').strip()
    except OSError:
        return None


def tool_line(argv):
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        return (out.stdout or out.stderr).strip().splitlines()[0]
    except (OSError, IndexError, subprocess.TimeoutExpired):
        return None


def frequency_state():
    """CPU frequency behaviour as exposed (or not) by this host."""
    lines = []
    cpus = sorted(Path('/sys/devices/system/cpu').glob('cpu[0-9]*'))
    for cpu in cpus:
        base = cpu / 'cpufreq'
        vals = {k: read(base / k) for k in ('scaling_governor', 'scaling_min_freq', 'scaling_max_freq',
                                            'scaling_cur_freq', 'scaling_driver')}
        lines.append(f'{cpu.name}: ' + (', '.join(f'{k}={v}' for k, v in vals.items() if v is not None)
                                        or 'cpufreq not exposed'))
    for name, path in (('intel_pstate/no_turbo', '/sys/devices/system/cpu/intel_pstate/no_turbo'),
                       ('cpufreq/boost', '/sys/devices/system/cpu/cpufreq/boost')):
        lines.append(f'{name}: {read(path) if read(path) is not None else "not exposed"}')
    mhz = [ln.split(':', 1)[1].strip() for ln in (read('/proc/cpuinfo') or '').splitlines() if ln.startswith('cpu MHz')]
    lines.append(f'cpu MHz (/proc/cpuinfo): {", ".join(mhz) if mhz else "not exposed"}')
    return lines


def mem_available():
    for ln in (read('/proc/meminfo') or '').splitlines():
        if ln.startswith('MemAvailable:'):
            return int(ln.split()[1]) * 1024
    return None


def load1():
    s = read('/proc/loadavg')
    return float(s.split()[0]) if s else None


def preflight(args):
    """Read-only checks. Returns a list of (name, ok, detail)."""
    checks = []

    def add(name, ok, detail):
        checks.append((name, bool(ok), detail))

    status = adr_status()
    add('ADR-0003 accepted by the owner', status == 'Accepted', f'status: {status}')
    porcelain = subprocess.run(['git', '-C', str(ROOT), 'status', '--porcelain'], capture_output=True, text=True)
    add('git tree clean', porcelain.returncode == 0 and not porcelain.stdout.strip(),
        porcelain.stdout.strip()[:300] or 'clean')
    clang = tool_line(['clang++', '--version']) or ''
    add('clang++ 18', re.search(r'clang version 18\.', clang), clang or 'not found')
    gcc = (subprocess.run(['g++', '-dumpfullversion'], capture_output=True, text=True).stdout.strip()
           if shutil.which('g++') else '')
    add('g++ 13', gcc.startswith('13.'), gcc or 'not found')
    add('valgrind present (correctness gate)', shutil.which('valgrind'), tool_line(['valgrind', '--version']) or 'missing')
    add('taskset present (CPU affinity)', shutil.which('taskset'), shutil.which('taskset') or 'missing')
    allowed = sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else []
    add(f'CPU {args.cpu} allowed for pinning', args.cpu in allowed, f'allowed CPUs: {allowed}')
    add('at least 2 CPUs (pinned CPU not the only one)', len(allowed) >= 2, f'{len(allowed)} CPUs allowed')
    need = max(process_bytes(k, *SHAPES[s], r or 0) for (_, _, k, s, r) in CONFIGS)
    avail = mem_available()
    want = max(int(args.min_free_gib * 2 ** 30), 2 * need)
    add('available memory', avail is not None and avail >= want,
        f'MemAvailable {avail} bytes; required {want} (2 x largest process estimate {need})')
    l1 = load1()
    add(f'1-minute load average <= {args.max_load}', l1 is not None and l1 <= args.max_load, f'loadavg: {read("/proc/loadavg")}')
    return checks


def environment_record():
    lines = [f'date_utc: {dt.datetime.now(dt.timezone.utc).isoformat()}', f'platform: {platform.platform()}',
             f'python: {sys.version.split()[0]}']
    for argv in (['uname', '-a'], ['nproc'], ['git', '-C', str(ROOT), 'rev-parse', 'HEAD'],
                 ['clang++', '--version'], ['g++', '--version'], ['valgrind', '--version'], ['taskset', '--version']):
        lines.append(f'{" ".join(argv)}: {tool_line(argv)}')
    lscpu = subprocess.run(['lscpu'], capture_output=True, text=True) if shutil.which('lscpu') else None
    lines.append('lscpu:\n' + (lscpu.stdout if lscpu else 'not available'))
    lines.append('meminfo:\n' + '\n'.join((read('/proc/meminfo') or '').splitlines()[:5]))
    lines.append(f'loadavg: {read("/proc/loadavg")}')
    lines.append('frequency:\n' + '\n'.join(frequency_state()))
    return '\n'.join(lines) + '\n'


# --------------------------------------------------------------------------- plan

def plan(args, evidence, build_root):
    """The exact command list of a formal run: (label, argv, env overrides, output file or None, policy)."""
    variants = ['primary', 'uncounted'] + (['native'] if args.with_native else [])
    configs = CONFIGS + (NATIVE_CONFIGS if args.with_native else [])
    steps = []
    for v in variants:
        flag = [] if v == 'primary' else [f'--{v}']
        steps.append(('build', [str(HARNESS / 'build.sh'), *flag], {'BUILD_DIR': str(build_root)}, None, 'stop'))
    for v in variants:
        for cxx in COMPILERS:
            d = build_root / build_dir_name(v, cxx)
            for exe in ('v001_harness', 'v001_check'):
                steps.append(('selftest', [str(d / exe), 'selftest'], {}, 'check.txt', 'stop'))
            shapes = ['--shapes', 'S,M,L,N'] if v == 'primary' else []
            exes = ('v001_check', 'v001_harness') if v == 'primary' else ('v001_harness',)
            for exe in exes:
                steps.append(('check', [sys.executable, str(HARNESS / 'check.py'), '--binary', str(d / exe), *shapes],
                              {}, 'check.txt', 'stop'))
    for cxx in COMPILERS:
        steps.append(('memcheck', [str(HARNESS / 'memcheck.sh'), str(build_root / cxx / 'v001_harness')], {},
                      'memcheck.txt', 'stop'))
    for launch in (0, 1, 2):
        for variant, cxx, kernel, shape, radius in configs:
            h, w = SHAPES[shape]
            exe = build_root / build_dir_name(variant, cxx) / 'v001_harness'
            argv = ['taskset', '-c', str(args.cpu), str(exe), 'time', kernel, '--shape', f'{h}x{w}',
                    *(['--radius', str(radius)] if radius is not None else []), '--seed', '1',
                    '--versions', 'A,A+,B', '--warmup', '3', '--calls', '24', '--launch', str(launch),
                    '--csv', str(evidence / 'raw.csv')]
            steps.append((f'time launch {launch}', argv, {}, None, 'continue-on-3'))
        steps.append(('env-during', ['cat', '/proc/loadavg'], {}, 'env-during.txt', 'stop'))
    steps.append(('analyze', [sys.executable, str(EXP / 'analysis' / 'analyze.py'), str(evidence / 'raw.csv'),
                              '--out', str(evidence / 'report.json')], {}, 'analysis.txt', 'record'))
    return steps


def manifest(evidence):
    lines = []
    for f in sorted(evidence.iterdir()):
        if f.is_file() and f.name != 'MANIFEST.sha256':
            lines.append(f'{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}')
    (evidence / 'MANIFEST.sha256').write_text('\n'.join(lines) + '\n')


def execute(args, evidence, build_root, steps):
    evidence.mkdir(parents=True)
    (evidence / 'env.txt').write_text(environment_record() + f'authorization: {args.authorize}\n'
                                      f'pinned_cpu: {args.cpu}\n')
    log = open(evidence / 'commands.txt', 'w', encoding='utf-8')
    status = 0
    for name, argv, env, out, policy in steps:
        start = dt.datetime.now(dt.timezone.utc).isoformat()
        envs = ' '.join(f'{k}={shlex.quote(v)}' for k, v in env.items())
        sink = open(evidence / out, 'a', encoding='utf-8') if out else subprocess.DEVNULL
        if out:
            sink.write(f'\n$ {envs} {shlex.join(argv)}\n'.lstrip())
            sink.flush()
        proc = subprocess.run(argv, env={**os.environ, **env}, stdout=sink, stderr=subprocess.STDOUT, cwd=ROOT)
        if out:
            sink.close()
        log.write(f'{start}\t{name}\texit={proc.returncode}\t{envs} {shlex.join(argv)}\n'.replace('\t ', '\t'))
        log.flush()
        if name == 'env-during':
            with open(evidence / 'env-during.txt', 'a', encoding='utf-8') as f:
                f.write('\n'.join(frequency_state()) + '\n')
        if proc.returncode != 0 and not (policy == 'continue-on-3' and proc.returncode == 3) and policy != 'record':
            status = proc.returncode
            print(f'stopped: {name} exited {proc.returncode}; see {evidence}', file=sys.stderr)
            break
        if proc.returncode == 3:
            status = 3
    log.close()
    for cxx in COMPILERS:
        for v in ('primary', 'uncounted', 'native'):
            info = build_root / build_dir_name(v, cxx) / 'BUILD_INFO.txt'
            if info.exists():
                shutil.copy(info, evidence / f'BUILD_INFO-{build_dir_name(v, cxx)}.txt')
    manifest(evidence)
    return status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--label', required=True, help='short run label, [a-z0-9-]+')
    ap.add_argument('--dry-run', action='store_true', help='checks and plan only; builds and measures nothing')
    ap.add_argument('--authorize', help='the owner\'s authorization note (required for a formal run)')
    ap.add_argument('--cpu', type=int, default=1, help='CPU to pin timing processes to (default 1)')
    ap.add_argument('--max-load', type=float, default=0.5, help='maximum 1-minute load average (default 0.5)')
    ap.add_argument('--min-free-gib', type=float, default=3.0, help='minimum MemAvailable in GiB (default 3)')
    ap.add_argument('--with-native', action='store_true', help='also time the -march=native builds (report only)')
    args = ap.parse_args(argv)
    if not re.fullmatch(r'[a-z0-9-]+', args.label):
        ap.error('label must match [a-z0-9-]+')
    date = dt.datetime.now(dt.timezone.utc).date().isoformat()  # UTC, like every other timestamp here
    evidence = EXP / 'results' / f'{date}-{args.label}'
    build_root = HARNESS / 'build' / f'formal-{args.label}'
    steps = plan(args, evidence, build_root)
    checks = preflight(args)

    for name, ok, detail in checks:
        print(f'[{"ok" if ok else "FAIL"}] {name}: {detail}')
    if args.dry_run:
        print(f'\nplan ({len(steps)} commands; evidence {evidence}):')
        for name, a, env, out, _ in steps:
            envs = ' '.join(f'{k}={shlex.quote(v)}' for k, v in env.items())
            print(f'  [{name}] {(envs + " ") if envs else ""}{shlex.join(a)}' + (f'  >> {out}' if out else ''))
        print('\ndry run: nothing was built, measured or written')
        return 0
    if not args.authorize:
        print('refused: a formal run needs --authorize "<owner authorization note>"', file=sys.stderr)
        return 2
    failed = [name for name, ok, _ in checks if not ok]
    if failed:
        print(f'refused: preflight failed: {"; ".join(failed)}', file=sys.stderr)
        return 2
    if evidence.exists():
        print(f'refused: {evidence} already exists (evidence is never overwritten)', file=sys.stderr)
        return 2
    return execute(args, evidence, build_root, steps)


if __name__ == '__main__':
    sys.exit(main())
