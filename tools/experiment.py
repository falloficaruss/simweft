"""Independent M2.1 input and JSON Lines reference for the verification tools."""

import json
import re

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
    raise InvalidDefinition(f"unknown model {model!r}")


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
