from datetime import datetime, timezone
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

Difficulty = Literal["easy", "medium", "hard"]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _strip_text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _clean_points(value: object) -> object:
    if not isinstance(value, list):
        return value
    cleaned: list[object] = []
    for item in value:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped:
                cleaned.append(stripped)
        else:
            cleaned.append(item)
    return cleaned


TechnicalEvaluationText = Annotated[
    str,
    BeforeValidator(_strip_text),
    Field(min_length=1),
]
MissedPointsList = Annotated[
    list[TechnicalEvaluationText],
    BeforeValidator(_clean_points),
]


class TechnicalEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    score: int
    missed_points: MissedPointsList
    ideal_answer: TechnicalEvaluationText


HRFeedback = Annotated[str, Field(min_length=1)]


class HREvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    structure_score: int = Field(ge=1, le=5)
    clarity_score: int = Field(ge=1, le=5)
    confidence_score: int = Field(ge=1, le=5)
    feedback: HRFeedback

    @field_validator("feedback")
    @classmethod
    def feedback_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("feedback must not be blank")
        return value


class TurnEvaluation(BaseModel):
    technical_evaluation: TechnicalEvaluation
    hr_evaluation: HREvaluation
    follow_up: bool = False
    difficulty_raised: bool = False


class TranscriptMessage(BaseModel):
    role: str = Field(min_length=1)
    content: str


class SharedState(BaseModel):
    role: str = Field(min_length=1, max_length=120)
    focus: str = Field(default="Balanced interview", min_length=1, max_length=120)
    transcript: list[TranscriptMessage] = Field(default_factory=list)
    asked_topics: list[str] = Field(default_factory=list)
    notes: str = ""
    difficulty: Difficulty = "medium"
    question_count: int = Field(default=0, ge=0)
    max_questions: int = Field(default=10, ge=1, le=50)


class Session(SharedState):
    id: UUID = Field(default_factory=uuid4)
    user_id: UUID
    version: int = Field(default=1, ge=1)
    min_score: int = Field(default=1, ge=1)
    max_score: int = Field(default=5, ge=2)
    evaluations: list[TurnEvaluation] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    completed_at: datetime | None = None


class RubricCriterion(BaseModel):
    name: str = Field(min_length=1)
    description: str
    weight: float = Field(ge=0, allow_inf_nan=False)


class Rubric(BaseModel):
    name: str = Field(min_length=1)
    criteria: list[RubricCriterion] = Field(min_length=1)
    min_score: int = Field(default=1, ge=1)
    max_score: int = Field(default=5, ge=2)

    @model_validator(mode="after")
    def validate_score_range(self) -> Self:
        if self.max_score <= self.min_score:
            raise ValueError("max_score must be greater than min_score")
        return self
