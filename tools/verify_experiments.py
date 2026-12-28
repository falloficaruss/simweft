"""Check experiment records against standalone traces and independent controls."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from experiment import MAX_U64, Prepared, decode, encode, registry
from experiment_host import NativeRunner, open_runner
from native import Native
from verify import MODELS, same, validate, wasm

EXAMPLES = Path("examples/experiments")
GAMMA = 0x9E3779B97F4A7C15


def example(model):
    return decode((EXAMPLES / f"{model}.json").read_text())


def mix(value):
    x = (value + GAMMA) & MAX_U64
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & MAX_U64
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & MAX_U64
    return x ^ (x >> 31)


def seed(root, i):
    return mix(int(root) + i * GAMMA)


def final(model, frame):
    agents = frame["agents"]
    if model == "alliance":
        levels = [a["level"] for a in agents]
        return {
            "founder_count": levels.count(0),
            "alliance_count": len(agents) - levels.count(0),
            "maximum_level": max(levels),
        }
    if model == "claims":
        return {
            "west_wins": agents[0]["wins"],
            "east_wins": agents[1]["wins"],
            "winner_id": frame["accepted"],
        }
    coins = [a["coins"] for a in agents]
    return {
        "total_wealth": sum(coins),
        "zero_wealth_count": coins.count(0),
        "maximum_wealth": max(coins),
    }


def expected(spec, i):
    return {
        **spec,
        "replication_id": i,
        "seed": str(seed(spec["root_seed"], i)),
        "seed_algorithm": "simweft-seed-v1",
        "completed_steps": spec["steps"],
        "status": "ok",
    }


def check_traces(call, traces):
    native = Native()
    cases = []
    reference = []
    for index, model in enumerate(MODELS):
        for i, n, steps, root in [(0, 1, 0, 0), (17, 32, 16, 42), (99, 7, 64, MAX_U64)]:
            spec = dict(
                example(model),
                root_seed=str(root),
                parameters={"count": n},
                steps=steps,
            )
            case = (index, seed(root, i), n, steps)
            cases.append((*case, 0))
            trace = native.run(*case)
            reference.append(trace)
            frames = [json.loads(line) for line in trace.splitlines()]
            validate(frames, case)
            row = Prepared(spec, call).one(i)
            same(
                dict(expected(spec, i), result=final(model, frames[-1])),
                row,
                f"{model} ID {i}",
            )
    if b"".join(reference) != traces(*cases):
        raise AssertionError(
            "standalone experiment trajectories differ between targets"
        )
    return len(cases)


def check_queue(spec, i):
    # Scalar control with a single desk at ID 1 and draw purpose 1.
    row = expected(spec, i)
    waiting = spec["parameters"]["initial"]
    served = 0
    for tick in range(1, spec["steps"] + 1):
        served_now = int(waiting > 0)
        served += served_now
        key = mix(mix(mix(int(row["seed"])) ^ 1) ^ tick) ^ 1
        while mix(key) < (1 << 64) % 3:
            key += GAMMA
        waiting += mix(key) % 3 - served_now
        if waiting > spec["parameters"]["capacity"]:
            return dict(
                row,
                completed_steps=tick - 1,
                status="failed",
                error={"code": "step_rejected"},
            )
    return dict(row, result={"waiting": waiting, "served": served})


def check_batch(call):
    spec = dict(example("wealth"), steps=8, parameters={"count": 24})
    e = Prepared(spec, call)
    batch = [e.one(i) for i in range(100)]
    same(batch[17], Prepared(spec, call).one(17), "standalone replay")
    for i in [*reversed(range(100)), *((i * 37) % 100 for i in range(100))]:
        same(batch[i], e.one(i), f"reordered ID {i}")
    bigger = Prepared(dict(spec, replications=1000), call)
    for i in range(1000):
        row = bigger.one(i)
        same(str(seed(42, i)), row["seed"], f"seed {i}")
        if i < 100:
            same(dict(batch[i], replications=1000), row, f"extended ID {i}")
    for root in (0, 2**53 + 1, MAX_U64):
        large = dict(spec, root_seed=str(root), replications=MAX_U64, steps=0)
        run = Prepared(large, call)
        for i in (0, 2**53 + 1, MAX_U64 - 1):
            result = {"total_wealth": 24, "zero_wealth_count": 0, "maximum_wealth": 1}
            same(
                dict(expected(large, i), result=result),
                run.one(i),
                f"u64 root={root} ID={i}",
            )


def check_validation(call):
    spec = example("wealth")
    for changes in [
        {"model": "unknown"},
        {"model_version": "other"},
        {"parameters": {}},
        {"parameters": {"count": 0}},
        {"parameters": {"count": 257}},
        {"parameters": {"count": 2, "typo": 1}},
        {"parameters": {"count": -1}},
        {"parameters": {"count": 2.0}},
        {"parameters": {"count": True}},
        {"parameters": {"count": "4"}},
        {"model": "alliance", "parameters": {"count": 65}},
        {"model": "queue", "parameters": {"initial": 5, "capacity": 4}},
        {"model": "queue", "parameters": {"initial": 0, "capacity": 0}},
        {"steps": MAX_U64 // 10 + 1},
    ]:
        try:
            Prepared(dict(spec, **changes), call)
        except ValueError:
            continue
        raise AssertionError(f"accepted invalid settings {changes}")


def verify_experiments(target, traces=wasm):
    native = NativeRunner()
    rows = 0

    def call(request):
        nonlocal rows
        left = native(request)
        right = target(request)
        if left != right:
            same(json.loads(left), json.loads(right), f"runner {request}")
            raise AssertionError(f"runner bytes differ for {request}")
        if request and request[4] != str(MAX_U64):
            rows += 1
        return left

    registered = {(item["model"], item["model_version"]) for item in registry(call)}
    for model in (*MODELS, "queue"):
        if (model, "1") not in registered:
            raise AssertionError(f"missing model {model} v1")
        spec = example(model)
        row = Prepared(spec, call).one(17)
        same("ok", row["status"], model + " example")
        same(str(seed(42, 17)), row["seed"], model + " paired seed")
        if model == "wealth":
            same(
                {"total_wealth": 256, "zero_wealth_count": 101, "maximum_wealth": 7},
                row["result"],
                "documented 1024-step example",
            )
        if model == "queue":
            same(check_queue(spec, 17), row, "custom model example")
    check_validation(call)
    count = check_traces(call, traces)
    check_batch(call)
    for p in (
        {"initial": 0, "capacity": 1},
        {"initial": 3, "capacity": 32},
        {"initial": 2**53 + 1, "capacity": MAX_U64},
    ):
        spec = dict(example("queue"), parameters=p, steps=3)
        e = Prepared(spec, call)
        for i in range(20):
            same(check_queue(spec, i), e.one(i), f"queue {i}")
    print(
        f"Experiments matched {rows} records on both targets and {count} standalone trajectories"
    )


def cli(*args, status=0):
    result = subprocess.run(
        [sys.executable, "tools/experiment.py", *map(str, args)],
        check=False,
        capture_output=True,
        timeout=120,
    )
    if result.returncode != status:
        raise AssertionError(
            f"CLI {args} returned {result.returncode} {result.stderr!r}"
        )
    return result.stdout


def check_cli():
    same(cli("models"), cli("models", "--backend", "wasm"), "model catalog")
    for model in (*MODELS, "queue"):
        direct = json.loads(cli("validate", "--model", model))
        defaults = {"initial": 3, "capacity": 32} if model == "queue" else {"count": 32}
        same(defaults, direct["parameters"], model + " default parameters")
    with TemporaryDirectory(dir=".work") as tmp:
        path = Path(tmp) / "input.json"
        output = Path(tmp) / "result.jsonl"
        flags = [
            "--model",
            "wealth",
            "--count",
            "24",
            "--steps",
            "8",
            "--replications",
            "100",
        ]
        path.write_bytes(cli("validate", *flags))
        direct = cli("run", *flags)
        same(
            b"",
            cli("run", path, "--output", output, "--backend", "wasm"),
            "file output",
        )
        same(direct, output.read_bytes(), "direct vs file")
        lines = direct.splitlines(keepends=True)
        same(100, len(lines), "CLI row count")
        same(lines[17], cli("run", path, "--replication", 17), "CLI replay")
        same(
            b"".join(lines[17:21]),
            cli("run", path, "--start", 17, "--limit", 4),
            "CLI range",
        )
        # An invalid batch must not truncate the definition or previous results.
        original = path.read_bytes()
        for options in (
            ["--replication", 100],
            ["--steps", 0],
            ["--start", 99, "--limit", 2],
        ):
            same(
                b"",
                cli("run", path, *options, "--output", output, status=2),
                "invalid input",
            )
            same(direct, output.read_bytes(), "untouched output")
        alias = Path(tmp) / "alias.json"
        alias.symlink_to(path.name)
        cli("run", path, "--output", alias, status=2)
        same(original, path.read_bytes(), "untouched definition")
        path.write_text(encode(dict(example("wealth"), parameters={"count": 0})))
        same(b"", cli("run", path, "--output", output, status=2), "bad parameters")
        same(direct, output.read_bytes(), "untouched output")
        bad = dict(
            example("queue"),
            parameters={"initial": 0, "capacity": 1},
            steps=2,
            replications=10,
        )
        path.write_text(encode(bad))
        for backend in ("native", "wasm"):
            failed = cli("run", path, "--backend", backend, status=1)
            same(
                [check_queue(bad, i) for i in range(10)],
                [json.loads(line) for line in failed.splitlines()],
                "failure continuation",
            )
    print(
        "Experiment CLI matched direct and file runs, replay, ranges and failure records"
    )


if __name__ == "__main__":
    with open_runner("wasm") as node:
        verify_experiments(node)
    check_cli()
