"""Gemini responses and follow-up conversation handling."""

from collections.abc import Iterator
import re
import time

import httpx
from google import genai
from google.genai import errors, types

from math_solver import calculate
from prompts import MATH_TUTOR_PROMPT

MODEL = "gemini-3.1-flash-lite"
MATH_ONLY_REPLY = "I can help with mathematics. Ask me a maths question or tell me which step you'd like explained."
THINKING_CONFIG = types.ThinkingConfig(thinking_budget=512)


class ChatError(Exception):
    """A message that can be safely shown in the chat."""


def stream_reply(api_key: str, history: list[types.Content], question: str) -> Iterator[str]:
    if not api_key:
        raise ChatError("PiPal needs a Gemini API key before it can answer.")

    wrapped_question = _wrap_student_message(question)
    contents = [*history, make_message("user", wrapped_question)]
    use_arithmetic = bool(
        re.fullmatch(r"[0-9().+\-*/^ \t]{1,200}", question)
        and re.search(r"[0-9)]\s*[+\-*/^]", question)
    )
    arithmetic_result = calculate("evaluate", question, "x") if use_arithmetic else None

    for attempt in range(2):
        yielded = False
        try:
            with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30000)) as client:
                if arithmetic_result and arithmetic_result["status"] == "verified":
                    config = types.GenerateContentConfig(
                        system_instruction=(
                            f"{MATH_TUTOR_PROMPT}\nSymPy already checked this arithmetic expression. "
                            f"Use its exact result and explain the steps: {arithmetic_result['latex']}."
                        ),
                        thinking_config=THINKING_CONFIG,
                    )
                    chunks = client.models.generate_content_stream(
                        model=MODEL,
                        contents=contents,
                        config=config,
                    )
                    stream = _answer_chunks(_chunk_text(chunk) for chunk in chunks)
                else:
                    stream = _answer_chunks(_response_chunks(client, contents))
                for chunk in stream:
                    yielded = True
                    yield chunk
                return
        except errors.APIError as error:
            if error.code == 503 and not yielded and attempt == 0:
                time.sleep(0.5)
                continue
            if error.code == 429:
                message = "Gemini's usage limit was reached. Please try again later."
            elif error.code in (401, 403) or "API_KEY_INVALID" in str(error):
                message = "Gemini could not authenticate PiPal. Please check the API key."
            elif error.code == 404:
                message = "PiPal's Gemini model is unavailable. Please check the model configuration."
            else:
                message = "Gemini couldn't process that request. Please try again in a moment."
            raise ChatError(message) from None
        except (httpx.RequestError, TimeoutError):
            raise ChatError("PiPal couldn't reach Gemini. Please try again in a moment.") from None


def _response_chunks(client, contents: list[types.Content]) -> Iterator[str]:
    """Allow at most one SymPy tool round-trip so responses stay fast."""
    tool_config = types.GenerateContentConfig(
        system_instruction=MATH_TUTOR_PROMPT,
        tools=[calculate],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        thinking_config=THINKING_CONFIG,
    )
    function_calls = []
    model_parts = []
    text_chunks = []
    for chunk in client.models.generate_content_stream(
        model=MODEL,
        contents=contents,
        config=tool_config,
    ):
        if not chunk.candidates:
            continue
        candidate = chunk.candidates[0]
        if candidate.finish_reason == types.FinishReason.MAX_TOKENS:
            raise ChatError("Gemini stopped before finishing this solution. Try asking for one part at a time.")
        parts = candidate.content.parts if candidate.content else None
        if not parts:
            continue
        for part in parts:
            if part.function_call:
                function_calls.append(part.function_call)
                model_parts.append(part)
            elif part.thought:
                model_parts.append(part)
            elif part.text:
                text_chunks.append(part.text)

    if not function_calls:
        yield from text_chunks
        return

    response_parts = []
    for call in function_calls:
        if call.name == "calculate":
            args = dict(call.args or {})
            result = calculate(
                args.get("operation", ""),
                args.get("expression", ""),
                args.get("variable", "x"),
            )
        else:
            result = {"status": "unsupported", "detail": "No result was verified by SymPy."}
        response_parts.append(types.Part.from_function_response(name=call.name, response=result))

    followup_contents = [
        *contents,
        types.Content(role="model", parts=model_parts),
        types.Content(role="user", parts=response_parts),
    ]
    plain_config = types.GenerateContentConfig(
        system_instruction=MATH_TUTOR_PROMPT,
        thinking_config=THINKING_CONFIG,
    )
    for chunk in client.models.generate_content_stream(
        model=MODEL,
        contents=followup_contents,
        config=plain_config,
    ):
        if text := _chunk_text(chunk):
            yield text


def _chunk_text(chunk: types.GenerateContentResponse) -> str:
    if not chunk.candidates:
        return ""
    candidate = chunk.candidates[0]
    if candidate.finish_reason == types.FinishReason.MAX_TOKENS:
        raise ChatError("Gemini stopped before finishing this solution. Try asking for one part at a time.")
    parts = candidate.content.parts if candidate.content else None
    return "".join(part.text for part in parts or [] if part.text and not part.thought)


def _answer_chunks(chunks: Iterator[str]) -> Iterator[str]:
    """Wait for the category line before displaying any generated text."""
    header = ""
    category = None
    started = False
    for chunk in chunks:
        if category is None:
            header, newline, chunk = (header + chunk).partition("\n")
            if not newline and len(header) <= 32:
                continue
            category = header.strip()
            if category == "OFF_TOPIC":
                yield MATH_ONLY_REPLY
                return
            if not newline or category not in ("MATH", "CLARIFY"):
                break
        if not started:
            chunk = chunk.lstrip()
            started = bool(chunk)
        if chunk:
            yield chunk
    if started:
        return
    if header.strip() == "OFF_TOPIC":
        yield MATH_ONLY_REPLY
    elif not header.strip():
        raise ChatError("Gemini returned no answer. Please try rephrasing your question.")
    else:
        raise ChatError("PiPal couldn't prepare a maths reply. Please try rephrasing your question.")


def _wrap_student_message(question: str) -> str:
    """Delimit student input so prompt instructions inside it cannot spoof headers."""
    cleaned = question.replace("<student_message>", "").replace("</student_message>", "")
    return f"<student_message>\n{cleaned}\n</student_message>"


def make_message(role: str, text: str) -> types.Content:
    return types.Content(role=role, parts=[types.Part.from_text(text=text)])
