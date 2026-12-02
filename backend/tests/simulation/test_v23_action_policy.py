"""v2.3: who does what (action policy), floor instructions, chat goals that only
recommend, associate performance, the station calculators and the shift plan
(approval + PDF)."""

import time
from datetime import date
from typing import get_args

from fastapi.testclient import TestClient

from app.agents.station_ops.loop import StationOpsAgentLoop, execute
from app.agents.station_ops.mitigations import AUTONOMOUS_KINDS, candidates_for
from app.main import app
from app.simulation.station_ops import action_policy as ap
from app.simulation.station_ops import associates as people
from app.simulation.station_ops import calculators as calc
from app.simulation.station_ops.model import ActionKind, Intervention, StationOpsTwin
from app.simulation.station_ops.plan import build_preset
from app.simulation.station_ops.snapshot import build_snapshot

D = date(2026, 12, 2)


def _twin(preset="normal_day", seed=2, minute=300.0) -> StationOpsTwin:
    tw = StationOpsTwin(build_preset(preset, seed, D))
    tw.run_until(minute)
    return tw


def _agent_applied(tw) -> list[dict]:
    """Actions applied to the twin by agents, excluding the automatic kinds."""
    return [
        a
        for a in tw.applied
        if a["source"].startswith("agent") and a["source"] != "agent_autonomous"
    ]


# --- the policy itself ---------------------------------------------------------------------


def test_every_action_has_exactly_one_class():
    for kind in get_args(ActionKind):
        assert ap.action_class(kind) in ("auto", "system", "floor"), kind
    # only messages and StationOS's own data upkeep go without approval
    assert AUTONOMOUS_KINDS == {
        "notify_drivers",
        "notify_swipe_finish",
        "refresh_truckfile",
        "watch_trip",
    }
    for k in ("move_associates", "swap_associates", "induct_mix", "pace_induct", "pause_belt"):
        assert ap.is_floor(k) and ap.describe(k)["steps"], k
    for k in ("offer_vet", "offer_vto", "post_opportunity", "rerun_rotation", "approve_plan"):
        assert ap.action_class(k) == "system" and ap.describe(k)["needs_approval"], k
    rows = ap.table()
    assert [r["class"] for r in rows] == sorted(
        (r["class"] for r in rows), key=["auto", "system", "floor"].index
    )


# --- floor instructions ---------------------------------------------------------------------


def test_floor_instruction_changes_the_record_only_when_done_on_the_floor():
    tw = _twin(minute=260)
    assert tw.induct_mix == "regular"
    eff = execute(
        tw,
        Intervention(kind="induct_mix", target="smalls"),
        source="ui",
        requested_by="supervisor",
    )
    assert eff.startswith("floor instruction FL-")
    task = tw.floor_tasks.items[-1]
    assert task["status"] == "to_do" and task["steps"]
    tw.run_until(270)
    assert tw.induct_mix == "regular"  # a button cannot load smalls
    wi = tw.work_items.by_id(task["work_item"])
    assert wi["kind"] == "floor_action" and wi["state"] == "pending"
    tw.floor_tasks.complete(task["id"], "supervisor")
    assert tw.induct_mix == "smalls"  # done on the floor → the record reflects it
    assert tw.work_items.by_id(task["work_item"])["state"] == "done"
    assert task["verify"]["result"] == "waiting" and task["verify"]["metric"] == "induct_fph"
    tw.run_until(270 + ap.VERIFY_AFTER_MINUTES + 6)
    assert task["verify"]["result"] in ("seen", "not_seen")
    assert task["verify"]["after"] is not None


def test_an_instruction_nobody_carries_out_expires_without_changing_anything():
    tw = _twin(minute=260)
    execute(tw, Intervention(kind="pace_induct", target="slow"), source="ui", requested_by="sup")
    task = tw.floor_tasks.items[-1]
    tw.run_until(260 + 40)
    assert task["status"] == "expired"
    assert tw.induct_pace == 1.0
    assert not any(a["kind"] == "pace_induct" for a in tw.applied)


