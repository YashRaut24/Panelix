import argparse
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from typing import Callable, Literal

from pydantic import BaseModel, Field

from .agents.technical_evaluator import TechnicalEvaluation, evaluate_answer
from .schemas import Rubric

SERVER_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET = SERVER_DIR / "evaluation_sets" / "backend_intern.json"
QUALITY_CATEGORIES = ("strong", "average", "weak")


class EvaluationSample(BaseModel):
    id: str = Field(min_length=1)
    topic: str = Field(min_length=1)
    question: str = Field(min_length=1)
    category: Literal["strong", "average", "weak"]
    expected_score: int = Field(ge=1, le=5)
    answer: str = Field(min_length=1)


class EvaluationDataset(BaseModel):
    name: str = Field(min_length=1)
    rubric_name: str = Field(min_length=1)
    samples: list[EvaluationSample] = Field(min_length=1)


@dataclass(frozen=True)
class EvaluationReport:
    category_means: dict[str, float]
    repeated_scores: list[int]
    ordering_passed: bool
    consistency_passed: bool
    max_repeat_range: int


Evaluator = Callable[[str, str, Rubric], TechnicalEvaluation]


def load_dataset(dataset_path: Path) -> tuple[EvaluationDataset, Rubric]:
    with dataset_path.open(encoding="utf-8") as dataset_file:
        dataset = EvaluationDataset.model_validate(json.load(dataset_file))

    if not dataset.rubric_name.isidentifier():
        raise ValueError("rubric_name must be a rubric identifier")
    rubric_path = SERVER_DIR / "rubrics" / f"{dataset.rubric_name}.json"
    with rubric_path.open(encoding="utf-8") as rubric_file:
        rubric = Rubric.model_validate(json.load(rubric_file))

    return dataset, rubric


def evaluate_dataset(
    dataset: EvaluationDataset,
    rubric: Rubric,
    *,
    repeat_count: int = 5,
    repeat_sample_id: str | None = None,
    max_score_range: int = 1,
    evaluator: Evaluator = evaluate_answer,
) -> EvaluationReport:
    if repeat_count < 1:
        raise ValueError("repeat_count must be at least 1")
    if max_score_range < 0:
        raise ValueError("max_score_range cannot be negative")

    samples_by_category: dict[str, list[EvaluationSample]] = defaultdict(list)
    samples_by_id = {sample.id: sample for sample in dataset.samples}
    if len(samples_by_id) != len(dataset.samples):
        raise ValueError("sample ids must be unique")
    for sample in dataset.samples:
        samples_by_category[sample.category].append(sample)

    missing_categories = [
        category
        for category in QUALITY_CATEGORIES
        if not samples_by_category[category]
    ]
    if missing_categories:
        raise ValueError(
            "dataset is missing quality categories: "
            + ", ".join(missing_categories)
        )

    sample_id = repeat_sample_id or next(
        sample.id for sample in dataset.samples if sample.category == "strong"
    )
    if sample_id not in samples_by_id:
        raise ValueError(f"repeat sample not found: {sample_id}")

    scores_by_category: dict[str, list[int]] = defaultdict(list)
    first_scores_by_id: dict[str, int] = {}
    for sample in dataset.samples:
        evaluation = evaluator(sample.question, sample.answer, rubric)
        scores_by_category[sample.category].append(evaluation.score)
        first_scores_by_id[sample.id] = evaluation.score

    repeated_sample = samples_by_id[sample_id]
    repeated_scores = [first_scores_by_id[sample_id]] + [
        evaluator(
            repeated_sample.question,
            repeated_sample.answer,
            rubric,
        ).score
        for _ in range(repeat_count - 1)
    ]

    category_means = {
        category: fmean(scores_by_category[category])
        for category in QUALITY_CATEGORIES
    }
    ordering_passed = (
        category_means["strong"]
        > category_means["average"]
        > category_means["weak"]
    )
    repeat_range = max(repeated_scores) - min(repeated_scores)

    return EvaluationReport(
        category_means=category_means,
        repeated_scores=repeated_scores,
        ordering_passed=ordering_passed,
        consistency_passed=repeat_range <= max_score_range,
        max_repeat_range=repeat_range,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate the calibration set, check category score ordering, "
            "and repeat one identical answer."
        )
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
        help="Path to an evaluation dataset JSON file.",
    )
    parser.add_argument(
        "--repeat-count",
        type=int,
        default=5,
        help="Total evaluations of the same sample, including its first score (default: 5).",
    )
    parser.add_argument(
        "--repeat-sample-id",
        help="Sample ID to repeat; defaults to the first strong sample.",
    )
    parser.add_argument(
        "--max-score-range",
        type=int,
        default=1,
        help="Maximum allowed score range across repeats (default: 1).",
    )
    args = parser.parse_args()

    dataset, rubric = load_dataset(args.dataset)
    report = evaluate_dataset(
        dataset,
        rubric,
        repeat_count=args.repeat_count,
        repeat_sample_id=args.repeat_sample_id,
        max_score_range=args.max_score_range,
    )

    print(f"Dataset: {dataset.name}")
    print(f"Rubric: {rubric.name}")
    print("Mean score by answer quality:")
    for category in QUALITY_CATEGORIES:
        print(f"  {category.title():<7} {report.category_means[category]:.2f}/5")

    ordering_status = "PASS" if report.ordering_passed else "FAIL"
    print(
        f"Score order (strong > average > weak): {ordering_status}"
    )
    consistency_status = "PASS" if report.consistency_passed else "FAIL"
    repeated_scores = ", ".join(str(score) for score in report.repeated_scores)
    print(
        f"Repeated answer scores ({len(report.repeated_scores)} runs): "
        f"{repeated_scores}"
    )
    print(
        f"Consistency (range {report.max_repeat_range}, "
        f"allowed {args.max_score_range}): {consistency_status}"
    )

    return 0 if report.ordering_passed and report.consistency_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
