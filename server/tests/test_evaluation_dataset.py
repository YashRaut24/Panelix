import json
import unittest
from collections import Counter
from pathlib import Path


DATASET_PATH = (
    Path(__file__).resolve().parents[1]
    / "evaluation_sets"
    / "backend_intern.json"
)


class BackendInternEvaluationDatasetTests(unittest.TestCase):
    def test_dataset_has_five_samples_per_quality_band(self) -> None:
        with DATASET_PATH.open(encoding="utf-8") as dataset_file:
            dataset = json.load(dataset_file)

        samples = dataset["samples"]
        counts = Counter(sample["category"] for sample in samples)

        self.assertEqual(dataset["rubric_name"], "backend_intern")
        self.assertEqual(len(samples), 15)
        self.assertEqual(
            counts,
            {"strong": 5, "average": 5, "weak": 5},
        )

    def test_scores_and_sample_ids_match_quality_bands(self) -> None:
        with DATASET_PATH.open(encoding="utf-8") as dataset_file:
            dataset = json.load(dataset_file)

        samples = dataset["samples"]
        sample_ids = [sample["id"] for sample in samples]

        self.assertEqual(len(sample_ids), len(set(sample_ids)))
        for sample in samples:
            with self.subTest(sample=sample["id"]):
                score = sample["expected_score"]
                self.assertIn(score, range(1, 6))
                self.assertTrue(sample["question"].strip())
                self.assertTrue(sample["answer"].strip())
                if sample["category"] == "strong":
                    self.assertGreaterEqual(score, 4)
                elif sample["category"] == "average":
                    self.assertEqual(score, 3)
                else:
                    self.assertLessEqual(score, 2)


if __name__ == "__main__":
    unittest.main()
