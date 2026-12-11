import asyncio
import json
import logging
import os
import weakref
from functools import lru_cache
from pathlib import Path
from typing import AsyncIterator, Callable, Literal, Sequence

from dotenv import load_dotenv
from openai import AsyncOpenAI, OpenAI, OpenAIError
from openai.lib._pydantic import to_strict_json_schema
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_SDK_MAX_RETRIES = 2
DEFAULT_VALIDATION_RETRIES = 2
DEFAULT_TEMPERATURE = 0.2


class LLMConfigurationError(RuntimeError):
    """Raised when required LLM configuration is missing or invalid."""


class LLMServiceError(RuntimeError):
    """Raised when the LLM fails to return a valid response after retries."""


def _get_float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError as error:
        raise LLMConfigurationError(f"{name} must be a valid number") from error


def _get_int_env(name: str, default: int | None = None) -> int | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as error:
        raise LLMConfigurationError(f"{name} must be a valid integer") from error


@lru_cache(maxsize=1)
def _get_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise LLMConfigurationError("OPENAI_API_KEY is not configured")
    timeout = _get_float_env("OPENAI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
    sdk_retries = _get_int_env("OPENAI_SDK_MAX_RETRIES", DEFAULT_SDK_MAX_RETRIES)
    return OpenAI(
        api_key=api_key,
        timeout=timeout,
        max_retries=max(0, sdk_retries or 0),
    )


_async_clients: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, AsyncOpenAI
] = weakref.WeakKeyDictionary()