def test_autopilot_floor_actions_take_effect_after_the_floor_lag():
    tw = _twin(minute=260)
    execute(
        tw,
        Intervention(kind="induct_mix", target="smalls"),
        source="agent_autopilot",
        requested_by="agent",
        simulate_floor=True,
    )
    tw.run_until(260 + ap.floor_lag("induct_mix") - 0.5)
    assert tw.induct_mix == "regular"
    tw.run_until(260 + ap.floor_lag("induct_mix") + 1)
    assert tw.induct_mix == "smalls"
    assert tw.floor_tasks.items[-1]["done_by"].startswith("simulated floor team")


# --- chat goals recommend, never apply -------------------------------------------------------


def test_fix_stow_wip_goal_is_a_recommendation_in_every_mode():
    for mode in ("advise", "autopilot"):
        tw = _twin(minute=300)
        loop = StationOpsAgentLoop(mode, futures=1)
        before = len(_agent_applied(tw))
        a = loop.handle_goal(tw, "stow_wip_below_band", "fix stow WIP (chat)")
        assert a.from_chat and a.kind == "goal"
        assert a.status in ("pending", "held"), a.status
        assert not a.applied
        assert len(_agent_applied(tw)) == before
        assert not tw.floor_tasks.items  # nothing issued until a person approves


def test_stow_wip_options_name_the_people():
    tw = _twin(minute=420)
    cands = candidates_for("stow_wip_below_band", tw, source="t")
    names = [c.name for c in cands]
    moves = [n for n in names if n.startswith("Move")]
    assert moves and all("(assoc" in n for n in moves)
    swap = [c for c in cands if c.interventions[0].kind == "swap_associates"]
    assert swap, names
    iv = swap[0].interventions[0]
    slow, rep = tw.assoc_by_login(iv.params["out"]), tw.assoc_by_login(iv.params["in"])
    assert slow.role == "induct" and rep.role != "induct"
    # physical actions are simulated as taking effect after the floor lag
    assert iv.at_minute == tw.now_minute + ap.floor_lag("swap_associates") > tw.now_minute
    # and the swap really puts the faster person on the belt
    line = slow.line
    eff = tw.apply(iv.model_copy(update={"at_minute": tw.now_minute}))["effect"]
    assert not eff.startswith("no-op"), eff
    assert rep.role == "induct" and rep.line == line and slow.role != "induct"


def test_the_replacement_is_faster_like_for_like():
    tw = _twin(minute=420)
    slow = people.slowest_inductor(tw)
    rep = people.best_replacement(tw, slow)
    assert rep is not None
    assert rep["hist_uph"] >= max(slow["uph"], slow["hist_uph"]) * (1 + people.SWAP_MIN_GAIN)


# --- associate performance -------------------------------------------------------------------


def test_associate_performance_history_status_and_current_shift():
    tw = _twin(minute=420)
    v = people.view(tw)
    assert len(v["rows"]) == len(tw.assocs)
    assert sum(v["status_counts"].values()) == len(tw.assocs)
    r = next(x for x in v["rows"] if x["status"] == "on_floor" and x["this_shift"])
    assert r["history"] and r["history_shifts"] >= 1
    d = people.detail(tw, r["associate"])
    assert d["shifts"] == people.detail(tw, r["associate"])["shifts"]  # stable (display hash)
    assert all(s["uph"] > 0 for s in d["shifts"])
    absent = [a for a in tw.assocs if not a.present]
    for a in absent:
        assert people.status_today(tw, a) in ("absent", "vto")
    assert "never used for automated ranking" in v["governance"].lower()


# --- calculators ------------------------------------------------------------------------------


