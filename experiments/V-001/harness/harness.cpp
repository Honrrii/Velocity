// Experiment V-001 harness CLI (task V-003). See README.md in this directory.
//
//   v001_harness gen  SEED H W N
//   v001_harness run  k1|k2 --shape HxW [--seed S] [--radius R] [--fill splitmix|ones]
//                     [--inject Y,X,nan|inf]... [--dump FILE] [--samples FILE] [--version A]
//   v001_harness time k1|k2 --shape HxW [--seed S] [--radius R] --csv FILE
//                     [--launch L] [--warmup N] [--calls N] [--versions A]
//   v001_harness info                build variant and identity (from build.sh)
//   v001_harness selftest            helper and checked-arithmetic self-checks
//
// Exit codes: 0 ok, 1 selftest failure, 2 usage error (including invalid or
// overflowing dimensions, and timing from a build that may not time), 3 a
// temporary-byte check failed (peak differs from the PLAN.md formula, or live
// temporary bytes remain after the call): the run is invalid, 4 I/O error.
#include "v001.hpp"

#include <sys/resource.h>

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <optional>
#include <string>
#include <vector>

// Defined in build_info.cpp, which build.sh generates per build directory and
// compiles with the same flags as the other translation units.
namespace v001 {
extern const char* const kBuildVariant;  // "primary", "native" or "sanitize"
extern const char* const kBuildId;       // 16 hex digits; see build.sh
}  // namespace v001

// Defence in depth for owner review item 1: an instrumented binary never
// produces timing rows, whatever its build_info says.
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

namespace {

using v001::bits_of;

constexpr const char* kDumpSchema = "v001-dump-1";
constexpr const char* kSampleSchema = "v001-samples-1";
constexpr const char* kRawSchema = "v001-raw-2";
// One literal on purpose: tests/test_v003_harness.py checks that README.md shows this exact header.
// clang-format off
constexpr const char* kRawHeader = "schema,kernel,version,H,W,radius,seed,input,compiler,build_variant,build_id,launch,phase,call,seconds,minflt,peak_temp_bytes,expected_peak_temp_bytes,live_temp_bytes_after,valid,invalid_reason";
// clang-format on
constexpr const char* kTimingInput = "splitmix64";  // the only input `time` accepts (review item 5)
constexpr std::uint64_t kSampleSeed = 0xC0FFEE;  // PLAN.md section 5, level 4
constexpr int kK1Samples = 1000;
constexpr int kK2SampleRows = 64;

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
    std::string versions = "A";
    std::uint64_t launch = 0, warmup = 3, calls = 21;
};

struct Geometry {
    std::size_t out_h, out_w, out_count, expected_peak;
};

// Output shape and expected peak temporary bytes, with every size checked:
// nullopt if the dimensions are invalid for the kernel or any of the input,
// output or temporary byte counts overflows or exceeds PTRDIFF_MAX.
std::optional<Geometry> geometry(const Options& o, char version) {
    const auto in_count = v001::checked_mul(o.h, o.w);
    if (!in_count || !v001::float_bytes(*in_count)) return std::nullopt;
    if (o.kernel == "k1") {
        const auto peak = v001::k1_peak_temp_bytes(version, o.h, o.w, o.radius);
        if (!peak) return std::nullopt;
        const std::size_t k = 2 * static_cast<std::size_t>(o.radius) + 1;  // <= min(h, w), checked above
        const std::size_t oh = o.h - k + 1, ow = o.w - k + 1;
        const auto out_count = v001::checked_mul(oh, ow);  // <= h*w, so cannot overflow; checked anyway
        if (!out_count || !v001::float_bytes(*out_count)) return std::nullopt;
        return Geometry{oh, ow, *out_count, *peak};
    }
    const auto peak = v001::k2_peak_temp_bytes(version, o.h, o.w);
    if (!peak) return std::nullopt;
    return Geometry{o.h - 2, 1, o.h - 2, *peak};
}

Geometry checked_geometry(const Options& o, char version) {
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
        else if (a == "--version" || a == "--versions") o.versions = val();
        else if (a == "--launch") o.launch = parse_u64(val(), "launch");
        else if (a == "--warmup") o.warmup = parse_u64(val(), "warmup");
        else if (a == "--calls") o.calls = parse_u64(val(), "calls");
        else usage("unknown option " + a);
    }
    if (o.h == 0 || o.w == 0) usage("--shape HxW with H, W > 0 is required");
    if (o.kernel == "k1") {
        const std::size_t k = 2 * static_cast<std::size_t>(o.radius) + 1;  // radius <= 2^28: no overflow
        if (k > o.h || k > o.w) usage("window larger than image");
    } else if (o.h < 3 || o.w < 3) {
        usage("k2 needs at least a 3x3 image");
    }
    for (char c : o.versions)
        if (c != 'A') {
            usage(std::string("version ") + c + " is not implemented (task V-004)");
        }
    if (o.versions.empty()) usage("no versions given");
    for (char c : o.versions) checked_geometry(o, c);  // rejects overflow before any allocation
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
void call_kernel(const Options& o, char version, const std::vector<float>& in, std::vector<float>& out,
                 float* total) {
    (void)version;  // only 'A' exists until V-004
    if (o.kernel == "k1") v001::k1_a(in.data(), o.h, o.w, o.radius, out.data());
    else *total = v001::k2_a(in.data(), o.h, o.w, out.data());
}

