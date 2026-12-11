import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, Awaitable, Callable, TypeVar
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from openai import OpenAIError
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pymongo import DESCENDING, ReturnDocument
from pymongo.collection import Collection

from . import db
from .agents.coach import CoachReport, generate_coach_report
from .agents.hr_agent import HREvaluation
from .agents.interviewer import InterviewQuestion, ask_question, ask_question_stream
from .agents.technical_evaluator import TechnicalEvaluation
from .auth import CurrentUser
from .llm import LLMConfigurationError, LLMServiceError
from .orchestrator import (
    OrchestrationResult,
    evaluate_turn_async,
    process_answer,
    process_answer_async,
    record_next_question,
)
from .rate_limit import llm_rate_limiter
from .schemas import (
    Difficulty,
    Rubric,
    RubricCriterion,
    Session,
    TranscriptMessage,
    TurnEvaluation,
)

logger = logging.getLogger(__name__)
T = TypeVar("T")
_DEFAULT_PROCESS_ANSWER = process_answer
_DEFAULT_ASK_QUESTION = ask_question

SESSION_LOCK_TTL_SECONDS = 120
MAX_ROLE_LENGTH = 120
MAX_FOCUS_LENGTH = 120
MAX_QUESTIONS_LIMIT = 50
MAX_ANSWER_LENGTH = 4000

router = APIRouter(prefix="/api/sessions", tags=["sessions"])
rubrics_router = APIRouter(prefix="/api/rubrics", tags=["rubrics"])
RUBRICS_DIR = Path(__file__).resolve().parent / "rubrics"


class CreateSessionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    role: str = Field(min_length=1, max_length=MAX_ROLE_LENGTH)
    difficulty: Difficulty = "medium"
    max_questions: int = Field(default=10, ge=1, le=MAX_QUESTIONS_LIMIT)
    rubric_name: str = "backend_intern"
    focus: str = Field(
        default="Balanced interview",
        min_length=1,
        max_length=MAX_FOCUS_LENGTH,
    )


class SubmitAnswerRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    answer: str = Field(min_length=1, max_length=MAX_ANSWER_LENGTH)


class SessionAnswerResponse(BaseModel):
    id: UUID
    technical_evaluation: TechnicalEvaluation
    hr_evaluation: HREvaluation
    next_question: str | None
    report_ready: bool
    follow_up: bool
    difficulty_raised: bool


class SessionFinishResponse(BaseModel):
    id: UUID
    report: CoachReport


class SessionSummary(BaseModel):
    id: UUID
    role: str
    difficulty: Difficulty
    question_count: int
    max_questions: int
    finished: bool
    min_score: int = 1
    max_score: int = 5
    overall_score: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None


class SessionDetail(Session):
    rubric_name: str
    finished: bool
    report: CoachReport | None = None


class RubricOption(BaseModel):
    id: str
    name: str
    min_score: int = 1
    max_score: int = 5
    criteria: list[RubricCriterion]


def get_sessions_collection() -> Collection[dict[str, Any]]:
    return db.db["sessions"]


SessionsCollection = Annotated[
    Collection[dict[str, Any]],
    Depends(get_sessions_collection),
]


def _load_rubric(rubric_name: str) -> Rubric:
    if not rubric_name.isidentifier():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="rubric_name must be a rubric identifier",
        )
    rubric_path = RUBRICS_DIR / f"{rubric_name}.json"
    try:
        with rubric_path.open(encoding="utf-8") as rubric_file:
            return Rubric.model_validate(json.load(rubric_file))
    except FileNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Rubric not found",
        ) from error
    except (json.JSONDecodeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Configured rubric is invalid",
        ) from error


def _load_session(document: dict[str, Any]) -> Session:
    session_fields = Session.model_fields
    data = {
        field: document[field]
        for field in session_fields
        if field in document
    }
    return Session.model_validate(data)


def _find_owned_session_document(
    collection: Collection[dict[str, Any]],
    session_id: UUID,
    user_id: UUID,
) -> dict[str, Any]:
    document = collection.find_one(
        {"_id": str(session_id), "user_id": str(user_id)}
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )
    return document


