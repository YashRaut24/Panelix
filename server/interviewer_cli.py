import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from pymongo.collection import Collection
from pymongo.errors import PyMongoError

from . import db
from .agents.coach import CoachReport, generate_coach_report
from .agents.interviewer import InterviewQuestion, ask_question
from .orchestrator import OrchestrationResult, process_answer
from .schemas import (
    Difficulty,
    Rubric,
    Session,
    SharedState,
    TranscriptMessage,
    TurnEvaluation,
)

logger = logging.getLogger(__name__)

BALANCED_FOCUS = "Balanced interview"
DEFAULT_CLI_USER_ID = UUID("00000000-0000-0000-0000-000000000000")
DEFAULT_RUBRIC_PATH = Path(__file__).resolve().parent / "rubrics" / "backend_intern.json"


def load_rubric(path: Path) -> Rubric:
    with path.open(encoding="utf-8") as rubric_file:
        return Rubric.model_validate(json.load(rubric_file))


def validate_focus(focus: str, rubric: Rubric) -> str:
    cleaned = focus.strip()
    valid_focuses = {BALANCED_FOCUS} | {criterion.name for criterion in rubric.criteria}
    if cleaned not in valid_focuses:
        valid_list = ", ".join(sorted(valid_focuses))
        raise ValueError(f"focus must be one of: {valid_list}")
    return cleaned


def validate_max_questions(max_questions: int) -> int:
    if max_questions < 1 or max_questions > 50:
        raise ValueError("max_questions must be between 1 and 50")
    return max_questions


def resolve_cli_user_id(
    user_id: UUID | None = None,
    user_email: str | None = None,
    users_collection: Collection[dict[str, Any]] | None = None,
) -> UUID:
    if user_id is not None:
        return user_id
    if user_email and user_email.strip() and users_collection is not None:
        normalized = user_email.strip().lower()
        user_doc = users_collection.find_one({"email": normalized})
        if user_doc is None:
            raise ValueError(f"No user found with email {normalized!r}")
        return UUID(str(user_doc["_id"]))
    return DEFAULT_CLI_USER_ID


def _build_session_document(
    session: Session,
    rubric_name: str,
    *,
    finished: bool,
    report: CoachReport | None,
) -> dict[str, Any]:
    document = session.model_dump(mode="json")
    document.update(
        {
            "_id": str(session.id),
            "user_id": str(session.user_id),
            "rubric_name": rubric_name,
            "finished": finished,
            "report": report.model_dump(mode="json") if report is not None else None,
            "processing_token": None,
            "processing_expires_at": None,
        }
    )
    return document


def _save_session(
    collection: Collection[dict[str, Any]] | None,
    session: Session,
    rubric_name: str,
    *,
    is_new: bool = False,
    finished: bool = False,
    report: CoachReport | None = None,
) -> None:
    if collection is None:
        return
    if not is_new:
        session.version += 1
    session.updated_at = datetime.now(timezone.utc)
    if finished and session.completed_at is None:
        session.completed_at = session.updated_at

    document = _build_session_document(
        session,
        rubric_name,
        finished=finished,
        report=report,
    )
    try:
        if is_new:
            collection.insert_one(document)
        else:
            collection.update_one({"_id": str(session.id)}, {"$set": document})
    except PyMongoError as error:
        logger.warning("Failed to persist CLI session %s: %s", session.id, error)
        print(f"Warning: could not persist session to MongoDB ({error}).")


def _generate_report(state: SharedState, rubric: Rubric) -> CoachReport:
    return (
        generate_coach_report(state)
        if rubric.min_score == 1 and rubric.max_score == 5
        else generate_coach_report(state, rubric)
    )


def _record_question(
    state: SharedState,
    interview_question: InterviewQuestion,
) -> None:
    if interview_question.topic not in state.asked_topics:
        state.asked_topics.append(interview_question.topic)
    state.transcript.append(
        TranscriptMessage(
            role="interviewer",
            content=interview_question.question,
        )
    )


def _record_turn_evaluation(
    session: Session,
    result: OrchestrationResult,
) -> None:
    session.evaluations.append(
        TurnEvaluation(
            technical_evaluation=result.technical_evaluation,
            hr_evaluation=result.hr_evaluation,
            follow_up=result.follow_up,
            difficulty_raised=result.difficulty_raised,
        )
    )


def _print_report(report: CoachReport) -> None:
    print("\nInterview report:")
    print(report.model_dump_json(indent=2))