def _get_async_client() -> AsyncOpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise LLMConfigurationError("OPENAI_API_KEY is not configured")
    loop = asyncio.get_running_loop()
    client = _async_clients.get(loop)
    if client is None:
        timeout = _get_float_env("OPENAI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
        sdk_retries = _get_int_env("OPENAI_SDK_MAX_RETRIES", DEFAULT_SDK_MAX_RETRIES)
        client = AsyncOpenAI(
            api_key=api_key,
            timeout=timeout,
            max_retries=max(0, sdk_retries or 0),
        )
        _async_clients[loop] = client
    return client


class JsonStringFieldExtractor:
    """Incrementally extracts decoded text deltas from a named top-level JSON string field."""

    _ESCAPES = {
        '"': '"',
        "\\": "\\",
        "/": "/",
        "b": "\b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
    }

    def __init__(self, field_name: str) -> None:
        self._field_name = field_name
        self._buffer = ""
        self._value_start: int | None = None
        self._scan_pos = 0
        self._done = False
        self._in_string = False
        self._escaped = False
        self._depth = 0
        self._last_key: str | None = None
        self._current_key: list[str] | None = None
        self._expecting_colon = False
        self._expecting_value = False

    def feed(self, chunk: str) -> str:
        if not chunk or self._done:
            return ""
        self._buffer += chunk
        emitted: list[str] = []

        if self._value_start is None:
            self._advance_to_field()

        if self._value_start is not None and not self._done:
            emitted.append(self._consume_field_value())

        return "".join(emitted)

    def _advance_to_field(self) -> None:
        buf = self._buffer
        n = len(buf)
        while self._scan_pos < n and self._value_start is None:
            ch = buf[self._scan_pos]
            if self._in_string:
                if self._escaped:
                    self._escaped = False
                    if self._current_key is not None:
                        self._current_key.append(self._ESCAPES.get(ch, ch))
                elif ch == "\\":
                    self._escaped = True
                elif ch == '"':
                    self._in_string = False
                    if self._current_key is not None:
                        self._last_key = "".join(self._current_key)
                        self._current_key = None
                        self._expecting_colon = True
                elif self._current_key is not None:
                    self._current_key.append(ch)
                self._scan_pos += 1
                continue

            if ch == "{":
                self._depth += 1
                self._expecting_value = False
            elif ch == "}":
                self._depth = max(0, self._depth - 1)
                self._expecting_value = False
            elif ch == ":" and self._expecting_colon:
                self._expecting_colon = False
                self._expecting_value = True
            elif ch == '"':
                if (
                    self._depth == 1
                    and self._expecting_value
                    and self._last_key == self._field_name
                ):
                    self._value_start = self._scan_pos + 1
                    self._scan_pos += 1
                    return
                self._in_string = True
                if self._depth == 1 and not self._expecting_value:
                    self._current_key = []
                self._expecting_value = False
            elif not ch.isspace():
                self._expecting_colon = False
                if ch == ",":
                    self._expecting_value = False
            self._scan_pos += 1

    def _consume_field_value(self) -> str:
        buf = self._buffer
        n = len(buf)
        out: list[str] = []
        while self._scan_pos < n:
            ch = buf[self._scan_pos]
            if ch == "\\":
                if self._scan_pos + 1 >= n:
                    break
                esc = buf[self._scan_pos + 1]
                if esc == "u":
                    if self._scan_pos + 5 >= n:
                        break
                    hex_digits = buf[self._scan_pos + 2 : self._scan_pos + 6]
                    try:
                        out.append(chr(int(hex_digits, 16)))
                    except ValueError:
                        out.append(f"\\u{hex_digits}")
                    self._scan_pos += 6
                    continue
                out.append(self._ESCAPES.get(esc, esc))
                self._scan_pos += 2
                continue
            if ch == '"':
                self._done = True
                self._scan_pos += 1
                break
            out.append(ch)
            self._scan_pos += 1
        return "".join(out)


def _build_response_format(
    output_format: Literal["text", "json"],
    response_model: type[BaseModel] | None,
) -> dict[str, object]:
    if output_format == "text":
        return {"type": "text"}
    if response_model is not None:
        return {
            "type": "json_schema",
            "json_schema": {
                "name": response_model.__name__,
                "schema": to_strict_json_schema(response_model),
                "strict": True,
            },
        }
    return {"type": "json_object"}


def generate_response(
    system_prompt: str,
    messages: Sequence[ChatCompletionMessageParam],
    output_format: Literal["text", "json"] = "text",
    *,
    response_model: type[BaseModel] | None = None,
    validator: Callable[[dict[str, object]], object] | None = None,
    temperature: float | None = None,
    seed: int | None = None,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> str | dict[str, object]:
    resolved_temperature = (
        temperature
        if temperature is not None
        else _get_float_env("OPENAI_TEMPERATURE", DEFAULT_TEMPERATURE)
    )
    resolved_seed = seed if seed is not None else _get_int_env("OPENAI_SEED")
    resolved_timeout = (
        timeout
        if timeout is not None
        else _get_float_env("OPENAI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
    )
    resolved_retries = (
        max_retries
        if max_retries is not None
        else (_get_int_env("OPENAI_VALIDATION_RETRIES", DEFAULT_VALIDATION_RETRIES) or 0)
    )
    resolved_retries = max(0, resolved_retries)

    response_format = _build_response_format(output_format, response_model)
    conversation: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": system_prompt},
        *messages,
    ]
    client = _get_client()
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    last_error: Exception | None = None
    for attempt in range(resolved_retries + 1):
        create_kwargs: dict[str, object] = {
            "model": model,
            "messages": conversation,
            "response_format": response_format,
            "temperature": resolved_temperature,
            "timeout": resolved_timeout,
        }
        if resolved_seed is not None:
            create_kwargs["seed"] = resolved_seed

        try:
            completion = client.chat.completions.create(**create_kwargs)
        except OpenAIError as error:
            logger.warning(
                "OpenAI request failed on attempt %d/%d: %s",
                attempt + 1,
                resolved_retries + 1,
                error,
            )
            raise LLMServiceError(f"OpenAI request failed: {error}") from error

        message = completion.choices[0].message
        content = message.content
        refusal = getattr(message, "refusal", None)

        if refusal or content is None:
            last_error = LLMServiceError(
                f"The LLM refused or returned no content: {refusal or 'empty response'}"
            )
            logger.warning(
                "Empty or refused LLM response on attempt %d/%d: %s",
                attempt + 1,
                resolved_retries + 1,
                last_error,
            )
            if attempt < resolved_retries:
                conversation.append(
                    {
                        "role": "user",
                        "content": (
                            "Your previous response was empty or refused. "
                            "Follow the system instructions and return a valid response."
                        ),
                    }
                )
                continue
            raise last_error

        if output_format == "text":
            return content

        try:
            result = json.loads(content)
            if not isinstance(result, dict):
                raise ValueError("The LLM response must be a JSON object")
            if validator is not None:
                validator(result)
            elif response_model is not None:
                response_model.model_validate(result)
            return result
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            last_error = error
            logger.warning(
                "LLM JSON/schema validation failed on attempt %d/%d: %s",
                attempt + 1,
                resolved_retries + 1,
                error,
            )
            if attempt < resolved_retries:
                conversation.append({"role": "assistant", "content": content[:2000]})
                conversation.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous JSON response failed validation: {error}. "
                            "Return only a corrected JSON object that satisfies all schema "
                            "and validation rules."
                        ),
                    }
                )
                continue
            raise LLMServiceError(
                f"The LLM returned invalid structured output after "
                f"{resolved_retries + 1} attempts: {error}"
            ) from error

    raise LLMServiceError(f"LLM call failed: {last_error}")


