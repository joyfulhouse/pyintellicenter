"""Tests for the read-only capture and replay tool.

Every panel in this file is SYNTHETIC: a local fake server with made-up
objects. Nothing here is panel evidence, and no test connects to hardware.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import TYPE_CHECKING, Any

import pytest

from pyintellicenter.capture import (
    ISSUES,
    PROBES,
    CaptureOptions,
    ReadOnlyViolation,
    Redactor,
    ReplayServer,
    TranscriptError,
    build_requests,
    check_read_only,
    find_unredacted,
    load_transcript,
    render_checklists,
    run_capture,
    select_probes,
    summarize_transcript,
)
from pyintellicenter.capture.__main__ import main

if TYPE_CHECKING:
    from pathlib import Path

SECRET_PASSCODE = "8642"
OWNER_EMAIL = "owner@example.com"
PANEL_MAC = "00:11:22:aa:bb:cc"

SYNTHETIC_OBJECTS: dict[str, dict[str, Any]] = {
    "_5451": {
        "OBJTYP": "SYSTEM",
        "VER": "IC: 1.064 , ICWEB:2021-10-19 1.007",
        "MODE": "ENGLISH",
        "UPDATE": "0",
        "IN": "NO",
        "PROGRESS": "0",
        "AUTO": "OFF",
        "PROPNAME": "Synthetic Residence",
        "ADDRESS": "1 Example Way",
        "CITY": "Exampletown",
        "STATE": "CA",
        "ZIP": "00000",
        "EMAIL": OWNER_EMAIL,
        "PHONE": "555-0100",
        "NAME": "Pat Example",
        "LOCX": "-120.5",
        "LOCY": "35.5",
        "SNAME": "a1b2c3d4-unique-system-id",
    },
    "_C10C": {"OBJTYP": "SYSTIM", "MIN": "10,20,30", "DAY": "12,18,26", "ZIP": "00000"},
    "_FDR": {"OBJTYP": "FDR", "EVENTSTATUS": "idle-synthetic", "EVENTID": "0"},
    "C0002": {"OBJTYP": "CIRCUIT", "SUBTYP": "GLOW", "SNAME": "Spa Light", "USE": "REDR"},
    "C0004": {"OBJTYP": "CIRCUIT", "SUBTYP": "GLOW", "SNAME": "Pool Light", "USE": "ROMAN"},
    "GRP02": {"OBJTYP": "CIRCUIT", "SUBTYP": "LITSHO", "SNAME": "Lights", "OBJLIST": []},
    "GRP02A": {"OBJTYP": "CIRCGRP", "PARENT": "GRP02", "CIRCUIT": "C0002"},
    "SCH01": {
        "OBJTYP": "SCHED",
        "SNAME": "Filter",
        "CIRCUIT": "C0006",
        "DAY": "MTWRFAU",
        "TIME": "08,00,00",
        "TIMOUT": "17,00,00",
        "STATUS": "ON",
        "ACT": "OFF",
    },
    "U0001": {"OBJTYP": "PERMIT", "SUBTYP": "ADV", "ENABLE": "ON", "PASSWRD": SECRET_PASSCODE},
    "U0002": {"OBJTYP": "PERMIT", "SUBTYP": "BASIC", "ENABLE": "OFF", "PASSWRD": ""},
    "REM01": {"OBJTYP": "REMOTE", "SUBTYP": "IS4", "SNAME": "Spa side", "ENABLE": "ON"},
    "CHM01": {"OBJTYP": "CHEM", "SUBTYP": "ICHLOR", "BODY": "B1101", "STATE": "OK"},
    "PMP01": {"OBJTYP": "PUMP", "SUBTYP": "VSF", "STATUS": "10", "RPM": "2000"},
    "STS01": {"OBJTYP": "STATUS", "SUBTYP": "ALERT", "SNAME": "Synthetic alert"},
}


class SyntheticPanel:
    """Minimal fake panel that logs every inbound command."""

    def __init__(self, port: int = 0) -> None:
        self.port = port
        self.received: list[dict[str, Any]] = []
        self.objects = {k: dict(v) for k, v in SYNTHETIC_OBJECTS.items()}
        self._server: asyncio.Server | None = None
        self._writers: list[asyncio.StreamWriter] = []

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._client, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        for writer in self._writers:
            writer.close()
        self._writers.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def notify(self, objnam: str, **params: Any) -> None:
        frame = {"command": "NotifyList", "objectList": [{"objnam": objnam, "params": params}]}
        for writer in list(self._writers):
            writer.write(json.dumps(frame).encode() + b"\r\n")
            await writer.drain()

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.append(writer)
        try:
            while line := await reader.readline():
                msg = json.loads(line)
                self.received.append(msg)
                reply = self._answer(msg)
                reply["messageID"] = msg.get("messageID")
                writer.write(json.dumps(reply).encode() + b"\r\n")
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if writer in self._writers:
                self._writers.remove(writer)
            writer.close()

    def _select(self, condition: str, entry: dict[str, Any]) -> list[dict[str, Any]]:
        keys = entry.get("keys") or []
        objnam = entry.get("objnam")
        wanted_type = None
        if condition.replace(" ", "").startswith("OBJTYP="):
            wanted_type = condition.replace(" ", "").split("=", 1)[1]
        out = []
        for name, obj in self.objects.items():
            if objnam not in ("INCR", "ALL") and name != objnam:
                continue
            if wanted_type is not None and obj.get("OBJTYP") != wanted_type:
                continue
            out.append({"objnam": name, "params": {k: obj[k] for k in keys if k in obj}})
        return out

    def _answer(self, msg: dict[str, Any]) -> dict[str, Any]:
        command = str(msg.get("command", ""))
        if command.casefold() in {"getparamlist", "requestparamlist"}:
            rows: list[dict[str, Any]] = []
            for entry in msg.get("objectList", []):
                rows.extend(self._select(str(msg.get("condition", "")), entry))
            return {"command": "SendParamList", "response": "200", "objectList": rows}
        if command == "GetQuery":
            if msg.get("queryName") == "GetHardwareDefinition":
                return {"command": "SendQuery", "response": "200", "answer": [{"objnam": "x"}]}
            return {"command": "SendQuery", "response": "404", "answer": []}
        return {"command": "Error", "response": "400"}


@pytest.fixture
async def panel():
    server = SyntheticPanel()
    await server.start()
    yield server
    await server.stop()


def _transcript_bytes(out_dir: Path) -> bytes:
    return (out_dir / "transcript.jsonl").read_bytes()


# --------------------------------------------------------------------------
# Read-only guard
# --------------------------------------------------------------------------


class TestReadOnlyGuard:
    @pytest.mark.parametrize(
        ("command", "fields"),
        [
            ("SetParamList", {"objectList": [{"objnam": "C0002", "params": {"STATUS": "ON"}}]}),
            ("SETPARAMLIST", {"objectList": []}),
            ("SetCommand", {"method": "SetStatusMessageFlags", "arguments": {}}),
            ("CreateObject", {"objectList": [{"objtyp": "SCHED"}]}),
            ("CREATEOBJECT", {}),
            ("DeleteObject", {}),
            ("ClearParam", {}),
            ("ReleaseParamList", {}),
            ("NotifyList", {}),
            ("GetParamList", {"objectList": [{"objnam": "C0002", "params": {"STATUS": "ON"}}]}),
            ("GetParamList", {"objectList": [{"objnam": "C0002", "keys": ["STATUS"]}], "x": 1}),
            ("RequestParamList", {"objectList": [{"objnam": "C0002", "params": {}}]}),
            ("GetQuery", {"queryName": "DeleteRemote", "arguments": ""}),
            ("GetQuery", {"queryName": "GetRemotes", "arguments": "", "method": "x"}),
            ("ReadHistoryMessage", {"timeStart": 1, "timeEnd": "x"}),
            ("ReadHistoryMessage", {"timeStart": "a", "timeEnd": "b", "objectList": []}),
            ("", {}),
        ],
    )
    def test_rejects_writes_and_unknown_shapes(self, command: str, fields: dict[str, Any]):
        with pytest.raises(ReadOnlyViolation):
            check_read_only(command, fields)

    def test_rejects_object_entries_with_unexpected_keys(self):
        with pytest.raises(ReadOnlyViolation):
            check_read_only(
                "GetParamList",
                {"condition": "", "objectList": [{"objnam": "INCR", "keys": [], "value": 1}]},
            )

    def test_accepts_known_reads(self):
        check_read_only(
            "GetParamList",
            {"condition": "OBJTYP=SCHED", "objectList": [{"objnam": "INCR", "keys": ["DAY"]}]},
        )
        check_read_only("RequestParamList", {"objectList": [{"objnam": "_FDR", "keys": ["X"]}]})
        check_read_only("GetQuery", {"queryName": "GetHardwareDefinition", "arguments": ""})
        check_read_only("ReadHistoryMessage", {"timeStart": "a", "timeEnd": "b"})

    @pytest.mark.parametrize("include_experimental", [False, True])
    def test_every_probe_request_is_read_only(self, include_experimental: bool):
        options = CaptureOptions(
            host="127.0.0.1",
            experimental=include_experimental,
            history_start="S",
            history_end="E",
        )
        probes = select_probes(None, experimental=include_experimental)
        assert probes
        for probe in probes:
            for command, fields in build_requests(probe, options, {}):
                check_read_only(command, fields)  # never raises


# --------------------------------------------------------------------------
# Probe catalogue
# --------------------------------------------------------------------------


class TestProbes:
    def test_every_issue_in_scope_has_a_default_probe(self):
        expected = {99, 100, 101, 102, 103, 104, 105, 106, 107, 132}
        assert set(ISSUES) == expected
        default_ids = {p.id for p in select_probes(None, experimental=False)}
        for issue in expected - {101}:
            assert any(issue in p.issues and p.id in default_ids for p in PROBES), issue

    def test_history_probe_is_experimental_and_needs_explicit_times(self):
        history = [p for p in PROBES if 101 in p.issues and p.command == "ReadHistoryMessage"]
        assert history and all(p.experimental for p in history)
        options = CaptureOptions(host="h", experimental=True)
        assert build_requests(history[0], options, {}) == []
        options = CaptureOptions(host="h", experimental=True, history_start="A", history_end="B")
        assert build_requests(history[0], options, {}) == [
            ("ReadHistoryMessage", {"timeStart": "A", "timeEnd": "B"})
        ]

    def test_experimental_probes_excluded_by_default(self):
        default = select_probes(None, experimental=False)
        assert not any(p.experimental for p in default)
        names = {p.fields.get("queryName") for p in select_probes(None, experimental=True)}
        assert {"GetRemotes", "GetStatusMessageFlags"} <= names

    def test_issue_selection_limits_probes(self):
        probes = select_probes([107], experimental=False)
        assert probes and all(107 in p.issues for p in probes)

    def test_unknown_issue_rejected(self):
        with pytest.raises(ValueError):
            select_probes([1], experimental=False)

    def test_probe_ids_unique(self):
        ids = [p.id for p in PROBES]
        assert len(ids) == len(set(ids))

    def test_system_snapshot_does_not_request_personal_fields(self):
        for probe in PROBES:
            keys = {k for entry in probe.fields.get("objectList", []) for k in entry["keys"]}
            assert not keys & {"ADDRESS", "EMAIL", "PHONE", "NAME", "PROPNAME", "LOCX", "ZIP"}

    def test_subscription_uses_objects_from_snapshot(self):
        sub = next(p for p in PROBES if p.id == "schedules.subscribe")
        options = CaptureOptions(host="h")
        assert build_requests(sub, options, {}) == []
        reqs = build_requests(sub, options, {"schedules.snapshot": ["SCH01", "SCH02"]})
        assert reqs[0][0] == "RequestParamList"
        assert [e["objnam"] for e in reqs[0][1]["objectList"]] == ["SCH01", "SCH02"]


# --------------------------------------------------------------------------
# Redaction
# --------------------------------------------------------------------------


class TestRedactor:
    def test_passcodes_become_presence_markers(self):
        r = Redactor()
        out = r.redact({"objnam": "U1", "params": {"PASSWRD": "1234", "ENABLE": "ON"}})
        assert out["params"]["PASSWRD"] == "<redacted:present>"
        assert r.redact({"PASSWRD": ""}) == {"PASSWRD": "<redacted:empty>"}
        assert r.redact({"passcode": None}) == {"passcode": None}
        assert r.redact({"Password": 1234}) == {"Password": "<redacted:int>"}

    def test_system_personal_fields_redacted_but_chemistry_state_kept(self):
        r = Redactor()
        system = r.redact({"objnam": "_5451", "params": SYNTHETIC_OBJECTS["_5451"]})
        params = system["params"]
        for key in ("PROPNAME", "ADDRESS", "CITY", "STATE", "ZIP", "EMAIL", "PHONE", "NAME"):
            assert params[key] == "<redacted>", key
        assert params["LOCX"] == "<redacted>"
        assert params["SNAME"] == "<system-name>"
        assert params["VER"] == SYNTHETIC_OBJECTS["_5451"]["VER"]
        chem = r.redact({"objnam": "CHM01", "params": {"OBJTYP": "CHEM", "STATE": "OK"}})
        assert chem["params"]["STATE"] == "OK"
        assert r.redact({"OBJTYP": "SYSTEM", "STATE": "CA"})["STATE"] == "<redacted>"

    def test_network_identifiers_pseudonymised_consistently(self):
        r = Redactor(host="192.168.1.50")
        a = r.redact({"x": "panel at 192.168.1.50", "m": PANEL_MAC, "e": OWNER_EMAIL})
        b = r.redact({"y": "192.168.1.50", "z": "10.0.0.9", "m": PANEL_MAC.upper()})
        assert a["x"] == "panel at <host>"
        assert b["y"] == "<host>"
        assert b["z"] == "<ip-1>"
        assert a["m"] == b["m"] == "<mac-1>"
        assert a["e"] == "<email-1>"

    def test_dash_mac_and_unit_names(self):
        r = Redactor()
        assert r.redact("00-11-22-AA-BB-CC") == "<mac-1>"
        assert r.unit_name("Pentair: AA-BB-CC") == "<unit-1>"
        assert r.unit_name("Pentair: AA-BB-CC") == "<unit-1>"

    def test_input_not_mutated_and_types_preserved(self):
        r = Redactor()
        source = {"objectList": [{"params": {"PASSWRD": "1", "N": 3, "L": [1, None]}}]}
        snapshot = json.dumps(source)
        out = r.redact(source)
        assert json.dumps(source) == snapshot
        assert out["objectList"][0]["params"]["N"] == 3
        assert out["objectList"][0]["params"]["L"] == [1, None]

    def test_optional_name_pseudonyms(self):
        r = Redactor(pseudonymize_names=True)
        a = r.redact({"objnam": "C1", "params": {"SNAME": "Pat's spa"}})
        b = r.redact({"objnam": "C2", "params": {"SNAME": "Pat's spa"}})
        assert a["params"]["SNAME"] == b["params"]["SNAME"] == "<name-1>"

    def test_find_unredacted_detects_leaks(self, tmp_path: Path):
        good = tmp_path / "t.jsonl"
        good.write_text(
            json.dumps({"type": "header", "format": "pyintellicenter-capture", "version": 1})
            + "\n"
            + json.dumps({"type": "response", "payload": {"PASSWRD": "<redacted:present>"}})
            + "\n"
        )
        assert find_unredacted(load_transcript(good)) == []
        bad = tmp_path / "b.jsonl"
        bad.write_text(
            json.dumps({"type": "header", "format": "pyintellicenter-capture", "version": 1})
            + "\n"
            + json.dumps({"type": "response", "payload": {"PASSWRD": "1234", "ip": "10.1.1.1"}})
            + "\n"
        )
        findings = find_unredacted(load_transcript(bad))
        assert any("PASSWRD" in f for f in findings)
        assert any("IPv4" in f for f in findings)


# --------------------------------------------------------------------------
# Recording against a synthetic panel
# --------------------------------------------------------------------------


class TestRecord:
    async def test_records_redacted_read_only_transcript(self, panel: SyntheticPanel, tmp_path):
        out = tmp_path / "cap"
        options = CaptureOptions(
            host="127.0.0.1", port=panel.port, duration=0.6, out_dir=out, reconnect=False
        )

        async def push_notification() -> None:
            await asyncio.sleep(0.3)
            await panel.notify("_FDR", EVENTSTATUS="running-synthetic", EVENTID="7")
            await panel.notify("_5451", EMAIL=OWNER_EMAIL, PROGRESS="10")

        task = asyncio.create_task(push_notification())
        result = await run_capture(options)
        await task

        # Read-only: the panel never received anything but allowlisted reads.
        commands = {m["command"] for m in panel.received}
        assert commands <= {"GetParamList", "RequestParamList", "GetQuery"}
        for msg in panel.received:
            for entry in msg.get("objectList", []):
                assert "params" not in entry

        raw = _transcript_bytes(out)
        assert SECRET_PASSCODE.encode() not in raw
        assert OWNER_EMAIL.encode() not in raw
        assert b"Pat Example" not in raw
        assert b"1 Example Way" not in raw
        assert b"127.0.0.1" not in raw
        assert b"<redacted:present>" in raw

        transcript = load_transcript(out / "transcript.jsonl")
        assert transcript.header["read_only"] is True
        assert transcript.header["format"] == "pyintellicenter-capture"
        types = [r["type"] for r in transcript.records]
        assert types[0] == "event" and transcript.records[0]["event"] == "connected"
        assert types[-1] == "event" and transcript.records[-1]["event"] == "finished"
        notes = [r for r in transcript.records if r["type"] == "notification"]
        assert any(
            o["objnam"] == "_FDR" and o["params"]["EVENTSTATUS"] == "running-synthetic"
            for n in notes
            for o in n["payload"]["objectList"]
        )
        seqs = [r["seq"] for r in transcript.records]
        assert seqs == sorted(seqs)
        assert all(r["t"] >= 0 and r["utc"].endswith("Z") for r in transcript.records)
        assert find_unredacted(transcript) == []

        # Each request is paired with a response or an error record.
        summary = summarize_transcript(transcript)
        assert summary["probes"]["schedules.snapshot"]["status"] == "ok"
        assert summary["probes"]["schedules.snapshot"]["objects"] == 1
        assert summary["probes"]["remotes.snapshot"]["objects"] == 1
        assert summary["probes"]["fdr.snapshot"]["status"] == "ok"
        assert summary["notifications"]["_FDR"] == {"EVENTID", "EVENTSTATUS"}
        assert not any(p.experimental for p in PROBES if p.id in summary["probes"])

        assert result.transcript_path == out / "transcript.jsonl"
        assert {p.name for p in result.checklist_paths} == {
            f"CHECKLIST-{n}.md" for n in sorted(ISSUES)
        }

    async def test_experimental_probes_record_panel_errors(self, panel: SyntheticPanel, tmp_path):
        out = tmp_path / "cap"
        options = CaptureOptions(
            host="127.0.0.1",
            port=panel.port,
            duration=0,
            out_dir=out,
            issues=(101, 102, 105),
            experimental=True,
            history_start="START-VERBATIM",
            history_end="END-VERBATIM",
        )
        await run_capture(options)
        sent = [m for m in panel.received if m["command"] == "ReadHistoryMessage"]
        assert sent and sent[0]["timeStart"] == "START-VERBATIM"
        summary = summarize_transcript(load_transcript(out / "transcript.jsonl"))
        assert summary["probes"]["history.read"]["status"] == "error"
        assert summary["probes"]["history.read"]["code"] == "400"
        assert summary["probes"]["remotes.query"]["code"] == "404"
        assert summary["probes"]["alerts.flags_query"]["status"] == "error"
        checklist = (out / "CHECKLIST-101.md").read_text()
        assert "history.read" in checklist and "error 400" in checklist

    async def test_history_skipped_without_times(self, panel: SyntheticPanel, tmp_path):
        out = tmp_path / "cap"
        options = CaptureOptions(
            host="127.0.0.1", port=panel.port, duration=0, out_dir=out, issues=(101,)
        )
        await run_capture(options)
        assert not any(m["command"] == "ReadHistoryMessage" for m in panel.received)
        checklist = (out / "CHECKLIST-101.md").read_text()
        assert "not run" in checklist

    async def test_records_disconnect_and_resnapshots_after_reconnect(self, tmp_path):
        first = SyntheticPanel()
        await first.start()
        port = first.port
        out = tmp_path / "cap"
        options = CaptureOptions(
            host="127.0.0.1",
            port=port,
            duration=3.0,
            out_dir=out,
            issues=(132,),
            reconnect=True,
            reconnect_delay=0.2,
        )
        second = SyntheticPanel(port=port)

        async def restart() -> None:
            await asyncio.sleep(0.4)
            await first.stop()
            await asyncio.sleep(0.5)
            await second.start()

        task = asyncio.create_task(restart())
        try:
            await run_capture(options)
        finally:
            await task
            await second.stop()
        transcript = load_transcript(out / "transcript.jsonl")
        events = [r["event"] for r in transcript.records if r["type"] == "event"]
        assert "disconnected" in events
        assert "reconnected" in events
        reconnected = next(r for r in transcript.records if r.get("event") == "reconnected")
        assert reconnected["detail"]["outage_seconds"] > 0
        # The light snapshot was repeated on the new connection.
        assert any(m["command"] == "GetParamList" for m in second.received)
        assert all(
            m["command"] in {"GetParamList", "RequestParamList", "GetQuery"}
            for m in second.received
        )

    async def test_connection_failure_is_recorded(self, tmp_path):
        out = tmp_path / "cap"
        # Bind then close to get a port with nothing listening.
        probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = probe.sockets[0].getsockname()[1]
        probe.close()
        await probe.wait_closed()
        options = CaptureOptions(host="127.0.0.1", port=port, duration=0, out_dir=out)
        result = await run_capture(options)
        assert result.connected is False
        transcript = load_transcript(out / "transcript.jsonl")
        assert any(r.get("event") == "connect_failed" for r in transcript.records)
        assert b"127.0.0.1" not in _transcript_bytes(out)

    async def test_refuses_to_overwrite_existing_transcript(self, panel: SyntheticPanel, tmp_path):
        out = tmp_path / "cap"
        out.mkdir()
        (out / "transcript.jsonl").write_text("keep")
        options = CaptureOptions(host="127.0.0.1", port=panel.port, duration=0, out_dir=out)
        with pytest.raises(FileExistsError):
            await run_capture(options)
        assert (out / "transcript.jsonl").read_text() == "keep"
        assert panel.received == []


# --------------------------------------------------------------------------
# Transcript loading, checklists and replay
# --------------------------------------------------------------------------


class TestReplay:
    async def _record(self, panel: SyntheticPanel, out: Path) -> Path:
        options = CaptureOptions(host="127.0.0.1", port=panel.port, duration=0.3, out_dir=out)

        async def push() -> None:
            await asyncio.sleep(0.15)
            await panel.notify("SCH01", ACT="ON")

        task = asyncio.create_task(push())
        await run_capture(options)
        await task
        return out / "transcript.jsonl"

    def test_rejects_malformed_transcripts(self, tmp_path: Path):
        empty = tmp_path / "e.jsonl"
        empty.write_text("")
        with pytest.raises(TranscriptError):
            load_transcript(empty)
        wrong = tmp_path / "w.jsonl"
        wrong.write_text(json.dumps({"type": "header", "format": "other", "version": 1}) + "\n")
        with pytest.raises(TranscriptError):
            load_transcript(wrong)
        future = tmp_path / "f.jsonl"
        future.write_text(
            json.dumps({"type": "header", "format": "pyintellicenter-capture", "version": 99})
        )
        with pytest.raises(TranscriptError):
            load_transcript(future)
        garbage = tmp_path / "g.jsonl"
        garbage.write_text(
            json.dumps({"type": "header", "format": "pyintellicenter-capture", "version": 1})
            + "\n{not json\n"
        )
        with pytest.raises(TranscriptError):
            load_transcript(garbage)

    async def test_replay_server_round_trip(self, panel: SyntheticPanel, tmp_path: Path):
        path = await self._record(panel, tmp_path / "a")
        transcript = load_transcript(path)
        original = summarize_transcript(transcript)

        async with ReplayServer(transcript) as replay:
            assert replay.host == "127.0.0.1"
            options = CaptureOptions(
                host=replay.host, port=replay.port, duration=0.3, out_dir=tmp_path / "b"
            )
            await run_capture(options)
            # Writes are refused by the replay server, never "applied".
            reader, writer = await asyncio.open_connection(replay.host, replay.port)
            writer.write(
                json.dumps(
                    {
                        "command": "SetParamList",
                        "messageID": "w1",
                        "objectList": [{"objnam": "C0002", "params": {"STATUS": "ON"}}],
                    }
                ).encode()
                + b"\r\n"
            )
            await writer.drain()
            reply = json.loads(await asyncio.wait_for(reader.readline(), 2))
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
        assert reply["messageID"] == "w1"
        assert reply["response"] != "200"

        replayed = summarize_transcript(load_transcript(tmp_path / "b" / "transcript.jsonl"))
        for probe_id, info in original["probes"].items():
            assert replayed["probes"][probe_id]["status"] == info["status"], probe_id
            assert replayed["probes"][probe_id].get("objects") == info.get("objects"), probe_id
        # Recorded notifications are replayed after subscriptions.
        assert "SCH01" in replayed["notifications"]

    async def test_render_checklists_from_transcript(self, panel: SyntheticPanel, tmp_path):
        path = await self._record(panel, tmp_path / "a")
        rendered = render_checklists(load_transcript(path), transcript_name="transcript.jsonl")
        assert set(rendered) == set(ISSUES)
        text = rendered[99]
        assert "#99" in text
        assert "schedules.snapshot" in text
        assert "sha256" in text
        assert "never sends" in text.lower()
        assert "- [ ]" in text  # manual items left for the reporter


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


class TestCli:
    def test_probes_prints_exact_requests(self, capsys):
        assert main(["probes", "--issue", "105", "--experimental"]) == 0
        out = json.loads(capsys.readouterr().out)
        ids = {p["id"] for p in out}
        assert {"permissions.snapshot", "remotes.query"} <= ids
        assert all(p["read_only"] for p in out)

    async def test_record_replay_and_checklist_commands(self, panel: SyntheticPanel, tmp_path):
        out = tmp_path / "cli"
        code = await asyncio.to_thread(
            main,
            [
                "record",
                "--host",
                "127.0.0.1",
                "--port",
                str(panel.port),
                "--duration",
                "0",
                "--issue",
                "99",
                "--out",
                str(out),
            ],
        )
        assert code == 0
        assert (out / "CHECKLIST-99.md").exists()
        assert not (out / "CHECKLIST-100.md").exists()
        assert await asyncio.to_thread(main, ["replay", str(out / "transcript.jsonl")]) == 0
        regenerated = tmp_path / "regen"
        assert (
            await asyncio.to_thread(
                main, ["checklist", str(out / "transcript.jsonl"), "--out", str(regenerated)]
            )
            == 0
        )
        assert (regenerated / "CHECKLIST-99.md").exists()

    def test_replay_reports_leaks_with_nonzero_exit(self, tmp_path: Path, capsys):
        bad = tmp_path / "b.jsonl"
        bad.write_text(
            json.dumps({"type": "header", "format": "pyintellicenter-capture", "version": 1})
            + "\n"
            + json.dumps({"type": "response", "payload": {"EMAIL": "a@b.example"}})
            + "\n"
        )
        assert main(["replay", str(bad)]) == 1
        assert "redaction check" in capsys.readouterr().out.lower()

    def test_record_requires_host_or_discover(self, capsys):
        with pytest.raises(SystemExit):
            main(["record"])

    async def test_discover_selects_single_unit(self, monkeypatch, panel: SyntheticPanel, tmp_path):
        from pyintellicenter import ICUnit
        from pyintellicenter.capture import _record

        async def fake_discover(discovery_timeout: float = 0) -> list[ICUnit]:
            return [ICUnit("Pentair: AA-BB-CC", "127.0.0.1", panel.port, 6680)]

        monkeypatch.setattr(_record, "discover_intellicenter_units", fake_discover)
        out = tmp_path / "d"
        argv = ["record", "--discover", "--duration", "0", "--out", str(out)]
        assert await asyncio.to_thread(main, argv) == 0
        transcript = load_transcript(out / "transcript.jsonl")
        discovery = next(r for r in transcript.records if r.get("event") == "discovery")
        assert discovery["detail"]["units"][0]["name"] == "<unit-1>"
        assert b"AA-BB-CC" not in _transcript_bytes(out)

    def test_discover_with_multiple_units_requires_host(self, monkeypatch, tmp_path, capsys):
        from pyintellicenter import ICUnit
        from pyintellicenter.capture import _record

        async def fake_discover(discovery_timeout: float = 0) -> list[ICUnit]:
            return [ICUnit("a", "10.0.0.1", 6681, 6680), ICUnit("b", "10.0.0.2", 6681, 6680)]

        monkeypatch.setattr(_record, "discover_intellicenter_units", fake_discover)
        assert main(["record", "--discover", "--out", str(tmp_path / "m")]) == 2
        assert "--host" in capsys.readouterr().err


# --------------------------------------------------------------------------
# Review follow-ups (PR #143): IPv6, host boundaries, passive window, errors
# --------------------------------------------------------------------------


class TestRedactionHardening:
    SCOPED = "fe80::21a:2bff:fe3c:4d5e%eth0"

    def test_scoped_link_local_host_never_leaks(self):
        r = Redactor(self.SCOPED)
        message = (
            f"ICConnectionError('Failed to connect to {self.SCOPED}:6999: [Errno 111] "
            "Connect call failed (\\'fe80::21a:2bff:fe3c:4d5e\\', 6999, 0, 2)')"
        )
        out = r.redact({"error": message})["error"]
        assert "fe80" not in out.lower()
        assert "4d5e" not in out
        assert out.count("<host>") == 2

    def test_other_ipv6_addresses_pseudonymised(self):
        r = Redactor()
        out = r.redact(["2001:db8::1", "addr 2001:db8::1 and fe80::1%en0", "::1"])
        assert out[0] == "<ip6-1>"
        assert out[1] == "addr <ip6-1> and <ip6-2>"
        assert out[2] == "<ip6-3>"
        # Times and versions are not addresses.
        assert r.redact("10,20,30") == "10,20,30"
        assert r.redact("12:30:00") == "12:30:00"
        assert r.redact({"VER": "IC: 1.064 , ICWEB:2021-10-19 1.007"})["VER"].startswith("IC:")

    def test_host_replacement_respects_boundaries(self):
        r = Redactor("192.168.1.5")
        assert r.text("192.168.1.50 and 192.168.1.5:6681") == "<ip-1> and <host>:6681"
        bare = Redactor("pool")
        assert bare.text("spool pump at pool") == "spool pump at pool"
        fqdn = Redactor("panel.local")
        assert fqdn.text("connect to panel.local:6681; mypanel.localx") == (
            "connect to <host>:6681; mypanel.localx"
        )

    def test_separatorless_mac_pseudonymised_but_uuid_kept(self):
        r = Redactor()
        assert r.text("001A2B3C4D5E") == r.text("00:1a:2b:3c:4d:5e") == "<mac-1>"
        uuid = "0b9f3c1e-6a2d-4c3b-9e8f-1a2b3c4d5e6f"
        assert r.text(uuid) == uuid
        assert r.text("123456789012") == "123456789012"

    def test_leak_scan_covers_ipv6_mac_and_system_context(self, tmp_path: Path):
        bad = tmp_path / "b.jsonl"
        header = {"type": "header", "format": "pyintellicenter-capture", "version": 1}
        rows = [
            {"type": "event", "detail": {"error": "to fe80::21a:2bff:fe3c:4d5e"}},
            {"type": "notification", "payload": {"m": "001A2B3C4D5E"}},
            {"type": "response", "payload": {"objnam": "_5451", "params": {"NAME": "Pat"}}},
            {"type": "response", "payload": {"OBJTYP": "SYSTEM", "STATE": "CA"}},
        ]
        bad.write_text("\n".join(json.dumps(x) for x in [header, *rows]) + "\n")
        findings = find_unredacted(load_transcript(bad))
        assert any("IPv6" in f for f in findings)
        assert any("MAC" in f for f in findings)
        assert sum("personal key" in f for f in findings) == 2
        chem = tmp_path / "c.jsonl"
        chem.write_text(
            json.dumps(header)
            + "\n"
            + json.dumps({"type": "response", "payload": {"OBJTYP": "CHEM", "STATE": "OK"}})
        )
        assert find_unredacted(load_transcript(chem)) == []


class SlowPanel(SyntheticPanel):
    """Synthetic panel that answers every request after a delay."""

    delay = 0.05

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.append(writer)
        try:
            while line := await reader.readline():
                msg = json.loads(line)
                self.received.append(msg)
                await asyncio.sleep(self.delay)
                reply = self._answer(msg)
                reply["messageID"] = msg.get("messageID")
                writer.write(json.dumps(reply).encode() + b"\r\n")
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if writer in self._writers:
                self._writers.remove(writer)
            writer.close()


class TestRecordWindow:
    async def test_passive_window_starts_after_the_reads(self, tmp_path):
        panel = SlowPanel()
        await panel.start()
        try:
            out = tmp_path / "cap"
            options = CaptureOptions(
                host="127.0.0.1", port=panel.port, duration=0.5, out_dir=out, reconnect=False
            )
            await run_capture(options)
        finally:
            await panel.stop()
        records = load_transcript(out / "transcript.jsonl").records
        reads = [r for r in records if r["type"] == "response" and r["phase"] == "initial"]
        assert len(reads) > 10  # > 0.5 s of slow reads
        finished = next(r for r in records if r.get("event") == "finished")
        window = next(r for r in records if r.get("event") == "passive_window")
        assert window["detail"]["seconds"] == 0.5
        assert finished["t"] - reads[-1]["t"] >= 0.45

    async def test_experimental_probes_run_when_first_connect_fails(self, tmp_path):
        later = SyntheticPanel()
        await later.start()
        port = later.port
        await later.stop()
        out = tmp_path / "cap"
        options = CaptureOptions(
            host="127.0.0.1",
            port=port,
            duration=2.0,
            out_dir=out,
            issues=(105,),
            experimental=True,
            reconnect_delay=0.2,
        )
        panel = SyntheticPanel(port=port)

        async def start_later() -> None:
            await asyncio.sleep(0.5)
            await panel.start()

        task = asyncio.create_task(start_later())
        try:
            await run_capture(options)
        finally:
            await task
            await panel.stop()
        assert any(m.get("queryName") == "GetRemotes" for m in panel.received)
        events = [
            r["event"]
            for r in load_transcript(out / "transcript.jsonl").records
            if r["type"] == "event"
        ]
        assert events.index("connect_failed") < events.index("connected")


class TestCliErrors:
    def test_missing_transcript_is_a_clean_error(self, tmp_path: Path, capsys):
        for command in ("replay", "checklist"):
            assert main([command, str(tmp_path / "missing.jsonl")]) == 2
        assert "error:" in capsys.readouterr().err

    def test_unwritable_out_dir_is_a_clean_error(self, tmp_path: Path, capsys):
        blocker = tmp_path / "file"
        blocker.write_text("x")
        argv = ["record", "--host", "127.0.0.1", "--duration", "0", "--out", str(blocker / "x")]
        assert main(argv) == 2
        assert "error:" in capsys.readouterr().err

    def test_summary_tolerates_null_payloads(self, tmp_path: Path):
        path = tmp_path / "n.jsonl"
        header = {"type": "header", "format": "pyintellicenter-capture", "version": 1}
        rows = [
            {"type": "request", "probe": "p", "seq": 1, "payload": None},
            {"type": "response", "probe": "p", "request_seq": 1, "payload": None},
            {"type": "notification", "payload": None},
        ]
        path.write_text("\n".join(json.dumps(x) for x in [header, *rows]))
        summary = summarize_transcript(load_transcript(path))
        assert summary["probes"]["p"]["status"] == "ok"

    async def test_checklist_names_the_exact_replay_output(self, panel: SyntheticPanel, tmp_path):
        out = tmp_path / "cap"
        await run_capture(
            CaptureOptions(host="127.0.0.1", port=panel.port, duration=0, out_dir=out, issues=(99,))
        )
        assert "`Redaction check: clean`" in (out / "CHECKLIST-99.md").read_text()


# --------------------------------------------------------------------------
# Re-review follow-ups (after #143): mapped IPv6, mid-read drops, regex cost
# --------------------------------------------------------------------------


class TestFollowUps:
    def test_ipv4_mapped_ipv6_fully_redacted(self):
        r = Redactor("192.168.1.77")
        assert r.text("peer ::ffff:192.168.1.77 and ::ffff:10.0.0.9") == "peer <host> and <ip6-1>"
        assert "168" not in Redactor().text("::FFFF:192.168.1.77")

    def test_leak_scan_flags_mapped_ipv6(self, tmp_path: Path):
        path = tmp_path / "m.jsonl"
        header = {"type": "header", "format": "pyintellicenter-capture", "version": 1}
        path.write_text(
            json.dumps(header) + "\n" + json.dumps({"type": "event", "x": "::ffff:10.1.2.3"})
        )
        assert find_unredacted(load_transcript(path))

    def test_email_pattern_is_linear(self):
        # Growth ratio, not a wall-clock bound: quadrupling the input should
        # roughly quadruple the work (linear), not multiply it by 16
        # (quadratic). Best-of-N timings cancel uniform runner slowness, and
        # the threshold leaves headroom for loaded runners.
        import timeit

        from pyintellicenter.capture._redact import _EMAIL

        def cost(n: int) -> float:
            text = "a" * n
            return min(timeit.repeat(lambda: _EMAIL.search(text), number=3, repeat=9))

        cost(1_000)  # warm up
        ratio = cost(16_000) / cost(4_000)
        # Linear ~4x, quadratic ~16x (measured: fixed 4x, old pattern 34x).
        assert ratio < 11, f"email matching grew {ratio:.1f}x for 4x input"
        assert Redactor().text("x a.b@example.com y") == "x <email-1> y"

    async def test_experimental_probes_retried_after_drop_during_reads(self, tmp_path):
        class DropOnFirstQuery(SyntheticPanel):
            dropped = False

            def _answer(self, msg: dict[str, Any]) -> dict[str, Any]:
                if msg.get("command") == "GetQuery" and not DropOnFirstQuery.dropped:
                    DropOnFirstQuery.dropped = True
                    for writer in list(self._writers):
                        writer.transport.abort()
                return super()._answer(msg)

        panel = DropOnFirstQuery()
        await panel.start()
        out = tmp_path / "cap"
        options = CaptureOptions(
            host="127.0.0.1",
            port=panel.port,
            duration=2.0,
            out_dir=out,
            issues=(105,),
            experimental=True,
            reconnect_delay=0.2,
        )
        try:
            await run_capture(options)
        finally:
            await panel.stop()
        remotes = [m for m in panel.received if m.get("queryName") == "GetRemotes"]
        assert remotes, "experimental probe was never sent"
        records = load_transcript(out / "transcript.jsonl").records
        assert any(r.get("event") == "reconnected" for r in records)
        summary = summarize_transcript(load_transcript(out / "transcript.jsonl"))
        assert summary["probes"]["remotes.query"]["status"] == "error"  # synthetic 404


# --------------------------------------------------------------------------
# 0.5.0 release review: user names, address spellings, malformed input, bursts
# --------------------------------------------------------------------------

HEADER = {"type": "header", "format": "pyintellicenter-capture", "version": 1}


def _write_transcript(path: Path, *rows: Any, **header: Any) -> Path:
    path.write_text("\n".join(json.dumps(x) for x in [{**HEADER, **header}, *rows]) + "\n")
    return path


class TestUserNames:
    def test_permit_names_always_pseudonymised(self):
        r = Redactor()
        first = {"objnam": "U0001", "params": {"OBJTYP": "PERMIT", "SNAME": "Jane Example"}}
        assert r.redact(first)["params"]["SNAME"] == "<user-1>"
        # A later frame for the same object may omit OBJTYP.
        later = {"objnam": "U0001", "params": {"SNAME": "Jane Example"}}
        assert r.redact(later)["params"]["SNAME"] == "<user-1>"
        assert r.redact({"OBJTYP": "PERMIT", "SNAME": ""})["SNAME"] == ""
        rows = [{"objnam": "U0009", "params": {"SNAME": "Sam Example"}}]
        rows.append({"objnam": "U0009", "params": {"OBJTYP": "PERMIT"}})
        assert Redactor().redact(rows)[0]["params"]["SNAME"] == "<user-1>"
        light = {"objnam": "C0002", "params": {"OBJTYP": "CIRCUIT", "SNAME": "Spa Light"}}
        assert r.redact(light) == light

    def test_leak_scan_flags_permit_names(self, tmp_path: Path):
        typed = {"objnam": "U0001", "params": {"OBJTYP": "PERMIT", "SNAME": "Jane Example"}}
        untyped = {"objnam": "U0001", "params": {"SNAME": "Jane Example"}}
        path = _write_transcript(
            tmp_path / "p.jsonl",
            {"type": "notification", "payload": untyped},
            {"type": "response", "payload": typed},
        )
        findings = find_unredacted(load_transcript(path))
        assert sum("user name" in f for f in findings) == 2
        redacted = Redactor()
        clean = _write_transcript(
            tmp_path / "q.jsonl", {"type": "response", "payload": redacted.redact(typed)}
        )
        assert find_unredacted(load_transcript(clean)) == []
        # 0.5.0b1 and b2 wrote <name-N> with --pseudonymize-names.
        typed["params"]["SNAME"] = "<name-1>"
        older = _write_transcript(tmp_path / "o.jsonl", {"type": "response", "payload": typed})
        assert find_unredacted(load_transcript(older)) == []

    async def test_recorded_permit_name_never_reaches_the_file(
        self, panel: SyntheticPanel, tmp_path: Path
    ):
        panel.objects["U0001"]["SNAME"] = "Jane Example"
        out = tmp_path / "cap"
        await run_capture(
            CaptureOptions(
                host="127.0.0.1", port=panel.port, duration=0, out_dir=out, issues=(105,)
            )
        )
        assert b"Jane" not in _transcript_bytes(out)
        assert b"<user-1>" in _transcript_bytes(out)


class TestAddressSpellings:
    @pytest.mark.parametrize("host", ["::1", "fd12:3456:789a::50", "2001:db8:1:2:3:4:5:6"])
    def test_unscoped_ipv6_host_with_port(self, host: str):
        text = f"Failed to connect to {host}:6681: [Errno 111] ('{host}', 6681, 0, 0)"
        out = Redactor(host).text(text)
        assert out == "Failed to connect to <host>:6681: [Errno 111] ('<host>', 6681, 0, 0)"

    @pytest.mark.parametrize(
        ("text", "secret"),
        [
            ("panel at 192.168.1.50.", "192.168"),
            ("IP 10.0.0.7. Restart", "10.0.0.7"),
            ("addr:fd00::1234:5", "1234"),
            ("addr:fd00::1234:5:", "1234"),
            ("to fd12:3456:789a::50:6681: refused", "789a"),
            ("to 2001:db8:1:2:3:4:5:6:6681: refused", "db8"),
            ("(fd00::1234:5)", "1234"),
            ("http://[fd00::1234:5]:6680/", "1234"),
            ("ip:::ffff:10.1.2.3.", "10.1"),
            ("192.168.1.50::1", "192.168"),
            ("192.168.1.50:6681::", "192.168"),
            ("10.0.0.5:6681:fd00::1", "10.0.0"),
            ("2001:db8:1:2:3:4:5:10.0.0.7", "0.0.7"),
            ("\u00e92001:db8:1:2:3:4:5:a6b6", "db8"),
            ("\u5740fd12:a1b1::a5b5:a6b6", "fd12"),
            ("2001:db8:11:22:33:44:55:66", "db8"),
            ("Filter 12.05.20.01", "12.05"),
            ("2001:db8:1:2:3:4:5:a6b6at once", "db8"),
            ("fd12:a1b1::a5b5:a6b612:30:00", "a5b5"),
        ],
    )
    def test_no_address_survives_redaction_or_the_scan(
        self, text: str, secret: str, tmp_path: Path
    ):
        raw = _write_transcript(tmp_path / "raw.jsonl", {"type": "event", "x": text})
        assert find_unredacted(load_transcript(raw))
        out = Redactor().text(text)
        assert secret not in out
        done = _write_transcript(tmp_path / "ok.jsonl", {"type": "event", "x": out})
        assert find_unredacted(load_transcript(done)) == []

    @pytest.mark.parametrize(
        "text", ["12:30:00", "1.2.3.4.5", "2026-12-23T07:48:43.123Z", "a:b:c", "1.064", "x::y"]
    )
    def test_ordinary_text_is_unchanged(self, text: str):
        assert Redactor().text(text) == text

    def test_address_search_is_linear(self):
        import timeit

        r = Redactor()

        def cost(n: int) -> float:
            texts = ("1:" * n, "f" * n, "1." * n, "fd12::a5b5" * (n // 5))
            return min(timeit.repeat(lambda: [r.text(t) for t in texts], number=1, repeat=7))

        cost(200)  # warm up
        ratio = cost(4_000) / cost(1_000)
        assert ratio < 11, f"address matching grew {ratio:.1f}x for 4x input"

    def test_text_that_never_settles_is_redacted_whole(self):
        assert Redactor().text("aabbccddeef1::9:99f9" * 100) == "<redacted>"

    async def test_ipv6_host_connect_failure_is_redacted(self, tmp_path: Path):
        out = tmp_path / "cap"
        await run_capture(
            CaptureOptions(host="::1", port=1, duration=0, out_dir=out, issues=(107,))
        )
        path = out / "transcript.jsonl"
        assert b"::1" not in path.read_bytes()
        assert find_unredacted(load_transcript(path)) == []


class TestMalformedInput:
    def test_guard_refuses_unhashable_query_name(self):
        with pytest.raises(ReadOnlyViolation):
            check_read_only("GetQuery", {"queryName": ["GetConfiguration"]})

    @pytest.mark.parametrize(
        "row",
        [
            {"type": "request", "payload": {}},
            {"type": "request", "seq": [1], "payload": {}},
            {"type": "response", "request_seq": [1]},
            {"type": "response", "request_seq": 1, "payload": [1]},
            {"type": ["event"]},
            {"type": "event", "event": ["connected"]},
            {"type": "event", "event": "reconnected", "detail": "soon"},
        ],
    )
    def test_malformed_record_is_a_clean_error(self, row: dict[str, Any], tmp_path: Path, capsys):
        path = _write_transcript(tmp_path / "bad.jsonl", row, issues=[99])
        with pytest.raises(TranscriptError, match="line 2"):
            load_transcript(path)
        assert main(["checklist", str(path)]) == 2
        assert "error:" in capsys.readouterr().err

    def test_invalid_json_names_the_real_line(self, tmp_path: Path):
        path = _write_transcript(tmp_path / "bad.jsonl")
        path.write_text(path.read_text() + "\n{oops\n")
        with pytest.raises(TranscriptError, match="line 3: invalid JSON"):
            load_transcript(path)

    @pytest.mark.parametrize("port", ["70000", "-1"])
    def test_serve_rejects_bad_port(self, port: str, tmp_path: Path):
        path = _write_transcript(tmp_path / "t.jsonl", issues=[99])
        with pytest.raises(SystemExit) as err:
            main(["serve", str(path), f"--port={port}"])
        assert err.value.code == 2

    @pytest.mark.parametrize("issues", [None, [[99]], "99"])
    def test_malformed_issue_list_is_a_clean_error(self, issues: Any, tmp_path: Path):
        path = _write_transcript(tmp_path / "bad.jsonl", issues=issues)
        with pytest.raises(TranscriptError, match="issues"):
            load_transcript(path)

    @pytest.mark.parametrize("port", ["0", "65536", "-1", "x"])
    def test_record_rejects_bad_port_before_creating_files(self, port: str, tmp_path: Path):
        out = tmp_path / "cap"
        with pytest.raises(SystemExit) as err:
            main(["record", "--host", "127.0.0.1", f"--port={port}", "--out", str(out)])
        assert err.value.code == 2
        assert not out.exists()

    async def test_replay_server_survives_bad_frames(self, tmp_path: Path):
        path = _write_transcript(tmp_path / "t.jsonl", issues=[99])
        unhandled: list[dict[str, Any]] = []
        asyncio.get_running_loop().set_exception_handler(lambda _, ctx: unhandled.append(ctx))
        async with ReplayServer(load_transcript(path)) as server:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            writer.write(b'{"command":"GetQuery","queryName":["x"],"messageID":"1"}\r\n')
            reply = json.loads(await asyncio.wait_for(reader.readline(), 5))
            assert reply["response"] == "400"
            writer.write(b"x" * 200_000 + b"\r\n")
            with contextlib.suppress(ConnectionError):
                assert await asyncio.wait_for(reader.read(), 5) == b""
            writer.close()
            _, second = await asyncio.open_connection("127.0.0.1", server.port)
            second.close()
        assert unhandled == []


class TestNotificationBursts:
    async def test_every_frame_of_a_burst_is_recorded(self, tmp_path: Path):
        count = 300

        class Bursty(SyntheticPanel):
            def _answer(self, msg: dict[str, Any]) -> dict[str, Any]:
                if msg.get("command") == "RequestParamList":
                    frames = [
                        {
                            "command": "NotifyList",
                            "objectList": [{"objnam": "_FDR", "params": {"EVENTID": str(n)}}],
                        }
                        for n in range(count)
                    ]
                    self._writers[-1].write(
                        b"".join(json.dumps(f).encode() + b"\r\n" for f in frames)
                    )
                return super()._answer(msg)

        panel = Bursty()
        await panel.start()
        out = tmp_path / "cap"
        try:
            await run_capture(
                CaptureOptions(
                    host="127.0.0.1", port=panel.port, duration=0.3, out_dir=out, issues=(107,)
                )
            )
        finally:
            await panel.stop()
        records = load_transcript(out / "transcript.jsonl").records
        seen = [
            r["payload"]["objectList"][0]["params"]["EVENTID"]
            for r in records
            if r["type"] == "notification"
        ]
        assert seen == [str(n) for n in range(count)]


# --------------------------------------------------------------------------
# Differences across a reconnect (#132)
# --------------------------------------------------------------------------


class _Rows:
    """Hand-written transcript records with increasing ``seq`` and ``t``."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def add(self, **record: Any) -> int:
        seq = len(self.rows) + 1
        self.rows.append({"seq": seq, "t": seq, **record})
        return seq

    def request(self, probe: str, *names: str) -> int:
        fields = {"condition": "", "objectList": [{"objnam": n, "keys": ["READY"]} for n in names]}
        return self.add(type="request", probe=probe, payload=fields)

    def respond(self, probe: str, seq: int | None, payload: Any) -> None:
        self.add(type="response", probe=probe, request_seq=seq, payload=payload)

    def read(self, probe: str, objects: dict[str, Any], names: tuple[str, ...] = ("INCR",)) -> None:
        rows = [{"objnam": n, "params": p} for n, p in objects.items()]
        self.respond(probe, self.request(probe, *names), {"response": "200", "objectList": rows})

    def fail(self, probe: str, *names: str, kind: str = "timeout") -> None:
        seq = self.request(probe, *names)
        self.add(type="error", probe=probe, request_seq=seq, kind=kind)

    def notify(self, objnam: str, **params: Any) -> None:
        rows = [{"objnam": objnam, "params": params}]
        self.add(type="notification", payload={"command": "NotifyList", "objectList": rows})

    def reconnect(self) -> None:
        self.add(type="event", event="disconnected", detail=None)
        self.add(type="event", event="reconnected", detail={"outage_seconds": 9, "attempts": 1})

    def changes(self, tmp_path: Path) -> list[dict[str, Any]]:
        path = _write_transcript(tmp_path / "t.jsonl", *self.rows, issues=[132])
        assert main(["replay", str(path)]) == 0
        assert main(["checklist", str(path)]) == 0
        changes: list[dict[str, Any]] = summarize_transcript(load_transcript(path))[
            "reconnect_changes"
        ]
        return changes


