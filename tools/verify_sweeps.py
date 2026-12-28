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
        summary = dict(
            name=spec["name"], cases=len(entries), replications=100, simulations=count
        )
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
        same(jsonl(rows[-83:-82]), run(*args, "--replication", 17), name + " one run")
        same(
            jsonl(rows[-84:-81]),
            run(*args, "--start", 16, "--limit", 3),
            name + " range",
        )
    print(
        "Sweeps matched 900 queue runs and 300 policy runs, including all 17 capacity failures"
    )


def command(*args, status=0):
    result = subprocess.run(
        [".work/bin/simweft", *map(str, args)], capture_output=True, timeout=120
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


if __name__ == "__main__":
    verify_examples(paired)
    with TemporaryDirectory(dir=".work") as temp:
        check_shortcuts(paired, Path(temp), Path("examples/experiments"))
