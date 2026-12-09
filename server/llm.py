import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Callable, Literal, Sequence

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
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
