"""Check sweep output against standalone experiments and independent model controls."""

import itertools
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from experiment import MAX_U64, Prepared, encode
from experiment_host import NativeRunner
from native import Native
from verify import MODELS, same
from verify_experiments import check_queue, final, seed

EXAMPLES = Path("examples/sweeps")


def cases(spec):
    if "cases" in spec:
        yield from spec["cases"]
        return
    # Both bundled axes are unsigned integers. Expand in Python independently
    # of the mixed-radix indexing used by the Blood CLI.
    fields = sorted(spec["grid"])
    for values in itertools.product(*(spec["grid"][field] for field in fields)):
        params = dict(zip(fields, values, strict=True))
        yield {
            "case_id": ",".join(f"{k}={v}" for k, v in params.items()),
            "model": spec["model"],
            "model_version": spec["model_version"],
            "parameters": params,
        }


def expected_rows(spec, entries, target):
    runner, trace = NativeRunner(), Native()
    for entry in entries:
        config = {
            **{
                k: spec[k]
                for k in ("schema_version", "root_seed", "replications", "steps")
            },
            **{k: entry[k] for k in ("model", "model_version", "parameters")},
            "name": spec["name"] if "grid" in spec else entry["case_id"],
        }
        experiment = Prepared(config, runner)
        other = Prepared(config, target) if target else None
        for i in range(spec["replications"]):
            label = f"{entry['case_id']} ID {i}"
            row = experiment.one(i)
            actual_seed = seed(spec["root_seed"], i)
            same(str(actual_seed), row["seed"], label)
            if other:
                same(row, other.one(i), label + " Chromium")
            if config["model"] == "queue":
                same(check_queue(config, i), row, label)
            else:
                model = config["model"]
                history = trace.run(
                    MODELS.index(model),
                    actual_seed,
                    config["parameters"]["count"],
                    config["steps"],
                )
                same(
                    final(model, json.loads(history.splitlines()[-1])),
                    row["result"],
                    label,
                )
            yield dict(row, case_id=entry["case_id"], sweep_name=spec["name"])


def jsonl(rows):
    return "".join(encode(row) + "\n" for row in rows).encode()


def verify_examples(run, folder=EXAMPLES, target=None):
    for name, count, failures in [("queue", 900, 17), ("policies", 300, 0)]:
        path = folder / f"{name}.json"
        spec = json.loads(path.read_text())
        entries = list(cases(spec))
        summary = {
            "name": spec["name"],
            "cases": len(entries),
            "replications": 100,
            "simulations": count,
        }
        same(summary, json.loads(run("sweep", "validate", path)), name + " totals")
        same(jsonl(entries), run("sweep", "list", path), name + " case order")
        rows = list(expected_rows(spec, entries, target))
        same(count, len(rows), name + " rows")
        same(
            failures, sum(row["status"] == "failed" for row in rows), name + " failures"
        )
        data = run("sweep", "run", path, status=int(bool(failures)))
        if data != jsonl(rows):
            same(rows, list(map(json.loads, data.splitlines())), name)
            raise AssertionError(f"{name} encoding differs")
        if name == "policies":
            replay = [row for row in rows if row["replication_id"] == 17]
            same(
                [8, 7, 8],
                [row["result"]["zero_wealth_count"] for row in replay],
                "paired observation",
            )
            same(
                jsonl(replay),
                run("sweep", "run", path, "--replication", 17),
                "paired replay",
            )
        case = entries[-1]["case_id"]
        args = ("sweep", "run", path, "--case", case)
        selected = [row for row in rows if row["case_id"] == case]
        same(jsonl(selected[17:18]), run(*args, "--replication", 17), name + " one run")
        same(
            jsonl(selected[16:19]),
            run(*args, "--start", 16, "--limit", 3),
            name + " range",
        )
    print(
        "Sweeps matched 900 queue runs and 300 policy runs, including all 17 capacity failures"
    )


def command(*args, status=0):
    result = subprocess.run(
        [".work/bin/simweft", *map(str, args)],
        check=False,
        capture_output=True,
        timeout=120,
    )
    same(status, result.returncode, f"{args} {result.stderr!r}")
    return result.stdout


def paired(*args, status=0):
    native = command(*args, status=status)
    wasm = command(*args, "--backend", "wasm", status=status)
    if native != wasm:
        raise AssertionError(f"native/WASM sweep difference for {args}")
    return native


