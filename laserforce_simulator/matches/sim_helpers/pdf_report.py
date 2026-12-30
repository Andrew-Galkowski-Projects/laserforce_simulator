"""RV-03 / HX-03: pure, in-memory PDF builders for a Round and for one player.

This module is the view <-> builder seam for the Round-report PDF export. It is
deliberately PURE: no Django / ORM imports, no settings access, no file I/O
beyond an internal ``io.BytesIO`` buffer. It consumes the ``report_data`` dict
assembled by the view (see the RV-03 seam contract) and returns the rendered
PDF as ``bytes``.

The diagonal "[Simulated]" watermark is drawn on EVERY page via a ReportLab
canvas page callback, gated through :func:`should_watermark`.
"""

from __future__ import annotations

import io
from typing import Callable
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ``pdf_charts`` (and with it matplotlib) is imported lazily inside
# ``_chart_section``: this module loads with ``matches.api_views`` in every
# process, and matplotlib is only needed when a report with charts is built.

# Page geometry: letter with 0.5in side margins and 0.6in top / bottom. The
# RV-05 charts are drawn at the full content width (page width minus the two
# side margins).
_SIDE_MARGIN = 0.5 * inch
_VERTICAL_MARGIN = 0.6 * inch
_CONTENT_WIDTH = letter[0] - 2 * _SIDE_MARGIN

#: RV-05: charts per chart page.
_CHARTS_PER_PAGE = 2

# Per-player columns: the RV-01 stat set, in the frozen seam-contract order.
# (header label, report_data["..._players"][i] key)
_PLAYER_COLUMNS: list[tuple[str, str]] = [
    ("Player", "name"),
    ("Role", "role"),
    ("Points", "points_scored"),
    ("MVP", "mvp"),
    ("Tags", "tags_made"),
    ("Tagged", "times_tagged"),
    ("Acc%", "accuracy"),
    ("Lives", "final_lives"),
    ("Resup", "resupplies_given"),
    ("Missiles", "missiles_landed"),
    ("Specials", "specials_used"),
    ("Follow-up", "follow_up_shots"),
    ("Reaction", "reaction_shots"),
    ("Combo", "combo_resupply_count"),
]

# Per-team resource summary block: (label, team_totals key).
_TOTALS_ROWS: list[tuple[str, str]] = [
    ("Team Points", "team_points"),
    ("Tags Made", "tags_made"),
    ("Resupplies Given", "resupplies_given"),
    ("Missiles Landed", "missiles_landed"),
    ("Specials Used", "specials_used"),
    ("Survivors", "survivors"),
]


def should_watermark(is_simulated: bool) -> bool:
    """Single decision point for whether the diagonal '[Simulated]' watermark
    is drawn. The page callback in :func:`build_round_report` consults this;
    tests assert on it directly without parsing compressed PDF streams.
    """
    return bool(is_simulated)


def _format_cell(value: object) -> str:
    """Render a player_row value for a table cell."""
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def _make_watermark_callback(draw_watermark: bool) -> Callable[[object, object], None]:
    """Return an onPage callback that stamps the diagonal watermark.

    When ``draw_watermark`` is False the callback is a no-op, so no watermark
    is drawn on any page.
    """

    def _on_page(canvas, doc) -> None:
        if not draw_watermark:
            return
        canvas.saveState()
        width, height = doc.pagesize
        canvas.setFont("Helvetica-Bold", 72)
        canvas.setFillColor(colors.lightgrey)
        try:
            # Slight transparency where the backend supports it.
            canvas.setFillAlpha(0.25)
        except Exception:  # pragma: no cover - backend without alpha support
            pass
        canvas.translate(width / 2.0, height / 2.0)
        canvas.rotate(45)
        canvas.drawCentredString(0, 0, "[Simulated]")
        canvas.restoreState()

    return _on_page


