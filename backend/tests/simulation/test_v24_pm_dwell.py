"""v2.4: stow-buffered dwell & the bag locator, the PM shift (GTDR phases,
yard trucks, chores), the next-shift pack and the shift report PDF."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.simulation.station_ops.dwell import HAMPER
from app.simulation.station_ops.model import Intervention, StationOpsTwin
from app.simulation.station_ops.next_shift import next_shift_pdf, pack
from app.simulation.station_ops.plan import build_preset

D = date(2026, 12, 2)


@pytest.fixture(scope="module")
def day3():
    tw = StationOpsTwin(build_preset("normal_day", 3, D))
    tw.run_until(24 * 60)
    return tw


def test_fsaf_is_caught_by_the_bag_scan(day3):
    assert day3.counters["stower_fsaf"] > 0
    assert not any(p.misdivert_kind == "stower" for p in day3.pkgs)


def test_missing_only_after_an_hour_stow_buffered(day3):
    items = day3.dwell.items
    assert items, "seed 3 has handful slips"
    for r in items:
        assert r["flagged_minute"] - r["hamper_minute"] >= 60 - 0.01
    # without a search a slipped parcel leaves in the other route's bag
    assert all(r["status"] == "left_with_wrong_route" for r in items)
    assert day3.counters["wrong_route"] == day3.counters["handful_slips"]


def test_locator_ranks_the_true_bag_near_the_top():
    ranks = []
    for seed in range(1, 9):
        tw = StationOpsTwin(build_preset("normal_day", seed, D))
        tw.run_until(9 * 60 + 50)
        for r in tw.dwell.items:
            p = tw.pkgs[r["idx"]]
            if p.lost_route is None:
                continue
            loc = tw.dwell.locate(r)
            assert abs(sum(c["probability"] for c in tw.dwell.locate(r)["candidates"]) - 1) < 0.05
            bags = [c["bag"] for c in loc["candidates"]]
            ranks.append(bags.index(p.lost_bag) + 1 if p.lost_bag in bags else 99)
            assert loc["bags_in_aisle"] > 3 * loc["bags_to_80"]
    assert len(ranks) >= 8
    assert sum(r <= 5 for r in ranks) / len(ranks) >= 0.9
    assert sum(r <= 3 for r in ranks) / len(ranks) >= 0.7


def _first_missing(seed=3):
    tw = StationOpsTwin(build_preset("normal_day", seed, D))
    m = 300
    while not tw.dwell.open_items():
        m += 5
        tw.run_until(m)
    return tw, tw.dwell.open_items()[0]


def test_search_finds_the_parcel_or_reranks():
    tw, rec = _first_missing()
    p = tw.pkgs[rec["idx"]]
    wrong = [c["bag"] for c in tw.dwell.locate(rec)["candidates"] if c["bag"] != p.lost_bag][:1]
    eff = tw.apply(
        Intervention(kind="search_bags", target=rec["id"], params={"bags": wrong}, at_minute=0)
    )["effect"]
    assert "not in" in eff and rec["status"] == "not_found"
    assert all(c["bag"] not in wrong for c in tw.dwell.locate(rec)["candidates"])
    eff = tw.apply(
        Intervention(
            kind="search_bags", target=rec["id"], params={"bags": [p.lost_bag]}, at_minute=0
        )
    )["effect"]
    assert "found in bag" in eff
    assert rec["status"] == "found" and p.status == "stowed" and p.recovered == "bag_search"
    assert p.lost_route is None
    # a repeated search is a no-op
    assert tw.apply(
        Intervention(kind="search_bags", target=rec["id"], params={"bags": [HAMPER]}, at_minute=0)
    )["effect"].startswith("no-op")


def test_search_is_a_floor_action():
    from app.simulation.station_ops.action_policy import action_class

    assert action_class("search_bags") == "floor"


def test_gtdr_two_phases_in_the_right_order(day3):
    pm = day3.pm
    assert pm.trucks
    seen_out = False
    for tr in pm.trucks:
        for gid in tr["gtdr"]:
            g = day3.closeout.gtdr_by_id(gid)
            order = [ph["phase"] for ph in g["phases"]]
            if g["direction"].startswith("outbound"):
                assert order == ["inside", "outside"]
                seen_out = True
            else:
                assert order == ["outside", "inside"]
            if all(ph["status"] == "done" for ph in g["phases"]):
                a, b = (ph["done_clock"] for ph in g["phases"])
                assert a <= b
                assert g["status"] in ("open", "drafted", "filed")
            else:
                assert g["status"] == "in_progress"
    assert seen_out


def test_pm_associate_chores_and_leaders(day3):
    v = day3.pm.view()
    keys = {c["key"] for c in v["chores"]}
    assert {"reopen_bag_locations", "refill_bags", "clear_pallets", "cardboard"} <= keys
    reopen = next(c for c in v["chores"] if c["key"] == "reopen_bag_locations")
    assert reopen["total"] > 0 and reopen["done"] > 0
    night = next(sh for sh in v["leaders"] if sh["shift"].startswith("Night"))
    assert night["supervisors"] >= 2 and night["managers"] >= 1
    pm_sh = next(sh for sh in v["leaders"] if sh["shift"] == "PM associate")
    assert pm_sh["associates"] == 1 and pm_sh["start"] == "10:00"
    assert v["handover"] and not v["outstanding"]
    assert {t["type"] for t in v["trucks"]} >= {"pallet_truck"}


def test_next_day_trucks_arrive_early_and_count_as_on_floor(day3):
    co = day3.closeout
    early = [t for t in co.trips if t.get("arrived_early")]
    assert early
    ofd = co.known_ofd()
    assert ofd["already_on_floor"] == day3.pm.on_floor_for_tomorrow()
    cfg = co.next_day_config()
    ids = {t["trip_id"] for t in early}
    for lh in cfg.linehauls:
        if lh.trip_id in ids:
            assert lh.planned_arrival_minute < cfg.induct.start_minute
            assert lh.delay_minutes == 0 and not lh.cancelled


def test_final_truckfile_runs_the_plan_at_once():
    tw = StationOpsTwin(build_preset("normal_day", 2, D))
    tw.run_until(15 * 60)
    while tw.closeout.final_published_at is None:
        tw.run_until(tw.now_minute + 5)
    assert tw.closeout.plan is not None
    assert tw.closeout.plan_history[0]["label"] == "final truckfile"
    assert tw.closeout.plan["status"] == "draft"


def test_next_shift_pack(day3):
    p = pack(day3)
    assert p["ready"]
    assert p["calculators"]["tph"]["result"]["tph"] > 0
    assert p["calculators"]["progress"]
    sev = [r["severity"] for r in p["risks"]]
    order = {"high": 0, "medium": 1, "low": 2}
    assert sev == sorted(sev, key=order.get)
    assert all(r["mitigation"] for r in p["risks"])
    v = p["volume"]
    assert v["already_on_floor"] + v["arrived_on_trailer"] > 0
    assert next_shift_pdf(day3)[:4] == b"%PDF"


def test_v24_api():
    c = TestClient(app)
    sid = c.post(
        "/runtime/sessions", json={"preset": "normal_day", "seed": 3, "mode": "advise"}
    ).json()["id"]
    c.post(f"/runtime/sessions/{sid}/control", json={"paused": True})
    assert c.get(f"/runtime/sessions/{sid}/next-shift.pdf").status_code == 409
    assert c.post(f"/runtime/sessions/{sid}/seek", json={"minute": 400}).status_code == 200
    mp = c.get(f"/runtime/sessions/{sid}/missing-parcels").json()
    assert mp["items"] and mp["items"][-1]["locator"]["candidates"]
    mid = mp["items"][-1]["id"]
    r = c.post(f"/runtime/sessions/{sid}/missing-parcels/{mid}/search", json={"bags": []})
    assert r.status_code == 200 and r.json()["floor"]
    # a second search while the first waits on the floor is refused
    again = c.post(f"/runtime/sessions/{sid}/missing-parcels/{mid}/search", json={"bags": []})
    assert again.status_code == 409
    mp = c.get(f"/runtime/sessions/{sid}/missing-parcels").json()
    row = next(x for x in mp["items"] if x["id"] == mid)
    assert row["status"] == "searching" and row["search_task"].startswith("FL-")
    assert c.post(
        f"/runtime/sessions/{sid}/missing-parcels/{mid}/search", json={"bags": ["Z99-9Z/1"]}
    ).status_code in (409, 422)
    assert (
        c.post(
            f"/runtime/sessions/{sid}/missing-parcels/MP-9999/search", json={"bags": []}
        ).status_code
        == 404
    )
    assert (
        c.post(
            f"/runtime/sessions/{sid}/missing-parcels/{mid}/search", json={"bags": ["../x"]}
        ).status_code
        == 422
    )
    assert c.get(f"/runtime/sessions/{sid}/pm-shift").json()["leaders"]
    assert c.post(f"/runtime/sessions/{sid}/seek", json={"minute": 1380}).status_code == 200
    assert c.get(f"/runtime/sessions/{sid}/next-shift").json()["ready"]
    for path in ("next-shift.pdf", "report.pdf"):
        r = c.get(f"/runtime/sessions/{sid}/{path}")
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        assert "attachment" in r.headers["content-disposition"]
    c.delete(f"/runtime/sessions/{sid}")
