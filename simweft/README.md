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

## Planning larger runs

Use `w.each` for a single pass and `w.agents()` when a selection must survive changes to the world. Keep phase buffers on the model so later steps can reuse them. The engine chooses how to visit rows, update cells and find group members internally. These choices preserve the same ID order and simultaneous conflict rules.

Account for the total number of IDs issued over the run. Even with a fixed live population, repeated births and removals grow the ID directory, the position table of an installed grid and the validation buffers used by nonempty batches. Large membership graphs also keep a reverse index to speed up queries from groups to members. The [benchmark guide](../benchmarks/README.md) shows how to measure these costs separately.