def _scoreboard_table(players: list[dict]) -> Table:
    """Build a per-player scoreboard Table for one team."""
    header = [label for label, _key in _PLAYER_COLUMNS]
    rows = [header]
    for player in players:
        rows.append([_format_cell(player.get(key)) for _label, key in _PLAYER_COLUMNS])

    table = Table(rows, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#343a40")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#f1f3f5")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _totals_table(totals: dict) -> Table:
    """Build a per-team resource summary block."""
    rows = [["Metric", "Total"]]
    for label, key in _TOTALS_ROWS:
        rows.append([label, _format_cell(totals.get(key))])

    table = Table(rows, colWidths=[2.2 * inch, 1.2 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#495057")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _chart_section(chart_series: dict) -> list:
    """RV-05: the flowables for the four event-page charts.

    A page break after the resource tables, then the charts in ``CHARTS``
    order, two per page (a page break after each pair, a small gap inside a
    pair), each rendered through the pure ``pdf_charts`` seam at the full
    content width.
    """
    from . import pdf_charts  # lazy: see the module note above

    flowables: list = [PageBreak()]
    # An older Actual game log has no lives or shots, so no such series.
    charts = [c for c in pdf_charts.CHARTS if c.key in chart_series]
    for index, chart in enumerate(charts):
        if index and index % _CHARTS_PER_PAGE == 0:
            flowables.append(PageBreak())
        elif index:
            flowables.append(Spacer(1, 0.2 * inch))
        png = pdf_charts.render_chart_png(chart.key, chart_series)
        flowables.append(pdf_charts.chart_flowable(png, width=_CONTENT_WIDTH))
    return flowables


def _render_pdf(story: list, *, title: str, watermark: bool) -> bytes:
    """Lay ``story`` out on letter pages, stamping each when ``watermark``."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=_SIDE_MARGIN,
        rightMargin=_SIDE_MARGIN,
        topMargin=_VERTICAL_MARGIN,
        bottomMargin=_VERTICAL_MARGIN,
        title=title,
    )
    on_page = _make_watermark_callback(should_watermark(watermark))
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buffer.getvalue()


def build_round_report(report_data: dict, *, watermark: bool) -> bytes:
    """Render a Round-report PDF entirely in memory.

    PURE: no Django/ORM imports, no settings access, no file I/O beyond an
    internal io.BytesIO buffer. Consumes the ``report_data`` dict (shape in the
    RV-03 seam contract) and returns the PDF as bytes. The diagonal
    "[Simulated]" watermark is drawn on EVERY page via a ReportLab canvas page
    callback, gated by the ``watermark`` bool (routed through
    :func:`should_watermark`). When watermark is False, no watermark is drawn.

    Returns non-empty ``bytes`` starting with the literal PDF magic ``b"%PDF"``.
    """
    styles = getSampleStyleSheet()
    story: list = []

    # ----- Round summary block -----
    red_name = report_data.get("red_team_name", "")
    blue_name = report_data.get("blue_team_name", "")
    story.append(Paragraph(f"{red_name} vs {blue_name}", styles["Title"]))
    story.append(Paragraph(report_data.get("round_label", ""), styles["Heading2"]))

    summary_lines = [f"Round ID: {report_data.get('round_id')}"]
    if report_data.get("date_played"):
        summary_lines.append(f"Played: {report_data['date_played']}")
    # Map line omitted when map_name is None.
    if report_data.get("map_name") is not None:
        summary_lines.append(f"Map: {report_data['map_name']}")

    winner_name = report_data.get("winner_name")
    summary_lines.append(f"Winner: {winner_name if winner_name is not None else 'Tie'}")

    summary_lines.append(
        f"Final Score: {red_name} {report_data.get('red_points', 0)} - "
        f"{report_data.get('blue_points', 0)} {blue_name}"
    )
    if report_data.get("red_eliminated"):
        summary_lines.append(f"{red_name} eliminated")
    if report_data.get("blue_eliminated"):
        summary_lines.append(f"{blue_name} eliminated")

    for line in summary_lines:
        story.append(Paragraph(line, styles["Normal"]))
    story.append(Spacer(1, 0.25 * inch))

    # ----- Red scoreboard -----
    story.append(
        Paragraph(f"{red_name} (Red) - Player Performance", styles["Heading3"])
    )
    story.append(_scoreboard_table(report_data.get("red_players", [])))
    story.append(Spacer(1, 0.25 * inch))

    # ----- Blue scoreboard -----
    story.append(
        Paragraph(f"{blue_name} (Blue) - Player Performance", styles["Heading3"])
    )
    story.append(_scoreboard_table(report_data.get("blue_players", [])))
    story.append(Spacer(1, 0.3 * inch))

    # ----- Per-team resource summary -----
    story.append(Paragraph("Team Resource Summary", styles["Heading3"]))
    story.append(Paragraph(f"{red_name} (Red)", styles["Normal"]))
    story.append(_totals_table(report_data.get("red_totals", {})))
    story.append(Spacer(1, 0.15 * inch))
    story.append(Paragraph(f"{blue_name} (Blue)", styles["Normal"]))
    story.append(_totals_table(report_data.get("blue_totals", {})))

    # ----- RV-05: chart section (only when the report data carries series) -----
    chart_series = report_data.get("chart_series")
    if chart_series is not None:
        story.extend(_chart_section(chart_series))

    return _render_pdf(
        story,
        title=f"Round {report_data.get('round_id')} Report",
        watermark=watermark,
    )


# ---------------------------------------------------------------------------
# HX-03: one player in one Round
# ---------------------------------------------------------------------------

_DASH = "\u2014"

#: Timeline column widths; they add up to the content width.
_TIMELINE_WIDTHS = [0.6 * inch, 1.35 * inch, 4.9 * inch, 0.65 * inch]


def player_stat_groups(
    player: dict, *, has_counters: bool
) -> list[tuple[str, list[tuple[str, str]]]]:
    """The stat line as the player page groups it (``statGroups`` in
    ``frontend/src/app/matches/round-player/round-player.ts``).

    ``player`` is a Round scoreboard row. Lives and shots are a dash when the
    Round's log did not record them (``has_counters`` False).
    """

    def left(key: str) -> str:
        return f"{player[key]:,}" if has_counters else _DASH

    tagged = player["times_tagged"]
    landed = f"{player['missiles_landed']:,}"
    if player["starting_missiles"] > 0:
        landed = f"{landed}/{player['starting_missiles']}"
    return [
        (
            "Score",
            [
                ("Points", f"{player['points_scored']:,}"),
                ("MVP", f"{player['mvp']:.2f}"),
                ("Accuracy", f"{player['accuracy']}%"),
                (
                    "Hit Diff",
                    f"{player['tags_made'] / tagged:.2f}" if tagged else _DASH,
                ),
            ],
        ),
        (
            "Combat",
            [
                ("Tags made", f"{player['tags_made']:,}"),
                ("Times tagged", f"{tagged:,}"),
                ("Follow-up shots", f"{player['follow_up_shots']:,}"),
                ("Reaction shots", f"{player['reaction_shots']:,}"),
                ("Medic hits", f"{player['final_medic_hits']:,}"),
                ("Missiles landed", landed),
                ("Times missiled", f"{player['times_missiled']:,}"),
            ],
        ),
        (
            "Resources",
            [
                ("Lives left", left("final_lives")),
                ("Shots left", left("final_shots")),
                ("SP left", f"{player['final_special']:,}"),
                ("Specials used", f"{player['specials_used']:,}"),
                ("Resupplies given", f"{player['resupplies_given']:,}"),
                ("Combo resupplies", f"{player['combo_resupply_count']:,}"),
            ],
        ),
    ]


def _stat_group_table(title: str, stats: list[tuple[str, str]]) -> Table:
    """One stat group: its title, then a label row over a value row."""
    columns = len(stats)
    table = Table(
        [
            [title] + [""] * (columns - 1),
            [label for label, _value in stats],
            [value for _label, value in stats],
        ],
        colWidths=[_CONTENT_WIDTH / columns] * columns,
    )
    table.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (-1, 0)),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#343a40")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 1), 8),
                ("TEXTCOLOR", (0, 1), (-1, 1), colors.HexColor("#495057")),
                ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
                ("FONTSIZE", (0, 2), (-1, 2), 11),
                ("ALIGN", (0, 1), (-1, -1), "CENTER"),
                ("BOX", (0, 0), (-1, -1), 0.25, colors.grey),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, 1), 2),
                ("BOTTOMPADDING", (0, 2), (-1, 2), 5),
            ]
        )
    )
    return table


def _player_chart_grid(chart_series: dict) -> Table:
    """The player's charts, two to a row, in ``CHARTS`` order."""
    from . import pdf_charts  # lazy: see the module note above

    half = _CONTENT_WIDTH / 2
    cells = [
        pdf_charts.chart_flowable(
            pdf_charts.render_chart_png(
                chart.key, chart_series, dpi=200, one_player=True
            ),
            width=half - 6,
        )
        for chart in pdf_charts.CHARTS
        if chart.key in chart_series
    ]
    rows = [cells[i : i + 2] for i in range(0, len(cells), 2)]
    grid = Table(rows, colWidths=[half, half])
    grid.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ]
        )
    )
    return grid