def _acquire_session_lock(
    collection: Collection[dict[str, Any]],
    session_id: UUID,
    user_id: UUID,
) -> tuple[dict[str, Any], str]:
    now = datetime.now(timezone.utc)
    lock_token = str(uuid4())
    expires_at = (now + timedelta(seconds=SESSION_LOCK_TTL_SECONDS)).isoformat()
    document = collection.find_one_and_update(
        {
            "_id": str(session_id),
            "user_id": str(user_id),
            "finished": False,
            "$or": [
                {"processing_token": None},
                {"processing_token": {"$exists": False}},
                {"processing_expires_at": {"$lte": now.isoformat()}},
            ],
        },
        {
            "$set": {
                "processing_token": lock_token,
                "processing_expires_at": expires_at,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if document is not None:
        return document, lock_token

    existing = _find_owned_session_document(collection, session_id, user_id)
    if existing.get("finished"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Session is already finished",
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "Another request is already processing this session. "
            "Please wait and try again."
        ),
    )


def _release_session_lock(
    collection: Collection[dict[str, Any]],
    session_id: UUID,
    user_id: UUID,
    lock_token: str,
) -> None:
    collection.update_one(
        {
            "_id": str(session_id),
            "user_id": str(user_id),
            "processing_token": lock_token,
        },
        {
            "$set": {
                "processing_token": None,
                "processing_expires_at": None,
            }
        },
    )


def enforce_llm_rate_limit(current_user: CurrentUser) -> None:
    allowed, retry_after = llm_rate_limiter.check(f"user:{current_user.id}")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Too many AI requests. "
                f"Please wait {retry_after} seconds and try again."
            ),
            headers={"Retry-After": str(retry_after)},
        )


def _persist_state(
    collection: Collection[dict[str, Any]],
    session: Session,
    *,
    expected_version: int,
    lock_token: str,
    **updates: Any,
) -> None:
    session.version = expected_version + 1
    values = session.model_dump(mode="json")
    values.update(updates)
    values["processing_token"] = None
    values["processing_expires_at"] = None
    result = collection.update_one(
        {
            "_id": str(session.id),
            "user_id": str(session.user_id),
            "version": expected_version,
            "processing_token": lock_token,
        },
        {"$set": values},
    )
    if result.matched_count != 1:
        existing = collection.find_one(
            {"_id": str(session.id), "user_id": str(session.user_id)}
        )
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Session state changed concurrently. Please refresh and try again.",
        )


def _run_llm_step(action: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    try:
        return action(*args, **kwargs)
    except LLMConfigurationError as error:
        logger.error("LLM configuration error: %s", error)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI interviewer service is not configured.",
        ) from error
    except (
        LLMServiceError,
        OpenAIError,
        ValidationError,
        ValueError,
        TypeError,
    ) as error:
        logger.exception("AI step failed: %s", error)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "The AI interviewer could not generate a valid response. "
                "Please try again."
            ),
        ) from error


async def _run_llm_step_async(
    action: Callable[..., Awaitable[T]],
    *args: Any,
    **kwargs: Any,
) -> T:
    try:
        return await action(*args, **kwargs)
    except LLMConfigurationError as error:
        logger.error("LLM configuration error: %s", error)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI interviewer service is not configured.",
        ) from error
    except (
        LLMServiceError,
        OpenAIError,
        ValidationError,
        ValueError,
        TypeError,
    ) as error:
        logger.exception("AI step failed: %s", error)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "The AI interviewer could not generate a valid response. "
                "Please try again."
            ),
        ) from error


def _format_sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("", response_model=Session, status_code=status.HTTP_201_CREATED)
async def create_session(
    request: CreateSessionRequest,
    collection: SessionsCollection,
    current_user: CurrentUser,
    _: Annotated[None, Depends(enforce_llm_rate_limit)],
) -> Session:
    rubric = await asyncio.to_thread(_load_rubric, request.rubric_name)
    valid_focuses = {"Balanced interview"} | {
        criterion.name for criterion in rubric.criteria
    }
    if request.focus not in valid_focuses:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="focus must be Balanced interview or a rubric criterion",
        )
    session = Session(
        user_id=current_user.id,
        role=request.role,
        focus=request.focus,
        difficulty=request.difficulty,
        max_questions=request.max_questions,
        min_score=rubric.min_score,
        max_score=rubric.max_score,
    )
    first_question = await _run_llm_step_async(
        asyncio.to_thread,
        ask_question,
        session,
        rubric,
    )
    session.transcript.append(
        TranscriptMessage(role="interviewer", content=first_question.question)
    )
    session.asked_topics.append(first_question.topic)
    document = session.model_dump(mode="json")
    document.update(
        {
            "_id": str(session.id),
            "user_id": str(current_user.id),
            "rubric_name": request.rubric_name,
            "finished": False,
            "report": None,
            "processing_token": None,
            "processing_expires_at": None,
        }
    )
    await asyncio.to_thread(collection.insert_one, document)
    return session


