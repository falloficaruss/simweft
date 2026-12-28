"""Host-only contracts. The release comparisons in verify_experiments use real runners."""

import json
import unittest
from pathlib import Path

from experiment import (
    MAX_U64,
    Prepared,
    decode,
    definition_from,
    parser,
    registry,
    selection,
    validate,
)


class DefinitionTests(unittest.TestCase):
    def setUp(self):
        self.file = Path("examples/experiments/wealth.json")
        self.definition = decode(self.file.read_text())

    def test_required_fields(self):
        for field in self.definition:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                validate({k: v for k, v in self.definition.items() if k != field})

    def test_invalid_envelope(self):
        cases = {
            "schema_version": (False, True, 1.0, 0, 2, "1"),
            "name": (False, {}, " ", ""),
            "model": (None, [], ""),
            "model_version": (1, "", " "),
            "parameters": (0, "", None, []),
            "root_seed": (42, "+42", "-1", "01", " ", "٤٢", str(MAX_U64 + 1)),
            "replications": (False, True, 0, -1, 2.0, "3", MAX_U64 + 1),
            "steps": (False, -1, 1.0, "0", MAX_U64 + 1),
            "extra": (None,),
        }
        for key, values in cases.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    validate({**self.definition, key: value})
        validate(
            dict(self.definition, root_seed=str(MAX_U64), replications=MAX_U64, steps=0)
        )

    def test_strict_json(self):
        for text in (
            '{"x":1,"x":2}',
            '{"p":{"n":1,"n":2}}',
            '"\\uD800"',
            "NaN",
            "Infinity",
            "-Infinity",
            "1e999",
            "invalid",
            "{} {}",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                decode(text)

    def test_one_source_of_settings(self):
        cli = parser()
        file = str(self.file)
        self.assertEqual(
            definition_from(cli.parse_args(["run", file]), []), self.definition
        )
        args = cli.parse_args(
            [
                "run",
                "--model",
                "wealth",
                "--seed",
                "42",
                "--replications",
                "100",
                "--steps",
                "1024",
                "--count",
                "256",
            ]
        )
        self.assertEqual(definition_from(args, []), self.definition)
        for option in (
            "model",
            "model-version",
            "name",
            "seed",
            "replications",
            "steps",
            "count",
            "parameters",
        ):
            with (
                self.subTest(option=option),
                self.assertRaisesRegex(ValueError, "overrides"),
            ):
                definition_from(cli.parse_args(["run", file, "--" + option, "0"]), [])
        with self.assertRaises(ValueError):
            definition_from(cli.parse_args(["run"]), [])

    def test_defaults_come_from_the_selected_model_version(self):
        cli = parser()
        catalog = [
            {"model": "custom", "model_version": "1"},
            {
                "model": "custom",
                "model_version": "2",
                "default_parameters": {"stock": 5},
            },
        ]
        args = ["run", "--model", "custom"]
        with self.assertRaisesRegex(ValueError, "requires --parameters"):
            definition_from(cli.parse_args(args), catalog)
        direct = definition_from(
            cli.parse_args([*args, "--model-version", "2"]), catalog
        )
        self.assertEqual(direct["parameters"], {"stock": 5})

    def test_invalid_registry_or_parameters_never_start_a_run(self):
        entry = {"model": "wealth", "model_version": "1"}

        def call(request):
            if not request:
                return json.dumps([entry])
            self.assertEqual(request[4], str(MAX_U64))
            return '{"parameters":{"count":256}}'

        with self.assertRaisesRegex(RuntimeError, "duplicate model"):
            registry(lambda _: json.dumps([entry, entry]))
        for patch in (
            {"model": "other"},
            {"model_version": "2"},
            {"parameters": {"count": 256, "typo": 1}},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                Prepared({**self.definition, **patch}, call)

    def test_selection_is_lazy_and_checks_the_entire_range(self):
        self.assertEqual(selection(3), range(3))
        self.assertEqual(selection(100, replication=17), range(17, 18))
        self.assertEqual(selection(4, start=2), range(2, 4))
        self.assertEqual(selection(MAX_U64, start=MAX_U64 - 1, limit=1)[0], MAX_U64 - 1)
        self.assertEqual(selection(MAX_U64)[-1], MAX_U64 - 1)
        for options in (
            {"start": 4},
            {"limit": 0},
            {"start": 3, "limit": MAX_U64},
            {"replication": 4},
            {"replication": 0, "start": 0},
            {"replication": 0, "limit": 1},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                selection(4, **options)


if __name__ == "__main__":
    unittest.main()