def _timeline_table(events: list[dict]) -> Table:
    """The player's events, one row each; the header repeats on every page."""
    text_style = ParagraphStyle("TimelineText", fontSize=8, leading=9.5)
    rows: list[list] = [["Time", "Event", "What happened", "Points"]]
    for event in events:
        points = event["points"]
        rows.append(
            [
                event["time"],
                event["type"],
                Paragraph(escape(event["text"]), text_style),
                f"{points:+,}" if points else "",
            ]
        )
    table = Table(rows, colWidths=_TIMELINE_WIDTHS, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#343a40")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (3, 0), (3, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.lightgrey),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def build_round_player_report(report_data: dict, *, watermark: bool) -> bytes:
    """HX-03: render one player's stat sheet for one Round, in memory.

    PURE like :func:`build_round_report`, and watermarked the same way.
    ``report_data`` comes from ``services.build_round_player_report_data``. The
    header, stat line and charts share the first page; the event timeline
    starts on the next.
    """
    player = report_data["player"]
    styles = getSampleStyleSheet()
    outcome = (
        f"Eliminated at {player['eliminated_timestamp']}"
        if player["is_eliminated"]
        else "Survived"
    )
    side = player["team_color"].capitalize()
    lines = [
        f"{report_data['role_label']}, {report_data['team_name']} ({side}). {outcome}",
        f"{report_data['red_team_name']} {report_data['red_points']:,} - "
        f"{report_data['blue_points']:,} {report_data['blue_team_name']}",
        f"{report_data['round_label']} (ID {report_data['round_id']}), "
        f"{report_data['date_played']}",
    ]
    if report_data["map_name"] is not None:
        lines.append(f"Map: {report_data['map_name']}")

    story: list = [Paragraph(escape(player["name"]), styles["Title"])]
    story += [Paragraph(escape(line), styles["Normal"]) for line in lines]
    chart_series = report_data["chart_series"]
    for title, stats in player_stat_groups(
        player, has_counters="lives" in chart_series
    ):
        story += [Spacer(1, 0.12 * inch), _stat_group_table(title, stats)]
    story += [Spacer(1, 0.15 * inch), _player_chart_grid(chart_series), PageBreak()]

    events = report_data["events"]
    story.append(Paragraph(f"Events ({len(events):,})", styles["Heading3"]))
    if events:
        story.append(_timeline_table(events))
    else:
        story.append(Paragraph("No events for this player", styles["Normal"]))

    return _render_pdf(
        story,
        title=f"{player['name']} - Round {report_data['round_id']}",
        watermark=watermark,
    )
