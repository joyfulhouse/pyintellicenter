# Capturing panel evidence (read-only)

Several open issues need a sanitized capture from a real panel before the
library can support a feature: schedules (#99), Color Set/Swim (#100), stored
history (#101), alert preferences (#102), IntelliBlue (#103), group
configuration (#104), permissions and remotes (#105), firmware updates (#106),
FDR events (#107), and panel restarts (#132).

`python -m pyintellicenter.capture` records a redacted, timestamped transcript
of local protocol traffic and writes one checklist per issue. It ships with the
library, so you don't need a separate install.

## Safety

- **Read-only.** The tool has no write mode. Every request the tool sends
  passes an allowlist (`pyintellicenter.capture.check_read_only`) first:
  `GetParamList` and `RequestParamList` with only `condition`, `objnam` and
  `keys`; `GetQuery` for `GetConfiguration`, `GetHardwareDefinition`,
  `GetCircuitTypes`, `GetRemotes` and `GetStatusMessageFlags`; and
  `ReadHistoryMessage` with string `timeStart`/`timeEnd`. `SetParamList`,
  `SetCommand`, `CreateObject`, `DeleteObject`, `ClearParam`,
  `ReleaseParamList` and every unknown command are refused before anything is
  written to the socket. The only other request on the connection is the
  library's own keepalive, a read-only `GetParamList` of SYSTEM `MODE`.
- **Local only.** It talks to the panel on your LAN, on TCP 6681 by default
  or WebSocket 6680 with `--transport websocket`. It never uses the cloud.
- **Redacted before writing.** Passcodes (`PASSWRD`) become
  `<redacted:present>` or `<redacted:empty>`. The value is never written.
  Owner contact and location fields become `<redacted>`: `PROPNAME`,
  `ADDRESS`, `CITY`, `ZIP`, `EMAIL`, `PHONE`, `LOCX`, `LOCY` and `COUNTRY`
  everywhere, and `STATE` and `NAME` inside SYSTEM/SYSTIM objects. A
  chemistry `STATE` is kept. IPv4 and IPv6 addresses (including scoped
  link-local ones), MAC addresses with or without separators, and email
  addresses become stable pseudonyms such as `<ip-1>`, `<ip6-1>` or `<mac-1>`.
  The panel's address becomes `<host>`, matched as an address, with or without
  its `%scope`. A `--host` name is replaced only when it contains a dot (for
  example `panel.local`). A single-label name like `pool` is left alone, so
  equipment names aren't corrupted. The SYSTEM `SNAME` installation identifier
  becomes `<system-name>`. The `SNAME` of a PERMIT object (a panel user, which
  can be a person's name) becomes `<user-1>` and so on. Firmware `VER` strings
  are kept exactly as reported. Equipment names (for example "Spa Light") are kept unless you pass
  `--pseudonymize-names`.
- The system snapshot asks only for operational keys. It never requests the
  contact or location fields.

## Quick start

```bash
pip install "pyintellicenter>=0.5.0"

# See exactly what would be sent, without connecting:
python -m pyintellicenter.capture probes --issue 99

# Record (replace the address with your panel's, or use --discover):
python -m pyintellicenter.capture record --host 192.168.1.50 --issue 99 --duration 600

# Check the result offline, then attach it to the issue:
python -m pyintellicenter.capture replay intellicenter-capture-*/transcript.jsonl
```

`record` first sends the issue's reads. Then it records every notification
for `--duration` seconds (120 by default), counted from the end of the reads
(see the `passive_window` event). If the panel can't be reached at the start,
the tool keeps retrying for the whole window. Once connected, it sends every
selected read, the experimental ones included. If the connection drops, it records the
disconnect, keeps reconnecting, and records the outage length. After each
reconnect it re-sends every read except the experimental ones, so a panel
restart shows up as before/after snapshots. Experimental reads are sent again
only if the drop came before the first set of reads finished. Use `--no-reconnect` to stop at the first disconnect instead. Press
Ctrl+C to stop early: the partial transcript and checklists are kept.

## Per-issue commands

| Issue | Command (add `--host <panel-ip>` or `--discover`) | What it records |
|---|---|---|
| #99 | `record --issue 99 --duration 600` | Every SCHED field (TIME/TIMOUT, START/STOP, DAY, VACFLO, heater refs), HEATER objects, schedule notifications |
| #100 | `record --issue 100 --duration 600` | CIRCUIT and CIRCGRP objects with USE/SET/SYNC/SWIM/LIMIT, and their notifications while you use the app |
| #101 | `record --issue 101 --experimental --history-start '<value>' --history-end '<value>'` | One `ReadHistoryMessage`, with your strings sent verbatim, and the first response frame (see [Limits](#limits)) |
| #102 | `record --issue 102 --experimental` | Active STATUS (alert) objects and `GetStatusMessageFlags` |
| #103 | `record --issue 103 --duration 600` | CHEM objects (any SUBTYP, plus BODY/PUMP/TIME/OPSTATE), PUMP objects, modules, hardware definition |
| #104 | `record --issue 104 --duration 600` | Circuits, groups, CIRCGRP rows, `GetConfiguration`, `GetHardwareDefinition` |
| #105 | `record --issue 105 --experimental` | PERMIT records (passcode presence only, user names as `<user-N>`), REMOTE/REMBTN objects, `GetRemotes` |
| #106 | `record --issue 106 --duration 3600` | `_5451` VER/UPDATE/IN/PROGRESS/AUTO, module VERs, and notifications through any update and reboot |
| #107 | `record --issue 107 --duration 600` | `_FDR` EVENTSTATUS/EVENTID snapshot and notifications. Absent fields stay absent |
| #132 | `record --issue 132 --duration 1800` | SYSTEM, SYSTIM clock, panel/module and light state across a power cycle, with disconnect/reconnect timing |

Without `--issue`, every probe runs. `--issue` can be repeated.

`--experimental` adds reads that the Pentair app builds but whose arguments
have not been verified: `GetRemotes` and `GetStatusMessageFlags` with empty
arguments, and `ReadHistoryMessage`. A history read is only sent when you pass
both `--history-start` and `--history-end`. The tool never invents dates. It
sends exactly the strings you give and records them. An error reply from the
panel is still useful evidence, because it shows whether the panel recognises
the command locally.

Optional app actions are listed in each checklist, such as editing a schedule
or running Color Sync in the Pentair app while the capture listens. They are
entirely at your discretion. The capture tool itself never performs them.

## Output

```
intellicenter-capture-20261218T150000Z/
├── transcript.jsonl     # header line, then one record per line
├── CHECKLIST-99.md      # one per selected issue
└── ...
```

Each transcript record has `seq` (ordering), `t` (seconds since start, from a
monotonic clock), `utc`, and `type`. The types are:

- `request` and `response`: correlated by `request_seq`, labelled with the probe id.
- `error`: `kind` is `response` (with the panel's `code`), `timeout` or `connection`.
- `notification`: one `NotifyList` frame, redacted, in arrival order.
- `probe_skipped`: a probe that had nothing to send.
- `event`: `connected`, `passive_window`, `disconnected`, `reconnected` (with
  `outage_seconds`), `connect_failed`, `discovery` or `finished`.

The header records the library version, transport, selected issues and probe ids.

The checklist lists each probe's outcome. It also lists the facts the tool
can't know, such as firmware as the app shows it, hardware models, and what you
did in the app and when. Fill those in before posting.

## Offline tools

```bash
python -m pyintellicenter.capture replay transcript.jsonl     # summary + redaction check
python -m pyintellicenter.capture checklist transcript.jsonl  # regenerate checklists
python -m pyintellicenter.capture serve transcript.jsonl --port 6681  # fake panel
```

`replay` exits non-zero when it finds anything that looks like a credential,
a contact field, a panel user name, an IPv4 or IPv6 address, a MAC or an email address. It is a
safety net and can't recognise every personal value, for example a name typed
into an equipment label. Read the transcript yourself too.

If the connection dropped during the capture, `replay` and the checklists also
list the changes across each reconnect: values that differ, fields and objects
that are only in one of the two reads, and reads that could not be compared.
The last value seen before the drop, in a read or a notification, is compared
with the first read after it. A field that was asked for but is missing from an
answer counts as absent. `GetQuery` answers are not compared with other reads. A difference doesn't show what caused it. Clocks
always move, and anything can change while the connection is down. If a
notification arrived while a read was waiting for its answer and the two
disagree, both values are listed with "order unknown". Redacted
values such as passcodes look the same before and after, even if they changed.

The checklists can therefore repeat values from the transcript, and the
redaction check doesn't read them. Read them before posting. If you edit the
transcript, run `checklist` again. It overwrites the files, so do that before
filling them in.

`serve` listens on 127.0.0.1 unless you pass `--bind`. It answers reads that are
identical to recorded ones, sends the recorded notifications after the first
subscription, and refuses writes and unrecorded reads with a `400`. Use it to
repeat the capture's own requests offline. It isn't a full panel:
`ICModelController.start()` sends different requests, so it fails against it.

The same functions are importable: `run_capture`, `CaptureOptions`,
`load_transcript`, `summarize_transcript`, `find_unredacted`,
`render_checklists`, `ReplayServer`, `check_read_only` and `Redactor`.

## Limits

- Only the first frame that answers a request is recorded. If a panel splits a
  reply into several frames with the same `messageID`, the later ones are
  missing, so one recorded `ReadHistoryMessage` frame doesn't show that the
  reply had only one (#101).
- A capture is evidence for one panel, firmware and transport. It doesn't
  establish support on other panels.
- The tool observes. It can't tell whether a later physical change was caused
  by the app or by something else, so note what you did and when.
- Transcripts made with this tool are labelled with their provenance. The
  synthetic fixtures in this repository's tests are not panel evidence.