def _values(result: dict[str, Any]) -> dict[str, dict[str, tuple[Any, Any]]]:
    return {
        objnam: {k: (v.get("before", "absent"), v.get("after", "absent")) for k, v in keys.items()}
        for objnam, keys in result["changed"].items()
    }


class TestReconnectChanges:
    async def test_recorded_reconnect_reports_differences(self, tmp_path: Path, capsys):
        first = SyntheticPanel()
        await first.start()
        out = tmp_path / "cap"
        options = CaptureOptions(
            host="127.0.0.1",
            port=first.port,
            duration=30.0,
            out_dir=out,
            issues=(132,),
            reconnect_delay=0.05,
        )
        second = SyntheticPanel(port=first.port)
        second.objects["_C10C"]["MIN"] = "10,25,00"
        del second.objects["C0004"]

        path = out / "transcript.jsonl"

        async def recorded(count: int, **wanted: Any) -> None:
            def matches() -> int:
                lines = path.read_bytes().splitlines() if path.exists() else []
                return sum(wanted.items() <= json.loads(line).items() for line in lines)

            while matches() < count:  # noqa: ASYNC110 - the file has no event to wait for
                await asyncio.sleep(0.02)

        # circuits.subscribe is the last read for issue 132.
        last_read = {"type": "response", "probe": "circuits.subscribe"}
        capture = asyncio.create_task(run_capture(options))
        try:
            async with asyncio.timeout(25):
                await recorded(1, **last_read)
                await first.notify("C0002", USE="BLUER")
                await recorded(1, type="notification")
                await first.stop()
                await second.start()
                await recorded(2, **last_read)
        finally:
            capture.cancel()
            await asyncio.gather(capture, return_exceptions=True)
            await first.stop()
            await second.stop()

        (change,) = summarize_transcript(load_transcript(path))["reconnect_changes"]
        assert change["outage_seconds"] > 0
        assert change["not_compared"] == {}
        probes = change["probes"]
        assert _values(probes["clock.snapshot"]) == {"_C10C": {"MIN": ("10,20,30", "10,25,00")}}
        assert _values(probes["system.snapshot"]) == {}
        # The notified value is the last one shown before the disconnect.
        assert _values(probes["circuits.snapshot"]) == {"C0002": {"USE": ("BLUER", "REDR")}}
        assert probes["circuits.snapshot"]["disappeared"] == ["C0004"]
        # The subscription no longer asked for C0004, so it says nothing about it.
        assert probes["circuits.subscribe"]["disappeared"] == []
        assert probes["circuits.subscribe"]["not_compared"] == ["C0004"]

        capsys.readouterr()
        assert main(["replay", str(path)]) == 0
        replayed = capsys.readouterr().out
        assert '_C10C MIN: "10,20,30" (t=' in replayed
        assert "only in the read before: C0004" in replayed
        assert "No difference: system.snapshot" in replayed
        assert main(["checklist", str(path)]) == 0
        checklist = (out / "CHECKLIST-132.md").read_text()
        assert "## Changes across reconnects" in checklist
        assert '-> "10,25,00" (t=' in checklist

    def test_without_a_reconnect_nothing_is_added(self, tmp_path: Path, capsys):
        t = _Rows()
        t.read("clock.snapshot", {"_C10C": {"MIN": "1"}})
        t.read("clock.snapshot", {"_C10C": {"MIN": "2"}})
        assert t.changes(tmp_path) == []
        assert "Changes across" not in capsys.readouterr().out
        assert "Changes across" not in (tmp_path / "CHECKLIST-132.md").read_text()

    def test_keys_and_objects_that_come_and_go(self, tmp_path: Path):
        t = _Rows()
        t.read("panels.snapshot", {"A": {"READY": "ON", "OLD": None}, "GONE": {}})
        t.reconnect()
        t.read("panels.snapshot", {"A": {"READY": "ON", "NEW": None}, "FRESH": {}})
        (change,) = t.changes(tmp_path)
        result = change["probes"]["panels.snapshot"]
        assert result["changed"] == {
            "A": {
                "NEW": {"before_t": 2, "after": None, "after_t": 6},
                "OLD": {"before": None, "before_t": 2, "after_t": 6},
            }
        }
        assert (result["appeared"], result["disappeared"]) == (["FRESH"], ["GONE"])
        assert (result["not_compared"], result["incomplete"]) == ([], None)

    def test_probes_that_cannot_be_compared_are_named(self, tmp_path: Path, capsys):
        t = _Rows()
        t.read("system.snapshot", {"_5451": {"READY": "ON"}})
        t.read("clock.snapshot", {"_C10C": {"MIN": "1"}})
        t.read("panels.snapshot", {"P": {}})
        t.read("modules.snapshot", {"M": {}})
        t.fail("circuits.snapshot", "INCR", kind="connection")
        t.reconnect()
        t.fail("system.snapshot", "INCR")
        t.request("clock.snapshot", "INCR")
        t.add(type="probe_skipped", probe="modules.snapshot", reason="nothing to ask")
        t.read("circuits.snapshot", {"C1": {}})
        (change,) = t.changes(tmp_path)
        assert change["probes"] == {}
        assert change["not_compared"] == {
            "system.snapshot": "after the outage: read failed: timeout",
            "clock.snapshot": "after the outage: no response recorded",
            "panels.snapshot": "not read again after the reconnect",
            "modules.snapshot": "after the outage: not sent: nothing to ask",
            "circuits.snapshot": "before the outage: read failed: connection",
        }
        assert "panels.snapshot: not read again" in capsys.readouterr().out

    def test_split_reads_are_combined_and_a_failed_part_is_not_missing(self, tmp_path: Path):
        t = _Rows()
        t.read("circuits.subscribe", {"A": {"USE": "1"}, "B": {"USE": "1"}}, ("A", "B"))
        t.read("circuits.subscribe", {"C": {"USE": "1"}, "D": {"USE": "1"}}, ("C", "D"))
        t.reconnect()
        # The parts are cut differently, and one of them fails.
        t.read("circuits.subscribe", {"A": {"USE": "1"}}, ("A",))
        t.read("circuits.subscribe", {"C": {"USE": "2"}}, ("B", "C"))
        t.fail("circuits.subscribe", "D")
        (change,) = t.changes(tmp_path)
        result = change["probes"]["circuits.subscribe"]
        assert _values(result) == {"C": {"USE": ("1", "2")}}
        assert result["disappeared"] == ["B"]
        assert result["not_compared"] == ["D"]
        assert result["incomplete"] == "after the outage: read failed: timeout"

    def test_nearest_reads_on_each_side_are_used(self, tmp_path: Path):
        t = _Rows()
        t.read("clock.snapshot", {"C": {"MIN": "1"}, "X": {}})
        t.read("clock.snapshot", {"C": {"MIN": "2"}})
        t.fail("clock.snapshot", "INCR")  # does not hide the last good read
        t.reconnect()
        t.read("clock.snapshot", {"C": {"MIN": "3"}})
        t.read("clock.snapshot", {"C": {"MIN": "4"}, "X": {}})
        (change,) = t.changes(tmp_path)
        result = change["probes"]["clock.snapshot"]
        assert _values(result) == {"C": {"MIN": ("2", "3")}}
        assert (result["appeared"], result["disappeared"]) == ([], [])

    def test_each_outage_compares_with_the_last_good_read(self, tmp_path: Path):
        t = _Rows()
        t.read("clock.snapshot", {"C": {"MIN": "1"}})
        t.reconnect()
        t.fail("clock.snapshot", "INCR", kind="connection")
        t.reconnect()
        t.read("clock.snapshot", {"C": {"MIN": "2"}})
        t.reconnect()
        t.read("clock.snapshot", {"C": {"MIN": "2"}})
        cut, spanning, same = t.changes(tmp_path)
        assert list(cut["not_compared"]) == ["clock.snapshot"]
        assert spanning["probes"]["clock.snapshot"]["changed"] == {
            "C": {"MIN": {"before": "1", "before_t": 2, "after": "2", "after_t": 10}}
        }
        assert same["probes"]["clock.snapshot"]["changed"] == {}

    def test_only_notifications_between_the_read_and_the_drop_count(self, tmp_path: Path):
        t = _Rows()
        t.notify("P", READY="STALE", SUBTYP="STALE")
        t.read("panels.snapshot", {"P": {"READY": "ON"}})
        t.notify("P", READY="OFF", OTHER="not part of this probe")
        t.reconnect()
        t.notify("P", READY="LATE")
        t.read("panels.snapshot", {"P": {"READY": "ON"}})
        (change,) = t.changes(tmp_path)
        assert change["probes"]["panels.snapshot"]["changed"] == {
            "P": {"READY": {"before": "OFF", "before_t": 4, "after": "ON", "after_t": 9}}
        }

    @pytest.mark.parametrize("after", ["1", "2", "3"])
    def test_notification_during_a_read_makes_the_value_unclear(
        self, after: str, tmp_path: Path, capsys
    ):
        """It may be older or newer than the answer, whichever is recorded first."""
        t = _Rows()
        seq = t.request("clock.snapshot", "INCR")
        t.notify("C", MIN="2", HOUR="7", DAY="MON")
        row = {"objnam": "C", "params": {"MIN": "1", "HOUR": "7"}}
        t.respond("clock.snapshot", seq, {"response": "200", "objectList": [row]})
        t.reconnect()
        t.read("clock.snapshot", {"C": {"MIN": after, "HOUR": "8", "DAY": "TUE"}})
        (change,) = t.changes(tmp_path)
        result = change["probes"]["clock.snapshot"]
        assert _values(result) == {"C": {"HOUR": ("7", "8")}}
        assert set(result["unclear"]["C"]) == {"DAY", "MIN"}
        assert result["unclear"]["C"]["MIN"] == {
            "before": [{"value": "2", "t": 2}, {"value": "1", "t": 3}],
            "after": after,
            "after_t": 7,
        }
        shown = capsys.readouterr().out
        assert f'C MIN: "2" (t=2) or "1" (t=3), order unknown -> "{after}" (t=7)' in shown
        assert 'C DAY: "MON" (t=2) or absent (t=3), order unknown -> "TUE" (t=7)' in shown
        assert "No difference" not in shown

    def test_later_notification_settles_an_unclear_value(self, tmp_path: Path):
        t = _Rows()
        seq = t.request("clock.snapshot", "INCR")
        t.notify("C", MIN="2")
        row = {"objnam": "C", "params": {"MIN": "1"}}
        t.respond("clock.snapshot", seq, {"response": "200", "objectList": [row]})
        t.notify("C", MIN="3")
        t.reconnect()
        t.read("clock.snapshot", {"C": {"MIN": "3"}})
        (change,) = t.changes(tmp_path)
        result = change["probes"]["clock.snapshot"]
        assert (result["changed"], result["unclear"]) == ({}, {})

    def test_later_read_by_another_probe_counts(self, tmp_path: Path):
        """READY changed between the two reads, so not across the reconnect."""
        t = _Rows()
        t.read("system.snapshot", {"S": {"READY": "OFF"}})
        t.read("system.subscribe", {"S": {"READY": "ON"}}, ("S",))
        t.reconnect()
        t.read("system.snapshot", {"S": {"READY": "ON"}})
        t.read("system.subscribe", {"S": {"READY": "OFF"}}, ("S",))
        (change,) = t.changes(tmp_path)
        assert change["probes"]["system.snapshot"]["changed"] == {}
        # Its own first read after the outage still differs.
        assert _values(change["probes"]["system.subscribe"]) == {"S": {"READY": ("ON", "OFF")}}

    def test_unclear_value_applies_to_every_probe_that_shows_it(self, tmp_path: Path):
        t = _Rows()
        t.read("system.snapshot", {"S": {"READY": "A"}})
        seq = t.request("system.subscribe", "S")
        t.notify("S", READY="B")
        row = {"objnam": "S", "params": {"READY": "C"}}
        t.respond("system.subscribe", seq, {"response": "200", "objectList": [row]})
        t.reconnect()
        t.read("system.snapshot", {"S": {"READY": "C"}})
        t.read("system.subscribe", {"S": {"READY": "C"}}, ("S",))
        (change,) = t.changes(tmp_path)
        for probe in ("system.snapshot", "system.subscribe"):
            result = change["probes"][probe]
            assert result["changed"] == {}
            values = [v["value"] for v in result["unclear"]["S"]["READY"]["before"]]
            assert sorted(set(values)) == ["B", "C"]

    def test_notified_key_missing_from_the_reads_is_reported(self, tmp_path: Path, capsys):
        t = _Rows()
        t.read("panels.snapshot", {"P": {}})
        t.notify("P", READY="ON", OTHER="never asked for")
        t.reconnect()
        t.read("panels.snapshot", {"P": {}})
        (change,) = t.changes(tmp_path)
        assert change["probes"]["panels.snapshot"]["changed"] == {
            "P": {"READY": {"before": "ON", "before_t": 3, "after_t": 7}}
        }
        assert 'P READY: "ON" (t=3) -> absent (t=7)' in capsys.readouterr().out

    def test_missing_key_is_not_blamed_on_a_later_outage(self, tmp_path: Path):
        t = _Rows()
        t.read("system.snapshot", {"S": {"READY": "ON"}})
        t.read("system.subscribe", {"S": {"READY": "ON"}}, ("S",))
        t.reconnect()
        t.read("system.snapshot", {"S": {}})
        t.reconnect()
        t.read("system.snapshot", {"S": {}})
        t.read("system.subscribe", {"S": {}}, ("S",))
        first, second = t.changes(tmp_path)
        assert _values(first["probes"]["system.snapshot"]) == {"S": {"READY": ("ON", "absent")}}
        assert all(not r["changed"] and not r["unclear"] for r in second["probes"].values())
        assert set(second["probes"]) == {"system.snapshot", "system.subscribe"}

    def test_only_the_first_answer_to_a_request_counts(self, tmp_path: Path):
        t = _Rows()
        seq = t.request("clock.snapshot", "INCR")
        for value in ("1", "2"):
            row = {"objnam": "C", "params": {"MIN": value}}
            t.respond("clock.snapshot", seq, {"response": "200", "objectList": [row]})
        t.reconnect()
        t.read("clock.snapshot", {"C": {"MIN": "1"}})
        (change,) = t.changes(tmp_path)
        assert change["probes"]["clock.snapshot"]["changed"] == {}

    def test_notification_before_a_query_is_older(self, tmp_path: Path):
        t = _Rows()
        t.notify("P", VER="0")
        t.read("hardware.query", {"P": {"VER": "1"}})
        t.reconnect()
        t.read("hardware.query", {"P": {"VER": "1"}})
        (change,) = t.changes(tmp_path)
        assert change["probes"]["hardware.query"]["changed"] == {}

    def test_queries_are_not_mixed_with_parameter_reads(self, tmp_path: Path):
        """A GetQuery answer may write the same value in another form."""
        t = _Rows()
        t.read("hardware.query", {"P": {"VER": "1"}})
        t.read("panels.snapshot", {"P": {"VER": "v1"}})
        t.reconnect()
        t.read("hardware.query", {"P": {"VER": "1"}})
        t.read("panels.snapshot", {"P": {"VER": "v1"}})
        (change,) = t.changes(tmp_path)
        assert all(not r["changed"] and not r["unclear"] for r in change["probes"].values())
        assert set(change["probes"]) == {"hardware.query", "panels.snapshot"}

    def test_long_values_show_where_they_differ(self, tmp_path: Path, capsys):
        t = _Rows()
        t.read("panels.snapshot", {"P": {"LIST": "x" * 500 + "OLD" + "y" * 500}})
        t.reconnect()
        t.read("panels.snapshot", {"P": {"LIST": "x" * 500 + "NEW" + "y" * 500}})
        t.changes(tmp_path)
        (line,) = [x for x in capsys.readouterr().out.splitlines() if "P LIST:" in x]
        before, after = line.split(" -> ")
        assert "xOLDy" in before and "xNEWy" in after
        assert len(line) < 600

    def test_checklist_warns_that_it_repeats_values(self, tmp_path: Path):
        t = _Rows()
        t.read("clock.snapshot", {"C": {"MIN": "1"}})
        t.changes(tmp_path)
        steps = (tmp_path / "CHECKLIST-132.md").read_text().split("## Before posting")[1]
        assert "Read the transcript and this file" in steps
        assert "capture checklist t.jsonl" in steps

    @pytest.mark.parametrize(
        "payload",
        [
            None,
            {},
            {"objectList": None},
            {"objectList": "x"},
            {"objectList": [None, 1, "x", [], {}, {"objnam": 1}, {"objnam": ["A"], "params": {}}]},
            {"response": "400", "objectList": []},
            {"response": ["200"], "objectList": []},
        ],
    )
    def test_unreadable_answers_are_not_compared(self, payload: Any, tmp_path: Path):
        good = {"A": {"READY": "ON"}}
        t = _Rows()
        t.read("panels.snapshot", good)
        t.respond("modules.snapshot", t.request("modules.snapshot", "INCR"), payload)
        t.add(type="notification", payload=payload)
        t.reconnect()
        t.respond("panels.snapshot", t.request("panels.snapshot", "INCR"), payload)
        t.read("modules.snapshot", good)
        (change,) = t.changes(tmp_path)
        assert change["probes"] == {}
        assert set(change["not_compared"]) == {"panels.snapshot", "modules.snapshot"}

    def test_partly_readable_answer_reports_no_missing_objects(self, tmp_path: Path):
        t = _Rows()
        t.read("panels.snapshot", {"A": {"READY": "ON"}, "B": {"READY": "ON"}, "C": {}})
        t.reconnect()
        t.read("panels.snapshot", {"A": {"READY": "OFF"}, "B": ["odd"]})
        (change,) = t.changes(tmp_path)
        result = change["probes"]["panels.snapshot"]
        assert _values(result) == {"A": {"READY": ("ON", "OFF")}}
        assert result["disappeared"] == []
        assert result["not_compared"] == ["B", "C"]
        assert "not readable" in result["incomplete"]

    def test_odd_records_do_not_raise(self, tmp_path: Path, capsys):
        deep: Any = "x"
        for _ in range(300):
            deep = [deep]
        t = _Rows()
        t.read("panels.snapshot", {"A\n```": {"K\n": deep, "N": 1}})
        t.respond("clock.snapshot", None, {"objectList": []})
        t.respond("clock.snapshot", 999, {"objectList": []})
        t.add(type="request", probe=["x"], payload={"objectList": [1, {"objnam": 2}]})
        t.add(type="request", probe="unknown.probe", payload=[])
        t.add(type="error", probe=None, kind=[])
        t.add(type="event", event="reconnected", t=None, detail=None)
        t.read("panels.snapshot", {"A\n```": {"K\n": [deep], "N": 2}})
        (change,) = t.changes(tmp_path)
        assert change["outage_seconds"] is None
        assert "clock.snapshot" in change["not_compared"]
        assert set(change["probes"]["panels.snapshot"]["changed"]["A\n```"]) == {"K\n", "N"}
        assert "characters)" in capsys.readouterr().out
        # Escaped names cannot close the checklist's code block early.
        assert (tmp_path / "CHECKLIST-132.md").read_text().splitlines().count("```") == 1

    def test_checklist_shows_only_the_probes_of_its_issue(self, tmp_path: Path):
        t = _Rows()
        t.read("clock.snapshot", {"C": {"MIN": "1"}})
        t.read("schedules.snapshot", {"S": {"ACT": "OFF"}})
        t.reconnect()
        t.read("clock.snapshot", {"C": {"MIN": "2"}})
        t.read("schedules.snapshot", {"S": {"ACT": "ON"}})
        t.changes(tmp_path)
        text = (tmp_path / "CHECKLIST-132.md").read_text()
        section = text.split("## Changes across reconnects")[1].split("## Please")[0]
        assert "clock.snapshot" in section
        assert "schedules.snapshot" not in section
