import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import bson
from fastapi.testclient import TestClient
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from server import db
from server.agents.coach import CoachReport
from server.agents.hr_agent import HREvaluation
from server.agents.interviewer import InterviewQuestion
from server.agents.technical_evaluator import TechnicalEvaluation
from server.auth import get_users_collection
from server.main import app
from server.orchestrator import OrchestrationResult, TurnEvaluationRouting
from server.rate_limit import reset_rate_limiters
from server.routes import get_sessions_collection
from server.schemas import Session, TranscriptMessage, TurnEvaluation


def _sample_report() -> CoachReport:
    return CoachReport(
        overall_score=4,
        strengths=["Clear explanations"],
        weaknesses=["Include edge-case analysis"],
        ideal_answers=[
            {
                "question": "What is an HTTP 503 response?",
                "answer": "It indicates temporary service unavailability.",
            }
        ],
        seven_day_plan=[
            {"day": day, "focus": f"Topic {day}", "action": f"Practice step {day}"}
            for day in range(1, 8)
        ],
    )


class PyMongoBsonSerializationTests(unittest.TestCase):
    def test_session_document_round_trips_through_real_bson(self) -> None:
        now = datetime.now(timezone.utc)
        user_id = uuid4()
        session = Session(
            id=uuid4(),
            user_id=user_id,
            role="Backend Intern",
            focus="Balanced interview",
            difficulty="medium",
            max_questions=5,
            question_count=1,
            asked_topics=["API and HTTP fundamentals"],
            min_score=1,
            max_score=5,
            notes="Evaluated REST fundamentals.",
            transcript=[
                TranscriptMessage(role="interviewer", content="Explain idempotency in REST."),
                TranscriptMessage(role="candidate", content="PUT and DELETE are idempotent."),
            ],
            evaluations=[
                TurnEvaluation(
                    technical_evaluation=TechnicalEvaluation(
                        score=4,
                        missed_points=["Mention safe methods like GET"],
                        ideal_answer="Repeated identical requests leave the resource in the same state.",
                    ),
                    hr_evaluation=HREvaluation(
                        structure_score=4,
                        clarity_score=4,
                        confidence_score=4,
                        feedback="Concise and clear.",
                    ),
                    follow_up=False,
                    difficulty_raised=False,
                )
            ],
            created_at=now,
            updated_at=now,
            completed_at=now,
            version=3,
        )

        document = session.model_dump(mode="json")
        document["_id"] = str(session.id)
        document["user_id"] = str(session.user_id)
        document["rubric_name"] = "backend_intern"
        document["finished"] = True
        document["report"] = _sample_report().model_dump(mode="json")
        document["processing_token"] = None
        document["processing_expires_at"] = None

        raw_bson = bson.encode(document)
        decoded = bson.decode(raw_bson)
        rehydrated = Session.model_validate(decoded)
        rehydrated_report = CoachReport.model_validate(decoded["report"])

        self.assertEqual(rehydrated.id, session.id)
        self.assertEqual(rehydrated.user_id, session.user_id)
        self.assertEqual(rehydrated.version, 3)
        self.assertEqual(len(rehydrated.evaluations), 1)
        self.assertEqual(rehydrated_report.overall_score, 4)


