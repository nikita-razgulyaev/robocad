"""Command layer behaviour: atomic failures, steps, undo, locks, stop, stale, dry-run, refs."""

import pytest

from robocad.session.session import Session
from tests.conftest import build_plate
from tests.spec_runner import rpc


def code(response: dict) -> str:
    return response["error"]["data"]["code"]


def test_failed_command_changes_nothing(session: Session) -> None:
    build_plate(session)
    rev = session.rev
    before = session.model.snapshot()
    response = rpc(
        session,
        "feature.hole",
        {"face": "Plate.face(top)", "at": ["500 mm", "15 mm"], "diameter": "3 mm"},
    )
    assert code(response) == "E_INVALID_PARAM"
    assert session.rev == rev and session.model.snapshot() == before


def test_param_cycle_rolls_back(session: Session) -> None:
    build_plate(session)
    rpc(session, "param.create", {"name": "a", "expr": "1 mm"})
    response = rpc(session, "param.set", {"name": "a", "expr": "plate_w + a"})
    assert code(response) in {"E_PARAM_CYCLE", "E_INVALID_PARAM"}
    assert session.model.find_param("a")["expr"] == "1 mm"


def test_ambiguous_selector_lists_candidates_and_hint(session: Session) -> None:
    build_plate(session)
    response = rpc(
        session,
        "feature.hole",
        {"face": "Plate.face(plane)", "at": ["1 mm", "1 mm"], "diameter": "2 mm"},
    )
    data = response["error"]["data"]
    assert data["code"] == "E_REF_AMBIGUOUS"
    assert 1 < len(data["candidates"]) <= 5 and data["hint"]


def test_unresolved_selector(session: Session) -> None:
    build_plate(session)
    response = rpc(
        session, "scene.measure", {"a": "Plate.face(area>99999)", "b": "Plate.face(top)"}
    )
    assert code(response) == "E_REF_UNRESOLVED"


def test_handles_are_transient(session: Session) -> None:
    build_plate(session)
    handle = rpc(session, "scene.query", {"selector": "Plate.face(top)", "data": True})["result"][
        "data"
    ]["matches"][0]["h"]
    assert "result" in rpc(session, "scene.measure", {"a": handle, "b": "Plate.face(bottom)"})
    rpc(session, "param.set", {"name": "plate_w", "expr": "41 mm"})
    assert (
        code(rpc(session, "scene.measure", {"a": handle, "b": "Plate.face(bottom)"}))
        == "E_REF_UNRESOLVED"
    )


def test_measure_plane_gap(session: Session) -> None:
    build_plate(session)
    text = rpc(session, "scene.measure", {"a": "Plate.face(top)", "b": "Plate.face(bottom)"})[
        "result"
    ]["text"]
    assert "plane_gap=5" in text and "angle=180" in text


def test_steps_and_undo(session: Session) -> None:
    rpc(session, "session.begin_step", {"title": "plate"})
    build_plate(session)
    rpc(session, "session.end_step")
    assert session.model.parts
    rpc(session, "session.undo_step")
    assert not session.model.parts and not session.model.params


def test_implicit_step_undo_per_command(session: Session) -> None:
    build_plate(session)
    rpc(session, "session.undo_step")  # undoes only the hole
    vol = rpc(session, "scene.get", {"id": "Plate", "data": True})["result"]["data"]["vol"]
    assert vol == pytest.approx(6000.0)


def test_dry_run_changes_nothing(session: Session) -> None:
    build_plate(session)
    rev = session.rev
    response = rpc(session, "param.set", {"name": "plate_w", "expr": "60 mm", "dry_run": True})
    assert "dry_run" in response["result"]["text"]
    assert session.rev == rev and session.model.find_param("plate_w")["expr"] == "40 mm"


def test_expect_rev_stale(session: Session) -> None:
    build_plate(session)
    response = rpc(
        session, "param.set", {"name": "plate_w", "expr": "45 mm"}, actor="ai:a", expect_rev=1
    )
    assert code(response) == "E_STALE"


def test_locks_block_ai_but_not_human(session: Session) -> None:
    build_plate(session)
    assert "result" in rpc(session, "session.lock", {"id": "plate_w"}, actor="human")
    assert (
        code(rpc(session, "param.set", {"name": "plate_w", "expr": "50 mm"}, actor="ai:a"))
        == "E_LOCKED"
    )
    assert "result" in rpc(
        session, "param.set", {"name": "plate_w", "expr": "50 mm"}, actor="human"
    )
    assert code(rpc(session, "session.unlock", {"id": "plate_w"}, actor="ai:a")) == "E_LOCKED"


