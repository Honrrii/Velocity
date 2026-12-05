#!/usr/bin/env bash
# Valgrind memcheck validation of versions A, A+ and B (ADR-0003 section 4;
# owner review of PR #4, item 5). Correctness only; never timed.
#
# Usage: memcheck.sh BINARY [--quick]
#   --quick runs a small subset (used by the unit tests); the full set takes
#   about a minute per binary.
#   BINARY should be a primary-variant v001_harness (ordinary allocation
#   functions, baseline x86-64 ISA: Valgrind does not support AVX-512, so do
#   not use a --native build).
#
# Memcheck tracks the definedness of every byte independently of the NaN
# poisoning in v001_check. Each case below writes every output element (to
# /dev/null via --dump, which passes the bytes to write(2)) and compares the
# versions element by element (`compare` branches on every value), so a value
# derived from an uninitialized temporary is reported. Any memcheck error,
# invalid access or leak of definite memory makes this script fail.
#
# Valgrind is a system tool (valgrind 3.22.0 in the 2026-12-04 container); it
# is not a project dependency. Adding it to CI needs the owner's approval.
set -euo pipefail

bin="${1:?usage: memcheck.sh BINARY [--quick]}"
quick="${2:-}"
command -v valgrind >/dev/null 2>&1 || { echo "valgrind not installed" >&2; exit 2; }
vg=(valgrind --tool=memcheck --error-exitcode=99 --track-origins=yes --leak-check=full
    --errors-for-leak-kinds=definite --quiet)

k1_cases=("23x31 2" "12x17 0" "31x8 3" "9x9 4" "5x40 2" "40x5 2" "64x64 5" "256x256 2" "1999x301 8")
k2_cases=("23x31" "5x17" "3x3" "50x3" "3x50" "256x256" "301x1999")
if [ "$quick" = "--quick" ]; then
  k1_cases=("23x31 2" "9x9 4" "12x17 0")
  k2_cases=("23x31" "3x3")
elif [ -n "$quick" ]; then
  echo "usage: memcheck.sh BINARY [--quick]" >&2; exit 2
fi

fail=0
run_case() {
  if ! "${vg[@]}" "$@" > /dev/null; then
    echo "memcheck FAILED: $*" >&2
    fail=1
  fi
}
for c in "${k1_cases[@]}"; do
  read -r shape r <<< "$c"
  for v in A A+ B; do run_case "$bin" run k1 --shape "$shape" --radius "$r" --version "$v" --dump /dev/null; done
  run_case "$bin" compare k1 --shape "$shape" --radius "$r"
done
for shape in "${k2_cases[@]}"; do
  for v in A A+ B; do run_case "$bin" run k2 --shape "$shape" --version "$v" --dump /dev/null; done
  run_case "$bin" compare k2 --shape "$shape"
done
# Special values and the B ring at its largest relative size (k = H).
for v in A A+ B; do
  run_case "$bin" run k1 --shape 12x17 --radius 2 --inject 3,4,nan --inject 8,10,inf --version "$v" --dump /dev/null
done
run_case "$bin" compare k2 --shape 12x17 --inject 3,4,nan --inject 8,10,inf

if [ "$fail" -ne 0 ]; then
  echo "memcheck: FAILED" >&2
  exit 1
fi
echo "memcheck: ok ($((${#k1_cases[@]} * 4 + ${#k2_cases[@]} * 4 + 4)) runs, no errors)"
