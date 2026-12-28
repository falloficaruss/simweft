"""Build disposable diagnostic variants without timing hooks in the library."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def splice(root, path, old, new, count=1):
    source = root / path
    text = source.read_text()
    if text.count(old) != count:
        raise RuntimeError(f"Diagnostic insertion point changed in {path}: {old}")
    source.write_text(text.replace(old, new))


def instrument(root):
    # Use real callbacks, resolvers, validation and writes. Refuse to report a
    # partial breakdown if the corresponding source locations have changed.
    world = "simweft/agents.blood"
    phase = "simweft/phase.blood"
    alliance = "models/alliance.blood"
    splice(
        root,
        world,
        "pub struct World<T: std.Copy> {",
        """@derive(Copy, std.Json)
pub struct Timing {
    propose: u64 = 0, resolve: u64 = 0, validate: u64 = 0,
    write: u64 = 0, spatial: u64 = 0, pairs: u64 = 0, groups: u64 = 0,
}

pub struct World<T: std.Copy> {
    pub timing: Timing = Timing {},""",
    )
    splice(
        root,
        phase,
        "    p.proposals.clear()",
        """    let begin = std.perf.now_ns()
    p.proposals.clear()""",
    )
    splice(
        root,
        phase,
        "    if !resolve(",
        """    let proposed = std.perf.now_ns()
    if !resolve(""",
    )
    splice(
        root,
        phase,
        "    w.commit(mut p.changes)",
        """    let resolved = std.perf.now_ns()
    w.timing.propose += proposed - begin
    w.timing.resolve += resolved - proposed
    w.commit(mut p.changes)""",
    )
    splice(
        root,
        phase,
        "    let ok = valid(w, mut c)",
        """    let begin = std.perf.now_ns()
    let ok = valid(w, mut c)
    w.timing.validate += std.perf.now_ns() - begin""",
    )
    splice(
        root,
        phase,
        "    for i in 0..c.writes.len() {",
        """    let begin = std.perf.now_ns()
    for i in 0..c.writes.len() {""",
    )
    splice(
        root,
        phase,
        "    if c.moves.is_empty() { return }",
        """    let written = std.perf.now_ns()
    w.timing.write += written - begin
    if c.moves.is_empty() { return }""",
    )
    splice(
        root,
        phase,
        "    if ok { w.apply_changes(c) }",
        """    if ok {
        let prior = w.timing.write
        let committing = std.perf.now_ns()
        w.apply_changes(c)
        if !c.moves.is_empty() {
            w.timing.spatial += std.perf.now_ns() - committing - (w.timing.write - prior)
        }
    }""",
    )
    splice(
        root,
        alliance,
        "    select_pairs(w, mut model)",
        """    let begin = std.perf.now_ns()
    select_pairs(w, mut model)
    let selected = std.perf.now_ns()""",
    )
    splice(
        root,
        alliance,
        "    true\n}",
        """    w.timing.pairs += selected - begin
    w.timing.groups += std.perf.now_ns() - selected
    true
}""",
    )
    splice(
        root,
        "benchmarks/main.blood",
        "pub struct Sample {",
        "pub struct Sample { timing: simweft.Timing = simweft.Timing {},",
    )
    splice(
        root,
        "benchmarks/models.blood",
        "    .Some(sample(start, ready, advanced, advanced, check))",
        """    let result = sample(start, ready, advanced, advanced, check)
    result.timing = sim.world.timing
    .Some(result)""",
        count=3,
    )


def variant(output, transform=None, *, library=Path("simweft")):
    with TemporaryDirectory(dir=".work") as tmp:
        root = Path(tmp)
        # A historical library only needs to implement measure's dependencies.
        # Keep newer runners and experiments out of this disposable build.
        members = ["simweft", "models", "examples/claims", "benchmarks"]
        (root / "workspace.blood").write_text(
            f"Workspace {{ members: {json.dumps(members)} }}\n"
        )
        shutil.copytree(library, root / "simweft")
        for folder in members[1:]:
            shutil.copytree(
                folder, root / folder, ignore=shutil.ignore_patterns("replications")
            )
        if transform is not None:
            transform(root)
        subprocess.run(
            [
                "blood",
                "build",
                "measure.main",
                "--release",
                "-o",
                str(output.resolve()),
            ],
            cwd=root,
            check=True,
        )


def force_grid(root, incremental):
    """Select one implementation in a temporary build for crossover trials."""
    path = "simweft/phase.blood"
    source = (root / path).read_text()
    signature = source.index("priv fn incremental(")
    start = source.index("{", signature)
    end = source.index("\n}", start) + 2
    splice(root, path, source[start:end], "{ true }" if incremental else "{ false }")
