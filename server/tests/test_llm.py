import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from openai import APITimeoutError
from pydantic import BaseModel, ConfigDict, Field

from server import llm
from server.llm import (
    LLMConfigurationError,
    LLMServiceError,
    compact_notes,
    compact_transcript_for_coach,
    compact_transcript_for_interviewer,
)
from server.schemas import TranscriptMessage


class SampleOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    answer: str = Field(min_length=1)
    score: int = Field(ge=1, le=5)


def make_completion(content: str | None, refusal: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, refusal=refusal)
            )
        ]
    )


class GenerateResponseTests(unittest.TestCase):
    def setUp(self) -> None:
        llm._get_client.cache_clear()

    def tearDown(self) -> None:
        llm._get_client.cache_clear()

    def test_uses_strict_json_schema_and_controls_when_response_model_provided(self) -> None:
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = make_completion(
            json.dumps({"answer": "ok", "score": 4})
        )
        with patch.object(llm, "_get_client", return_value=fake_client):
            result = llm.generate_response(
                "System prompt",
                [{"role": "user", "content": "Hello"}],
                output_format="json",
                response_model=SampleOutput,
                temperature=0.0,
                seed=42,
                timeout=12.5,
            )

        self.assertEqual(result, {"answer": "ok", "score": 4})
        kwargs = fake_client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["response_format"]["type"], "json_schema")
        self.assertTrue(kwargs["response_format"]["json_schema"]["strict"])
        self.assertEqual(kwargs["response_format"]["json_schema"]["name"], "SampleOutput")
        self.assertEqual(kwargs["temperature"], 0.0)
        self.assertEqual(kwargs["seed"], 42)
        self.assertEqual(kwargs["timeout"], 12.5)

    def test_retries_validation_failure_with_repair_prompt_and_succeeds(self) -> None:
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = [
            make_completion('{"answer": "ok", "score": 9}'),
            make_completion('{"answer": "ok", "score": 4}'),
        ]
        with patch.object(llm, "_get_client", return_value=fake_client):
            result = llm.generate_response(
                "System prompt",
                [{"role": "user", "content": "Hello"}],
                output_format="json",
                response_model=SampleOutput,
                max_retries=1,
            )

        self.assertEqual(result, {"answer": "ok", "score": 4})
        self.assertEqual(fake_client.chat.completions.create.call_count, 2)
        retry_messages = fake_client.chat.completions.create.call_args_list[1].kwargs["messages"]
        self.assertIn("failed validation", retry_messages[-1]["content"])

    def test_raises_llm_service_error_after_exhausting_retries(self) -> None:
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = make_completion("not-json")
        with patch.object(llm, "_get_client", return_value=fake_client):
            with self.assertRaises(LLMServiceError):
                llm.generate_response(
                    "System prompt",
                    [{"role": "user", "content": "Hello"}],
                    output_format="json",
                    response_model=SampleOutput,
                    max_retries=1,
                )

        self.assertEqual(fake_client.chat.completions.create.call_count, 2)

    def test_maps_openai_error_to_llm_service_error(self) -> None:
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = APITimeoutError(request=MagicMock())
        with patch.object(llm, "_get_client", return_value=fake_client):
            with self.assertRaises(LLMServiceError):
                llm.generate_response(
                    "System prompt",
                    [{"role": "user", "content": "Hello"}],
                    output_format="json",
                )

    def test_raises_configuration_error_when_api_key_missing(self) -> None:
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}, clear=False):
            with self.assertRaises(LLMConfigurationError):
                llm._get_client()

    def test_compacts_long_interviewer_and_coach_contexts(self) -> None:
        long_notes = "\n".join(f"Turn {index} evaluation note detail" for index in range(300))
        compacted_notes = compact_notes(long_notes, max_chars=500)
        self.assertLessEqual(len(compacted_notes), 500)
        self.assertIn("Earlier evaluation notes omitted", compacted_notes)
        self.assertIn("Turn 299", compacted_notes)

        long_transcript = [
            TranscriptMessage(
                role="interviewer" if index % 2 == 0 else "candidate",
                content=("Q: " if index % 2 == 0 else "A: ") + ("x" * 1500),
            )
            for index in range(20)
        ]
        interviewer_msgs, omitted = compact_transcript_for_interviewer(
            long_transcript,
            max_messages=6,
            max_total_chars=3000,
            max_message_chars=600,
        )
        self.assertGreater(omitted, 0)
        self.assertLessEqual(len(interviewer_msgs), 6)
        self.assertLessEqual(
            sum(len(str(item["content"])) for item in interviewer_msgs),
            3000,
        )

        coach_msgs = compact_transcript_for_coach(
            long_transcript,
            max_total_chars=4000,
            max_question_chars=150,
            max_answer_chars=400,
        )
        self.assertEqual(len(coach_msgs), 20)
        self.assertLessEqual(
            sum(len(str(item["content"])) for item in coach_msgs),
            4000,
        )


if __name__ == "__main__":
    unittest.main()
