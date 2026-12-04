// Experiment V-001 harness CLI (task V-003). See README.md in this directory.
//
//   v001_harness gen  SEED H W N
//   v001_harness run  k1|k2 --shape HxW [--seed S] [--radius R] [--fill splitmix|ones]
//                     [--inject Y,X,nan|inf]... [--dump FILE] [--samples FILE] [--version A]
//   v001_harness time k1|k2 --shape HxW [--seed S] [--radius R] --csv FILE
//                     [--launch L] [--warmup N] [--calls N] [--versions A]
//
// Exit codes: 0 ok, 2 usage error, 3 measured peak temporary bytes differ from
// the PLAN.md formula (the run is invalid), 4 I/O error.
#include "v001.hpp"

#include <sys/resource.h>

#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <limits>
#include <string>
#include <vector>

namespace {

using v001::bits_of;

constexpr const char* kDumpSchema = "v001-dump-1";
constexpr const char* kSampleSchema = "v001-samples-1";
constexpr const char* kRawSchema = "v001-raw-1";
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
        const std::size_t k = 2 * static_cast<std::size_t>(o.radius) + 1;
        if (k > o.h || k > o.w) usage("window larger than image");
    } else if (o.h < 3 || o.w < 3) {
        usage("k2 needs at least a 3x3 image");
    }
    for (char c : o.versions)
        if (c != 'A') {
            usage(std::string("version ") + c + " is not implemented (task V-004)");
        }
    if (o.versions.empty()) usage("no versions given");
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

struct Geometry {
    std::size_t out_h, out_w, out_count, expected_peak;
};

Geometry geometry(const Options& o, char version) {
    if (o.kernel == "k1") {
        const std::size_t k = 2 * static_cast<std::size_t>(o.radius) + 1;
        const std::size_t oh = o.h - k + 1, ow = o.w - k + 1;
        return {oh, ow, oh * ow, v001::k1_peak_temp_bytes(version, o.h, o.w, o.radius)};
    }
    return {o.h - 2, 1, o.h - 2, v001::k2_peak_temp_bytes(version, o.h, o.w)};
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
    if (h == 0 || w == 0 || n > h * w) usage("need H, W > 0 and N <= H*W");
    v001::SplitMix64 g(seed);  // row-major fill: value i is the i-th output
    for (std::uint64_t i = 0; i < n; ++i)
        std::printf("%08" PRIx32 "%c", bits_of(v001::unit_value(g.next())), i + 1 == n ? '\n' : ' ');
    return 0;
}

int cmd_run(const Options& o) {
    if (o.versions.size() != 1) usage("run takes exactly one version");
    const char version = o.versions[0];
    const Geometry g = geometry(o, version);
    const std::vector<float> in = make_input(o);
    std::vector<float> out(g.out_count);
    assert_disjoint(in.data(), in.size() * sizeof(float), out.data(), out.size() * sizeof(float));
    float total = 0.0f;

    v001::reset_temp_stats();
    call_kernel(o, version, in, out, &total);
    const v001::TempStats s = v001::temp_stats();

    if (!o.dump.empty()) write_dump(o, version, g, out, total);
    if (!o.samples.empty()) write_samples(o, version, g, out);
    const bool ok = s.peak == g.expected_peak && s.current == 0;
    std::printf("kernel=%s version=%c H=%zu W=%zu radius=%d peak_temp_bytes=%zu expected_peak_temp_bytes=%zu "
                "temp_allocations=%zu leaked_temp_bytes=%zu compiler=\"%s\" status=%s\n",
                o.kernel.c_str(), version, o.h, o.w, o.kernel == "k1" ? o.radius : -1, s.peak, g.expected_peak,
                s.allocations, s.current, compiler_id().c_str(), ok ? "ok" : "PEAK_MISMATCH");
    return ok ? 0 : 3;
}

long minor_faults() {
    rusage u{};
    getrusage(RUSAGE_SELF, &u);
    return u.ru_minflt;
}

// Timed calls for the raw-results CSV (schema v001-raw-1, README.md). With two
// versions the order is ABBA-interleaved (PLAN.md section 6); with one version
// (all that exists before V-004) calls simply repeat. Nothing here interprets
// the numbers.
int cmd_time(const Options& o) {
    if (o.csv.empty()) usage("time needs --csv FILE");
    if (o.calls == 0) usage("--calls must be > 0");
    const std::vector<float> in = make_input(o);
    const std::size_t out_count = geometry(o, o.versions[0]).out_count;
    std::vector<std::vector<float>> outs(o.versions.size(), std::vector<float>(out_count));
    for (const auto& out : outs)
        assert_disjoint(in.data(), in.size() * sizeof(float), out.data(), out.size() * sizeof(float));

    std::FILE* probe = std::fopen(o.csv.c_str(), "r");
    bool need_header = true;
    if (probe) {
        need_header = std::fgetc(probe) == EOF;
        std::fclose(probe);
    }
    std::FILE* f = open_out(o.csv, "a");
    if (need_header)
        std::fprintf(f, "schema,kernel,version,H,W,radius,seed,compiler,launch,phase,call,seconds,minflt,peak_temp_bytes\n");

    std::vector<std::size_t> order;  // indices into o.versions
    const std::size_t nv = o.versions.size();
    for (std::size_t i = 0; i < o.warmup + o.calls; ++i)
        for (std::size_t j = 0; j < nv; ++j) order.push_back(i % 2 == 0 ? j : nv - 1 - j);

    std::vector<std::uint64_t> seen(nv, 0);
    int status = 0;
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
        const std::size_t peak = v001::temp_stats().peak;
        if (peak != geometry(o, version).expected_peak) status = 3;
        std::fprintf(f, "%s,%s,%c,%zu,%zu,%d,%" PRIu64 ",%s,%" PRIu64 ",%s,%" PRIu64 ",%.9e,%ld,%zu\n", kRawSchema,
                     o.kernel.c_str(), version, o.h, o.w, o.kernel == "k1" ? o.radius : -1, o.seed,
                     compiler_id().c_str(), o.launch, warm ? "warmup" : "timed", warm ? n : n - o.warmup,
                     std::chrono::duration<double>(t1 - t0).count(), f1 - f0, peak);
    }
    if (std::fclose(f) != 0) return 4;
    if (status != 0) std::fprintf(stderr, "v001_harness: measured peak differs from formula; run invalid\n");
    return status;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) usage("command must be gen, run or time");
    const std::string cmd = argv[1];
    if (cmd == "gen") return cmd_gen(argc, argv);
    if (cmd == "run") return cmd_run(parse(argc, argv, 2));
    if (cmd == "time") return cmd_time(parse(argc, argv, 2));
    usage("command must be gen, run or time");
}
