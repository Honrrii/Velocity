#!/usr/bin/env bash
# V-001 compiler-behaviour probes. Static inspection of generated code only:
# these are NOT benchmarks and make no performance claim. See README.md.
# Usage: experiments/probes/V-001/run_probes.sh   (from any directory)
# Requires: clang, opt (LLVM), gcc, rustc. Missing tools are reported and skipped.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
have() { command -v "$1" >/dev/null 2>&1; }
OPT="${OPT:-$(command -v opt || true)}"

echo "== toolchain"
for t in clang gcc rustc; do have "$t" && "$t" --version | head -1 || echo "$t: not found"; done
[ -n "$OPT" ] && "$OPT" --version | grep -m1 -i 'llvm version' || echo "opt: not found"
uname -m

echo
echo "== P1: is loop-fusion in clang's default -O3 pipeline?"
if have clang; then
  echo 'int main(void){return 0;}' > "$OUT/t.c"
  if clang -O3 -mllvm -print-pipeline-passes -c "$OUT/t.c" -o /dev/null 2>&1 \
      | grep -qiE 'loop-fusion|loopfuse'; then
    echo "loop-fusion: PRESENT in default O3 pipeline"
  else
    echo "loop-fusion: ABSENT from default O3 pipeline"
  fi
fi

echo
echo "== P2: two producer/consumer loops (two_loops.c) after clang -O3 / explicit loop-fusion"
if have clang && [ -n "$OPT" ]; then
  clang -O1 -Xclang -disable-llvm-passes -S -emit-llvm "$HERE/two_loops.c" -o "$OUT/two.ll"
  "$OPT" -passes='default<O3>' "$OUT/two.ll" -S -o "$OUT/two_o3.ll"
  echo "O3 vectorized loop bodies: $(grep -cE '^vector\.body[0-9]*:' "$OUT/two_o3.ll") (2 = not fused)"
  P='function(sroa,instcombine,simplifycfg,loop-mssa(loop-rotate),loop-simplify,lcssa,loop-fusion,simplifycfg)'
  "$OPT" -passes="$P" "$OUT/two.ll" -S -o "$OUT/two_fused.ll"
  echo "explicit loop-fusion pipeline, loop latches: $(grep -cE 'br i1 .*!llvm\.loop' "$OUT/two_fused.ll") (2 = not fused)"
fi

echo
echo "== P3: function-local temporary buffer (local_temporary.c / .rs) - is the allocation kept?"
for cc in "clang -O3" "gcc -O3"; do
  set -- $cc
  if have "$1"; then
    $cc -S "$HERE/local_temporary.c" -o "$OUT/lt.s"
    echo "$cc: malloc call sites=$(grep -cE '(call|jmp).*malloc' "$OUT/lt.s")"
  fi
done
if have rustc; then
  rustc --crate-type=lib -C opt-level=3 --emit=asm -o "$OUT/lt_rs.s" "$HERE/local_temporary.rs"
  awk '/^g:/{f="g"} /^g_fused:/{f="g_fused"} /__rust_alloc[^_]/{n[f]++} END{printf "rustc -C opt-level=3: __rust_alloc call sites: g=%d g_fused=%d\n", n["g"]+0, n["g_fused"]+0}' "$OUT/lt_rs.s"
fi

echo
echo "== P4: does rustc mark &mut [T] / &[T] parameters noalias? (noalias.rs)"
if have rustc; then
  rustc --crate-type=lib -C opt-level=3 --emit=llvm-ir -o "$OUT/na.ll" "$HERE/noalias.rs"
  grep -E '^define' "$OUT/na.ll" | grep -oE 'ptr noalias[^%]*%[a-z.0-9]+' || echo "no noalias parameters found"
fi