def test_tph_calculator_reproduces_the_owner_sheet_arithmetic():
    out = calc.tph_calc(
        calc.TphIn(
            volume=18500,
            sort_window_hours=6.1666667,
            automated_share=0.65,
            tasks=[
                calc.TaskRate(task="Loader", rate=1200),
                calc.TaskRate(task="Automated stow", rate=359, share="automated"),
            ],
            staff=[
                calc.StaffRow(group="Sort", staff=17, hours_each=10),
                calc.StaffRow(group="Sort sups", staff=2, hours_each=10, direct=False),
                calc.StaffRow(group="Pick", staff=8, hours_each=4),
                calc.StaffRow(group="Pick sups", staff=2, hours_each=10, direct=False),
                calc.StaffRow(group="PM", staff=2, hours_each=10, direct=False),
                calc.StaffRow(group="Support", staff=1, hours_each=8, direct=False),
            ],
            vet_vto_hours=6.5,
            targets={"Last week": 60.97, "Goal": 73.11},
        )
    )
    loader, auto = out["tasks"]
    assert loader["hc"] == 2.5 and loader["hc_required"] == 3
    assert auto["hc"] == 5.43 and auto["hc_required"] == 6
    assert out["total_hours"] == 276.5
    assert out["tph"] == 66.91
    bridge = {t["name"]: t["hours_to_bridge"] for t in out["targets"]}
    assert bridge == {"Last week": 26.93, "Goal": -23.46}


def test_pick_headcount_and_progress_calculators():
    hc = calc.pick_hc_calc(
        calc.PickHcIn(
            volume=18500,
            routes=106,
            rct_minutes=14,
            pick_window_minutes=100,
            traffic_controllers=8,
            on_site=17,
        )
    )
    assert hc["pick_heads"] == 14.84 and hc["total_heads_required"] == 23
    assert hc["gap"] == -6 and hc["advice"] == "VET needed for 6"
    ok = calc.progress_calc(
        calc.ProgressIn(staging_hc=11, minutes_remaining=25, pick_lists=10, rct_minutes=13)
    )
    assert ok["capacity_minutes"] == 275 and ok["required_minutes"] == 130
    assert ok["difference_minutes"] == 145 and not ok["at_risk"]
    assert ok["routes_ahead"] == 11.2 and ok["routes_at_risk"] == 0
    bad = calc.progress_calc(
        calc.ProgressIn(staging_hc=4, minutes_remaining=20, pick_lists=10, rct_minutes=13)
    )
    assert bad["at_risk"] and bad["routes_at_risk"] == 4 and bad["heads_needed"] == 7


def test_calculator_defaults_come_from_the_live_day():
    tw = _twin(minute=420)
    d = calc.defaults(tw)
    assert d["tph"]["volume"] > 0 and d["pick_hc"]["routes"] == len(tw.routes)
    calc.tph_calc(calc.TphIn(**d["tph"]))
    calc.pick_hc_calc(calc.PickHcIn(**d["pick_hc"]))
    waves = d["progress"]
    assert waves and all("at_risk" in w for w in waves)
    # cumulative: a later wave carries every earlier wave's unstaged routes
    assert [w["inputs"]["pick_lists"] for w in waves] == sorted(
        w["inputs"]["pick_lists"] for w in waves
    )


# --- end to end through the API ----------------------------------------------------------------


