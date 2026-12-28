"""Exercise the extracted release with only system libraries and optional Node."""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from diagnostics import splice
from experiment import MAX_U64, Prepared, decode, encode, registry, selection
from experiment_host import NativeRunner
from native import Native
from verify import MODELS, maximum_count, same
from verify_observations import verify_rejections, verify_series
from verify_sweeps import check_invalid, check_shortcuts, verify_examples


class Installation:
    """Use an unrelated cwd. Only the WASM cases get a PATH containing Node."""

    def __init__(self, root, work):
        self.exe = root / "bin/simweft"
        self.work = work
        self.node_dir = work / "node only"
        self.node_dir.mkdir(exist_ok=True)
        if not (self.node_dir / "node").exists():
            node = shutil.which("node")
            if not node:
                raise RuntimeError("Node.js 18+ required to verify the WASM backend")
            (self.node_dir / "node").symlink_to(node)

    def run(
        self,
        *args,
        status=0,
        node=False,
        executable=None,
        error=None,
        notice=b"",
        stdout=subprocess.PIPE,
    ):
        env = {
            "PATH": str(self.node_dir if node else self.work / "no tools"),
            "HOME": str(self.work),
            "LC_ALL": "C.UTF-8",
        }
        result = subprocess.run(
            [executable or self.exe, *map(str, args)],
            cwd=self.work,
            env=env,
            stdout=stdout,
            stderr=subprocess.PIPE,
            check=False,
            timeout=120,
        )
        if result.returncode != status:
            raise AssertionError(
                f"{args} returned {result.returncode}: {result.stderr[:500]!r}"
            )
        if status and not result.stderr:
            raise AssertionError(f"missing diagnostic for {args}")
        if error and error.encode() not in result.stderr:
            raise AssertionError(
                f"expected {error!r} for {args}, got {result.stderr!r}"
            )
        if not status and result.stderr != notice:
            raise AssertionError(f"unexpected diagnostic for {args}: {result.stderr!r}")
        return result.stdout

    def paired(self, *args, status=0):
        native = self.run(*args, status=status)
        wasm = self.run(*args, "--backend", "wasm", status=status, node=True)
        if native != wasm:
            raise AssertionError(f"native and WASM output differ for {args}")
        return native


def unpack(archive, tmp):
    subprocess.run(
        ["sha256sum", "--check", "--strict", archive.name + ".sha256"],
        check=True,
        cwd=archive.parent,
    )
    subprocess.run(["tar", "-xzf", archive, "-C", tmp], check=True)
    root = tmp / "relocated Simweft"
    (tmp / archive.name.removesuffix(".tar.gz")).rename(root)
    subprocess.run(
        ["sha256sum", "--check", "--quiet", "--strict", "SHA256SUMS"],
        check=True,
        cwd=root,
    )
    listed = {
        s.split("  ", 1)[1] for s in (root / "SHA256SUMS").read_text().splitlines()
    }
    files = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}
    same(sorted(files - {"SHA256SUMS"}), sorted(listed), "checksum coverage")
    work = tmp / "independent working directory"
    work.mkdir()
    install = Installation(root, work)
    version = install.run("--version").decode().strip()
    same(f"simweft-{version}-linux-x86_64.tar.gz", archive.name, "archive version")
    elf = subprocess.check_output(["readelf", "-d", install.exe], text=True)
    needed = re.findall(r"\(NEEDED\).*?\[(.*?)\]", elf)
    if not set(needed) <= {"libc.so.6", "libm.so.6", "libgcc_s.so.1"} or re.search(
        r"\((RUNPATH|RPATH)\)", elf
    ):
        raise AssertionError(f"unexpected runtime dependencies\n{elf}")
    versions = subprocess.check_output(["readelf", "-V", install.exe], text=True)
    for major, minor in re.findall(r"GLIBC_(\d+)\.(\d+)", versions):
        if (int(major), int(minor)) > (2, 34):
            raise AssertionError(
                f"requires glibc {major}.{minor}, documented floor is 2.34"
            )
    print(
        f"Verified archive and checksums for Simweft {version}, shared libraries {needed}"
    )
    return install


