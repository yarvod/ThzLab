"""Codex as the model that reads the pages, through its adapter for the Agent Client
Protocol (codex-acp, `npx -y @agentclientprotocol/codex-acp`): started for each reading
as a child process, spoken to over its standard input and output with the protocol's
SDK (agent-client-protocol). The only module that imports the SDK.

Codex signs in with the person's own account (`codex login`): no key is kept here.
A reading is one session in an empty folder of its own, in Codex's read-only mode when
it offers modes, with the model asked for (else Codex's own). The pages go as images of
one prompt with the instructions and, since ACP has no structured answers, the JSON
schema in its words; what Codex asks to do is refused. Its message is the answer.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import IO, Any, TypeVar

from acp import PROTOCOL_VERSION, RequestError
from acp.client.connection import ClientSideConnection
from acp.core import DEFAULT_STDIO_BUFFER_LIMIT_BYTES
from acp.schema import (
    AgentMessageChunk,
    AllowedOutcome,
    ClientCapabilities,
    DeniedOutcome,
    ImageContentBlock,
    NewSessionResponse,
    PermissionOption,
    RequestPermissionResponse,
    SessionConfigOptionSelect,
    SessionConfigSelectGroup,
    TextContentBlock,
    ToolCallUpdate,
)
from PIL import Image

from thzlab_core.adapters.prompting import (
    caption,
    schema_in_prompt,
    shown,
    system_text,
    told,
)
from thzlab_core.application.errors import DigitizeError
from thzlab_core.application.providers import CODEX_COMMAND
from thzlab_core.domain.digitized import (
    AnswerError,
    DigitizeContext,
    Digitization,
    decode,
)

MODE, MODEL = "mode", "model"  # categories of a session's options
READ_ONLY = "read-only"  # Codex's mode that writes nothing and asks to run anything
REJECT = "reject_once"  # the kind of a permission's option that refuses it
LOGIN_REQUIRED = -32000  # an ACP error: the account is not signed in
TIMEOUT = 600.0  # s a reading may take, the adapter's start included
CHECK_TIMEOUT = 180.0
END_S = 3.0  # s the process may take to end once its input closed, before it is ended
ERRORS_BYTES = 4096  # the end of what the process wrote to its error output
NOT_SIGNED_IN = "Codex is not signed in: run `codex login` in a terminal, then again"
STOPS = {
    "max_tokens": "Codex stopped at its token limit",
    "max_turn_requests": "Codex stopped after the most requests of a turn",
    "refusal": "Codex refused to answer",
    "cancelled": "Codex's turn was cancelled",
}

log = logging.getLogger("thzlab_core.model")
T = TypeVar("T")


class _Failed(Exception):
    """Why a reading failed, in words for the person; what Codex said by then."""

    def __init__(self, message: str, raw: str = ""):
        super().__init__(message)
        self.raw = raw


def command_line(line: str) -> list[str]:
    """A command line as a person writes it: quotes around spaces; on Windows a
    backslash is a path's."""
    windows = os.name == "nt"
    return [
        part[1:-1] if windows and len(part) > 1 and part[0] == part[-1] == '"' else part
        for part in shlex.split(line, posix=not windows)
    ]


def _windowless() -> dict[str, Any]:
    # A console program started by a window on Windows opens a console of its own
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _values(option: SessionConfigOptionSelect) -> list[str]:
    """The values a session's option offers, its groups opened."""
    found: list[str] = []
    for each in option.options:
        if isinstance(each, SessionConfigSelectGroup):
            found += [choice.value for choice in each.options]
        else:
            found.append(each.value)
    return found


def _image(data: bytes, mime: str) -> ImageContentBlock:
    return ImageContentBlock(
        type="image", data=base64.b64encode(data).decode("ascii"), mime_type=mime
    )


@dataclass(frozen=True)
class _Read:
    text: str
    agent: str  # the adapter as it names itself, with its version
    model: str
    tokens_in: int | None
    tokens_out: int | None


class _Listener:
    """The client side the SDK calls: Codex's message gathered, what it asks to do
    refused (a reading needs nothing done)."""

    def __init__(self) -> None:
        self.words: list[str] = []

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        if isinstance(update, AgentMessageChunk) and isinstance(
            update.content, TextContentBlock
        ):
            self.words.append(update.content.text)

    async def request_permission(
        self,
        session_id: str,
        tool_call: ToolCallUpdate,
        options: list[PermissionOption],
        **_: Any,
    ) -> RequestPermissionResponse:
        log.warning("codex asked to %s: refused", tool_call.title or tool_call.kind)
        refusal = next((o for o in options if o.kind == REJECT), None)
        outcome = (
            DeniedOutcome(outcome="cancelled")
            if refusal is None
            else AllowedOutcome(outcome="selected", option_id=refusal.option_id)
        )
        return RequestPermissionResponse(outcome=outcome)


