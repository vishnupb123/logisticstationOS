"""Stow-buffered dwell and the missing-parcel bag locator (v2.4).

How a parcel goes missing (owner-described, 2026-12-02): an inducted parcel
rides the belt, its label is read, and it drops into its aisle's hamper —
status **stow buffered**. A stower takes parcels from the hamper, scans each
label and then the bag; only then is it **stowed**. A wrong-bag scan is
caught (an FSAF for the stower, who re-scans the correct bag). But a small
parcel can stick between the fingers and drop, unscanned, into the bag of
the parcel being stowed. It stays "stow buffered" in the system; after
60 minutes it counts as missing, and today someone searches every bag in
that aisle set.

The locator: the missing parcel dropped into the hamper among a *cluster*
of others (their hamper-drop times are known) and was picked up in a
handful with some of them. Each cluster mate that was stowed *after* the
missing parcel reached the hamper names a bag the parcel could be in. Each
bag is weighted by how close its parcel was to the missing one in the
hamper (by drop order and time), so the most likely bags are searched
first. A small share stays on "still in the hamper / on the floor" — larger
when that hamper is backed up. The weights are a proposed heuristic,
checked against the twin's ground truth (tests), not a validated model.

The twin knows where the parcel really is (to simulate the search); the
locator never reads that — only hamper-drop times, stow times, stowers and
bags, which a station's scan data has.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

#: Cluster mates considered on each side of the missing parcel (hamper order).
WINDOW_RANK = 6
#: … and within this many minutes of its hamper drop.
WINDOW_MINUTES = 10.0
HAMPER = "HAMPER"


def _clock(minute: float) -> str:
    m = int(round(minute)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


class Dwell:
    def __init__(self, tw: StationOpsTwin):
        self.tw = tw
        #: aisle → package indices in hamper-drop order
        self.order: dict[str, list[int]] = defaultdict(list)
        self.pos: dict[int, int] = {}
        #: packages currently in a hamper (or believed to be): idx → hamper_at (s)
        self.watch: dict[int, float] = {}
        self.items: list[dict] = []
        self._by_pkg: dict[int, dict] = {}
        self._n = 0
        self._last_tick = -1e9
        #: stow buffered past the threshold in a backed-up hamper (not searched)
        self.backlog_over = 0

    # --- feed from the twin ----------------------------------------------------------------

    def dropped(self, pkg) -> None:
        aisle = self.tw.routes[pkg.route].aisle
        self.pos[pkg.idx] = len(self.order[aisle])
        self.order[aisle].append(pkg.idx)
        self.watch[pkg.idx] = pkg.hamper_at

    def stowed(self, pkg) -> None:
        self.watch.pop(pkg.idx, None)

    # --- detection -------------------------------------------------------------------------

    def tick(self) -> None:
        tw = self.tw
        now = tw.env.now
        if now - self._last_tick < 5 * 60:
            return
        self._last_tick = now
        lim = tw.config.settings.stow_buffered_missing_minutes * 60
        backlog = 0
        for idx, at in list(self.watch.items()):
            p = tw.pkgs[idx]
            if p.status != "pending_stow":
                self.watch.pop(idx, None)
                continue
            if now - at >= lim and idx not in self._by_pkg:
                if self._overtaken(p):
                    self._flag(p)
                else:
                    backlog += 1
        self.backlog_over = backlog
        for rec in self.items:
            if rec["status"] in ("missing", "searching", "not_found"):
                self._update(rec)

    def _overtaken(self, p) -> bool:
        """Parcels that dropped into the same hamper *after* it have been
        stowed: the hamper has moved past it, so it is really missing. If
        not, the hamper is just backed up — it is still waiting there (a stow
        WIP problem, not a search)."""
        tw = self.tw
        order = self.order[tw.routes[p.route].aisle]
        i = self.pos[p.idx]
        return any(tw.pkgs[j].stowed_at is not None for j in order[i + 1 : i + 31])

    def _flag(self, p) -> None:
        tw = self.tw
        self._n += 1
        r = tw.routes[p.route]
        rec = {
            "id": f"MP-{self._n:04d}",
            "idx": p.idx,
            "tracking_id": p.tracking_id,
            "size": p.size,
            "aisle": r.aisle,
            "route_id": r.route_id,
            "bag": r.zone,
            "hamper_minute": round(p.hamper_at / 60, 1),
            "hamper_clock": _clock(p.hamper_at / 60),
            "flagged_minute": round(tw.env.now / 60, 1),
            "flagged_clock": _clock(tw.env.now / 60),
            "status": "missing",
            "searched": [],
            "searches": [],
            "found_in": None,
            "resolved_clock": None,
            "resolution": None,
            "agent_action": None,
        }
        self.items.append(rec)
        self._by_pkg[p.idx] = rec
        tw.counters["parcels_missing"] += 1
        loc = self.locate(rec)
        top = loc["candidates"][:3]
        where = ", ".join(f"{c['bag']} ({c['probability']:.0%})" for c in top)
        tw.notify(
            "supervisor",
            "parcel_missing",
            "warning",
            f"Parcel missing in {r.aisle} — {p.tracking_id}",
            f"Stow buffered for 60+ min (hamper drop {rec['hamper_clock']}). Most likely in: "
            f"{where}. {loc['bags_to_80']} bag(s) cover 80 % vs {loc['bags_in_aisle']} bags in "
            "the aisle.",
            missing_id=rec["id"],
        )

    def _update(self, rec: dict) -> None:
        p = self.tw.pkgs[rec["idx"]]
        if p.status == "pending_stow":
            return
        now = _clock(self.tw.env.now / 60)
        if p.recovered == "bag_search":
            return  # resolved by search() itself
        if p.status == "wrong_route":
            rec["status"], rec["resolution"] = (
                "left_with_wrong_route",
                f"went out in the bag of {p.location} — the driver will return it",
            )
        elif p.status == "rolled_over":
            rec["status"], rec["resolution"] = "rolled_over", "still in the hamper at drain end"
        else:
            rec["status"], rec["resolution"] = (
                "stowed_late",
                "was still in the hamper — stowed late",
            )
        rec["resolved_clock"] = now

    # --- the locator ---------------------------------------------------------------------------

    def locate(self, rec: dict) -> dict:
        """Rank the bags the missing parcel is most likely in (observable data only)."""
        tw = self.tw
        x = tw.pkgs[rec["idx"]]
        aisle = rec["aisle"]
        order = self.order[aisle]
        i = self.pos[x.idx]
        hx = x.hamper_at
        bags: dict[str, dict] = {}
        lo, hi = max(0, i - WINDOW_RANK), min(len(order), i + WINDOW_RANK + 1)
        for j in range(lo, hi):
            if j == i:
                continue
            m = tw.pkgs[order[j]]
            if m.stowed_at is None or m.stowed_at < hx or m.location != aisle:
                continue  # stowed before the missing parcel reached the hamper
            if abs((m.hamper_at or 0) - hx) > WINDOW_MINUTES * 60:
                continue
            d = j - i
            # the parcel was picked up in a handful with the parcels just ahead of it
            w = math.exp(-(abs(d) - 1) / 1.5) * (1.0 if d < 0 else 0.35)
            w *= math.exp(-abs((m.hamper_at or 0) - hx) / 600)
            mr = tw.routes[m.route]
            b = bags.setdefault(
                m.bag or mr.zone,
                {
                    "bag": m.bag or mr.zone,
                    "route_id": mr.route_id,
                    "weight": 0.0,
                    "mates": 0,
                    "stowers": set(),
                    "last_stow": 0.0,
                },
            )
            b["weight"] += w
            b["mates"] += 1
            b["stowers"].add(m.stowed_by or "—")
            b["last_stow"] = max(b["last_stow"], m.stowed_at)
        searched = set(rec.get("searched", []))
        for k in list(bags):
            if k in searched:
                del bags[k]
        backed_up = tw.stow_q.aisle_len(aisle) > 0 and any(
            tw.pkgs[idx].status == "pending_stow"
            and tw.env.now - at > 45 * 60
            and idx != x.idx
            and tw.routes[tw.pkgs[idx].route].aisle == aisle
            for idx, at in list(self.watch.items())[:400]
        )
        prior = 0.5 if backed_up else 0.08
        total = sum(b["weight"] for b in bags.values())
        cands = []
        if total > 0:
            for b in bags.values():
                cands.append(
                    {
                        "bag": b["bag"],
                        "route_id": b["route_id"],
                        "probability": (1 - prior) * b["weight"] / total,
                        "cluster_parcels": b["mates"],
                        "stowed_by": sorted(b["stowers"]),
                        "last_stow_clock": _clock(b["last_stow"] / 60),
                    }
                )
        else:
            prior = 1.0
        if HAMPER not in searched:
            cands.append(
                {
                    "bag": HAMPER,
                    "route_id": None,
                    "probability": prior,
                    "cluster_parcels": 0,
                    "stowed_by": [],
                    "last_stow_clock": None,
                    "note": "still in the hamper or on the floor"
                    + (" (this hamper is backed up)" if backed_up else ""),
                }
            )
        norm = sum(c["probability"] for c in cands) or 1.0
        for c in cands:
            c["probability"] = round(c["probability"] / norm, 3)
        cands.sort(key=lambda c: (-c["probability"], c["bag"]))
        cum = 0.0
        to80 = None
        for k, c in enumerate(cands, 1):
            cum += c["probability"]
            c["cumulative"] = round(min(1.0, cum), 3)
            if to80 is None and cum >= 0.8:
                to80 = k
        ppb = tw.config.outbound.packages_per_bag
        in_aisle = sum(
            math.ceil(tw.route_stowed[r.idx] / ppb) for r in tw.routes if r.aisle == aisle
        )
        return {
            "id": rec["id"],
            "candidates": cands[:8],
            "bags_to_80": to80 or len(cands),
            "bags_in_aisle": in_aisle,
            "cluster_size": max(0, hi - lo - 1),
            "method": "Cluster mates: parcels that dropped into the same hamper within "
            f"±{WINDOW_RANK} places and {WINDOW_MINUTES:g} min of the missing one and were "
            "stowed after it arrived. Each names its bag, weighted by how close it was in the "
            "hamper (the parcels just ahead count most — a handful is grabbed together). "
            "Proposed heuristic.",
        }

    def recommended_bags(self, rec: dict, max_bags: int = 4) -> list[str]:
        loc = self.locate(rec)
        out = []
        for c in loc["candidates"]:
            if c["bag"] == HAMPER and out:
                continue
            out.append(c["bag"])
            if c["cumulative"] >= 0.8 or len(out) >= max_bags:
                break
        return out

    # --- the physical search (a floor action) ----------------------------------------------------

    def open_search(self, rec: dict) -> dict | None:
        """The search instruction still waiting on the floor for this parcel."""
        return next(
            (
                t
                for t in self.tw.floor_tasks.open_items()
                if t["kind"] == "search_bags" and t["intervention"].get("target") == rec["id"]
            ),
            None,
        )

    def valid_bags(self, rec: dict, bags: list[str]) -> list[str]:
        """Bags that are not in this parcel's aisle (or the hamper)."""
        zones = {r.zone for r in self.tw.routes if r.aisle == rec["aisle"]}
        return [b for b in bags if b != HAMPER and b.split("/")[0] not in zones]

    def by_id(self, missing_id: str) -> dict | None:
        return next((r for r in self.items if r["id"] == missing_id), None)

    def search(self, missing_id: str, bags: list[str], who: str) -> str:
        tw = self.tw
        rec = self.by_id(missing_id)
        if rec is None:
            return f"no-op: no missing parcel {missing_id}"
        if rec["status"] not in ("missing", "searching", "not_found"):
            return f"no-op: {missing_id} is already {rec['status'].replace('_', ' ')}"
        bags = [b for b in bags if b][:12] or self.recommended_bags(rec)
        p = tw.pkgs[rec["idx"]]
        truth = None
        if p.status == "pending_stow":
            truth = p.lost_bag if p.lost_route is not None else HAMPER
        now = tw.env.now
        rec["searched"] = sorted(set(rec["searched"]) | set(bags))
        rec["searches"].append({"clock": _clock(now / 60), "bags": bags, "by": who})
        if truth is not None and truth in bags:
            rec["found_in"] = truth
            rec["resolved_clock"] = _clock(now / 60)
            tw.counters["parcels_found_by_search"] += 1
            if truth == HAMPER:
                rec["status"], rec["resolution"] = "found", "found in the hamper — stow it next"
                return f"{missing_id}: found in the hamper / on the floor"
            rec["status"] = "found"
            rec["resolution"] = f"found in bag {truth} (search #{len(rec['searches'])})"
            p.recovered = "bag_search"
            p.lost_route = p.lost_bag = None
            self.watch.pop(p.idx, None)
            route = tw.routes[p.route]
            if tw.pick_started and route.status not in ("not_ready", "ready"):
                tw._late_to_route(p)
            else:
                tw._stowed(p, route.aisle)
            return f"{missing_id}: found in bag {truth} and stowed in its own bag"
        rec["status"] = "not_found"
        rec["resolution"] = f"not in {', '.join(bags)} — next most likely bags re-ranked"
        return f"{missing_id}: not in {len(bags)} searched bag(s); re-ranked"

    # --- views ---------------------------------------------------------------------------------

    def open_items(self) -> list[dict]:
        return [r for r in self.items if r["status"] in ("missing", "searching", "not_found")]

    def view(self) -> dict:
        tw = self.tw
        lim = tw.config.settings.stow_buffered_missing_minutes
        now = tw.env.now
        buffered = [(idx, at) for idx, at in self.watch.items() if idx not in self._by_pkg]
        ages = sorted(((now - at) / 60 for _, at in buffered), reverse=True)
        by_aisle: dict[str, dict] = {}
        for idx, at in buffered:
            a = tw.routes[tw.pkgs[idx].route].aisle
            row = by_aisle.setdefault(a, {"aisle": a, "stow_buffered": 0, "oldest_minutes": 0.0})
            row["stow_buffered"] += 1
            row["oldest_minutes"] = max(row["oldest_minutes"], round((now - at) / 60, 1))
        items = []
        for r in reversed(self.items):
            row = {k: v for k, v in r.items() if k != "idx"}
            if r["status"] in ("missing", "searching", "not_found"):
                task = self.open_search(r)
                row["status"] = "searching" if task else r["status"]
                row["search_task"] = task["id"] if task else None
                row["locator"] = self.locate(r)
                row["recommended_bags"] = self.recommended_bags(r)
            items.append(row)
        found = [r for r in self.items if r["status"] == "found"]
        return {
            "threshold_minutes": lim,
            "stow_buffered_now": len(buffered),
            "near_threshold": sum(1 for a in ages if lim * 0.75 <= a < lim),
            "over_threshold_backlog": self.backlog_over,
            "oldest_minutes": round(ages[0], 1) if ages else 0.0,
            "by_aisle": sorted(by_aisle.values(), key=lambda r: -r["oldest_minutes"])[:20],
            "items": items,
            "summary": {
                "missing_open": len(self.open_items()),
                "flagged": len(self.items),
                "found": len(found),
                "found_first_search": sum(1 for r in found if len(r["searches"]) == 1),
                "stowed_late": sum(1 for r in self.items if r["status"] == "stowed_late"),
                "left_with_wrong_route": sum(
                    1 for r in self.items if r["status"] == "left_with_wrong_route"
                ),
                "fsaf_today": tw.counters["stower_fsaf"],
            },
            "how": [
                "Parcels drop into the aisle hamper → stow buffered.",
                "A stower scans the parcel, then the bag → stowed. A wrong bag scan is "
                "an FSAF and the stower must scan the correct bag.",
                "A small parcel can slip into the bag being stowed without a scan — it "
                "stays stow buffered.",
                f"Stow buffered for {lim:g}+ minutes while parcels that dropped in after it "
                "were already stowed → missing. StationOS ranks the bags it is most likely "
                "in, from the parcels that dropped into the hamper with it.",
                f"Stow buffered {lim:g}+ minutes in a backed-up hamper (nothing after it "
                "stowed yet) → still in the hamper: a stow WIP problem, not a search.",
            ],
            "simulated": True,
        }