def isolation(app):
    for cmd in [
        [],
        ["run"],
        ["compare"],
        ["experiment"],
        ["experiment", "models"],
        ["experiment", "validate"],
        ["experiment", "run"],
        ["sweep"],
        ["sweep", "create"],
        ["sweep", "validate"],
        ["sweep", "list"],
        ["sweep", "run"],
    ]:
        if b"Usage:" not in app.run(*cmd, "--help"):
            raise AssertionError(f"missing help for {cmd}")
    # The native binary must also work if the user copies just that file.
    single = app.work / "standalone" / "bin" / "simweft"
    single.parent.mkdir(parents=True)
    shutil.copy2(app.exe, single)
    link = app.work / "linked simweft"
    link.symlink_to(app.exe)
    for args in [
        ("run", "claims"),
        ("experiment", "models"),
        ("experiment", "run", "--model", "queue"),
        ("sweep", "run", "--model", "wealth", "--vary", "count=4,8"),
    ]:
        same(app.run(*args), app.run(*args, executable=single), "standalone executable")
        same(
            app.run(*args),
            app.run(*args, "--backend=wasm", executable=link, node=True),
            "locating companions through a symlink",
        )
        app.run(
            *args,
            "--backend",
            "wasm",
            executable=single,
            node=True,
            status=1,
            error="missing WASM companions",
        )
        app.run(*args, "--backend", "wasm", status=1, error="Node.js")
    print("Native commands work without companion files or tools on PATH")


def traces(app):
    reference = Native()
    for index, model in enumerate(MODELS):
        count = maximum_count(index)
        data = app.paired(
            "run",
            model,
            "--count",
            count,
            "--seed",
            MAX_U64,
            "--steps",
            64,
            "--reverse",
        )
        if reference.run(index, MAX_U64, count, 64, True) != data:
            raise AssertionError(f"trace regression for {model}")
    first = app.work / "reference trace.jsonl"
    second = app.work / "candidate trace.jsonl"
    first.write_bytes(app.run("run", "wealth", "--steps", 4))
    rows = list(map(json.loads, first.read_bytes().splitlines()))
    second.write_text("\n".join(encode(x) for x in rows))
    args = ("compare", first.name, second.name)
    same(b"Trajectories match\n", app.run(*args), "field order")
    rows[3]["agents"][0]["coins"] += 1
    second.write_text("\n".join(encode(x) for x in rows))
    app.run(*args, status=1, error="step 3.agents[0].coins")
    second.write_text(encode(rows[0]))
    app.run(*args, status=1, error="frame count")
    for bad in ("", "[]", "null", "{}", encode(rows[2]), "{"):
        second.write_text(bad)
        app.run(*args, status=2)
    for bad in (
        ["unknown"],
        ["wealth", "--count", 0],
        ["alliance", "--count", 65],
        ["claims", "--steps", 65],
        ["wealth", "--seed", MAX_U64 + 1],
        ["claims", "--backend", "other"],
    ):
        app.run("run", *bad, status=2)
    print(
        "Five full traces match the independent harness and compare locates the injected error"
    )


