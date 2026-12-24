"""Per-issue checklist files rendered from a transcript."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._probes import COMMON_MANUAL, ISSUES, PROBES
from ._summary import RECONNECT_NOTE, format_reconnect_change, summarize_transcript

if TYPE_CHECKING:
    from ._transcript import Transcript

REPO = "https://github.com/joyfulhouse/pyintellicenter"


def _outcome(info: dict[str, Any] | None, *, experimental: bool, header: dict[str, Any]) -> str:
    if info is None:
        if experimental and not header.get("experimental"):
            return "not run: experimental probe, re-record with `--experimental`"
        return "not run"
    status = info.get("status")
    if status == "ok":
        count = info.get("objects")
        return "ok" + (f", {count} object(s)" if count is not None else "")
    if status == "error":
        if info.get("kind") == "response":
            return f"error {info.get('code')} from the panel (this is still useful evidence)"
        return f"error ({info.get('kind')})"
    if status == "skipped":
        return f"not run: {info.get('reason')}"
    return "sent, no response recorded"


def render_checklists(transcript: Transcript, *, transcript_name: str) -> dict[int, str]:
    """Return ``{issue: markdown}`` for each issue the transcript was recorded for."""
    header = transcript.header
    summary = summarize_transcript(transcript)
    issues = [i for i in header.get("issues", []) if i in ISSUES]
    events = summary["events"]
    out: dict[int, str] = {}
    for issue in issues:
        info = ISSUES[issue]
        lines = [
            f"# Capture checklist for issue #{issue}: {info.title}",
            "",
            f"- Transcript: `{transcript_name}` (sha256 `{transcript.sha256}`)",
            f"- Recorded (UTC): {header.get('created_utc')}; library "
            f"{header.get('library_version')}; transport {header.get('transport')}; "
            f"passive window {header.get('duration')} s",
            "- Read-only: this tool never sends SetParamList, SetCommand, CreateObject, "
            "DeleteObject or any other write. It only sends the allowlisted reads below.",
            "",
            "## Automatic results",
            "",
        ]
        for probe in PROBES:
            if issue not in probe.issues:
                continue
            result = summary["probes"].get(probe.id)
            outcome = _outcome(result, experimental=probe.experimental, header=header)
            mark = "x" if result is not None and result.get("status") in {"ok", "error"} else " "
            lines.append(f"- [{mark}] `{probe.id}`: {outcome}. {probe.description}")
        noted = [
            e for e in events if e["event"] in {"disconnected", "reconnected", "connect_failed"}
        ]
        lines += ["", "## Connection events", ""]
        if noted:
            for event in noted:
                detail = event.get("detail") or {}
                extra = (
                    f" (outage {detail.get('outage_seconds')} s)"
                    if event["event"] == "reconnected"
                    else ""
                )
                lines.append(f"- t={event['t']} s: {event['event']}{extra}")
        else:
            lines.append("- none (the connection stayed up)")
        if summary["reconnect_changes"]:
            wanted = {probe.id for probe in PROBES if issue in probe.issues}
            lines += ["", "## Changes across reconnects", "", RECONNECT_NOTE, "", "```text"]
            for change in summary["reconnect_changes"]:
                lines += format_reconnect_change(change, wanted)
            lines.append("```")
        lines += ["", "## Please fill in before posting", ""]
        lines += [f"- [ ] {item}" for item in (*COMMON_MANUAL, *info.manual)]
        lines += [
            "",
            "## Before posting",
            "",
            f"- [ ] Run `python -m pyintellicenter.capture replay {transcript_name}` and "
            "confirm it prints `Redaction check: clean`.",
            "- [ ] Read the transcript and this file yourself. Equipment names (SNAME) are kept "
            "unless you recorded with `--pseudonymize-names`.",
            "- [ ] This file can repeat values from the transcript. If you edited the transcript, "
            f"run `python -m pyintellicenter.capture checklist {transcript_name}` again before "
            "you fill in this file.",
            f"- [ ] Attach `{transcript_name}` and this file to {REPO}/issues/{issue}.",
            "",
        ]
        out[issue] = "\n".join(lines)
    return out
