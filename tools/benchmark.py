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
from verify import MODELS as SCENARIOS

SLOTS = 262144
ROUNDS = 16
LAYOUTS = ("records", "columns", "sparse", "removed")
MODELS = (("wealth", 256, 64, 1), ("alliance", 64, 64, 1), ("claims", 256, 64, 1))


def checksum(case, native):
    name, n, rounds, stride = case
    if name in LAYOUTS:
        # Independent scalar prediction, including the speed field read by lookup.
        return sum(
            i + i % 1024 + (rounds + 1) * (1 + i % 7) + i // 1024 + i % 23 + i % 11
            for i in range(stride, n + 1, stride)
        )
    model = SCENARIOS.index(name)
    final = json.loads(native.run(model, 42, n, rounds).splitlines()[-1])
    if name == "wealth":
        return sum(a["id"] * (a["cell"] + 16 * a["coins"]) for a in final["agents"])
    if name == "claims":
        return sum(
            a["id"] * (a["cell"] if a["wins"] is None else a["wins"])
            for a in final["agents"]
        )
    return sum(
        a["id"] * (a["power"] + a["position"] + a["level"]) for a in final["agents"]
    )


def sample(case, expected, binary=".work/measure", *, limit_mib=None):
    command = [
        "/usr/bin/time",
        "-f",
        "%M",
        str(Path(binary).resolve()),
        *map(str, case),
    ]
    if limit_mib is not None:
        # Limit the child, leaving the machine and caller untouched.
        command = ["prlimit", "--core=0", f"--as={limit_mib * 1024**2}", "--", *command]
    # A timeout on the time(1) wrapper alone would leave its child running.
    command = ["timeout", "--kill-after=2s", "90s", *command]
    run = subprocess.run(command, check=False, capture_output=True, text=True)
    if run.returncode == 124:
        raise subprocess.TimeoutExpired(command, 90)
    if run.returncode and limit_mib is not None and "arena_out_of_memory" in run.stderr:
        raise MemoryError(f"Blood exhausted the {limit_mib} MiB address-space limit")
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
    if "timing" in raw:
        result.update({f"{name}_ns": value for name, value in raw["timing"].items()})
    return result


def version(*cmd):
    return subprocess.check_output(cmd, text=True).splitlines()[0]


def binary_digest(binary):
    return hashlib.sha256(Path(binary).read_bytes()).hexdigest()


def environment(trials, binary=".work/measure"):
    cpu = next(
        line.split(":", 1)[1].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    return {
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
        "trials": trials,
        "binary_sha256": binary_digest(binary),
        "workloads": [],
    }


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

    report = environment(args.trials)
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
