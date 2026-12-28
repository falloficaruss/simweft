# Measuring Simweft

Run `./lab verify` before comparing performance. The trajectory checks cover the five reference scenarios. The engine benchmarks measure update work separately from trace generation. The CLI benchmark includes process startup and output. All commands run from the repository root after `./lab bootstrap` and require Python 3.11+, Node.js 18+ and GNU time at `/usr/bin/time`. The scaling experiments also use `prlimit` from util-linux.

```sh
./lab bench
./lab bench-experiment
./lab profile
./lab scale --sizes 1000 10000
./lab compare-bench
```

The default reports are `.work/measurements.json`, `.work/experiment-benchmark.json`, `.work/profile.json`, `.work/scale.json` and `.work/compare-bench.json`. The last four commands accept `--output PATH`. Keep each report with its compiler versions, processor, binary digests, configuration, checksums and individual samples.

## Reading the results

Each sample runs a fresh native release process. The driver rotates which variant runs first and discards one warm-up process per case and variant. It checks every checksum, including warm-ups. The median of each field is computed independently. Blood counts cumulative heap allocation calls and bytes in each timed interval. Peak RSS in KiB covers the entire process, including construction and the untimed checks.

`./lab bench` runs nine measured trials by default. It covers the original layout experiments and 64 steps of each model at seed 42. The [layout workloads](layout.blood) have a scalar checksum. The [model workloads](models.blood) compare their final checksums with an untimed native trace.

`./lab profile` builds a separate, temporary source tree and instruments the actual callbacks there. It reports proposal collection, resolution, validation, state writes and grid maintenance. Alliance has its own pair selection and group creation phases. The ordinary build runs alongside the instrumented one so that timing overhead is visible. Counters can change code generation. Use the uninstrumented measurements for performance comparisons. The default is nine measured trials of 1,024 steps. Pass `--steps 64` for shorter runs.

## Measuring independent replications

```sh
./lab bench-experiment --trials 21 --replications 1 100 1000 10000 100000
```

The [native workload](replications/main.blood) compares `Experiment.stream` with a manual loop. Both derive the seed from root 42 and the zero-based ID, build a new wealth world of 16 agents, run eight ticks and project one weighted sum of positions and balances. Each path accumulates results weighted by ID plus one. The [driver](../tools/benchmark_experiments.py) recomputes every expected sum from standalone trajectories using an independent seed calculation.

The initialization phase runs one untimed replication relative to the comparison. The update interval covers the entire batch, including setup, teardown and observation of each world. It excludes JSON, CLI transport and disk I/O. Compare the stream and manual medians, extra allocation calls and bytes, and peak RSS as batch size grows. A ratio above one means the stream took longer. Cumulative allocation volume grows as each new world is constructed. Peak RSS measures the process high-water mark. It includes runtime and allocator overhead.

The default is nine measured trials each at 1, 100, 1,000 and 10,000 replications. The driver accepts batch sizes up to 100,000 and limits each measured process to 90 seconds. Small timing differences can come from process scheduling or CPU frequency changes. This benchmark measures native typed calls on one model. Use separate measurements for host throughput or the memory cost of collecting all results.

## Measuring parameter sweeps

```sh
./lab bench-experiment --sweep --trials 9 --replications 1 10 100 1000 10000
```

Each size is the number of replications **per configuration**. The ten wealth populations from 8 through 17 give 10 through 100,000 simulations. Both variants use root seed 42, eight steps and the same projected sum. One constructs and streams a typed grid. The other streams ten separate experiments. Each case restarts at replication ID zero. The checksum weights the observation by both population and ID plus one and is checked against independently seeded traces.

Both paths warm up once per configuration before measuring. The sweep interval includes construction, validation, point generation and streaming. The report in `.work/sweep-benchmark.json` includes raw samples, throughput, peak RSS, allocation counts and bytes. A ratio above one means the sweep took longer. All IDs here fit in Blood's inline string storage. Longer labels can incur additional copying. This workload excludes CLI serialization and WebAssembly transport.

## Measuring scheduled observations

```sh
./lab bench-observations --trials 9
```

The [driver](../tools/benchmark_observations.py) runs claims with two players, root 42 and replication ID 0 at 1,000, 10,000 and 100,000 steps. It compares final-only results, every hundredth step and every step. The fixed population and alternating winners give a direct reference for every observation. Each measured run uses a fresh process with a 90-second timeout. The first trial per schedule and size is discarded, and the first schedule rotates each trial.

- [Typed Blood](observations.blood) warms up with a separate 100-step replication, then times a fresh experiment including initialization, a scalar projection of team scores and winner, and a running checksum. The driver predicts the checksum independently. Allocation calls and bytes cover the measured Blood interval.
- The native CLI measurement includes startup, GNU time, the timeout wrapper and JSON Lines output. Each sample stream goes to a temporary file. The driver compares its SHA-256 with independently generated rows and verifies the final record after stopping the timer. Sample bytes exclude the final record. Throughput counts simulation steps per second.
- Peak RSS covers the whole process in each measurement. The report in `.work/observation-benchmark.json` includes raw trials, median times, throughput, peak RSS, output sizes, tool versions and executable hashes.

