# Writing a model with Simweft

A world holds one copyable state type. A model supplies a function to run at each tick. Within a tick, use `world.phase` to let agents make decisions together. The model chooses which proposals to accept and Simweft commits the corresponding changes.

## Your first package

After [setup](../README.md), create a `counters/` directory beside `simweft/` and add `"counters"` to the `members` list in [`workspace.blood`](../workspace.blood). Put this manifest in `counters/package.blood`.

```blood
Package { name: "counters", caps: [], deps: [Dep { name: "simweft", caps: [] }] }
```

Put the following in `counters/counter_tests.blood`. Here the model only needs a phase to hold its proposals. Each counter proposes its own next value, so the resolver accepts every offer.

```blood
namespace counters

@derive(Copy)
priv struct Counter { value: u64 }

@derive(Copy)
priv struct Increment { actor: simweft.Agent<Counter>, value: u64 }

priv fn Counter.propose(state: Counter, me: simweft.Agent<Counter>,
    w: simweft.World<Counter>) -> Option<Increment> {
    .Some(Increment { actor: me, value: state.value + 1 })
}

priv fn tick(mut phase: simweft.Phase<Counter, Increment>,
    mut w: simweft.World<Counter>) -> bool {
    w.phase(mut phase, Counter.propose, { _, offers, changes =>
        for offer in offers {
            changes.set(offer.actor, Counter { value: offer.value })
        }
        true
    })
}

@tag("host_id")
test "two steps" {
    let w = simweft.World.new<Counter>(42)
    let a = w.add(Counter { value: 0 })
    let phase = simweft.Phase.new<Counter, Increment>()
    let sim = simweft.Simulation.new(move w, move phase, tick)
    assert sim.run(2)
    let .Some(after) = a.read(sim.world) else { assert false; return }
    assert after.value == 2
}
```

Run `(source tools/environment && blood test --engine native -k 'two steps')` from the workspace root. The `host_id` tag lets `./lab all` skip tests that require the native or WebAssembly runtime to issue unique world identities. The Blood 0.0.25 VM cannot issue them.

For a contested resource, follow the [claims tutorial](../examples/claims/README.md). It uses an enum for two kinds of agent and a scheduled event to change the conflict rule.

## Identity and state

- `World.new<T>(seed)` creates an empty world. `World.with_capacity<T>(seed, count)` also reserves space for an initial population.
- `w.add(state)` returns a copyable `Agent<T>`. Save this handle for later. `a.read(w)` returns the current state if the agent is still live. `w.set(a, state)` and `w.remove(a)` return success flags.
- `a.id()` starts at one and stays fixed for the agent's lifetime. `w.agent(id)` looks up a local ID. Retired IDs are never reassigned. A handle from another world fails validation even if both worlds share a seed and numeric ID.
- `w.each` visits live agents and states in ascending ID order. `w.agents()` makes an `AgentSet` snapshot with `items()`, `first()` and `filter`. A snapshot keeps its original handles. `set.pick(w, actor, purpose)` skips retired entries.

Keep state and proposals small and copyable. Use a tagged enum for heterogeneous agents. Model-wide data, policy settings and reusable buffers can live in the model type passed to `Simulation.new`.

## Decisions and changes

Create one `Phase<T, P>` per kind of proposal. `w.phase` passes each agent's state, handle and the same read-only world to its proposal method. Return `.None` to abstain or `.Some(proposal)` to participate. The resolver receives the read-only world, all proposals in agent order and a mutable `Changes<T>` buffer.

A resolver can queue one `changes.set(agent, state)` and one `changes.place(agent, cell)` per agent. Returning `false` discards the batch. Returning `true` asks Simweft to validate and apply it. Stale or foreign targets, duplicate writes, invalid cells and final occupancy above capacity reject the whole batch. Two full cells can exchange occupants. The next phase sees the committed result.

`phase.proposals()` exposes the proposals until that phase runs again. The model decides which accepted actions to record. For custom batches, `Changes.new<T>()` and `w.commit(mut changes)` use the same validation and clear the buffer on success or rejection.

## Time and observations

`Simulation.new(move world, move model, tick)` owns the run. `sim.step()` processes events through the next tick. `sim.run(n)` advances by `n` ticks. The initial step is zero. The first tick occurs at time 10, then 20, 30 and so on.

- `w.schedule(time, priority, code)` schedules a signal at an absolute time. `w.every(interval, priority, code)` schedules a positive recurring interval. Both return an optional cancellation token. `w.cancel(token)` cancels a pending signal, including future repetitions.
- `sim.on_signal(handler)` registers a callback taking the mutable model, mutable world and signal code. Events run by increasing time, then lower numeric priority, then insertion order. Repetitions get a new queue position and keep their token. Signals ordered after a tick at the same time run on the next call to `step`.
- `w.steps()`, `w.time()` and `w.timeline()` expose the step number, current time and logical pending events. A callback returning `false` stops the simulation. `sim.failure()` reports the reason. Atomicity covers one batch of changes. Earlier successful phases and callback effects remain in the stopped world.
- `sim.run_observed(n, callback)` streams read-only observations of the model and world. `sim.observe(n, projection)` collects projected values for later access through `items()`. A run starting at step zero includes the initial state. Further runs starting after step zero emit only newly completed steps. A failed tick emits no sample.

