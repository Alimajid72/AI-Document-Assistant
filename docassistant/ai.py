"""The connection to the AI. Another provider only needs a class with the same `ask` method."""
from __future__ import annotations

import io
import time
from typing import Protocol, TypeVar

import httpx2  # the network library of google-genai
from PIL import Image
from pydantic import BaseModel, ValidationError

from . import settings

Answer = TypeVar("Answer", bound=BaseModel)


class AiError(RuntimeError):
    """The AI could not answer. The message is written for the user."""


class Provider(Protocol):
    def ask(self, instructions: str, prompt: str, schema: type[Answer], pictures: list[Image.Image] = ()) -> Answer: ...


class Gemini:
    def __init__(self, key: str, models: list[str]):
        from google import genai

        self._client = genai.Client(api_key=key, http_options={"timeout": 120_000})
        self._models = [m for m in models if m]

    def ask(self, instructions, prompt, schema, pictures=()):
        from google.genai import errors, types

        parts: list = []
        sound = any(isinstance(p, bytes) for p in pictures)
        for picture in pictures:
            if isinstance(picture, bytes):  # a recording
                parts.append(types.Part.from_bytes(data=picture, mime_type="audio/wav"))
                continue
            buffer = io.BytesIO()
            picture.convert("RGB").save(buffer, "JPEG", quality=88)
            parts.append(types.Part.from_bytes(data=buffer.getvalue(), mime_type="image/jpeg"))
        parts.append(prompt)
        config = types.GenerateContentConfig(system_instruction=instructions, temperature=0,
                                             response_mime_type="application/json", response_schema=schema,
                                             max_output_tokens=2000 if sound else None)  # on an unclear recording the AI can repeat one word without end
        problem = AiError("The AI did not answer. Please try again.")
        for model in self._models:
            for attempt in range(2):
                try:
                    reply = self._client.models.generate_content(model=model, contents=parts, config=config)
                    return schema.model_validate_json(reply.text or "")
                except errors.APIError as error:
                    if error.code in (401, 403) or "API key" in str(error):
                        raise AiError("The AI key is not valid. Check GEMINI_API_KEY in the .env file.") from None
                    if error.code == 429:
                        problem = AiError("The AI limit is used up for the moment. Wait a little and try again.")
                        if model != self._models[-1]:
                            break  # the other model has its own limit
                    elif error.code == 404:
                        problem = AiError(f"The AI model {model} is not available. Check GEMINI_MODEL in the .env file.")
                        break
                    elif error.code and error.code < 500:
                        raise AiError("The AI could not process this document.") from None
                    else:
                        problem = AiError("The AI service is busy. Please try again.")
                    time.sleep(1.5 * (attempt + 1))
                except ValidationError:
                    if sound:
                        raise AiError("The words could not be understood. Speak closer to the microphone, or choose your language in the list.") from None
                    problem = AiError("The AI gave an answer that could not be used. Please try again.")
                except httpx2.HTTPError:  # no internet, timeout
                    problem = AiError("The AI cannot be reached. Check the internet connection.")
                    time.sleep(1)
        raise problem


def connect() -> Provider | None:
    """Return the AI, or None when no key has been entered."""
    key = settings.get("GEMINI_API_KEY")
    if not key:
        return None
    return Gemini(key, [settings.get("GEMINI_MODEL", "gemini-3.5-flash-lite"), settings.get("GEMINI_BACKUP_MODEL")])