async def generate_response_async(
    system_prompt: str,
    messages: Sequence[ChatCompletionMessageParam],
    output_format: Literal["text", "json"] = "text",
    *,
    response_model: type[BaseModel] | None = None,
    validator: Callable[[dict[str, object]], object] | None = None,
    temperature: float | None = None,
    seed: int | None = None,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> str | dict[str, object]:
    resolved_temperature = (
        temperature
        if temperature is not None
        else _get_float_env("OPENAI_TEMPERATURE", DEFAULT_TEMPERATURE)
    )
    resolved_seed = seed if seed is not None else _get_int_env("OPENAI_SEED")
    resolved_timeout = (
        timeout
        if timeout is not None
        else _get_float_env("OPENAI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
    )
    resolved_retries = (
        max_retries
        if max_retries is not None
        else (_get_int_env("OPENAI_VALIDATION_RETRIES", DEFAULT_VALIDATION_RETRIES) or 0)
    )
    resolved_retries = max(0, resolved_retries)

    response_format = _build_response_format(output_format, response_model)
    conversation: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": system_prompt},
        *messages,
    ]
    client = _get_async_client()
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    last_error: Exception | None = None
    for attempt in range(resolved_retries + 1):
        create_kwargs: dict[str, object] = {
            "model": model,
            "messages": conversation,
            "response_format": response_format,
            "temperature": resolved_temperature,
            "timeout": resolved_timeout,
        }
        if resolved_seed is not None:
            create_kwargs["seed"] = resolved_seed

        try:
            completion = await client.chat.completions.create(**create_kwargs)
        except OpenAIError as error:
            logger.warning(
                "Async OpenAI request failed on attempt %d/%d: %s",
                attempt + 1,
                resolved_retries + 1,
                error,
            )
            raise LLMServiceError(f"OpenAI request failed: {error}") from error

        message = completion.choices[0].message
        content = message.content
        refusal = getattr(message, "refusal", None)

        if refusal or content is None:
            last_error = LLMServiceError(
                f"The LLM refused or returned no content: {refusal or 'empty response'}"
            )
            if attempt < resolved_retries:
                conversation.append(
                    {
                        "role": "user",
                        "content": (
                            "Your previous response was empty or refused. "
                            "Follow the system instructions and return a valid response."
                        ),
                    }
                )
                continue
            raise last_error

        if output_format == "text":
            return content

        try:
            result = json.loads(content)
            if not isinstance(result, dict):
                raise ValueError("The LLM response must be a JSON object")
            if validator is not None:
                validator(result)
            elif response_model is not None:
                response_model.model_validate(result)
            return result
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            last_error = error
            if attempt < resolved_retries:
                conversation.append({"role": "assistant", "content": content[:2000]})
                conversation.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous JSON response failed validation: {error}. "
                            "Return only a corrected JSON object that satisfies all schema "
                            "and validation rules."
                        ),
                    }
                )
                continue
            raise LLMServiceError(
                f"The LLM returned invalid structured output after "
                f"{resolved_retries + 1} attempts: {error}"
            ) from error

    raise LLMServiceError(f"LLM call failed: {last_error}")