def experiments(app):
    native = NativeRunner()
    same(
        json.dumps(registry(native), indent=2).encode() + b"\n",
        app.paired("experiment", "models"),
        "model registry",
    )
    for model in (*MODELS, "queue"):
        path = Path("../relocated Simweft/examples/experiments") / f"{model}.json"
        spec = decode((app.work / path).read_text())
        same(
            (json.dumps(spec, indent=2) + "\n").encode(),
            app.paired("experiment", "validate", path),
            "saved definition",
        )
        reference = Prepared(spec, native)
        ids = selection(spec["replications"])
        rows = "".join(encode(reference.one(i)) + "\n" for i in ids).encode()
        output = app.paired("experiment", "run", path)
        same(rows, output, f"{model} M2.1 reference")
        lines = rows.splitlines(keepends=True)
        same(
            b"".join(lines[16:19]),
            app.paired("experiment", "run", path, "--start", 16, "--limit", 3),
            "selected range",
        )
        same(
            lines[17],
            app.run("experiment", "run", path, "--replication", 17),
            "isolated replay",
        )
    name = "\x7f\t測定 🌊"
    args = (
        "--model",
        "queue",
        "--name",
        name,
        "--parameters",
        encode({"initial": 2**53 + 1, "capacity": MAX_U64}),
        "--steps",
        0,
        "--root-seed",
        MAX_U64,
        "--replications",
        MAX_U64,
    )
    saved = app.paired("experiment", "validate", *args)
    spec = json.loads(saved)
    same((json.dumps(spec, indent=2) + "\n").encode(), saved, "Unicode validation")
    row = app.paired(
        "experiment", "run", *args, "--replication", MAX_U64 - 1, "--output", "-"
    )
    same(
        (encode(Prepared(spec, native).one(MAX_U64 - 1)) + "\n").encode(),
        row,
        "full u64 domain",
    )
    failures = app.paired(
        "experiment",
        "run",
        "--model",
        "queue",
        "--parameters",
        '{"initial":0,"capacity":1}',
        "--steps",
        2,
        "--replications",
        4,
        status=1,
    )
    same(
        ["ok", "failed", "ok", "failed"],
        [json.loads(line)["status"] for line in failures.splitlines()],
        "failure isolation",
    )
    print(
        "Six experiment adapters match M2.1 including replay, Unicode, u64 boundaries and failures"
    )


def invalid_input(app):
    path = app.work / "my study.json"
    out = app.work / "keep this.jsonl"
    out.write_bytes(b"previous results\n")
    spec = json.loads(app.run("experiment", "validate", "--model", "wealth"))
    saved = encode(spec)
    for bad in [
        "{}",
        "null",
        "{",
        saved + saved,
        saved.replace('"steps":16', '"steps":16,"steps":16'),
        saved.replace('"count":32', '"count":32,"\\u0063ount":1'),
        saved.replace('"wealth"', '"\\ud800"', 1),
        *[
            encode({**spec, k: v})
            for k, v in [
                ("extra", 1),
                ("schema_version", True),
                ("model_version", "99"),
                ("model", "unknown"),
                ("name", "\u00a0"),
                ("replications", 0),
                ("replications", MAX_U64 + 1),
                ("root_seed", 42),
                ("root_seed", "01"),
                ("root_seed", str(MAX_U64 + 1)),
                ("steps", True),
                ("steps", -1),
                ("steps", MAX_U64),
                ("parameters", {"count": True}),
                ("parameters", {"count": 1, "extra": 1}),
            ]
        ],
    ]:
        path.write_text(bad)
        app.run("experiment", "run", path.name, "--output", out.name, status=2)
        same(b"previous results\n", out.read_bytes(), "intact output")
    path.write_text(saved)
    alias = app.work / "alias"
    alias.hardlink_to(path)
    symlink = app.work / "symlink"
    symlink.symlink_to(path.name)
    for source in (path, symlink):
        for target in (path, alias, symlink):
            app.run(
                "experiment",
                "run",
                source.name,
                "--output",
                target.name,
                status=2,
                error="overwrite",
            )
            same(saved, path.read_text(), "intact definition")
    for flag in [
        "--model",
        "--count",
        "--name",
        "--model-version",
        "--root-seed",
        "--steps",
        "--parameters",
        "--replications",
    ]:
        app.run("experiment", "run", path.name, flag, "0", status=2, error="overrides")
    for extra in [
        ("--replication", 10),
        ("--limit", 0),
        ("--start", 8, "--limit", 3),
        ("--replication", 0, "--limit", 1),
    ]:
        app.run("experiment", "run", path.name, *extra, status=2)
    app.run("experiment", "run", path.name, "--output", out.name)
    same(app.run("experiment", "run", path.name), out.read_bytes(), "replacement")
    app.run(
        "experiment", "run", path.name, "--output", "missing/results.jsonl", status=1
    )
    app.run(
        "experiment", "run", path.name, "--output", "/dev/full", status=1, error="write"
    )
    print(
        "Invalid definitions and ranges fail before output replacement, including linked input paths"
    )


