import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .agents.hr_agent import HREvaluation, evaluate_communication
from .agents.interviewer import InterviewQuestion, ask_question
from .agents.technical_evaluator import TechnicalEvaluation, evaluate_answer
from .schemas import Rubric, SharedState, TranscriptMessage

WEAK_TECHNICAL_RATIO_MAX = 0.25
STRONG_TECHNICAL_RATIO_MIN = 0.75
STRONG_HR_AVERAGE_MIN = 4

# Shared bounded executor for synchronous callers (e.g. CLI); async FastAPI uses asyncio.to_thread.
_EVALUATOR_EXECUTOR = ThreadPoolExecutor(
    max_workers=8,
    thread_name_prefix="terravyn-eval",
)


def _normalize_technical_score(score: int, rubric: Rubric) -> float:
    span = rubric.max_score - rubric.min_score
    return (score - rubric.min_score) / span


@dataclass(frozen=True)
class OrchestrationResult:
    technical_evaluation: TechnicalEvaluation
    hr_evaluation: HREvaluation
    next_question: str | None
    report_ready: bool
    follow_up: bool
    difficulty_raised: bool


@dataclass(frozen=True)
class TurnEvaluationRouting:
    technical_evaluation: TechnicalEvaluation
    hr_evaluation: HREvaluation
    report_ready: bool
    follow_up: bool
    difficulty_raised: bool


def _validate_and_append_answer(
    state: SharedState,
    question: str,
    answer: str,
) -> tuple[str, str]:
    question = question.strip()
    answer = answer.strip()
    if not question:
        raise ValueError("question must not be empty")
    if not answer:
        raise ValueError("answer must not be empty")
    if not state.transcript:
        raise ValueError("transcript must end with the current interviewer question")

    last_message = state.transcript[-1]
    if last_message.role != "interviewer" or last_message.content.strip() != question:
        raise ValueError("transcript must end with the current interviewer question")

    state.transcript.append(TranscriptMessage(role="candidate", content=answer))
    return question, answer


def _apply_evaluations_and_routing(
    state: SharedState,
    rubric: Rubric,
    technical_evaluation: TechnicalEvaluation,
    hr_evaluation: HREvaluation,
) -> TurnEvaluationRouting:
    missed_points = (
        "; ".join(technical_evaluation.missed_points)
        if technical_evaluation.missed_points
        else "none identified"
    )
    evaluation_notes = (
        f"Technical evaluation: {technical_evaluation.score}/"
        f"{rubric.max_score}; missed points: {missed_points}.\n"
        "Communication evaluation: "
        f"structure {hr_evaluation.structure_score}/5, "
        f"clarity {hr_evaluation.clarity_score}/5, "
        f"confidence {hr_evaluation.confidence_score}/5; "
        f"feedback: {hr_evaluation.feedback}"
    )
    state.notes = "\n".join(
        note for note in (state.notes.strip(), evaluation_notes) if note
    )

    state.question_count += 1
    if state.question_count >= state.max_questions:
        return TurnEvaluationRouting(
            technical_evaluation=technical_evaluation,
            hr_evaluation=hr_evaluation,
            report_ready=True,
            follow_up=False,
            difficulty_raised=False,
        )

    technical_ratio = _normalize_technical_score(technical_evaluation.score, rubric)
    follow_up = technical_ratio <= WEAK_TECHNICAL_RATIO_MAX
    hr_average = (
        hr_evaluation.structure_score
        + hr_evaluation.clarity_score
        + hr_evaluation.confidence_score
    ) / 3
    difficulty_raised = (
        not follow_up
        and technical_ratio >= STRONG_TECHNICAL_RATIO_MIN
        and hr_average >= STRONG_HR_AVERAGE_MIN
    )
    if difficulty_raised:
        difficulty_levels = ("easy", "medium", "hard")
        current_level = difficulty_levels.index(state.difficulty)
        if current_level < len(difficulty_levels) - 1:
            state.difficulty = difficulty_levels[current_level + 1]

    return TurnEvaluationRouting(
        technical_evaluation=technical_evaluation,
        hr_evaluation=hr_evaluation,
        report_ready=False,
        follow_up=follow_up,
        difficulty_raised=difficulty_raised,
    )


def record_next_question(
    state: SharedState,
    interviewer_result: InterviewQuestion,
) -> str:
    next_question = interviewer_result.question
    if interviewer_result.topic not in state.asked_topics:
        state.asked_topics.append(interviewer_result.topic)
    state.transcript.append(
        TranscriptMessage(role="interviewer", content=next_question)
    )
    return next_question


def process_answer(
    state: SharedState,
    question: str,
    answer: str,
    rubric: Rubric,
) -> OrchestrationResult:
    question, answer = _validate_and_append_answer(state, question, answer)

    technical_future = _EVALUATOR_EXECUTOR.submit(
        evaluate_answer, question, answer, rubric
    )
    hr_future = _EVALUATOR_EXECUTOR.submit(evaluate_communication, question, answer)
    technical_evaluation = technical_future.result()
    hr_evaluation = hr_future.result()

    routing = _apply_evaluations_and_routing(
        state, rubric, technical_evaluation, hr_evaluation
    )
    if routing.report_ready:
        return OrchestrationResult(
            technical_evaluation=technical_evaluation,
            hr_evaluation=hr_evaluation,
            next_question=None,
            report_ready=True,
            follow_up=False,
            difficulty_raised=False,
        )

    interviewer_result = ask_question(state, rubric, follow_up=routing.follow_up)
    next_question = record_next_question(state, interviewer_result)
    return OrchestrationResult(
        technical_evaluation=technical_evaluation,
        hr_evaluation=hr_evaluation,
        next_question=next_question,
        report_ready=False,
        follow_up=routing.follow_up,
        difficulty_raised=routing.difficulty_raised,
    )


async def evaluate_turn_async(
    state: SharedState,
    question: str,
    answer: str,
    rubric: Rubric,
) -> TurnEvaluationRouting:
    question, answer = _validate_and_append_answer(state, question, answer)

    technical_evaluation, hr_evaluation = await asyncio.gather(
        asyncio.to_thread(evaluate_answer, question, answer, rubric),
        asyncio.to_thread(evaluate_communication, question, answer),
    )
    return _apply_evaluations_and_routing(
        state, rubric, technical_evaluation, hr_evaluation
    )


async def process_answer_async(
    state: SharedState,
    question: str,
    answer: str,
    rubric: Rubric,
) -> OrchestrationResult:
    routing = await evaluate_turn_async(state, question, answer, rubric)
    if routing.report_ready:
        return OrchestrationResult(
            technical_evaluation=routing.technical_evaluation,
            hr_evaluation=routing.hr_evaluation,
            next_question=None,
            report_ready=True,
            follow_up=False,
            difficulty_raised=False,
        )

    interviewer_result = await asyncio.to_thread(
        ask_question,
        state,
        rubric,
        follow_up=routing.follow_up,
    )
    next_question = record_next_question(state, interviewer_result)
    return OrchestrationResult(
        technical_evaluation=routing.technical_evaluation,
        hr_evaluation=routing.hr_evaluation,
        next_question=next_question,
        report_ready=False,
        follow_up=routing.follow_up,
        difficulty_raised=routing.difficulty_raised,
    )
