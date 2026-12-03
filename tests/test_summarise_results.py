import csv
import tempfile
import unittest
from pathlib import Path

from scripts.summarise_results import bootstrap_accuracy, read_runs, render_summary


class SummariseResultsTests(unittest.TestCase):
    def test_reads_runs_and_renders_accuracy_and_category(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            csv_path = Path(temporary_directory) / "runs.csv"
            fields = [
                "mode",
                "task_id",
                "category",
                "repeat",
                "passed",
                "total_latency_s",
                "total_cost_usd",
            ]
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "mode": "all_cloud",
                            "task_id": "simple_1",
                            "category": "simple",
                            "repeat": 1,
                            "passed": "True",
                            "total_latency_s": 1.5,
                            "total_cost_usd": 0.01,
                        },
                        {
                            "mode": "all_cloud",
                            "task_id": "multi_1",
                            "category": "multi_step",
                            "repeat": 1,
                            "passed": "False",
                            "total_latency_s": 2.5,
                            "total_cost_usd": 0.02,
                        },
                    ]
                )

            rows = read_runs(csv_path)
            report = render_summary(
                rows,
                rows,
                single_path=csv_path,
                repeated_path=csv_path,
            )

        self.assertIn("1/2 (50.0%)", report)
        self.assertIn("| simple | 1 | 1 | 100.0% |", report)
        self.assertIn("95% CI", report)

    def test_bootstrap_is_deterministic_and_bounds_observed_rate(self):
        outcomes = [True] * 30 + [False] * 30
        interval = bootstrap_accuracy(outcomes)

        self.assertEqual(interval, bootstrap_accuracy(outcomes))
        self.assertLessEqual(interval[0], 0.5)
        self.assertGreaterEqual(interval[1], 0.5)


if __name__ == "__main__":
    unittest.main()