@router.post(
    "/{session_id}/answer",
    response_model=SessionAnswerResponse,
)
async def submit_answer(
    session_id: UUID,
    request: SubmitAnswerRequest,
    collection: SessionsCollection,
    current_user: CurrentUser,
    _: Annotated[None, Depends(enforce_llm_rate_limit)],
) -> SessionAnswerResponse:
    document, lock_token = await asyncio.to_thread(
        _acquire_session_lock,
        collection,
        session_id,
        current_user.id,
    )
    committed = False
    try:
        session = _load_session(document)
        expected_version = session.version
        rubric = await asyncio.to_thread(_load_rubric, document["rubric_name"])
        if not session.transcript or session.transcript[-1].role != "interviewer":
            raise HTTPException(
                status_code=409,
                detail="Session has no unanswered interviewer question",
            )
        if process_answer is _DEFAULT_PROCESS_ANSWER:
            result: OrchestrationResult = await _run_llm_step_async(
                process_answer_async,
                session,
                session.transcript[-1].content,
                request.answer,
                rubric,
            )
        else:
            result = await _run_llm_step_async(
                asyncio.to_thread,
                process_answer,
                session,
                session.transcript[-1].content,
                request.answer,
                rubric,
            )
        turn_evaluation = TurnEvaluation(
            technical_evaluation=result.technical_evaluation,
            hr_evaluation=result.hr_evaluation,
            follow_up=result.follow_up,
            difficulty_raised=result.difficulty_raised,
        )
        session.evaluations.append(turn_evaluation)
        session.updated_at = datetime.now(timezone.utc)
        await asyncio.to_thread(
            _persist_state,
            collection,
            session,
            expected_version=expected_version,
            lock_token=lock_token,
        )
        committed = True
        return SessionAnswerResponse(
            id=session.id,
            technical_evaluation=result.technical_evaluation,
            hr_evaluation=result.hr_evaluation,
            next_question=result.next_question,
            report_ready=result.report_ready,
            follow_up=result.follow_up,
            difficulty_raised=result.difficulty_raised,
        )
    finally:
        if not committed:
            await asyncio.to_thread(
                _release_session_lock,
                collection,
                session_id,
                current_user.id,
                lock_token,
            )