class _Agent:
    """One start of the adapter: its process, its error output, the connection."""

    def __init__(
        self,
        process: asyncio.subprocess.Process,
        errors: IO[bytes],
        connection: ClientSideConnection,
    ):
        self.process = process
        self.errors = errors
        self.connection = connection
        self.name = "codex"

    async def ask(self, request: Awaitable[T]) -> T:
        """A request's answer; _Failed when Codex refused or its adapter ended."""
        try:
            return await request
        except RequestError as error:
            if error.code == LOGIN_REQUIRED:
                raise _Failed(NOT_SIGNED_IN) from None
            details = f" ({error.data})" if error.data else ""
            raise _Failed(f"{self.name}: {error}{details}") from None
        except ConnectionError:
            raise _Failed(await self._why_ended()) from None

    async def _why_ended(self) -> str:
        try:
            code = await asyncio.wait_for(self.process.wait(), END_S)
            how = f"exit code {code}"
        except TimeoutError:
            how = "it closed its output"
        self.errors.seek(max(0, self.errors.seek(0, 2) - ERRORS_BYTES))
        told = self.errors.read().decode("utf-8", "replace").strip()
        return f"Codex's adapter ended ({how})" + (f":\n{told}" if told else "")


class CodexDigitizer:
    def __init__(
        self, command: str = CODEX_COMMAND, model: str = "", timeout: float = TIMEOUT
    ):
        self.command = command.strip() or CODEX_COMMAND
        self.model = model.strip() or "codex"  # "codex": the one Codex chooses
        self.server = "codex-acp"
        self._wanted = model.strip()
        self._timeout = timeout

    def digitize(
        self, pages: Sequence[bytes], context: DigitizeContext
    ) -> Digitization:
        system = system_text(context) + schema_in_prompt()
        user = told(context, len(pages))
        sent = shown(system, user, pages)
        log.info(
            "codex (%s): %d page(s), %d KB",
            self.command,
            len(pages),
            sum(len(p) for p in pages) // 1024,
        )
        started = time.monotonic()
        blocks = [TextContentBlock(type="text", text=f"{system}\n\n{user}")]
        for number, page in enumerate(pages, 1):
            blocks += [
                TextContentBlock(type="text", text=caption(number)),
                _image(page, "image/jpeg"),
            ]
        read = self._run(blocks, self._timeout, sent)
        seconds = round(time.monotonic() - started, 1)
        log.info(
            "%s (%s) answered in %.1f s, tokens %s in / %s out:\n%s",
            read.agent,
            read.model,
            seconds,
            read.tokens_in,
            read.tokens_out,
            read.text,
        )
        try:
            answer = decode(read.text)
        except AnswerError as error:
            log.warning("codex: the answer is not the expected JSON: %s", error)
            raise DigitizeError(
                f"codex: the answer is not the expected JSON: {error}",
                prompt=sent,
                raw=read.text,
            ) from error
        return Digitization(
            answer=answer,
            model=read.model,
            server=read.agent,
            seconds=seconds,
            tokens_in=read.tokens_in,
            tokens_out=read.tokens_out,
            prompt=sent,
            raw=read.text,
        )

    def check(self) -> str:
        """Ask Codex what colour a small picture is: the adapter, the sign-in and the
        model's sight checked at once."""
        picture = io.BytesIO()
        Image.new("RGB", (64, 64), (255, 140, 0)).save(picture, "PNG")
        question = "One word: what colour is this picture?"
        blocks = [
            TextContentBlock(type="text", text=question),
            _image(picture.getvalue(), "image/png"),
        ]
        read = self._run(blocks, CHECK_TIMEOUT, question)
        return f"{read.agent}, {read.model}: {read.text.strip()}"

    def _run(self, blocks: list, timeout: float, sent: str) -> _Read:
        """A reading in a loop of its own (a worker's thread); DigitizeError saying why
        it failed."""
        try:
            return asyncio.run(asyncio.wait_for(self._read(blocks), timeout))
        except TimeoutError as error:
            log.warning("codex did not answer in %.0f s", timeout)
            raise DigitizeError(
                f"Codex did not answer in {timeout:.0f} s", prompt=sent
            ) from error
        except _Failed as error:
            log.warning("codex: %s", error)
            raise DigitizeError(str(error), prompt=sent, raw=error.raw) from error

    async def _read(self, blocks: list) -> _Read:
        listener = _Listener()
        # Removed once the adapter ended: Windows keeps a folder a process works in
        with tempfile.TemporaryDirectory(
            prefix="thzlab-codex-", ignore_cleanup_errors=True
        ) as folder:
            async with self._started(listener) as agent:
                session = await agent.ask(agent.connection.new_session(cwd=folder))
                model = await self._configure(agent, session)
                answered = await agent.ask(
                    agent.connection.prompt(
                        session_id=session.session_id, prompt=blocks
                    )
                )
        text = "".join(listener.words)
        if answered.stop_reason != "end_turn":
            raise _Failed(STOPS[answered.stop_reason], raw=text)
        usage = answered.usage
        return _Read(
            text,
            agent.name,
            model,
            usage.input_tokens if usage else None,
            usage.output_tokens if usage else None,
        )

    @asynccontextmanager
    async def _started(self, listener: _Listener) -> AsyncIterator[_Agent]:
        """The adapter started and initialized; it ends after."""
        argv = command_line(self.command)
        program = shutil.which(argv[0]) if argv else None
        if program is None:
            raise _Failed(
                f"cannot start Codex's adapter: {argv[0] if argv else 'no command'} "
                "is not found (Node.js brings npx), or set the adapter's command"
            )
        with tempfile.TemporaryFile() as errors:
            try:
                process = await asyncio.create_subprocess_exec(
                    program,
                    *argv[1:],
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=errors,
                    limit=DEFAULT_STDIO_BUFFER_LIMIT_BYTES,
                    **_windowless(),
                )
            except OSError as error:
                raise _Failed(f"cannot start {argv[0]}: {error}") from error
            connection = ClientSideConnection(listener, process.stdin, process.stdout)
            agent = _Agent(process, errors, connection)
            try:
                await self._initialized(agent)
                yield agent
            finally:
                await connection.close()
                await _end(process)

    @staticmethod
    async def _initialized(agent: _Agent) -> None:
        ready = await agent.ask(
            agent.connection.initialize(
                protocol_version=PROTOCOL_VERSION,
                client_capabilities=ClientCapabilities(),
            )
        )
        info = ready.agent_info
        agent.name = f"{info.name} {info.version}" if info else "codex"
        if ready.protocol_version != PROTOCOL_VERSION:
            raise _Failed(
                f"{agent.name} speaks ACP version {ready.protocol_version}, "
                f"this program version {PROTOCOL_VERSION}"
            )
        if not ready.agent_capabilities.prompt_capabilities.image:
            raise _Failed(f"{agent.name} takes no images")

    async def _configure(self, agent: _Agent, session: NewSessionResponse) -> str:
        """The session read-only and on the model asked for; the model it reads with."""
        options = {
            option.category: option
            for option in session.config_options or []
            if isinstance(option, SessionConfigOptionSelect)
        }
        mode = options.get(MODE)
        if mode is not None and READ_ONLY in _values(mode):
            await self._set(agent, session, mode, READ_ONLY)
        model = options.get(MODEL)
        if not self._wanted:
            return model.current_value if model is not None else self.model
        offered = _values(model) if model is not None else []
        if self._wanted not in offered:
            raise _Failed(
                f"Codex has no model {self._wanted!r}; it offers: "
                + (", ".join(offered) or "no choice")
            )
        await self._set(agent, session, model, self._wanted)
        return self._wanted

    @staticmethod
    async def _set(
        agent: _Agent,
        session: NewSessionResponse,
        option: SessionConfigOptionSelect,
        value: str,
    ) -> None:
        if option.current_value != value:
            await agent.ask(
                agent.connection.set_config_option(
                    config_id=option.id, session_id=session.session_id, value=value
                )
            )


async def _end(process: asyncio.subprocess.Process) -> None:
    """Asked to end (its input closed), else made to."""
    if process.returncode is not None:
        return
    if process.stdin is not None:
        process.stdin.close()
    try:
        await asyncio.wait_for(process.wait(), END_S)
    except TimeoutError:
        process.kill()
        await process.wait()