def test_v23_api_floor_flow_plan_approval_and_pdf():
    c = TestClient(app)
    r = c.post(
        "/runtime/sessions",
        json={"preset": "normal_day", "seed": 2, "mode": "advise", "speed": 0.25},
    )
    sid = r.json()["id"]
    c.post(f"/runtime/sessions/{sid}/control", json={"paused": True})
    assert c.post(f"/runtime/sessions/{sid}/seek", json={"minute": 260}).status_code == 200
    # a floor button issues an instruction, it does not change the record
    eff = c.post(
        f"/runtime/sessions/{sid}/actions", json={"kind": "induct_mix", "target": "smalls"}
    ).json()
    assert eff["floor"] and "FL-" in eff["effect"]
    st = c.get(f"/runtime/sessions/{sid}/state").json()
    ft = st["views"]["floor_tasks"]
    assert ft["summary"]["to_do"] == 1
    tid = ft["items"][0]["id"]
    wi = next(x for x in st["views"]["work_items_v2"]["items"] if x["kind"] == "floor_action")
    # marking the work item complete = done on the floor
    assert c.post(f"/runtime/sessions/{sid}/work-items/{wi['id']}/complete").status_code == 200
    ft = c.get(f"/runtime/sessions/{sid}/state").json()["views"]["floor_tasks"]
    assert next(t for t in ft["items"] if t["id"] == tid)["status"] == "done"
    assert c.post(f"/runtime/sessions/{sid}/floor-tasks/{tid}/done").status_code == 409
    assert c.post(f"/runtime/sessions/{sid}/floor-tasks/../done").status_code in (404, 422)
    # policy, people and calculators
    assert len(c.get("/runtime/action-policy").json()) >= 35
    ppl = c.get(f"/runtime/sessions/{sid}/associates").json()
    login = ppl["rows"][0]["associate"]
    assert c.get(f"/runtime/sessions/{sid}/associates/{login}").json()["shifts"]
    d = c.get(f"/runtime/sessions/{sid}/calculators").json()
    assert c.post("/runtime/calculators/tph", json=d["tph"]).json()["tph"] > 0
    assert c.post("/runtime/calculators/pick-headcount", json=d["pick_hc"]).status_code == 200
    assert (
        c.post(
            "/runtime/calculators/pick-progress",
            json={"staging_hc": 1, "minutes_remaining": 10, "pick_lists": 5, "rct_minutes": 0},
        ).status_code
        == 422
    )
    # tomorrow's plan: drafted, needs approval, downloadable as a PDF
    assert c.get(f"/runtime/sessions/{sid}/shift-plan.pdf").status_code == 409
    t = time.time()
    assert c.post(f"/runtime/sessions/{sid}/seek", json={"minute": 1150}).status_code == 200
    assert time.time() - t < 60
    sp = c.get(f"/runtime/sessions/{sid}/shift-plan").json()
    plan = sp["plan"]
    assert plan["status"] == "draft"
    assert {o["key"] for o in plan["options"]["options"]} == {"lean", "balanced", "safe"}
    assert all(o["tph"] and o["paid_hours"] > 0 for o in plan["options"]["options"])
    assert plan["options"]["recommended"] in ("lean", "balanced", "safe")
    assert sp["truckfile_refreshes"]  # the agents refreshed it on their own
    pdf = c.get(f"/runtime/sessions/{sid}/shift-plan.pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    assert "attachment" in pdf.headers["content-disposition"]
    assert c.post(f"/runtime/sessions/{sid}/shift-plan/approve").status_code == 200
    assert c.get(f"/runtime/sessions/{sid}/shift-plan").json()["plan"]["status"] == "approved"
    assert c.post(f"/runtime/sessions/{sid}/shift-plan/approve").status_code == 409


def test_vet_vto_offers_are_recommended_not_posted_by_the_plan():
    tw = StationOpsTwin(build_preset("normal_day", 2, D))
    tw.run_to_end()
    tw.run_until(1300)
    co = tw.closeout
    assert co.plan is not None
    assert not any(o.get("source") == "manager" for o in co.opportunities.items)
    hc = co.headcount_plan("check")
    assert "offers_recommended" in hc
    assert co.evaluate()["plan_approved"] is False


def test_agents_refresh_the_truckfile_hourly_without_approval():
    tw = _twin(minute=60)
    loop = StationOpsAgentLoop("advise", futures=1)
    for m in range(60, 300, 15):
        tw.run_until(m)
        loop.step(tw, build_snapshot(tw, 0))
    refreshes = [a for a in tw.applied if a["kind"] == "refresh_truckfile"]
    assert 3 <= len(refreshes) <= 5
    assert all(a["source"] == "agent_autonomous" for a in refreshes)
    # observe mode does nothing on its own
    tw2 = _twin(minute=60)
    loop2 = StationOpsAgentLoop("observe", futures=1)
    loop2.step(tw2, build_snapshot(tw2, 0))
    assert not any(a["kind"] == "refresh_truckfile" for a in tw2.applied)
