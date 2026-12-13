import builtins
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import MagicMock, patch

from server import interviewer_cli, orchestrator
from server.agents.coach import CoachReport
from server.agents.hr_agent import HREvaluation
from server.agents.interviewer import InterviewQuestion
from server.agents.technical_evaluator import TechnicalEvaluation
from server.schemas import Rubric


def make_rubric() -> Rubric:
    return Rubric(
        name="Backend Intern",
        criteria=[
            {
                "name": "API fundamentals",
                "description": "Understands HTTP and APIs.",
                "weight": 0.5,
            },
            {
                "name": "Testing and code quality",
                "description": "Writes useful tests.",
                "weight": 0.5,
            },
        ],
    )


def make_report() -> CoachReport:
    return CoachReport(
        overall_score=4,
        strengths=["Explains concepts clearly."],
        weaknesses=["Could add more test cases."],
        ideal_answers=[
            {
                "question": "What is an API?",
                "answer": "An API defines how software components communicate.",
            }
        ],
        seven_day_plan=[
            {
                "day": day,
                "focus": f"Practice topic {day}",
                "action": f"Complete exercise {day}.",
            }
            for day in range(1, 8)
        ],
    )


class InterviewerCliTests(unittest.TestCase):
    def test_runs_interview_evaluations_and_final_coach_report(self) -> None:
        initial_question = InterviewQuestion(
            question="What is an API?",
            topic="API fundamentals",
        )
        next_question = InterviewQuestion(
            question="How would you test an endpoint?",
            topic="Testing and code quality",
        )
        technical = TechnicalEvaluation(
            score=3,
            missed_points=["Did not mention error responses."],
            ideal_answer="An API defines a contract between software components.",
        )
        hr = HREvaluation(
            structure_score=4,
            clarity_score=4,
            confidence_score=4,
            feedback="Organize the answer as a short sequence.",
        )
        answers = iter(("An API lets systems communicate.", "Test success and failure."))
        output = StringIO()
        with (
            patch.object(interviewer_cli, "ask_question", return_value=initial_question),
            patch.object(orchestrator, "evaluate_answer", return_value=technical) as technical_eval,
            patch.object(orchestrator, "evaluate_communication", return_value=hr) as hr_eval,
            patch.object(
                orchestrator,
                "ask_question",
                return_value=next_question,
            ) as ask_next,
            patch.object(
                interviewer_cli,
                "generate_coach_report",
                return_value=make_report(),
            ) as generate_report,
            patch.object(builtins, "input", side_effect=lambda _: next(answers)),
            redirect_stdout(output),
        ):
            state = interviewer_cli.run_interview(
                "backend intern",
                "medium",
                make_rubric(),
                max_questions=2,
            )

        self.assertEqual(state.question_count, 2)
        self.assertEqual(len(state.evaluations), 2)
        self.assertEqual(
            [(message.role, message.content) for message in state.transcript],
            [
                ("interviewer", "What is an API?"),
                ("candidate", "An API lets systems communicate."),
                ("interviewer", "How would you test an endpoint?"),
                ("candidate", "Test success and failure."),
            ],
        )
        self.assertEqual(
            state.asked_topics,
            ["API fundamentals", "Testing and code quality"],
        )
        self.assertEqual(technical_eval.call_count, 2)
        self.assertEqual(hr_eval.call_count, 2)
        ask_next.assert_called_once_with(
            state,
            make_rubric(),
            follow_up=False,
        )
        generate_report.assert_called_once_with(state)
        self.assertIn("Interview report:", output.getvalue())
        self.assertIn('"overall_score": 4', output.getvalue())

    def test_validates_focus_and_max_questions_bounds(self) -> None:
        rubric = make_rubric()
        with self.assertRaises(ValueError):
            interviewer_cli.run_interview("backend intern", "medium", rubric, max_questions=0)
        with self.assertRaises(ValueError):
            interviewer_cli.run_interview("backend intern", "medium", rubric, max_questions=51)
        with self.assertRaises(ValueError):
            interviewer_cli.run_interview(
                "backend intern",
                "medium",
                rubric,
                max_questions=2,
                focus="Unknown topic",
            )

    def test_quit_after_answer_generates_report_and_persists_to_collection(self) -> None:
        initial_question = InterviewQuestion(
            question="What is an API?",
            topic="API fundamentals",
        )
        next_question = InterviewQuestion(
            question="How would you test an endpoint?",
            topic="Testing and code quality",
        )
        technical = TechnicalEvaluation(
            score=4,
            missed_points=["Mention versioning"],
            ideal_answer="An API defines a clear request/response contract.",
        )
        hr = HREvaluation(
            structure_score=4,
            clarity_score=4,
            confidence_score=4,
            feedback="Clear answer.",
        )
        fake_collection = MagicMock()
        answers = iter(("An API is a contract between services.", "/quit"))
        output = StringIO()

        with (
            patch.object(interviewer_cli, "ask_question", return_value=initial_question),
            patch.object(orchestrator, "evaluate_answer", return_value=technical),
            patch.object(orchestrator, "evaluate_communication", return_value=hr),
            patch.object(orchestrator, "ask_question", return_value=next_question),
            patch.object(
                interviewer_cli,
                "generate_coach_report",
                return_value=make_report(),
            ) as generate_report,
            patch.object(builtins, "input", side_effect=lambda _: next(answers)),
            redirect_stdout(output),
        ):
            state = interviewer_cli.run_interview(
                "backend intern",
                "medium",
                make_rubric(),
                max_questions=5,
                focus="API fundamentals",
                rubric_name="backend_intern",
                collection=fake_collection,
            )

        self.assertEqual(state.focus, "API fundamentals")
        self.assertEqual(state.question_count, 1)
        self.assertEqual(len(state.evaluations), 1)
        generate_report.assert_called_once_with(state)
        self.assertIn("Interview report:", output.getvalue())

        fake_collection.insert_one.assert_called_once()
        inserted_doc = fake_collection.insert_one.call_args.args[0]
        self.assertFalse(inserted_doc["finished"])
        self.assertEqual(inserted_doc["focus"], "API fundamentals")
        self.assertEqual(inserted_doc["rubric_name"], "backend_intern")

        self.assertEqual(fake_collection.update_one.call_count, 2)
        first_update = fake_collection.update_one.call_args_list[0].args[1]["$set"]
        self.assertFalse(first_update["finished"])
        self.assertEqual(first_update["version"], 2)

        final_update = fake_collection.update_one.call_args_list[1].args[1]["$set"]
        self.assertTrue(final_update["finished"])
        self.assertEqual(final_update["version"], 3)
        self.assertIsNotNone(final_update["report"])
        self.assertEqual(final_update["report"]["overall_score"], 4)
        self.assertEqual(len(final_update["evaluations"]), 1)

    def test_quit_before_any_answer_skips_report_generation(self) -> None:
        initial_question = InterviewQuestion(
            question="What is an API?",
            topic="API fundamentals",
        )
        output = StringIO()
        with (
            patch.object(interviewer_cli, "ask_question", return_value=initial_question),
            patch.object(interviewer_cli, "generate_coach_report") as generate_report,
            patch.object(builtins, "input", return_value="/quit"),
            redirect_stdout(output),
        ):
            state = interviewer_cli.run_interview(
                "backend intern",
                "medium",
                make_rubric(),
                max_questions=3,
            )

        self.assertEqual(state.question_count, 0)
        generate_report.assert_not_called()
        self.assertIn("no report generated", output.getvalue())

    def test_main_rejects_non_positive_max_questions_and_invalid_focus(self) -> None:
        stderr_buf = StringIO()
        with (
            patch.object(sys, "argv", ["interviewer_cli", "--max-questions", "0", "--no-persist"]),
            redirect_stderr(stderr_buf),
            self.assertRaises(SystemExit) as exit_info,
        ):
            interviewer_cli.main()
        self.assertEqual(exit_info.exception.code, 2)
        self.assertIn("between 1 and 50", stderr_buf.getvalue())

        stderr_buf = StringIO()
        with (
            patch.object(
                sys,
                "argv",
                ["interviewer_cli", "--focus", "Does not exist", "--no-persist"],
            ),
            redirect_stderr(stderr_buf),
            self.assertRaises(SystemExit) as focus_exit,
        ):
            interviewer_cli.main()
        self.assertEqual(focus_exit.exception.code, 2)
        self.assertIn("focus must be one of", stderr_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
