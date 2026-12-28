# Simweft

Simweft is an experimental agent-based simulation framework written in [Blood 0.0.25](https://github.com/anomalyco/blood/tree/v0.0.25). Agents propose actions from the same starting state. The model decides which proposals win. Simweft checks the resulting changes and applies them together.

Start with fixed steps. A single event clock also lets you change a rule between steps. The same model runs natively on Linux x86-64 and as freestanding WebAssembly in Node or Chromium. The reproducibility checks cover the integer operations, model versions and seeds exercised here.

## Run your first model

The default standalone `simweft` build targets Linux x86-64-v3 with glibc 2.34 or newer. Native runs need no Python, Node.js or compiler. If you have the local release archive and its checksum, run these commands from their directory.

```sh
sha256sum --check simweft-0.1.0-linux-x86_64.tar.gz.sha256
tar -xzf simweft-0.1.0-linux-x86_64.tar.gz
cd simweft-0.1.0-linux-x86_64
sha256sum --check SHA256SUMS
./bin/simweft run claims --count 2 --steps 4 --seed 42
```

The CLI uses native execution by default. You can copy just `bin/simweft` for local research. To run the same Blood models on the WebAssembly target used in browser checks, install Node.js 18+, keep `libexec/simweft` alongside `bin` and add `--backend wasm`. Both backends read files relative to your working directory. Python is used for development checks and benchmarks. The [archive guide](cli/RELEASE.md) includes a first experiment and a replay.

### Build from source

On Ubuntu 24.04 x86-64, install Bash, curl, GNU tar, gzip, dpkg, coreutils, sed and `build-essential`. From the repository root, run

```sh
./lab bootstrap
./lab dist
.work/bin/simweft run claims --count 2 --steps 4 --seed 42
```

Bootstrap verifies pinned archives and installs Blood, Clang 18 and the WebAssembly linker under `.tools/`. It uses compatible system LLVM libraries when available. Blood also uses the user's compiler cache. Once set up, the driver runs offline. `./lab dist` writes the archive and its SHA-256 file to `.work/dist/`.

The remaining examples use the source checkout. `./lab run`, `./lab experiment`, `./lab sweep` and `./lab compare` build and invoke the same executable. In an extracted archive, replace `./lab` with `./bin/simweft` and create `.work/` for any output files.

### Read the trace

West and East each send one player to claim a single site. The two teams have IDs 1 and 2. Their players have IDs 3 and 4. Each line of output is a JSON snapshot. Look at `proposals`, `accepted` and each team's `wins`.

| Step | Time | Rule | Proposals | Winner | West wins | East wins |
|---:|---:|---|---|---|---:|---:|
| 0 | 0 | Lowest player ID | None | Vacant | 0 | 0 |
| 1 | 10 | Lowest player ID | 3, 4 | 3 | 1 | 0 |
| 2 | 20 | Fewest team wins | 3, 4 | 4 | 1 | 1 |
| 3 | 30 | Fewest team wins | 3, 4 | 3 | 2 | 1 |
| 4 | 40 | Fewest team wins | 3, 4 | 4 | 2 | 2 |

The signal at time 15 changes the rule before step two. Ties still go to the lowest player ID. The [claims tutorial](examples/claims/README.md) shows how to cancel this signal and compare the winners in Blood. Its [model](examples/claims/model.blood) depends only on the [Simweft package](simweft/README.md).

## Explore the models

| Model | One step | Maximum initial count |
|---|---|---:|
| [`claims`](examples/claims/model.blood) | Players compete for a site, then the winning team scores. The policy changes at time 15. | 256 players |
| [`wealth`](models/wealth.blood) | Move on a torus, then give a coin to a cellmate if possible. | 256 agents |
| `limited` | Each recipient accepts only the lowest-ID donor's offer. | 256 agents |
| `intervention` | Switch from unlimited to limited receipts at time 15. | 256 agents |
| [`alliance`](models/alliance.blood) | Pairs with mutual gains compete to form groups that can form further alliances. | 64 founders |

The defaults are 32 initial participants, 16 steps and seed 42. The command accepts at least one participant, 0–64 steps and an unsigned 64-bit seed. Use a lossless JSON reader for large integers. The claims model uses no random draws.

To see how a receipt rule changes the same proposed transfers, run

```sh
./lab run wealth --count 3 --steps 1 --seed 40
./lab run limited --count 3 --steps 1 --seed 40
```

All three agents arrive in cell 2. Agents 2 and 3 offer coins to agent 1, who offers a coin to agent 2. Accepting every transfer gives balances `[2, 1, 0]`. With limited receipts, agent 3 keeps its coin and the balances are `[1, 1, 1]`.

## Run an experiment

An experiment starts a fresh simulation for each zero-based replication ID. A root seed and an ID determine the seed, so two policies can start with paired draws. Each JSON line contains the settings, ID, seed, completed steps and a final result or failure.

```sh
./lab experiment models
./lab experiment validate examples/experiments/wealth.json
./lab experiment run examples/experiments/wealth.json --output .work/wealth.jsonl
./lab experiment run examples/experiments/wealth.json --replication 17 --backend wasm
sed -n '18p' .work/wealth.jsonl
```

The example runs 100 worlds of 256 agents for 1,024 steps each. ID 17 uses seed `9140336935745592861`. The final distribution has 256 coins, 101 empty wallets and a maximum balance of 7. To inspect every step in a shorter run, pass its derived seed to `./lab run`.

The [experiment guide](examples/experiments/README.md) covers direct commands, reusable files, replay, typed Blood calls and registering a new model. The [queue example](examples/queue/desk.blood) defines its own parameters and observation in a separate package.

## Sweep parameters and compare policies

Try three population sizes in one command. Each size gets the same ten seeds.

```sh
./lab sweep run --model wealth --vary count=16,32,64
```

Repeat `--vary` to combine parameters. Save a study once, check its size, then run one case or all of them.

```sh
./lab sweep create --model queue --vary capacity=16,32 --vary initial=0,2,4 --output .work/desks.json
./lab sweep validate .work/desks.json
./lab sweep list .work/desks.json
./lab sweep run .work/desks.json --case capacity=16,initial=2 --replication 0
./lab sweep run .work/desks.json --output .work/desks.jsonl
```

For a paired comparison, run `./lab sweep run examples/sweeps/policies.json --replication 17`. All three policies start with seed `9140336935745592861`. The [sweep guide](examples/sweeps/README.md) explains the results, how to reuse existing experiment files and how to handle failed runs.

## Record a time series

Add `--every` and `--samples` to an experiment or sweep to follow the model over time. This example records the wealth distribution at steps 10, 20 and so on through 1,000.

```sh
./lab sweep run --model wealth --vary count=16,32,64 --steps 1000 \
  --every 10 --samples .work/wealth-series.jsonl --output .work/wealth-final.jsonl
```

The three populations and ten replications give 3,000 samples and 30 final records. Each sample has the same model metrics as the final result. Simweft writes samples as the run progresses. Use `--at 1,2,4` for selected steps and `--include-initial` for step zero. See the [time series guide](examples/experiments/README.md#record-a-time-series) and [saved sweep](examples/sweeps/wealth-series.json).

## Reproduce a run

To compare native and WebAssembly traces, install Node.js 18+ with WebAssembly support. The development tests, independent comparison tools and benchmarks also use Python 3.11+. Release checks use `readelf` from binutils.

```sh
mkdir -p .work
./lab run claims --count 2 --steps 4 --seed 42 > .work/native.jsonl
./lab run claims --count 2 --steps 4 --seed 42 --backend wasm --reverse > .work/wasm.jsonl
./lab compare .work/native.jsonl .work/wasm.jsonl
./lab verify
```

`--reverse` reverses physical storage before each activation. `compare` reports the first differing field. `verify` also compares the raw bytes for repeated runs, checks model invariants and verifies [the four original fingerprints](tests/trajectories.json) and [the claims fingerprint](tests/claims.json). Its deliberately injected one-coin error tests the diagnostic.

Each of the five scenarios runs under 24 configurations, for 1,490 reference snapshots including initialization. The checks repeat each configuration twice normally and once with reversed storage on each target. The claims control predicts the full sequence of winners and scores from the player count and step. The optional Mesa controls cover the other four scenarios.

| Command | Purpose |
|---|---|
| `./lab test` | Type-check, lint and run native Blood and host tests |
| `./lab build` | Build `.work/bin/simweft`, its WebAssembly companions, native test libraries and C headers |
| `./lab dist` | Package the executable, optional WebAssembly support, examples, usage guide and checksums |
| `./lab verify-cli` | Relocate the archive, exercise both backends and register a model in a disposable workspace |
| `./lab verify` | Run tests and compare native and Node WebAssembly trajectories, experiments, sweeps and scheduled observations |
| `./lab browser` | Use headless Chromium for the WebAssembly comparison |
| `./lab mesa` | Include the separate Mesa controls |
| `./lab bench --trials 9` | Measure native storage layouts and all three models with GNU time available at `/usr/bin/time` |
| `./lab bench-experiment` | Compare streaming replications with a manual loop, checking both against standalone traces |
| `./lab bench-experiment --sweep` | Measure a typed grid against ten separate experiment loops through 100,000 simulations |
| `./lab bench-observations` | Compare final-only, periodic and every-step reporting through 100,000 steps |
| `./lab bench-cli` | Measure startup, throughput and peak memory against the M2.1 launcher from Git |
| `./lab profile` | Time proposal, resolution, validation, commit and alliance work in an isolated native build |
| `./lab scale --sizes 1000 10000` | Measure iteration, population churn, grid moves and membership queries |
| `./lab compare-bench` | Interleave available native releases and check steady-state allocations |
| `./lab all` | Run native, portable VM and guarded release tests, verify Mesa and the archive, then benchmark |

The [benchmark guide](benchmarks/README.md) explains reference builds, resource limits and how to read the raw samples. The full scaling suite covers up to one million agents and runs separately from `./lab all`.

For `browser`, set `BROWSER_PYTHON` to a Python interpreter with Playwright and its Chromium executable installed. The driver tries `python3` and then the local Mesa environment by default. The browser runs a blank page offline.

For `mesa` and `all`, supply Git, a separate Mesa checkout and a Python environment with its dependencies. The [control](tools/mesa_reference.py) uses the experimental meta-agent API from branch `meta-agent-method-cycle`, tested at `87656e82f65c6c39a76d0bb6d5010fe0b76a79bf`. Set `MESA_ROOT` and `MESA_PYTHON` to override `../mesa` and `~/miniforge3/envs/mesa/bin/python`. The checkout stays read-only. All other commands work without Mesa.

## Repository guide

- [`simweft/`](simweft/README.md) contains the modelling API. Its interfaces are experimental.
- [`examples/claims/`](examples/claims/), [`examples/queue/`](examples/queue/) and [`models/`](models/) are ordinary consumers of the package.
- [`cli/`](cli/) contains the Blood executable for traces, experiments, sweeps and comparison.
- [`runner/`](runner/) registers models and their measurements for both final and scheduled observations.
- [`harness/`](harness/) owns the test exports and JSON snapshots. The library has no host bindings.
- [`tools/`](tools/) contains the host adapters and verification code. [`benchmarks/`](benchmarks/) measures updates separately from trace generation.