class LiveMongoDbIntegrationTests(unittest.TestCase):
    mongo_client: MongoClient
    test_db_name: str
    live_available: bool = False

    @classmethod
    def setUpClass(cls) -> None:
        uri = os.getenv("TEST_MONGODB_URI") or os.getenv("MONGODB_URI") or "mongodb://localhost:27017"
        cls.test_db_name = f"panelix_test_{uuid4().hex[:12]}"
        cls.mongo_client = MongoClient(uri, serverSelectionTimeoutMS=1000)
        try:
            cls.mongo_client.admin.command("ping")
            cls.live_available = True
        except PyMongoError as error:
            cls.mongo_client.close()
            if os.getenv("REQUIRE_LIVE_DB_TESTS") == "1":
                raise AssertionError(
                    f"REQUIRE_LIVE_DB_TESTS=1 is set, but MongoDB ping failed at {uri}: {error}"
                ) from error
            raise unittest.SkipTest(
                f"Live MongoDB unavailable at {uri} ({error}); set TEST_MONGODB_URI or start mongod."
            ) from error

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.live_available:
            cls.mongo_client.drop_database(cls.test_db_name)
            cls.mongo_client.close()

    def setUp(self) -> None:
        reset_rate_limiters()
        self.test_db = self.mongo_client[self.test_db_name]
        self.users_col = self.test_db["users"]
        self.sessions_col = self.test_db["sessions"]
        self.users_col.delete_many({})
        self.sessions_col.delete_many({})

        self._orig_client = db.client
        self._orig_db = db.db
        self._orig_db_name = db.database_name
        db.client = self.mongo_client
        db.db = self.test_db
        db.database_name = self.test_db_name

        app.dependency_overrides[get_users_collection] = lambda: self.users_col
        app.dependency_overrides[get_sessions_collection] = lambda: self.sessions_col

        self._env_patch = patch.dict(
            os.environ,
            {
                "JWT_SECRET": "live-mongo-integration-test-secret",
                "GROQ_API_KEY": os.getenv("GROQ_API_KEY") or "gsk-test-placeholder",
            },
        )
        self._env_patch.start()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        self._env_patch.stop()
        app.dependency_overrides.clear()
        db.client = self._orig_client
        db.db = self._orig_db
        db.database_name = self._orig_db_name

    def test_real_mongodb_ping_indexes_and_duplicate_email_constraint(self) -> None:
        ok, err = db.ping_database()
        self.assertTrue(ok)
        self.assertIsNone(err)

        self.assertTrue(db.ensure_indexes())
        user_indexes = self.users_col.index_information()
        session_indexes = self.sessions_col.index_information()

        self.assertTrue(
            any(info.get("key") == [("email", 1)] and info.get("unique") for info in user_indexes.values())
        )
        self.assertTrue(
            any(info.get("key") == [("user_id", 1), ("created_at", -1)] for info in session_indexes.values())
        )

        with self.assertRaises(DuplicateKeyError):
            self.users_col.insert_one({"_id": "u1", "email": "dup@example.com"})
            self.users_col.insert_one({"_id": "u2", "email": "dup@example.com"})

        health_resp = self.client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json()["checks"]["database"], "ok")

    def test_real_mongodb_e2e_session_lifecycle_isolation_and_locks(self) -> None:
        db.ensure_indexes()

        # Register user A and user B persisted in real MongoDB
        reg_a = self.client.post(
            "/api/auth/register",
            json={"name": "User A", "email": "usera@example.com", "password": "password123"},
        )
        self.assertEqual(reg_a.status_code, 201)
        token_a = reg_a.json()["access_token"]
        headers_a = {"Authorization": f"Bearer {token_a}"}

        reg_b = self.client.post(
            "/api/auth/register",
            json={"name": "User B", "email": "userb@example.com", "password": "password123"},
        )
        self.assertEqual(reg_b.status_code, 201)
        token_b = reg_b.json()["access_token"]
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # Duplicate email rejected cleanly
        dup_reg = self.client.post(
            "/api/auth/register",
            json={"name": "User A2", "email": "usera@example.com", "password": "password123"},
        )
        self.assertEqual(dup_reg.status_code, 409)

        async def fake_process_answer_async(session, question, answer, rubric):
            session.question_count += 1
            session.transcript.append(TranscriptMessage(role="candidate", content=answer))
            session.transcript.append(
                TranscriptMessage(role="interviewer", content="How do transactions work?")
            )
            tech = TechnicalEvaluation(
                score=4,
                missed_points=["Mention write amplification"],
                ideal_answer="Indexes speed up reads via B-trees at the cost of write overhead.",
            )
            hr = HREvaluation(
                structure_score=4,
                clarity_score=4,
                confidence_score=4,
                feedback="Clear explanation.",
            )
            return OrchestrationResult(
                technical_evaluation=tech,
                hr_evaluation=hr,
                next_question="How do transactions work?",
                report_ready=False,
                follow_up=False,
                difficulty_raised=False,
            )

        with (
            patch(
                "server.routes.ask_question",
                return_value=InterviewQuestion(
                    question="What is database indexing?",
                    topic="Data modeling and databases",
                ),
            ),
            patch(
                "server.routes.process_answer_async",
                side_effect=fake_process_answer_async,
            ),
        ):
            # Create two sessions for pagination & ordering verification
            create_1 = self.client.post(
                "/api/sessions",
                headers=headers_a,
                json={"role": "Backend Intern", "difficulty": "medium", "max_questions": 4},
            )
            self.assertEqual(create_1.status_code, 201)
            session_id = create_1.json()["id"]

            # User B isolation check against real MongoDB query
            forbidden_get = self.client.get(f"/api/sessions/{session_id}", headers=headers_b)
            self.assertEqual(forbidden_get.status_code, 404)

            # Active processing lock rejection via real find_one_and_update
            self.sessions_col.update_one(
                {"_id": session_id},
                {
                    "$set": {
                        "processing_token": "held-lock",
                        "processing_expires_at": (
                            datetime.now(timezone.utc) + timedelta(seconds=60)
                        ).isoformat(),
                    }
                },
            )
            locked_resp = self.client.post(
                f"/api/sessions/{session_id}/answer",
                headers=headers_a,
                json={"answer": "Concurrent attempt"},
            )
            self.assertEqual(locked_resp.status_code, 409)

            # Expired lock automatically recovered by real MongoDB $lte query
            self.sessions_col.update_one(
                {"_id": session_id},
                {
                    "$set": {
                        "processing_expires_at": (
                            datetime.now(timezone.utc) - timedelta(seconds=5)
                        ).isoformat(),
                    }
                },
            )
            answer_resp = self.client.post(
                f"/api/sessions/{session_id}/answer",
                headers=headers_a,
                json={"answer": "Indexes use B-trees for fast lookups."},
            )
            self.assertEqual(answer_resp.status_code, 200)
            self.assertEqual(answer_resp.json()["next_question"], "How do transactions work?")

            stored_doc = self.sessions_col.find_one({"_id": session_id})
            assert stored_doc is not None
            self.assertEqual(stored_doc["version"], 2)
            self.assertIsNone(stored_doc["processing_token"])
            self.assertEqual(len(stored_doc["evaluations"]), 1)

        with patch("server.routes.generate_coach_report", return_value=_sample_report()):
            finish_resp = self.client.post(
                f"/api/sessions/{session_id}/finish",
                headers=headers_a,
            )
        self.assertEqual(finish_resp.status_code, 200)
        self.assertEqual(finish_resp.json()["report"]["overall_score"], 4)

        report_resp = self.client.get(f"/api/sessions/{session_id}/report", headers=headers_a)
        self.assertEqual(report_resp.status_code, 200)
        self.assertEqual(report_resp.json()["overall_score"], 4)

        list_resp = self.client.get("/api/sessions?limit=1&offset=0", headers=headers_a)
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(list_resp.headers["x-total-count"], "1")
        self.assertEqual(list_resp.json()[0]["overall_score"], 4)

        del_resp = self.client.delete(f"/api/sessions/{session_id}", headers=headers_a)
        self.assertEqual(del_resp.status_code, 204)
        self.assertIsNone(self.sessions_col.find_one({"_id": session_id}))


@unittest.skipUnless(
    os.getenv("RUN_LIVE_LLM_TESTS") == "1"
    and bool(os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY")),
    "Set RUN_LIVE_LLM_TESTS=1 and GROQ_API_KEY to run live LLM JSON schema smoke tests.",
)
class LiveLLMSmokeTests(unittest.TestCase):
    def test_live_llm_interviewer_adheres_to_schema(self) -> None:
        from server.agents.interviewer import ask_question
        from server.routes import _load_rubric

        rubric = _load_rubric("backend_intern")
        question = ask_question(
            role="Backend Intern",
            difficulty="easy",
            rubric=rubric,
            transcript=[],
            asked_topics=[],
            follow_up=False,
        )
        self.assertIsInstance(question, InterviewQuestion)
        self.assertTrue(question.question.strip())
        self.assertTrue(question.topic.strip())
