// Experiment V-001 harness CLI (tasks V-003, V-004). See README.md in this directory.
//
//   v001_harness gen      SEED H W N
//   v001_harness run      k1|k2 --shape HxW [--seed S] [--radius R] [--fill splitmix|ones]
//                         [--inject Y,X,nan|inf]... [--dump FILE] [--samples FILE]
//                         [--version A|A+|B] [--poison]
//   v001_harness compare  k1|k2 --shape HxW [--seed S] [--radius R] [--fill ...] [--inject ...]
//                         [--versions A,A+,B] [--poison]
//   v001_harness time     k1|k2 --shape HxW [--seed S] [--radius R] --csv FILE
//                         [--launch L] [--warmup N] [--calls N] [--versions A,A+,B]
//   v001_harness info     build variant and identity (from build.sh)
//   v001_harness selftest helper, ring-schedule, schedule and checked-arithmetic self-checks
//
// build.sh links two binaries from the same objects: v001_harness (ordinary
// allocation; the only binary that may time) and v001_check (adds
// poison_alloc.cpp for --poison; correctness only, refuses `time`).
//
// Versions (ADR-0003, Proposed): A = idiomatic staged, A+ = staged without
// zero-fill, B = rolling buffers. Exit codes: 0 ok, 1 selftest failure, 2 usage
// error (including invalid or overflowing dimensions, and timing from a build
// or with options that may not time), 3 a validity check failed (temporary
// peak, live bytes or allocation count differ from the formula, or outputs of
// different versions differ): the run is invalid, 4 I/O error.
#include "v001.hpp"

#include <sys/resource.h>

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <new>
#include <optional>
#include <string>
#include <vector>

// Defined in build_info.cpp, which build.sh generates per build directory and
// compiles with the same flags as the other translation units.
namespace v001 {
extern const char* const kBuildVariant;  // "primary", "native" or "sanitize"
extern const char* const kBuildId;       // 16 hex digits; see build.sh
}  // namespace v001

// Defence in depth for owner review item 1 (PR #3): an instrumented binary
// never produces timing rows, whatever its build_info says.
#if defined(__SANITIZE_ADDRESS__) || defined(__SANITIZE_THREAD__)
#define V001_SANITIZED 1
#elif defined(__has_feature)
#if __has_feature(address_sanitizer) || __has_feature(thread_sanitizer) || \
    __has_feature(memory_sanitizer) || __has_feature(undefined_behavior_sanitizer)
#define V001_SANITIZED 1
#endif
#endif
#ifndef V001_SANITIZED
#define V001_SANITIZED 0
#endif

// ---------------------------------------------------------------- poisoned allocation (ADR-0003 section 3.3)
//
// Implemented in poison_alloc.cpp (linked into v001_check only) or
// poison_none.cpp (v001_harness). The timing binary therefore uses the C++
// library's ordinary allocation functions (owner review of PR #4, item 4).
namespace v001 {
bool poison_supported();
void set_poison(bool on);
}  // namespace v001

