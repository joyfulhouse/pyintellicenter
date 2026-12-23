"""Typed read-only observation parsers (#99, #101, #102, #103, #105).

Every fixture under ``tests/fixtures/observations`` is synthetic: it exercises
raw preservation and redaction, not a validated panel schema or capability.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import time
from pathlib import Path
from typing import Any

import pytest

from pyintellicenter import (
    KNOWN_CHEMISTRY_SUBTYPES,
    KNOWN_SCHEDULE_DAYS,
    KNOWN_SCHEDULE_TIME_MODES,
    ChemistryObservation,
    HistoryObservation,
    ICModelController,
    PermissionRecord,
    PoolModel,
    QueryObservation,
    ScheduleInfo,
    observe_chemistry,
    observe_history_frames,
    observe_permission,
    observe_query_response,
    observe_remotes_response,
    observe_schedule,
    observe_status_message_flags_response,
)

FIXTURES = Path(__file__).parent / "fixtures" / "observations"


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


def _objects(name: str) -> dict[str, dict[str, Any]]:
    return {obj["objnam"]: obj["params"] for obj in _load(name)["objects"]}


@pytest.mark.parametrize(
    "name",
    [
        "permissions.json",
        "query_responses.json",
        "history_frames.json",
        "chemistry.json",
        "schedules.json",
    ],
)
def test_fixtures_are_labelled_synthetic(name: str) -> None:
    assert _load(name)["provenance"] == "synthetic"


@pytest.mark.parametrize(
    "cls",
    [
        PermissionRecord,
        QueryObservation,
        HistoryObservation,
        ChemistryObservation,
        ScheduleInfo,
    ],
)
def test_models_are_frozen_and_slotted(cls: type) -> None:
    assert dataclasses.is_dataclass(cls)
    assert cls.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert hasattr(cls, "__slots__")


# ============================================================
# Permissions (#105)
# ============================================================


class TestPermission:
    def test_known_fields_preserved_raw_and_passcode_hidden(self) -> None:
        params = _objects("permissions.json")["U0000"]
        record = observe_permission("U0000", params)
        assert record.objnam == "U0000"
        assert record.enable == "ON"
        assert record.show_menu == "fixture-menu-a"
        assert record.timeout == "0"
        assert record.subtype == "ADV"
        assert record.passcode_present is True
        assert "PASSWRD" not in record.raw
        assert not hasattr(record, "passcode")
        assert not hasattr(record, "is_admin")

    @pytest.mark.parametrize("objnam", ["U0000", "U0001", "U0002", "U0003"])
    def test_passcode_never_leaks(self, objnam: str) -> None:
        params = _objects("permissions.json")[objnam]
        record = observe_permission(objnam, params)
        rendered = repr(record) + str(record) + repr(record.raw) + json.dumps(record.raw)
        for field in dataclasses.fields(record):
            rendered += repr(getattr(record, field.name))
        assert "fixture-secret-1" not in rendered
        assert "1234" not in rendered
        assert "PASSWRD" not in rendered

    def test_nested_and_case_variant_credentials_dropped(self) -> None:
        params = {
            "ENABLE": "ON",
            "passcode": "fixture-secret-3",
            "EXTRA": [{"Password": "fixture-secret-4", "keep": 1}],
        }
        record = observe_permission("U9", params)
        rendered = repr(record.raw)
        assert "fixture-secret-3" not in rendered
        assert "fixture-secret-4" not in rendered
        assert record.raw["EXTRA"] == [{"keep": 1}]
        # A non-PASSWRD credential key does not establish passcode presence.
        assert record.passcode_present is None

    def test_unknown_values_preserved(self) -> None:
        record = observe_permission("U0001", _objects("permissions.json")["U0001"])
        assert record.enable == "fixture-unknown-enable"
        assert record.subtype == "FIXTURE-UNKNOWN"
        assert record.show_menu == 17
        assert record.passcode_present is False

    def test_missing_vs_null(self) -> None:
        record = observe_permission("U0001", _objects("permissions.json")["U0001"])
        assert "TIMOUT" in record.raw
        assert record.raw["TIMOUT"] is None
        missing = observe_permission("U0003", _objects("permissions.json")["U0003"])
        assert "TIMOUT" not in missing.raw
        assert missing.timeout is None

    def test_non_string_passcode_is_unknown(self) -> None:
        record = observe_permission("U0003", _objects("permissions.json")["U0003"])
        assert record.passcode_present is None

    def test_key_echo_is_ambiguous(self) -> None:
        record = observe_permission("U0002", _objects("permissions.json")["U0002"])
        assert record.passcode_present is None
        assert record.echoed_keys == ("ENABLE", "SHOMNU")
        assert record.enable == "ENABLE"

    def test_missing_passcode_and_params(self) -> None:
        assert observe_permission("U5", {"ENABLE": "ON"}).passcode_present is None
        empty = observe_permission("U6", None)
        assert empty.raw == {}
        assert empty.passcode_present is None
        assert empty.enable is None
        wrong = observe_permission("U7", ["not", "a", "mapping"])  # type: ignore[arg-type]
        assert wrong.raw == {}

    def test_raw_is_detached(self) -> None:
        params = {"ENABLE": "ON", "NESTED": {"a": [1]}}
        record = observe_permission("U8", params)
        params["NESTED"]["a"].append(2)
        record.raw["NESTED"]["a"].append(3)
        assert record.raw["NESTED"] == {"a": [1]}

    def test_frozen(self) -> None:
        record = observe_permission("U8", {})
        with pytest.raises(dataclasses.FrozenInstanceError):
            record.passcode_present = True  # type: ignore[misc]


# ============================================================
# GetQuery envelopes: remotes (#105) and alert flags (#102)
# ============================================================


class TestQueryObservation:
    def test_remotes_success_preserves_answer_minus_credentials(self) -> None:
        response = _load("query_responses.json")["remotes_success"]
        obs = observe_remotes_response(response)
        assert obs.query_name == "GetRemotes"
        assert obs.expected_query_name == "GetRemotes"
        assert obs.response_code == "200"
        assert obs.message_id == "fixture-q-1"
        assert obs.supported is True
        assert obs.answer_present is True
        assert obs.answer == [
            {
                "objnam": "fixture-remote-1",
                "params": {"SNAME": "fixture remote", "FIXTUREKEY": "fixture-value"},
            }
        ]
        rendered = repr(obs) + repr(obs.raw) + repr(obs.answer)
        assert "fixture-secret-2" not in rendered
        assert "PASSWRD" not in rendered

    def test_empty_answer_is_not_support_evidence(self) -> None:
        obs = observe_remotes_response(_load("query_responses.json")["remotes_empty"])
        assert obs.supported is None
        assert obs.answer == []
        assert obs.answer_present is True

    def test_error_recorded_raw_not_unsupported(self) -> None:
        obs = observe_remotes_response(_load("query_responses.json")["remotes_error"])
        assert obs.supported is None
        assert obs.response_code == "400"
        assert obs.answer_present is False
        assert obs.answer is None
        assert obs.raw["description"] == "fixture error text"

    def test_flags_preserved_verbatim_without_defaults(self) -> None:
        obs = observe_status_message_flags_response(_load("query_responses.json")["flags_success"])
        assert obs.supported is True
        assert obs.answer == {
            "FIXTURE_FLAG_A": "fixture-a",
            "FIXTURE_FLAG_B": 0,
            "FIXTURE_FLAG_C": None,
        }

    def test_mismatched_query_name_is_unknown(self) -> None:
        obs = observe_status_message_flags_response(
            _load("query_responses.json")["flags_wrong_query"]
        )
        assert obs.supported is None
        assert obs.query_name == "GetRemotes"
        assert obs.expected_query_name == "GetStatusMessageFlags"

    def test_null_answer(self) -> None:
        obs = observe_status_message_flags_response(
            _load("query_responses.json")["flags_null_answer"]
        )
        assert obs.supported is None
        assert obs.answer_present is True
        assert obs.answer is None

    def test_integer_response_code_not_coerced(self) -> None:
        obs = observe_query_response({"response": 200, "answer": [1]}, query_name="GetRemotes")
        assert obs.supported is None
        assert obs.response_code == 200
        assert obs.query_name is None

    def test_absent_query_name_with_success(self) -> None:
        obs = observe_query_response(
            {"response": "200", "answer": {"x": 1}}, query_name="GetRemotes"
        )
        assert obs.supported is True

    def test_none_and_wrong_type_response(self) -> None:
        for value in (None, "not a mapping", [1, 2]):
            obs = observe_query_response(value, query_name="GetRemotes")  # type: ignore[arg-type]
            assert obs.supported is None
            assert obs.raw == {}
            assert obs.response_code is None

    def test_detached(self) -> None:
        response = {"response": "200", "answer": {"a": [1]}}
        obs = observe_query_response(response, query_name="Q")
        response["answer"]["a"].append(2)
        obs.answer["a"].append(3)
        assert obs.answer == {"a": [1]}


# ============================================================
# History (#101)
# ============================================================


class TestHistoryObservation:
    def test_correlates_frames_by_message_id(self) -> None:
        data = _load("history_frames.json")
        obs = observe_history_frames(data["frames"], message_id=data["message_id"])
        assert obs.message_id == "fixture-history-1"
        assert obs.frame_count == 3
        assert obs.uncorrelated_frame_count == 1
        assert obs.response_codes == ("200", "200", "fixture-code")
        assert obs.object_lists == [[{"fixture-series": "fixture-a", "values": [1, 2]}], []]
        assert obs.complete is None
        assert all(frame["messageID"] == "fixture-history-1" for frame in obs.frames)

    def test_no_frames(self) -> None:
        obs = observe_history_frames([], message_id="m")
        assert obs.frame_count == 0
        assert obs.complete is None
        assert obs.object_lists == []
        assert obs.response_codes == ()

    def test_malformed_frames_counted_not_kept(self) -> None:
        frames: list[Any] = [None, "junk", {"messageID": "m", "objectList": "odd"}]
        obs = observe_history_frames(frames, message_id="m")
        assert obs.frame_count == 1
        assert obs.uncorrelated_frame_count == 2
        assert obs.object_lists == ["odd"]
        assert obs.response_codes == (None,)

    def test_credentials_dropped_and_detached(self) -> None:
        frames = [{"messageID": "m", "objectList": [{"PASSWRD": "fixture-secret-5", "v": [1]}]}]
        obs = observe_history_frames(frames, message_id="m")
        frames[0]["objectList"][0]["v"].append(2)  # type: ignore[index]
        assert obs.object_lists == [[{"v": [1]}]]
        assert "fixture-secret-5" not in repr(obs) + repr(obs.frames)

    def test_complete_is_always_unknown(self) -> None:
        obs = observe_history_frames(
            [{"messageID": "m", "response": "200", "objectList": []}], message_id="m"
        )
        assert obs.complete is None


# ============================================================
# Chemistry / IntelliBlue candidates (#103)
# ============================================================


class TestChemistryObservation:
    def test_known_subtypes(self) -> None:
        assert frozenset({"ICHLOR", "ICHEM"}) == KNOWN_CHEMISTRY_SUBTYPES
        objects = _objects("chemistry.json")
        for objnam in ("CHM01", "CHM02"):
            obs = observe_chemistry(objnam, objects[objnam])
            assert obs.known_subtype is True
            assert obs.unrecognized_subtype is False

    def test_unknown_subtype_is_candidate_not_intelliblue(self) -> None:
        obs = observe_chemistry("CHM03", _objects("chemistry.json")["CHM03"])
        assert obs.known_subtype is False
        assert obs.unrecognized_subtype is True
        assert obs.objtype == "CHEM"
        assert obs.subtype == "FIXTURE-NEW"
        assert obs.body == "B1101"
        assert obs.pump == "PMP01"
        assert obs.time == "fixture-time"
        assert obs.opstate == "fixture-opstate-7"
        assert not any("blue" in f.name.lower() for f in dataclasses.fields(obs))
        assert not hasattr(obs, "category")

    def test_missing_subtype_and_null_opstate(self) -> None:
        obs = observe_chemistry("CHM04", _objects("chemistry.json")["CHM04"])
        assert obs.subtype is None
        assert obs.known_subtype is False
        assert obs.unrecognized_subtype is True
        assert "OPSTATE" in obs.raw
        assert obs.opstate is None
        assert "PUMP" not in obs.raw

    def test_non_chem_object(self) -> None:
        obs = observe_chemistry("P1", {"OBJTYP": "PUMP", "SUBTYP": "ICHLOR"})
        assert obs.known_subtype is False
        assert obs.unrecognized_subtype is False

    def test_wrong_type_subtype(self) -> None:
        obs = observe_chemistry("C1", {"OBJTYP": "CHEM", "SUBTYP": ["ICHLOR"]})
        assert obs.known_subtype is False
        assert obs.unrecognized_subtype is True
        assert obs.subtype == ["ICHLOR"]

    def test_raw_preserves_all_and_detached(self) -> None:
        params = _objects("chemistry.json")["CHM01"]
        obs = observe_chemistry("CHM01", params)
        assert obs.raw == params
        assert observe_chemistry("X", None).raw == {}


# ============================================================
# Schedules (#99 read half)
# ============================================================


class TestScheduleInfo:
    def test_known_constants(self) -> None:
        assert KNOWN_SCHEDULE_DAYS == "MTWRFAU"
        assert frozenset({"ABSTIM", "SRIS", "SSET"}) == KNOWN_SCHEDULE_TIME_MODES

    def test_full_schedule(self) -> None:
        params = _objects("schedules.json")["SCH01"]
        info = observe_schedule("SCH01", params)
        assert info.objnam == "SCH01"
        assert info.name == "Morning Filter"
        assert info.circuit == "C0006"
        assert info.days == ("M", "T", "W", "R", "F", "A", "U")
        assert info.unknown_day_chars == ()
        assert info.raw_days == "MTWRFAU"
        assert info.start_time == time(8, 0, 0)
        assert info.stop_time == time(17, 30, 0)
        assert info.raw_start_time == "08,00,00"
        assert info.raw_stop_time == "17,30,00"
        assert info.start_mode == "ABSTIM"
        assert info.start_mode_known is True
        assert info.stop_mode_known is True
        assert info.enabled is True
        assert info.active is False
        assert info.raw_status == "ON"
        assert info.raw_active == "OFF"
        assert info.vacation_only == "OFF"
        assert info.vacation_time == "OFF"
        assert info.heater == "00000"
        assert info.low_temp == "78"
        assert info.high_temp == "104"
        assert info.single == "OFF"
        assert info.dont_stop == "OFF"
        assert info.raw["FIXTUREKEY"] == "fixture-extra"

    def test_overnight_and_unknown_chars(self) -> None:
        info = observe_schedule("SCH02", _objects("schedules.json")["SCH02"])
        assert info.start_time == time(22, 0)
        assert info.stop_time == time(6, 0)
        assert info.days == ("A", "U")
        assert info.unknown_day_chars == ("X",)
        assert info.start_mode_known is True
        # ABSTIME (attribute comment spelling) is preserved but not recognized.
        assert info.stop_mode == "ABSTIME"
        assert info.stop_mode_known is False
        # Enabled and active are independent observations.
        assert info.enabled is False
        assert info.active is True
        assert info.heater == "H0001"

    def test_malformed_values(self) -> None:
        info = observe_schedule("SCH03", _objects("schedules.json")["SCH03"])
        assert info.name is None
        assert info.circuit is None
        assert info.days == ()
        assert info.raw_days == ""
        assert info.start_time is None
        assert info.raw_start_time == "8:00"
        assert info.stop_time is None
        assert info.raw_stop_time == "24,00,00"
        assert info.start_mode == "FIXTURE-MODE"
        assert info.start_mode_known is False
        assert info.stop_mode is None
        assert "STOP" in info.raw
        assert info.stop_mode_known is False
        assert info.enabled is None
        assert info.raw_status == "DSTROY"
        assert info.active is None
        assert "ACT" not in info.raw

    def test_wrong_types(self) -> None:
        info = observe_schedule("SCH04", _objects("schedules.json")["SCH04"])
        assert info.name is None
        assert info.circuit is None
        assert info.days == ()
        assert info.unknown_day_chars == ()
        assert info.raw_days == 7
        assert info.start_time is None
        assert info.raw_start_time == 800
        assert info.enabled is None

    @pytest.mark.parametrize(
        "value",
        [
            "8,00,00",
            "08,00",
            "08,60,00",
            "08,00,60",
            "aa,bb,cc",
            "08:00:00",
            " 08,00,00",
            "٠٨,٠٠,٠٠",
        ],
    )
    def test_strict_time_parsing(self, value: str) -> None:
        assert observe_schedule("S", {"TIME": value}).start_time is None

    def test_time_boundaries(self) -> None:
        assert observe_schedule("S", {"TIME": "00,00,00"}).start_time == time(0, 0, 0)
        assert observe_schedule("S", {"TIMOUT": "23,59,59"}).stop_time == time(23, 59, 59)

    def test_duplicate_and_lowercase_days(self) -> None:
        info = observe_schedule("S", {"DAY": "MMum"})
        assert info.days == ("M",)
        assert info.unknown_day_chars == ("u", "m")

    def test_empty_params(self) -> None:
        info = observe_schedule("S", None)
        assert info.raw == {}
        assert info.days == ()
        assert info.enabled is None
        assert info.active is None


class TestScheduleController:
    @pytest.fixture
    def model(self) -> PoolModel:
        model = PoolModel()
        for objnam, params in _objects("schedules.json").items():
            model.add_object(objnam, params)
        model.add_object("C0006", {"OBJTYP": "CIRCUIT", "SUBTYP": "GENERIC", "SNAME": "Pool"})
        return model

    @pytest.fixture
    def controller(self, model: PoolModel) -> ICModelController:
        return ICModelController("192.168.1.100", model, 6681)

    def test_get_schedule_info(self, controller: ICModelController) -> None:
        info = controller.get_schedule_info("SCH01")
        assert isinstance(info, ScheduleInfo)
        assert info.circuit == "C0006"
        assert info.raw["OBJTYP"] == "SCHED"

    def test_get_schedule_info_missing_or_wrong_type(self, controller: ICModelController) -> None:
        assert controller.get_schedule_info("NOPE") is None
        assert controller.get_schedule_info("C0006") is None

    def test_list_schedule_info(self, controller: ICModelController) -> None:
        infos = controller.list_schedule_info()
        assert sorted(i.objnam for i in infos) == ["SCH01", "SCH02", "SCH03", "SCH04"]

    def test_info_is_detached_from_model(
        self, controller: ICModelController, model: PoolModel
    ) -> None:
        info = controller.get_schedule_info("SCH01")
        assert info is not None
        model.process_updates([{"objnam": "SCH01", "params": {"STATUS": "OFF"}}])
        assert info.enabled is True
        refreshed = controller.get_schedule_info("SCH01")
        assert refreshed is not None
        assert refreshed.enabled is False

    def test_no_schedule_write_methods(self) -> None:
        names = {n.lower() for n in dir(ICModelController)}
        for forbidden in (
            "create_schedule",
            "update_schedule",
            "delete_schedule",
            "set_schedule_enabled",
            "enable_schedule",
            "disable_schedule",
        ):
            assert forbidden not in names


class TestChemistryController:
    def test_list_chemistry_observations(self) -> None:
        model = PoolModel()
        for objnam, params in _objects("chemistry.json").items():
            model.add_object(objnam, params)
        model.add_object("P1", {"OBJTYP": "PUMP", "SUBTYP": "VS"})
        controller = ICModelController("192.168.1.100", model, 6681)
        observations = {o.objnam: o for o in controller.list_chemistry_observations()}
        assert sorted(observations) == ["CHM01", "CHM02", "CHM03", "CHM04"]
        assert observations["CHM03"].unrecognized_subtype is True
        assert observations["CHM01"].raw["SUBTYP"] == "ICHLOR"
        # Missing SUBTYP stays missing (not None) through the model round-trip.
        assert "SUBTYP" not in observations["CHM04"].raw


def test_history_response_codes_do_not_alias_frames():
    observation = observe_history_frames(
        [{"messageID": "1", "response": {"a": [1]}}], message_id="1"
    )
    code = observation.response_codes[0]
    assert isinstance(code, dict)
    code["a"].append(9)
    assert observation.frames[0]["response"] == {"a": [1]}
