"""A vision model behind an OpenAI-compatible `chat/completions` API reads the pages.

The answer is held to the JSON schema of `Digitized` (`response_format: json_schema`,
strict). A server that does not take a schema gets `json_object` with the schema in the
prompt instead, and keeps getting it.

What it sends and gets is told to the logger `thzlab_core.model` (the photos by size,
never their bytes, and never the key).
"""

from __future__ import annotations

import base64
import io
import json
import logging
import time
from collections.abc import Sequence
from urllib.parse import urlparse

import requests
from PIL import Image

from thzlab_core.adapters.prompting import (
    caption,
    schema_in_prompt,
    shown,
    system_text,
    told,
)
from thzlab_core.application.errors import DigitizeError
from thzlab_core.domain.digitized import (
    AnswerError,
    DigitizeContext,
    Digitization,
    decode,
    schema,
)

TIMEOUT = 300  # seconds: several pages at full size take a minute or two
CHECK_TIMEOUT = 60
_SCHEMA_NAME = "digitized"

log = logging.getLogger("thzlab_core.model")


class OpenAIDigitizer:
    def __init__(
        self,
        base_url: str,
        model: str,
        key: str | None,
        *,
        timeout: float = TIMEOUT,
        session: requests.Session | None = None,
    ):
        self.model = model
        self.server = urlparse(base_url).netloc or base_url
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = key
        self._timeout = timeout
        self._session = session or requests.Session()
        self._takes_schema = True  # until the server refuses one

    def digitize(
        self, pages: Sequence[bytes], context: DigitizeContext
    ) -> Digitization:
        started = time.monotonic()
        system = system_text(context)
        user = told(context, len(pages))
        content = [{"type": "text", "text": user}]
        for number, page in enumerate(pages, 1):
            content += [{"type": "text", "text": caption(number)}, _image(page)]
        log.info(
            "%s @ %s: %d page(s), %d KB",
            self.model,
            self.server,
            len(pages),
            sum(len(p) for p in pages) // 1024,
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ]
        if self._takes_schema:
            reply = self._post(
                {
                    "model": self.model,
                    "messages": messages,
                    "response_format": _schema_format(),
                },
                self._timeout,
                schema_refusal_allowed=True,
            )
            if reply is None:
                self._takes_schema = False
        if not self._takes_schema:
            log.info(
                "%s takes no JSON schema: the schema goes in the prompt", self.server
            )
            system += schema_in_prompt()
            messages[0] = {"role": "system", "content": system}
            reply = self._post(
                {
                    "model": self.model,
                    "messages": messages,
                    "response_format": {"type": "json_object"},
                },
                self._timeout,
            )
        sent = shown(system, user, pages)
        raw = _content(reply, sent)
        seconds = round(time.monotonic() - started, 1)
        usage = reply.get("usage") or {}
        log.info(
            "%s answered in %.1f s, tokens %s in / %s out:\n%s",
            self.model,
            seconds,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            raw,
        )
        try:
            answer = decode(raw)
        except AnswerError as error:
            log.warning(
                "%s: the answer is not the expected JSON: %s", self.model, error
            )
            raise DigitizeError(
                f"{self.model}: the answer is not the expected JSON: {error}",
                prompt=sent,
                raw=raw,
            ) from error
        return Digitization(
            answer=answer,
            model=reply.get("model") or self.model,
            server=self.server,
            seconds=seconds,
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            prompt=sent,
            raw=raw,
        )

    def check(self) -> str:
        """Ask the model what colour a small picture is: the server, the key and the
        model's sight checked at once."""
        picture = io.BytesIO()
        Image.new("RGB", (64, 64), (255, 140, 0)).save(picture, "PNG")
        reply = self._post(
            {
                "model": self.model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": "One word: what colour is this picture?",
                            },
                            _image(picture.getvalue(), "image/png"),
                        ],
                    }
                ],
            },
            CHECK_TIMEOUT,
        )
        return _content(reply, "").strip()

    def _post(
        self, payload: dict, timeout: float, schema_refusal_allowed: bool = False
    ) -> dict | None:
        """The server's reply; None when it refused the schema and that was allowed.
        Raises DigitizeError saying what failed."""
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        try:
            response = self._session.post(
                self._url, json=payload, headers=headers, timeout=timeout
            )
        except requests.Timeout as error:
            log.warning("%s did not answer in %.0f s", self.server, timeout)
            raise DigitizeError(
                f"{self.server} did not answer in {timeout:.0f} s"
            ) from error
        except requests.ConnectionError as error:
            log.warning("cannot reach %s: %s", self._url, error)
            raise DigitizeError(f"cannot reach {self._url}: {error}") from error
        if not response.ok:
            log.warning(
                "%s answered %d: %s", self.server, response.status_code, response.text
            )
        if response.status_code in (401, 403):
            raise DigitizeError(
                f"{self.server} refused the key ({response.status_code}): {_message(response)}",
                raw=response.text,
            )
        if (
            response.status_code in (400, 422)
            and schema_refusal_allowed
            and _about_schema(response)
        ):
            return None
        if not response.ok:
            raise DigitizeError(
                f"{self.server} answered {response.status_code}: {_message(response)}",
                raw=response.text,
            )
        try:
            return response.json()
        except ValueError as error:
            raise DigitizeError(
                f"{self.server} answered something that is not JSON",
                raw=response.text,
            ) from error


def _image(data: bytes, mime: str = "image/jpeg") -> dict:
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}


def _schema_format() -> dict:
    return {
        "type": "json_schema",
        "json_schema": {"name": _SCHEMA_NAME, "strict": True, "schema": schema()},
    }


def _content(reply: dict, sent: str) -> str:
    """The text of the model's message (`sent`: what it was told, kept with an error)."""
    raw = json.dumps(reply, ensure_ascii=False)
    try:
        message = reply["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as error:
        raise DigitizeError(
            f"the reply has no message: {raw[:200]}", prompt=sent, raw=raw
        ) from error
    if message.get("refusal"):
        raise DigitizeError(
            f"the model refused: {message['refusal']}", prompt=sent, raw=raw
        )
    content = message.get("content")
    if not content:
        raise DigitizeError("the model answered nothing", prompt=sent, raw=raw)
    return content


def _message(response: requests.Response) -> str:
    """The error's own words when the server gave them in JSON, else its text."""
    try:
        data = response.json()
    except ValueError:
        return response.text[:300]
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        return str(error.get("message") or error)[:300]
    return str(error or response.text)[:300]


def _about_schema(response: requests.Response) -> bool:
    text = response.text.lower()
    return any(word in text for word in ("response_format", "json_schema", "schema"))
