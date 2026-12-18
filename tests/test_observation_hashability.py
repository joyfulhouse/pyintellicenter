"""Observation snapshots hold dicts, so they are explicitly unhashable."""

from __future__ import annotations

from collections.abc import Hashable

import pytest

from pyintellicenter import (
    FirmwareUpdateCapability,
    observe_chemistry,
    observe_fdr_event,
    observe_history_frames,
    observe_permission,
    observe_remotes_response,
    observe_schedule,
)


def _instances() -> list[object]:
    return [
        observe_permission("U0001", {"ENABLE": "ON", "PASSWRD": "x"}),
        observe_remotes_response({"response": "200", "answer": [{"a": 1}]}),
        observe_history_frames([{"messageID": "m1", "response": "200"}], message_id="m1"),
        observe_chemistry("CHM01", {"OBJTYP": "CHEM", "SUBTYP": "ICHLOR"}),
        observe_schedule("SCH01", {"DAY": "MTW", "TIME": "08,00,00"}),
        observe_fdr_event({"EVENTSTATUS": "running"}, connected=True, fresh=True),
    ]


@pytest.mark.parametrize("obj", _instances(), ids=lambda o: type(o).__name__)
def test_explicitly_unhashable(obj: object):
    assert type(obj).__hash__ is None
    assert not isinstance(obj, Hashable)
    with pytest.raises(TypeError, match="unhashable type"):
        hash(obj)


@pytest.mark.parametrize("obj", _instances(), ids=lambda o: type(o).__name__)
def test_equality_still_compares_values(obj: object):
    twin = [o for o in _instances() if type(o) is type(obj)][0]
    assert obj == twin


def test_firmware_state_unhashable_but_capability_hashable():
    from pyintellicenter import FirmwareUpdateState

    assert FirmwareUpdateState.__hash__ is None
    assert isinstance(FirmwareUpdateCapability(), Hashable)
