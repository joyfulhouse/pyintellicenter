# Light colour state, panel restarts, and Color Sync recovery

Tracking: [#132](https://github.com/joyfulhouse/pyintellicenter/issues/132).
Related: [#100](https://github.com/joyfulhouse/pyintellicenter/issues/100),
[LIGHT_GROUP_ACTIONS.md](LIGHT_GROUP_ACTIONS.md),
[intellicenter #93](https://github.com/joyfulhouse/intellicenter/issues/93).

This page records what the library can and cannot tell a consumer about the
physical colour of a colour light. Statements are labelled by their source:
**code** (the library's own contract), **read** (read-only `GetParamList` /
`RequestParamList` on firmware `1.064` over local TCP, 2026-12-06), or
**unverified** (no device evidence yet).

## `USE` is commanded, not measured

| Field | On `CIRCUIT/GLOW` children | Source |
| --- | --- | --- |
| `USE` | The panel's record of the last effect commanded for that circuit. The panel has no feedback path from a GloBrite fixture. | read, field report |
| `ACT` | The write-only command channel (`set_light_effect()` writes `ACT`). At rest both GLOW children read `65535`. A `LITSHO` parent at rest kept its last token (`ROMAN`). | read |
| `STATUS` | Relay/circuit state as commanded by the panel, not a measurement of light output. | code |
| `LIMIT` | Small integer on GLOW children that changes together with `USE` (see Settle time). Meaning unknown, so the library does not interpret it. | read |

Consequences:

- `USE` survived a 12-minute loss of contact with the panel unchanged
  (field report in #132). After a panel power interruption, the physical
  colour position of a GloBrite fixture can differ from `USE`, and nothing in
  the protocol reports that.
- `get_light_effect()` and every consumer `effect` built on `USE` therefore
  mean "last commanded effect". They do not mean "colour currently shown".
- `INTELLI` and `MAGIC2` were not checked on hardware. `set_light_effect()`
  drives every subtype through the same `ACT` → `USE` path, so treat their
  `USE` as commanded too until evidence says otherwise.

## Panel restart versus network reconnect

**No restart indicator was found in the fields checked on firmware 1.064.** The
read-only probe checked:

| Object | Fields read | Finding |
| --- | --- | --- |
| `SYSTEM` | `VER`, `START`, `STOP`, `READY`, `STATUS`, `ENABLE`, `SERVICE`, `ACT`/`ACT3`/`ACT4`, `AVAIL`, `UPDATE`, `IN`, `TIMZON`, `STATIC` | No uptime, boot counter or session epoch. `START`/`STOP` are dates that do not track the outage. |
| `SYSTIM` (both) | `MIN`, `DAY`, `SOURCE`, `CALIB`, `DLSTIM` | Wall clock at minute resolution. `SOURCE=URL` (network time). |
| `PANEL`, `MODULE` | `READY`, `VER`, `SUBTYP` | Static. |
| `RequestParamList` envelope | `timeSince`, `timeNow` | `timeNow` is the panel's UTC epoch at minute resolution, a clock reading, not a boot time. |
| `OBJTYP=STATUS` (alerts) | - | No alert objects present at probe time. |

A power-loss signal might exist as a transient (for example `READY=OFF`, an
alert object, or a clock jump at boot). Validating one needs a capture across
an actual panel restart. The library does not guess.

What the library does expose is the client's own view of the link:
`ICConnectionHandler.last_outage` returns an `ICOutage` with
`disconnected_at`, `reconnected_at`, `duration` (monotonic seconds) and
`reconnect_attempts`. It is set immediately before `on_reconnected` fires. The
initial connection is not an outage. The guidance for consumers:

> Treat any completed outage as a *possible* panel restart. If colour position
> matters, mark it unverified. Use `duration` as a threshold if short network
> blips should be ignored. A panel restart that completes while the client is
> itself stopped (for example a Home Assistant restart) is invisible.

## Color Sync and children with different `USE`

What a **successful** `run_light_group_sync()` guarantees (code,
`validate_final_projection`):

- the parent and both children end `STATUS=ON`, including from the all-`OFF`
  prestate;
- every circuit's `USE`, including each child's, equals its pre-Sync value, so
  the panel keeps reporting each child's *own* `USE`, not the parent's; a
  change fails the run with a post-dispatch `ICLightGroupError`;
- membership-row `USE` and all group action flags are unchanged / `OFF`.

What is **unverified**: the colour the fixtures physically show after Sync
when the children's `USE` values differ, and whether the panel re-applies each
child's `USE` at the next `ON`. The July 2026 Sync captures (#93) recorded
panel state, not physical colour. Neither Sync nor repeating the current
`USE` is a verified repair. For an individual GLOW light, the measured
repair uses a **different** effect first (see below); it does not need Sync.

## Children `ON`, parent `OFF` prestate: stays rejected

`validate_initial_projection` accepts only `(ON, ON, ON)` and
`(OFF, OFF, OFF)` for (parent, child, child). `(OFF, ON, ON)`, the normal
state when children are driven individually, is **not** added. Reasons:

- No capture of Sync from any mixed prestate exists. The validated runs
  started all-on or all-off only.
- Sync drives the parent `ON`. From `(OFF, ON, ON)` the panel would have to
  turn the group on over children that are already on. Turning on a
  `LITSHO` group may itself send the group's effect to its members. That would
  change an individually set child colour, and the existing transition
  invariants were not derived for it.
- Turning the parent on first to reach the validated all-on prestate has the
  same unverified group-effect side effect, so the library does not recommend
  it either.

Every Sync gate and the phase-aware `ICLightGroupError` semantics are
unchanged. `test_non_uniform_target_prestate_is_rejected_before_dispatch`
pins all six mixed prestates, including `(OFF, ON, ON)` with differing child
`USE`, as an ordinary pre-dispatch error with no `SetParamList` sent.

### If using Color Sync with individually driven children

1. Allow at least 30 s after any recent GLOW effect change before turning
   **both** children off. Wait until the panel reports parent and both
   children `STATUS=OFF` and every group action flag `OFF`.
2. Check `get_light_group_capabilities(parent)` for `SYNC`, then await
   `run_light_group_sync(parent)`. Allow about 2 minutes: the terminal edge
   was observed at about 36 s, followed by the mandatory 60 s post-terminal
   window and the final read. On an `ICLightGroupError`, follow its
   phase-aware certainty. Never retry an uncertain run.
3. On success all three are `ON`. Turn the **parent** off. The #93 restores
   used parent `STATUS=OFF` to return parent and both children to `OFF`.
4. If a child needs repair, see the individual procedure below. A successful
   Sync leaves each child's `USE` unchanged; the effect of a same-token
   write specifically after Sync has not been measured.

> Up to 0.3.3, the Sync firmware gate compared the raw `VER`
> (`IC: 1.064 , ICWEB:...` on real panels) to `1.064`, so Sync was refused
> before dispatch on real hardware. 0.3.4 parses the IC version (#134). The
> physical result of Sync on these fixtures is still unverified (run 1). The
> re-sequence below remains the measured recovery.

Because step 1 needs the lights off, this suits a scheduled night-time or
after-use maintenance window. It cannot run silently while the lights are in
use.

## Settle time after `ACT` and repairing a desync

Measured on firmware 1.064 with owner authorization on 2026-12-06 (#132).
Commands were sent through Home Assistant. The physical colour came from a
camera. Each run was done once.

| Observation | Result |
| --- | --- |
| `USE` notification | 0.4–1.1 s after the `ACT` write, long before the fixture changes. It is **not** a completion signal |
| Physical change, every effect tried (GLOW) | About 16 s: dark (+1–5 s), **old** colour (+6–7 s), dark (+8–15 s), new colour from about +16 s |
| `STATUS=OFF` at +1 s or +5 s, then a plain on | Fixture shows the **old** colour while `USE` shows the new one (desync) |
| `STATUS=OFF` at +15 s or +30 s, then a plain on | New colour (OK) |
| Plain `STATUS=ON` | Resumes the colour the fixture physically holds. It does not re-sequence |
| `ACT` equal to current `USE` | Ignored: no power sequence. It cannot repair a desync |
| `ACT` different from current `USE` | Full sequence to an **absolute** colour. It repairs a desync |

Consumer guidance:

- Wait **at least 30 s** after an `ACT` before `STATUS=OFF` or another
  `ACT` on the same GLOW light. The cutoff was about 15 s. The library
  provides no constant and does not enforce this wait.
- To repair one light, turn it on, write a different effect, wait at least
  30 s, write the desired effect, and wait at least 30 s.

An earlier passive observation in this document described a `USE` report
about 57 s after an effect command. In that case the command itself came
about a minute after the turn-on it was compared with. That reading is
withdrawn.

`LIMIT` on GLOW children changes together with `USE` (REDR=4, ROMAN=7,
SSET=10, BLUER=2). Its meaning is unknown, and the library does not
interpret it.

## Device runs that need owner authorization

Only run 2 was completed. Runs 1, 3 and 4 still require separate owner
authorization under the #100 evidence rules:

1. **Sync with differing child `USE` (answers Sync outcome).** Prestate
   all-`OFF`, children `USE` different (for example `REDR` / `ROMAN`).
   `run_light_group_sync(parent)` once over TCP. Record the full lifecycle, a
   fresh projection, and the *physical* colour of each fixture at Sync end.
   Then turn the parent off and turn each child on alone, first without an
   effect, then with `ACT` equal to its current `USE`, recording physical
   colour each time. This answers whether each child shows
   its own `USE`, the parent's, or a fixed start colour.
2. **Done 2026-12-06 (see above).** **Settle time (answers ACT settle time).** One child, `STATUS=ON`, single
   `ACT` change, then filmed until the colour is stable. Repeat with
   `STATUS=OFF` sent at 1 s, 5 s and 15 s after `ACT`, then turn on and
   record which colour appears. Record the `ACT=65535`/`USE` notification
   time in every run to test whether it marks physical completion. One run
   per offset; never retry an uncertain write.
3. **Restart signal (answers restart detection).** A controlled panel power
   cycle with a read-only subscription to `SYSTEM`, `SYSTIM`, the light
   circuits and `OBJTYP=STATUS`, capturing every frame until 5 minutes after
   reconnect, plus the mDNS announcements. This shows whether `READY`, alerts,
   or the clock give a usable boot signal. The capture tool can record it
   (`record --issue 132 --issue 102 --duration 1800`, without mDNS; #102 adds
   the `STATUS` objects), and `replay` lists what changed across the reconnect.
   The tool reads the alerts once per connection and then follows only those it
   found, so an alert raised later may be missing. Its absence proves nothing.
4. **Mixed prestate (only if consumers need resync while lights are on).**
   Sync from `(OFF, ON, ON)` with identical child `USE`, using the full
   same-connection capture contract in [LIGHT_GROUP_ACTIONS.md](LIGHT_GROUP_ACTIONS.md).
   This should happen only after run 1 shows Sync is useful.
