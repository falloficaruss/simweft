# Simweft

Simweft is an experimental agent-based simulation framework written in [Blood 0.0.25](https://github.com/anomalyco/blood/tree/v0.0.25). Agents propose actions from the same starting state. The model decides which proposals win. Simweft checks the resulting changes and applies them together.

Start with fixed steps. A single event clock also lets you change a rule between steps. The same model runs natively on Linux x86-64 and as freestanding WebAssembly in Node or Chromium. The reproducibility checks cover the integer operations, model versions and seeds exercised here.

## Run your first model

On Ubuntu 24.04 x86-64, install Bash, curl, tar, dpkg, coreutils, `build-essential`, Python 3.11+ and Node 18+ with WebAssembly support. From the repository root, run

```sh
./lab bootstrap
./lab run claims --count 2 --steps 4 --seed 42
```

West and East each send one player to claim a single site. The two teams have IDs 1 and 2. Their players have IDs 3 and 4. Each line of output is a JSON snapshot. Look at `proposals`, `accepted` and each team's `wins`.

| Step | Time | Rule | Proposals | Winner | West wins | East wins |
|---:|---:|---|---|---|---:|---:|
| 0 | 0 | Lowest player ID | None | Vacant | 0 | 0 |
| 1 | 10 | Lowest player ID | 3, 4 | 3 | 1 | 0 |
| 2 | 20 | Fewest team wins | 3, 4 | 4 | 1 | 1 |
| 3 | 30 | Fewest team wins | 3, 4 | 3 | 2 | 1 |
| 4 | 40 | Fewest team wins | 3, 4 | 4 | 2 | 2 |

The signal at time 15 changes the rule before step two. Ties still go to the lowest player ID. The [claims tutorial](examples/claims/README.md) shows how to cancel this signal and compare the winners in Blood. Its [model](examples/claims/model.blood) depends only on the [Simweft package](simweft/README.md).

Bootstrap verifies pinned archives and installs Blood, Clang 18 and the WebAssembly linker under `.tools/`. It uses compatible system LLVM libraries when available. Blood also uses the user's compiler cache. Builds and measurements go into `.work/`. Once set up, the driver runs offline.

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

## Reproduce a run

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
| `./lab build` | Build native libraries, C headers and WebAssembly modules for traces and experiments |
| `./lab verify` | Run tests and compare native and Node WebAssembly trajectories and experiment records |
| `./lab browser` | Use headless Chromium for the WebAssembly comparison |
| `./lab mesa` | Include the separate Mesa controls |
| `./lab bench --trials 9` | Measure native storage layouts and all three models with GNU time available at `/usr/bin/time` |
| `./lab bench-experiment` | Compare streaming replications with a manual loop, checking both against standalone traces |
| `./lab profile` | Time proposal, resolution, validation, commit and alliance work in an isolated native build |
| `./lab scale --sizes 1000 10000` | Measure iteration, population churn, grid moves and membership queries |
| `./lab compare-bench` | Interleave available native releases and check steady-state allocations |
| `./lab all` | Run native, portable VM and guarded release tests, verify with Mesa, then benchmark |

The [benchmark guide](benchmarks/README.md) explains reference builds, resource limits and how to read the raw samples. The full scaling suite covers up to one million agents and runs separately from `./lab all`.

For `browser`, set `BROWSER_PYTHON` to a Python interpreter with Playwright and its Chromium executable installed. The driver tries `python3` and then the local Mesa environment by default. The browser runs a blank page offline.

For `mesa` and `all`, supply Git, a separate Mesa checkout and a Python environment with its dependencies. The [control](tools/mesa_reference.py) uses the experimental meta-agent API from branch `meta-agent-method-cycle`, tested at `87656e82f65c6c39a76d0bb6d5010fe0b76a79bf`. Set `MESA_ROOT` and `MESA_PYTHON` to override `../mesa` and `~/miniforge3/envs/mesa/bin/python`. The checkout stays read-only. All other commands work without Mesa.

## Repository guide

- [`simweft/`](simweft/README.md) contains the modelling API. Its interfaces are experimental.
- [`examples/claims/`](examples/claims/), [`examples/queue/`](examples/queue/) and [`models/`](models/) are ordinary consumers of the package.
- [`runner/`](runner/) registers models and their final observations for the experiment CLI.
- [`harness/`](harness/) owns the test exports and JSON snapshots. The library has no host bindings.
- [`tools/`](tools/) contains the host adapters and verification code. [`benchmarks/`](benchmarks/) measures updates separately from trace generation.