def registration(app, tmp):
    # Register a seventh model in a fresh build with the unmodified CLI and
    # Node adapters. Put it first to catch accidental dependence on array order.
    src = tmp / "model workspace"
    for folder in (
        "simweft",
        "models",
        "examples/claims",
        "examples/queue",
        "harness",
        "runner",
        "cli",
        "benchmarks",
        "tests/registration",
    ):
        shutil.copytree(folder, src / folder)
    shutil.copy("workspace.blood", src)
    splice(src, "workspace.blood", "members: [", 'members: ["tests/registration", ')
    splice(
        src,
        "runner/package.blood",
        "deps: [",
        'deps: [Dep { name: "inventory", caps: [] }, ',
    )
    splice(
        src,
        "runner/registry.blood",
        'Entry { model: "wealth"',
        '''Entry { model: "inventory", version: "2", run: stock },
        Entry { model: "wealth"''',
    )
    with (src / "runner/registry.blood").open("a") as registry_source:
        registry_source.write("""
priv fn stock(request: Request, params: [u8], mut w: std.json.Writer, send: str -> bool) {
    evaluate(request, params, mut w, send, inventory.validate, inventory.create, inventory.measure)
}
""")
    package = tmp / "custom install"
    shutil.copytree(app.exe.parents[1], package)
    custom = Installation(package, app.work)
    subprocess.run(
        ["blood", "build", "simweft_cli.main", "--release", "-o", custom.exe],
        cwd=src,
        check=True,
    )
    subprocess.run(
        [
            "blood",
            "build",
            "wasmrunner",
            "--release",
            "--emit",
            "cdylib",
            "--target",
            "wasm32-unknown-unknown",
            "-o",
            package / "libexec/simweft/runner.wasm",
        ],
        cwd=src,
        check=True,
    )
    models = json.loads(custom.paired("experiment", "models"))
    same({"model": "inventory", "model_version": "2"}, models[0], "added registration")
    args = (
        "experiment",
        "run",
        "--model",
        "inventory",
        "--model-version",
        "2",
        "--steps",
        2,
    )
    custom.run(*args, status=2, error="requires --parameters")
    # Supply a complete grid to a model without registered defaults.
    sweep = (
        "sweep",
        *args[1:],
        "--vary",
        "units=5,1,0",
        "--vary",
        'product="a,b","🍉"',
        "--replications",
        2,
    )
    rows = list(map(json.loads, custom.paired(*sweep, status=1).splitlines()))
    same(12, len(rows), "custom grid")
    same('product="a%2Cb",units=5', rows[0]["case_id"], "escaped case ID")
    same(
        {"remaining": 3, "product": "🍉"}, rows[6]["result"], "custom sweep projection"
    )
    same(
        rows[0],
        json.loads(
            custom.paired(*sweep, "--case", rows[0]["case_id"], "--replication", 0)
        ),
        "custom sweep replay",
    )
    same(
        ["ok", "step_rejected", "initialization"],
        [row.get("error", {}).get("code", "ok") for row in rows[:6:2]],
        "custom sweep failures",
    )
    # Larger than a typical Linux pipe. Both requests and replies may be split.
    product = "stock-" * 12000
    params = encode({"units": 5, "product": product})
    large = custom.paired(*args, "--parameters", params, "--replication", 0)
    same(product, json.loads(large)["result"]["product"], "multi-read reply")
    # Each sample, including its projected string, exceeds the pipe capacity.
    for node in (False, True):
        samples = app.work / "custom.jsonl"
        output = custom.run(
            *args,
            "--parameters",
            params,
            "--replication",
            0,
            "--every",
            1,
            "--samples",
            samples,
            "--backend",
            "wasm" if node else "native",
            node=node,
        )
        same(large, output, "custom sampled terminal")
        records = list(map(json.loads, samples.read_bytes().splitlines()))
        same([1, 2], [row["step"] for row in records], "custom sample steps")
        same(
            [4, 3],
            [row["result"]["remaining"] for row in records],
            "custom projections",
        )
        for row in records:
            same(product, row["result"]["product"], "long sample")
    for units, code in [(5, None), (1, "step_rejected"), (0, "initialization")]:
        params = encode({"units": units, "product": "🍉"})
        output = custom.paired(*args, "--parameters", params, status=1 if code else 0)
        rows = list(map(json.loads, output.splitlines()))
        same(10, len(rows), "custom count")
        for row in rows:
            if code:
                same({"code": code}, row["error"], "custom failure")
            else:
                same({"remaining": 3, "product": "🍉"}, row["result"], "custom result")
    same(
        app.run("experiment", "run", "--model", "wealth"),
        custom.paired("experiment", "run", "--model", "wealth"),
        "stable model ID",
    )
    print(
        "Disposable model registration matched on native and WASM without changing the CLI"
    )


