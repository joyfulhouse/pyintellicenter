"""Command line: ``python -m pyintellicenter.capture``."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from ._probes import ISSUES, describe_probe, select_probes
from ._record import (
    TRANSCRIPT_NAME,
    CaptureOptions,
    CaptureSetupError,
    default_out_dir,
    run_capture,
    write_checklists,
)
from ._replay import ReplayServer
from ._summary import RECONNECT_NOTE, format_reconnect_change, summarize_transcript
from ._transcript import TranscriptError, find_unredacted, load_transcript

if TYPE_CHECKING:
    from collections.abc import Sequence

_ISSUE_LIST = ", ".join(f"#{n}" for n in sorted(ISSUES))


def _port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("must be between 1 and 65535")
    return port


def _listen_port(value: str) -> int:
    return 0 if value == "0" else _port(value)  # 0: any free port


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pyintellicenter.capture",
        description=(
            "Record a redacted, read-only transcript of local IntelliCenter protocol "
            "traffic for bug reports, then replay or check it offline. The tool never "
            "sends SetParamList, SetCommand or any other write."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_selection(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--issue",
            type=int,
            action="append",
            metavar="N",
            help=f"Only probes for this issue (repeatable). Known: {_ISSUE_LIST}. Default: all.",
        )
        p.add_argument(
            "--experimental",
            action="store_true",
            help="Also send reads whose argument shape is unverified "
            "(GetRemotes, GetStatusMessageFlags, ReadHistoryMessage)",
        )

    probes = sub.add_parser("probes", help="Print the exact requests a capture would send")
    add_selection(probes)

    record = sub.add_parser("record", help="Connect to a panel and record a capture")
    target = record.add_argument_group("panel")
    target.add_argument("--host", help="Panel IP address or hostname")
    target.add_argument("--discover", action="store_true", help="Find the panel with mDNS")
    target.add_argument("--port", type=_port, help="Default 6681 (tcp) or 6680 (websocket)")
    target.add_argument("--transport", choices=("tcp", "websocket"), default="tcp")
    add_selection(record)
    record.add_argument(
        "--duration",
        type=float,
        default=120.0,
        help="Seconds to keep recording notifications after the reads (default 120)",
    )
    record.add_argument("--out", type=Path, help="Output directory (default: timestamped)")
    record.add_argument("--history-start", help="ReadHistoryMessage timeStart, sent verbatim")
    record.add_argument("--history-end", help="ReadHistoryMessage timeEnd, sent verbatim")
    record.add_argument(
        "--no-reconnect",
        action="store_true",
        help="Stop at the first disconnect instead of reconnecting and re-reading",
    )
    record.add_argument(
        "--pseudonymize-names",
        action="store_true",
        help="Replace equipment names (SNAME) with <name-N>",
    )
    record.add_argument("--request-timeout", type=float, default=15.0)

    replay = sub.add_parser("replay", help="Summarise a transcript and check its redaction")
    replay.add_argument("transcript", type=Path)

    serve = sub.add_parser("serve", help="Serve a transcript as an offline fake panel")
    serve.add_argument("transcript", type=Path)
    serve.add_argument("--port", type=_listen_port, default=6681)
    serve.add_argument("--bind", default="127.0.0.1", help="Default 127.0.0.1 (this machine only)")

    checklist = sub.add_parser("checklist", help="(Re)write the per-issue checklists")
    checklist.add_argument("transcript", type=Path)
    checklist.add_argument("--out", type=Path, help="Directory (default: the transcript's)")
    return parser


def _cmd_probes(args: argparse.Namespace) -> int:
    probes = select_probes(args.issue, experimental=args.experimental)
    print(json.dumps([describe_probe(p) for p in probes], indent=2))
    return 0


def _cmd_record(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.host is None and not args.discover:
        parser.error("record needs --host or --discover")
    if (args.history_start is None) != (args.history_end is None):
        parser.error("--history-start and --history-end must be given together")
    out_dir = args.out or default_out_dir()
    options = CaptureOptions(
        host=args.host,
        port=args.port,
        transport=args.transport,
        issues=tuple(args.issue) if args.issue else None,
        duration=args.duration,
        out_dir=out_dir,
        experimental=args.experimental,
        history_start=args.history_start,
        history_end=args.history_end,
        reconnect=not args.no_reconnect,
        request_timeout=args.request_timeout,
        discover=args.discover,
        pseudonymize_names=args.pseudonymize_names,
    )
    print(
        f"Recording read-only capture to {out_dir} for {args.duration:g} s after the reads "
        "(Ctrl+C stops early).",
        file=sys.stderr,
    )
    try:
        result = asyncio.run(run_capture(options))
    except CaptureSetupError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    except FileExistsError as err:
        print(f"error: {err}; choose a new --out directory", file=sys.stderr)
        return 2
    except OSError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        path = out_dir / TRANSCRIPT_NAME
        if path.exists():
            write_checklists(path, out_dir)
        print(f"Interrupted; partial transcript kept in {out_dir}", file=sys.stderr)
        return 130
    print(f"Transcript: {result.transcript_path}")
    for checklist in result.checklist_paths:
        print(f"Checklist:  {checklist}")
    if not result.connected:
        print("warning: could not connect to the panel; see the transcript", file=sys.stderr)
        return 1
    print(f"Next: python -m pyintellicenter.capture replay {result.transcript_path}")
    return 0


def _cmd_replay(args: argparse.Namespace) -> int:
    transcript = load_transcript(args.transcript)
    summary = summarize_transcript(transcript)
    header = transcript.header
    print(f"Transcript {args.transcript} (sha256 {transcript.sha256})")
    print(
        f"Library {header.get('library_version')}, transport {header.get('transport')}, "
        f"issues {header.get('issues')}, read_only={header.get('read_only')}"
    )
    print("Probes:")
    for probe_id, info in summary["probes"].items():
        detail = {k: v for k, v in info.items() if k != "command"}
        print(f"  {probe_id}: {json.dumps(detail, sort_keys=True)}")
    print("Notifications (object: keys):")
    for objnam, keys in sorted(summary["notifications"].items()):
        print(f"  {objnam}: {', '.join(sorted(keys))}")
    print("Events:")
    for event in summary["events"]:
        print(f"  t={event['t']}: {event['event']} {json.dumps(event['detail'], sort_keys=True)}")
    if summary["reconnect_changes"]:
        print(f"Changes across reconnects. {RECONNECT_NOTE}")
        for change in summary["reconnect_changes"]:
            for line in format_reconnect_change(change):
                print(f"  {line}")
    findings = find_unredacted(transcript)
    if findings:
        print(f"Redaction check: {len(findings)} possible leak(s), do not share yet:")
        for finding in findings:
            print(f"  {finding}")
        return 1
    print("Redaction check: clean")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    transcript = load_transcript(args.transcript)

    async def serve() -> None:
        server = ReplayServer(transcript, host=args.bind, port=args.port)
        await server.start()
        print(f"Replaying {args.transcript} on {server.host}:{server.port} (Ctrl+C to stop)")
        await server.serve_forever()

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve())
    return 0


def _cmd_checklist(args: argparse.Namespace) -> int:
    out_dir = args.out or args.transcript.parent
    for path in write_checklists(args.transcript, out_dir):
        print(path)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return its exit status."""
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "probes":
            return _cmd_probes(args)
        if args.command == "record":
            return _cmd_record(args, parser)
        if args.command == "replay":
            return _cmd_replay(args)
        if args.command == "serve":
            return _cmd_serve(args)
        return _cmd_checklist(args)
    except (TranscriptError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
