"""Serve a recorded transcript as an offline, read-only fake panel."""

from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict, deque
from typing import TYPE_CHECKING, Any

import orjson

from ._guard import ReadOnlyViolation, check_read_only
from ._redact import Redactor

if TYPE_CHECKING:
    from ._transcript import Transcript

_PROTOCOL_FIELDS = frozenset({"command", "messageID"})


def _key(command: str, fields: dict[str, Any]) -> bytes:
    return orjson.dumps([command.casefold(), fields], option=orjson.OPT_SORT_KEYS)


class ReplayServer:
    """Answer requests from a transcript over the TCP framing (CRLF JSON).

    Requests are matched by command and fields to recorded responses, in
    recorded order (the last answer repeats). Writes and unknown requests get
    a ``400`` response and change nothing. Recorded notifications are sent
    once per client, after its first ``RequestParamList``. Only requests
    identical to recorded ones are answered, so ``ICModelController.start()``,
    whose requests differ from the capture probes, does not complete. Requests whose
    recording timed out get no reply. Binds to ``127.0.0.1`` by default.
    """

    def __init__(self, transcript: Transcript, host: str = "127.0.0.1", port: int = 0) -> None:
        self._host = host
        self._port = port
        self._server: asyncio.Server | None = None
        self._answers: dict[bytes, list[dict[str, Any] | None]] = defaultdict(list)
        self._notifications: list[dict[str, Any]] = []
        self._load(transcript)
        self._writers: set[asyncio.StreamWriter] = set()

    def _load(self, transcript: Transcript) -> None:
        requests: dict[int, bytes] = {}
        for record in transcript.records:
            kind = record.get("type")
            if kind == "request" and isinstance(record.get("payload"), dict):
                requests[record["seq"]] = _key(str(record.get("command")), record["payload"])
            elif kind in {"response", "error"} and record.get("request_seq") in requests:
                key = requests[record["request_seq"]]
                if kind == "response":
                    self._answers[key].append(record.get("payload"))
                elif record.get("kind") == "response":
                    self._answers[key].append({"response": str(record.get("code"))})
                else:
                    self._answers[key].append(None)  # recorded timeout: stay silent
            elif kind == "notification" and isinstance(record.get("payload"), dict):
                self._notifications.append(record["payload"])

    @property
    def host(self) -> str:
        """Bound host."""
        return self._host

    @property
    def port(self) -> int:
        """Bound port (resolved after :meth:`start`)."""
        if self._server is not None and self._server.sockets:
            return int(self._server.sockets[0].getsockname()[1])
        return self._port

    async def start(self) -> None:
        """Start listening."""
        self._server = await asyncio.start_server(self._client, self._host, self._port)

    async def stop(self) -> None:
        """Stop listening and close clients."""
        for writer in list(self._writers):
            writer.close()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def serve_forever(self) -> None:
        """Serve until cancelled."""
        if self._server is None:
            await self.start()
        assert self._server is not None
        await self._server.serve_forever()

    async def __aenter__(self) -> ReplayServer:
        await self.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.stop()

    def _answer(self, message: dict[str, Any]) -> dict[str, Any] | None:
        command = str(message.get("command", ""))
        fields = {k: v for k, v in message.items() if k not in _PROTOCOL_FIELDS}
        try:
            check_read_only(command, fields)
        except ReadOnlyViolation:
            return {"command": "Error", "response": "400", "description": "read-only replay"}
        answers = self._answers.get(_key(command, Redactor().redact(fields)))
        if not answers:
            return {"command": "Error", "response": "400", "description": "not in transcript"}
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        return None if answer is None else dict(answer)

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        pending = deque(self._notifications)
        try:
            while line := await reader.readline():
                try:
                    message = orjson.loads(line)
                except orjson.JSONDecodeError:
                    continue
                if not isinstance(message, dict):
                    continue
                reply = self._answer(message)
                if reply is not None:
                    reply["messageID"] = message.get("messageID")
                    writer.write(orjson.dumps(reply) + b"\r\n")
                if str(message.get("command", "")).casefold() == "requestparamlist":
                    while pending:
                        writer.write(orjson.dumps(pending.popleft()) + b"\r\n")
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        except ValueError:
            # A line over the stream limit: drop this client, keep serving.
            pass
        finally:
            self._writers.discard(writer)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