## Space and membership

`Grid.new(width, height, boundary, capacity)` supports `.Bounded` and `.Torus`. Install it once with `w.install_grid(move grid)`. A cell is numbered `y * width + x`. Use `w.cell(x, y)` and `w.coordinates(cell)` for checked conversions. `.None` allows unlimited occupancy and `.Some(0)` blocks entry. `w.set_capacity` changes an individual limit.

`w.place` and `w.unplace` update positions directly outside decision phases. `a.position(w)` returns the cell if placed. `w.occupants(cell)` returns agents in ID order. `w.first_occupant(cell)` returns just the first handle without constructing a set. `w.moore(cell)` lists neighbouring cells in row-major offset order, removing duplicates and the centre. `grid.cache_neighbours()` before installation trades memory for faster repeated neighbour queries. Capacity and occupants remain dynamic.

A group is itself an agent. `w.group(name, members, state)` validates every member first. A single same-named group sharing any member across any relation is reused. Its state is updated and missing `"member"` links are added. Disjoint groups may share a name. Multiple matches return `AmbiguousGroup` without changing the world. A retired or foreign member returns `MissingAgent`.

Use `w.add_member` and `w.remove_member` for labelled links. `w.members_of` and `w.groups_of` take an optional relation filter. `w.first_group_of` returns the lowest-ID matching group without constructing a set. `w.at_level` visits each reachable member at its nearest depth, including in cycles. `w.snapshot` copies incident edges. `w.deactivate` returns the snapshot and detaches them. `w.dissolve` also removes the selected agent. Other members survive.

## Reproducibility

`a.choose(w, purpose, bound)` draws an integer in `[0, bound)`. A zero bound or an invalid handle returns `.None`. The address consists of the seed, agent ID, step and purpose. Repeating an address repeats the draw. Use separate purposes for separate decisions, including multiple decisions within a step. `a.choose_neighbour` samples a neighbouring cell and `a.cellmate` samples another occupant.