@router.post("/{session_id}/answer/stream")
async def submit_answer_stream(
    session_id: UUID,
    request: SubmitAnswerRequest,
    collection: SessionsCollection,
    current_user: CurrentUser,
    _: Annotated[None, Depends(enforce_llm_rate_limit)],
) -> StreamingResponse:
    document, lock_token = await asyncio.to_thread(
        _acquire_session_lock,
        collection,
        session_id,
        current_user.id,
    )
    try:
        session = _load_session(document)
        expected_version = session.version
        rubric = await asyncio.to_thread(_load_rubric, document["rubric_name"])
        if not session.transcript or session.transcript[-1].role != "interviewer":
            raise HTTPException(
                status_code=409,
                detail="Session has no unanswered interviewer question",
            )
    except BaseException:
        await asyncio.to_thread(
            _release_session_lock,
            collection,
            session_id,
            current_user.id,
            lock_token,
        )
        raise

    current_question = session.transcript[-1].content

    async def event_stream():
        committed = False
        try:
            if process_answer is not _DEFAULT_PROCESS_ANSWER:
                result = await asyncio.to_thread(
                    process_answer,
                    session,
                    current_question,
                    request.answer,
                    rubric,
                )
                yield _format_sse(
                    "evaluation",
                    {
                        "technical_evaluation": result.technical_evaluation.model_dump(mode="json"),
                        "hr_evaluation": result.hr_evaluation.model_dump(mode="json"),
                        "follow_up": result.follow_up,
                        "difficulty_raised": result.difficulty_raised,
                    },
                )
                if result.next_question:
                    yield _format_sse("question_delta", {"delta": result.next_question})
            else:
                routing = await evaluate_turn_async(
                    session,
                    current_question,
                    request.answer,
                    rubric,
                )
                yield _format_sse(
                    "evaluation",
                    {
                        "technical_evaluation": routing.technical_evaluation.model_dump(mode="json"),
                        "hr_evaluation": routing.hr_evaluation.model_dump(mode="json"),
                        "follow_up": routing.follow_up,
                        "difficulty_raised": routing.difficulty_raised,
                    },
                )

                next_question: str | None = None
                if not routing.report_ready:
                    if ask_question is not _DEFAULT_ASK_QUESTION:
                        interviewer_result = await asyncio.to_thread(
                            ask_question,
                            session,
                            rubric,
                            follow_up=routing.follow_up,
                        )
                        next_question = record_next_question(session, interviewer_result)
                        yield _format_sse("question_delta", {"delta": next_question})
                    else:
                        interviewer_result: InterviewQuestion | None = None
                        async for kind, value in ask_question_stream(
                            session,
                            rubric,
                            follow_up=routing.follow_up,
                        ):
                            if kind == "delta":
                                yield _format_sse("question_delta", {"delta": str(value)})
                            elif isinstance(value, InterviewQuestion):
                                interviewer_result = value
                        if interviewer_result is None:
                            raise LLMServiceError("Interviewer stream produced no question")
                        next_question = record_next_question(session, interviewer_result)

                result = OrchestrationResult(
                    technical_evaluation=routing.technical_evaluation,
                    hr_evaluation=routing.hr_evaluation,
                    next_question=next_question,
                    report_ready=routing.report_ready,
                    follow_up=routing.follow_up,
                    difficulty_raised=routing.difficulty_raised,
                )

            turn_evaluation = TurnEvaluation(
                technical_evaluation=result.technical_evaluation,
                hr_evaluation=result.hr_evaluation,
                follow_up=result.follow_up,
                difficulty_raised=result.difficulty_raised,
            )
            session.evaluations.append(turn_evaluation)
            session.updated_at = datetime.now(timezone.utc)
            await asyncio.to_thread(
                _persist_state,
                collection,
                session,
                expected_version=expected_version,
                lock_token=lock_token,
            )
            committed = True

            payload = SessionAnswerResponse(
                id=session.id,
                technical_evaluation=result.technical_evaluation,
                hr_evaluation=result.hr_evaluation,
                next_question=result.next_question,
                report_ready=result.report_ready,
                follow_up=result.follow_up,
                difficulty_raised=result.difficulty_raised,
            )
            yield _format_sse("done", payload.model_dump(mode="json"))
        except LLMConfigurationError as error:
            logger.error("LLM configuration error during stream: %s", error)
            yield _format_sse("error", {"detail": "AI interviewer service is not configured."})
        except HTTPException as error:
            yield _format_sse("error", {"detail": str(error.detail)})
        except (
            LLMServiceError,
            OpenAIError,
            ValidationError,
            ValueError,
            TypeError,
        ) as error:
            logger.exception("AI streaming step failed: %s", error)
            yield _format_sse(
                "error",
                {
                    "detail": (
                        "The AI interviewer could not generate a valid response. "
                        "Please try again."
                    )
                },
            )
        finally:
            if not committed:
                await asyncio.shield(
                    asyncio.to_thread(
                        _release_session_lock,
                        collection,
                        session_id,
                        current_user.id,
                        lock_token,
                    )
                )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/{session_id}/finish",
    response_model=SessionFinishResponse,
)
async def finish_session(
    session_id: UUID,
    collection: SessionsCollection,
    current_user: CurrentUser,
    _: Annotated[None, Depends(enforce_llm_rate_limit)],
) -> SessionFinishResponse:
    existing = await asyncio.to_thread(
        _find_owned_session_document,
        collection,
        session_id,
        current_user.id,
    )
    if existing.get("report") is not None:
        existing_session = _load_session(existing)
        return SessionFinishResponse(
            id=session_id,
            report=CoachReport.model_validate(
                existing["report"],
                context={
                    "min_score": existing_session.min_score,
                    "max_score": existing_session.max_score,
                },
            ),
        )

    try:
        document, lock_token = await asyncio.to_thread(
            _acquire_session_lock,
            collection,
            session_id,
            current_user.id,
        )
    except HTTPException as error:
        if error.status_code == status.HTTP_409_CONFLICT:
            refreshed = await asyncio.to_thread(
                _find_owned_session_document,
                collection,
                session_id,
                current_user.id,
            )
            if refreshed.get("report") is not None:
                refreshed_session = _load_session(refreshed)
                return SessionFinishResponse(
                    id=session_id,
                    report=CoachReport.model_validate(
                        refreshed["report"],
                        context={
                            "min_score": refreshed_session.min_score,
                            "max_score": refreshed_session.max_score,
                        },
                    ),
                )
        raise

    committed = False
    try:
        session = _load_session(document)
        expected_version = session.version
        if session.question_count == 0:
            raise HTTPException(
                status_code=409,
                detail="Session must contain at least one answered question",
            )
        rubric = await asyncio.to_thread(_load_rubric, document["rubric_name"])
        report = await _run_llm_step_async(
            asyncio.to_thread,
            generate_coach_report,
            session,
            rubric,
        )
        now = datetime.now(timezone.utc)
        session.completed_at = now
        session.updated_at = now
        await asyncio.to_thread(
            _persist_state,
            collection,
            session,
            expected_version=expected_version,
            lock_token=lock_token,
            finished=True,
            report=report.model_dump(mode="json"),
        )
        committed = True
        return SessionFinishResponse(id=session.id, report=report)
    finally:
        if not committed:
            await asyncio.to_thread(
                _release_session_lock,
                collection,
                session_id,
                current_user.id,
                lock_token,
            )


