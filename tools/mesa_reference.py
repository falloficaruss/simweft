"""Read-only Mesa controls. Run with the Mesa checkout on PYTHONPATH."""

import mesa
from mesa.discrete_space import OrthogonalMooreGrid
from mesa.examples.advanced.alliance_formation.model import (
    AllianceScenario,
    MultiLevelAllianceModel,
)
from mesa.examples.basic.boltzmann_wealth_model.agents import MoneyAgent

MASK = (1 << 64) - 1
GAMMA = 0x9E3779B97F4A7C15


def mix(x):
    x = (x + GAMMA) & MASK
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & MASK
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & MASK
    return x ^ (x >> 31)


def choose(seed, agent, step, purpose, bound):
    """Compute the controlled draw independently, including unsigned truncation."""
    key = mix(mix(mix(seed) ^ agent) ^ step) ^ purpose
    while True:
        value = mix(key)
        if value >= (1 << 64) % bound:
            return value % bound
        key += GAMMA


class SimultaneousWealth(mesa.Model):
    """Use Mesa's MoneyAgent with a torus and two synchronous stages."""

    def __init__(self, count, seed, limited):
        super().__init__(rng=seed)
        self.seed = seed
        self.limited = limited
        self.grid = OrthogonalMooreGrid((4, 4), torus=True, random=self.random)
        for i in range(1, count + 1):
            y, x = divmod(choose(seed, i, 0, 0, 16), 4)
            MoneyAgent(self, self.grid[x, y])

    def limit_receipts(self):
        self.limited = True

    def step(self):
        step = int(self.time)
        offsets = [(x, y) for y in (-1, 0, 1) for x in (-1, 0, 1) if x or y]
        moves = {}
        for a in self.agents:
            x, y = a.cell.coordinate
            dx, dy = offsets[choose(self.seed, a.unique_id, step, 1, 8)]
            moves[a] = self.grid[(x + dx) % 4, (y + dy) % 4]
        for a, destination in moves.items():
            a.cell = destination

        offers = {}
        for a in self.agents:
            if a.wealth == 0:
                continue
            peers = sorted(
                (b for b in a.cell.agents if b is not a), key=lambda b: b.unique_id
            )
            if peers:
                index = choose(self.seed, a.unique_id, step, 2, len(peers))
                offers.setdefault(peers[index], []).append(a)
        for recipient, donors in offers.items():
            if self.limited:
                donors = [min(donors, key=lambda a: a.unique_id)]
            recipient.wealth += len(donors)
            for donor in donors:
                donor.wealth -= 1


def initial_world(model, seed, count):
    if model != 2:
        world = SimultaneousWealth(count, seed, limited=model == 1)
        if model == 3:
            world.schedule_event(world.limit_receipts, at=1.5)
        return world
    # Keep Mesa's stock scoring, greedy resolution, dynamic class creation and
    # membership updates. Replace only the initial normal variates before step 1.
    world = MultiLevelAllianceModel(AllianceScenario(n=count, rng=seed))
    for a in world.agents:
        a.power = (choose(seed, a.unique_id, 0, 3, 8) + 1) * 80**6
        a.position = choose(seed, a.unique_id, 0, 4, 17) / 16
    return world


def exact(value):
    if value != int(value):
        raise AssertionError(f"unexpected fractional control value {value!r}")
    return int(value)


def snapshot(world, model):
    """Compare model observables. Mesa has its own queue, step units and RNG."""
    agents = sorted(world.agents, key=lambda a: a.unique_id)
    if model == 2:
        return {
            "agents": [
                {
                    "id": a.unique_id,
                    "power": exact(a.power),
                    "position": exact(a.position * 16),
                    "level": a.level,
                    "name": type(a).__name__ if a.level else "",
                }
                for a in agents
            ],
            "edges": [
                {"member": member, "group": group, "relation": rel}
                for member, group, rel in sorted(
                    (a.unique_id, g.unique_id, r)
                    for a, g, r in world.membership_backend.as_triplets()
                )
            ],
        }
    return {
        "rule": "one" if world.limited else "all",
        "agents": [
            {
                "id": a.unique_id,
                "cell": a.cell.coordinate[1] * 4 + a.cell.coordinate[0],
                "coins": a.wealth,
            }
            for a in agents
        ],
    }


def frames(model, seed, count, steps):
    world = initial_world(model, seed, count)
    for step in range(steps + 1):
        if step:
            world.run_for(1)
        if world.time != step:
            raise AssertionError(f"expected Mesa step {step} but reached {world.time}")
        yield snapshot(world, model)
