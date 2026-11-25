import unittest

from server.agents.technical_evaluator import TechnicalEvaluation
from server.evaluate_dataset import (
    EvaluationDataset,
    evaluate_dataset,
)
from server.schemas import Rubric


def make_dataset() -> EvaluationDataset:
    return EvaluationDataset(
        name="test dataset",
        rubric_name="backend_intern",
        samples=[
            {
                "id": "strong",
                "topic": "API fundamentals",
                "question": "How do you create a resource?",
                "category": "strong",
                "expected_score": 5,
                "answer": "Detailed strong answer",
            },
            {
                "id": "average",
                "topic": "API fundamentals",
                "question": "How do you create a resource?",
                "category": "average",
                "expected_score": 3,
                "answer": "Partial answer",
            },
            {
                "id": "weak",
                "topic": "API fundamentals",
                "question": "How do you create a resource?",
                "category": "weak",
                "expected_score": 1,
                "answer": "Incorrect answer",
            },
        ],
    )


def make_rubric() -> Rubric:
    return Rubric(
        name="Backend Intern",
        criteria=[
            {
                "name": "API fundamentals",
                "description": "Understands API design.",
                "weight": 1,
            }
        ],
    )


def evaluation(score: int) -> TechnicalEvaluation:
    return TechnicalEvaluation(
        score=score,
        missed_points=[],
        ideal_answer="An ideal answer.",
    )


class EvaluateDatasetTests(unittest.TestCase):
    def test_checks_score_order_and_repeats_identical_sample_five_times(self) -> None:
        repeat_scores = iter((4, 5, 4, 4, 5))
        observed_answers: list[str] = []

        def fake_evaluator(
            question: str,
            answer: str,
            rubric: Rubric,
        ) -> TechnicalEvaluation:
            observed_answers.append(answer)
            if answer == "Detailed strong answer":
                return evaluation(next(repeat_scores))
            return evaluation(
                {"Partial answer": 3, "Incorrect answer": 1}[answer]
            )

        report = evaluate_dataset(
            make_dataset(),
            make_rubric(),
            evaluator=fake_evaluator,
        )

        self.assertEqual(report.category_means, {
            "strong": 4,
            "average": 3,
            "weak": 1,
        })
        self.assertTrue(report.ordering_passed)
        self.assertTrue(report.consistency_passed)
        self.assertEqual(report.repeated_scores, [4, 5, 4, 4, 5])
        self.assertEqual(observed_answers.count("Detailed strong answer"), 5)

    def test_fails_consistency_when_repeat_scores_exceed_allowed_range(self) -> None:
        strong_scores = iter((4, 1, 4, 1, 4))

        def fake_evaluator(
            question: str,
            answer: str,
            rubric: Rubric,
        ) -> TechnicalEvaluation:
            if answer == "Detailed strong answer":
                return evaluation(next(strong_scores))
            return evaluation(3 if answer == "Partial answer" else 1)

        report = evaluate_dataset(
            make_dataset(),
            make_rubric(),
            evaluator=fake_evaluator,
        )

        self.assertTrue(report.ordering_passed)
        self.assertFalse(report.consistency_passed)
        self.assertEqual(report.max_repeat_range, 3)

    def test_fails_when_quality_category_scores_are_out_of_order(self) -> None:
        def fake_evaluator(
            question: str,
            answer: str,
            rubric: Rubric,
        ) -> TechnicalEvaluation:
            return evaluation(
                {
                    "Detailed strong answer": 2,
                    "Partial answer": 3,
                    "Incorrect answer": 4,
                }[answer]
            )

        report = evaluate_dataset(
            make_dataset(),
            make_rubric(),
            evaluator=fake_evaluator,
        )

        self.assertFalse(report.ordering_passed)
        self.assertTrue(report.consistency_passed)

    def test_rejects_missing_repeat_sample(self) -> None:
        with self.assertRaisesRegex(ValueError, "repeat sample not found"):
            evaluate_dataset(
                make_dataset(),
                make_rubric(),
                repeat_sample_id="missing",
                evaluator=lambda question, answer, rubric: evaluation(3),
            )


if __name__ == "__main__":
    unittest.main()