def installed_series(run, examples, folder):
    series = folder / "ts.jsonl"
    run(
        "experiment",
        "run",
        examples / "experiments/claims-series.json",
        "--samples",
        series,
    )
    rows = list(map(json.loads, series.read_bytes().splitlines()))
    same([0, 1, 2, 4], [r["step"] for r in rows], "saved claims schedule")
    same([None, 3, 4, 4], [r["result"]["winner_id"] for r in rows], "claims policy")

    # Redirecting stdout through a shell must not bypass the input or output
    # identity checks. Append mode lets us detect any changes made by the CLI.
    definition = folder / "redirect.json"
    original = (examples / "experiments/claims-series.json").read_bytes()
    definition.write_bytes(original)
    saved = series.read_bytes()
    args = ("experiment", "run", definition)
    with definition.open("ab") as dest:
        run(*args, "--samples", "-", "--output", series, stdout=dest, status=2)
        run(*args, "--samples", series, stdout=dest, status=2)
    with series.open("ab") as dest:
        run(*args, "--samples", series, stdout=dest, status=2)
    same(original, definition.read_bytes(), "redirected input protected")
    same(saved, series.read_bytes(), "redirected output protected")

    grid = examples / "sweeps/wealth-series.json"
    same(
        3000, json.loads(run("sweep", "validate", grid))["samples"], "saved grid count"
    )
    result = run(
        "sweep",
        "run",
        grid,
        "--case",
        "count=32",
        "--replication",
        7,
        "--samples",
        series,
    )
    records = series.read_bytes().splitlines()
    same(100, len(records), "long replication")
    same(
        json.loads(result)["result"],
        json.loads(records[-1])["result"],
        "scheduled final",
    )

    # A single replication must be able to stream more than one ABI buffer.
    run(
        "experiment",
        "run",
        "--model",
        "claims",
        "--count",
        2,
        "--replications",
        1,
        "--steps",
        10000,
        "--every",
        1,
        "--samples",
        series,
    )
    if series.stat().st_size <= 1024 * 1024:
        raise AssertionError("expected more than one MiB in the time series")
    with series.open("rb") as stream:
        for step in range(1, 10001):
            row = json.loads(stream.readline())
            same(step, row["step"], "stream order")
            same(4 - step % 2, row["result"]["winner_id"], "alternating winners")
        same(b"", stream.readline(), "stream length")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="simweft release ") as folder:
        tmp = Path(folder)
        app = unpack(args.archive.resolve(), tmp)
        isolation(app)
        traces(app)
        experiments(app)
        invalid_input(app)
        examples = app.exe.parents[1] / "examples"
        verify_examples(app.paired, examples / "sweeps")
        check_shortcuts(app.paired, app.work, examples / "experiments")
        check_invalid(app.run, app.work)
        for backend in ("native", "wasm"):
            folder = app.work / backend
            folder.mkdir()

            def run(*args, status=0, backend=backend, stdout=subprocess.PIPE):
                return app.run(
                    *args,
                    "--backend",
                    backend,
                    node=backend == "wasm",
                    status=status,
                    stdout=stdout,
                )

            verify_series(run, folder, examples)
            installed_series(run, examples, folder)
            verify_rejections(run, folder)
            app.run(
                "experiment",
                "validate",
                "--model",
                "wealth",
                "--every",
                5,
                "--backend",
                backend,
                node=backend == "wasm",
                notice=b"3 samples per replication, 30 samples if all runs complete\n",
            )
        registration(app, tmp)


if __name__ == "__main__":
    main()
