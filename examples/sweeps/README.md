# Parameter sweeps

## Change one parameter

From the project root after [setup](../../README.md#build-from-source), try three population sizes.

```sh
./lab sweep run --model wealth --vary count=16,32,64
```

This runs 10 replications at each size and prints 30 JSON Lines records. Each line includes the population, seed, result and two IDs. To repeat the first run at size 32, add `--case count=32 --replication 0`. For an extracted release, use `./bin/simweft` in place of `./lab` and create a folder called `.work` for the files below.

## Save and replay a study

Use `create` with the same settings to save a reusable file. All four commands accept `--backend wasm` with Node.js 18+ and the packaged companions.

```sh
./lab sweep create --model wealth --vary count=16,32,64 --replications 100 --output .work/sizes.json
./lab sweep validate .work/sizes.json
./lab sweep list .work/sizes.json
./lab sweep run .work/sizes.json --output .work/sizes.jsonl
./lab sweep run .work/sizes.json --case count=32 --replication 17
```

`validate` checks all three configurations and reports 300 simulations. `list` shows the case IDs and exact parameters without running a simulation. `run` streams the records. Omitting `--case` replays ID 17 for all three sizes. Use `--start 15 --limit 5` to select IDs 15 through 19 in every selected case.

Already have a [fixed experiment](../experiments/README.md)? Pass its file and the fields to change. This keeps all other parameters, the root seed, duration and replication count.

```sh
./lab sweep create examples/experiments/queue.json --vary capacity=16,32 --output .work/capacities.json
./lab sweep list .work/capacities.json
```

The initial queue stays at 3 customers. Starting with `--model` instead uses that model's defaults. Use `experiment models` to inspect them. A model without defaults needs a complete set of axes or an initial `--parameters` object. Each `--vary` takes a field name and comma-separated JSON values. For string parameters, quote the values, for example `--vary 'product="tea","coffee"'`.

## Change several parameters

Repeat `--vary` for each field. Simweft tries **every combination** of values.

```sh
./lab sweep validate --model queue --vary initial=0,2,4 --vary capacity=8,16,32 --replications 100
./lab sweep list examples/sweeps/queue.json
./lab sweep run examples/sweeps/queue.json --case capacity=16,initial=2 --replication 17
```

The [queue study](queue.json) has nine cases and 900 simulations. The full command below deliberately demonstrates capacity failures.

```sh
./lab sweep run examples/sweeps/queue.json --output .work/queue.jsonl
```

Expect exit code 1 and all 900 records. At capacity 8 the model rejects arrivals in 1, 3 and 13 replications for initial queues of 0, 2 and 4 respectively. The other 883 runs succeed. Keep failures visible when comparing outcomes. A queue already above capacity at initialization is an invalid configuration. Simweft rejects the entire study before replacing output in that situation.

## Compare policies with paired seeds

Supply existing experiments together when their root seed, duration and replication count match. Their names become the case IDs.

```sh
./lab sweep run examples/experiments/wealth.json examples/experiments/limited.json examples/experiments/intervention.json --replication 17
```

For a shorter comparison, the [named cases example](policies.json) uses 32 wallets, 16 steps, root seed 42 and 100 replications per policy. Named cases can select different registered models and versions. Use them when only certain parameter combinations make sense.

```sh
./lab sweep run examples/sweeps/policies.json --replication 17
./lab sweep run examples/sweeps/policies.json --case limited --replication 17
./lab experiment run --model limited --count 32 --steps 16 --replications 100 --replication 17
```

The second and third commands give the same observation. The sweep also includes `sweep_name` and `case_id`.

| Case | Empty wallets at ID 17 | Difference from wealth |
|---|---:|---:|
| wealth | 8 | 0 |
| limited | 7 | −1 |
| intervention | 8 | 0 |

All three runs use seed `9140336935745592861`. To compare the full study, match each policy to wealth by `replication_id`, check that seeds agree, and subtract the two `result.zero_wealth_count` values for each successful pair. Report missing or failed pairs separately. A single pair illustrates the calculation and cannot establish a general policy effect.

## Follow each case over time

A single observation schedule applies to all cases. To sample the [three populations](wealth-series.json) every ten steps, save the study and check how much it will write.

```sh
./lab sweep create --model wealth --vary count=16,32,64 --steps 1000 --every 10 --output .work/study.json
./lab sweep validate .work/study.json
./lab sweep run .work/study.json --samples .work/series.jsonl --output .work/outcomes.jsonl
./lab sweep run .work/study.json --case count=32 --replication 7 --samples .work/replay.jsonl
```

Validation predicts 100 samples per replication and 3,000 in total. The replay writes 100 records for one population and seed. For comparisons across policies, match rows on `replication_id` and `step`, then compare each `case_id`. Use the final records to check for failures before interpreting a missing observation.

For a few steps around a rule change, use `--at` with an existing study.

```sh
./lab sweep run examples/sweeps/policies.json --replication 17 \
  --at 1,2,16 --include-initial --samples .work/policy-series.jsonl
```

This writes 12 observations and prints the three final results. Creating a grid from an experiment preserves its schedule. Pairing experiment files requires matching schedules as well as matching roots, steps and replication counts. See the [observation rules](../experiments/README.md#record-a-time-series).

## File and output contract

- The [schema](schema.json) describes both file forms. A grid supplies every model field as a nonempty array, including one-element arrays for fixed fields. An explicit `cases` array contains complete configurations and unique, nonblank `case_id` strings. Each line from `list` is valid as one entry in that array.
- Grid axes sort by field name. Values retain their declared order and the last axis changes fastest. A grid ID joins the sorted `field=value` assignments, with compact JSON for each value. Within a component, `%`, `,` and `=` become `%25`, `%2C` and `%3D`. Copy the ID from `list` when replaying. Named cases keep their declared order.
- A case runs in ascending, zero-based replication order. The existing [seed algorithm](../experiments/README.md#how-seeds-work) uses only the root and replication ID. Reordering or extending cases and adding replications preserve previous addresses and outcomes. A larger batch changes the `replications` metadata. Matching seeds align draws wherever their agent, time and purpose addresses agree.
- Records retain all [experiment fields](../experiments/README.md#read-output-and-failures). The experiment `name` is the sweep name for a grid and the case ID for a named case. Both seeds are decimal strings. Use a lossless JSON reader for large integer values.
- All commands validate the complete sweep before writing, even for a single selected case. Invalid input exits 2. A failed replication produces an error record and execution continues. Model or runtime failures exit 1. A host I/O error can leave partial output. Success exits 0.
- Both the case count and total number of simulations must fit an unsigned 64-bit integer. The runner generates one combination at a time. Validation time grows with the number of combinations. Use `validate` before launching a large study.

For models written in Blood, see the [typed sweep API](../../simweft/README.md#sweep-a-model).