namespace {

using v001::bits_of;

constexpr const char* kDumpSchema = "v001-dump-1";
constexpr const char* kSampleSchema = "v001-samples-1";
constexpr const char* kRawSchema = "v001-raw-3";  // unchanged columns; uncounted rows write "na" (README)
// One literal on purpose: the tests check that README.md shows this exact header.
// clang-format off
constexpr const char* kRawHeader = "schema,kernel,version,H,W,radius,seed,input,compiler,build_variant,build_id,launch,phase,call,block,position,seconds,minflt,peak_temp_bytes,expected_peak_temp_bytes,live_temp_bytes_after,temp_allocations,expected_temp_allocations,valid,invalid_reason";
// clang-format on
constexpr const char* kTimingInput = "splitmix64";  // the only input `time` accepts (PR #3 review item 5)
constexpr std::uint64_t kSampleSeed = 0xC0FFEE;     // PLAN.md section 5, level 4
constexpr int kK1Samples = 1000;
constexpr int kK2SampleRows = 64;

// ---------------------------------------------------------------- versions

struct VersionInfo {
    const char* name;
    char plan;  // memory plan for the peak formulas: 'A' (full images) or 'B' (rolling buffers)
};
constexpr VersionInfo kVersions[] = {{"A", 'A'}, {"A+", 'A'}, {"B", 'B'}};
constexpr int kNumVersions = 3;

[[noreturn]] void usage(const std::string& msg) {
    std::fprintf(stderr, "v001_harness: %s\n", msg.c_str());
    std::exit(2);
}

std::string compiler_id() {
#if defined(__clang__)
    return "clang " + std::to_string(__clang_major__) + "." + std::to_string(__clang_minor__) + "." +
           std::to_string(__clang_patchlevel__);
#elif defined(__GNUC__)
    return "gcc " + std::to_string(__GNUC__) + "." + std::to_string(__GNUC_MINOR__) + "." +
           std::to_string(__GNUC_PATCHLEVEL__);
#else
    return "unknown";
#endif
}

std::uint64_t parse_u64(const std::string& s, const char* what) {
    if (s.empty()) usage(std::string("empty ") + what);
    char* end = nullptr;
    errno = 0;
    const bool hex = s.size() > 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X');
    const unsigned long long v = std::strtoull(s.c_str() + (hex ? 2 : 0), &end, hex ? 16 : 10);
    if (errno != 0 || *end != '\0' || s[0] == '-') usage(std::string("bad ") + what + ": " + s);
    return v;
}

// "A,A+,B" -> version indices; unknown or repeated names are usage errors.
std::vector<int> parse_versions(const std::string& list) {
    std::vector<int> out;
    std::size_t start = 0;
    while (start <= list.size()) {
        const std::size_t comma = list.find(',', start);
        const std::string name = list.substr(start, comma == std::string::npos ? std::string::npos : comma - start);
        int idx = -1;
        for (int i = 0; i < kNumVersions; ++i)
            if (name == kVersions[i].name) idx = i;
        if (idx < 0) usage("unknown version '" + name + "' (expected A, A+ or B)");
        if (std::find(out.begin(), out.end(), idx) != out.end()) usage("version " + name + " given twice");
        out.push_back(idx);
        if (comma == std::string::npos) break;
        start = comma + 1;
    }
    return out;
}

std::string version_list(const std::vector<int>& v) {
    std::string s;
    for (int i : v) s += (s.empty() ? "" : ",") + std::string(kVersions[i].name);
    return s;
}

struct Inject {
    std::size_t y, x;
    float value;
};

struct Options {
    std::string kernel;
    std::uint64_t seed = 1;
    std::size_t h = 0, w = 0;
    int radius = 2;
    std::string fill = "splitmix";
    std::vector<Inject> injects;
    std::string dump, samples, csv;
    std::vector<int> versions{0};  // default: A
    bool versions_given = false;
    bool poison = false;
    std::uint64_t launch = 0, warmup = 3;
    std::uint64_t calls = 0;  // 0: protocol default (21 for one or two versions, 24 for three; ADR-0003 section 5)
};

struct Geometry {
    std::size_t out_h, out_w, out_count, expected_peak, expected_allocations;
};

// Output shape, expected peak temporary bytes and allocation count, with every
// size checked: nullopt if the dimensions are invalid for the kernel or any of
// the input, output or temporary byte counts overflows or exceeds PTRDIFF_MAX.
std::optional<Geometry> geometry(const Options& o, int version) {
    const char plan = kVersions[version].plan;
    const bool k1 = o.kernel == "k1";
    const auto in_count = v001::checked_mul(o.h, o.w);
    if (!in_count || !v001::float_bytes(*in_count)) return std::nullopt;
    if (k1) {
        const auto peak = v001::k1_peak_temp_bytes(plan, o.h, o.w, o.radius);
        if (!peak) return std::nullopt;
        const std::size_t k = 2 * static_cast<std::size_t>(o.radius) + 1;  // <= min(h, w), checked above
        const std::size_t oh = o.h - k + 1, ow = o.w - k + 1;
        const auto out_count = v001::checked_mul(oh, ow);  // <= h*w, so cannot overflow; checked anyway
        if (!out_count || !v001::float_bytes(*out_count)) return std::nullopt;
        return Geometry{oh, ow, *out_count, *peak, v001::expected_temp_allocations(true, plan)};
    }
    const auto peak = v001::k2_peak_temp_bytes(plan, o.h, o.w);
    if (!peak) return std::nullopt;
    return Geometry{o.h - 2, 1, o.h - 2, *peak, v001::expected_temp_allocations(false, plan)};
}

Geometry checked_geometry(const Options& o, int version) {
    const auto g = geometry(o, version);
    if (!g) usage("image dimensions overflow the addressable size");
    return *g;
}

Options parse(int argc, char** argv, int first) {
    Options o;
    if (first >= argc) usage("missing kernel (k1 or k2)");
    o.kernel = argv[first];
    if (o.kernel != "k1" && o.kernel != "k2") usage("kernel must be k1 or k2");
    for (int i = first + 1; i < argc; ++i) {
        const std::string a = argv[i];
        auto val = [&]() -> std::string {
            if (i + 1 >= argc) usage("missing value for " + a);
            return argv[++i];
        };
        if (a == "--seed") o.seed = parse_u64(val(), "seed");
        else if (a == "--shape") {
            const std::string s = val();
            const auto p = s.find('x');
            if (p == std::string::npos) usage("shape must be HxW");
            o.h = parse_u64(s.substr(0, p), "height");
            o.w = parse_u64(s.substr(p + 1), "width");
        } else if (a == "--radius") {
            const std::uint64_t r = parse_u64(val(), "radius");
            if (r > 1u << 28) usage("radius too large");
            o.radius = static_cast<int>(r);
        } else if (a == "--fill") {
            o.fill = val();
            if (o.fill != "splitmix" && o.fill != "ones") usage("fill must be splitmix or ones");
        } else if (a == "--inject") {
            const std::string s = val();
            const auto p1 = s.find(','), p2 = s.rfind(',');
            if (p1 == std::string::npos || p1 == p2) usage("inject must be Y,X,nan|inf");
            const std::string kind = s.substr(p2 + 1);
            float v;
            if (kind == "nan") v = std::numeric_limits<float>::quiet_NaN();
            else if (kind == "inf") v = std::numeric_limits<float>::infinity();
            else usage("inject value must be nan or inf");
            o.injects.push_back({parse_u64(s.substr(0, p1), "inject y"),
                                 parse_u64(s.substr(p1 + 1, p2 - p1 - 1), "inject x"), v});
        } else if (a == "--dump") o.dump = val();
        else if (a == "--samples") o.samples = val();
        else if (a == "--csv") o.csv = val();
        else if (a == "--version" || a == "--versions") {
            o.versions = parse_versions(val());
            o.versions_given = true;
        } else if (a == "--poison") {
            if (!v001::poison_supported())
                usage("--poison is only available in the correctness binary v001_check (ADR-0003 section 3.3)");
            o.poison = true;
        }
        else if (a == "--launch") o.launch = parse_u64(val(), "launch");
        else if (a == "--warmup") o.warmup = parse_u64(val(), "warmup");
        else if (a == "--calls") {
            o.calls = parse_u64(val(), "calls");
            if (o.calls == 0) usage("--calls must be > 0");
        } else usage("unknown option " + a);
    }
    if (o.h == 0 || o.w == 0) usage("--shape HxW with H, W > 0 is required");
    if (o.kernel == "k1") {
        const std::size_t k = 2 * static_cast<std::size_t>(o.radius) + 1;  // radius <= 2^28: no overflow
        if (k > o.h || k > o.w) usage("window larger than image");
    } else if (o.h < 3 || o.w < 3) {
        usage("k2 needs at least a 3x3 image");
    }
    for (int v : o.versions) checked_geometry(o, v);  // rejects overflow before any allocation
    for (const Inject& j : o.injects)
        if (j.y >= o.h || j.x >= o.w) usage("inject position outside the image");
    return o;
}

std::vector<float> make_input(const Options& o) {
    std::vector<float> in(o.h * o.w);
    if (o.fill == "ones") {
        for (float& v : in) v = 1.0f;
    } else {
        v001::SplitMix64 g(o.seed);
        for (float& v : in) v = v001::unit_value(g.next());
    }
    for (const Inject& j : o.injects) in[j.y * o.w + j.x] = j.value;
    return in;
}

void assert_disjoint(const void* a, std::size_t na, const void* b, std::size_t nb) {
    const auto pa = reinterpret_cast<std::uintptr_t>(a), pb = reinterpret_cast<std::uintptr_t>(b);
    if (!(pa + na <= pb || pb + nb <= pa)) {
        std::fprintf(stderr, "v001_harness: input and output overlap\n");
        std::abort();
    }
}

// One kernel call. For k2, out holds the row sums and *total the total.
void call_kernel(const Options& o, int version, const std::vector<float>& in, std::vector<float>& out,
                 float* total) {
    const bool k1 = o.kernel == "k1";
    switch (version) {
        case 0:
            if (k1) v001::k1_a(in.data(), o.h, o.w, o.radius, out.data());
            else *total = v001::k2_a(in.data(), o.h, o.w, out.data());
            break;
        case 1:
            if (k1) v001::k1_aplus(in.data(), o.h, o.w, o.radius, out.data());
            else *total = v001::k2_aplus(in.data(), o.h, o.w, out.data());
            break;
        default:
            if (k1) v001::k1_b(in.data(), o.h, o.w, o.radius, out.data());
            else *total = v001::k2_b(in.data(), o.h, o.w, out.data());
            break;
    }
}

// Validity of one kernel call, read before the counters are reset (PR #3
// review item 2, extended in ADR-0003): the peak must equal the PLAN.md
// formula, no temporary may still be live after the call returns, and the
// number of temporary allocations must match the version's plan.
struct CallCheck {
    std::size_t peak, live, allocations;
    bool valid;
    std::string reason;  // "" if valid, else reasons joined by ';'
};

void add_reason(CallCheck& c, const char* r) {
    c.valid = false;
    if (!c.reason.empty()) c.reason += ";";
    c.reason += r;
}

CallCheck check_call(const Geometry& g) {
    const v001::TempStats s = v001::temp_stats();
    CallCheck c{s.peak, s.current, s.allocations, true, ""};
    if (!v001::kAccounting) return c;  // uncounted build: nothing to check (supplementary evidence only)
    if (s.peak != g.expected_peak) add_reason(c, "peak_mismatch");
    if (s.current != 0) add_reason(c, "temp_leak");
    if (s.allocations != g.expected_allocations) add_reason(c, "alloc_count_mismatch");
    return c;
}

// Reset the counters, call, check. Poisoning (if requested) covers exactly
// the allocations made inside the kernel.
CallCheck checked_call(const Options& o, int version, const Geometry& g, const std::vector<float>& in,
                       std::vector<float>& out, float* total) {
    v001::reset_temp_stats();
    if (o.poison) v001::set_poison(true);
    call_kernel(o, version, in, out, total);
    if (o.poison) v001::set_poison(false);
    return check_call(g);
}

// PLAN.md equivalence rule: identical bit patterns, except any NaN equals any NaN.
bool same_value(float a, float b) {
    const bool na = std::isnan(a), nb = std::isnan(b);
    if (na || nb) return na && nb;
    return bits_of(a) == bits_of(b);
}

// Number of elements (plus the K2 total) where b differs from a.
std::size_t count_mismatches(const std::vector<float>& a, float total_a, const std::vector<float>& b, float total_b,
                             bool k2, std::size_t* first) {
    std::size_t n = 0;
    *first = std::numeric_limits<std::size_t>::max();
    for (std::size_t i = 0; i < a.size(); ++i)
        if (!same_value(a[i], b[i])) {
            if (n == 0) *first = i;
            ++n;
        }
    if (k2 && !same_value(total_a, total_b)) ++n;
    return n;
}

std::FILE* open_out(const std::string& path, const char* mode) {
    std::FILE* f = std::fopen(path.c_str(), mode);
    if (!f) {
        std::fprintf(stderr, "v001_harness: cannot open %s\n", path.c_str());
        std::exit(4);
    }
    return f;
}

void write_header(std::FILE* f, const char* schema, const Options& o, int version) {
    std::fprintf(f, "# %s kernel=%s version=%s H=%zu W=%zu radius=%d seed=%" PRIu64 " fill=%s injects=%zu compiler=%s\n",
                 schema, o.kernel.c_str(), kVersions[version].name, o.h, o.w, o.kernel == "k1" ? o.radius : -1,
                 o.seed, o.fill.c_str(), o.injects.size(), compiler_id().c_str());
}

void write_dump(const Options& o, int version, const Geometry& g, const std::vector<float>& out, float total) {
    std::FILE* f = open_out(o.dump, "w");
    write_header(f, kDumpSchema, o, version);
    if (o.kernel == "k1") {
        for (std::size_t y = 0; y < g.out_h; ++y)
            for (std::size_t x = 0; x < g.out_w; ++x)
                std::fprintf(f, "%08" PRIx32 "%c", bits_of(out[y * g.out_w + x]), x + 1 == g.out_w ? '\n' : ' ');
    } else {
        for (std::size_t y = 0; y < g.out_h; ++y) std::fprintf(f, "row %zu %08" PRIx32 "\n", y, bits_of(out[y]));
        std::fprintf(f, "total %08" PRIx32 "\n", bits_of(total));
    }
    if (std::fclose(f) != 0) std::exit(4);
}

void write_samples(const Options& o, int version, const Geometry& g, const std::vector<float>& out) {
    std::FILE* f = open_out(o.samples, "w");
    write_header(f, kSampleSchema, o, version);
    v001::SplitMix64 r(kSampleSeed);
    if (o.kernel == "k1") {
        for (int i = 0; i < kK1Samples; ++i) {
            const std::uint64_t z = r.next();
            const std::size_t y = z % g.out_h, x = (z >> 32) % g.out_w;
            std::fprintf(f, "%zu %zu %08" PRIx32 "\n", y, x, bits_of(out[y * g.out_w + x]));
        }
    } else {
        for (int i = 0; i < kK2SampleRows; ++i) {
            const std::size_t y = r.next() % g.out_h;
            std::fprintf(f, "%zu %08" PRIx32 "\n", y, bits_of(out[y]));
        }
    }
    if (std::fclose(f) != 0) std::exit(4);
}

int cmd_gen(int argc, char** argv) {
    if (argc != 6) usage("gen SEED H W N");
    const std::uint64_t seed = parse_u64(argv[2], "seed");
    const std::uint64_t h = parse_u64(argv[3], "height"), w = parse_u64(argv[4], "width");
    const std::uint64_t n = parse_u64(argv[5], "count");
    const auto hw = v001::checked_mul(h, w);
    if (h == 0 || w == 0 || !hw) usage("need H, W > 0 and H*W without overflow");
    if (n > *hw) usage("need N <= H*W");
    v001::SplitMix64 g(seed);  // row-major fill: value i is the i-th output
    for (std::uint64_t i = 0; i < n; ++i)
        std::printf("%08" PRIx32 "%c", bits_of(v001::unit_value(g.next())), i + 1 == n ? '\n' : ' ');
    return 0;
}

void print_call(const Options& o, int version, const Geometry& g, const CallCheck& c, const char* prefix) {
    std::printf("%skernel=%s version=%s H=%zu W=%zu radius=%d peak_temp_bytes=%zu expected_peak_temp_bytes=%zu "
                "temp_allocations=%zu expected_temp_allocations=%zu leaked_temp_bytes=%zu poison=%d accounting=%s "
                "compiler=\"%s\" build_variant=%s build_id=%s status=%s\n",
                prefix, o.kernel.c_str(), kVersions[version].name, o.h, o.w, o.kernel == "k1" ? o.radius : -1, c.peak,
                g.expected_peak, c.allocations, g.expected_allocations, c.live, o.poison ? 1 : 0,
                v001::kAccounting ? "on" : "off", compiler_id().c_str(), v001::kBuildVariant, v001::kBuildId,
                c.valid ? "ok" : c.reason.c_str());
}

int cmd_run(const Options& o) {
    if (o.versions.size() != 1) usage("run takes exactly one version");
    const int version = o.versions[0];
    const Geometry g = checked_geometry(o, version);
    const std::vector<float> in = make_input(o);
    std::vector<float> out(g.out_count);
    assert_disjoint(in.data(), in.size() * sizeof(float), out.data(), out.size() * sizeof(float));
    float total = 0.0f;
    const CallCheck c = checked_call(o, version, g, in, out, &total);
    if (!o.dump.empty()) write_dump(o, version, g, out, total);
    if (!o.samples.empty()) write_samples(o, version, g, out);
    print_call(o, version, g, c, "");
    return c.valid ? 0 : 3;
}

// Level 3 of PLAN.md section 5, extended to A, A+ and B (ADR-0003 section 4):
// run every version on the same input, check each call, and compare every
// output element (and the K2 total) with the first version's.
int cmd_compare(const Options& o) {
    const std::vector<int> versions = o.versions_given ? o.versions : std::vector<int>{0, 1, 2};
    if (versions.size() < 2) usage("compare needs at least two versions");
    const std::vector<float> in = make_input(o);
    std::vector<std::vector<float>> outs;
    std::vector<float> totals;
    bool ok = true;
    std::size_t invalid = 0, mismatches = 0;
    for (int v : versions) {
        const Geometry g = checked_geometry(o, v);
        outs.emplace_back(g.out_count);
        totals.push_back(0.0f);
        assert_disjoint(in.data(), in.size() * sizeof(float), outs.back().data(), outs.back().size() * sizeof(float));
        const CallCheck c = checked_call(o, v, g, in, outs.back(), &totals.back());
        print_call(o, v, g, c, "call ");
        if (!c.valid) {
            ++invalid;
            ok = false;
        }
    }
    for (std::size_t i = 1; i < versions.size(); ++i) {
        std::size_t first = 0;
        const std::size_t m = count_mismatches(outs[0], totals[0], outs[i], totals[i], o.kernel == "k2", &first);
        if (m != 0) {
            ok = false;
            mismatches += m;
            std::printf("mismatch %s vs %s: %zu element(s), first at flat index %zu\n", kVersions[versions[0]].name,
                        kVersions[versions[i]].name, m, first);
        }
    }
    std::printf("compare kernel=%s H=%zu W=%zu radius=%d versions=%s compared_elements=%zu mismatches=%zu "
                "invalid_calls=%zu poison=%d status=%s\n",
                o.kernel.c_str(), o.h, o.w, o.kernel == "k1" ? o.radius : -1, version_list(versions).c_str(),
                outs[0].size() + (o.kernel == "k2" ? 1 : 0), mismatches, invalid, o.poison ? 1 : 0,
                ok ? "ok" : "FAILED");
    return ok ? 0 : 3;
}

long minor_faults() {
    rusage u{};
    getrusage(RUSAGE_SELF, &u);
    return u.ru_minflt;
}

// Call order (ADR-0003 section 5, revised after the owner's PR #4 review,
// item 7). Launch L's block b runs the versions in the order of sequence
// (b + L) mod (number of sequences), as positions into o.versions.
// One version: trivial. Two versions: (0,1), (1,0) = ABBA. Three versions: the
// six Williams sequences for n = 3, arranged so that the call stream is
// balanced across block boundaries too: over one cycle of 18 calls (taken
// cyclically) every ordered pair of different versions is adjacent exactly 3
// times and no version follows itself. Within blocks, every version takes
// every position twice per cycle. The launch rotation makes each of launches
// 0, 1, 2 start with a different version.
std::vector<std::vector<int>> order_sequences(std::size_t nv) {
    if (nv == 1) return {{0}};
    if (nv == 2) return {{0, 1}, {1, 0}};
    return {{0, 1, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}, {1, 0, 2}, {0, 2, 1}};
}

struct Row {
    int version;
    bool warm;
    std::uint64_t call, block, position;
    double seconds;
    long minflt;
    CallCheck check;
};

// Timed calls for the raw-results CSV (schema v001-raw-3, README.md). Every
// row records the build variant and identity and whether the call passed the
// validity checks. Before the first timed call, one untimed call of every
// version checks output equivalence; after the last call the final outputs
// are compared again. Rows are buffered and written after the last call, so
// no file I/O happens between timed calls. Nothing here interprets the numbers.
int cmd_time(const Options& o) {
    // PR #3 review item 1: instrumented builds never produce timing evidence.
    const std::string variant = v001::kBuildVariant;
    if (V001_SANITIZED || (variant != "primary" && variant != "native" && variant != "uncounted"))
        usage("time refuses build variant '" + variant + "'" + (V001_SANITIZED ? " (sanitizer build)" : "") +
              ": only primary, native and uncounted builds may produce timing rows");
    // PR #4 review item 4: timing uses the ordinary allocation functions only.
    if (v001::poison_supported())
        usage("time refuses the correctness binary v001_check (replaced allocation functions); use v001_harness");
    // PR #3 review item 5: formal timing uses only the PLAN.md section 2 input.
    if (o.fill != "splitmix") usage("time accepts only --fill splitmix (the PLAN.md section 2 input)");
    if (!o.injects.empty()) usage("time does not accept --inject (special values are a correctness check only)");
    if (o.poison) usage("time does not accept --poison (a correctness check only)");
    if (o.csv.empty()) usage("time needs --csv FILE");
    const std::size_t nv = o.versions.size();
    const auto seqs = order_sequences(nv);
    const std::uint64_t calls = o.calls != 0 ? o.calls : (nv == 3 ? 24 : 21);
    if (nv == 3 && calls % seqs.size() != 0)
        usage("three-version timing needs --calls to be a multiple of 6 (whole Williams cycles; ADR-0003 section 5)");

    std::vector<Geometry> geo;
    for (int v : o.versions) geo.push_back(checked_geometry(o, v));
    const std::vector<float> in = make_input(o);
    std::vector<std::vector<float>> outs(nv, std::vector<float>(geo[0].out_count));
    std::vector<float> totals(nv, 0.0f);
    for (const auto& out : outs)
        assert_disjoint(in.data(), in.size() * sizeof(float), out.data(), out.size() * sizeof(float));
    const bool k2 = o.kernel == "k2";

    // Append to an existing file only if it has exactly this schema's header.
    bool need_header = true;
    if (std::FILE* probe = std::fopen(o.csv.c_str(), "r")) {
        std::string first;
        for (int ch; (ch = std::fgetc(probe)) != EOF && ch != '\n';) first.push_back(static_cast<char>(ch));
        std::fclose(probe);
        need_header = first.empty();
        if (!need_header && first != kRawHeader) usage("existing CSV " + o.csv + " has a different header");
    }

    // Untimed pre-check (PR #4 review item 1): every version's call must pass
    // its validity checks and all outputs must agree; otherwise no rows are written.
    for (std::size_t i = 0; i < nv; ++i) {
        const CallCheck c = checked_call(o, o.versions[i], geo[i], in, outs[i], &totals[i]);
        if (!c.valid) {
            std::fprintf(stderr, "v001_harness: pre-check call of %s failed (%s); no rows written\n",
                         kVersions[o.versions[i]].name, c.reason.c_str());
            return 3;
        }
    }
    for (std::size_t i = 1; i < nv; ++i) {
        std::size_t first = 0;
        if (count_mismatches(outs[0], totals[0], outs[i], totals[i], k2, &first) != 0) {
            std::fprintf(stderr, "v001_harness: outputs of %s and %s differ before timing; no rows written\n",
                         kVersions[o.versions[0]].name, kVersions[o.versions[i]].name);
            return 3;
        }
    }

    std::vector<Row> rows;
    rows.reserve(nv * (o.warmup + calls));
    std::vector<std::uint64_t> seen(nv, 0);
    volatile float sink = 0.0f;
    for (std::uint64_t b = 0; b < o.warmup + calls; ++b) {
        const auto& seq = seqs[(b + o.launch) % seqs.size()];
        for (std::size_t pos = 0; pos < nv; ++pos) {
            const std::size_t vi = static_cast<std::size_t>(seq[pos]);
            const std::uint64_t n = seen[vi]++;
            const bool warm = n < o.warmup;
            v001::reset_temp_stats();
            const long f0 = minor_faults();
            const auto t0 = std::chrono::steady_clock::now();
            call_kernel(o, o.versions[vi], in, outs[vi], &totals[vi]);
            const auto t1 = std::chrono::steady_clock::now();
            const long f1 = minor_faults();
            sink = sink + totals[vi];
            rows.push_back({o.versions[vi], warm, warm ? n : n - o.warmup, b, pos,
                            std::chrono::duration<double>(t1 - t0).count(), f1 - f0, check_call(geo[vi])});
        }
    }

    // Post-check: the outputs of the last calls must still agree.
    bool outputs_agree = true;
    for (std::size_t i = 1; i < nv; ++i) {
        std::size_t first = 0;
        if (count_mismatches(outs[0], totals[0], outs[i], totals[i], k2, &first) != 0) outputs_agree = false;
    }
    std::size_t invalid = 0;
    for (Row& r : rows) {
        if (!outputs_agree) add_reason(r.check, "output_mismatch");
        if (!r.check.valid) ++invalid;
    }

    std::FILE* f = open_out(o.csv, "a");
    if (need_header) std::fprintf(f, "%s\n", kRawHeader);
    // Uncounted builds measure nothing about temporaries: write "na" there.
    auto num = [](std::size_t v) { return v001::kAccounting ? std::to_string(v) : std::string("na"); };
    for (const Row& r : rows) {
        const Geometry& g = geo[static_cast<std::size_t>(
            std::find(o.versions.begin(), o.versions.end(), r.version) - o.versions.begin())];
        std::fprintf(f,
                     "%s,%s,%s,%zu,%zu,%d,%" PRIu64 ",%s,%s,%s,%s,%" PRIu64 ",%s,%" PRIu64 ",%" PRIu64 ",%" PRIu64
                     ",%.9e,%ld,%s,%zu,%s,%s,%zu,%d,%s\n",
                     kRawSchema, o.kernel.c_str(), kVersions[r.version].name, o.h, o.w,
                     o.kernel == "k1" ? o.radius : -1, o.seed, kTimingInput, compiler_id().c_str(),
                     v001::kBuildVariant, v001::kBuildId, o.launch, r.warm ? "warmup" : "timed", r.call, r.block,
                     r.position, r.seconds, r.minflt, num(r.check.peak).c_str(), g.expected_peak,
                     num(r.check.live).c_str(), num(r.check.allocations).c_str(), g.expected_allocations,
                     r.check.valid ? 1 : 0, r.check.reason.c_str());
    }
    if (std::fclose(f) != 0) return 4;
    if (invalid != 0) {
        std::fprintf(stderr, "v001_harness: %zu call(s) failed a validity check (valid=0 rows); run invalid\n", invalid);
        return 3;
    }
    return 0;
}

int cmd_info() {
    std::printf("build_variant=%s build_id=%s compiler=\"%s\" sanitized=%d poison_supported=%d accounting=%s "
                "binary=%s versions=A,A+,B\n",
                v001::kBuildVariant, v001::kBuildId, compiler_id().c_str(), V001_SANITIZED,
                v001::poison_supported() ? 1 : 0, v001::kAccounting ? "on" : "off",
                v001::poison_supported() ? "v001_check" : "v001_harness");
    return 0;
}

// Self-checks of code that the CLI cannot reach directly.
// (a) The K1 vertical helper gives bit-identical rows with a full-image layout
//     and with a k-row ring layout (PR #3 review item 6).
// (b) Ring-schedule audit for version B: simulating RingCursor exactly as
//     kernels_b.cpp uses it, every slot read by output row y holds input row
//     y + dy, and a slot is overwritten only after the last output row that
//     reads its old contents (ADR-0003 section 4).
// (c) The fused K2 helper of version B equals the unfused row-helper chain of
//     versions A and A+ bitwise, for every remainder modulo 8.
// (d) Checked arithmetic rejects overflow at the edges.
int cmd_selftest() {
    int failures = 0;
    auto expect = [&](bool ok, const std::string& what) {
        if (!ok) {
            ++failures;
            if (failures <= 20) std::printf("FAIL %s\n", what.c_str());
        }
    };
    // (a)
    const std::size_t shapes[][2] = {{9, 9}, {12, 17}, {23, 31}, {31, 8}};
    for (const auto& sh : shapes) {
        const std::size_t h = sh[0], w = sh[1];
        std::vector<float> in(h * w);
        v001::SplitMix64 g(7);
        for (float& v : in) v = v001::unit_value(g.next());
        for (int r = 0; 2 * static_cast<std::size_t>(r) + 1 <= std::min(h, w); ++r) {
            const int k = 2 * r + 1;
            const std::size_t ku = static_cast<std::size_t>(k), w_out = w - ku + 1, h_out = h - ku + 1;
            const float norm = v001::k1_divisor(k);
            std::vector<float> full(h * w_out), ring(ku * w_out), a(w_out), b(w_out);
            for (std::size_t y = 0; y < h; ++y) v001::k1_hsum_row(in.data() + y * w, w_out, k, full.data() + y * w_out);
            for (std::size_t y = 0; y + 1 < ku; ++y)
                v001::k1_hsum_row(in.data() + y * w, w_out, k, ring.data() + (y % ku) * w_out);
            for (std::size_t y = 0; y < h_out; ++y) {
                const std::size_t newest = y + ku - 1;
                v001::k1_hsum_row(in.data() + newest * w, w_out, k, ring.data() + (newest % ku) * w_out);
                v001::k1_vsum_row(full.data(), h, y, k, w_out, norm, a.data());
                v001::k1_vsum_row(ring.data(), ku, y % ku, k, w_out, norm, b.data());
                for (std::size_t x = 0; x < w_out; ++x)
                    expect(bits_of(a[x]) == bits_of(b[x]), "k1_vsum_row ring == full, shape " + std::to_string(h) +
                                                               "x" + std::to_string(w) + " r=" + std::to_string(r) +
                                                               " y=" + std::to_string(y));
            }
        }
    }
    // (b) held[s] = input row currently in slot s (-1 if never written). Input row r is
    // read by output rows r - n + 1 .. r, so its slot may be reused only at step y > r.
    for (std::size_t n = 1; n <= 9; ++n) {
        for (std::size_t h_out = 1; h_out <= 4 * n + 3; ++h_out) {
            std::vector<long> held(n, -1);
            for (std::size_t y = 0; y + 1 < n; ++y) held[y] = static_cast<long>(y);  // prologue
            v001::RingCursor c(n);
            const std::string tag = " n=" + std::to_string(n) + " h_out=" + std::to_string(h_out);
            for (std::size_t y = 0; y < h_out; ++y) {
                const long old = held[c.newest];
                // The old row is read by output rows old - n + 1 .. old; all must be done (< y).
                expect(old < 0 || static_cast<std::size_t>(old) < y, "ring overwrite before last use" + tag);
                held[c.newest] = static_cast<long>(y + n - 1);
                for (std::size_t i = 0; i < n; ++i)
                    expect(held[c.at(i)] == static_cast<long>(y + i), "ring slot holds wrong row" + tag);
                expect(c.at(0) == c.first && c.at(n - 1) == c.newest, "ring cursor ends" + tag);
                expect(c.first == y % n, "ring first == y mod n" + tag);
                c.advance();
            }
        }
    }
    // (c)
    for (std::size_t n = 1; n <= 70; ++n) {
        std::vector<float> r0(n), r1(n), r2(n), s2(n), s3(n);
        v001::SplitMix64 g(11 + n);
        for (std::size_t x = 0; x < n; ++x) {
            r0[x] = 3.0f * v001::unit_value(g.next());
            r1[x] = 4.0f * v001::unit_value(g.next());
            r2[x] = 2.5f * v001::unit_value(g.next());
        }
        v001::k2_blur_y_row(r0.data(), r1.data(), r2.data(), n, s2.data());
        v001::k2_affine_row(s2.data(), n, s3.data());
        const float chain = v001::k2_row_sum(s3.data(), n);
        const float fused = v001::k2_fused_row_sum(r0.data(), r1.data(), r2.data(), n);
        expect(bits_of(chain) == bits_of(fused), "k2_fused_row_sum == chain, n=" + std::to_string(n));
    }
    // (d)
    constexpr std::size_t kMax = std::numeric_limits<std::size_t>::max();
    expect(!v001::checked_mul(kMax / 2 + 1, 2), "checked_mul overflow");
    expect(v001::checked_mul(kMax / 2, 2) == kMax - 1, "checked_mul max");
    expect(v001::checked_mul(0, kMax) == 0u, "checked_mul zero");
    expect(!v001::checked_add(kMax, 1), "checked_add overflow");
    expect(!v001::float_bytes(kMax / 4 + 1), "float_bytes overflow");
    expect(!v001::float_bytes(static_cast<std::size_t>(std::numeric_limits<std::ptrdiff_t>::max()) / 4 + 1),
           "float_bytes above PTRDIFF_MAX");
    expect(!v001::k1_peak_temp_bytes('A', std::size_t{1} << 62, std::size_t{1} << 62, 0), "k1 peak overflow");
    expect(!v001::k1_peak_temp_bytes('A', 4, 4, 2), "k1 window larger than image");
    expect(!v001::k1_peak_temp_bytes('C', 9, 9, 1), "k1 unknown version");
    expect(!v001::k2_peak_temp_bytes('A', kMax, 3), "k2 peak overflow (h + h - 2)");
    expect(!v001::k2_peak_temp_bytes('A', 2, 9), "k2 too small");
    expect(v001::k1_peak_temp_bytes('A', 2048, 2048, 2) == 16744448u, "k1 peak at M (PLAN.md table)");
    expect(v001::k2_peak_temp_bytes('A', 2048, 2048) == 33505296u, "k2 peak at M (PLAN.md table)");
    expect(v001::k1_peak_temp_bytes('B', 2048, 2048, 2) == 40880u, "k1 B peak at M (PLAN.md table)");
    expect(v001::k2_peak_temp_bytes('B', 2048, 2048) == 24552u, "k2 B peak at M (PLAN.md table)");
    // Williams design properties for three versions (ADR-0003 section 5).
    const auto seqs = order_sequences(3);
    int pos_count[3][3] = {}, pair_count[3][3] = {};
    for (const auto& s : seqs) {
        for (int p = 0; p < 3; ++p) ++pos_count[s[static_cast<std::size_t>(p)]][p];
        for (int p = 0; p + 1 < 3; ++p) ++pair_count[s[static_cast<std::size_t>(p)]][s[static_cast<std::size_t>(p + 1)]];
    }
    for (int a = 0; a < 3; ++a)
        for (int b = 0; b < 3; ++b) {
            expect(pos_count[a][b] == 2, "Williams: each version in each position twice");
            expect(a == b ? pair_count[a][b] == 0 : pair_count[a][b] == 2, "Williams: each ordered pair adjacent twice");
        }
    // Across block boundaries too (PR #4 review item 7): the 18-call cycle, taken
    // cyclically, has each ordered pair of different versions adjacent 3 times.
    std::vector<int> stream;
    for (const auto& s : seqs) stream.insert(stream.end(), s.begin(), s.end());
    int cyc[3][3] = {};
    for (std::size_t i = 0; i < stream.size(); ++i)
        ++cyc[stream[i]][stream[(i + 1) % stream.size()]];
    for (int a = 0; a < 3; ++a)
        for (int b = 0; b < 3; ++b)
            expect(a == b ? cyc[a][b] == 0 : cyc[a][b] == 3, "schedule: cyclic carry-over balance across blocks");
    for (int l = 0; l < 3; ++l)
        for (int m = l + 1; m < 3; ++m)
            expect(seqs[static_cast<std::size_t>(l)][0] != seqs[static_cast<std::size_t>(m)][0],
                   "schedule: launches 0-2 start with different versions");
    std::printf("selftest: %s (%d failure%s)\n", failures ? "FAILED" : "ok", failures, failures == 1 ? "" : "s");
    return failures ? 1 : 0;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) usage("command must be gen, run, compare, time, info or selftest");
    const std::string cmd = argv[1];
    if (cmd == "gen") return cmd_gen(argc, argv);
    if (cmd == "run") return cmd_run(parse(argc, argv, 2));
    if (cmd == "compare") return cmd_compare(parse(argc, argv, 2));
    if (cmd == "time") return cmd_time(parse(argc, argv, 2));
    if (cmd == "info" && argc == 2) return cmd_info();
    if (cmd == "selftest" && argc == 2) return cmd_selftest();
    usage("command must be gen, run, compare, time, info or selftest");
}
