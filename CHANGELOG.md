# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `replay` and the capture checklists list what changed across each reconnect,
  so a capture of a panel power cycle no longer has to be compared by hand
  (#132). They report differences only, not their cause.

## [0.5.1] - 2026-12-24

Removes the `orjson` dependency. The public API is unchanged and callers need no
changes. Not tested on a real panel.

### Security

- Replace `orjson` with Python's built-in `json`. Every `orjson` release that
  the library allowed has security advisories without a fix (#161). Decoded
  frames keep the same Python types, and malformed frames are still rejected.

### Changed

- Values in a request must now be plain JSON types (strings, numbers, booleans,
  `None`, dicts, lists and tuples). `orjson` also converted datetimes, UUIDs,
  dataclasses and plain enums, which now raise `TypeError`, as do `NaN` and
  infinity, which it sent as `null`. Dict keys that are numbers become strings
  and integers beyond 64 bits are sent, instead of raising. Nothing in this
  library sent such values.
- JSON is slower than with `orjson`: about 58 µs instead of 22 µs to read a
  10 KB frame, and 0.7 ms instead of 0.3 ms for a 130 KB one.

## [0.5.0] - 2026-12-23

First stable release of the capture tool and the read-only observations from
0.5.0b1 and 0.5.0b2, with the fixes below. Nothing was removed from the public
API of 0.4.0. No schedule, group, alert, firmware or light action was enabled.

Not tested on a real panel: the capture tool, the observation parsers and the
fixes below. Their tests use synthetic data only.

### Fixed

- Capture tool privacy fixes from the 0.5.0 release review. If you made a
  transcript with 0.5.0b1 or 0.5.0b2, run `replay` from this version on it
  before you share it.
  - The names of PERMIT objects (panel users) are written as `<user-N>`. They
    were kept as reported unless `--pseudonymize-names` was used.
  - IP addresses are now redacted when an IPv6 address is followed by a port
    without brackets (as in connection errors for an IPv6 `--host`) or joined
    to a word by a colon, and when an IPv4 address ends a sentence. Both the
    redaction and the `replay` check missed them.
- The capture tool records every notification of a burst. More than 100 at once
  were merged before they were written.
- A dotted number with leading zeros, such as `12.05.20.01`, no longer raises
  while a frame is being redacted. That dropped the frame or stopped the capture.
- `record` and `serve` reject an invalid `--port`, `record` before creating files.
  Malformed transcripts are reported with their line number, and `serve` keeps
  running after an oversized or malformed request.
- `HistoryObservation.response_codes` no longer shares mutable values with
  `frames`.

### Changed

- `docs/CAPTURE.md` now states that only the first reply frame is recorded
  (#101), that experimental reads are not repeated after a reconnect, and that
  `serve` answers only the requests in the transcript.

## [0.5.0b2] - 2026-12-18

### Changed

- `PermissionRecord`, `QueryObservation`, `HistoryObservation`,
  `ChemistryObservation`, `ScheduleInfo`, `EventState` and
  `FirmwareUpdateState` hold dicts, so they are now explicitly unhashable
  (`__hash__ = None`). `hash()` raises `TypeError: unhashable type` up front,
  and `isinstance(x, collections.abc.Hashable)` is False. Before, `hash()`
  failed inside the generated hash with `unhashable type: 'dict'`. Equality
  is unchanged.
- `publish.yml` now refuses a release whose tag is not exactly
  `v<project.version>`, or whose `__version__` differs
  (`scripts/check_release_version.py`).
- The capture email-regex linearity test compares growth ratios instead of
  using a wall-clock bound.

## [0.5.0b1] - 2026-12-18

### Added

- `python -m pyintellicenter.capture`, a read-only capture and replay tool for
  sanitized panel evidence (#99, #100, #101, #102, #103, #104, #105, #106,
  #107, #132):
  - `record` writes a redacted, timestamped JSON Lines transcript. It covers
    discovery, the per-issue reads, the notifications during a passive window,
    and disconnect/reconnect timing with a full re-read after each reconnect.
    It also writes one `CHECKLIST-<issue>.md` per issue.
  - `probes` prints the exact requests without connecting.
  - `replay` summarises a transcript and checks its redaction.
  - `serve` replays a transcript as an offline fake panel bound to 127.0.0.1.
  - Every request the tool sends passes a read-only allowlist (`check_read_only`). The tool
    has no write mode. Reads whose arguments are unverified (`GetRemotes`,
    `GetStatusMessageFlags`, `ReadHistoryMessage`) need `--experimental`.
    History times are only the caller's verbatim strings.
  - See `docs/CAPTURE.md`.
- Typed read-only observation parsers in `pyintellicenter.observations`. They
  perform no network I/O and add no writers, and unknown values stay raw:
  - `observe_permission` / `PermissionRecord` for PERMIT objects. The passcode
    is never stored; only `passcode_present` is exposed, and no admin or
    authorization booleans are derived (#105).
  - `observe_remotes_response` and `observe_status_message_flags_response`
    produce raw-preserving `QueryObservation` envelopes. `supported` is a
    tri-state that is never False (#105, #102).
  - `observe_history_frames` / `HistoryObservation` correlates
    `ReadHistoryMessage` frames by messageID. `complete` is always None, and
    no sample schema is defined (#101).
  - `observe_chemistry` / `ChemistryObservation` and
    `ICModelController.list_chemistry_observations()` flag unrecognized CHEM
    subtypes without identifying them as IntelliBlue. OPSTATE stays raw (#103).
  - `ScheduleInfo`, `observe_schedule`,
    `ICModelController.get_schedule_info()` and `list_schedule_info()` parse
    days and strict `HH,MM,SS` times, recognize START/STOP modes while keeping
    them raw, and keep STATUS and ACT distinct. Schedule writes remain absent
    (#99).

### Fixed

- Capture tool follow-ups from review (#143): IPv4-mapped IPv6 addresses
  (`::ffff:a.b.c.d`) are now fully pseudonymised, email matching is linear
  on long strings, and a connection drop during the initial reads re-runs
  every selected probe, experimental ones included, on reconnect.

### Changed

- Add a regression test pinning every mixed Color Sync prestate, including
  individually driven GLOW children with the parent off, as a pre-dispatch
  rejection (#132). No behaviour change.
- Document that firmware install contracts compare raw `VER` strings without
  IC-field parsing, with a regression test (#106). Index the access, firmware,
  light-group action and field-receipt docs, link the merged protocol
  reference from the history doc (#101) and describe the parsed Sync firmware
  gate (#100).

## [0.4.0] - 2026-12-14

### Added

- `ICModelController.reconcile_now()` runs one telemetry batch on demand;
  `telemetry_reconciliation_running` reports periodic worker state (#131).

### Changed

- Document the app protocol and distinguish observed GLOW repair from
  unverified Sync outcomes. Schedule writes still require validated panel
  readback (#108, #132, #99).
- Pin the release actions and build frontend, scope permissions per job
  and explicitly enable TestPyPI and PyPI attestations (#130).

## [0.3.4] - 2026-12-06

### Fixed

- Color Sync was never available on real firmware 1.064 panels. Both firmware
  gates (the cached capability check and the fresh preflight) compared the
  raw SYSTEM `VER` (`IC: 1.064 , ICWEB:2021-10-19 1.007`) to `1.064`. They now
  compare the parsed IC version. Only a leading `IC:` field or an exact bare
  version is accepted, so `IC: 1.0640`, `ICWEB:... 1.064` and surrounding
  text still fail closed. Every other Sync gate and the phase-aware errors
  are unchanged (#134).

### Documentation

- Correct `docs/LIGHT_COLOR_STATE.md` with owner-authorized device results
  (#132):
  - GLOW `USE` is reported 0.4–1.1 s after `ACT`, not after the physical
    change, which takes about 16 s. Power off before about 15 s desyncs the
    fixture. Wait at least 30 s.
  - An `ACT` equal to the current `USE` is ignored. A different `ACT`
    repairs a desync.
  - The earlier "about 57 s" reading is withdrawn.
  - Sync is refused on real hardware because of the `VER` gate (#134).

## [0.3.3] - 2026-12-06

### Changed

- Promote 0.3.3b1 to stable without code changes after the IntelliCenter
  3.13.0b1 production soak. Firmware 1.064, local TCP, HA 2026.12.0, about
  9.5 hours from 2026-12-06 06:33 UTC. The integration reloaded cleanly
  across five HA restarts with zero failed requests. No panel outage
  occurred during the soak, so the `last_outage` reconnect path was covered
  by unit tests only, not exercised on hardware.

## [0.3.3b1] - 2026-12-06

### Added

- `ICConnectionHandler.last_outage` / `ICOutage`: the most recent completed
  transport outage (UTC disconnect/reconnect times, monotonic duration, failed
  attempts), set before `on_reconnected` fires. Firmware 1.064 exposes no
  boot/uptime signal, so an outage cannot be classified as a panel restart
  versus a network interruption; consumers should treat any outage as a
  possible restart (#132).

### Documentation

- `docs/LIGHT_COLOR_STATE.md`: `USE` is the last commanded effect, not a
  measurement; restart detectability; what a successful Color Sync guarantees
  for children with different `USE`; why the children-ON/parent-OFF prestate
  stays rejected, plus the turn-off-first recovery procedure; and the
  authorization-gated device runs that would close the open questions (#132).
  Every Sync gate and phase-aware error semantic is unchanged.

## [0.3.2] - 2026-10-26

### Added

- Offline typed read-only FDR/FDP event observations preserve raw status/ID and
  unknown, stale and unavailable states. Automatic subscriptions and HA delivery
  remain gated on local device evidence; no inactive value is assumed (#107).
- Read-only `ICModelController.field_receipt()` metadata for per-field local
  receipt age and connection generation. Reconnect omissions, unchanged values,
  and removed/recreated objects remain distinct from cached model state; receipt
  does not establish panel freshness or command completion (intellicenter #187).

### Fixed

- Bound telemetry staleness from firmware shared-snapshot alias notification
  suppression using independent authoritative reads through normal model ingress
  ([intellicenter #212 RCA](https://github.com/joyfulhouse/intellicenter/issues/212#issuecomment-6422806614)).
  Preserve newer observations and reject obsolete connection/object readbacks.
  ICHLOR salt reconciliation is defensive (cause **UNVERIFIED**); SOLAR inclusion
  is inferred. Unit tests are not physical firmware validation.
- Reject malformed and duplicate-ID snapshots in the offline group evidence
  harness instead of silently skipping or merging supplied objects (#104).

### Changed

- Enable default-on telemetry reconciliation in `ICModelController` every 60
  seconds. The keyword-only `telemetry_reconcile_interval` accepts finite 30-900
  second intervals or `None` to disable. One request per tick reads at most 50
  tracked SENSE SOURCE/PROBE, BODY TEMP/LSTTMP and ICHLOR SALT pairs, with fair
  rotation, capped backoff and awaited shutdown; see the
  [coverage and timing guarantees](docs/ARCHITECTURE.md#authoritative-telemetry-reconciliation).

### Documentation

- Specify the correlated device evidence still required for group create/edit,
  uncertain outcomes, reconciliation, deletion and equipment associations.
- Record alert-preference evidence gaps, targeted readback and preservation
  requirements, and metadata caching/offline policy; preference reads/writes
  remain unavailable pending device evidence (#102).

## [0.3.1] - 2026-10-23

### Security

- Omit rejected protocol/model payloads from diagnostic logs and malformed
  controller-response exceptions; mask password fields in model string
  representations while preserving raw read values (#105).

### Documentation

- Record local permission, cloud-account, and physical-remote evidence boundaries,
  unverified firmware/transport support, and a read-only capture protocol (#105).

## [0.3.0] - 2026-10-22

### Changed

- Promote 0.3.0b1 to stable without protocol or behavior changes after the
  IntelliCenter 3.12.0b2 production soak on Home Assistant Yellow / HA 2026.10.2.
  Retained entity history covers 2026-10-20 18:45 UTC through
  2026-10-22 17:21 UTC, including two scheduled pool circulation cycles and
  an intervening HA restart. Current request counters cover only the later
  process lifetime; they are not cumulative soak counters.
- Firmware installation, group commissioning, calibration without hardware
  evidence, and broader light actions remain disabled. This read-only soak
  does not validate forced reconnects, service-mode writes, heater actuation,
  calibration, firmware installation, or commissioning.


## [0.3.0b1] - 2026-10-20

### Added

- Typed firmware observations and a bounded watcher, with request/reconnect/version
  verification scaffolding (#106). Installation remains disabled pending validated
  device support contracts; no decline/cancel action is exposed.
- Read-only typed group create/edit planning, topology diagnostics, static-client
  edit-request previews, and an offline readback evidence harness (#104).
  Commissioning remains unavailable pending verified panel write semantics;
  `apply_group_edit()` fails before I/O. See `docs/GROUP_CONFIGURATION.md` for
  rename semantics, supported planning scope, and remaining device gates.
- Per-action light-group capability decisions with stable reason codes and an
  offline capture validator reusing the existing Color Sync safety checks (#100).
  Set/Swim and broader firmware/topology support remain gated on device evidence;
  Sync retains its existing lifecycle and post-terminal observation window.

## [0.2.3] - 2026-10-15

### Fixed

- **Notification overflow no longer reorders attribute updates** (#90, #93):
  when the bounded notification queue was full, the overflow path merged the
  evicted oldest frame into the *incoming* frame and appended the result at the
  tail, so attributes retained from the oldest frame were delivered *after*
  newer queued values and the final callback/model state could regress (for
  example `TEMP=80` replaying over `TEMP=82`). The evicted frame is now folded
  into its immediate retained successor at the queue head, using the existing
  per-object coalescing so the successor's attributes win, and the incoming
  frame is appended unchanged; head/tail identity, the shutdown sentinel, and
  `queue.join()` accounting are preserved, and the capacity-one path still folds
  into the incoming frame as before.
- **Dynamic monitor subscriptions are retried after a transient failure**
  (#91, #95): equipment added while the connection was live was added to the
  model on its first `NotifyList`, but if the follow-up `RequestParamList`
  timed out or returned a malformed reply the subscription intent was silently
  dropped and its tracked attributes never arrived until the next reconnect.
  `ICModelController` now keeps a set of pending object names drained by at
  most one worker task with exponential backoff (1 s doubling to a 60 s cap;
  attempt count uncapped). Transient failures (a timeout or a malformed reply)
  are retried and logged at WARNING on the first miss of an outage and DEBUG
  thereafter, without a traceback. Panel rejections (`ICCommandError`) are
  logged at WARNING and dropped; connection errors end the worker and let the
  reconnect's `start()` rebuild every subscription; an unexpected exception of
  any other class is also retried, logged at ERROR with its traceback on its
  first occurrence and DEBUG thereafter.
  `start()`/`stop()` gate the worker so a notification landing during teardown
  can neither spawn a worker nor be lost.
- **Request waits are bounded so queued commands cannot postpone dead-link
  detection** (#92, #94): `request_timeout` covered only the response stage,
  so on a half-open link commands queued behind the request lock (and
  WebSocket writes stuck inside `send()`) could delay a keepalive's timer
  indefinitely. `ICConnection.send_request` gains a keyword-only
  `total_timeout` covering lock acquisition, transport write, and response,
  defaulting to the new `ICConnection(request_total_timeout=60.0)` setting
  (`None` disables it); the response stage receives the remaining budget, and a
  request whose budget is already exhausted when the lock is granted fails
  before anything is written. Keepalive probes use `KEEPALIVE_TIMEOUT` as their
  total deadline, and any correlated response resets the consecutive-miss count
  so a slow-but-healthy panel under serial load is not declared dead.
  `ICTimeoutError` gains a backward-compatible `delivery_uncertain` attribute
  (`False` when the request never reached the transport, `True` once a write or
  send began); a cancelled or timed-out WebSocket `send()` retires that
  transport and fires the normal disconnect path exactly once. Timeout errors
  now name the budget that expired and are logged at ERROR exactly once per
  request, with transport-level timeout logs at DEBUG.

## [0.2.2] - 2026-08-23

### Fixed

- **`ICConnectionHandler.connected` now reflects the live transport during a
  (re)connect's in-`start()` backfill dispatch** (#89): the handler sets its
  own `_is_connected` flag only *after* `controller.start()` returns, but a
  (re)connect's initial object snapshot - reconcile removals plus the attribute
  backfill - is dispatched from *within* `start()`, after the socket is up but
  before that flag is set. `connected` read `False` during that fan-out, so a
  consumer gating availability on it (e.g. the Home Assistant coordinator)
  rendered every entity momentarily unavailable on each reconnect - a spurious
  `unavailable` `state_changed` for any entity whose tracked attributes changed
  during the outage. `connected` now returns
  `not stopped and (self._is_connected or self._controller.connected)`, so it
  observes the transport (already `True` throughout that dispatch) while the
  `not stopped` guard keeps `stop()` synchronous (immediately `False`, even
  though the socket teardown it schedules runs in a background task) and a
  genuine outage leaves both terms `False`. This is the change that lets the
  integration safely gate entity availability on the handler again (#86 fixed
  the callback-ordering half; this fixes the in-`start()` dispatch half).

## [0.2.1] - 2026-08-23

### Fixed

- **`ICConnectionHandler.connected` is now True inside `on_started`/`on_reconnected`**
  (#86): the handler previously set its availability flag *after* invoking the
  announcement callbacks, so a consumer reading `connected` from within those
  callbacks (e.g. a Home Assistant availability fan-out) observed a stale
  `False` during the very callback announcing the connection. The flag is now
  set before the callbacks fire, matching the disconnect side's ordering, while
  preserving the first-time-vs-reconnect decision.

## [0.2.0] - 2026-08-22

This release integrates the adversarial-review fix wave covering issues
#53–#65 (PRs #69–#74), the model ingest follow-up (#78) and the integration
pass (#68).

### Added

- **Per-object subscription API** (#66):
  `ICModelController.subscribe(objnam, callback)` registers any number of
  per-object (or, with `objnam=None`, all-object) update listeners and
  returns an unsubscribe callable (Home Assistant remover idiom).
  Subscribers are dispatched from the same place as the legacy updated
  callback (which is unchanged, and still claimed by
  `ICConnectionHandler`), share its `(controller, changes)` signature and
  `{objnam: None}` removal contract, and are individually exception-guarded
  so one raising never affects other subscribers, the legacy callback, or
  update processing. Removal is identity-based (a remover deletes exactly
  its own registration, never a distinct-but-equal callable's), all
  applicable listener lists are snapshotted before any callback runs (so
  (un)subscribing during dispatch only affects future dispatches), and
  payloads are shared between the legacy callback and all subscribers and
  must be treated as read-only.
  `ICConnectionHandler.subscribe()` forwards to the managed controller so
  consumers holding only the handler can subscribe directly.
- `notification_batching: bool = True` keyword on `ICBaseController` /
  `ICModelController`, forwarded to the underlying `ICConnection` (when its
  constructor accepts it) so consumers can opt back into per-frame
  NotifyList delivery with `notification_batching=False`.
- **Notification burst batching and overflow coalescing** (#67):
  `ICConnection` (and both transports) gain `notification_batching`
  (default `True`). The notification consumer now drains messages already
  queued behind the one it just received (bounded at 25 per invocation) and
  delivers the burst as one merged synthetic NotifyList — `objectList`
  entries are coalesced per `objnam` with params folded in arrival order
  (newest value wins per attribute), so the model reaches the same final
  state and the changed-attributes callback payload keeps every attribute
  the burst touched, with one callback per burst instead of
  one per message; a lone message is still dispatched immediately and
  as-is. Set `notification_batching=False` for strict per-message delivery.
  On queue overflow, the oldest frame's `objectList` is now coalesced by
  `objnam` into the incoming frame (newest attribute values win) instead of
  being dropped wholesale, so attribute deltas from overflowed partial
  frames are no longer silently lost; the rate-limited overflow warning and
  `task_done` accounting are unchanged.
- **Ghost-equipment fix, end-to-end** (#56, #68): `PoolModel` gains
  `remove_object(objnam)` and `reconcile(obj_list)` (which prunes objects
  absent from an authoritative snapshot and returns the removed objnams), and
  `ICModelController.start()` now reconciles the model against the
  authoritative connect snapshot *before* building subscription queries.
  Equipment deleted at the panel is pruned from the model (and from
  re-subscription queries) on every connect and reconnect, removals are
  logged at INFO, and each removed objnam is reported to the updated callback
  as a `{objnam: None}` entry so consumers (e.g. Home Assistant) can remove
  the corresponding entities. Previously deleted equipment lived in the model
  — and kept being re-subscribed — until process restart.
- `ICConnectionHandler.astop()` (#61): async stop that waits for the full
  controller teardown, for consumers that must not proceed until the
  connection is completely closed (e.g. Home Assistant's
  `async_unload_entry`). `stop()` remains the synchronous best-effort form:
  it now runs the teardown in a *tracked* background task (previously the
  fire-and-forget task could be garbage-collected before running) and the
  handler can be started again after a stop. The teardown is shielded from
  caller cancellation: cancelling an `astop()` caller propagates
  `CancelledError` while the teardown keeps running, its task reference is
  retained, and a later `start()`/`astop()` awaits the teardown's *actual*
  completion - a teardown cancelled mid-flight is re-run rather than treated
  as finished, so a restart can never reconnect over a half-closed
  connection (#68).
- `ICConnectionHandler.connected` (#61): debounced handler-level availability
  property (`True` after a successful connect/reconnect, `False` on
  disconnect or stop).
- Partial-snapshot visibility (#68, #78): `PoolModel.add_objects()` now
  returns the ingested objnams and logs one WARNING when a snapshot contains
  malformed entries (expected skips - a missing or untracked `OBJTYP`, such
  as the firmware 3.008+ `_FDR` artifacts - stay DEBUG-only), and
  `ICModelController.start()` reports the ingested/snapshot counts in its
  INFO startup line, so a partially-loaded model is visible without noisy or
  duplicated warnings.
- `PoolModel.__contains__` (#56): `"OBJNAM" in model` now works (it
  previously iterated `PoolObject` values and always returned `False`).
- Discovery: `find_unit_by_name()` and `find_unit_by_host()` accept a
  `zeroconf=` parameter to reuse a shared instance (#54).

### Changed

- The model updated callback now receives
  `Mapping[str, dict[str, Any] | None]`: a value of `None` marks an object
  removed during reconnect reconciliation. Attribute-change payloads are
  unchanged at runtime.
- `PoolObject.properties` and `PoolModel.objects` return read-only views
  (#56); mutations must go through the model APIs so change tracking stays
  coherent. `PoolObject.__init__` no longer mutates or aliases the caller's
  params dict, so one `objectList` can safely feed multiple models.
- Hot-path performance (#60): cursor-based TCP framing (no O(n²) rescans),
  WebSocket text frames decoded without an extra copy, notification-observer
  snapshot only taken when observers exist, and queue-overflow drops logged
  as periodic summaries instead of per-message spam.

### Fixed

- **Discovery closed a caller-provided Zeroconf instance** (#53): one
  discovery call could kill mDNS for the whole host process (e.g. all of Home
  Assistant). Discovery now only ever closes an `AsyncZeroconf` it created
  itself; borrowed instances are never wrapped or closed.
- **Discovery rewritten on `AsyncServiceBrowser`** (#54): the previous
  threaded `ServiceBrowser` bridged callbacks cross-thread into asyncio,
  racing the event loop and able to silently kill the dispatch thread.
  Handlers now run in the event loop; candidates resolve concurrently with
  bounded concurrency and a real deadline, add/update events are deduplicated,
  IPv6 scope ids are preserved, and teardown never blocks the loop.
- **`PoolObject.update()` falsely reported `OBJTYP`/`SUBTYP` changes on every
  snapshot replay** (#55): the dedup check read `_properties`, but those keys
  live in dedicated slots, so every reconnect fired the update callback for
  the entire model with spurious changes. Identical replays now produce an
  empty change set; real transitions (including clearing `SUBTYP`) are
  reported exactly once.
- **Queued `send_request` could dereference a torn-down connection** (#57): a
  disconnect between the connected-check and the send raised `AttributeError`
  (not an `ICError`) and could send a stale request on a new connection
  generation. The protocol is captured and re-validated under the request
  lock; torn-down or replaced generations raise `ICConnectionError`.
- **Valid non-object JSON killed the reader** (#58): a frame like `123` or
  `[]` aborted the TCP connection or silently zombied the WebSocket reader.
  Non-dict frames are now logged and skipped on both transports, and an
  unexpected WebSocket reader error runs the disconnect path.
- **WebSocket shutdown and callback gaps** (#59): in-flight requests now fail
  fast on deliberate close instead of waiting out the 30s timeout;
  `ICConnection.disconnect()` awaits the transport's `aclose()` (reader,
  notification consumer, and close handshake are all awaited); a cancellation
  arriving during a suspended async callback no longer raises
  `AttributeError`; async-callable notification callbacks are properly
  awaited; the reserved `messageID` kwarg is rejected with `ValueError`.
- **Handler restart and stop races** (#61): `ICBaseController.stop()`
  detaches the connection reference before awaiting disconnect so a
  concurrent `start()` cannot be disowned; `ICConnectionHandler.start()`
  serializes with an in-flight teardown and resets the stopped flag, making
  stop-then-start restarts (including later reconnection) work; and
  `ICModelController.stop()` cancels and awaits its background monitor tasks.
- **One unexpected exception permanently killed reconnection** (#62): user
  callbacks (`on_started`, `on_reconnected`, `on_disconnected`,
  `on_retrying`, the update callback) are now exception-guarded; the
  reconnect loop retries on *any* non-cancellation error; `start()` shares
  one shielded first attempt across concurrent callers and never reports
  success for a cancelled attempt; `ICBaseController.start()` /
  `ICModelController.start()` are transactional (a partial init closes the
  socket and cancels tasks before the error propagates); and the backoff no
  longer degenerates (`int(1 * 1.5) == 1` forever; a delay of 0 hot-looped).
- **Coalesced writes could strand peer futures** (#63): an unexpected flush
  exception now reaches every detached waiter instead of leaving their
  futures pending forever; `start()` monitoring batches are capped *before*
  appending so no batch exceeds `MAX_ATTRIBUTES_PER_QUERY`; and new-object
  monitoring builds queries only for the added objnams instead of walking the
  whole model.
- **Color Sync cancellation and ack metadata** (#64): a cancellation
  delivered to the Sync lifecycle while a cancelled child task was still
  unwinding was swallowed (breaking `asyncio.timeout` conversion); it now
  propagates. When a 200 acknowledgement and a failing `NotifyList` arrive in
  the same read segment, the raised `ICLightGroupError` now records
  `response_received`/`acknowledged` correctly. Dead stores removed.
- **Docs described APIs that do not exist** (#65): documentation now matches
  the shipped API surface, exports are aligned, and `send_request` documents
  `ICTimeoutError` and the reserved-kwarg `ValueError`.
- `PoolModel.add_objects()` skips malformed entries (missing or invalid
  `objnam`/`params`) instead of letting one bad entry abort the rest (#56).

### Documentation

- `ICConnectionHandler.astop()` and the `connected` property are documented
  in the README, `docs/API.md` and `docs/USAGE.md`; async shutdown examples
  use `await handler.astop()` where full teardown matters, with
  `handler.stop()` kept as the sync best-effort form (#68).
- The reconcile/removal-callback contract (`{objnam: None}`) is documented in
  the README, `docs/API.md` and `docs/USAGE.md` (#68).

## [0.1.22] - 2026-07-15

### Added

- Add dedicated TCP and WebSocket Color Sync for evidence-supported light-group
  parents. Completion requires sender-side `SYNC` onset and terminal edges on
  the sending connection, a full post-terminal observation interval, and an
  authoritative final read. `ICLightGroupError` exposes phase-aware delivery and
  completion certainty.

### Changed

- Restrict the state-changing Color Sync envelope to the exact raw firmware token
  `1.064`, exactly two distinct resolved `GLOW` children, and a uniform all-off
  or all-on prestate. The action never retries or sends a recovery command;
  later case-insensitive `SetParamList` writers through the same controller fail
  immediately while the lifecycle owns mutation isolation. Every projected
  circuit, membership-row, group-flag, and system invariant is monitored through
  a mandatory 60-second post-terminal interval and final same-connection read.
- Color Set, Color Swim, and light-group member-position writes remain
  intentionally unimplemented because captures did not establish safe contracts.

### Fixed

- Model real light groups as their controllable parent `CIRCUIT` objects and
  `CIRCGRP` objects as ordered membership rows. `get_circuit_groups()` now
  returns group parents; `get_circuit_group_members()` exposes rows, and direct
  standalone-row resolution remains only as a legacy compatibility path.

## [0.1.21] - 2026-07-12

### Fixed

- **Cover position and enabled state were conflated on the same attribute.**
  `_CoverMixin.set_cover_state()`/`is_cover_on()` read and wrote `STATUS`,
  documented as the cover's on/off state. Captured traffic from the panel's
  own web UI shows `STATUS` is actually the "Cover Enabled" flag in
  Settings > Covers - toggling it sends a `SETPARAMLIST` writing `STATUS`
  and never touches position. The real position attribute is `POSIT`, which
  pyintellicenter didn't track at all. `set_cover_state()`/`is_cover_on()`
  now drive `POSIT`; the new `is_cover_enabled()` reads `STATUS` for the
  enabled flag. Added `POSIT_ATTR` to `EXTINSTR_ATTRIBUTES` and the public
  API. Consumers previously calling `set_cover_state()` expecting to
  open/close a cover were actually toggling whether the panel considers the
  cover enabled at all.

## [0.1.20] - 2026-06-10

### Fixed

- **Dead-link detection: silent connection freezes now trigger the disconnect
  path and reconnection.** Three connection-layer gaps could leave a controller
  "connected" with frozen state indefinitely (field evidence: 22 hours of
  stale-but-available Home Assistant entities until a manual restart):
  - `ICWebSocketTransport._reader_loop` only caught `OSError`/`ConnectionError`,
    but the websockets library raises `ConnectionClosed` — a
    `WebSocketException`, *not* an `OSError` — on abnormal closes, so the
    reader task died without running the disconnect path. A clean server-side
    close ends the iteration with no exception at all and likewise never ran
    the disconnect path. Both now invoke `_handle_disconnect` (exactly once;
    cancellation by a deliberate `close()`/`aclose()` still does not).
  - `ICConnection._keepalive_loop` caught `TimeoutError`, but `send_request`
    raises `ICTimeoutError`, which is an `ICError`, not a `TimeoutError` — so a
    keepalive timeout killed the keepalive task with an unretrieved exception
    ("Task exception was never retrieved" in consumer logs).
  - Even when the keepalive loop did catch a failure it only logged and
    exited — detection without recovery. A failed keepalive now tears down the
    dead connection and fires the disconnect callback (at most once per
    connection, even if the transport's own teardown races it) so
    `ICConnectionHandler`'s reconnect logic takes over. An `ICResponseError`
    to a keepalive proves the link is alive, so probing continues instead
    (previously it killed the keepalive task too).
  - `ICConnectionHandler._starter` — the reconnect retry loop itself — had the
    same class confusion: it caught `TimeoutError` but not `ICTimeoutError`,
    so a request-level timeout during a reconnect attempt ended reconnection
    permanently. It now retries.
  - WebSocket `send_request` now translates send failures on a dead socket
    (`ConnectionClosed` from `ws.send()`) into `ICConnectionError` instead of
    leaking websockets exceptions to callers.
  - `ICConnectionHandler._on_disconnect` no longer spawns a second concurrent
    reconnect loop when multiple disconnect paths fire for the same dead
    connection.
  - The TCP transport needed no reader-side change (asyncio guarantees
    `connection_lost`); it shares the fixed keepalive loop.

- **Connection lifecycle hardening** (companion fixes to the dead-link work
  above):
  - `ICBaseController.start()` now disconnects the connection it replaces
    (previously the old socket and its keepalive task leaked), and disconnect
    callbacks are identity-checked so a replaced connection's late death
    cannot masquerade as - or tear down - the live connection.
  - `ICConnectionHandler._starter` re-checks `_stopped` after its backoff
    sleeps so a reconnect racing `stop()` cannot open a connection nothing
    will ever close, and a starter only clears its *own* task reference.
  - The keepalive now declares the link dead after `KEEPALIVE_MAX_FAILURES`
    (3) *consecutive* missed responses - the documented design - instead of
    the first miss; a success (or an error response, which proves the link is
    alive) resets the count, while a connection error still tears down
    immediately.

## [0.1.19] - 2026-06-01

### Fixed

- **Typing: `ICModelController` no longer appears abstract to downstream
  type-checkers** (issue #35). The domain mixins reached their host-class members
  through a `TYPE_CHECKING`-only `typing.Protocol` whose empty-bodied members are
  *implicitly abstract*. Because that protocol preceded the concrete
  `ICBaseController` in `ICModelController`'s MRO, `mypy` in consumers resolved
  `system_info` / `send_cmd` / `_system_info` to the abstract protocol and rejected
  `ICModelController(...)` with `[abstract]` — even though the runtime class is
  fully concrete. The mixins now inherit a non-abstract `TYPE_CHECKING`-only stub
  base (`_MixinBase`) instead, so downstream projects can type-check fully against
  the library's public API and no longer need a `follow_imports = skip` boundary
  for `pyintellicenter.*`. Runtime behavior is unchanged (`_MixinBase` is plain
  `object` at runtime, so `ICModelController`'s MRO is identical). A regression
  test type-checks a consumer that instantiates `ICModelController`.

## [0.1.18] - 2026-06-01

### Added

- Promote the SYSTEM object's `SERVICE` attribute (operating mode: `AUTO` /
  `SERVICE` / `TIMEOUT`) to a named, exported constant `SERVICE_ATTR`, matching
  `MODE_ATTR` / `VACFLO_ATTR` / `VER_ATTR` (#36).

## [0.1.17] - 2026-06-01

### Added

- **Zero-restart dynamic object detection** (issue #42): when IntelliCenter pushes a
  `NotifyList` for a brand-new object (e.g. a freshly-installed 2nd IntelliChem) that is
  not yet in the model, `PoolModel.process_updates()` now adds it instead of silently
  dropping the update — provided the entry carries enough to construct it (`OBJTYP`, and a
  type tracked by the attribute map). Newly-added objects are surfaced through the normal
  `updates` dict so existing `on_updated` consumers react to them, and
  `ICModelController` re-requests attribute monitoring (`RequestParamList`) for them so
  IntelliCenter starts pushing their state — all without a reconnect or restart.
  `process_updates()` gains an optional `added_objnams` out-parameter (backward
  compatible) for callers that want to distinguish additions from updates. Malformed or
  partial `NotifyList` entries are handled defensively and never crash the hot path.
  Reported by @bhamiltoncx.

### Fixed

- Add the missing `SAMMOD` ("SAm") IntelliBrite light show to `LIGHT_EFFECTS`. When a
  light's `USE` attribute reported `SAMMOD`, it was absent from the effect map, so
  downstream consumers (e.g. the Home Assistant integration) resolved the effect to
  `None`. Verified `SAMMOD` as the IntelliCenter `USE` show code against multiple
  independent IntelliCenter implementations (intellicenter#47).

## [0.1.16] - 2026-05-31

### Added

- Read-only convenience helpers on `ICModelController` (via the domain mixins):
  - `get_saturation_index()` — surfaces the controller-computed Langelier Saturation Index (`SINDEX`).
  - `is_heater_ready()` — whether a heater reports `READY=ON`.
  - `get_sensor_probe_reading()` / `get_sensor_calibration()` — sensor `PROBE` / `CALIB` values.
  - `get_body_last_temperature()` — a body's last recorded temperature (`LSTTMP`).
  - `get_heater_for_body()` — resolves a body's assigned heater to its `PoolObject` (null-safe).
  - `is_schedule_enabled()`, `get_schedule_circuit()`, `get_schedule_start_time()`, `get_schedule_stop_time()`, `get_schedule_days()` — schedule read helpers.
- New attribute constants `SINDEX_ATTR`, `DAY_ATTR`, and `COOL_ATTR`, exported from the package.

### Changed

- `is_body_cooling()` now reuses `get_heater_for_body()` instead of duplicating the body→heater resolution.

## [0.1.15] - 2026-02-26

### Fixed

- **set_light_effect() 404 error regression** (re-fixes issue first fixed in v0.1.7):
  - `set_light_effect()` was sending `USE` attribute in `SETPARAMLIST`, which IntelliCenter rejects with a 404 error
  - Correctly uses `ACT` (action trigger) attribute to set light effects; `USE` is read-only state reflection
  - Regression was introduced in v0.1.8 (pump speed helpers commit) which accidentally removed the `ACT_ATTR` import
  - Added regression tests to prevent recurrence (fixes #30)

## [0.1.14] - 2026-01-23

### Fixed

- **body_supports_cooling() now checks ALL heaters** that support a body, not just the currently assigned one
  - Previously, climate entities weren't created when the heater was off or a different heater was selected
  - Now checks all heaters in the system to find any that support cooling for the body
  - Contributed by @scottshanafelt (PR #19)

## [0.1.13] - 2026-01-21

### Added

- **Active cooling detection** for heat pump systems:
  - `is_body_cooling(body_objnam)` - Check if a body is actively cooling
  - Checks heater's `COOL` attribute to determine if cooling mode is active
  - Enables Home Assistant integration to show `HVACAction.COOLING` state

## [0.1.12] - 2026-01-21

### Added

- **Cooling capability detection** for heat pump systems:
  - `body_supports_cooling(body_objnam)` - Check if a body's heater supports cooling (UltraTemp heat pumps)
  - Returns `True` for bodies with SUBTYP="ULTRA" heaters, `False` for gas/solar/generic heaters
  - Enables Home Assistant integration to conditionally create climate entities with dual setpoints

## [0.1.11] - 2026-01-21

### Added

- **Cooling setpoint support** for heat pump systems (UltraTemp, etc.):
  - `get_body_cooling_setpoint(body_objnam)` - Get the cooling setpoint (temperature to cool down to)
  - `set_cooling_setpoint(body_objnam, temperature)` - Set the cooling setpoint
  - `get_body_heating_setpoint(body_objnam)` - Explicit getter for heating setpoint (alias for `get_body_setpoint`)
  - `set_heating_setpoint(body_objnam, temperature)` - Explicit setter for heating setpoint (alias for `set_setpoint`)

### Changed

- **Clarified HITMP/LOTMP attribute meanings**:
  - `HITMP` is the **cooling setpoint** (temperature to cool DOWN to)
  - `LOTMP` is the **heating setpoint** (temperature to heat UP to)
  - Updated documentation in `body.py` and `schedule.py` to reflect correct meanings

## [0.1.10] - 2026-01-14

### Changed

- **Pump mode switch handling**: `get_pump_circuit_speed()` now returns `None` when speed value is outside valid range for current mode (instead of clamping), allowing UI to show "unavailable" during mode transition

### Added

- `refresh_pump_circuit_speed(pmpcirc_objnam)` - Async method to request fresh SPEED value from IntelliCenter after mode change

## [0.1.9] - 2026-01-13

### Added

- **Pump circuit speed helpers**:
  - `get_pump_circuits()` - Get all PMPCIRC objects
  - `get_pump_circuit_speed(pmpcirc_objnam)` - Get speed clamped to valid range for current mode
  - `get_pump_circuit_mode(pmpcirc_objnam)` - Get current mode (RPM/GPM)
  - `get_pump_circuit_limits(pmpcirc_objnam)` - Get min/max limits for both modes

### Fixed

- Skip objects missing `OBJTYP` attribute instead of crashing (firmware 3.008+ compatibility)

## [0.1.8] - 2026-01-10

### Added

- **IntelliChem dosing volume attributes**:
  - `PHVOL_ATTR` - Cumulative pH chemical dosing volume in mL
  - `ORPVOL_ATTR` - Cumulative ORP chemical dosing volume in mL

## [0.1.7] - 2025-12-22

### Fixed

- **Light effect 404 error**: Fixed `set_light_effect()` returning 404 errors from IntelliCenter. The method now correctly uses `ACT` attribute (action trigger) instead of `USE` attribute (state reflection) when setting light effects.

## [0.1.6] - 2025-11-28

### Changed

- **Extracted `ICRequestMixin`**: Shared request/response correlation logic between `ICProtocol` and `ICWebSocketTransport`, reducing ~40 lines of duplicate code
- **Improved type annotations**: All getter methods now return `list[PoolObject]` instead of `list[Any]` for better IDE support and type safety
- **Added validation constants**: Chemistry controller limits are now defined as named constants (`PH_MIN`, `PH_MAX`, `ORP_MIN`, etc.) instead of magic numbers
- **Consistent timeout exceptions**: `send_request()` methods now raise `ICTimeoutError` instead of raw `TimeoutError`, with descriptive messages including command name and timeout duration

### Added

- **`ICRequestMixin`**: New mixin class in `connection.py` providing `_handle_response()`, `_next_message_id()`, `_clear_pending_request()`, and `_fail_pending_request()` methods
- **`aclose()` method**: Added async close method to `ICWebSocketTransport` for proper cleanup (awaits reader task cancellation)
- **Validation constants** in `controller.py`:
  - `PH_MIN`, `PH_MAX`, `PH_STEP` (6.0-8.5, 0.1 increments)
  - `ORP_MIN`, `ORP_MAX` (200-900 mV)
  - `CHLORINATOR_PERCENT_MIN`, `CHLORINATOR_PERCENT_MAX` (0-100)
  - `ALKALINITY_MIN`, `ALKALINITY_MAX` (0-800 ppm)
  - `CALCIUM_HARDNESS_MIN`, `CALCIUM_HARDNESS_MAX` (0-800 ppm)
  - `CYANURIC_ACID_MIN`, `CYANURIC_ACID_MAX` (0-200 ppm)

### Fixed

- **WebSocket close tracking**: `ICWebSocketTransport.close()` now tracks the async close task to avoid orphaned coroutines
- **Discovery resource leak**: Fixed potential resource leak when using external zeroconf instance - wrapper `AsyncZeroconf` is now properly closed

## [0.1.5] - 2025-11-27

### Removed

- **BREAKING**: `set_valve_state()` and `is_valve_on()` methods removed from `ICModelController`
  - Legacy valves don't have a STATUS attribute - they are automatically controlled by the system based on which body circuit (pool/spa) is active
  - These methods never worked correctly for standard valve actuators

### Added

- `get_valve_assignment(valve_objnam)` - Get the role assignment of a valve (`'INTAKE'`, `'RETURN'`, or `'NONE'`)
- `ASSIGN_ATTR` constant for valve assignment attribute

### Changed

- `VALVE_ATTRIBUTES` no longer includes `STATUS_ATTR` (legacy valves don't have this attribute)

## [0.1.4] - 2025-11-27

### Added

- **Request coalescing** for all convenience methods:
  - Multiple rapid calls are automatically batched into a single `SETPARAMLIST` request
  - "Latest value wins" semantics for conflicting updates to the same attribute
  - Reduces network round-trips and device load during rapid state changes
  - Direct API calls (`request_changes`, `send_cmd`) bypass coalescing for explicit control
  - New internal `_queue_property_change()` and `_queue_batch_changes()` methods

### Changed

- **Refactored getter methods** to use shared helpers (`_get_attr_as_int`, `_get_attr_as_float`)
  - Reduces code duplication across 12+ getter methods
  - Centralizes type conversion and error handling

## [0.1.3] - 2025-11-27

### Added

- **IntelliChem water balance configuration methods** on `ICModelController`:
  - `set_alkalinity(chem_objnam, value)` - Set alkalinity in ppm (0-800 range)
  - `set_calcium_hardness(chem_objnam, value)` - Set calcium hardness in ppm (0-800 range)
  - `set_cyanuric_acid(chem_objnam, value)` - Set cyanuric acid in ppm (0-200 range)
  - `get_alkalinity(chem_objnam)` - Get current alkalinity value
  - `get_calcium_hardness(chem_objnam)` - Get current calcium hardness value
  - `get_cyanuric_acid(chem_objnam)` - Get current cyanuric acid value
  - These are user-entered configuration values used to calculate the Saturation Index (water quality), not sensor readings

## [0.1.2] - 2025-11-27

### Added

- **Chemistry setpoint control methods** on `ICModelController`:
  - `set_ph_setpoint(chem_objnam, value)` - Set pH target (6.0-8.5 range, 0.1 increments only)
  - `set_orp_setpoint(chem_objnam, value)` - Set ORP target in mV (200-900 range)
  - `set_chlorinator_output(chem_objnam, primary_percent, secondary_percent)` - Set IntelliChlor output percentage
  - `get_ph_setpoint(chem_objnam)` - Get current pH setpoint
  - `get_orp_setpoint(chem_objnam)` - Get current ORP setpoint
  - `get_chlorinator_output(chem_objnam)` - Get chlorinator output percentages

- **Valve control methods** on `ICModelController`:
  - `set_valve_state(valve_objnam, state)` - Control valve actuators ON/OFF
  - `is_valve_on(valve_objnam)` - Check if valve is currently on

- **Vacation mode control** on `ICModelController`:
  - `set_vacation_mode(enabled)` - Enable/disable vacation mode
  - `is_vacation_mode()` - Check if vacation mode is active

- **Hardware discovery query** on `ICBaseController`:
  - `get_hardware_definition()` - Get complete panel configuration with full object hierarchy (more comprehensive than `get_configuration()`)

- **Circuit group helpers** on `ICModelController`:
  - `get_circuit_groups()` - Get all circuit group objects
  - `get_circuits_in_group(circgrp_objnam)` - Get all circuits belonging to a group
  - `circuit_group_has_color_lights(circgrp_objnam)` - Check if group contains color-capable lights
  - `get_color_light_groups()` - Get circuit groups containing color lights
  - `get_all_entities()` now includes `circuit_groups` and `color_light_groups` keys

- **Expanded attribute constants** to capture full protocol data:
  - Added `CALIB_ATTR`, `PORT_ATTR`, `PROBE_ATTR`, `SETTMP_ATTR` constants
  - BODY: Added `SETTMP` (current temp setting when body is active)
  - CHEM: Added `MODE`, `PROBE`, `READY`, `STATIC`, `TEMP` attributes
  - CIRCGRP: Added `SNAME`, `STATUS`, `USE` (light effect for groups)
  - PUMP: Added `PRIM`, `READY`, `STATIC` attributes
  - PMPCIRC: Added `READY`, `STATIC` attributes
  - SENSE: Added `CALIB` attribute
  - SCHED: Added `READY`, `UPDATE` (last modified date)
  - SYSTEM: Added `ACT3`, `ACT4`, `ENABLE`, `PERMIT`, `PORT`, `READY`, `STATIC`, `UPDATE` (firmware update flag)
  - SYSTIM: Added `CALIB`, `READY` attributes
  - PANEL, MODULE, PERMIT: Added `READY` attribute
  - PRESS, REMBTN, REMOTE, VALVE (misc): Added `READY` attribute

### Changed

- **pH setpoint validation**: `set_ph_setpoint()` now validates that values are in 0.1 increments (e.g., 7.0, 7.1, 7.2) as required by IntelliChem hardware. Invalid values like 7.05 or 7.15 are rejected with a helpful error message.

## [0.1.1] - 2025-11-27

### Changed

- **Removed deprecated `self._loop` patterns**: Transports now use `asyncio.create_task()` and `asyncio.Future()` directly instead of storing event loop references
- **Consolidated duplicate transport code**: Created `ICNotificationMixin` to share notification handling logic between `ICProtocol` and `ICWebSocketTransport` (~100 lines of code reuse)
- **Simplified controller getter methods**: All getters now delegate to `PoolModel.get_by_type()` instead of duplicating list comprehensions

### Fixed

- **Replaced bare asserts with RuntimeError**: Better error handling when notification queue is not initialized

## [0.1.0] - 2025-11-27

First stable release of pyintellicenter.

### Added

- **Dual transport support**: Both TCP and WebSocket transports
  - `ICConnection` accepts `transport` parameter: `"tcp"` (default) or `"websocket"`
  - Default ports: TCP=6681, WebSocket=6680
  - `ICWebSocketTransport` class for WebSocket connections
  - `ICTransportProtocol` interface for transport abstraction
  - `TransportType` literal type for type-safe transport selection
- **Queue-based notification processing**: Push notifications processed through async queue
  - Prevents slow callbacks from blocking the event loop
  - Bounded queue with backpressure handling (default: 100 items)
- **Home Assistant convenience helpers** on `ICModelController`:
  - Light helpers: `get_lights()`, `get_color_lights()`, `set_light_effect()`, `get_light_effect()`, `get_light_effect_name()`, `get_available_light_effects()`
  - Temperature helpers: `get_temperature_unit()`, `get_body_temperature()`, `get_body_setpoint()`, `get_body_heat_mode()`, `is_body_heating()`
  - Chemistry helpers: `get_chem_reading()`, `get_chem_alerts()`, `has_chem_alert()`
  - Sensor helpers: `get_sensors_by_type()`, `get_solar_sensors()`, `get_air_sensors()`, `get_pool_temp_sensors()`, `get_sensor_reading()`
  - Pump helpers: `is_pump_running()`, `get_pump_rpm()`, `get_pump_gpm()`, `get_pump_watts()`, `get_pump_metrics()`
  - Discovery helpers: `get_valves()`, `get_all_entities()`, `get_featured_entities()`
- **mDNS Discovery**: `discover_intellicenter_units()` with shared Zeroconf support
- **HeaterType Enum**: All 14 heater modes
- **LIGHT_EFFECTS constant**: Protocol-level mapping of color effect codes
- **Comprehensive attribute constants** for all equipment types

### Changed

- **websockets is now a required dependency** for runtime transport selection
- **Minimum Python version**: 3.13+ (aligned with Home Assistant 2025.11)

### Fixed

- WebSocket message framing with `\r\n` terminator
- Controller default port selection based on transport type
- Notification queue race condition handling

## [0.0.5a9] - 2025-11-27

### Added

- **Queue-based notification processing**: Push notifications are now processed through an async queue
  - Prevents slow callbacks from blocking the event loop
  - Bounded queue with backpressure handling (default: 100 items)
  - Graceful degradation when queue is full (drops oldest, logs warning)

- **Home Assistant convenience helpers** on `ICModelController`:
  - **Light helpers**: `get_lights()`, `get_color_lights()`, `set_light_effect()`, `get_light_effect()`, `get_light_effect_name()`, `get_available_light_effects()`
  - **Temperature helpers**: `get_temperature_unit()`, `get_body_temperature()`, `get_body_setpoint()`, `get_body_heat_mode()`, `is_body_heating()`
  - **Chemistry helpers**: `get_chem_reading()`, `get_chem_alerts()`, `has_chem_alert()`
  - **Sensor helpers**: `get_sensors_by_type()`, `get_solar_sensors()`, `get_air_sensors()`, `get_pool_temp_sensors()`, `get_sensor_reading()`
  - **Pump helpers**: `is_pump_running()`, `get_pump_rpm()`, `get_pump_gpm()`, `get_pump_watts()`, `get_pump_metrics()`
  - **Discovery helpers**: `get_valves()`, `get_all_entities()`, `get_featured_entities()`

### Changed

- **Callback type caching**: `inspect.iscoroutinefunction()` result is now cached at callback setup time
- **Efficient buffer handling**: Changed from `bytes` to `bytearray` for receive buffer (in-place operations)
- Callbacks can now be set after connection is established (consumer task starts lazily)

### Fixed

- Notification callbacks no longer block `data_received()` in the event loop

## [0.0.5a5] - 2025-11-26

### Changed

- **ICConnectionHandler.start()**: Now waits for first connection attempt before returning
  - Raises exception if first connection fails (enables proper error handling in Home Assistant)
  - Reconnection continues in background after first failure

## [0.0.5a4] - 2025-11-26

### Added

- **Shared Zeroconf support**: `discover_intellicenter_units()` now accepts optional `zeroconf` parameter to use an existing Zeroconf instance (for Home Assistant integration)

## [0.0.5a3] - 2025-11-26

### Fixed

- **Dependency compatibility**: Relax orjson requirement to >=3.10.0 for Home Assistant compatibility

## [0.0.5a2] - 2025-11-26

### Added

- **USER_PRIVILEGES export**: Now exported from main module for consistency with attributes submodule

### Removed

- **Dead code cleanup**: Removed unused `_system_object` from `PoolModel` class
- **Redundant method**: Removed `send_command()` alias method from `ICConnection` (use `send_request()` directly)

### Changed

- Code review and modernization pass confirming all async patterns are up-to-date

## [0.0.5a1] - 2025-11-26

### Added

- **LIGHT_EFFECTS constant**: Protocol-level mapping of IntelliCenter color effect codes to human-readable names
  - Codes: PARTY, CARIB, SSET, ROMAN, AMERCA, ROYAL, WHITER, REDR, BLUER, GREENR, MAGNTAR
  - Used with the `USE` attribute on lights with `COLOR_EFFECT_SUBTYPES`
  - Enables Home Assistant integrations to import effect mappings directly from the library

## [0.0.4] - 2025-11-26

### Changed

- **Zeroconf now a core dependency**: `zeroconf` moved from optional `[discovery]` extra to main dependencies
  - Install with just `pip install pyintellicenter` - no extras needed
  - Simplifies installation for Home Assistant integrations

## [0.0.3] - 2025-11-26

### Added

- **TCP Port Verification**: Discovery now verifies raw TCP port (6681) is accessible before reporting unit
- **Dual Port Support**: `ICUnit` now includes both `port` (TCP, typically 6681) and `ws_port` (WebSocket, typically 6680)
- **Live Discovery Test**: Added `scripts/test_discovery_live.py` for testing against real hardware

### Changed

- **Discovery Architecture**: Replaced deprecated event loop patterns with thread-safe asyncio.Queue
  - Sync zeroconf callbacks enqueue events
  - Async consumer processes queue and resolves services properly
  - No more "coroutine never awaited" warnings
- **Asyncio Best Practices**: Updated CLAUDE.md with guidance on proper async patterns

### Fixed

- Discovery now properly awaits async operations without storing event loop references
- TCP port calculation: mDNS advertises WebSocket port (6680), TCP port is ws_port + 1 (6681)

## [0.0.2] - 2025-11-26

### Added

- **HeaterType Enum**: New enumeration for all 14 heater modes (OFF, HEATER, SOLAR_PREF, SOLAR_ONLY, ULTRA_TEMP, ULTRA_TEMP_PREF, etc.)
- **mDNS Discovery Module** (`pyintellicenter.discovery`):
  - `ICUnit` dataclass for discovered units
  - `ICDiscoveryListener` for Zeroconf service browsing
  - `discover_intellicenter_units()` async function to find units on the network
  - `find_unit_by_name()` and `find_unit_by_host()` convenience functions
  - Optional dependency: install with `pip install pyintellicenter[discovery]`
- **Convenience Methods** on `ICModelController`:
  - `set_circuit_state(objnam, state)` - Turn circuits on/off
  - `set_heat_mode(body_objnam, mode)` - Set heater mode using HeaterType enum
  - `set_setpoint(body_objnam, temperature)` - Set temperature setpoint
  - `set_super_chlorinate(chem_objnam, enabled)` - Enable/disable super chlorination
  - `get_bodies()` - Get all pool/spa body objects
  - `get_circuits()` - Get all circuit objects
  - `get_heaters()` - Get all heater objects
  - `get_schedules()` - Get all schedule objects
  - `get_sensors()` - Get all sensor objects
- **Expanded Attribute Constants**: Added comprehensive attribute constants matching node-intellicenter:
  - Body attributes (HITMP, LOTMP, TEMP, MODE, HTSRC, HTMODE, etc.)
  - Circuit attributes (FEATR, USE, LIMIT, etc.)
  - Equipment attributes for pumps, heaters, chlorinators, chemistry
  - Schedule attributes (STIME, ETIME, TIMEBEG, TIMEEND, etc.)
  - System attributes (VER, PROPNAME, SNAME, MODE, etc.)
- **Integration Test Framework**:
  - `MockIntelliCenterServer` for testing without real hardware
  - Comprehensive integration tests for all controller classes
  - 177 total tests with 93% code coverage

### Changed

- Reorganized attributes into submodules (`attributes/body.py`, `attributes/circuit.py`, etc.)
- Improved type exports in `__init__.py`

### Fixed

- All integration tests now pass (previously 3 were skipped)

### Breaking Changes

- **BREAKING**: Minimum Python version bumped to 3.13+ (aligned with Home Assistant 2025.11)

## [0.0.1] - 2025-11-25

### Added

- Initial alpha release
- Core connection handling with `ICConnection` class
- Modern asyncio streams-based TCP communication
- Automatic keepalive with configurable interval
- `ICBaseController` for basic command handling
- `ICModelController` for maintaining equipment state model
- `ICConnectionHandler` for automatic reconnection with exponential backoff
- `PoolModel` and `PoolObject` classes for equipment state tracking
- Circuit breaker pattern for connection resilience
- Comprehensive exception hierarchy (`ICConnectionError`, `ICResponseError`, `ICCommandError`)
- Full type hints and py.typed marker
- GitHub Actions CI/CD workflows
- pytest test suite with asyncio support
- ruff linting and formatting
- mypy strict type checking

### Dependencies

- `orjson` for fast JSON serialization
- Python 3.11+ required

[Unreleased]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.5.1...HEAD
[0.5.1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.5.0b2...v0.5.0
[0.5.0b2]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.5.0b1...v0.5.0b2
[0.5.0b1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.4.0...v0.5.0b1
[0.4.0]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.3.4...v0.4.0
[0.3.4]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.3.3b1...v0.3.3
[0.3.3b1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.3.2...v0.3.3b1
[0.3.2]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.3.0b1...v0.3.0
[0.3.0b1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.2.3...v0.3.0b1
[0.2.3]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.22...v0.2.0
[0.1.22]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.21...v0.1.22
[0.1.21]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.20...v0.1.21
[0.1.20]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.19...v0.1.20
[0.1.19]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.18...v0.1.19
[0.1.18]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.17...v0.1.18
[0.1.17]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.16...v0.1.17
[0.1.16]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.15...v0.1.16
[0.1.15]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.14...v0.1.15
[0.1.14]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.13...v0.1.14
[0.1.13]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.12...v0.1.13
[0.1.12]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.11...v0.1.12
[0.1.11]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.10...v0.1.11
[0.1.10]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.9...v0.1.10
[0.1.9]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.8...v0.1.9
[0.1.8]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.7...v0.1.8
[0.1.7]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.6...v0.1.7
[0.1.6]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a13...v0.1.0
[0.0.5a13]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a12...v0.0.5a13
[0.0.5a12]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a11...v0.0.5a12
[0.0.5a11]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a10...v0.0.5a11
[0.0.5a10]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a9...v0.0.5a10
[0.0.5a9]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a8...v0.0.5a9
[0.0.5a5]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a4...v0.0.5a5
[0.0.5a4]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a3...v0.0.5a4
[0.0.5a3]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a2...v0.0.5a3
[0.0.5a2]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.5a1...v0.0.5a2
[0.0.5a1]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.4...v0.0.5a1
[0.0.4]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.3...v0.0.4
[0.0.3]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/joyfulhouse/pyintellicenter/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/joyfulhouse/pyintellicenter/releases/tag/v0.0.1
