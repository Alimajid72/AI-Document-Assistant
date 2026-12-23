"""The connection to the AI. Another provider only needs a class with the same `ask` method."""
from __future__ import annotations

import io
import re
import time
from functools import lru_cache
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
        self._second: Gemini | None = None
        self._rests: dict[str, float] = {}  # a model whose limit is used up is not asked again before this time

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
                                             max_output_tokens=2000 if sound else None,
                                             http_options=types.HttpOptions(timeout=120_000 if pictures else 1000 * getattr(schema, "seconds", 25)))  # a question must not hang; on an unclear recording the AI can repeat one word without end
        problem = AiError("The AI did not answer. Please try again.")
        ready = [m for m in self._models if self._rests.get(m, 0) <= time.time()]
        if not ready:
            raise self._used_up()
        for model in ready:
            for attempt in range(2):
                try:
                    reply = self._client.models.generate_content(model=model, contents=parts, config=config)
                    return schema.model_validate_json(reply.text or "")
                except errors.APIError as error:
                    if error.code in (401, 403) or "API key" in str(error):
                        raise AiError("The AI key is not valid. Check GEMINI_API_KEY in the .env file.") from None
                    if error.code == 429:
                        delay = re.search(r"retryDelay\W+(\d+)", str(error))
                        self._rests[model] = time.time() + (int(delay[1]) + 1 if delay else 20)
                        problem = self._used_up()
                        break  # the other model has its own limit
                    elif error.code == 404:
                        problem = AiError(f"The AI model {model} is not available. Check GEMINI_MODEL in the .env file.")
                        break
                    elif error.code and error.code < 500:
                        raise AiError("The AI could not process this document.") from None
                    else:
                        problem = AiError("The AI service is busy. Please try again.")
                        if error.code == 504:
                            break  # too slow: the other model may be faster
                    time.sleep(1.5 * (attempt + 1))
                except ValidationError:
                    if sound:
                        raise AiError("The words could not be understood. Speak closer to the microphone, or choose your language in the list.") from None
                    problem = AiError("The AI gave an answer that could not be used. Please try again.")
                except httpx2.TimeoutException:
                    problem = AiError("The AI took too long. Please try again.")
                    break
                except httpx2.HTTPError:  # no internet, timeout
                    problem = AiError("The AI cannot be reached. Check the internet connection.")
                    time.sleep(1)
        raise problem

    @property
    def helper(self) -> Gemini | None:
        """The second model, which checks the answers of the first one. It has its own limit."""
        if len(self._models) < 2 or any(self._rests.get(m, 0) > time.time() for m in self._models[:2]):
            return None
        if not self._second:
            self._second = Gemini.__new__(Gemini)
            self._second._client, self._second._models, self._second._rests, self._second._second = self._client, self._models[1:2], self._rests, None
        return self._second

    def _used_up(self) -> AiError:
        wait = min(self._rests.values()) - time.time()
        if wait < 90:
            return AiError(f"Too many questions at once for the AI. Please try again in {max(1, round(wait))} seconds.")
        when = f"{wait / 3600:.0f} hours" if wait > 5400 else f"{wait / 60:.0f} minutes"
        return AiError(f"The AI limit for today is used up. It is available again in about {when}. Until then you can switch the AI off in Settings and search for words.")


@lru_cache(maxsize=8)
def _gemini(key: str, models: tuple[str, ...]) -> Gemini:
    """One connection for all questions. It stays open, which saves time, and it remembers used up limits."""
    return Gemini(key, list(models))


def connect() -> Provider | None:
    """Return the AI, or None when no key has been entered."""
    key = settings.get("GEMINI_API_KEY")
    if not key:
        return None
    return _gemini(key, (settings.get("GEMINI_MODEL", "gemini-3.5-flash-lite"), settings.get("GEMINI_BACKUP_MODEL")))
