# Simweft for Linux x86-64

This archive contains the Simweft command-line executable, optional WebAssembly support and six ready-to-run experiments. The native executable requires Linux x86-64 and glibc 2.34 or newer. It works on its own without Python, Node.js or a compiler.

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

## Optional WebAssembly backend

Install Node.js 18 or newer and keep `libexec/simweft` alongside `bin`. The complete directory can move. Input and output paths are relative to your current working directory.

```sh
./bin/simweft run claims --count 2 --steps 4 > native.jsonl
./bin/simweft run claims --count 2 --steps 4 --backend wasm > wasm.jsonl
./bin/simweft compare native.jsonl wasm.jsonl
./bin/simweft experiment run pilot.json --backend wasm --replication 17
```

`compare` checks full snapshot traces. A mismatch reports the first differing step and field. Experiment JSON Lines contain final observations only.