@router.get("/{session_id}", response_model=SessionDetail)
async def get_session(
    session_id: UUID,
    collection: SessionsCollection,
    current_user: CurrentUser,
) -> SessionDetail:
    document = await asyncio.to_thread(
        _find_owned_session_document,
        collection,
        session_id,
        current_user.id,
    )
    session = _load_session(document)
    raw_report = document.get("report")
    score_context = {"min_score": session.min_score, "max_score": session.max_score}
    return SessionDetail(
        **session.model_dump(),
        rubric_name=str(document.get("rubric_name", "backend_intern")),
        finished=bool(document.get("finished", False)),
        report=(
            CoachReport.model_validate(raw_report, context=score_context)
            if raw_report is not None
            else None
        ),
    )


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: UUID,
    collection: SessionsCollection,
    current_user: CurrentUser,
) -> Response:
    result = await asyncio.to_thread(
        collection.delete_one,
        {"_id": str(session_id), "user_id": str(current_user.id)},
    )
    if result.deleted_count != 1:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{session_id}/report", response_model=CoachReport)
async def get_session_report(
    session_id: UUID,
    collection: SessionsCollection,
    current_user: CurrentUser,
) -> CoachReport:
    document = await asyncio.to_thread(
        _find_owned_session_document,
        collection,
        session_id,
        current_user.id,
    )
    if document.get("report") is None:
        raise HTTPException(status_code=404, detail="Session report not found")
    session = _load_session(document)
    return CoachReport.model_validate(
        document["report"],
        context={"min_score": session.min_score, "max_score": session.max_score},
    )


def _fetch_session_page(
    collection: Collection[dict[str, Any]],
    query: dict[str, Any],
    offset: int,
    limit: int,
) -> tuple[int, list[dict[str, Any]]]:
    total_count = collection.count_documents(query)
    cursor = (
        collection.find(query)
        .sort("created_at", DESCENDING)
        .skip(offset)
        .limit(limit)
    )
    return total_count, list(cursor)


@router.get("", response_model=list[SessionSummary])
async def list_sessions(
    response: Response,
    collection: SessionsCollection,
    current_user: CurrentUser,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    finished: bool | None = Query(default=None),
) -> list[SessionSummary]:
    query: dict[str, Any] = {"user_id": str(current_user.id)}
    if finished is not None:
        query["finished"] = finished

    total_count, documents = await asyncio.to_thread(
        _fetch_session_page,
        collection,
        query,
        offset,
        limit,
    )
    response.headers["X-Total-Count"] = str(total_count)

    summaries = []
    for document in documents:
        session = _load_session(document)
        raw_report = document.get("report")
        overall_score = (
            raw_report.get("overall_score")
            if isinstance(raw_report, dict)
            else None
        )
        summaries.append(
            SessionSummary(
                id=session.id,
                role=session.role,
                difficulty=session.difficulty,
                question_count=session.question_count,
                max_questions=session.max_questions,
                finished=bool(document.get("finished", False)),
                min_score=session.min_score,
                max_score=session.max_score,
                overall_score=overall_score,
                created_at=session.created_at,
                updated_at=session.updated_at,
                completed_at=session.completed_at,
            )
        )
    return summaries


def _load_all_rubrics() -> list[RubricOption]:
    rubrics: list[RubricOption] = []
    for rubric_path in sorted(RUBRICS_DIR.glob("*.json")):
        rubric_id = rubric_path.stem
        if not rubric_id.isidentifier():
            continue
        rubric = _load_rubric(rubric_id)
        rubrics.append(
            RubricOption(
                id=rubric_id,
                name=rubric.name,
                min_score=rubric.min_score,
                max_score=rubric.max_score,
                criteria=rubric.criteria,
            )
        )
    return rubrics


@rubrics_router.get("", response_model=list[RubricOption])
async def list_rubrics() -> list[RubricOption]:
    return await asyncio.to_thread(_load_all_rubrics)
