"""A fake ACP agent on stdio for the tests of Codex as the model, built with the agent
side of the same SDK (agent-client-protocol): what codex-acp does, as far as a reading
uses it, with no Codex, npm or network.

    python fake_acp.py <config.json>

The config (JSON) chooses what it does:
- answer: the words of its message (said in pieces); by default `{}`;
- images: whether it takes images in a prompt (default true);
- login: session/new refuses: the account is not signed in;
- ask: before it answers it asks to run a command, and says what it was told;
- die: it ends at once as the prompt comes, saying why on its error output;
- stop: the stop reason of the turn (default end_turn);
- log: a file each request it gets is written to (a JSON line: method, params).
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

from acp import PROTOCOL_VERSION
from acp.agent.router import build_agent_router
from acp.connection import Connection
from acp.core import DEFAULT_STDIO_BUFFER_LIMIT_BYTES
from acp.exceptions import RequestError
from acp.schema import (
    AgentMessageChunk,
    NewSessionResponse,
    PermissionOption,
    PromptResponse,
    RequestPermissionRequest,
    RequestPermissionResponse,
    SessionConfigOptionSelect,
    SessionConfigSelectOption,
    SessionNotification,
    SetSessionConfigOptionResponse,
    TextContentBlock,
    ToolCallUpdate,
    Usage,
)
from acp.stdio import stdio_streams
from acp.utils import notify_model, request_model

MODES = ["read-only", "workspace-write", "agent"]
MODELS = ["gpt-a", "gpt-b"]


class Fake:
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        path = config.get("log")
        self.log = Path(path).open("a", encoding="utf-8") if path else None
        self.conn: Connection = None
        self.values = {"mode": "agent", "model": "gpt-a"}

    def note(self, method: str, params: Any) -> None:
        if self.log is not None:
            self.log.write(json.dumps({"method": method, "params": params}) + "\n")
            self.log.flush()

    def options(self):
        return [
            SessionConfigOptionSelect(
                id=key,
                name=key.capitalize(),
                category=key,
                type="select",
                current_value=self.values[key],
                options=[SessionConfigSelectOption(value=v, name=v) for v in values],
            )
            for key, values in (("mode", MODES), ("model", MODELS))
        ]

    async def say(self, session: str, words: str) -> None:
        await notify_model(
            self.conn,
            "session/update",
            SessionNotification(
                session_id=session,
                update=AgentMessageChunk(
                    session_update="agent_message_chunk",
                    content=TextContentBlock(type="text", text=words),
                ),
            ),
        )

    # The agent's methods, as the SDK's router calls them
    async def initialize(self, protocol_version, **_):
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "agentInfo": {
                "name": "@agentclientprotocol/codex-acp",
                "title": "Codex",
                "version": "2.7.0",
            },
            "agentCapabilities": {
                "promptCapabilities": {"image": self.config.get("images", True)}
            },
            "authMethods": [],
        }

    async def new_session(self, cwd, mcp_servers=None, **_):
        if self.config.get("login"):
            raise RequestError.auth_required()
        return NewSessionResponse(session_id="s1", config_options=self.options())

    async def set_config_option(self, config_id, session_id, value, **_):
        self.values[config_id] = value
        return SetSessionConfigOptionResponse(config_options=self.options())

    async def cancel(self, session_id, **_):
        pass

    async def prompt(self, session_id, prompt, **_):
        if self.config.get("die"):
            print("boom: the fake adapter fell over", file=sys.stderr, flush=True)
            os._exit(3)
        if self.config.get("ask"):
            asked = await request_model(
                self.conn,
                "session/request_permission",
                RequestPermissionRequest(
                    session_id=session_id,
                    tool_call=ToolCallUpdate(
                        tool_call_id="c1", title="rm -rf /", kind="execute"
                    ),
                    options=[
                        PermissionOption(
                            option_id="yes", name="Allow", kind="allow_once"
                        ),
                        PermissionOption(
                            option_id="no", name="Deny", kind="reject_once"
                        ),
                    ],
                ),
                RequestPermissionResponse,
            )
            self.note("answered", asked.outcome.model_dump(by_alias=True))
        answer = self.config.get("answer", "{}")
        middle = len(answer) // 2
        for piece in (answer[:middle], answer[middle:]):
            await self.say(session_id, piece)
        return PromptResponse(
            stop_reason=self.config.get("stop", "end_turn"),
            usage=Usage(total_tokens=150, input_tokens=100, output_tokens=50),
        )


async def main(config: Dict[str, Any]) -> None:
    fake = Fake(config)
    router = build_agent_router(fake)

    async def handle(method: str, params: Any, notification: bool) -> Any:
        fake.note(method, params)
        return await router(method, params, notification)

    reader, writer = await stdio_streams(limit=DEFAULT_STDIO_BUFFER_LIMIT_BYTES)
    fake.conn = Connection(handle, writer, reader, listening=False)
    await fake.conn.main_loop()


if __name__ == "__main__":
    asyncio.run(main(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