Use stable IDs, integer arithmetic and explicit tie rules for portable models. The [verification matrix](../README.md#reproduce-a-run) covers the included examples. Custom floating-point code, external inputs and other targets need separate checks.

## Replicate a model

Use [`Experiment.new(move config, root_seed, replications, steps)`](experiment.blood) to specify one fixed configuration. Supply two ordinary functions on each call.

- `create(config, seed)` returns `Option<Simulation<T, M>>`. Construct a fresh world with the supplied seed, initialize its agents and schedule interventions. It must have zero completed ticks and no recorded failure.
- `project(model, world)` reads the final state and returns one owned value. A duration of zero projects the initial state. Only successful runs reach this function.

`e.run(create, project)` collects the results. `e.stream(create, project, emit)` passes each read-only result to a callback in ascending ID order after dropping the simulation. `e.stream_range(start, count, create, project, emit)` returns false without calling the factory for an empty or out-of-bounds range. `e.run_one(id, create, project)` and `e.replication(id)` return `.None` outside the batch. The latter only computes the ID and seed.

Each `ReplicationResult<R>` has `replication.id`, `replication.seed`, `completed_steps` and `outcome`. Match `.Ok(value)`, `.Err(.Initialization)` or `.Err(.Simulation(cause))`. A rejected tick can increment the world's step counter before it fails. The record counts only successful ticks. A failed replication leaves subsequent IDs and seeds unchanged.

`replication_seed(root_seed, id)` uses [the versioned mapping](../examples/experiments/README.md#how-seeds-work). To compare policies, use the same root and ID with both factories. Record stable IDs in observations. An agent handle belongs only to the world that created it, even on replay.

The [queue tests](../examples/queue/desk_tests.blood) show collection, replay and streaming using a model package with no CLI dependency. The [experiment guide](../examples/experiments/README.md) also shows how to register that model for native and WebAssembly runs.

## Sweep a model

For the shortest route, try `./lab sweep run --model wealth --vary count=16,32,64`. The [sweep guide](../examples/sweeps/README.md) explains saved grids and comparisons across registered models.

In Blood, use [`Sweep<C>`](sweep.blood) with the same factory and projection as an experiment. For hand-picked settings, give each case a stable ID. This example runs inside the [queue package](../examples/queue/desk.blood).

```blood
@tag("host_id")
test "compare two service desks" {
    let cases: Vec<simweft.SweepCase<Parameters>> = [
        simweft.SweepCase { case_id: "small", config: Parameters { initial: 2, capacity: 8 } },
        simweft.SweepCase { case_id: "large", config: Parameters { initial: 2, capacity: 32 } },
    ]
    let .Some(s) = simweft.Sweep.new(move cases, 42, 100, 16) else { assert false; return }
    let .Some(row) = s.run_one("large", 17, create, measure) else { assert false; return }
    assert row.result.replication.seed == 9140336935745592861
}
```

For a Cartesian product, give each numeric axis a name and a list of unsigned values. A deterministic function translates each point to a typed configuration. Return `.None` to reject an invalid combination before running simulations.

```blood
priv fn grid_settings(move point: simweft.SweepPoint<u64>) -> Option<Parameters> {
    let p = Parameters { initial: point.get("initial")?, capacity: point.get("capacity")? }
    if validate(p).is_some() { return .None }
    .Some(p)
}

@tag("host_id")
test "vary both queue parameters" {
    let axes: Vec<simweft.SweepAxis<u64>> = [
        simweft.SweepAxis { name: "initial", values: [0, 2, 4] },
        simweft.SweepAxis { name: "capacity", values: [8, 16, 32] },
    ]
    let .Some(s) = simweft.Sweep.grid(move axes, grid_settings, 42, 100, 16) else { assert false; return }
    assert s.case_count() == 9 && s.run_count() == 900
    let failed: u64 = 0
    s.stream(create, measure, { row =>
        if row.result.outcome is .Err(_) { failed += 1 }
    })
    assert failed == 17
}
```

The [executable example](../examples/queue/desk_tests.blood) checks the grid against a directly seeded desk. The builder runs once per point during validation and again when a configuration is requested. Keep it free of side effects. The grid retains its axes and constructs points on demand. Named cases accept any cloneable configuration with a shared factory and projection. For other axis types, [`SweepGrid.new(axes, label)`](sweep_grid.blood) supports lazy traversal with a unique string label per value.

- `case_at(index)` returns a configuration and stable case ID. Use the ID for replay because indices can change when a sweep grows.
- `run_one(case_id, id, create, project)` returns a `SweepResult` with `case_id` and a complete `ReplicationResult` in `result`. Unknown addresses return `.None`. `experiment(case_id)` gives the selected fixed experiment.
- `stream_range(start, count, create, project, emit)` visits the same range in every case, returning false for invalid ranges. `stream` visits every ID. `run` collects all results in a vector.

## Schedule observations

A [schedule](observation.blood) chooses when the model's read-only projection runs. Use `ObservationSchedule.every(4, true)` for steps 0, 4, 8 and so on, or `ObservationSchedule.at([1, 2, 4], false)` for selected steps. The boolean includes the initial state. A zero in the explicit list also includes it. Both constructors return `Option`. The interval must be positive and the explicit list must be nonempty and free of duplicates.

The [queue example](../examples/queue/desk_tests.blood) keeps just five measurements from one replication. This test runs in the queue package.

```blood
@tag("host_id")
test "sample the desk at four-step intervals" {
    let p = Parameters { initial: 3, capacity: 32 }
    let .Some(e) = simweft.Experiment.new(p, 42, 100, 16) else { assert false; return }
    let .Some(plan) = simweft.ObservationSchedule.every(4, true) else { assert false; return }
    let saved = simweft.BoundedObserver.new<Totals>(5)
    let .Some(row) = e.run_one_observed(17, plan, create, measure, { _, sample => saved.push(sample) })
        else { assert false; return }
    let .Ok(last) = row.outcome else { assert false; return }
    assert !saved.overflowed() && saved.items().len() == 5
    assert saved.items()[4].result.waiting == last.waiting
}
```

- `plan.count(steps)` predicts a complete study's sample count and rejects an explicit step beyond the duration. `plan.includes(step)` checks membership and `plan.step_at(index)` looks up a zero-based position without expanding periodic schedules.
- `sim.run_scheduled(n, plan, project, emit)` advances up to n steps. The callback receives a borrowed `Sample<R>` with `step`, clock `time` and `result`. Split runs use absolute step numbers. They skip already completed steps. Returning `false` stops the call immediately. Check `sim.failure()` for a model failure.
- `e.run_one_observed(id, plan, create, project, sample)` passes `(replication, sample)` to the callback. `e.stream_observed(plan, create, project, sample, emit)` also sends each terminal record to `emit`. Supply `start, count` before the plan to use `stream_range_observed`.
- Sweeps offer the same methods. Supply `case_id` before `id` for replay. The sample callback receives `(case_id, replication, sample)`, and each terminal record is a `SweepResult`.
- The sample callback returns `true` to continue. Returning `false` stops the stream or returns `.None` from single replay. An invalid selection or schedule also returns `false` or `.None`. A model failure produces a terminal error record and later replications continue. A failed step produces no sample.
- A bounded observer clones each accepted sample. The first push beyond the limit returns `false` and sets `overflowed()`, preserving the earlier items. The cap is a count. For large or variable-size observations, write each sample directly from the callback. The engine retains no history unless the consumer stores it.

## Planning larger runs

Use `w.each` for a single pass and `w.agents()` when a selection must survive changes to the world. Keep phase buffers on the model so later steps can reuse them. The engine chooses how to visit rows, update cells and find group members internally. These choices preserve the same ID order and simultaneous conflict rules.

Account for the total number of IDs issued over the run. Even with a fixed live population, repeated births and removals grow the ID directory, the position table of an installed grid and the validation buffers used by nonempty batches. Large membership graphs also keep a reverse index to speed up queries from groups to members. The [benchmark guide](../benchmarks/README.md) shows how to measure these costs separately.
