# Who gets the site?

West and East share a three-cell strip. Players start at their team's home, cell 0 or 2. They compete for the vacant middle cell, which holds one player for one round. A team earns one point whenever its player wins.

Run the model from the repository root after [setup](../../README.md).

```sh
./lab run claims --count 2 --steps 4 --seed 42
```

The first line shows the initial state at time zero. In the next line `proposals` contains both player IDs and `accepted` is 3. At time 15 a signal changes the rule. In the snapshot at time 20, both players propose again and player 4 wins because East has fewer wins. Ties go to the lower player ID.

## Change one assumption

What happens if the rule stays the same for the whole run? The [tutorial test](tutorial_tests.blood) creates the same two players twice and cancels the change in the second run. Run it with

```sh
(source tools/environment && blood test --engine native -k 'cancelling the policy')
```

```blood
namespace claims

// Run with two players. Use zero for a vacant site in this projection.
priv fn occupants(change_rule: bool) -> Option<Vec<u64>> {
    let sim = Contest.new(2, 42)?
    if !change_rule && !sim.world.cancel(sim.model.rule_change) { return .None }
    let history = sim.observe(4, { _, w =>
        if winner(w) is .Some(player) { player.id() } else { 0u64 }
    })?
    .Some(history.items().to_vec())
}

@tag("host_id")
test "cancelling the policy change keeps the original winner" {
    let .Some(shared) = occupants(true) else { assert false; return }
    let .Some(fixed) = occupants(false) else { assert false; return }
    assert shared == [0, 3, 4, 3, 4]
    assert fixed == [0, 3, 3, 3, 3]
}
```

The first zero represents the empty site at initialization. Team IDs are 1 and 2, so the first player has ID 3. The seed stays fixed. This contest breaks ties by ID and uses no random draws.

## Build the model

Follow [`model.blood`](model.blood) in this order.

1. **Define the state.** Each agent has one `State` value. Its `Player` variant stores a home cell. Its `Team` variant stores a win count. Both use the same typed handle, `simweft.Agent<State>`.
2. **Create the world.** `Contest.new` installs a bounded 3 × 1 grid. It gives cell 1 capacity one. It creates the two groups and adds each player to one group with the relation `"player"`. Further players alternate between West and East.
3. **Propose.** At the start of `play`, the previous winner goes home. Simweft calls `State.propose` with the player's current state, handle and read-only world. Each player looks up their team and submits one `Claim`. Teams abstain by returning `.None`.
4. **Resolve.** The `resolve` function compares proposals and selects one winner. It queues the player's destination and the team's updated score. Simweft validates both changes together. A retired winner cannot earn a point.
5. **Schedule.** `w.schedule(15, 0, CHANGE_RULE)` returns the token used by the tutorial. The first tick runs at 10. The signal runs before the next tick at 20. `intervene` changes the policy to `.FewestWins`.
6. **Observe.** `sim.observe` takes a read-only projection. The tutorial keeps just the winner's ID. The [CLI adapter](../../harness/claims.blood) also records the teams, claims, current policy, locations and event queue.

To try another conflict rule, edit `resolve`. For example, reverse the player-ID comparison to favour the highest ID. With two players, predict the first winner before running the model. The existing tests and saved trajectory intentionally describe the original rule.

The [package manifest](package.blood) has one dependency, `simweft`. The [model tests](model_tests.blood) cover ties, empty teams, retired agents and observation. See the [API guide](../../simweft/README.md) for creating a new package.
