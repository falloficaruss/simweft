"""Compare scheduled samples with full trajectories, a scalar queue and final-only runs."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from experiment import MAX_U64, encode, registry
from experiment_host import NativeRunner
from native import Native
from verify import MODELS, same
from verify_experiments import check_queue, final, seed
from verify_sweeps import command

EXAMPLES = Path("examples")


def control(trace, row, schedule):
    """Derive the projected samples from a separately initialized world."""
    model = row["model"]
    count = row["completed_steps"]
    if "at" in schedule:
        selected = set(schedule["at"])
    else:
        selected = set(range(schedule["every"], count + 1, schedule["every"]))
    if schedule.get("include_initial"):
        selected.add(0)
    base = {
        k: v
        for k, v in row.items()
        if k not in ("completed_steps", "status", "result", "error")
    }
    i = base["replication_id"]
    derived = seed(base["root_seed"], i)
    same(str(derived), base["seed"], "independent seed")
    if model != "queue":
        history = trace.run(
            MODELS.index(model), derived, base["parameters"]["count"], row["steps"]
        )
        frames = history.splitlines()
    for step in sorted(selected):
        if step > count or row.get("error", {}).get("code") == "initialization":
            continue
        if model == "queue":
            value = check_queue(dict(base, steps=step), i)["result"]
        else:
            value = final(model, json.loads(frames[step]))
        yield dict(base, step=step, time=10 * step, result=value)


def check_browser(browser, indexes, terminal, schedule, expected):
    # Keep arbitrary JSON and u64 arguments opaque across the JS boundary.
    def request(row):
        return [
            indexes[row["model"], row["model_version"]],
            row["root_seed"],
            str(row["replications"]),
            str(row["steps"]),
            str(row["replication_id"]),
            encode(row["parameters"]),
            encode(schedule),
        ]

    samples, result = browser(request(terminal))
    raw_fields = ("replication_id", "seed", "seed_algorithm", "step", "time", "result")
    same(
        [{k: item[k] for k in raw_fields} for item in expected],
        list(map(json.loads, samples)),
        "Chromium samples",
    )
    final_fields = (*raw_fields[:3], "completed_steps", "status", "result", "error")
    same(
        {k: terminal[k] for k in final_fields if k in terminal},
        json.loads(result),
        "Chromium final",
    )


def verify_series(run, work, examples=EXAMPLES, browser=None):
    trace = Native()
    indexes = {
        (v["model"], v["model_version"]): i
        for i, v in enumerate(registry(NativeRunner()))
    }
    samples = work / "observed series.jsonl"
    direct = {"at": [8, 1, 2, 5], "include_initial": True}
    periodic = {"every": 4, "include_initial": True}
    scenarios = [
        (
            (
                "experiment",
                "run",
                "--model",
                model,
                "--count",
                2,
                "--replications",
                3,
                "--steps",
                9,
                "--seed",
                MAX_U64,
            ),
            direct,
            0,
        )
        for model in MODELS
    ]
    scenarios += [
        (
            (
                "experiment",
                "run",
                "--model",
                "queue",
                "--steps",
                0,
                "--parameters",
                encode({"initial": 2**53 + 1, "capacity": MAX_U64}),
                "--replications",
                MAX_U64,
                "--replication",
                MAX_U64 - 1,
            ),
            {"at": [0]},
            0,
        ),
        (
            (
                "experiment",
                "run",
                "--model",
                "queue",
                "--steps",
                2,
                "--parameters",
                '{"capacity":1,"initial":0}',
                "--replications",
                4,
            ),
            {"every": 1, "include_initial": True},
            1,
        ),
        (("sweep", "run", examples / "sweeps/queue.json"), periodic, 1),
        (("sweep", "run", examples / "sweeps/policies.json"), direct, 0),
    ]
    runs = records = 0
    for args, schedule, status in scenarios:
        flags = (
            ["--every", schedule["every"]]
            if "every" in schedule
            else ["--at", ",".join(map(str, schedule["at"]))]
        )
        if schedule.get("include_initial"):
            flags.append("--include-initial")
        original = run(*args, status=status)
        with_samples = run(*args, *flags, "--samples", samples, status=status)
        if with_samples != original:
            raise AssertionError(f"sampling changed terminal records for {args}")
        with samples.open("rb") as stream:
            for raw in original.splitlines():
                terminal = json.loads(raw)
                expected = list(control(trace, terminal, schedule))
                if browser:
                    check_browser(browser, indexes, terminal, schedule, expected)
                for row in expected:
                    same(
                        (encode(row) + "\n").encode(),
                        stream.readline(),
                        f"sample {records}",
                    )
                    records += 1
                runs += 1
            same(b"", stream.readline(), "unexpected sample after last requested step")
    print(f"Matched {records} scheduled observations across {runs} replications")


def verify_replay(run, work):
    path, series = work / "saved.json", work / "series.jsonl"
    final_rows = work / "final.jsonl"
    base = ("--model", "wealth", "--steps", 19, "--replications", 5)
    flags = ("--every", 5, "--include-initial")
    fixed = run("experiment", "validate", *base, *flags)
    path.write_bytes(fixed)
    options = {"every": 5, "include_initial": True}
    same(options, json.loads(fixed)["observations"], "reusable experiment")
    run("experiment", "run", path, "--samples", series, "--output", final_rows)
    same(run("experiment", "run", *base), final_rows.read_bytes(), "unsampled finals")
    same(20, len(series.read_bytes().splitlines()), "saved schedule")
    varied = run("sweep", "create", path, "--vary", "count=8,32")
    same(options, json.loads(varied)["observations"], "inherited grid schedule")

    other = work / "other.json"
    other.write_text(encode(dict(json.loads(fixed), name="limited", model="limited")))
    paired = run("sweep", "create", path, other)
    same(options, json.loads(paired)["observations"], "inherited named schedule")
    settings = json.loads(other.read_bytes())
    settings["observations"] = {"every": 6}
    other.write_text(encode(settings))
    run("sweep", "create", path, other, status=2)

    path.write_bytes(varied)
    summary = json.loads(run("sweep", "validate", path))
    same(4, summary["samples_per_replication"], "predicted length")
    same(40, summary["samples"], "predicted total")
    args = ("sweep", "run", path, "--samples", series)
    run(*args)
    rows = series.read_bytes().splitlines(keepends=True)
    same(40, len(rows), "saved grid")
    run(*args, "--case", "count=32", "--start", 2, "--limit", 2)
    same(b"".join(rows[28:36]), series.read_bytes(), "sweep range")
    run(*args, "--replication", 4)
    same(b"".join(rows[16:20] + rows[36:]), series.read_bytes(), "paired replay")
    single = run(
        "sweep",
        "run",
        path,
        "--samples",
        "-",
        "--output",
        final_rows,
        "--case",
        "count=8",
        "--replication",
        4,
    )
    same(b"".join(rows[16:20]), single, "sample stdout")
    same(1, len(final_rows.read_bytes().splitlines()), "single replay")
    print("Saved experiments, inherited schedules, ranges and paired replay matched")


def verify_rejections(run, work):
    source = work / "schedule.json"
    spec = json.loads(run("experiment", "validate", "--model", "queue"))
    results, samples = work / "preserve.jsonl", work / "previous.jsonl"
    results.write_bytes(b"previous results\n")
    samples.write_bytes(b"previous samples\n")
    args = ("experiment", "run", source)
    for invalid in [
        None,
        False,
        {},
        {"every": 0},
        {"every": 1.0},
        {"every": True},
        {"every": 1, "at": [2]},
        {"include_initial": True},
        {"every": 5, "extra": 1},
        {"every": 2, "include_initial": 1},
        {"at": []},
        {"at": [1, 2, 1]},
        {"at": [17]},
        {"at": [None]},
        {"at": ["1"]},
        {"at": [-1]},
    ]:
        source.write_text(encode(dict(spec, observations=invalid)))
        run(*args, "--output", results, "--samples", samples, status=2)
    source.write_text(encode(spec))
    for flags in [
        (),
        ("--every", 0),
        ("--every", 1, "--at", 1),
        ("--at", "1,2,"),
        ("--at", "1,2,1"),
        ("--include-initial",),
        ("--at", "17"),
    ]:
        run(*args, *flags, "--samples", samples, "--output", results, status=2)
    run(
        "experiment",
        "validate",
        "--model",
        "wealth",
        "--replications",
        MAX_U64,
        "--every",
        1,
        status=2,
    )
    source.write_text(encode(dict(spec, observations={"every": 2})))
    run(*args, "--output", results, status=2)
    run(*args, "--at", 1, "--samples", samples, "--output", results, status=2)
    run(*args, "--samples", "-", status=2)
    run(
        *args,
        "--output",
        results,
        "--samples",
        work / "nonexistent" / "samples",
        status=1,
    )
    link = work / "definition alias"
    link.symlink_to(source.resolve())
    alias = work / "same results"
    alias.hardlink_to(results)
    for destination in (source, link, results, alias):
        run(*args, "--output", results, "--samples", destination, status=2)
    same(
        dict(spec, observations={"every": 2}),
        json.loads(source.read_bytes()),
        "preserved source",
    )
    same(b"previous results\n", results.read_bytes(), "preserved results")
    same(b"previous samples\n", samples.read_bytes(), "preserved observations")
    # Include the study metadata in the limit. Derive the exact boundary from
    # an ordinary row, excluding the JSON Lines delimiter.
    study = dict(spec, observations={"every": 1}, steps=1, replications=1)
    source.write_text(encode(study))
    run(*args, "--samples", samples)
    cap = 1024 * 1024
    study["name"] += "x" * (cap + 1 - samples.stat().st_size)
    source.write_text(encode(study))
    run(*args, "--samples", samples)
    same(cap + 1, samples.stat().st_size, "one MiB sample plus newline")
    study["name"] += "x"
    source.write_text(encode(study))
    same(b"", run(*args, "--samples", samples, status=1), "no final on overflow")
    same(b"", samples.read_bytes(), "no partial oversized sample")
    # Fail the first write while the WASM child can still be filling its pipe.
    run(
        "experiment",
        "run",
        "--model",
        "claims",
        "--count",
        2,
        "--steps",
        100000,
        "--every",
        1,
        "--samples",
        "/dev/full",
        status=1,
    )
    print(
        "Invalid schedules and aliases preserved both outputs. Sink failure stopped the run"
    )


def verify_observations(run, work, examples=EXAMPLES):
    verify_series(run, work, examples)
    verify_replay(run, work)
    verify_rejections(run, work)


if __name__ == "__main__":
    for backend in ("native", "wasm"):
        with TemporaryDirectory(dir=".work") as temp:
            verify_observations(
                lambda *args, status=0, backend=backend: command(
                    *args, "--backend", backend, status=status
                ),
                Path(temp).resolve(),
            )
