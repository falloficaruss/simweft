# Simweft

Simweft is an experimental simulation framework written in [Blood](https://github.com/anomalyco/blood/tree/v0.0.25). It starts with agent-based models and discrete events. The first milestone asks whether a researcher can change how a model is stored or where it runs and still get the same history.

Two models run today. Agents move and exchange wealth in one. In the other, agents form alliances that can form alliances of their own. Both use stable agent identities, simultaneous decisions and explicit rules for resolving competing proposals. A recurring event drives each fixed step.

**Current scope** — A research prototype with a command-line driver. The [results](STATUS.md) cover Linux x86-64 and WebAssembly running in Node and headless Chromium. The modelling API is still experimental.

## Run a model

The reference host is Ubuntu 24.04 x86-64 with Bash, curl, tar, dpkg, coreutils, a native build environment (`build-essential`), Python 3.11+ and Node 18+ with WebAssembly support. Benchmarks also use GNU time at `/usr/bin/time`. Run these commands from the repository root.

```sh
./lab bootstrap
./lab verify
./lab run wealth --count 3 --steps 1 --seed 40
./lab run limited --count 3 --steps 1 --seed 40
```

Seed 40 makes a conflict easy to see. Three agents start with one coin each. They all move to cell 2. Agents 2 and 3 offer their coins to agent 1, who offers a coin to agent 2.

| Receipt rule | Agent 1 | Agent 2 | Agent 3 |
|---|---:|---:|---:|
| Accept every offer | 2 | 1 | 0 |
| Accept the lowest-ID donor per recipient | 1 | 1 | 1 |

Only the rule changed. With limited receipts, agent 3 keeps its coin because agent 2's offer wins. Both runs conserve all three coins.

Bootstrap verifies pinned archives and installs Blood 0.0.25, Clang 18 and the WebAssembly linker under `.tools/`. It uses compatible system LLVM libraries when available. Blood keeps a separate compiler cache under the user's cache directory. Builds and measurements go into `.work/`. After setup the experiments can run offline.

Each output line is one JSON snapshot. Step zero is the initial state. Each following snapshot records a completed step, including the logical clock, pending events and agents in ID order.

| Model | What changes in one step | Maximum initial agents |
|---|---|---:|
| `wealth` | Move on a torus, then give one coin to a cellmate if possible | 256 |
| `limited` | Each recipient accepts only the lowest-ID donor's offer | 256 |
| `intervention` | A scheduled event switches from unlimited to limited receipts between steps one and two | 256 |
| `alliance` | Pairs that benefit both parties compete to form higher-level groups | 64 |

Defaults are 32 initial agents, 16 steps and seed 42. Acceptable values are at least one agent, 0–64 steps and an unsigned 64-bit seed. Large integers in a trace require a lossless JSON reader.

## Reproduce an experiment

```sh
./lab run alliance --count 17 --steps 6 --seed 42 > .work/native.jsonl
./lab run alliance --count 17 --steps 6 --seed 42 --backend wasm --reverse > .work/wasm.jsonl
./lab compare .work/native.jsonl .work/wasm.jsonl
```

`--reverse` reverses the physical rows before each activation. The comparison reports the first differing field. `./lab verify` also checks the raw bytes, repeats runs in a single instance, validates invariants and compares the results with [saved fingerprints](tests/trajectories.json).

| Command | Purpose |
|---|---|
| `./lab test` | Type-check, lint and run native Blood tests |
| `./lab build` | Build the native library, C header and WebAssembly module |
| `./lab verify` | Run tests and check native and WebAssembly trajectories |
| `./lab browser` | Run the same trajectory checks with headless Chromium |
| `./lab mesa` | Compare both targets with the local Mesa controls |
| `./lab bench --trials 9` | Measure native storage layouts and both models |
| `./lab all` | Run native, VM and guarded release tests, cross-target verification, Mesa controls and benchmarks |

The optional browser check uses a blank, offline Chromium page. Set `BROWSER_PYTHON` to a Python interpreter with Playwright and its Chromium executable installed. The driver tries `python3`, then the local Mesa environment if needed. Playwright is optional for every other command.

The Mesa checks require Git, a separate checkout of the development branch described in the [model notes](docs/research/models.md), and a Python environment with its dependencies. The driver defaults to `../mesa` and `~/miniforge3/envs/mesa/bin/python`. Override these with `MESA_ROOT` and `MESA_PYTHON`. The checkout stays read-only. All other commands work without Mesa.

## Explore the design

- [Vision](VISION.md), [roadmap](ROADMAP.md) and [M0 plan](PLAN.md)
- [Results and known limits](STATUS.md)
- [Design research](docs/research/README.md), [reference models](docs/research/models.md) and [measurements](docs/research/measurements.md)
- [Architecture decisions](docs/decisions/README.md)
- [Blood experiments](experiments/), [benchmarks](benchmarks/) and [verification tools](tools/)
