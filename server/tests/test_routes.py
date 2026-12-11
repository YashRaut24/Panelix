import copy
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient
from pymongo import ReturnDocument

from server import db
from server.auth import get_users_collection
from server.main import app
from server.rate_limit import reset_rate_limiters
from server.routes import get_sessions_collection
from server.orchestrator import OrchestrationResult, TurnEvaluationRouting
from server.agents.coach import CoachReport
from server.agents.hr_agent import HREvaluation
from server.agents.interviewer import InterviewQuestion
from server.agents.technical_evaluator import TechnicalEvaluation
from server.llm import LLMConfigurationError, LLMServiceError
from server.schemas import TranscriptMessage


class FakeUpdateResult:
    def __init__(self, matched_count: int) -> None:
        self.matched_count = matched_count


class FakeDeleteResult:
    def __init__(self, deleted_count: int) -> None:
        self.deleted_count = deleted_count


class FakeCursor:
    def __init__(self, documents: list[dict[str, object]]) -> None:
        self._documents = documents

    def sort(self, field: str, direction: int) -> "FakeCursor":
        self._documents = sorted(
            self._documents,
            key=lambda doc: str(doc.get(field) or ""),
            reverse=direction < 0,
        )
        return self

    def skip(self, count: int) -> "FakeCursor":
        self._documents = self._documents[count:]
        return self

    def limit(self, count: int) -> "FakeCursor":
        self._documents = self._documents[:count]
        return self

    def __iter__(self):
        return iter(self._documents)


def _matches_condition(value: object, condition: object, present: bool) -> bool:
    if isinstance(condition, dict):
        for op, expected in condition.items():
            if op == "$exists":
                if present != bool(expected):
                    return False
            elif op == "$lte":
                if not present or value is None or str(value) > str(expected):
                    return False
            else:
                raise ValueError(f"Unsupported query operator: {op}")
        return True
    return value == condition


def _matches_query(document: dict[str, object], query: dict[str, object]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches_query(document, branch) for branch in expected):  # type: ignore[arg-type]
                return False
        else:
            present = key in document
            if not _matches_condition(document.get(key), expected, present):
                return False
    return True


class FakeSessionsCollection:
    def __init__(self) -> None:
        self.documents: dict[str, dict[str, object]] = {}
        self._lock = threading.Lock()

    def insert_one(self, document: dict[str, object]) -> None:
        with self._lock:
            self.documents[str(document["_id"])] = copy.deepcopy(document)

    def find_one(self, query: dict[str, object]) -> dict[str, object] | None:
        with self._lock:
            for document in self.documents.values():
                if _matches_query(document, query):
                    return copy.deepcopy(document)
            return None

    def find(self, query: dict[str, object] | None = None) -> FakeCursor:
        with self._lock:
            if not query:
                matches = [copy.deepcopy(document) for document in self.documents.values()]
            else:
                matches = [
                    copy.deepcopy(document)
                    for document in self.documents.values()
                    if _matches_query(document, query)
                ]
            return FakeCursor(matches)

    def count_documents(self, query: dict[str, object]) -> int:
        with self._lock:
            return sum(
                1
                for document in self.documents.values()
                if _matches_query(document, query)
            )

    def find_one_and_update(
        self,
        query: dict[str, object],
        update: dict[str, dict[str, object]],
        return_document: object = ReturnDocument.AFTER,
    ) -> dict[str, object] | None:
        with self._lock:
            for document in self.documents.values():
                if _matches_query(document, query):
                    before = copy.deepcopy(document)
                    document.update(copy.deepcopy(update["$set"]))
                    return copy.deepcopy(document) if return_document == ReturnDocument.AFTER else before
            return None

    def update_one(
        self,
        query: dict[str, object],
        update: dict[str, dict[str, object]],
    ) -> FakeUpdateResult:
        with self._lock:
            for document in self.documents.values():
                if _matches_query(document, query):
                    document.update(copy.deepcopy(update["$set"]))
                    return FakeUpdateResult(1)
            return FakeUpdateResult(0)

    def delete_one(self, query: dict[str, object]) -> FakeDeleteResult:
        with self._lock:
            for key_id, document in list(self.documents.items()):
                if _matches_query(document, query):
                    del self.documents[key_id]
                    return FakeDeleteResult(1)
            return FakeDeleteResult(0)


