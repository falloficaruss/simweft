"""Compare real native, WASM and (optionally) Mesa simulation trajectories."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

from native import Native

MODELS = ("wealth", "limited", "alliance", "intervention")
MAX_SEED = (1 << 64) - 1


def cases(model):
    for seed in (0, 1, 42, 20261228, MAX_SEED):
        yield (model, seed, 32, 16)
    yield (model, 12345, 1, 2)
    yield (model, 91, 64 if model == 2 else 256, 64)
    yield (model, 7, 3, 0)
    # Small and uneven populations exercise odd pairing, partially occupied
    # cells and seeds that would lose precision through a JS Number.
    for n in (2, 3, 5, 6, 7, 8, 11, 13, 17, 19, 21, 23, 29, 31, 40, 63):
        yield (model, 2**53 + n, n, 8)


def encode_requests(requests):
    return [[m, str(seed), n, steps, int(rev)] for m, seed, n, steps, rev in requests]


def wasm(*requests):
    return subprocess.run(
        ["node", "tools/wasm.mjs"],
        input=json.dumps(encode_requests(requests)).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=120,
    ).stdout


def wasm_runs(model, runner):
    """Run many different worlds in one instance to catch retained state."""
    scenarios = list(cases(model))
    requests = [(*case, reverse) for case in scenarios for reverse in (0, 0, 1)]
    lines = runner(*requests).splitlines(keepends=True)
    expected = sum(3 * (steps + 1) for _, _, _, steps in scenarios)
    same(expected, len(lines), f"{MODELS[model]} WASM frame count")
    start = 0
    for case in scenarios:
        width = case[3] + 1
        variants = []
        for _ in range(3):
            variants.append(b"".join(lines[start : start + width]))
            start += width
        yield case, variants


def same(expected, actual, path):
    """Raise on the first differing field including the step and zero-based row."""
    if type(expected) is type(actual):
        if isinstance(expected, list):
            for i, (a, b) in enumerate(zip(expected, actual)):
                same(a, b, f"{path}[{i}]")
            same(len(expected), len(actual), path + ".length")
            return
        if isinstance(expected, dict):
            for key in expected:
                if key not in actual:
                    raise AssertionError(f"{path}.{key} missing from candidate")
                same(expected[key], actual[key], f"{path}.{key}")
            for key in actual:
                if key not in expected:
                    raise AssertionError(f"{path}.{key} unexpected field")
            return
        if expected == actual:
            return
    raise AssertionError(f"{path} expected {expected!r}, got {actual!r}")


def compare(reference, candidate, label):
    for i, (a, b) in enumerate(zip(reference, candidate)):
        same(a, b, f"{label} step {i}")
    same(len(reference), len(candidate), f"{label} frame count")


def validate(frames, case):
    model, seed, count, steps = case
    same(steps + 1, len(frames), "frame count")
    for i, frame in enumerate(frames):
        tag = f"step {i}"
        same(seed, frame["seed"], tag + " seed")
        serial = i + 1 + int(model == 3)
        tick = {
            "time": 10 * (i + 1),
            "priority": 0,
            "order": 1 if i == 0 else serial,
            "token": 1,
            "interval": 10,
            "kind": "Tick",
        }
        pending = [tick]
        if model == 3 and i < 2:
            pending.append(
                {
                    "time": 15,
                    "priority": 0,
                    "order": 2,
                    "token": 2,
                    "interval": 0,
                    "kind": {"Signal": {"0": 1}},
                }
            )
            pending.sort(key=lambda ev: ev["time"])
        same(
            {"step": i, "time": 10 * i, "serial": serial, "pending": pending},
            frame["clock"],
            tag + " clock",
        )
        agents = frame["agents"]
        same(list(range(1, len(agents) + 1)), [a["id"] for a in agents], tag + " IDs")
        same(len(agents) + 1, frame["next_id"], tag + " next_id")
        if model != 2:
            limited = model == 1 or (model == 3 and i >= 2)
            same("one" if limited else "all", frame["rule"], tag + " policy")
            same(count, len(agents), tag + " population")
            same(count, sum(a["coins"] for a in agents), tag + " total wealth")
            if any(a["coins"] < 0 or not 0 <= a["cell"] < 16 for a in agents):
                raise AssertionError(f"{tag} invalid wallet or location")
        else:
            same(count, sum(a["level"] == 0 for a in agents), tag + " founders")
            edges = frame["edges"]
            same(2 * (len(agents) - count), len(edges), tag + " membership count")
            same(
                sorted(edges, key=lambda e: (e["member"], e["group"], e["relation"])),
                edges,
                tag + " canonical membership order",
            )
            if len({e["member"] for e in edges}) != len(edges):
                raise AssertionError(f"{tag} a party joined competing alliances")
            for edge in edges:
                same("member", edge["relation"], tag + " relation")
                if not (1 <= edge["member"] < edge["group"] <= len(agents)):
                    raise AssertionError(f"{tag} invalid membership {edge}")
            for founder in agents[:count]:
                same(0, founder["level"], tag + " founder level")
                same("", founder["name"], tag + " founder name")
                if not 0 <= founder["position"] <= 16 or not (
                    1 <= founder["power"] // 80**6 <= 8
                    and founder["power"] % 80**6 == 0
                ):
                    raise AssertionError(f"{tag} invalid founder {founder}")
            for group in agents[count:]:
                members = [e["member"] for e in edges if e["group"] == group["id"]]
                same(2, len(members), tag + " pair size")
                a, b = [agents[member - 1] for member in members]
                pos = 16 - abs(a["position"] - b["position"])
                same(a["level"] + 1, group["level"], tag + " level")
                same(a["level"], b["level"], tag + " common level")
                same(pos, group["position"], tag + " position")
                name = f"MetaAgentLevel{group['level']}_{a['id']}_{b['id']}"
                same(name, group["name"], tag + " group name")
                if group["power"] <= a["power"] + b["power"]:
                    raise AssertionError(f"{tag} unprofitable alliance {group['id']}")
                same(
                    (a["power"] + b["power"]) * 6 * pos,
                    group["power"] * 80,
                    tag + " exact utility",
                )


def verify(mesa=False, runner=wasm):
    if mesa:
        import mesa_reference

        if root := os.getenv("MESA_ROOT"):
            same(
                (Path(root) / "mesa/__init__.py").resolve(),
                Path(mesa_reference.mesa.__file__).resolve(),
                "Mesa control module",
            )
        print(
            f"Mesa {mesa_reference.mesa.__version__} from {mesa_reference.mesa.__file__}"
        )
    native = Native()
    summary = {}
    for model, name in enumerate(MODELS):
        digest = hashlib.sha256()
        frame_count = 0
        for case, variants in wasm_runs(model, runner):
            label = f"{name} seed={case[1]} n={case[2]}"
            raw = native.run(*case)
            frames = [json.loads(line) for line in raw.splitlines()]
            validate(frames, case)
            for variant, data in [
                ("native repeat", native.run(*case)),
                ("native reverse", native.run(*case, True)),
                ("WASM", variants[0]),
                ("WASM repeat", variants[1]),
                ("WASM reverse", variants[2]),
            ]:
                if raw != data:
                    compare(
                        frames,
                        list(map(json.loads, data.splitlines())),
                        f"{label} {variant}",
                    )
                    raise AssertionError(f"{label} {variant} differs in byte encoding")
            if mesa:
                control = list(mesa_reference.frames(*case))
                keys = ("agents", "edges") if model == 2 else ("agents", "rule")
                observations = [{k: frame[k] for k in keys} for frame in frames]
                compare(control, observations, f"{label} Mesa vs Blood")
            if model == 0 and case[1] == 42:
                self_test(frames)
            frame_count += len(frames)
            digest.update(raw)
        summary[name] = {"frames": frame_count, "sha256": digest.hexdigest()}
        print(f"{name:10} {frame_count} frames   {digest.hexdigest()}")
    expected = Path("tests/trajectories.json")
    same(json.loads(expected.read_text()), summary, "trajectory fingerprints")
    Path(".work/trajectories.json").write_text(json.dumps(summary, indent=2) + "\n")


def self_test(frames):
    bad = deepcopy(frames)
    bad[3]["agents"][0]["coins"] += 1
    try:
        compare(frames, bad, "injected")
    except AssertionError as exc:
        if not str(exc).startswith("injected step 3.agents[0].coins "):
            raise
        print(f"Expected diagnostic — {exc}")
    else:
        raise AssertionError("divergence went unnoticed")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify")
    commands.add_parser("mesa")
    run = commands.add_parser("run")
    run.add_argument("model", choices=MODELS)
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--count", type=int, default=32)
    run.add_argument("--steps", type=int, default=16)
    run.add_argument("--reverse", action="store_true")
    run.add_argument("--backend", choices=("native", "wasm"), default="native")
    diff = commands.add_parser("compare")
    diff.add_argument("files", nargs=2, type=Path)
    args = parser.parse_args()
    if args.command == "compare":
        try:
            pair = [
                list(map(json.loads, p.read_bytes().splitlines())) for p in args.files
            ]
            for frames in pair:
                if not frames:
                    parser.error("an empty file is not a trajectory")
                for i, frame in enumerate(frames):
                    if (
                        not isinstance(frame, dict)
                        or not isinstance(frame.get("agents"), list)
                        or not isinstance(frame.get("clock"), dict)
                        or frame.get("clock", {}).get("step") != i
                    ):
                        parser.error(f"expected a Simweft snapshot at step {i}")
            compare(*pair, "comparison")
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        except AssertionError as exc:
            sys.exit(str(exc))
        print("Trajectories match")
    elif args.command == "run":
        model = MODELS.index(args.model)
        limit = 64 if model == 2 else 256
        if (
            not 0 <= args.seed <= MAX_SEED
            or not 1 <= args.count <= limit
            or not 0 <= args.steps <= 64
        ):
            parser.error(f"require u64 seed, count 1..{limit}, steps 0..64")
        req = (model, args.seed, args.count, args.steps, args.reverse)
        data = Native().run(*req) if args.backend == "native" else wasm(req)
        sys.stdout.buffer.write(data)
    else:
        verify(args.command == "mesa")


if __name__ == "__main__":
    main()
