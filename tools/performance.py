"""Profile a disposable instrumented build or compare uninstrumented releases."""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from benchmark import MODELS, binary_digest, checksum, environment, sample
from diagnostics import instrument, variant
from native import Native

M0 = "81d91173e0ccca8c5d85be0becdf3345f555a2c2"
CURRENT = Path(".work/measure")
# Final checksums at seed 42, beyond the 64-step trace limit. Recorded from
# M0 and M1 (claims first appeared in M1) before engine optimization.
LONG = {"wealth": 741726, "alliance": 23388206648581028, "claims": 35068}
TARGETS = {"wealth": ("m0", 1.25), "alliance": ("m0", 1.10), "claims": ("m1", 1.0)}


def release_from_git(revision, out):
    # Extract just Blood sources. Never change the working tree or index.
    with TemporaryDirectory(dir=".work") as tmp:
        root = Path(tmp)
        paths = subprocess.check_output(
            ["git", "ls-tree", "--full-tree", "-r", "--name-only", revision], text=True
        )
        for name in paths.splitlines():
            if name.endswith(".blood"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(
                    subprocess.check_output(["git", "show", f"{revision}:{name}"])
                )
        subprocess.run(
            ["blood", "build", "measure.main", "--release", "-o", str(out.resolve())],
            cwd=root,
            check=True,
        )


def binaries(args):
    if args.command == "profile":
        profiled = Path(".work/measure-profile")
        variant(profiled, instrument)
        return {"profile": profiled, "current": CURRENT}
    result = {}
    for label, path in (("m0", args.m0), ("m1", args.m1)):
        if path is None:
            path = Path(f".work/{label}/measure")
            if (
                not path.exists()
                and label == "m0"
                and shutil.which("git")
                and subprocess.run(
                    ["git", "cat-file", "-e", M0], capture_output=True, check=False
                ).returncode
                == 0
            ):
                path = Path(".work/measure-m0")
                release_from_git(M0, path)
            if not path.exists():
                print(
                    f"{label} unavailable. Supply --{label} PATH for a live comparison."
                )
                continue
        if not path.is_file() or not os.access(path, os.X_OK):
            raise SystemExit(f"Missing or non-executable {label} benchmark at {path}")
        result[label] = path.resolve()
    return {**result, "current": CURRENT}


def stats(runs):
    fields = {key: median(r[key] for r in runs) for key in runs[0]}
    ordered = sorted(r["update_ns"] for r in runs)
    return {
        "median": fields,
        "p10_ns": ordered[round((len(ordered) - 1) * 0.1)],
        "p90_ns": ordered[round((len(ordered) - 1) * 0.9)],
        "samples": runs,
    }


def measure(case, expected, programs, trials):
    name, n, steps, _ = case
    # Rotate the first process to spread variation from load and CPU clocks.
    keys = [k for k in programs if not (k == "m0" and name == "claims")]
    runs = {key: [] for key in keys}
    if steps == 1024:
        keys.append("steady")
        runs["steady"] = []
    for trial in range(trials + 1):
        shift = trial % len(keys)
        for key in keys[shift:] + keys[:shift]:
            if key == "steady":
                # Time the second half of the same 1024 steps. Initialization
                # for this variant includes the first 512 steps.
                result = sample((name, n, 512, 1, 512), expected, CURRENT)
            else:
                result = sample(case, expected, programs[key])
            if trial:
                runs[key].append(result)
    row = {
        "model": name,
        "population": n,
        "steps": steps,
        "seed": 42,
        "checksum": expected,
    }
    row["measurements"] = data = {k: stats(v) for k, v in runs.items()}
    for key in keys:
        m = data[key]["median"]
        duration = 512 if key == "steady" else steps
        data[key]["measured_steps"] = duration
        data[key]["steps_per_second"] = round(duration * 1e9 / m["update_ns"], 2)
        print(
            f"{name:9} {duration:4} {key:8} {m['update_ns'] / 1e6:9.3f} ms "
            f"{m['update_calls']:6} calls {m['update_bytes']:10} bytes"
        )
        if key == "steady":
            data[key]["warmup_steps"] = 512
            data[key]["allocation_free"] = all(
                r["update_calls"] == r["update_bytes"] == 0 for r in runs[key]
            )
            if not data[key]["allocation_free"]:
                print("  Steady-state allocations detected in at least one trial")
        if key == "profile":
            print(
                "  "
                + "  ".join(
                    f"{field} {m[field + '_ns'] / 1e6:.3f} ms"
                    for field in (
                        "propose",
                        "resolve",
                        "validate",
                        "write",
                        "spatial",
                        "pairs",
                        "groups",
                    )
                    if m[field + "_ns"]
                )
            )
    baseline, limit = TARGETS[name]
    if baseline in data:
        ratio = (
            data["current"]["median"]["update_ns"]
            / data[baseline]["median"]["update_ns"]
        )
        row["target"] = {
            "reference": baseline,
            "limit": limit,
            "ratio": ratio,
            "met": ratio <= limit,
        }
        print(f"  {ratio:.3f}x {baseline}, advisory target <= {limit:.2f}x")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    profile = commands.add_parser("profile")
    profile.add_argument("--steps", type=int, choices=(64, 1024), default=1024)
    compare = commands.add_parser("compare-bench")
    compare.add_argument("--m0", type=Path, help="M0 measure.main release executable")
    compare.add_argument("--m1", type=Path, help="M1 measure.main release executable")
    for cmd, default in ((profile, 9), (compare, 21)):
        cmd.add_argument("--trials", type=int, default=default)
        cmd.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.trials <= 101:
        parser.error("trials must be in 1..101")
    programs = binaries(args)
    control = Native()
    report = environment(args.trials)
    report["binaries"] = {key: binary_digest(path) for key, path in programs.items()}
    for steps in [args.steps] if args.command == "profile" else [64, 1024]:
        for name, n, _, stride in MODELS:
            case = name, n, steps, stride
            expected = checksum(case, control) if steps == 64 else LONG[name]
            row = measure(case, expected, programs, args.trials)
            report["workloads"].append(row)
    out = args.output or Path(f".work/{args.command}.json")
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
