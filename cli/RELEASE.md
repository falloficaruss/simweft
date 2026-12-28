# Simweft for Linux x86-64

This archive contains the Simweft command-line executable, optional WebAssembly support, seven experiments and three example sweeps. The default executable targets Linux x86-64-v3 and glibc 2.34 or newer. It works on its own without Python, Node.js or a compiler.

## First run

From the extracted directory, run

```sh
sha256sum --check SHA256SUMS
./bin/simweft --version
./bin/simweft --help
./bin/simweft run claims --count 2 --steps 4
```

Each line of a trace shows a snapshot, starting at step zero. In this example players 3 and 4 take turns winning the site after a policy change at time 15. The trace limit is 64 steps.

## Run and replay an experiment

```sh
./bin/simweft experiment models
./bin/simweft experiment validate examples/experiments/wealth.json
./bin/simweft experiment run examples/experiments/wealth.json --output wealth.jsonl
./bin/simweft experiment run examples/experiments/wealth.json --replication 17
```

The wealth file runs 100 fresh worlds of 256 agents for 1,024 steps. ID 17 reproduces the eighteenth record with seed `9140336935745592861`. Each record includes the configuration, ID, seed and final result or failure. Keep seeds as decimal strings. Use an integer-preserving JSON reader for large numeric IDs.

Create a smaller study directly or save its settings for another run.

```sh
./bin/simweft experiment validate --model wealth --count 24 --steps 8 --replications 20 > pilot.json
./bin/simweft experiment run pilot.json --start 15 --limit 5
./bin/simweft experiment run --help
```

A file supplies the complete scientific configuration. Select a range or a single ID without overriding those settings. The CLI validates the definition and selection before replacing the requested output. Model failures produce a record and the remaining runs continue. Exit codes are 0 for success, 1 for a failed run, runtime error or differing trajectories, and 2 for invalid inputs. Diagnostics go to stderr.

## Sweep parameters

Change one parameter directly, or use the pilot file you just created.

```sh
./bin/simweft sweep run --model wealth --vary count=16,32,64 --replication 0
./bin/simweft sweep create pilot.json --vary count=16,32,64 --output sizes.json
./bin/simweft sweep validate sizes.json
./bin/simweft sweep list sizes.json
./bin/simweft sweep run sizes.json --output sizes.jsonl
./bin/simweft sweep run sizes.json --case count=32 --replication 17
```

The saved sweep has three sizes and 20 replications per size. The last command replays one of those 60 simulations. Repeat `--vary` to try every combination of several parameters. To compare policies, supply a named sweep or multiple experiment files with matching root seed, replication count and steps.

```sh
./bin/simweft sweep validate --model queue --vary initial=0,2,4 --vary capacity=8,16,32
./bin/simweft sweep run examples/sweeps/policies.json --replication 17
./bin/simweft sweep run examples/experiments/wealth.json examples/experiments/limited.json --replication 17
```

The named policies use the same seed at ID 17 and produce 8, 7 and 8 empty wallets. The last command compares the larger 256-agent experiments. Use `case_id` and `replication_id` to identify a row. The bundled `examples/sweeps/queue.json` demonstrates failure handling, with 17 capacity failures among 900 records and exit status 1.

## Record a time series

Sample a study at a fixed interval or at specific steps. Supply a separate destination for the samples. The final results stay the same.

```sh
./bin/simweft experiment run pilot.json --every 2 --samples pilot-series.jsonl --output pilot-final.jsonl
./bin/simweft experiment run examples/experiments/claims-series.json --samples winners.jsonl
./bin/simweft sweep validate examples/sweeps/wealth-series.json
./bin/simweft sweep run examples/sweeps/wealth-series.json --samples observations.jsonl --output final.jsonl
```

The pilot produces 80 samples and 20 final records. The claims file selects steps 0, 1, 2 and 4, equivalent to `--at 1,2,4 --include-initial`. The wealth sweep produces 3,000 samples and 30 final records. For a sweep, join the files on `case_id` and `replication_id`. Samples include the completed `step`, the clock `time` and the model's `result`. A failed run keeps earlier samples. Check its final record for the reason.

Use `experiment validate` or `sweep create` with a schedule to save it. Select the output paths when running the file. Each sample must fit in 1 MiB. Writes are synchronous so memory use stays independent of the amount of history already exported.

## Optional WebAssembly backend

Install Node.js 18 or newer and keep `libexec/simweft` alongside `bin`. The complete directory can move. Input and output paths are relative to your current working directory.

```sh
./bin/simweft run claims --count 2 --steps 4 > native.jsonl
./bin/simweft run claims --count 2 --steps 4 --backend wasm > wasm.jsonl
./bin/simweft compare native.jsonl wasm.jsonl
./bin/simweft experiment run pilot.json --backend wasm --replication 17
./bin/simweft sweep run sizes.json --backend wasm --replication 17
./bin/simweft experiment run examples/experiments/claims-series.json --backend wasm --samples wasm-winners.jsonl
```

`compare` checks full snapshot traces. A mismatch reports the first differing step and field. Use `--samples` to export intermediate observations alongside the experiment's final records.