async def stream_structured_response(
    system_prompt: str,
    messages: Sequence[ChatCompletionMessageParam],
    *,
    stream_field: str,
    response_model: type[BaseModel],
    validator: Callable[[dict[str, object]], object] | None = None,
    temperature: float | None = None,
    seed: int | None = None,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> AsyncIterator[tuple[Literal["delta", "result"], object]]:
    resolved_temperature = (
        temperature
        if temperature is not None
        else _get_float_env("OPENAI_TEMPERATURE", DEFAULT_TEMPERATURE)
    )
    resolved_seed = seed if seed is not None else _get_int_env("OPENAI_SEED")
    resolved_timeout = (
        timeout
        if timeout is not None
        else _get_float_env("OPENAI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
    )
    resolved_retries = (
        max_retries
        if max_retries is not None
        else (_get_int_env("OPENAI_VALIDATION_RETRIES", DEFAULT_VALIDATION_RETRIES) or 0)
    )
    resolved_retries = max(0, resolved_retries)

    response_format = _build_response_format("json", response_model)
    conversation: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": system_prompt},
        *messages,
    ]
    client = _get_async_client()
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    create_kwargs: dict[str, object] = {
        "model": model,
        "messages": conversation,
        "response_format": response_format,
        "temperature": resolved_temperature,
        "timeout": resolved_timeout,
        "stream": True,
    }
    if resolved_seed is not None:
        create_kwargs["seed"] = resolved_seed

    extractor = JsonStringFieldExtractor(stream_field)
    chunks: list[str] = []
    refusal_chunks: list[str] = []

    try:
        stream = await client.chat.completions.create(**create_kwargs)
        async for event in stream:
            if not event.choices:
                continue
            delta = event.choices[0].delta
            refusal = getattr(delta, "refusal", None)
            if refusal:
                refusal_chunks.append(refusal)
            piece = delta.content
            if piece:
                chunks.append(piece)
                text_delta = extractor.feed(piece)
                if text_delta:
                    yield ("delta", text_delta)
    except OpenAIError as error:
        logger.warning("Async OpenAI streaming request failed: %s", error)
        raise LLMServiceError(f"OpenAI request failed: {error}") from error

    content = "".join(chunks)
    if refusal_chunks or not content:
        if resolved_retries > 0:
            repaired = await generate_response_async(
                system_prompt,
                [
                    *messages,
                    {
                        "role": "user",
                        "content": (
                            "Your previous response was empty or refused. "
                            "Follow the system instructions and return a valid JSON object."
                        ),
                    },
                ],
                output_format="json",
                response_model=response_model,
                validator=validator,
                temperature=resolved_temperature,
                seed=resolved_seed,
                timeout=resolved_timeout,
                max_retries=resolved_retries - 1,
            )
            assert isinstance(repaired, dict)
            yield ("result", repaired)
            return
        raise LLMServiceError(
            f"The LLM refused or returned no content: {''.join(refusal_chunks) or 'empty response'}"
        )

    try:
        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("The LLM response must be a JSON object")
        if validator is not None:
            validator(result)
        else:
            response_model.model_validate(result)
        yield ("result", result)
        return
    except (json.JSONDecodeError, TypeError, ValueError) as error:
        logger.warning("Streamed LLM response failed validation: %s", error)
        if resolved_retries > 0:
            repaired = await generate_response_async(
                system_prompt,
                [
                    *messages,
                    {"role": "assistant", "content": content[:2000]},
                    {
                        "role": "user",
                        "content": (
                            f"Your previous JSON response failed validation: {error}. "
                            "Return only a corrected JSON object that satisfies all schema "
                            "and validation rules."
                        ),
                    },
                ],
                output_format="json",
                response_model=response_model,
                validator=validator,
                temperature=resolved_temperature,
                seed=resolved_seed,
                timeout=resolved_timeout,
                max_retries=resolved_retries - 1,
            )
            assert isinstance(repaired, dict)
            yield ("result", repaired)
            return
        raise LLMServiceError(
            f"The LLM returned invalid structured output: {error}"
        ) from error


def _truncate_text(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    suffix = "... [truncated]"
    if max_chars <= len(suffix):
        return text[:max_chars]
    return f"{text[: max_chars - len(suffix)].rstrip()}{suffix}"


def compact_notes(notes: str, *, max_chars: int) -> str:
    if len(notes) <= max_chars:
        return notes

    marker = "[Earlier evaluation notes omitted]\n"
    budget = max(0, max_chars - len(marker))
    lines = notes.splitlines()
    kept_reversed: list[str] = []
    used = 0
    for line in reversed(lines):
        addition = len(line) + (1 if kept_reversed else 0)
        if used + addition > budget:
            break
        kept_reversed.append(line)
        used += addition

    if not kept_reversed:
        return f"{marker}{_truncate_text(notes[-budget:], budget)}"
    return f"{marker}" + "\n".join(reversed(kept_reversed))


def compact_transcript_for_interviewer(
    transcript: Sequence[object],
    *,
    max_messages: int = 8,
    max_total_chars: int = 8000,
    max_message_chars: int = 1200,
) -> tuple[list[dict[str, object]], int]:
    serialized = [
        message.model_dump() if hasattr(message, "model_dump") else dict(message)  # type: ignore[arg-type]
        for message in transcript
    ]
    total_chars = sum(len(str(item.get("content", ""))) for item in serialized)
    if (
        len(serialized) <= max_messages
        and total_chars <= max_total_chars
        and all(len(str(item.get("content", ""))) <= max_message_chars for item in serialized)
    ):
        return serialized, 0

    recent = serialized[-max_messages:]
    omitted = len(serialized) - len(recent)
    bounded = [
        {
            **item,
            "content": _truncate_text(str(item.get("content", "")), max_message_chars),
        }
        for item in recent
    ]
    running_chars = sum(len(str(item["content"])) for item in bounded)
    while len(bounded) > 2 and running_chars > max_total_chars:
        removed = bounded.pop(0)
        running_chars -= len(str(removed["content"]))
        omitted += 1
    return bounded, omitted


def compact_transcript_for_coach(
    transcript: Sequence[object],
    *,
    max_total_chars: int = 16000,
    max_question_chars: int = 400,
    max_answer_chars: int = 1200,
) -> list[dict[str, object]]:
    serialized = [
        message.model_dump() if hasattr(message, "model_dump") else dict(message)  # type: ignore[arg-type]
        for message in transcript
    ]
    total_chars = sum(len(str(item.get("content", ""))) for item in serialized)
    if total_chars <= max_total_chars:
        return serialized

    questions = [
        _truncate_text(str(item.get("content", "")), max_question_chars)
        for item in serialized
        if item.get("role") != "candidate"
    ]
    question_budget_used = sum(len(q) for q in questions)
    candidate_count = sum(1 for item in serialized if item.get("role") == "candidate")
    remaining_budget = max(candidate_count * 120, max_total_chars - question_budget_used)
    per_answer_budget = min(
        max_answer_chars,
        max(120, remaining_budget // max(1, candidate_count)),
    )

    compacted: list[dict[str, object]] = []
    for item in serialized:
        content = str(item.get("content", ""))
        limit = per_answer_budget if item.get("role") == "candidate" else max_question_chars
        compacted.append({**item, "content": _truncate_text(content, limit)})
    return compacted
