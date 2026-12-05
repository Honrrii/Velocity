// Correctness-only binary (v001_check): poisoned allocation (ADR-0003 section
// 3.3, revised after the owner's PR #4 review, item 4).
//
// This translation unit replaces the global allocation functions. It is
// linked only into v001_check, never into v001_harness, which is the only
// binary allowed to time (v001_check's `time` refuses). While poisoning is on,
// which the driver does only around a kernel call in `run --poison` or
// `compare --poison`, every fresh allocation is filled with 0xFF bytes, a NaN
// pattern in binary32, so a kernel that read a temporary element before
// writing it would carry NaN into a checked output. This is a heuristic
// detector; tests/test_v004_aplus_b.py also runs Valgrind memcheck on the
// ordinary binary as an independent check.
#include <cstdlib>
#include <cstring>
#include <new>

namespace {
bool g_poison_fresh = false;
}

namespace v001 {
bool poison_supported() { return true; }
void set_poison(bool on) { g_poison_fresh = on; }
}  // namespace v001

// noinline: otherwise g++ 13 inlines the pair into callers and reports a
// false -Wmismatched-new-delete (malloc'ed in operator new, freed in delete).
[[gnu::noinline]] void* operator new(std::size_t n) {
    void* p = std::malloc(n == 0 ? 1 : n);
    if (!p) throw std::bad_alloc();
    if (g_poison_fresh) std::memset(p, 0xFF, n);
    return p;
}
[[gnu::noinline]] void operator delete(void* p) noexcept { std::free(p); }
[[gnu::noinline]] void operator delete(void* p, std::size_t) noexcept { std::free(p); }
