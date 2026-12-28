"""Small independent checks for the measurement controls. No timing assertions."""

import io
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import benchmark
import performance
import scale


class Controls(unittest.TestCase):
    def test_grid_permutation_on_uneven_populations(self):
        for case in scale.cases(103, "grid"):
            _, size, rounds, movers, cells, capacity = case
            positions = [i % cells for i in range(size)]
            if capacity:
                self.assertLessEqual(
                    max(positions.count(c) for c in positions), capacity
                )
            for _ in range(rounds):
                positions.insert(movers - 1, positions.pop(0))
            expected = sum(i * (cell + 1) for i, cell in enumerate(positions, 1))
            self.assertEqual(scale.reference(case), expected)

    def test_membership_residues_match_explicit_edges(self):
        for case in scale.cases(103, "membership"):
            kind, size, rounds, groups, _, _ = case
            edges = set()
            for i in range(size):
                member = groups + 2 + i
                edges.add((member, 2 + i % groups))
                if kind == "overlap":
                    edges.add((member, 2 + (i + 1) % groups))
                if kind == "nested":
                    edges.add((2 + i % groups, 1))
            expected = rounds * sum(m + 3 * g for m, g in edges)
            self.assertEqual(scale.reference(case), expected)

    def test_churn_counts_include_all_lifetime_ids(self):
        for case in scale.cases(107, "churn"):
            kind, size, rounds, factor, _, _ = case
            row = scale.measure(case, {}, 1, 32)
            self.assertIn("skipped", row)
            if kind == "scan":
                live = [i for i in range(1, size + 1) if i * 37 % 100 >= factor]
                self.assertEqual(scale.reference(case), 4 * rounds * sum(live))
            else:
                live = list(range(1, size + 1))
                for _ in range(rounds):
                    extra = range(live[-1] + 1, live[-1] + factor + 1)
                    live = live[factor:] + list(extra)
                self.assertEqual(scale.reference(case), 4 * sum(live))
            self.assertEqual(row["live"], len(live))
            self.assertEqual(row["directory_payload_bytes"], 8 * (row["issued"] + 1))

    def test_bad_measurements_are_not_resource_skips(self):
        case = next(scale.cases(100, "iteration"))
        with patch("benchmark.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                [], 0, '{"checksum":0}', "12"
            )
            with self.assertRaises(AssertionError):
                scale.measure(case, {"current": "measure"}, 1, 768)
            run.return_value = subprocess.CompletedProcess(
                [], 1, "", "unrelated failure"
            )
            with self.assertRaises(RuntimeError):
                scale.measure(case, {"current": "measure"}, 1, 768)
            run.return_value = subprocess.CompletedProcess(
                [], 1, "", "arena_out_of_memory"
            )
            self.assertIn(
                "skipped", scale.measure(case, {"current": "measure"}, 1, 768)
            )
            with self.assertRaises(RuntimeError):
                benchmark.sample(case, 0)

    def test_steady_state_checks_each_sample_after_warmup(self):
        calls = iter([0, 0, 1, 0])

        def run(case, expected, binary):
            count = next(calls) if len(case) == 5 else 0
            return {"update_ns": 10, "update_calls": count, "update_bytes": 8 * count}

        with patch("performance.sample", run), redirect_stdout(io.StringIO()):
            result = performance.measure(
                ("claims", 256, 1024, 1),
                1,
                {"m0": "unused", "m1": "baseline", "current": "current"},
                3,
            )
        self.assertEqual(result["target"]["reference"], "m1")
        self.assertNotIn("m0", result["measurements"])
        steady = result["measurements"]["steady"]
        self.assertEqual(len(steady["samples"]), 3)
        self.assertEqual(steady["median"]["update_calls"], 0)
        self.assertFalse(steady["allocation_free"])


if __name__ == "__main__":
    unittest.main()
