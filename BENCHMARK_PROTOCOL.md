# Benchmark protocol — draft v0.1

No measurements have been performed in this repository. Never represent example values as results.

For each workload: specify dataset generation/seed, shape, element dtype, computation, numeric tolerance and overflow/NaN policies, ownership semantics, and output correctness checks. Compare implementations that compute the same output with equivalent numerical semantics.

Record CPU model/architecture, operating system, compiler and version, optimization flags, CPU power/performance settings where known, number of threads, allocation/library dependencies, and build commands. Include a baseline hand-optimized C++/Rust variant and relevant domain-specific systems where feasible.

Warm up consistently. Repeat enough runs to report distribution (at least median and variability), separate compilation from execution time, report peak memory and allocation count where measurable, and keep raw measurements/scripts. Do not optimize based on a single noisy run. Distinguish program-generated loop fusion from results attributable to existing backend optimizations.

Never claim blanket superiority. Document slowdown cases and methodology weaknesses. Energy metrics are optional and require explicit measurement instruments/methods.