def check_shortcuts(run, work, experiments):
    args = ("--model", "wealth", "--vary", "count=16,32,64", "--replications", 3)
    saved = work / "small study.json"
    output = work / "results.jsonl"
    definition = run("sweep", "create", *args)
    same(b"", run("sweep", "create", *args, "--output", saved), "create to file")
    same(definition, saved.read_bytes(), "saved definition")
    same({"count": [16, 32, 64]}, json.loads(definition)["grid"], "one-line grid")
    batch = run("sweep", "run", *args)
    same(b"", run("sweep", "run", saved, "--output", output), "output file")
    same(batch, output.read_bytes(), "shortcut vs saved sweep")
    same(9, len(batch.splitlines()), "shortcut size")
    # A source experiment supplies fixed parameters and scientific settings.
    source = experiments / "queue.json"
    grid = json.loads(run("sweep", "create", source, "--vary", "capacity=16,32"))
    same({"initial": [3], "capacity": [16, 32]}, grid["grid"], "fixed fields")
    params = ("--model", "queue", "--vary", "initial=0,2", "--vary", "capacity=16,32")
    data = run("sweep", "run", *params)
    reordered = run("sweep", "run", *params[:2], *params[4:], *params[2:4])
    same(data, reordered, "axis reordering")
    larger = run(
        "sweep",
        "run",
        "--model",
        "queue",
        "--vary",
        "initial=2,3,0",
        "--vary",
        "capacity=32,16",
        "--replications",
        15,
    )
    indexed = {
        (r["case_id"], r["replication_id"]): r
        for r in map(json.loads, larger.splitlines())
    }
    for row in map(json.loads, data.splitlines()):
        same(
            dict(row, replications=15),
            indexed[row["case_id"], row["replication_id"]],
            "extended grid",
        )
    paths = [
        experiments / f"{model}.json" for model in ("wealth", "limited", "intervention")
    ]
    first = run("sweep", "run", *paths, "--replication", 17)
    second = run("sweep", "run", *reversed(paths), "--replication", 17)
    same(first.splitlines(), list(reversed(second.splitlines())), "named order")
    for path, raw in zip(paths, first.splitlines(), strict=True):
        row = json.loads(raw)
        same("comparison", row.pop("sweep_name"), "comparison name")
        same(path.stem, row.pop("case_id"), "case ID")
        same(
            json.loads(run("experiment", "run", path, "--replication", 17)),
            row,
            "paired file",
        )
    high = run(
        "sweep",
        "run",
        "--model",
        "queue",
        "--vary",
        f"capacity={MAX_U64}",
        "--seed",
        MAX_U64,
        "--steps",
        0,
        "--replications",
        MAX_U64,
        "--replication",
        MAX_U64 - 1,
    )
    row = json.loads(high)
    same(str(seed(MAX_U64, MAX_U64 - 1)), row["seed"], "full-width sweep seed")
    same(f"capacity={MAX_U64},initial=3", row["case_id"], "full-width case ID")
    print("One-line, saved, paired, extended and reordered sweeps agree")


def check_invalid(run, work):
    path = work / "invalid sweep.json"
    out = work / "keep.jsonl"
    out.write_bytes(b"previous results\n")
    grid = json.loads((EXAMPLES / "queue.json").read_text())
    named = json.loads((EXAMPLES / "policies.json").read_text())
    item = named["cases"][0]
    for spec in (
        dict(grid, extra=1),
        dict(grid, schema_version=2),
        dict(grid, replications=0),
        dict(grid, root_seed="01"),
        dict(grid, replications=MAX_U64),
        dict(grid, grid={}),
        dict(grid, grid={"initial": [0], "capacity": []}),
        dict(grid, grid={"initial": [1, 1], "capacity": [3]}),
        dict(grid, grid={"initial": 0, "capacity": [3]}),
        dict(grid, grid={"initial": [0, 4], "capacity": [2]}),
        dict(grid, grid={"initial": [0], "capacity": [2], "typo": [1]}),
        dict(grid, grid={str(i): [1, 2] for i in range(64)}),
        dict(named, grid=grid["grid"]),
        dict(named, cases=[]),
        dict(named, cases=[item, item]),
        dict(named, cases=[dict(item, case_id=" ")]),
        dict(named, cases=[dict(item, extra=1)]),
        dict(named, cases=[item, dict(item, case_id="bad", model_version="2")]),
    ):
        path.write_text(encode(spec))
        for action in ("create", "run"):
            data = run("sweep", action, path, "--output", out, status=2)
            same(b"", data, "no partial output")
            same(b"previous results\n", out.read_bytes(), "untouched results")
    path.write_text(encode(grid))
    for args in [
        (path, "--case", "0"),
        (path, "--replication", 100),
        (path, "--start", 98, "--limit", 3),
        (path, "--replication", 0, "--start", 0),
        (path, "--model", "queue"),
        ("--model", "wealth"),
        ("--model", "wealth", "--vary", "count="),
        ("--model", "wealth", "--vary", "count=2", "--vary", "count=3"),
        ("--model", "wealth", "--vary", "count=1,2.5"),
    ]:
        run("sweep", "run", *args, "--output", out, status=2)
        same(b"previous results\n", out.read_bytes(), "invalid selection")
    # An invalid later case must block even a request for a valid earlier case.
    path.write_text(encode(dict(grid, grid={"capacity": [1], "initial": [0, 2]})))
    run(
        "sweep",
        "run",
        path,
        "--case",
        "capacity=1,initial=0",
        "--output",
        out,
        status=2,
    )
    same(b"previous results\n", out.read_bytes(), "unselected invalid case")
    a, b = work / "a.json", work / "b.json"
    settings = json.loads(Path("examples/experiments/wealth.json").read_text())
    a.write_text(encode(settings))
    for changed in ({"root_seed": "43"}, {"replications": 99}, {"steps": 0}):
        b.write_text(encode(dict(settings, name="other", **changed)))
        run("sweep", "create", a, b, status=2)
    b.write_text(encode(dict(settings, name="other", model="limited")))
    alias = work / "linked comparison input"
    alias.symlink_to(b.resolve())
    original = b.read_bytes()
    for action in ("create", "run"):
        run("sweep", action, a, b, "--output", alias, status=2)
        same(original, b.read_bytes(), "comparison input alias")
    print("Sweep validation protected previous results and all source files")


if __name__ == "__main__":
    verify_examples(paired)
    with TemporaryDirectory(dir=".work") as temp:
        check_shortcuts(paired, Path(temp), Path("examples/experiments"))
        check_invalid(command, Path(temp))
