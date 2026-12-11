import asyncio
import threading
import unittest
from unittest.mock import patch

from server import orchestrator
from server.agents.hr_agent import HREvaluation
from server.agents.interviewer import InterviewQuestion
from server.agents.technical_evaluator import TechnicalEvaluation
from server.schemas import Rubric, SharedState, TranscriptMessage


def make_rubric() -> Rubric:
    return Rubric(
        name="Backend Intern",
        min_score=1,
        max_score=5,
        criteria=[
            {
                "name": "API fundamentals",
                "description": "Understands HTTP and APIs.",
                "weight": 1.0,
            },
            {
                "name": "Testing and code quality",
                "description": "Writes useful tests and maintainable code.",
                "weight": 0.0,
            },
            {
                "name": "Data modeling and databases",
                "description": "Understands data persistence.",
                "weight": 0.0,
            },
        ],
    )


def make_state() -> SharedState:
    return SharedState(
        role="backend intern",
        asked_topics=["API fundamentals"],
        notes="Existing interview context.",
        transcript=[
            TranscriptMessage(
                role="interviewer",
                content="What does HTTP 404 mean?",
            )
        ],
    )


class ProcessAnswerTests(unittest.TestCase):
    def test_runs_evaluators_in_parallel_saves_notes_then_asks_next_question(self) -> None:
        state = make_state()
        rubric = make_rubric()
        parallel_barrier = threading.Barrier(2)
        evaluations_finished: set[str] = set()
        technical = TechnicalEvaluation(
            score=4,
            missed_points=["Did not mention resource routing."],
            ideal_answer="A 404 means the requested resource was not found.",
        )
        hr = HREvaluation(
            structure_score=4,
            clarity_score=5,
            confidence_score=3,
            feedback="State the conclusion before explaining it.",
        )

        def evaluate_technical(*args: object) -> TechnicalEvaluation:
            parallel_barrier.wait(timeout=5)
            evaluations_finished.add("technical")
            return technical

        def evaluate_hr(*args: object) -> HREvaluation:
            parallel_barrier.wait(timeout=5)
            evaluations_finished.add("hr")
            return hr

        def ask_next_question(
            updated_state: SharedState,
            rubric: Rubric,
            *,
            follow_up: bool,
        ) -> InterviewQuestion:
            self.assertFalse(follow_up)
            self.assertEqual(rubric.name, "Backend Intern")
            self.assertEqual(evaluations_finished, {"technical", "hr"})
            self.assertIn("API fundamentals", updated_state.asked_topics)
            self.assertIn("Existing interview context.", updated_state.notes)
            self.assertIn("resource routing", updated_state.notes)
            self.assertIn("confidence 3/5", updated_state.notes)
            self.assertEqual(updated_state.transcript[-1].role, "candidate")
            self.assertEqual(
                updated_state.transcript[-1].content,
                "The resource was not found.",
            )
            return InterviewQuestion(
                question="How would you test this endpoint?",
                topic="Testing and code quality",
            )

        with (
            patch.object(
                orchestrator,
                "evaluate_answer",
                side_effect=evaluate_technical,
            ),
            patch.object(
                orchestrator,
                "evaluate_communication",
                side_effect=evaluate_hr,
            ),
            patch.object(
                orchestrator,
                "ask_question",
                side_effect=ask_next_question,
            ) as ask_question,
        ):
            result = orchestrator.process_answer(
                state,
                " What does HTTP 404 mean? ",
                " The resource was not found. ",
                rubric,
            )

        self.assertIs(result.technical_evaluation, technical)
        self.assertIs(result.hr_evaluation, hr)
        self.assertEqual(result.next_question, "How would you test this endpoint?")
        self.assertEqual(state.question_count, 1)
        self.assertEqual(
            state.asked_topics,
            ["API fundamentals", "Testing and code quality"],
        )
        self.assertEqual(
            [(message.role, message.content) for message in state.transcript],
            [
                ("interviewer", "What does HTTP 404 mean?"),
                ("candidate", "The resource was not found."),
                ("interviewer", "How would you test this endpoint?"),
            ],
        )
        ask_question.assert_called_once_with(state, rubric, follow_up=False)

    def test_weak_technical_score_routes_to_follow_up(self) -> None:
        state = make_state()
        technical = TechnicalEvaluation(
            score=2,
            missed_points=["Did not explain status codes."],
            ideal_answer="A 404 indicates the resource was not found.",
        )
        hr = HREvaluation(
            structure_score=5,
            clarity_score=5,
            confidence_score=5,
            feedback="Clear answer.",
        )
        with (
            patch.object(orchestrator, "evaluate_answer", return_value=technical),
            patch.object(orchestrator, "evaluate_communication", return_value=hr),
            patch.object(
                orchestrator,
                "ask_question",
                return_value=InterviewQuestion(
                    question="Can you explain a 404 response?",
                    topic="API fundamentals",
                ),
            ) as ask_question,
        ):
            result = orchestrator.process_answer(
                state,
                "What does HTTP 404 mean?",
                "I am not sure.",
                make_rubric(),
            )

        self.assertTrue(result.follow_up)
        self.assertFalse(result.difficulty_raised)
        self.assertEqual(state.difficulty, "medium")
        ask_question.assert_called_once_with(
            state,
            make_rubric(),
            follow_up=True,
        )

    def test_two_strong_evaluations_raise_difficulty_one_level(self) -> None:
        state = make_state()
        state.difficulty = "easy"
        technical = TechnicalEvaluation(
            score=4,
            missed_points=[],
            ideal_answer="A 404 indicates the resource was not found.",
        )
        hr = HREvaluation(
            structure_score=4,
            clarity_score=5,
            confidence_score=4,
            feedback="Well explained.",
        )
        with (
            patch.object(orchestrator, "evaluate_answer", return_value=technical),
            patch.object(orchestrator, "evaluate_communication", return_value=hr),
            patch.object(
                orchestrator,
                "ask_question",
                return_value=InterviewQuestion(
                    question="Next?",
                    topic="Data modeling and databases",
                ),
            ),
        ):
            result = orchestrator.process_answer(
                state,
                "What does HTTP 404 mean?",
                "The resource was not found.",
                make_rubric(),
            )

        self.assertTrue(result.difficulty_raised)
        self.assertFalse(result.follow_up)
        self.assertEqual(state.difficulty, "medium")

    def test_question_limit_returns_report_ready_without_next_question(self) -> None:
        state = make_state()
        state.max_questions = 1
        technical = TechnicalEvaluation(
            score=4,
            missed_points=[],
            ideal_answer="A 404 indicates the resource was not found.",
        )
        hr = HREvaluation(
            structure_score=4,
            clarity_score=4,
            confidence_score=4,
            feedback="Clear answer.",
        )
        with (
            patch.object(orchestrator, "evaluate_answer", return_value=technical),
            patch.object(orchestrator, "evaluate_communication", return_value=hr),
            patch.object(orchestrator, "ask_question") as ask_question,
        ):
            result = orchestrator.process_answer(
                state,
                "What does HTTP 404 mean?",
                "The resource was not found.",
                make_rubric(),
            )

        self.assertTrue(result.report_ready)
        self.assertIsNone(result.next_question)
        self.assertEqual(state.question_count, 1)
        ask_question.assert_not_called()

    def test_rejects_state_not_ending_with_current_question(self) -> None:
        state = make_state()
        with (
            patch.object(orchestrator, "evaluate_answer") as evaluate_technical,
            patch.object(orchestrator, "evaluate_communication") as evaluate_hr,
            patch.object(orchestrator, "ask_question") as ask_question,
        ):
            with self.assertRaisesRegex(ValueError, "current interviewer question"):
                orchestrator.process_answer(
                    state, "A different question?", "Answer.", make_rubric()
                )

        evaluate_technical.assert_not_called()
        evaluate_hr.assert_not_called()
        ask_question.assert_not_called()

    def test_evaluator_failure_does_not_save_notes_or_ask_next_question(self) -> None:
        state = make_state()
        with (
            patch.object(
                orchestrator,
                "evaluate_answer",
                side_effect=RuntimeError("evaluation failed"),
            ),
            patch.object(
                orchestrator,
                "evaluate_communication",
                return_value=HREvaluation(
                    structure_score=3,
                    clarity_score=3,
                    confidence_score=3,
                    feedback="Answer the question directly.",
                ),
            ),
            patch.object(orchestrator, "ask_question") as ask_question,
        ):
            with self.assertRaisesRegex(RuntimeError, "evaluation failed"):
                orchestrator.process_answer(
                    state,
                    "What does HTTP 404 mean?",
                    "The resource was not found.",
                    make_rubric(),
                )

        self.assertEqual(state.notes, "Existing interview context.")
        self.assertEqual(state.transcript[-1].role, "candidate")
        self.assertEqual(state.question_count, 0)
        ask_question.assert_not_called()

    def test_continues_beyond_rubric_criteria_count_without_follow_up(self) -> None:
        rubric = make_rubric()
        state = SharedState(
            role="backend intern",
            asked_topics=[criterion.name for criterion in rubric.criteria],
            question_count=len(rubric.criteria),
            max_questions=len(rubric.criteria) + 2,
            transcript=[
                TranscriptMessage(
                    role="interviewer",
                    content="How would you index a foreign key column?",
                )
            ],
        )
        technical = TechnicalEvaluation(
            score=3,
            missed_points=["Did not mention write overhead."],
            ideal_answer="Indexes speed up reads at the cost of write overhead.",
        )
        hr = HREvaluation(
            structure_score=4,
            clarity_score=4,
            confidence_score=4,
            feedback="Clear explanation.",
        )
        with (
            patch.object(orchestrator, "evaluate_answer", return_value=technical),
            patch.object(orchestrator, "evaluate_communication", return_value=hr),
            patch(
                "server.agents.interviewer.generate_response",
                return_value={
                    "question": "How do you design idempotent POST endpoints?",
                    "topic": "API fundamentals",
                },
            ),
        ):
            result = orchestrator.process_answer(
                state,
                "How would you index a foreign key column?",
                "An index speeds up lookups on the foreign key.",
                rubric,
            )

        self.assertFalse(result.follow_up)
        self.assertFalse(result.report_ready)
        self.assertEqual(
            result.next_question,
            "How do you design idempotent POST endpoints?",
        )
        self.assertEqual(state.question_count, len(rubric.criteria) + 1)
        self.assertEqual(
            state.asked_topics,
            [criterion.name for criterion in rubric.criteria],
        )

    def test_scales_follow_up_and_difficulty_thresholds_to_custom_rubric(self) -> None:
        custom_rubric = Rubric(
            name="Ten-Point Rubric",
            min_score=1,
            max_score=10,
            criteria=make_rubric().criteria,
        )
        weak_state = make_state()
        weak_state.difficulty = "easy"
        strong_hr = HREvaluation(
            structure_score=4,
            clarity_score=4,
            confidence_score=4,
            feedback="Clear.",
        )
        with (
            patch.object(
                orchestrator,
                "evaluate_answer",
                return_value=TechnicalEvaluation(
                    score=3,
                    missed_points=["Gap"],
                    ideal_answer="Ideal",
                ),
            ),
            patch.object(orchestrator, "evaluate_communication", return_value=strong_hr),
            patch.object(
                orchestrator,
                "ask_question",
                return_value=InterviewQuestion(question="Follow up?", topic="API fundamentals"),
            ),
        ):
            weak_result = orchestrator.process_answer(
                weak_state, "What does HTTP 404 mean?", "Partial.", custom_rubric
            )
        self.assertTrue(weak_result.follow_up)
        self.assertFalse(weak_result.difficulty_raised)

        strong_state = make_state()
        strong_state.difficulty = "easy"
        with (
            patch.object(
                orchestrator,
                "evaluate_answer",
                return_value=TechnicalEvaluation(
                    score=8,
                    missed_points=[],
                    ideal_answer="Ideal",
                ),
            ),
            patch.object(orchestrator, "evaluate_communication", return_value=strong_hr),
            patch.object(
                orchestrator,
                "ask_question",
                return_value=InterviewQuestion(
                    question="Next?",
                    topic="Testing and code quality",
                ),
            ),
        ):
            strong_result = orchestrator.process_answer(
                strong_state, "What does HTTP 404 mean?", "Thorough.", custom_rubric
            )
        self.assertFalse(strong_result.follow_up)
        self.assertTrue(strong_result.difficulty_raised)
        self.assertEqual(strong_state.difficulty, "medium")

    def test_process_answer_async_runs_evaluators_concurrently(self) -> None:
        state = make_state()
        rubric = make_rubric()
        barrier = threading.Barrier(2)
        technical = TechnicalEvaluation(
            score=4,
            missed_points=[],
            ideal_answer="404 means not found.",
        )
        hr = HREvaluation(
            structure_score=4,
            clarity_score=4,
            confidence_score=4,
            feedback="Clear.",
        )

        def eval_tech(*args: object) -> TechnicalEvaluation:
            barrier.wait(timeout=5)
            return technical

        def eval_hr(*args: object) -> HREvaluation:
            barrier.wait(timeout=5)
            return hr

        with (
            patch.object(orchestrator, "evaluate_answer", side_effect=eval_tech),
            patch.object(orchestrator, "evaluate_communication", side_effect=eval_hr),
            patch.object(
                orchestrator,
                "ask_question",
                return_value=InterviewQuestion(
                    question="How would you test it?",
                    topic="Testing and code quality",
                ),
            ),
        ):
            result = asyncio.run(
                orchestrator.process_answer_async(
                    state,
                    "What does HTTP 404 mean?",
                    "Resource was not found.",
                    rubric,
                )
            )

        self.assertEqual(result.next_question, "How would you test it?")
        self.assertFalse(result.report_ready)
        self.assertEqual(state.question_count, 1)


if __name__ == "__main__":
    unittest.main()
