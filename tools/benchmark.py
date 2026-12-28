"""Interleaved native trials. Validate every sample before reporting a median."""

import argparse
import hashlib
import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from native import Native

SLOTS = 262144
ROUNDS = 16
LAYOUTS = ("records", "columns", "sparse", "removed")
MODELS = (("wealth", 256, 64, 1), ("alliance", 64, 64, 1))


def checksum(case, native):
    name, n, rounds, stride = case
    if name in LAYOUTS:
        # Independent scalar prediction, including the speed field read by lookup.
        return sum(
            i + i % 1024 + (rounds + 1) * (1 + i % 7) + i // 1024 + i % 23 + i % 11
            for i in range(stride, n + 1, stride)
        )
    model = 0 if name == "wealth" else 2
    final = json.loads(native.run(model, 42, n, rounds).splitlines()[-1])
    if name == "wealth":
        return sum(a["id"] * (a["cell"] + 16 * a["coins"]) for a in final["agents"])
    return sum(
        a["id"] * (a["power"] + a["position"] + a["level"]) for a in final["agents"]
    )


def sample(case, expected):
    command = ["/usr/bin/time", "-f", "%M", ".work/measure", *map(str, case)]
    run = subprocess.run(
        command, check=False, capture_output=True, text=True, timeout=90
    )
    if run.returncode:
        raise RuntimeError(f"{case} failed ({run.returncode}) {run.stderr}")
    raw = json.loads(run.stdout)
    if raw["checksum"] != expected:
        raise AssertionError(f"{case} checksum {raw['checksum']} != {expected}")
    result = {"peak_kib": int(run.stderr)}
    for phase in ("init", "update", "lookup"):
        for field, value in raw[phase].items():
            result[f"{phase}_{field}"] = value
    if (
        min(
            result["init_ns"],
            result["update_ns"],
            result["peak_kib"],
            result["init_calls"],
        )
        <= 0
    ):
        raise RuntimeError(f"missing measurements for {case}")
    return result


def version(*cmd):
    return subprocess.check_output(cmd, text=True).splitlines()[0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=9)
    args = parser.parse_args()
    if not 1 <= args.trials <= 101:
        parser.error("trials must be in 1..101")
    groups = [
        [(name, SLOTS, ROUNDS, 1) for name in LAYOUTS if name != "removed"],
        [(name, SLOTS, ROUNDS, 4) for name in LAYOUTS],
        list(MODELS),
    ]
    cases = [case for group in groups for case in group]
    native = Native()
    expected = {c: checksum(c, native) for c in cases}
    runs = {c: [] for c in cases}
    for trial in range(args.trials + 1):
        for group in groups:
            shift = trial % len(group)
            for c in group[shift:] + group[:shift]:
                result = sample(c, expected[c])
                if trial:
                    runs[c].append(result)

    cpu = next(
        line.split(":", 1)[1].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    report = {
        "utc": datetime.now(UTC).isoformat(),
        "cpu": cpu,
        "os": platform.system(),
        "distribution": platform.freedesktop_os_release().get("PRETTY_NAME"),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "blood": version("blood", "--version"),
        "build": "blood build measure.main --release",
        "clang": version("clang", "--version"),
        "lld": version("wasm-ld", "--version"),
        "node": version("node", "--version"),
        "python": platform.python_version(),
        "warmups_per_case": 1,
        "trials": args.trials,
        "binary_sha256": hashlib.sha256(Path(".work/measure").read_bytes()).hexdigest(),
        "workloads": [],
    }
    print(
        "workload     slots  live    init ms  update ms  lookup ms  peak KiB  calls  alloc bytes      steps/s"
    )
    for case in cases:
        name, n, rounds, stride = case
        values = runs[case]
        m = {k: median(v[k] for v in values) for k in values[0]}
        m["steps_per_second"] = round(rounds * 1e9 / m["update_ns"], 2)
        calls = sum(m[f"{p}_calls"] for p in ("init", "update", "lookup"))
        size = sum(m[f"{p}_bytes"] for p in ("init", "update", "lookup"))
        report["workloads"].append(
            {
                "name": name,
                "count": n,
                "rounds": rounds,
                "stride": stride,
                "seed": 42 if name not in LAYOUTS else None,
                "checksum": expected[case],
                "median": m,
                "samples": values,
            }
        )
        print(
            f"{name:10} {n:7}  {100 // stride:3}% {m['init_ns'] / 1e6:10.3f}"
            f" {m['update_ns'] / 1e6:10.3f} {m['lookup_ns'] / 1e6:10.3f}"
            f" {m['peak_kib']:9} {calls:6} {size:12} {m['steps_per_second']:12.1f}"
        )
    Path(".work/measurements.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
