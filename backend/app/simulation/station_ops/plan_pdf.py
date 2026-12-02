"""Tomorrow's shift plan as a downloadable PDF (v2.3).

Everything on it comes from the close-out's current plan (and is labelled
DRAFT until a person approves it): the numbers, the three staffing options
and why one is recommended, the risks and what covers them, VET/VTO,
headcount by role and work group, the hourly need, every assignment with
its rotation check, and the stow zones. Simulated station, synthetic data.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

INK = colors.HexColor("#1d1d1f")
MUTED = colors.HexColor("#6e6e73")
LINE = colors.HexColor("#d9d9de")
ACCENT = colors.HexColor("#1d4f99")
SOFT = colors.HexColor("#eaf2fd")
OK = colors.HexColor("#22702f")
WARN = colors.HexColor("#a8261b")


def _clock(minute: float) -> str:
    m = int(round(minute)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _styles():
    ss = getSampleStyleSheet()
    base = ParagraphStyle(
        "b", parent=ss["Normal"], fontName="Helvetica", fontSize=8.6, leading=11.5, textColor=INK
    )
    return {
        "base": base,
        "small": ParagraphStyle("s", parent=base, fontSize=7.4, leading=9.6, textColor=MUTED),
        "h1": ParagraphStyle(
            "h1", parent=base, fontName="Helvetica-Bold", fontSize=17, leading=21, spaceAfter=2
        ),
        "h2": ParagraphStyle(
            "h2",
            parent=base,
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14,
            spaceBefore=9,
            spaceAfter=4,
            textColor=ACCENT,
        ),
        "kicker": ParagraphStyle(
            "k", parent=base, fontName="Helvetica-Bold", fontSize=7, textColor=ACCENT, leading=9
        ),
        "cell": ParagraphStyle("c", parent=base, fontSize=7.8, leading=9.8),
    }


def _table(
    rows: list[list], widths: list[float], *, highlight: int | None = None, st=None
) -> Table:
    data = [
        [Paragraph(str(c), st["cell"]) if not isinstance(c, Paragraph) else c for c in r]
        for r in rows
    ]
    t = Table(data, colWidths=widths, repeatRows=1)
    style = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f4f4f6")),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    if highlight is not None:
        style.append(("BACKGROUND", (0, highlight), (-1, highlight), SOFT))
    t.setStyle(TableStyle(style))
    return t


def shift_plan_pdf(tw: StationOpsTwin) -> bytes:
    co = tw.closeout
    plan = co.plan
    if plan is None:
        raise ValueError(
            "no shift plan yet — it is built in the close-out (after the final truckfile)"
        )
    st = _styles()
    buf = io.BytesIO()
    W = A4[0] - 30 * mm
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"Shift plan {co.tomorrow.isoformat()} v{plan['version']}",
        author="StationOS (simulated station)",
    )
    status = plan.get("status", "draft")
    approved = status == "approved"
    story: list = []
    story.append(
        Paragraph("STATIONOS · SHIFT PLAN · SIMULATED STATION, SYNTHETIC DATA", st["kicker"])
    )
    story.append(
        Paragraph(
            f"Shift plan for {co.tomorrow.strftime('%A %d %B %Y')} — v{plan['version']}", st["h1"]
        )
    )
    badge = (
        f"<font color='#22702f'><b>APPROVED</b></font> by {plan.get('approved_by')} at "
        f"{plan.get('approved_clock')}"
        if approved
        else "<font color='#a8261b'><b>DRAFT — waiting for approval</b></font>"
    )
    story.append(
        Paragraph(
            f"{badge} · built {plan['clock']} ({plan['label']}) on truckfile "
            f"v{plan['truckfile_version']} · prepared by the Shift Planning agent",
            st["base"],
        )
    )
    story.append(Spacer(1, 6))

    ofd, need, show = plan["ofd"], plan["needs"], plan["show"]
    totals = plan["labor_plan"]["totals"]
    summary = [
        [
            "OFD volume",
            "Routes · SPR",
            "Headcount needed",
            "Expected show",
            "Show vs needed hours",
            "Planned TPH",
        ],
        [
            f"{ofd['ofd_volume']:,}",
            f"{need['routes']} · {need['spr']}",
            need["headcount"],
            show["expected"],
            f"{totals['show_hours']} / {totals['needed_hours']} h",
            f"{totals['tph_with_indirect']} (excl. indirect {totals['tph_without_indirect']})",
        ],
    ]
    story.append(_table(summary, [W / 6] * 6, st=st))

    story.extend(plan_story(co, plan, st, W))

    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            "Rates, work-group windows, attendance, the option rule and the absence buffer are "
            "<b>proposed</b>, not validated. Every VET/VTO offer and the plan itself need a "
            "person's approval; moves on the floor are done by people. Simulated station — every "
            "name, trip and number is synthetic.",
            st["small"],
        )
    )
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "Approved by: ____________________________   Date / time: ______________   "
            "Signature: ____________________",
            st["base"],
        )
    )

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(
            15 * mm,
            9 * mm,
            f"StationOS · shift plan {co.tomorrow.isoformat()} v{plan['version']} · "
            f"{'approved' if approved else 'DRAFT'} · simulated station",
        )
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def plan_story(co, plan: dict, st: dict, W: float) -> list:
    """The plan's sections (options, risks, headcount, hourly need, VET/VTO,
    assignments, zones) — shared by the shift-plan PDF and the next-shift pack."""
    story: list = []
    ofd, need = plan["ofd"], plan["needs"]
    # --- options --------------------------------------------------------------------------
    opts = plan.get("options")
    if opts:
        story.append(Paragraph("Staffing options — the trade-off being approved", st["h2"]))
        rows = [
            [
                "Option",
                "Planned volume",
                "Late volume covered",
                "Peak heads",
                "Needed hours",
                "Paid hours",
                "TPH",
                "VET / VTO",
            ]
        ]
        hi = None
        for i, o in enumerate(opts["options"], start=1):
            name = o["name"] + ("  ★ recommended" if o["key"] == opts["recommended"] else "")
            if o["key"] == opts["recommended"]:
                hi = i
            rows.append(
                [
                    name,
                    f"{o['planned_volume']:,}",
                    f"{o['at_risk_volume_covered']:,}",
                    o["peak_heads_needed"],
                    o["needed_hours"],
                    o["paid_hours"],
                    o["tph"],
                    o["offer"],
                ]
            )
        story.append(
            _table(
                rows,
                [W * x for x in (0.21, 0.12, 0.13, 0.1, 0.11, 0.1, 0.09, 0.14)],
                highlight=hi,
                st=st,
            )
        )
        story.append(
            Paragraph(f"<b>Why:</b> {opts['why']} <i>Rule ({opts['rule']})</i>", st["small"])
        )

    # --- risks ----------------------------------------------------------------------------
    story.append(Paragraph("Risks and how the plan covers them", st["h2"]))
    late = [t for t in co.trips if t["known_delay"] > 0 and not t["known_cancelled"]]
    risk_rows = [["Risk", "Detail", "Covered by"]]
    if ofd["linehaul_at_risk"]:
        risk_rows.append(
            [
                "Late linehaul volume",
                f"{ofd['linehaul_at_risk']:,} packages may arrive after pick start"
                + (
                    ": "
                    + ", ".join(
                        f"{t['trip_id']} ({t['origin']}, "
                        f"ETA {_clock(t['planned_arrival'] + t['known_delay'])}, "
                        f"{t['known_volume']:,})"
                        for t in late[:6]
                    )
                    if late
                    else ""
                ),
                "Option headcount covers part / all of it; Inbound agent watches the trips",
            ]
        )
    if co.callouts:
        risk_rows.append(
            [
                "Call-outs",
                f"{len(co.callouts)} associate(s) called out for tomorrow",
                "Expected show already excludes them; absence buffer",
            ]
        )
    risk_rows.append(
        [
            "Absences",
            f"Expected show {plan['show']['expected']} already applies the attendance rate",
            "VET/VTO of the approved option",
        ]
    )
    if ofd["carryover"]:
        risk_rows.append(
            [
                "Carry-over",
                f"{ofd['carryover']:,} packages from today (rollover, "
                "cluster transfer, re-attempts)",
                "Included in OFD volume",
            ]
        )
    story.append(_table(risk_rows, [W * 0.2, W * 0.5, W * 0.3], st=st))

    # --- people -----------------------------------------------------------------------------
    by_role = need["by_role"]
    story.append(Paragraph("Headcount by role and work group", st["h2"]))
    story.append(
        _table(
            [["Role", *[k.replace("_", " ") for k in by_role]], ["Needed", *by_role.values()]],
            [W / (len(by_role) + 1)] * (len(by_role) + 1),
            st=st,
        )
    )
    story.append(Spacer(1, 4))
    wg_rows = [["Work group", "Window", "Scheduled", "Attendance", "Expected HC", "Show hours"]]
    for w in plan["labor_plan"]["work_groups"]:
        wg_rows.append(
            [
                w["name"],
                w["window"],
                w["scheduled"],
                f"{w['attendance']:.0%}",
                w["expected_headcount"],
                w["expected_show_hours"],
            ]
        )
    story.append(_table(wg_rows, [W * x for x in (0.26, 0.2, 0.12, 0.14, 0.14, 0.14)], st=st))

    lp = plan["labor_plan"]
    story.append(Paragraph("Hourly need vs available (headcount)", st["h2"]))
    hours = lp["hours"]
    hrows = [
        ["Hour", *[h.split("–")[0] for h in hours]],
        ["Needed", *lp["needed_by_hour"]],
        ["Available", *lp["available_by_hour"]],
        ["Gap", *lp["gap_by_hour"]],
    ]
    cw = (W - 18 * mm) / max(1, len(hours))
    story.append(_table(hrows, [18 * mm] + [cw] * len(hours), st=st))

    # --- VET / VTO -------------------------------------------------------------------------
    story.append(Paragraph("VET / VTO (each offer needs approval)", st["h2"]))
    rec = plan.get("offers_recommended") or []
    posted = co.opportunities.items
    vrows = [["Type", "Frame", "Headcount", "Status"]]
    for r in rec:
        vrows.append([r["type"], r["frame"], r["headcount"], "recommended — awaiting approval"])
    for o in posted:
        vrows.append(
            [
                o["type"],
                o.get("frame") or "—",
                o.get("headcount", "—"),
                f"{o['status']} · {len(o.get('accepted', []))} accepted"
                if isinstance(o.get("accepted"), list)
                else o["status"],
            ]
        )
    if len(vrows) == 1:
        vrows.append(["—", "—", "—", "no offers needed"])
    story.append(_table(vrows, [W * 0.15, W * 0.3, W * 0.15, W * 0.4], st=st))

    # --- assignments -------------------------------------------------------------------------
    story.append(
        Paragraph(
            f"Assignments and job rotation — compliance {plan['rotation_compliance']:.0%}, "
            f"{plan['rotation_violations']} violation(s)",
            st["h2"],
        )
    )
    arows = [["Where", "Task", "Associate", "Rotation"]]
    for a in plan["assignments"]:
        arows.append(
            [
                a["where"],
                a.get("path_label") or a["path"],
                a["login"] or "UNFILLED",
                ("ok" if a["ok"] else f"<font color='#a8261b'>{a['note']}</font>")
                + (" · VET" if a.get("vet") else ""),
            ]
        )
    story.append(_table(arows, [W * 0.3, W * 0.25, W * 0.2, W * 0.25], st=st))

    if plan.get("zones"):
        story.append(
            KeepTogether(
                [
                    Paragraph("Stow zones (equal volume per planned stower)", st["h2"]),
                    _table(
                        [["Zone", "Aisles", "Volume"]]
                        + [[z["zone"], z["aisles"], f"{z['volume']:,}"] for z in plan["zones"]],
                        [W * 0.2, W * 0.5, W * 0.3],
                        st=st,
                    ),
                ]
            )
        )

    return story
