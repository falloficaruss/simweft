"""Validate a versioned experiment and stream independent final observations."""

import argparse
import json
import re
import sys
from contextlib import nullcontext
from pathlib import Path

from experiment_host import open_runner

MAX_U64 = (1 << 64) - 1
FIELDS = (
    "schema_version",
    "name",
    "model",
    "model_version",
    "parameters",
    "root_seed",
    "replications",
    "steps",
)


class InvalidDefinition(ValueError):
    """A syntactically valid JSON value does not describe a usable experiment."""


def unique_object(pairs):
    out = {}
    for name, value in pairs:
        if name in out:
            raise ValueError(f"duplicate field {name!r}")
        out[name] = value
    return out


def encode(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def decode(text):
    value = json.loads(text, object_pairs_hook=unique_object)
    # Reject non-finite numbers (including 1e999) and unpaired surrogates.
    json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return value


def decimal(text):
    if not re.fullmatch(r"0|[1-9][0-9]{0,19}", text) or int(text) > MAX_U64:
        raise ValueError("expected an unsigned 64-bit decimal integer")
    return int(text)


def validate(definition):
    if not isinstance(definition, dict):
        raise InvalidDefinition("experiment must be a JSON object")
    missing = set(FIELDS) - definition.keys()
    extra = definition.keys() - set(FIELDS)
    if missing:
        raise InvalidDefinition(f"missing experiment fields {sorted(missing)}")
    if extra:
        raise InvalidDefinition(f"unknown experiment fields {sorted(extra)}")
    if (
        type(definition["schema_version"]) is not int
        or definition["schema_version"] != 1
    ):
        raise InvalidDefinition("expected schema_version 1")
    for key in ("name", "model", "model_version"):
        if not isinstance(definition[key], str) or not definition[key].strip():
            raise InvalidDefinition(f"{key} must be a nonempty string")
    if not isinstance(definition["parameters"], dict):
        raise InvalidDefinition("parameters must be an object")
    if not isinstance(definition["root_seed"], str):
        raise InvalidDefinition("root_seed must be a decimal string")
    try:
        decimal(definition["root_seed"])
    except ValueError as exc:
        raise InvalidDefinition(f"invalid root_seed, {exc}") from None
    for key in ("replications", "steps"):
        number = definition[key]
        if type(number) is not int or not 0 <= number <= MAX_U64:
            raise InvalidDefinition(f"{key} must be an unsigned 64-bit integer")
    if definition["replications"] == 0:
        raise InvalidDefinition("replications must be positive")


def registry(call):
    models = json.loads(call([]))
    keys = [(item["model"], item["model_version"]) for item in models]
    if len(set(keys)) != len(keys):
        raise RuntimeError("duplicate model and version in the Blood registry")
    return models


def lookup(catalog, model, version):
    for index, entry in enumerate(catalog):
        if entry["model"] == model and entry["model_version"] == version:
            return index
    if any(entry["model"] == model for entry in catalog):
        raise InvalidDefinition(f"unknown version {version!r} of {model!r}")
    raise InvalidDefinition(f"unknown model {model!r}, see './lab experiment models'")


class Prepared:
    """Validate the entire definition before opening output or creating worlds."""

    def __init__(self, definition, call, catalog=None):
        validate(definition)
        if catalog is None:
            catalog = registry(call)
        model = definition["model"]
        index = lookup(catalog, model, definition["model_version"])
        self.definition = definition
        self.call = call
        # Decimal strings survive JavaScript transfer even above 2**53.
        self.prefix = [
            index,
            definition["root_seed"],
            str(definition["replications"]),
            str(definition["steps"]),
        ]
        self.params = encode(definition["parameters"])
        checked = self._request(MAX_U64)
        if "invalid" in checked:
            raise InvalidDefinition(f"{model} parameters: {checked['invalid']}")
        if encode(checked["parameters"]) != self.params:
            raise InvalidDefinition(
                f"{model} parameters contain unknown or altered fields"
            )

    def _request(self, replication):
        return json.loads(self.call([*self.prefix, str(replication), self.params]))

    def one(self, replication):
        if not 0 <= replication < self.definition["replications"]:
            raise InvalidDefinition("replication ID out of range")
        row = self._request(replication)
        if row.get("replication_id") != replication:
            raise RuntimeError(f"wrong response for replication {replication}")
        return {**self.definition, **row}


def selection(count, replication=None, start=None, limit=None):
    if replication is not None:
        if start is not None or limit is not None:
            raise ValueError("use either --replication or a range")
        start, limit = replication, 1
    if start is None:
        start = 0
    if limit is None:
        limit = count - start
    if not 0 <= start < count or not 1 <= limit <= count - start:
        raise ValueError(f"replication selection outside IDs 0 through {count - 1}")
    return range(start, start + limit)


def definition_from(args, catalog):
    if args.file is not None:
        if any(
            value is not None
            for value in (
                args.name,
                args.model,
                args.model_version,
                args.parameters,
                args.count,
                args.seed,
                args.replications,
                args.steps,
            )
        ):
            raise ValueError(
                "an experiment file cannot be combined with model or experiment overrides"
            )
        return decode(args.file.read_text(encoding="utf-8"))
    if args.model is None:
        raise ValueError("provide an experiment file or --model")
    version = args.model_version if args.model_version is not None else "1"
    if args.parameters is not None:
        params = decode(args.parameters)
    elif args.count is not None:
        params = {"count": args.count}
    else:
        entry = catalog[lookup(catalog, args.model, version)]
        if "default_parameters" not in entry:
            raise InvalidDefinition(f"{args.model} requires --parameters")
        params = entry["default_parameters"]
    return {
        "schema_version": 1,
        "name": args.name if args.name is not None else args.model,
        "model": args.model,
        "model_version": version,
        "parameters": params,
        "root_seed": args.seed if args.seed is not None else "42",
        "replications": args.replications if args.replications is not None else 10,
        "steps": args.steps if args.steps is not None else 16,
    }


def parser():
    cli = argparse.ArgumentParser(prog="./lab experiment", description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for action, help_text in [
        ("models", "list registered model IDs, versions and defaults"),
        ("validate", "check a definition and print reusable JSON"),
        ("run", "stream one JSON Lines record per replication"),
    ]:
        command = commands.add_parser(action, help=help_text, allow_abbrev=False)
        command.add_argument("--backend", choices=("native", "wasm"), default="native")
        if action == "models":
            continue
        command.add_argument(
            "file", type=Path, nargs="?", help="complete JSON definition"
        )
        direct = command.add_argument_group(
            "direct definition (omit when using a file)"
        )
        direct.add_argument("--model", help="registered model ID")
        direct.add_argument("--model-version", help="registered version (default 1)")
        direct.add_argument("--name", help="experiment name (default model ID)")
        params = direct.add_mutually_exclusive_group()
        params.add_argument(
            "--count", type=decimal, help="population for models with a count parameter"
        )
        params.add_argument(
            "--parameters", metavar="JSON", help="model parameter object"
        )
        direct.add_argument("--seed", "--root-seed", help="root seed (default 42)")
        direct.add_argument(
            "--replications", type=decimal, help="batch size (default 10)"
        )
        direct.add_argument("--steps", type=decimal, help="steps per run (default 16)")
        if action == "run":
            command.add_argument(
                "--replication", type=decimal, help="replay a zero-based ID"
            )
            command.add_argument("--start", type=decimal, help="first ID in a range")
            command.add_argument(
                "--limit", type=decimal, help="number of IDs in a range"
            )
            command.add_argument(
                "--output", type=Path, help="JSONL path (default stdout)"
            )
    return cli


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    try:
        with open_runner(args.backend) as call:
            catalog = registry(call)
            if args.command == "models":
                print(json.dumps(catalog, indent=2))
                return 0
            definition = definition_from(args, catalog)
            experiment = Prepared(definition, call, catalog)
            if args.command == "validate":
                print(json.dumps(definition, indent=2, allow_nan=False))
                return 0
            ids = selection(
                definition["replications"], args.replication, args.start, args.limit
            )
            path = args.output
            if (
                path is not None
                and args.file
                and path.exists()
                and path.samefile(args.file)
            ):
                raise ValueError("output would overwrite the experiment file")
            destination = (
                nullcontext(sys.stdout)
                if path is None or path == Path("-")
                else path.open("w", encoding="utf-8")
            )
            failed = 0
            with destination as out:
                for replication in ids:
                    row = experiment.one(replication)
                    print(encode(row), file=out, flush=True)
                    if row["status"] == "failed":
                        failed += 1
            if failed:
                print(f"{failed} replication(s) failed", file=sys.stderr)
                return 1
            return 0
    except (ValueError, RecursionError) as exc:
        cli.error(str(exc))
    except (OSError, RuntimeError) as exc:
        print(f"experiment: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