def run_interview(
    role: str,
    difficulty: Difficulty,
    rubric: Rubric,
    max_questions: int = 10,
    focus: str = BALANCED_FOCUS,
    *,
    rubric_name: str = "backend_intern",
    user_id: UUID = DEFAULT_CLI_USER_ID,
    collection: Collection[dict[str, Any]] | None = None,
) -> Session:
    cleaned_role = role.strip()
    if not cleaned_role or len(cleaned_role) > 120:
        raise ValueError("role must be between 1 and 120 characters")
    validate_max_questions(max_questions)
    validated_focus = validate_focus(focus, rubric)

    state = Session(
        user_id=user_id,
        role=cleaned_role,
        focus=validated_focus,
        difficulty=difficulty,
        max_questions=max_questions,
        min_score=rubric.min_score,
        max_score=rubric.max_score,
    )
    print("Interview session. Type /quit to end.")

    interview_question = ask_question(state, rubric)
    _record_question(state, interview_question)
    _save_session(collection, state, rubric_name, is_new=True, finished=False)
    if collection is not None:
        print(f"Session ID: {state.id}")

    while True:
        question = state.transcript[-1].content
        print(f"\nInterviewer: {question}")

        while True:
            try:
                answer = input("You: ").strip()
            except EOFError:
                answer = "/quit"

            if answer.casefold() in {"/quit", "quit", "exit"}:
                if state.question_count >= 1:
                    report = _generate_report(state, rubric)
                    _print_report(report)
                    _save_session(
                        collection,
                        state,
                        rubric_name,
                        finished=True,
                        report=report,
                    )
                else:
                    print("\nEnded before answering any questions; no report generated.")
                return state
            if answer:
                break
            print("Please enter an answer or type /quit.")

        result = process_answer(state, question, answer, rubric)
        _record_turn_evaluation(state, result)
        print(
            "\nEvaluation:"
            f"\n  Technical score: {result.technical_evaluation.score}/"
            f"{rubric.max_score}"
            f"\n  Communication: structure "
            f"{result.hr_evaluation.structure_score}/5, clarity "
            f"{result.hr_evaluation.clarity_score}/5, confidence "
            f"{result.hr_evaluation.confidence_score}/5"
        )
        if result.report_ready:
            report = _generate_report(state, rubric)
            _print_report(report)
            _save_session(
                collection,
                state,
                rubric_name,
                finished=True,
                report=report,
            )
            return state

        _save_session(collection, state, rubric_name, finished=False)

        if result.next_question is None:
            raise RuntimeError("The interview ended without a report or next question")


def _positive_question_count(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"invalid integer value: {raw!r}") from error
    if value < 1 or value > 50:
        raise argparse.ArgumentTypeError("must be between 1 and 50")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run an interactive session with the Interviewer agent."
    )
    parser.add_argument("--role", default="backend intern")
    parser.add_argument(
        "--difficulty",
        choices=("easy", "medium", "hard"),
        default="medium",
    )
    parser.add_argument(
        "--rubric",
        type=Path,
        default=DEFAULT_RUBRIC_PATH,
    )
    parser.add_argument(
        "--max-questions",
        type=_positive_question_count,
        default=10,
    )
    parser.add_argument(
        "--focus",
        default=BALANCED_FOCUS,
        help="Balanced interview or a criterion name from the selected rubric.",
    )
    parser.add_argument(
        "--user-id",
        type=UUID,
        default=None,
        help="Optional user UUID to own the persisted MongoDB session.",
    )
    parser.add_argument(
        "--user-email",
        default=None,
        help="Optional registered user email to associate with the persisted MongoDB session.",
    )
    parser.add_argument(
        "--no-persist",
        action="store_true",
        help="Disable saving the CLI session to MongoDB.",
    )
    args = parser.parse_args()

    try:
        rubric = load_rubric(args.rubric)
        validated_focus = validate_focus(args.focus, rubric)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        parser.error(str(error))

    sessions_collection: Collection[dict[str, Any]] | None = None
    user_id = DEFAULT_CLI_USER_ID
    if not args.no_persist:
        ok, ping_error = db.ping_database()
        if ok:
            db.ensure_indexes()
            database = db.get_db()
            sessions_collection = database["sessions"]
            try:
                user_id = resolve_cli_user_id(
                    user_id=args.user_id,
                    user_email=args.user_email,
                    users_collection=database["users"],
                )
            except ValueError as error:
                parser.error(str(error))
        else:
            if args.user_email:
                parser.error(
                    f"Cannot look up --user-email because MongoDB is unavailable ({ping_error})."
                )
            print("Warning: MongoDB is unavailable; running without persistence.")

    try:
        run_interview(
            args.role,
            args.difficulty,
            rubric,
            max_questions=args.max_questions,
            focus=validated_focus,
            rubric_name=args.rubric.stem,
            user_id=user_id,
            collection=sessions_collection,
        )
    except KeyboardInterrupt:
        print("\nInterview ended.")
    finally:
        if not args.no_persist:
            db.close_client()


if __name__ == "__main__":
    main()