def test_locked_body_blocks_ai_hole(session: Session) -> None:
    build_plate(session)
    rpc(session, "session.lock", {"id": "Plate"})
    response = rpc(
        session,
        "feature.hole",
        {"face": "Plate.face(top)", "at": ["5 mm", "5 mm"], "diameter": "2 mm"},
        actor="ai:a",
    )
    assert code(response) == "E_LOCKED"


def test_stop_say_resume_flow(session: Session) -> None:
    build_plate(session)
    rpc(session, "session.stop")
    ai = rpc(session, "param.set", {"name": "plate_w", "expr": "42 mm"}, actor="ai:a")
    assert code(ai) == "E_STOPPED" and ai["error"]["_hdr"]["stop"] is True
    rpc(session, "session.say", {"text": "use 3.4 mm holes"})
    header = rpc(session, "session.status")["result"]["_hdr"]
    assert header["msgs"] == 1
    messages = rpc(session, "session.messages", {"data": True})["result"]
    assert messages["data"]["messages"] == ["use 3.4 mm holes"] and messages["_hdr"]["msgs"] == 0
    assert code(rpc(session, "session.resume", actor="ai:a")) == "E_STOPPED"
    rpc(session, "session.resume")
    assert "result" in rpc(session, "param.set", {"name": "plate_w", "expr": "42 mm"}, actor="ai:a")


def test_changes_since_includes_human_edits(session: Session) -> None:
    build_plate(session)
    rev = session.rev
    rpc(session, "param.set", {"name": "plate_w", "expr": "44 mm"}, actor="human")
    text = rpc(session, "changes.since", {"rev": rev})["result"]["text"]
    assert "~param plate_w 40 mm->44 mm (human)" in text


def test_unknown_method_and_invalid_params(session: Session) -> None:
    assert rpc(session, "nope.nothing")["error"]["code"] == -32601
    assert code(rpc(session, "param.create", {"name": "x"})) == "E_INVALID_PARAM"
    assert (
        code(rpc(session, "param.create", {"name": "x", "expr": "1", "bogus": 1}))
        == "E_INVALID_PARAM"
    )


def test_delete_with_dependents_is_refused(session: Session) -> None:
    build_plate(session)
    response = rpc(session, "feature.delete", {"feature": "Plate"})
    assert code(response) == "E_RECOMPUTE_FAILED"
    assert "Plate" in session.result.builds


def test_named_ref_survives_edits(session: Session) -> None:
    build_plate(session)
    assert "result" in rpc(
        session, "feature.name_ref", {"selector": "Plate.face(top)", "name": "mount_face"}
    )
    rpc(session, "param.set", {"name": "plate_w", "expr": "60 mm"})
    text = rpc(session, "scene.query", {"selector": "Plate.mount_face"})["result"]["text"]
    assert "planar z=5" in text


def test_planned_commands_say_not_supported(session: Session) -> None:
    response = rpc(session, "feature.revolve", {"anything": 1})
    assert code(response) == "E_NOT_SUPPORTED"


def test_api_describe_is_compact(session: Session) -> None:
    text = rpc(session, "api.describe", {"prefix": "feature.extrude"})["result"]["text"]
    assert text.startswith("feature.extrude(profile:str") and "mode:new|join|cut" in text


def test_extrude_join_and_cut(session: Session) -> None:
    build_plate(session)
    rpc(session, "sketch.create", {"name": "boss_sketch", "plane": "XY"})
    rpc(
        session,
        "sketch.add",
        {"sketch": "boss_sketch", "entities": [{"t": "circle", "c": [20, 15], "d": "10 mm"}]},
    )
    response = rpc(
        session, "feature.extrude", {"profile": "boss_sketch", "distance": "3 mm", "mode": "join"}
    )
    assert "result" in response, response
    vol = rpc(session, "scene.get", {"id": "Plate", "data": True})["result"]["data"]["vol"]
    # the boss (z 0..3) lies inside the plate; it only refills the hole's lower 3 mm
    assert vol == pytest.approx(6000.0 - 3.14159265 * 1.6**2 * 2, abs=0.01)
