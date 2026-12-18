"""Read-only capture and replay of local IntelliCenter protocol traffic.

Run ``python -m pyintellicenter.capture --help``. The tool sends only
allowlisted reads (see :func:`check_read_only`), redacts credentials and
personal data before anything is written, and emits a per-issue checklist.
See ``docs/CAPTURE.md``.
"""

from ._checklist import render_checklists
from ._guard import READ_ONLY_QUERIES, ReadOnlyViolation, check_read_only
from ._probes import ISSUES, PROBES, IssueInfo, Probe, build_requests, describe_probe, select_probes
from ._record import CaptureOptions, CaptureResult, CaptureSetupError, run_capture
from ._redact import Redactor
from ._replay import ReplayServer
from ._summary import summarize_transcript
from ._transcript import Transcript, TranscriptError, find_unredacted, load_transcript

__all__ = [
    "ISSUES",
    "PROBES",
    "READ_ONLY_QUERIES",
    "CaptureOptions",
    "CaptureResult",
    "CaptureSetupError",
    "IssueInfo",
    "Probe",
    "ReadOnlyViolation",
    "Redactor",
    "ReplayServer",
    "Transcript",
    "TranscriptError",
    "build_requests",
    "check_read_only",
    "describe_probe",
    "find_unredacted",
    "load_transcript",
    "render_checklists",
    "run_capture",
    "select_probes",
    "summarize_transcript",
]
