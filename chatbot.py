"""Gemini responses and follow-up conversation handling."""

from collections.abc import Iterator
import re

import httpx
from google import genai
from google.genai import errors, types

from math_solver import calculate
from prompts import MATH_TUTOR_PROMPT

MODEL = "gemini-3.1-flash-lite"
MATH_ONLY_REPLY = "I can help with mathematics. Ask me a maths question or tell me which step you'd like explained."


class ChatError(Exception):
    """A message that can be safely shown in the chat."""


def stream_reply(api_key: str, history: list[types.Content], question: str) -> Iterator[str]:
    if not api_key:
        raise ChatError("PiPal needs a Gemini API key before it can answer.")

    try:
        with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30000)) as client:
            config = types.GenerateContentConfig(system_instruction=MATH_TUTOR_PROMPT)
            if re.fullmatch(r"[0-9().+\-*/^ \t]{1,200}", question) and re.search(
                r"[0-9)]\s*[+\-*/^]", question
            ):
                result = calculate("evaluate", question, "x")
                if result["status"] == "verified":
                    config.system_instruction += (
                        "\nSymPy already checked this arithmetic expression. Use its exact result "
                        f"and explain the steps: {result['latex']}."
                    )
                    chunks = client.models.generate_content_stream(
                        model=MODEL,
                        contents=[*history, make_message("user", question)],
                        config=config,
                    )
                    yield from _answer_chunks(_chunk_text(chunk) for chunk in chunks)
                    return
            chat = client.chats.create(
                model=MODEL,
                history=history,
                config=types.GenerateContentConfig(
                    system_instruction=MATH_TUTOR_PROMPT,
                    tools=[calculate],
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(
                        maximum_remote_calls=4,
                    ),
                ),
            )
            yield from _answer_chunks(_response_chunks(client, chat, history, question))
    except errors.APIError as error:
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


def _response_chunks(client, chat, history, question) -> Iterator[str]:
    """Use the SDK's streamed tool calling, with a plain reply if tools stall."""
    saw_text = saw_tool_call = False
    for chunk in chat.send_message_stream(question):
        saw_tool_call |= bool(chunk.function_calls)
        if text := _chunk_text(chunk):
            saw_text = True
            yield text
    if not saw_text and saw_tool_call:
        for chunk in client.models.generate_content_stream(
            model=MODEL,
            contents=[*history, make_message("user", question)],
            config=types.GenerateContentConfig(system_instruction=MATH_TUTOR_PROMPT),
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


def make_message(role: str, text: str) -> types.Content:
    return types.Content(role=role, parts=[types.Part.from_text(text=text)])
