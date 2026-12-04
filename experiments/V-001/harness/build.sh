#!/usr/bin/env bash
# Build the V-001 harness with the PLAN.md section 6 flags (task V-003).
#
# Usage: build.sh [--native | --sanitize]
#   (default)   primary build:   -std=c++20 -O3 -ffp-contract=off -fno-fast-math
#   --native    secondary build: the same plus -march=native (reported only)
#   --sanitize  correctness-only build with ASan/UBSan (never timed)
#
# Environment: COMPILERS (default "clang++ g++"), BUILD_DIR (default ./build).
# Each compiler found gets BUILD_DIR/<name>[-variant]/v001_harness and a
# BUILD_INFO.txt recording the compiler version and the exact commands, which
# is the PLAN.md section 5 level 7 flag audit record. Compilers that are not
# installed are skipped and reported; the script fails if none was built.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
out_root="${BUILD_DIR:-$here/build}"
compilers="${COMPILERS:-clang++ g++}"

# PLAN.md section 6 primary flags. Warning flags do not change code generation.
plan_flags="-std=c++20 -O3 -ffp-contract=off -fno-fast-math"
warn_flags="-Wall -Wextra"
variant=""
extra=""
case "${1:-}" in
  "") ;;
  --native) variant="-native"; extra="-march=native" ;;
  --sanitize) variant="-sanitize"; extra="-g -fno-omit-frame-pointer -fsanitize=address,undefined -fno-sanitize-recover=all" ;;
  *) echo "usage: build.sh [--native | --sanitize]" >&2; exit 2 ;;
esac

built=0
for cxx in $compilers; do
  if ! command -v "$cxx" >/dev/null 2>&1; then
    echo "skip: $cxx not found" >&2
    continue
  fi
  dir="$out_root/${cxx}${variant}"
  mkdir -p "$dir"
  flags="$plan_flags $warn_flags $extra"
  # Kernels and the driver are separate translation units, so the timed call
  # cannot be inlined into the timing loop. Version B (V-004) must be added to
  # the kernel compile with these same flags.
  cmds=(
    "$cxx $flags -c $here/kernels_a.cpp -o $dir/kernels_a.o"
    "$cxx $flags -c $here/harness.cpp -o $dir/harness.o"
    "$cxx $flags $dir/kernels_a.o $dir/harness.o -o $dir/v001_harness"
  )
  {
    echo "schema: v001-build-1"
    echo "compiler: $cxx"
    "$cxx" --version | head -n 1
    echo "flags: $flags"
    echo "commands:"
    for c in "${cmds[@]}"; do echo "  $c"; done
  } > "$dir/BUILD_INFO.txt"
  for c in "${cmds[@]}"; do
    # shellcheck disable=SC2086
    $c
  done
  echo "built: $dir/v001_harness"
  built=$((built + 1))
done

if [ "$built" -eq 0 ]; then
  echo "error: no C++ compiler from '$compilers' was found" >&2
  exit 1
fi
