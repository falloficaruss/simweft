# Running independent replications

The experiment runner executes one simulation at a time. Every replication starts from a fresh world with the same parameters and its own seed. Only a successful run produces a final observation.

Run these commands at the repository root after [setup](../../README.md#build-from-source). In an [extracted archive](../../cli/RELEASE.md), run `mkdir -p .work` and replace `./lab` with `./bin/simweft`. Native commands need only the executable. WebAssembly commands also use Node.js 18+ and the bundled `libexec/simweft` files.

## Start with a saved experiment

```sh
./lab experiment models
./lab experiment validate examples/experiments/wealth.json
./lab experiment run examples/experiments/wealth.json --output .work/wealth.jsonl
./lab experiment run examples/experiments/wealth.json --replication 17 --backend wasm
```

The first command lists the IDs, versions and default parameters compiled into the runner. The second checks the file against the registry without creating a world. The third writes 100 JSON Lines records. The fourth replays the eighteenth record, ID 17. It uses seed `9140336935745592861` and finishes with 256 coins, 101 empty wallets and a maximum balance of 7.

[wealth.json](wealth.json) is equivalent to the following command.

```sh
./lab experiment run --model wealth --count 256 --seed 42 --replications 100 --steps 1024
```

For a new study, `validate` accepts the same settings as `run` and prints a reusable definition. This example keeps the batch small enough to inspect every step with the trace command.

```sh
./lab experiment validate --model wealth --name pilot --count 24 --replications 20 --steps 8 > .work/pilot.json
./lab experiment run .work/pilot.json --start 15 --limit 5
./lab run wealth --count 24 --seed 9140336935745592861 --steps 8
```

`--start` selects the first ID and `--limit` selects a count. The example visits IDs 15 to 19. The trace command takes the **derived seed** of ID 17. The trace includes the initial state and up to 64 steps. An experiment can run longer and reports the final state by default.

## Record a time series

To follow a policy change at time 15, sample before and after it. Keep the final result in a separate file.

```sh
./lab experiment run --model claims --count 2 --steps 5 --replications 1 \
  --at 1,2,4 --include-initial --samples .work/winners.jsonl --output .work/final.jsonl
```

| Step | Simulation time | Winner | West wins | East wins |
|---:|---:|---|---:|---:|
| 0 | 0 | Vacant | 0 | 0 |
| 1 | 10 | 3 | 1 | 0 |
| 2 | 20 | 4 | 1 | 1 |
| 4 | 40 | 4 | 2 | 2 |

The final record reports step 5, won by player 3. To repeat the [same study](claims-series.json) from a file, use `./lab experiment run examples/experiments/claims-series.json --samples .work/winners.jsonl`.

For regular intervals, try the following commands. Validation writes the reusable definition to stdout and the expected number of samples to stderr. The pilot produces 20 samples per replication and 100 in total.

```sh
./lab experiment validate --model wealth --steps 200 --replications 5 --every 10 > .work/pilot-series.json
./lab experiment run .work/pilot-series.json --samples .work/balances.jsonl --output .work/summary.jsonl
```

- Choose `--every N` for positive multiples of N, or `--at 1,10,50` for distinct step numbers within the study. Steps are visited in increasing order. Use `--include-initial` with either schedule or list zero explicitly. An interval longer than the run yields no periodic samples.
- Save a schedule as an optional `observations` object, for example `{"every":10}` or `{"at":[1,2,4],"include_initial":true}`. An existing file without a schedule accepts the same sampling flags as a direct run. A saved schedule fixes the sampling steps. Keep the study file alongside its results.
- Supply `--samples PATH` for a scheduled run. Use `--samples -` to pipe the series to another program while sending final records to `--output PATH`. Inputs and both outputs must be distinct. Each exported sample must fit in 1 MiB. A slow writer pauses the run.
- Each JSON line contains the model, configuration, replication and seed fields, plus `step`, clock `time` and `result`. The field `steps` is the planned duration. A final step appears in the series only when selected. Match samples to outcomes by `replication_id` within this experiment. [Sweeps](../sweeps/README.md#follow-each-case-over-time) also require `case_id`.
- Initialization failures yield no samples. Rejected steps leave a valid prefix and a final failure record. Keep those failures in your analysis. A host error can stop the entire batch before the final record is written.

## Definition format

```json
{
  "schema_version": 1,
  "name": "pilot",
  "model": "wealth",
  "model_version": "1",
  "parameters": {"count": 24},
  "root_seed": "42",
  "replications": 20,
  "steps": 8
}
```

All eight fields are required in a file. The [JSON Schema](schema.json) describes the envelope. The CLI also checks duplicate keys, numeric bounds, registered model versions and model-specific parameters. Unknown fields fail validation. Write `root_seed` as a decimal string from `"0"` through `"18446744073709551615"` without leading zeroes. `replications` is a positive unsigned 64-bit integer. `steps` is a nonnegative integer within the clock's range, at most `1844674407370955161`. Zero steps observes initialization.

With direct flags, the name defaults to the model ID, the model version to `"1"`, the root seed to `"42"`, the batch size to 10 and the duration to 16 steps. The five population models default to 32 participants. The queue defaults to 3 initial customers and capacity 32. Use `--parameters` for a complete JSON parameter object or `--count` for a population. A file already fixes these settings. Edit a copy to change the study. The runtime options `--backend native|wasm`, `--output PATH`, `--replication ID` and `--start ID --limit COUNT` leave the definition intact.

| Version 1 model | Parameters | Final observation |
|---|---|---|
| [wealth](wealth.json), [limited](limited.json), [intervention](intervention.json) | `count` from 1 to 256 | `total_wealth`, `zero_wealth_count`, `maximum_wealth` |
| [alliance](alliance.json) | `count` from 1 to 64 founders | `founder_count`, `alliance_count`, `maximum_level` |
| [claims](claims.json) | `count` from 1 to 256 players | `west_wins`, `east_wins`, `winner_id` for the player holding the site, or `null` at initialization |
| [queue](queue.json) | Unsigned integers `initial` and `capacity` with `0 ≤ initial ≤ capacity` and positive capacity | `waiting` and `served` |

The three wealth files use the same configuration and seeds. Compare their results by `replication_id` to study the receipt policy. The intervention limits receipts at time 15, before the second tick. The claims example is deterministic without random draws.

## How seeds work

`simweft-seed-v1` addresses a replication by root and zero-based ID. It uses the existing [SplitMix64 mixer](../../simweft/random.blood). In the following reference calculation, arithmetic wraps modulo 2⁶⁴ and right shifts are unsigned.

```text
x = root + (id + 1) * 0x9e3779b97f4a7c15
x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9
x = (x ^ (x >> 27)) * 0x94d049bb133111eb
seed = x ^ (x >> 31)
```

The experiment name, model, parameters, order and total batch size never enter this mapping. Extending 100 runs to 1,000 preserves the first 100 seeds and outcomes. The `replications` metadata reflects the new size. Within each world, draws still use agent ID, step and purpose. Paired policies use corresponding draws while those addresses agree. This mapping alone cannot establish statistical independence or the validity of a model.

## Read output and failures

Each final line repeats the eight required fields and adds `replication_id`, `seed_algorithm`, `seed`, `completed_steps`, `status` and either `result` or `error`. Both seeds are decimal strings. The optional schedule stays in the study file so final records are identical with or without sampling. Use a lossless JSON reader for large numeric IDs, counts and observations. The default destination is stdout. `--output PATH` replaces a file after validating the definition and selection, and refuses to overwrite the input definition. `--output -` writes to stdout. Diagnostics go to stderr.

The [queue model](../queue/desk.blood) serves one customer if possible, then draws zero, one or two arrivals. It rejects an arrival batch that exceeds capacity. To see partial failures, run

```sh
./lab experiment run --model queue --parameters '{"initial":0,"capacity":1}' --steps 2 --replications 4
```

| ID | Status | Completed steps | Observation or error |
|---:|---|---:|---|
| 0 | ok | 2 | 0 waiting, 1 served |
| 1 | failed | 0 | `step_rejected` |
| 2 | ok | 2 | 1 waiting, 1 served |
| 3 | failed | 1 | `step_rejected` |

The command writes every record and exits with status 1. Add `--every 1 --include-initial --samples .work/desk.jsonl` to see nine samples. IDs 0 and 2 each produce three. ID 1 produces only the initial state. ID 3 produces the initial state and step 1. A failed factory gives `initialization`. Other codes are `step_rejected`, `signal_rejected`, `unhandled_signal` and `clock_exhausted`. Signal errors also carry the signal number. A failed step contributes no final observation. Validation errors exit with status 2 before running any simulation. A complete successful batch exits with status 0. Host I/O failures, traps and exhausted memory can interrupt a batch. The current host has a 1 MiB buffer for a single Blood reply.

## Use typed Blood calls

The [Simweft API](../../simweft/README.md#replicate-a-model) requires no registry or JSON support. In a workspace package depending on `simweft` and `queueing`, put this example in a test file with your package's namespace.

```blood
@tag("host_id")
test "replicate the service desk" {
    let params = queueing.Parameters { initial: 3, capacity: 32 }
    let .Some(e) = simweft.Experiment.new(params, 42, 100, 16) else { assert false; return }
    let .Some(row) = e.run_one(17, queueing.create, queueing.measure) else { assert false; return }
    assert row.replication.seed == 9140336935745592861
    let .Ok(result) = row.outcome else { assert false; return }
    assert result.waiting <= params.capacity

    let seen: u64 = 0
    e.stream(queueing.create, queueing.measure, { r =>
        assert r.replication.id == seen
        seen += 1
    })
    assert seen == 100
}
```

Use `e.run(create, project)` to collect an in-memory vector. Streaming retains only the configuration and current run unless the callback stores results. The [executable queue tests](../queue/desk_tests.blood) compare collection, replay, direct simulation and failure handling.

## Register another model

1. Create a Blood package with a dependency on `simweft` only. Add it to [workspace.blood](../../workspace.blood). Follow [queueing](../queue/desk.blood) for a typed configuration, validator, factory and final observation. Derive `std.Json` for the configuration and observation used at the CLI boundary. These types may also live in an adapter, as in the [five scenarios](../../runner/scenarios.blood).
2. Add the model package to [the runner dependencies](../../runner/package.blood). In [registry.blood](../../runner/registry.blood), add a function like `queue` that calls `evaluate(request, params, mut w, send, validate, create, project)`. For an older adapter, append `send: str -> bool` to its signature and forward it after `mut w`. The same read-only projection runs at each selected step and on successful completion. Make sure it handles the initial state. Add one `Entry` with a unique model ID and version. An optional `defaults` callback can write a typed example configuration for direct commands. Models without defaults require explicit parameters. The registry supplies both the catalog and dispatch for both targets.
3. Add a versioned JSON file and check it with `./lab experiment validate FILE`. Run it with both backends and check a known result against a directly seeded simulation. Add a control for its rules to [the verification suite](../../tools/verify_experiments.py). Give changed rules or result semantics a new model version.

Registration happens at build time. Run `./lab dist` to bundle the updated registry for both targets. The [registration test](../../tests/registration/) exercises a seventh adapter without changing the CLI. Experiment files select compiled models and contain no executable code.

Use [parameter sweeps](../sweeps/README.md) to vary fields in one experiment or compare several saved experiments with paired seeds. For example, `./lab sweep run examples/experiments/wealth.json --vary count=32,64 --replication 17` keeps the original seed, duration and replication count and runs ID 17 at two sizes.
