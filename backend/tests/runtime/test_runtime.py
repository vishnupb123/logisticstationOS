"""Live runtime sessions + Station Assistant chat (HTTP and in-process)."""

import time

import pytest

from app.runtime.chat import StationAssistant, parse
from app.runtime.session import SessionManager
from app.simulation.station_ops.plan import build_preset


@pytest.mark.parametrize(
    ("msg", "intent"),
    [
        ("status", "summary"),
        ("what's at risk?", "risks"),
        ("how is stow wip", "explain"),  # v2: a computed Stow WIP analysis
        ("fix stow WIP", "fix_wip"),
        ("protect OTD", "protect_otd"),
        ("protect DEA from rollover", "protect_dea"),
        ("prioritise R-12", "action"),
        ("move R-031 to the next wave", "action"),
        ("notify late drivers", "action"),
        ("VET 3 stowers", "action"),
        ("simulate a jam on line 2 for 20 min", "action"),
        ("what if we vet 4 stowers", "what_if"),
        ("where is R-045?", "route_status"),
        ("late trucks", "linehauls"),
        ("pause", "control"),
        ("approve all", "approve"),
        ("plan for tomorrow", "tomorrow"),
        ("any misstaged carts?", "floor"),
        ("VSA status", "yard"),
        ("restage R-12", "action"),
        ("check ferry", "action"),
        ("offer VET to 3", "action"),
    ],
)
def test_intent_parser(msg, intent):
    assert parse(msg)[0] == intent


@pytest.fixture
def session():
    mgr = SessionManager()
    s = mgr.create(config=build_preset("induct_line_outage", 1), speed=60)
    yield s
    mgr.stop_all()


def _wait_minute(s, minute, timeout=30):
    end = time.time() + timeout
    while s.twin.now_minute < minute and time.time() < end:
        time.sleep(0.1)


def test_session_advances_and_exposes_every_view(session):
    _wait_minute(session, 200)
    state = session.state()
    assert state["snapshot"]["minute"] >= 200
    assert {"dispatch", "associates", "high_value", "labor_plan"} <= set(state["views"])
    assert state["agents"]["mode"] == "autopilot"


def test_chat_answers_and_acts_on_the_live_station(session):
    _wait_minute(session, 200)
    bot = StationAssistant(session)
    assert "DEA" in bot.handle("status").reply
    # v2.3: moving people is physical — chat issues a floor instruction
    r = bot.handle("move 1 problem solve to stow")
    assert r.intent == "action" and r.actions[0]["floor"] and "FL-" in r.actions[0]["effect"]
    assert "floor instruction" in r.reply
    r = bot.handle("simulate a jam on line 2 for 20 min")
    assert "L2 jammed" in r.reply
    r = bot.handle("what if we vet 2 stowers")
    assert r.intent == "what_if" and "not applied" in r.reply
    r = bot.handle("pause")
    assert session.paused
    assert len(session.chat_history) == 10


def test_advise_mode_recommendations_can_be_approved(session):
    session.control(mode="advise")
    _wait_minute(session, 260)
    end = time.time() + 30
    while not [a for a in session.loop.actions if a.status == "pending"] and time.time() < end:
        time.sleep(0.2)
    pending = [a for a in session.loop.actions if a.status == "pending"]
    assert pending
    a = session.approve(pending[0].id)
    # v2.3: the physical part of an approved recommendation waits for the floor
    assert a.status == ("on_floor" if a.floor_tasks else "applied")
    for t in a.floor_tasks:
        session.floor_done(t)
    session.state()
    assert a.status == "applied"
    with pytest.raises(ValueError):
        session.approve(pending[0].id)


def test_runtime_http_api(client):
    created = client.post(
        "/runtime/sessions", json={"preset": "dispatch_disruption", "seed": 4, "speed": 60}
    ).json()
    sid = created["id"]
    try:
        time.sleep(1.5)
        st = client.get(f"/runtime/sessions/{sid}/state").json()
        assert st["session"]["id"] == sid and st["snapshot"]["scenario"] == "dispatch_disruption"
        r = client.post(
            f"/runtime/sessions/{sid}/actions", json={"kind": "notify_drivers", "target": "all"}
        )
        assert r.status_code == 200 and "notified" in r.json()["effect"]
        bad = client.post(
            f"/runtime/sessions/{sid}/actions", json={"kind": "add_stowers", "amount": 99}
        )
        assert bad.status_code == 422
        chat = client.post(f"/runtime/sessions/{sid}/chat", json={"message": "late drivers"}).json()
        assert chat["intent"] == "drivers"
        assert (
            client.get(f"/runtime/sessions/{sid}/search", params={"q": "R-001"}).json()["kind"]
            == "container"
        )
        assert client.post(f"/runtime/sessions/{sid}/control", json={"paused": True}).json()[
            "paused"
        ]
        assert (
            client.post(f"/runtime/sessions/{sid}/recommendations/999/approve").status_code == 409
        )
        assert client.get("/runtime/sessions/nope/state").status_code == 404
        assert client.post("/runtime/sessions", json={"preset": "../x"}).status_code == 404
    finally:
        from app.runtime.session import manager

        manager.stop_all()


def test_new_runtime_endpoints_and_chat(client):
    r = client.post(
        "/runtime/sessions",
        json={"preset": "normal_day", "seed": 2, "mode": "observe", "speed": 60},
    )
    assert r.status_code == 200
    m = client.get("/runtime/sessions/default/map").json()
    assert m["roads"] and m["river"] and m["zones"]
    deadline = time.time() + 60
    while time.time() < deadline:
        st = client.get("/runtime/sessions/default/state").json()
        if st["snapshot"]["clock"] >= "10:30":
            break
        time.sleep(0.5)
    v = st["views"]
    for key in ("yard", "staging_floor", "aisle_plan", "notifications", "closeout"):
        assert key in v
    drv = v["dispatch"]["drivers"][0]["driver_id"]
    assert client.get(f"/runtime/sessions/default/drivers/{drv}/path").status_code == 200
    assert client.get("/runtime/sessions/default/drivers/NOPE/path").status_code == 404
    items = v["notifications"]["items"]
    if items:
        nid = items[0]["id"]
        assert client.post(f"/runtime/sessions/default/notifications/{nid}/ack").json()["ack"]
    assert (
        "acked"
        in client.post(
            "/runtime/sessions/default/notifications/ack-all", json={"audience": "all"}
        ).json()
    )
    reply = client.post("/runtime/sessions/default/chat", json={"message": "VSA status"}).json()
    assert reply["intent"] == "yard" and "marshal" in reply["reply"]
    bad = client.post("/runtime/sessions/default/actions", json={"kind": "offer_vet", "amount": 99})
    assert bad.status_code == 422