def make_report() -> CoachReport:
    return CoachReport(
        overall_score=4,
        strengths=["Clear explanations."],
        weaknesses=["Add more detail about testing."],
        ideal_answers=[
            {
                "question": "What is an API?",
                "answer": "An API defines communication between components.",
            }
        ],
        seven_day_plan=[
            {
                "day": day,
                "focus": f"Topic {day}",
                "action": f"Practice exercise {day}.",
            }
            for day in range(1, 8)
        ],
    )


class SessionRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_rate_limiters()
        self.collection = FakeSessionsCollection()
        self.users = FakeSessionsCollection()
        app.dependency_overrides[get_sessions_collection] = lambda: self.collection
        app.dependency_overrides[get_users_collection] = lambda: self.users
        self.client = TestClient(app)
        auth_response = self.client.post(
            "/api/auth/register",
            json={
                "name": "Primary Candidate",
                "email": "primary@example.com",
                "password": "password123",
            },
        )
        self.assertEqual(auth_response.status_code, 201, auth_response.text)
        self.user_id = auth_response.json()["user"]["id"]
        self.token = auth_response.json()["access_token"]

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        reset_rate_limiters()

    @classmethod
    def tearDownClass(cls) -> None:
        db.client.close()

    def test_create_answer_finish_get_report_and_list(self) -> None:
        def create_focused_question(
            state: object,
            rubric: object,
        ) -> InterviewQuestion:
            self.assertEqual(state.focus, "API and HTTP fundamentals")
            return InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            )

        with patch(
            "server.routes.ask_question",
            side_effect=create_focused_question,
        ):
            create_response = self.client.post(
                "/api/sessions",
                json={
                    "role": "backend intern",
                    "max_questions": 2,
                    "focus": "API and HTTP fundamentals",
                },
            )
        self.assertEqual(create_response.status_code, 201)
        created = create_response.json()
        session_id = created["id"]
        self.assertEqual(created["transcript"][0]["content"], "What is an API?")
        self.assertEqual(created["asked_topics"], ["API and HTTP fundamentals"])
        self.assertEqual(created["focus"], "API and HTTP fundamentals")

        def fake_process_answer(
            state: object,
            question: str,
            answer: str,
            rubric: object,
        ) -> OrchestrationResult:
            state.transcript.append(
                TranscriptMessage(role="candidate", content=answer)
            )
            state.question_count += 1
            if state.question_count == 1:
                state.transcript.append(
                    TranscriptMessage(
                        role="interviewer",
                        content="How would you test an endpoint?",
                    )
                )
                state.asked_topics.append("Testing and code quality")
            return OrchestrationResult(
                technical_evaluation=TechnicalEvaluation(
                    score=4,
                    missed_points=[],
                    ideal_answer="An API defines communication between components.",
                ),
                hr_evaluation=HREvaluation(
                    structure_score=4,
                    clarity_score=4,
                    confidence_score=4,
                    feedback="Well structured.",
                ),
                next_question=(
                    "How would you test an endpoint?"
                    if state.question_count == 1
                    else None
                ),
                report_ready=state.question_count == state.max_questions,
                follow_up=False,
                difficulty_raised=False,
            )

        with patch(
            "server.routes.process_answer",
            side_effect=fake_process_answer,
        ):
            first_answer = self.client.post(
                f"/api/sessions/{session_id}/answer",
                json={"answer": "An API connects software components."},
            )
            self.assertEqual(first_answer.status_code, 200, first_answer.text)
            self.assertEqual(
                first_answer.json()["next_question"],
                "How would you test an endpoint?",
            )
            second_answer = self.client.post(
                f"/api/sessions/{session_id}/answer",
                json={"answer": "Test successful and failing cases."},
            )
        self.assertEqual(second_answer.status_code, 200, second_answer.text)
        self.assertTrue(second_answer.json()["report_ready"])
        self.assertIsNone(second_answer.json()["next_question"])

        report = make_report()
        with patch("server.routes.generate_coach_report", return_value=report) as coach:
            finish_response = self.client.post(
                f"/api/sessions/{session_id}/finish"
            )
        self.assertEqual(finish_response.status_code, 200, finish_response.text)
        self.assertEqual(finish_response.json()["report"]["overall_score"], 4)
        coach.assert_called_once()

        report_response = self.client.get(f"/api/sessions/{session_id}/report")
        self.assertEqual(report_response.status_code, 200, report_response.text)
        self.assertEqual(report_response.json()["seven_day_plan"][6]["day"], 7)

        list_response = self.client.get("/api/sessions")
        self.assertEqual(list_response.status_code, 200, list_response.text)
        self.assertEqual(len(list_response.json()), 1)
        summary = list_response.json()[0]
        self.assertEqual(summary["id"], session_id)
        self.assertEqual(summary["question_count"], 2)
        self.assertTrue(summary["finished"])

        with patch("server.routes.generate_coach_report") as coach:
            repeated_finish = self.client.post(
                f"/api/sessions/{session_id}/finish"
            )
        self.assertEqual(repeated_finish.status_code, 200)
        coach.assert_not_called()

    def test_unknown_session_and_unavailable_report_return_404(self) -> None:
        missing_id = UUID("00000000-0000-0000-0000-000000000001")
        self.assertEqual(
            self.client.post(
                f"/api/sessions/{missing_id}/answer",
                json={"answer": "Answer"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(f"/api/sessions/{missing_id}/finish").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/sessions/{missing_id}/report").status_code,
            404,
        )

    def test_rejects_unknown_rubric(self) -> None:
        response = self.client.post(
            "/api/sessions",
            json={"role": "backend intern", "rubric_name": "missing"},
        )
        self.assertEqual(response.status_code, 404)

    def test_loads_frontend_and_ai_rubrics(self) -> None:
        rubric_requests = (
            (
                "frontend_intern",
                "Component architecture",
                "What problem does component composition solve?",
            ),
            (
                "ai_intern",
                "LLM application design",
                "How do structured outputs improve an LLM application?",
            ),
        )
        for rubric_name, focus, question in rubric_requests:
            with self.subTest(rubric_name=rubric_name):
                with patch(
                    "server.routes.ask_question",
                    return_value=InterviewQuestion(
                        question=question,
                        topic=focus,
                    ),
                ):
                    response = self.client.post(
                        "/api/sessions",
                        json={
                            "role": rubric_name.replace("_", " "),
                            "rubric_name": rubric_name,
                            "focus": focus,
                        },
                    )
                self.assertEqual(response.status_code, 201, response.text)
                created = response.json()
                self.assertEqual(created["focus"], focus)
                self.assertEqual(created["asked_topics"], [focus])

    def test_lists_rubrics_and_creates_session_with_each_rubric_criterion(self) -> None:
        rubrics_response = self.client.get("/api/rubrics")
        self.assertEqual(rubrics_response.status_code, 200, rubrics_response.text)
        rubrics = rubrics_response.json()
        self.assertEqual(
            [rubric["id"] for rubric in rubrics],
            ["ai_intern", "backend_intern", "frontend_intern"],
        )
        for rubric in rubrics:
            self.assertTrue(rubric["name"])
            self.assertGreater(len(rubric["criteria"]), 0)
            first_criterion = rubric["criteria"][0]["name"]
            with patch(
                "server.routes.ask_question",
                return_value=InterviewQuestion(
                    question=f"Question on {first_criterion}?",
                    topic=first_criterion,
                ),
            ):
                session_response = self.client.post(
                    "/api/sessions",
                    json={
                        "role": rubric["name"],
                        "rubric_name": rubric["id"],
                        "focus": first_criterion,
                    },
                )
            self.assertEqual(session_response.status_code, 201, session_response.text)
            self.assertEqual(session_response.json()["focus"], first_criterion)

    def test_rejects_focus_not_in_selected_rubric(self) -> None:
        response = self.client.post(
            "/api/sessions",
            json={
                "role": "backend intern",
                "focus": "A topic not in this rubric",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_rejects_blank_role_and_answer(self) -> None:
        create_response = self.client.post(
            "/api/sessions",
            json={"role": "   "},
        )
        self.assertEqual(create_response.status_code, 422)

        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post(
                "/api/sessions",
                json={"role": "backend intern"},
            )
        session_id = created.json()["id"]
        answer_response = self.client.post(
            f"/api/sessions/{session_id}/answer",
            json={"answer": "  "},
        )
        self.assertEqual(answer_response.status_code, 422)

    def test_rejects_answer_after_max_questions(self) -> None:
        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            response = self.client.post(
                "/api/sessions",
                json={"role": "backend intern", "max_questions": 1},
            )
        self.assertEqual(response.status_code, 201, response.text)
        session_id = response.json()["id"]

        def finish_last_answer(
            state: object,
            question: str,
            answer: str,
            rubric: object,
        ) -> OrchestrationResult:
            state.transcript.append(
                TranscriptMessage(role="candidate", content=answer)
            )
            state.question_count += 1
            return OrchestrationResult(
                technical_evaluation=TechnicalEvaluation(
                    score=3,
                    missed_points=[],
                    ideal_answer="An API is a software interface.",
                ),
                hr_evaluation=HREvaluation(
                    structure_score=3,
                    clarity_score=3,
                    confidence_score=3,
                    feedback="Answer clearly.",
                ),
                next_question=None,
                report_ready=True,
                follow_up=False,
                difficulty_raised=False,
            )

        with patch(
            "server.routes.process_answer",
            side_effect=finish_last_answer,
        ):
            answer_response = self.client.post(
                f"/api/sessions/{session_id}/answer",
                json={"answer": "An API is an interface."},
            )
        self.assertEqual(answer_response.status_code, 200, answer_response.text)
        self.assertTrue(answer_response.json()["report_ready"])
        self.assertEqual(
            self.client.post(
                f"/api/sessions/{session_id}/answer",
                json={"answer": "Another answer."},
            ).status_code,
            409,
        )

    def test_maps_llm_service_and_configuration_errors_to_502_and_503(self) -> None:
        with patch(
            "server.routes.ask_question",
            side_effect=LLMServiceError("Invalid structured output"),
        ):
            bad_gateway = self.client.post(
                "/api/sessions",
                json={"role": "backend intern"},
            )
        self.assertEqual(bad_gateway.status_code, 502)
        self.assertIn("try again", bad_gateway.json()["detail"].lower())

        with patch(
            "server.routes.ask_question",
            side_effect=LLMConfigurationError("OPENAI_API_KEY is not configured"),
        ):
            unavailable = self.client.post(
                "/api/sessions",
                json={"role": "backend intern"},
            )
        self.assertEqual(unavailable.status_code, 503)
        self.assertIn("not configured", unavailable.json()["detail"].lower())

    def test_requires_authentication_and_isolates_sessions_by_user(self) -> None:
        with TestClient(app) as unauthenticated:
            self.assertEqual(unauthenticated.get("/api/sessions").status_code, 401)
            self.assertEqual(
                unauthenticated.post("/api/sessions", json={"role": "backend intern"}).status_code,
                401,
            )

        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post(
                "/api/sessions",
                json={"role": "backend intern"},
            )
        self.assertEqual(created.status_code, 201, created.text)
        session_id = created.json()["id"]
        self.assertEqual(created.json()["user_id"], self.user_id)

        with TestClient(app) as other_client:
            other_auth = other_client.post(
                "/api/auth/register",
                json={
                    "name": "Other Candidate",
                    "email": "other@example.com",
                    "password": "password123",
                },
            )
            self.assertEqual(other_auth.status_code, 201)
            self.assertEqual(other_client.get("/api/sessions").json(), [])
            self.assertEqual(
                other_client.post(
                    f"/api/sessions/{session_id}/answer",
                    json={"answer": "Unauthorized answer"},
                ).status_code,
                404,
            )
            self.assertEqual(
                other_client.post(f"/api/sessions/{session_id}/finish").status_code,
                404,
            )
            self.assertEqual(
                other_client.get(f"/api/sessions/{session_id}").status_code,
                404,
            )
            self.assertEqual(
                other_client.get(f"/api/sessions/{session_id}/report").status_code,
                404,
            )
            self.assertEqual(
                other_client.delete(f"/api/sessions/{session_id}").status_code,
                404,
            )

    def test_get_session_detail_pagination_and_delete(self) -> None:
        session_ids: list[str] = []
        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            for role in ("Backend Intern", "Frontend Intern", "AI Intern"):
                created = self.client.post("/api/sessions", json={"role": role})
                self.assertEqual(created.status_code, 201)
                session_ids.append(created.json()["id"])

        def fake_process_answer(
            state: object,
            question: str,
            answer: str,
            rubric: object,
        ) -> OrchestrationResult:
            state.transcript.append(TranscriptMessage(role="candidate", content=answer))
            state.question_count += 1
            state.transcript.append(
                TranscriptMessage(role="interviewer", content="Follow-up question?")
            )
            return OrchestrationResult(
                technical_evaluation=TechnicalEvaluation(
                    score=4,
                    missed_points=[],
                    ideal_answer="An ideal answer.",
                ),
                hr_evaluation=HREvaluation(
                    structure_score=4,
                    clarity_score=4,
                    confidence_score=4,
                    feedback="Clear.",
                ),
                next_question="Follow-up question?",
                report_ready=False,
                follow_up=False,
                difficulty_raised=False,
            )

        with patch("server.routes.process_answer", side_effect=fake_process_answer):
            ans = self.client.post(
                f"/api/sessions/{session_ids[0]}/answer",
                json={"answer": "An API connects components."},
            )
        self.assertEqual(ans.status_code, 200)

        detail_response = self.client.get(f"/api/sessions/{session_ids[0]}")
        self.assertEqual(detail_response.status_code, 200, detail_response.text)
        detail = detail_response.json()
        self.assertEqual(detail["question_count"], 1)
        self.assertFalse(detail["finished"])
        self.assertIsNotNone(detail["created_at"])
        self.assertIsNotNone(detail["updated_at"])
        self.assertIsNone(detail["completed_at"])
        self.assertEqual(len(detail["transcript"]), 3)
        self.assertEqual(len(detail["evaluations"]), 1)
        self.assertEqual(detail["evaluations"][0]["technical_evaluation"]["score"], 4)

        with patch("server.routes.generate_coach_report", return_value=make_report()):
            finish_resp = self.client.post(f"/api/sessions/{session_ids[0]}/finish")
        self.assertEqual(finish_resp.status_code, 200)

        finished_detail = self.client.get(f"/api/sessions/{session_ids[0]}").json()
        self.assertTrue(finished_detail["finished"])
        self.assertIsNotNone(finished_detail["completed_at"])
        self.assertEqual(len(finished_detail["evaluations"]), 1)

        page_one = self.client.get("/api/sessions?limit=2&offset=0")
        self.assertEqual(page_one.status_code, 200)
        self.assertEqual(page_one.headers["x-total-count"], "3")
        self.assertEqual(len(page_one.json()), 2)
        self.assertEqual(
            [item["id"] for item in page_one.json()],
            [session_ids[2], session_ids[1]],
        )

        page_two = self.client.get("/api/sessions?limit=2&offset=2")
        self.assertEqual(page_two.status_code, 200)
        self.assertEqual(len(page_two.json()), 1)
        self.assertEqual(page_two.json()[0]["id"], session_ids[0])
        self.assertEqual(page_two.json()[0]["overall_score"], 4)
        self.assertIsNotNone(page_two.json()[0]["completed_at"])

        finished_only = self.client.get("/api/sessions?finished=true")
        self.assertEqual(finished_only.status_code, 200)
        self.assertEqual([item["id"] for item in finished_only.json()], [session_ids[0]])

        deleted = self.client.delete(f"/api/sessions/{session_ids[1]}")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get(f"/api/sessions/{session_ids[1]}").status_code, 404)
        self.assertEqual(
            self.client.get("/api/sessions").headers["x-total-count"],
            "2",
        )

    def test_concurrent_answers_prevent_double_billing_and_lost_updates(self) -> None:
        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post("/api/sessions", json={"role": "backend intern"})
        self.assertEqual(created.status_code, 201)
        session_id = created.json()["id"]

        in_flight = threading.Event()
        allow_finish = threading.Event()

        def slow_process_answer(
            state: object,
            question: str,
            answer: str,
            rubric: object,
        ) -> OrchestrationResult:
            in_flight.set()
            allow_finish.wait(timeout=5)
            state.transcript.append(TranscriptMessage(role="candidate", content=answer))
            state.question_count += 1
            state.transcript.append(
                TranscriptMessage(role="interviewer", content="Next question?")
            )
            return OrchestrationResult(
                technical_evaluation=TechnicalEvaluation(
                    score=4,
                    missed_points=[],
                    ideal_answer="Ideal answer.",
                ),
                hr_evaluation=HREvaluation(
                    structure_score=4,
                    clarity_score=4,
                    confidence_score=4,
                    feedback="Clear.",
                ),
                next_question="Next question?",
                report_ready=False,
                follow_up=False,
                difficulty_raised=False,
            )

        with patch("server.routes.process_answer", side_effect=slow_process_answer) as mocked:
            with ThreadPoolExecutor(max_workers=2) as executor:
                first_future = executor.submit(
                    lambda: self.client.post(
                        f"/api/sessions/{session_id}/answer",
                        json={"answer": "First answer"},
                    )
                )
                self.assertTrue(in_flight.wait(timeout=5))
                with TestClient(app) as second_client:
                    second_response = second_client.post(
                        f"/api/sessions/{session_id}/answer",
                        json={"answer": "Concurrent duplicate"},
                        headers={"Authorization": f"Bearer {self.token}"},
                    )
                allow_finish.set()
                first_response = first_future.result(timeout=5)

        self.assertEqual(first_response.status_code, 200, first_response.text)
        self.assertEqual(second_response.status_code, 409, second_response.text)
        self.assertEqual(mocked.call_count, 1)

        stored = self.collection.documents[session_id]
        self.assertEqual(stored["version"], 2)
        self.assertIsNone(stored["processing_token"])
        self.assertEqual(stored["question_count"], 1)

    def test_concurrent_finish_prevents_duplicate_coach_calls_and_releases_on_error(self) -> None:
        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post("/api/sessions", json={"role": "backend intern"})
        session_id = created.json()["id"]

        def fake_process_answer(
            state: object,
            question: str,
            answer: str,
            rubric: object,
        ) -> OrchestrationResult:
            state.transcript.append(TranscriptMessage(role="candidate", content=answer))
            state.question_count += 1
            return OrchestrationResult(
                technical_evaluation=TechnicalEvaluation(
                    score=4,
                    missed_points=[],
                    ideal_answer="Ideal.",
                ),
                hr_evaluation=HREvaluation(
                    structure_score=4,
                    clarity_score=4,
                    confidence_score=4,
                    feedback="Clear.",
                ),
                next_question=None,
                report_ready=True,
                follow_up=False,
                difficulty_raised=False,
            )

        with patch("server.routes.process_answer", side_effect=fake_process_answer):
            self.assertEqual(
                self.client.post(
                    f"/api/sessions/{session_id}/answer",
                    json={"answer": "Answer 1"},
                ).status_code,
                200,
            )

        with patch(
            "server.routes.generate_coach_report",
            side_effect=LLMServiceError("Temporary upstream failure"),
        ):
            failed_finish = self.client.post(f"/api/sessions/{session_id}/finish")
        self.assertEqual(failed_finish.status_code, 502)
        self.assertIsNone(self.collection.documents[session_id]["processing_token"])

        in_flight = threading.Event()
        allow_finish = threading.Event()

        def slow_coach(*args: object) -> CoachReport:
            in_flight.set()
            allow_finish.wait(timeout=5)
            return make_report()

        with patch("server.routes.generate_coach_report", side_effect=slow_coach) as coach_mock:
            with ThreadPoolExecutor(max_workers=2) as executor:
                first_future = executor.submit(
                    lambda: self.client.post(f"/api/sessions/{session_id}/finish")
                )
                self.assertTrue(in_flight.wait(timeout=5))
                with TestClient(app) as second_client:
                    second_response = second_client.post(
                        f"/api/sessions/{session_id}/finish",
                        headers={"Authorization": f"Bearer {self.token}"},
                    )
                allow_finish.set()
                first_response = first_future.result(timeout=5)

        self.assertEqual(first_response.status_code, 200, first_response.text)
        self.assertEqual(second_response.status_code, 409, second_response.text)
        self.assertEqual(coach_mock.call_count, 1)
        self.assertEqual(self.collection.documents[session_id]["version"], 3)

    def test_reclaims_expired_processing_lock(self) -> None:
        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post("/api/sessions", json={"role": "backend intern"})
        session_id = created.json()["id"]

        expired = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
        self.collection.documents[session_id]["processing_token"] = "stale-lock"
        self.collection.documents[session_id]["processing_expires_at"] = expired

        def fake_process_answer(
            state: object,
            question: str,
            answer: str,
            rubric: object,
        ) -> OrchestrationResult:
            state.transcript.append(TranscriptMessage(role="candidate", content=answer))
            state.question_count += 1
            return OrchestrationResult(
                technical_evaluation=TechnicalEvaluation(
                    score=4,
                    missed_points=[],
                    ideal_answer="Ideal.",
                ),
                hr_evaluation=HREvaluation(
                    structure_score=4,
                    clarity_score=4,
                    confidence_score=4,
                    feedback="Clear.",
                ),
                next_question=None,
                report_ready=True,
                follow_up=False,
                difficulty_raised=False,
            )

        with patch("server.routes.process_answer", side_effect=fake_process_answer):
            response = self.client.post(
                f"/api/sessions/{session_id}/answer",
                json={"answer": "Recovered after crash"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(self.collection.documents[session_id]["processing_token"])
        self.assertEqual(self.collection.documents[session_id]["version"], 2)

    def test_enforces_input_size_bounds_and_llm_rate_limits(self) -> None:
        too_long_role = self.client.post(
            "/api/sessions",
            json={"role": "r" * 121},
        )
        self.assertEqual(too_long_role.status_code, 422)

        too_many_questions = self.client.post(
            "/api/sessions",
            json={"role": "backend intern", "max_questions": 51},
        )
        self.assertEqual(too_many_questions.status_code, 422)

        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post(
                "/api/sessions",
                json={"role": "backend intern"},
            )
            self.assertEqual(created.status_code, 201)
            session_id = created.json()["id"]

            too_long_answer = self.client.post(
                f"/api/sessions/{session_id}/answer",
                json={"answer": "a" * 4001},
            )
            self.assertEqual(too_long_answer.status_code, 422)

            reset_rate_limiters()
            with patch.dict(
                os.environ,
                {"LLM_RATE_LIMIT_MAX_REQUESTS": "2", "LLM_RATE_LIMIT_WINDOW_SECONDS": "60"},
                clear=False,
            ):
                first_call = self.client.post(
                    "/api/sessions",
                    json={"role": "backend intern"},
                )
                second_call = self.client.post(
                    "/api/sessions",
                    json={"role": "backend intern"},
                )
                third_call = self.client.post(
                    "/api/sessions",
                    json={"role": "backend intern"},
                )
        self.assertEqual(first_call.status_code, 201)
        self.assertEqual(second_call.status_code, 201)
        self.assertEqual(third_call.status_code, 429)
        self.assertIn("retry-after", third_call.headers)

    def test_submit_answer_stream_emits_evaluation_deltas_and_persists(self) -> None:
        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post("/api/sessions", json={"role": "backend intern"})
        self.assertEqual(created.status_code, 201)
        session_id = created.json()["id"]

        async def fake_evaluate_turn_async(
            state: object,
            question: str,
            answer: str,
            rubric: object,
        ) -> TurnEvaluationRouting:
            state.transcript.append(TranscriptMessage(role="candidate", content=answer))
            state.question_count += 1
            return TurnEvaluationRouting(
                technical_evaluation=TechnicalEvaluation(
                    score=4,
                    missed_points=[],
                    ideal_answer="An API defines a contract.",
                ),
                hr_evaluation=HREvaluation(
                    structure_score=4,
                    clarity_score=4,
                    confidence_score=4,
                    feedback="Well explained.",
                ),
                report_ready=False,
                follow_up=False,
                difficulty_raised=False,
            )

        async def fake_ask_question_stream(
            state: object,
            rubric: object,
            *,
            follow_up: bool = False,
        ):
            yield ("delta", "How would ")
            yield ("delta", "you test it?")
            yield (
                "result",
                InterviewQuestion(
                    question="How would you test it?",
                    topic="Testing and code quality",
                ),
            )

        with (
            patch("server.routes.evaluate_turn_async", side_effect=fake_evaluate_turn_async),
            patch("server.routes.ask_question_stream", side_effect=fake_ask_question_stream),
        ):
            stream_response = self.client.post(
                f"/api/sessions/{session_id}/answer/stream",
                json={"answer": "An API connects software systems."},
            )

        self.assertEqual(stream_response.status_code, 200)
        self.assertTrue(
            stream_response.headers["content-type"].startswith("text/event-stream")
        )

        parsed_events: list[tuple[str, dict[str, object]]] = []
        for block in stream_response.text.strip().split("\n\n"):
            event_name = ""
            data_str = ""
            for line in block.splitlines():
                if line.startswith("event:"):
                    event_name = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    data_str = line.split(":", 1)[1].strip()
            if event_name and data_str:
                parsed_events.append((event_name, json.loads(data_str)))

        self.assertEqual(
            [name for name, _ in parsed_events],
            ["evaluation", "question_delta", "question_delta", "done"],
        )
        self.assertEqual(parsed_events[1][1]["delta"], "How would ")
        self.assertEqual(parsed_events[2][1]["delta"], "you test it?")
        done_payload = parsed_events[3][1]
        self.assertEqual(done_payload["next_question"], "How would you test it?")
        self.assertFalse(done_payload["report_ready"])

        stored = self.collection.documents[session_id]
        self.assertEqual(stored["version"], 2)
        self.assertIsNone(stored["processing_token"])
        self.assertEqual(stored["question_count"], 1)
        self.assertEqual(len(stored["evaluations"]), 1)

    def test_submit_answer_stream_releases_lock_on_stream_error(self) -> None:
        with patch(
            "server.routes.ask_question",
            return_value=InterviewQuestion(
                question="What is an API?",
                topic="API and HTTP fundamentals",
            ),
        ):
            created = self.client.post("/api/sessions", json={"role": "backend intern"})
        session_id = created.json()["id"]

        async def failing_eval(*args: object, **kwargs: object) -> TurnEvaluationRouting:
            raise LLMServiceError("Stream failed mid-flight")

        with patch("server.routes.evaluate_turn_async", side_effect=failing_eval):
            stream_response = self.client.post(
                f"/api/sessions/{session_id}/answer/stream",
                json={"answer": "An API connects software systems."},
            )

        self.assertEqual(stream_response.status_code, 200)
        self.assertIn("event: error", stream_response.text)
        self.assertIsNone(self.collection.documents[session_id]["processing_token"])
        self.assertEqual(self.collection.documents[session_id]["version"], 1)


if __name__ == "__main__":
    unittest.main()