Sampling more frequently increases output volume even when memory stays flat. On the two-player example, recording every step for 100,000 steps writes about 32 MB of samples. Recording every hundredth step writes about 320 kB. Model state, input schedules and per-sample payloads can have their own memory costs.

## Comparing releases

### Standalone command line

```sh
./lab bench-cli --trials 9 --replications 1000 10000 100000
./lab bench-cli --backend wasm --trials 5 --replications 1000 10000
```

The [driver](../tools/benchmark_cli.py) needs Git history containing M2.1 at `97657d702bb742907fd1acbee1468fced9ca3f22`. It extracts that revision to a temporary directory and compiles its own runner with the current toolchain. It alternates the M2.1 Python command and the standalone executable, discards one warm-up per case and checks the SHA-256 of **every** output against the first M2.1 run. It also checks the record count on each batch.

`experiment models` measures startup plus registry loading and formatting. Batches run wealth with 16 agents for eight steps, using root seed 42. Elapsed wall time includes launcher and process startup, GNU time and timeout wrappers, simulation, serialization and writing stdout to a temporary file. It excludes compilation, reading the file back and hashing it. Each process has a 120-second timeout. For WebAssembly, the run includes one Node.js process per command. The peak RSS from GNU time does not sum the simultaneous memory of multiple processes.

The default is nine trials at 1,000 and 10,000 replications. Reports go to `.work/cli-benchmark-native.json` and `.work/cli-benchmark-wasm.json`, or to `--output PATH`. Use `bench-experiment` above for timing the typed Blood API in isolation.

### Engine workloads

`./lab compare-bench` runs 21 measured trials per variant at 64 and 1,024 steps. It reports the median, 10th and 90th percentile update times in the JSON, plus throughput and allocations. The current release also runs 512 warm-up steps followed by 512 timed steps in the same process. That interval checks whether the warmed model still allocates. The warm-up work is included in its initialization figures.

| Workload | Initial population | Advisory time budget |
|---|---:|---|
| Wealth | 256 wallets | 1.25 × M0 |
| Alliance | 64 founders | 1.10 × M0 |
| Claims | 256 players | 1.00 × M1 |

The driver looks for `.work/m0/measure` and `.work/m1/measure`. If M0 is missing and Git contains `81d91173e0ccca8c5d85be0becdf3345f555a2c2`, the driver builds its Blood sources in a temporary directory. M1 requires a saved release executable. You can supply both paths explicitly.

```sh
./lab compare-bench --m0 path/to/m0/measure --m1 path/to/m1/measure
```

Build each reference from that version's own workspace with `blood build measure.main --release -o PATH` using the same toolchain. The driver names any unavailable references and omits their ratios. M0 predates claims. At 1,024 steps the driver checks fixed reference sums recorded before optimization. Only the shorter runs have full trace controls. Equal final sums alone cannot establish equivalent trajectories.

## Scaling the engine

`./lab scale` runs three measured trials at 1,000, 10,000, 100,000 and 1,000,000 agents. These [synthetic workloads](scale.blood) use the public library independently of the example models and the CLI trace limits. The [host](../tools/scale.py) predicts the expected checksums using scalar calculations. Select one suite or pass `--sizes` for smaller runs.

| Suite | Operation | Meaning of the printed factor |
|---|---|---|
| `iteration` | Visit all live IDs 64 times | Zero retired |
| `churn` | Retire a dispersed 10%, 50%, 90% or 99% of issued IDs, then visit survivors 64 times | Retired percentage |
| `churn`, turnover row | Replace the oldest tenth of the population 100 times, then time a final ordered scan separately | Replacements per round |
| `membership` | Build flat, overlapping and nested groups, then make two upward passes and two downward passes | Number of groups |
| `grid` | Rotate an ID prefix through its original positions eight times, preserving final capacities | Number of movers |

Turnover keeps the live population fixed. The directory payload is eight bytes per issued ID plus one reserved slot. Allocator capacity, rows, bitmaps and optional grid state are additional costs. Membership uses up to 128 groups, with a second group per member in the overlap case and a common root in the nested case. The two directions must agree with each other and the independent edge sum. The nested traversal also checks its leaf count after timing.

Grids use four cells per agent, one cell per agent, or about eight agents per cell. Capacities are unlimited (printed as zero), one and eight, excluding infeasible combinations. The requested movement fractions are 0.1%, 1%, 10%, 50% and 100%, rounded down with a minimum of two for a nontrivial rotation. The report contains the actual counts. A printed zero capacity in this driver denotes the unlimited workload. In a model, `.Some(0)` blocks a cell.

```sh
./lab scale --suite churn --sizes 100000 --trials 5
./lab scale --baseline-library path/to/m1/simweft
./lab scale --calibrate --sizes 1000 10000 100000
```

`--baseline-library` builds the current workloads against a saved compatible package. `--baseline PATH` instead accepts a prebuilt executable supporting the same workloads. `--calibrate` compares the ordinary strategy with forced incremental updates and forced rebuilds in isolated builds over a finer grid of movement densities. No runtime switch or profiling counter is added to the modelling API.

A scale sample has a 90-second timeout and a default address-space budget of 768 MiB. `--memory-mib` sets the budget. The report records a skipped case when its estimated working set exceeds the budget, a bounded process runs out of memory or a sample times out. A failed invariant, checksum mismatch or unrelated process failure stops the command. Large suites are separate from `./lab all`.