std::FILE* open_out(const std::string& path, const char* mode) {
    std::FILE* f = std::fopen(path.c_str(), mode);
    if (!f) {
        std::fprintf(stderr, "v001_harness: cannot open %s\n", path.c_str());
        std::exit(4);
    }
    return f;
}

void write_header(std::FILE* f, const char* schema, const Options& o, char version) {
    std::fprintf(f, "# %s kernel=%s version=%c H=%zu W=%zu radius=%d seed=%" PRIu64 " fill=%s injects=%zu compiler=%s\n",
                 schema, o.kernel.c_str(), version, o.h, o.w, o.kernel == "k1" ? o.radius : -1, o.seed,
                 o.fill.c_str(), o.injects.size(), compiler_id().c_str());
}

void write_dump(const Options& o, char version, const Geometry& g, const std::vector<float>& out, float total) {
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

void write_samples(const Options& o, char version, const Geometry& g, const std::vector<float>& out) {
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

// Validity of one kernel call, read before the counters are reset (review
// item 2): the peak must equal the PLAN.md formula and no temporary may
// still be live after the call returns.
struct CallCheck {
    std::size_t peak, live, allocations;
    bool valid;
    std::string reason;  // "" if valid, else "peak_mismatch", "temp_leak" or both joined by ';'
};

CallCheck check_call(std::size_t expected_peak) {
    const v001::TempStats s = v001::temp_stats();
    CallCheck c{s.peak, s.current, s.allocations, true, ""};
    if (s.peak != expected_peak) {
        c.valid = false;
        c.reason = "peak_mismatch";
    }
    if (s.current != 0) {
        c.valid = false;
        c.reason += c.reason.empty() ? "temp_leak" : ";temp_leak";
    }
    return c;
}

int cmd_run(const Options& o) {
    if (o.versions.size() != 1) usage("run takes exactly one version");
    const char version = o.versions[0];
    const Geometry g = checked_geometry(o, version);
    const std::vector<float> in = make_input(o);
    std::vector<float> out(g.out_count);
    assert_disjoint(in.data(), in.size() * sizeof(float), out.data(), out.size() * sizeof(float));
    float total = 0.0f;

    v001::reset_temp_stats();
    call_kernel(o, version, in, out, &total);
    const CallCheck c = check_call(g.expected_peak);

    if (!o.dump.empty()) write_dump(o, version, g, out, total);
    if (!o.samples.empty()) write_samples(o, version, g, out);
    std::printf("kernel=%s version=%c H=%zu W=%zu radius=%d peak_temp_bytes=%zu expected_peak_temp_bytes=%zu "
                "temp_allocations=%zu leaked_temp_bytes=%zu compiler=\"%s\" build_variant=%s build_id=%s "
                "status=%s\n",
                o.kernel.c_str(), version, o.h, o.w, o.kernel == "k1" ? o.radius : -1, c.peak, g.expected_peak,
                c.allocations, c.live, compiler_id().c_str(), v001::kBuildVariant, v001::kBuildId,
                c.valid ? "ok" : c.reason.c_str());
    return c.valid ? 0 : 3;
}

long minor_faults() {
    rusage u{};
    getrusage(RUSAGE_SELF, &u);
    return u.ru_minflt;
}

// Timed calls for the raw-results CSV (schema v001-raw-2, README.md). With two
// versions the order is ABBA-interleaved (PLAN.md section 6); with one version
// (all that exists before V-004) calls simply repeat. Every row records the
// build variant and identity (review item 1) and whether the call passed the
// temporary-byte checks (review item 2). Nothing here interprets the numbers.
int cmd_time(const Options& o) {
    // Review item 1: instrumented builds never produce timing evidence.
    const std::string variant = v001::kBuildVariant;
    if (V001_SANITIZED || (variant != "primary" && variant != "native"))
        usage("time refuses build variant '" + variant + "'" + (V001_SANITIZED ? " (sanitizer build)" : "") +
              ": only primary and native builds may produce timing rows");
    // Review item 5: formal timing uses only the PLAN.md section 2 input.
    if (o.fill != "splitmix") usage("time accepts only --fill splitmix (the PLAN.md section 2 input)");
    if (!o.injects.empty()) usage("time does not accept --inject (special values are a correctness check only)");
    if (o.csv.empty()) usage("time needs --csv FILE");
    if (o.calls == 0) usage("--calls must be > 0");

    std::vector<Geometry> geo;
    for (char c : o.versions) geo.push_back(checked_geometry(o, c));
    const std::vector<float> in = make_input(o);
    std::vector<std::vector<float>> outs(o.versions.size(), std::vector<float>(geo[0].out_count));
    for (const auto& out : outs)
        assert_disjoint(in.data(), in.size() * sizeof(float), out.data(), out.size() * sizeof(float));

    // Append to an existing file only if it has exactly this schema's header.
    bool need_header = true;
    if (std::FILE* probe = std::fopen(o.csv.c_str(), "r")) {
        std::string first;
        for (int ch; (ch = std::fgetc(probe)) != EOF && ch != '\n';) first.push_back(static_cast<char>(ch));
        std::fclose(probe);
        need_header = first.empty();
        if (!need_header && first != kRawHeader) usage("existing CSV " + o.csv + " has a different header");
    }
    std::FILE* f = open_out(o.csv, "a");
    if (need_header) std::fprintf(f, "%s\n", kRawHeader);

    std::vector<std::size_t> order;  // indices into o.versions
    const std::size_t nv = o.versions.size();
    for (std::size_t i = 0; i < o.warmup + o.calls; ++i)
        for (std::size_t j = 0; j < nv; ++j) order.push_back(i % 2 == 0 ? j : nv - 1 - j);

    std::vector<std::uint64_t> seen(nv, 0);
    std::size_t invalid = 0;
    volatile float sink = 0.0f;
    for (std::size_t vi : order) {
        const char version = o.versions[vi];
        const std::uint64_t n = seen[vi]++;
        const bool warm = n < o.warmup;
        float total = 0.0f;
        v001::reset_temp_stats();
        const long f0 = minor_faults();
        const auto t0 = std::chrono::steady_clock::now();
        call_kernel(o, version, in, outs[vi], &total);
        const auto t1 = std::chrono::steady_clock::now();
        const long f1 = minor_faults();
        sink = sink + total;
        const CallCheck c = check_call(geo[vi].expected_peak);  // before the next reset
        if (!c.valid) ++invalid;
        std::fprintf(f,
                     "%s,%s,%c,%zu,%zu,%d,%" PRIu64 ",%s,%s,%s,%s,%" PRIu64 ",%s,%" PRIu64
                     ",%.9e,%ld,%zu,%zu,%zu,%d,%s\n",
                     kRawSchema, o.kernel.c_str(), version, o.h, o.w, o.kernel == "k1" ? o.radius : -1, o.seed,
                     kTimingInput, compiler_id().c_str(), v001::kBuildVariant, v001::kBuildId, o.launch,
                     warm ? "warmup" : "timed", warm ? n : n - o.warmup,
                     std::chrono::duration<double>(t1 - t0).count(), f1 - f0, c.peak, geo[vi].expected_peak, c.live,
                     c.valid ? 1 : 0, c.reason.c_str());
    }
    if (std::fclose(f) != 0) return 4;
    if (invalid != 0) {
        std::fprintf(stderr, "v001_harness: %zu call(s) failed the temporary-byte checks (valid=0 rows); run invalid\n",
                     invalid);
        return 3;
    }
    return 0;
}

int cmd_info() {
    std::printf("build_variant=%s build_id=%s compiler=\"%s\" sanitized=%d\n", v001::kBuildVariant, v001::kBuildId,
                compiler_id().c_str(), V001_SANITIZED);
    return 0;
}

// Self-checks of code that the CLI cannot reach directly. (a) The K1 vertical
// helper gives bit-identical rows whether the horizontal sums are laid out as
// a full image (slots = H, first_slot = y) or as a ring of k rows (slots = k,
// first_slot = y % k), so the wrap logic of review item 6 is exercised before
// version B exists. (b) Checked arithmetic rejects overflow at the edges.
int cmd_selftest() {
    int failures = 0;
    auto expect = [&](bool ok, const std::string& what) {
        if (!ok) {
            ++failures;
            std::printf("FAIL %s\n", what.c_str());
        }
    };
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
    std::printf("selftest: %s (%d failure%s)\n", failures ? "FAILED" : "ok", failures, failures == 1 ? "" : "s");
    return failures ? 1 : 0;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) usage("command must be gen, run, time, info or selftest");
    const std::string cmd = argv[1];
    if (cmd == "gen") return cmd_gen(argc, argv);
    if (cmd == "run") return cmd_run(parse(argc, argv, 2));
    if (cmd == "time") return cmd_time(parse(argc, argv, 2));
    if (cmd == "info" && argc == 2) return cmd_info();
    if (cmd == "selftest" && argc == 2) return cmd_selftest();
    usage("command must be gen, run, time, info or selftest");
}
