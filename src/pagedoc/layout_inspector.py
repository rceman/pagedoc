"""Generic, post-layout visual quality inspector (L01-L16).

Consumes backend-neutral ``PageGeometry`` snapshots produced from the
authoritative layout engine without mutating the rendered document.
Zero book-specific hardcoding or page IDs live in this module.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any

from .backends.base import ElementGeometry, LineGeometry, PageGeometry
from .document import Document
from .layout_rules import (
    ALL_RULE_IDS,
    RULE_TITLES,
    LayoutRulesConfig,
    default_layout_rules,
)
from .pipeline import BuildResult
from .theme.model import Theme

LAYOUT_AUDIT_SCHEMA_VERSION = 1

_CODE_ROLES = frozenset({"codeblock", "request", "response", "terminal"})
_PROSE_ROLES = frozenset({"paragraph", "note", "result", "tcell", "list-item"})
_CENTERED_LABEL_ROLES = frozenset(
    {
        "page-group",
        "page-title",
        "section-tag",
        "section-description",
        "compare-label",
        "figcaption",
    }
)
_MID_TOKEN_CODE_END_RE = re.compile(r"[A-Za-z0-9_](?:-|/|\\|\.|::|->)$|(?<!\S)/$|(?<!\S)//$")
_MID_TOKEN_PROSE_END_RE = re.compile(r"(?<!\S)//$|(?<!\S)/$|[A-Za-z0-9_](?:::|->)$")
_MID_TOKEN_START_RE = re.compile(r"^[A-Za-z0-9_]")


@dataclass(frozen=True)
class LayoutFinding:
    """One layout quality finding produced by rules L01-L16."""

    id: str
    severity: str  # "error" | "warning"
    page_index: int
    page_id: str
    tip_number: int | None
    component: str
    node_id: str | None
    measured: str
    expected: str
    bounds: tuple[float, float, float, float] | None
    message: str
    recommendation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": RULE_TITLES.get(self.id, self.id),
            "severity": self.severity,
            "page_index": self.page_index,
            "page_id": self.page_id,
            "tip_number": self.tip_number,
            "component": self.component,
            "node_id": self.node_id,
            "measured": self.measured,
            "expected": self.expected,
            "bounds": (
                [round(v, 2) for v in self.bounds] if self.bounds is not None else None
            ),
            "message": self.message,
            "recommendation": self.recommendation,
        }


class LayoutAuditReport:
    """Immutable, deterministic JSON-serializable layout audit report."""

    __slots__ = ("_payload", "_findings", "_geometries")

    def __init__(
        self,
        payload: dict[str, Any],
        findings: tuple[LayoutFinding, ...],
        geometries: tuple[PageGeometry, ...],
    ) -> None:
        self._payload = copy.deepcopy(payload)
        self._findings = findings
        self._geometries = geometries

    @property
    def schema_version(self) -> int:
        return self._payload["schema_version"]

    @property
    def document_id(self) -> str:
        return self._payload["document"]

    @property
    def error_count(self) -> int:
        return self._payload["error_count"]

    @property
    def warning_count(self) -> int:
        return self._payload["warning_count"]

    @property
    def passed(self) -> bool:
        return self._payload["passed"]

    @property
    def findings(self) -> tuple[LayoutFinding, ...]:
        return self._findings

    @property
    def geometries(self) -> tuple[PageGeometry, ...]:
        return self._geometries

    def findings_for_page(self, page_index: int) -> tuple[LayoutFinding, ...]:
        return tuple(f for f in self._findings if f.page_index == page_index)

    def to_dict(self) -> dict[str, Any]:
        return json.loads(self.to_json())

    def to_json(self) -> str:
        return json.dumps(self._payload, indent=2, sort_keys=True) + "\n"


def _add(
    out: list[LayoutFinding],
    rules: LayoutRulesConfig,
    pg: PageGeometry,
    tip_num: int | None,
    rule_id: str,
    *,
    component: str,
    node_id: str | None,
    measured: str,
    expected: str,
    bounds: tuple[float, float, float, float] | None,
    message: str,
    recommendation: str,
    role: str | None = None,
) -> None:
    if rules.is_rule_suppressed(rule_id, kind=pg.kind, template=pg.template, role=role):
        return
    out.append(
        LayoutFinding(
            id=rule_id,
            severity=rules.severity_for(rule_id),
            page_index=pg.index,
            page_id=pg.page_id,
            tip_number=tip_num,
            component=component,
            node_id=node_id,
            measured=measured,
            expected=expected,
            bounds=bounds,
            message=message,
            recommendation=recommendation,
        )
    )


def _children_of(pg: PageGeometry, parent_idx: int) -> list[ElementGeometry]:
    return [e for e in pg.elements if e.parent_index == parent_idx]


def _inside_content(pg: PageGeometry, el: ElementGeometry) -> bool:
    if pg.content_rect is None:
        return True
    cx, cy, cw, ch = pg.content_rect
    # Header/footer elements live outside content_rect y-range
    if el.role in ("page-group", "page-title", "page-number"):
        return False
    return el.y >= cy - 2.0 and el.x >= cx - 2.0 and el.x < cx + cw + 2.0


def _is_centered_or_right(el: ElementGeometry) -> bool:
    return el.text_align in ("center", "right", "end", "justify")


def _panel_children_of_cell(pg: PageGeometry, cell: ElementGeometry) -> list[ElementGeometry]:
    """Return ordered panel slots inside a row-cell or compare-side."""
    direct = [c for c in _children_of(pg, cell.index) if c.role != "compare-label"]
    if not direct:
        return []
    first = direct[0]
    if first.role == "group":
        return [
            c
            for c in _children_of(pg, first.index)
            if c.role in ("codeblock", "request", "response", "terminal", "browser", "note", "result", "table", "table-wrap", "media")
        ]
    return [first]


def _slot_family(el: ElementGeometry) -> str:
    if "pd-tech" in el.classes or el.role in _CODE_ROLES or el.role == "browser":
        return "tech"
    if el.role in ("note", "result"):
        return "annotation"
    return el.role


# ---------------------------------------------------------------------------
# L01: Multiline text left-edge consistency
# ---------------------------------------------------------------------------


def _check_l01(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    for el in pg.elements:
        if el.role not in _PROSE_ROLES:
            continue
        if _is_centered_or_right(el):
            continue
        if abs(el.text_indent) > 0.1:
            # Explicit intentional CSS text-indent declared on element
            continue
        if el.role == "note" and any(c.role == "list-item" for c in _children_of(pg, el.index)):
            continue
        lines = [ln for ln in el.lines if ln.first_text_x is not None and ln.text.strip()]
        if len(lines) < 2:
            continue
        rel_xs = [round(ln.first_text_x - el.padding_box_x, 2) for ln in lines if ln.first_text_x is not None]
        if len(rel_xs) < 2:
            continue
        min_x = min(rel_xs)
        max_x = max(rel_xs)
        delta = max_x - min_x
        if delta > rules.edge_tolerance_px:
            # Detect whether inline box padding (e.g. <code> padding-left) caused it
            inline_pads = [
                round(ln.runs[0].inline_padding_left, 1)
                for ln in lines
                if ln.runs and ln.runs[0].inline_padding_left > 0
            ]
            cause = (
                f" (inline wrapper left padding {inline_pads}px detected)"
                if inline_pads
                else ""
            )
            _add(
                out,
                rules,
                pg,
                tip_num,
                "L01",
                component=el.role,
                node_id=el.node_id,
                measured=f"line rel_x={rel_xs} (delta={delta:.1f}px)",
                expected=f"consistent left edge <= {rules.edge_tolerance_px:g}px delta",
                bounds=(el.x, el.y, el.width, el.height),
                message=f"Multiline {el.role} lines start at inconsistent x offsets {rel_xs}{cause}.",
                recommendation="Remove horizontal padding on inline <code> wrappers inside prose/caption panels and verify leading whitespace.",
                role=el.role,
            )


# ---------------------------------------------------------------------------
# L02 & L03: Horizontal and vertical padding consistency
# ---------------------------------------------------------------------------


def _actual_text_clearance(el: ElementGeometry) -> tuple[float, float, float, float] | None:
    """Measure actual top/right/bottom/left visual clearance from padding-box to text lines."""
    lines = [ln for ln in el.lines if ln.first_text_x is not None and ln.last_text_right is not None]
    if not lines:
        return None
    top = min(ln.y for ln in lines) - el.padding_box_y
    bottom = el.padding_box_bottom - max(ln.y + ln.height for ln in lines)
    left = min(ln.first_text_x for ln in lines if ln.first_text_x is not None) - el.padding_box_x
    right = el.padding_box_right - max(ln.last_text_right for ln in lines if ln.last_text_right is not None)
    return (top, right, bottom, left)


def _check_l02_l03(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    # Check per-element minimum horizontal & vertical clearance, plus peer consistency
    peer_pad_x: dict[str, list[tuple[ElementGeometry, float]]] = {}
    peer_pad_y: dict[str, list[tuple[ElementGeometry, float]]] = {}

    for el in pg.elements:
        if not _inside_content(pg, el):
            continue
        if el.role not in rules.min_padding_x_by_role and el.role not in rules.min_padding_y_by_role:
            continue
        # Skip plain front-matter/back-matter prose paragraphs without panel chrome (border=0, pad=0)
        if el.role == "paragraph" and (pg.kind in ("front-matter", "back-matter") or el.parent_index is not None):
            continue
        # For figures (codeblock/request/response), text lives in inner <pre> whose padding may be on figure or pre
        clr = _actual_text_clearance(el)
        if clr is None:
            continue
        top_c, right_c, bottom_c, left_c = clr

        min_px = rules.min_padding_x_by_role.get(el.role)
        if min_px is not None and not _is_centered_or_right(el):
            if left_c + rules.padding_tolerance_px < min_px:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L02",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"left={left_c:.1f}px (css pad_l={el.padding[3]:.1f}px)",
                    expected=f">= {min_px:g}px horizontal padding",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"{el.role} left text clearance ({left_c:.1f}px) is below minimum {min_px:g}px.",
                    recommendation=f"Set consistent horizontal padding (>= {min_px:g}px) on .{el.role} panels.",
                    role=el.role,
                )
            if right_c + rules.padding_tolerance_px < min_px * 0.5:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L02",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"right={right_c:.1f}px (css pad_r={el.padding[1]:.1f}px)",
                    expected=f">= {min_px * 0.5:g}px right clearance",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"{el.role} right text clearance ({right_c:.1f}px) crowds the right edge.",
                    recommendation="Increase horizontal padding or shorten/wrap the line cleanly.",
                    role=el.role,
                )
            peer_pad_x.setdefault(el.role, []).append((el, left_c))

        min_py = rules.min_padding_y_by_role.get(el.role)
        if min_py is not None:
            # Skip figcaption height when checking figure body top clearance
            has_cap = any(c.role == "figcaption" for c in _children_of(pg, el.index))
            eff_top = top_c
            if has_cap:
                caps = [c for c in _children_of(pg, el.index) if c.role == "figcaption"]
                eff_top = min(ln.y for ln in el.lines) - max(c.bottom for c in caps)
            if eff_top + rules.padding_tolerance_px < min_py or bottom_c + rules.padding_tolerance_px < min_py:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L03",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"top={eff_top:.1f}px, bottom={bottom_c:.1f}px (css pad_tb={el.padding[0]:.1f}/{el.padding[2]:.1f}px)",
                    expected=f"top & bottom >= {min_py:g}px",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"{el.role} vertical clearance (top={eff_top:.1f}px, bottom={bottom_c:.1f}px) crowds panel edge.",
                    recommendation=f"Ensure explicit vertical padding (>= {min_py:g}px) rather than relying solely on min-height.",
                    role=el.role,
                )
            peer_pad_y.setdefault(el.role, []).append((el, eff_top))

    # Peer horizontal padding consistency within same role on the page
    for role, items in peer_pad_x.items():
        if len(items) < 2:
            continue
        vals = [v for _, v in items]
        if max(vals) - min(vals) > rules.padding_tolerance_px + 2.0:
            # Distinguish intentional border-left separator (3px) vs real drift
            if max(vals) - min(vals) > max(rules.padding_tolerance_px + 3.5, 5.5):
                el0 = items[0][0]
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L02",
                    component=role,
                    node_id=el0.node_id,
                    measured=f"left clearances={[round(v, 1) for v in vals]}px",
                    expected=f"spread <= {rules.padding_tolerance_px:g}px across {role} peers",
                    bounds=(el0.x, el0.y, el0.width, el0.height),
                    message=f"Peer {role} panels have inconsistent left text clearance ({min(vals):.1f}px..{max(vals):.1f}px).",
                    recommendation="Unify left/right padding tokens across peer panels.",
                    role=role,
                )


# ---------------------------------------------------------------------------
# L04, L05, L06: Equal heights, internal seams, and text baselines
# ---------------------------------------------------------------------------


def _check_l04_l05_l06(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    # 1) Declared equalize="<group>" composition groups across the page
    eq_buckets: dict[tuple[str, int, str], list[ElementGeometry]] = {}
    for el in pg.elements:
        if el.role not in ("row", "compare"):
            continue
        cells = [
            c for c in _children_of(pg, el.index) if c.role in ("row-cell", "compare-side")
        ]
        if not cells and el.role == "compare":
            # compare -> pd-compare-sides -> pd-compare-side
            for sub in _children_of(pg, el.index):
                cells.extend(c for c in _children_of(pg, sub.index) if c.role == "compare-side")
        if len(cells) < 2:
            continue

        slot_lists = [_panel_children_of_cell(pg, c) for c in cells]
        if el.equalize_group:
            for slots in slot_lists:
                for s_idx, slot_el in enumerate(slots):
                    eq_buckets.setdefault(
                        (el.equalize_group, s_idx, _slot_family(slot_el)), []
                    ).append(slot_el)

        # Horizontal paired-card checks (skip vertical compares)
        is_vertical = "pd-compare--layout-vertical" in el.classes
        is_stretched = (
            "pd-row--align-stretch" in el.classes
            or ("pd-compare--layout-horizontal" in el.classes)
            or bool(el.equalize_group)
        )
        if is_vertical or not is_stretched:
            continue

        # Check within-row peer slot heights (L04), internal seams (L05), and baselines (L06).
        # Only compare individual slots when all sides share the same slot structure (e.g. both
        # sides are 2-slot [code, note] cards). When one side is a composite <group> (e.g.
        # [request, response]) paired against a single full-height panel (e.g. [code]), compare
        # the overall side content heights instead of the top half against the full height.
        slot_counts = {len(s) for s in slot_lists}
        if len(slot_counts) > 1:
            side_heights = [
                (max(s.bottom for s in slots) - min(s.y for s in slots))
                for slots in slot_lists
                if slots
            ]
            if len(side_heights) >= 2 and max(side_heights) - min(side_heights) > rules.height_tolerance_px:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L04",
                    component=f"{el.role}[sides]",
                    node_id=el.node_id,
                    measured=f"heights={[round(h, 1) for h in side_heights]}px (delta={max(side_heights)-min(side_heights):.1f}px)",
                    expected=f"equal side height within {rules.height_tolerance_px:g}px",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"Paired {el.role} sides differ in total height by {max(side_heights)-min(side_heights):.1f}px.",
                    recommendation="Ensure stretched paired sides share equal overall height.",
                    role=el.role,
                )
            continue

        min_slots = min((len(s) for s in slot_lists), default=0)
        for s_idx in range(min_slots):
            peers = [s[s_idx] for s in slot_lists]
            # Only compare peers of the same semantic family
            if len({_slot_family(p) for p in peers}) != 1:
                continue
            heights = [p.height for p in peers]
            if not el.equalize_group and max(heights) - min(heights) > rules.height_tolerance_px:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L04",
                    component=f"{el.role}[slot {s_idx}:{peers[0].role}]",
                    node_id=el.node_id,
                    measured=f"heights={[round(h, 1) for h in heights]}px (delta={max(heights)-min(heights):.1f}px)",
                    expected=f"equal height within {rules.height_tolerance_px:g}px",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"Paired {peers[0].role} panels differ in height by {max(heights)-min(heights):.1f}px.",
                    recommendation="Declare equalize=\"<group>\" on repeated paired rows so peer panels share tallest natural height.",
                    role=peers[0].role,
                )

            # L05: Internal seam alignment (bottom edge of every non-last slot in multi-slot cards)
            if min_slots >= 2 and s_idx < min_slots - 1:
                seams = [p.bottom for p in peers]
                seam_delta = max(seams) - min(seams)
                if seam_delta > rules.seam_tolerance_px:
                    _add(
                        out,
                        rules,
                        pg,
                        tip_num,
                        "L05",
                        component=f"{el.role}-seam[{s_idx}]",
                        node_id=el.node_id,
                        measured=f"seam_y={[round(s, 1) for s in seams]} (delta={seam_delta:.1f}px)",
                        expected=f"aligned internal seam <= {rules.seam_tolerance_px:g}px",
                        bounds=(el.x, min(seams) - 4.0, el.width, seam_delta + 8.0),
                        message=f"Internal horizontal seam between paired card blocks is misaligned by {seam_delta:.1f}px.",
                        recommendation="Equalize upper slot heights via equalize=\"<group>\" so internal seams align.",
                        role=el.role,
                    )

            # L06: First-line text baseline alignment across horizontally paired slots
            baselines = [
                p.lines[0].baseline_y
                for p in peers
                if p.lines and p.lines[0].first_text_x is not None
            ]
            if len(baselines) == len(peers) and len(baselines) >= 2:
                bl_delta = max(baselines) - min(baselines)
                if bl_delta > rules.baseline_tolerance_px:
                    _add(
                        out,
                        rules,
                        pg,
                        tip_num,
                        "L06",
                        component=f"{el.role}-baseline[{s_idx}:{peers[0].role}]",
                        node_id=el.node_id,
                        measured=f"baseline_y={[round(b, 1) for b in baselines]} (delta={bl_delta:.1f}px)",
                        expected=f"aligned first-line baseline <= {rules.baseline_tolerance_px:g}px",
                        bounds=(el.x, min(baselines) - 10.0, el.width, bl_delta + 20.0),
                        message=f"First-line text baselines across paired {peers[0].role} panels differ by {bl_delta:.1f}px.",
                        recommendation="Align top padding and use top-aligned flex/block layout rather than vertical centering on unequal line counts.",
                        role=peers[0].role,
                    )

    # Declared cross-row equalize group check (L04)
    for (gname, s_idx, fam), peers in sorted(eq_buckets.items()):
        if len(peers) < 2:
            continue
        heights = [p.height for p in peers]
        delta = max(heights) - min(heights)
        if delta > rules.height_tolerance_px:
            p0 = peers[0]
            _add(
                out,
                rules,
                pg,
                tip_num,
                "L04",
                component=f"equalize:{gname}[slot {s_idx}:{fam}]",
                node_id=p0.node_id,
                measured=f"heights={[round(h, 1) for h in heights]}px (delta={delta:.1f}px)",
                expected=f"all {len(peers)} panels equal within {rules.height_tolerance_px:g}px",
                bounds=(p0.x, p0.y, p0.width, p0.height),
                message=f"Declared equal-height group '{gname}' ({fam}) differs by {delta:.1f}px across {len(peers)} panels.",
                recommendation="Check for conflicting height/min-height overrides or overflow inside the equalized group.",
                role=fam,
            )


# ---------------------------------------------------------------------------
# L07: Inter-component spacing
# ---------------------------------------------------------------------------


def _check_l07(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    if pg.content_rect is None:
        return
    # Top-level blocks inside content region (parent_index is None or outside content)
    top_blocks = [
        e
        for e in pg.elements
        if e.parent_index is None and _inside_content(pg, e) and e.height > 0
    ]
    top_blocks.sort(key=lambda e: (e.y, e.x))
    allowed_gaps = rules.allowed_vertical_gaps_px
    if allowed_gaps is not None and len(top_blocks) >= 2:
        for a, b in zip(top_blocks, top_blocks[1:]):
            gap = b.y - a.bottom
            if gap < -rules.overlap_tolerance_px:
                continue  # handled by L16 overlap
            nearest = min(allowed_gaps, key=lambda g: abs(g - gap))
            if abs(gap - nearest) > rules.gap_tolerance_px:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L07",
                    component=f"gap({a.role}->{b.role})",
                    node_id=b.node_id,
                    measured=f"{gap:.1f}px",
                    expected=f"one of {[round(g, 1) for g in allowed_gaps]}px (+/-{rules.gap_tolerance_px:g}px)",
                    bounds=(pg.content_rect[0], a.bottom, pg.content_rect[2], max(4.0, gap)),
                    message=f"Vertical gap between {a.role} and {b.role} is {gap:.1f}px (off theme spacing scale).",
                    recommendation="Use theme spacing tokens (spacing.block or named gap presets).",
                    role=b.role,
                )

    # Column gutters inside horizontal rows/compares
    if rules.expected_column_gutter_px is not None:
        for el in pg.elements:
            if el.role not in ("row", "compare"):
                continue
            if "pd-compare--layout-vertical" in el.classes:
                continue
            # Attached request|response exchange rows inside <group> intentionally use 0px gutter
            parent = pg.elements[el.parent_index] if el.parent_index is not None else None
            if el.role == "row" and parent is not None and parent.role == "group":
                continue
            cells = [
                c for c in _children_of(pg, el.index) if c.role in ("row-cell", "compare-side")
            ]
            if not cells and el.role == "compare":
                for sub in _children_of(pg, el.index):
                    cells.extend(c for c in _children_of(pg, sub.index) if c.role == "compare-side")
            cells.sort(key=lambda c: c.x)
            for c1, c2 in zip(cells, cells[1:]):
                gutter = c2.x - c1.right
                exp = rules.expected_column_gutter_px
                if abs(gutter - exp) > rules.gap_tolerance_px and abs(gutter) > rules.gap_tolerance_px:
                    _add(
                        out,
                        rules,
                        pg,
                        tip_num,
                        "L07",
                        component=f"{el.role}-gutter",
                        node_id=el.node_id,
                        measured=f"gutter={gutter:.1f}px",
                        expected=f"{exp:g}px (+/-{rules.gap_tolerance_px:g}px)",
                        bounds=(c1.right, el.y, max(4.0, gutter), el.height),
                        message=f"Horizontal gutter in {el.role} is {gutter:.1f}px instead of {exp:g}px.",
                        recommendation="Align row/compare column gutters to theme spacing.row-gap.",
                        role=el.role,
                    )


# ---------------------------------------------------------------------------
# L08 & L09: Overflow and clipping/hidden content
# ---------------------------------------------------------------------------


def _check_l08_l09(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    if pg.overflow_px > rules.overflow_tolerance_px or pg.width_overflow_px > rules.overflow_tolerance_px:
        _add(
            out,
            rules,
            pg,
            tip_num,
            "L08",
            component="content-region",
            node_id=None,
            measured=f"overflow_y={pg.overflow_px:.1f}px, overflow_x={pg.width_overflow_px:.1f}px",
            expected=f"<= {rules.overflow_tolerance_px:g}px",
            bounds=pg.content_rect,
            message=f"Page content overflows region (v={pg.overflow_px:.1f}px, h={pg.width_overflow_px:.1f}px).",
            recommendation="Tighten content or adjust layout presets so all blocks fit inside the content region.",
        )

    if pg.blocks_missing > 0:
        _add(
            out,
            rules,
            pg,
            tip_num,
            "L09",
            component="content-region",
            node_id=None,
            measured=f"{pg.blocks_rendered}/{pg.blocks_expected} rendered ({pg.blocks_missing} dropped)",
            expected=f"{pg.blocks_expected}/{pg.blocks_expected} rendered",
            bounds=pg.content_rect,
            message=f"{pg.blocks_missing} authored top-level block(s) could not be placed and were dropped.",
            recommendation="Reduce vertical content height so every authored block fits on the fixed page.",
        )

    # Per-element child/line overflow & clipping check
    for el in pg.elements:
        if not el.lines or el.width <= 0 or el.height <= 0:
            continue
        max_line_r = max((ln.last_text_right for ln in el.lines if ln.last_text_right is not None), default=el.padding_box_x)
        max_line_b = max((ln.y + ln.height for ln in el.lines), default=el.padding_box_y)
        h_over = max_line_r - el.padding_box_right
        v_over = max_line_b - el.padding_box_bottom
        if h_over > rules.clip_tolerance_px or v_over > rules.clip_tolerance_px:
            if el.overflow == "hidden":
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L09",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"clipped h={max(0.0, h_over):.1f}px, v={max(0.0, v_over):.1f}px",
                    expected="0px clipped content",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"Content inside overflow:hidden {el.role} extends past box edge and is clipped.",
                    recommendation="Remove fixed height clipping or widen/tighten content so nothing is hidden.",
                    role=el.role,
                )
            else:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L08",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"overhang h={max(0.0, h_over):.1f}px, v={max(0.0, v_over):.1f}px",
                    expected=f"<= {rules.clip_tolerance_px:g}px",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"Text inside {el.role} overhangs its container bounds.",
                    recommendation="Adjust column split or wrap token cleanly without overflowing container bounds.",
                    role=el.role,
                )


# ---------------------------------------------------------------------------
# L10: Unintentional mid-token wrapping
# ---------------------------------------------------------------------------


def _check_l10(
    pg: PageGeometry,
    rules: LayoutRulesConfig,
    tip_num: int | None,
    raw_sources: dict[str, str],
    out: list[LayoutFinding],
) -> None:
    for el in pg.elements:
        if len(el.lines) < 2:
            continue
        if el.role not in (_CODE_ROLES | _PROSE_ROLES):
            continue
        raw = raw_sources.get(el.node_id or "") if el.node_id else None
        raw_lines = [r.strip() for r in raw.splitlines()] if raw else None

        for idx in range(len(el.lines) - 1):
            t1 = el.lines[idx].text.rstrip()
            t2 = el.lines[idx + 1].text.lstrip()
            if not t1 or not t2:
                continue
            # If this is a code surface with raw source and t1 matches an authored source line end,
            # the break was intentional by the author (skip).
            if raw_lines is not None and t1.strip() in raw_lines:
                continue
            # Check for split inside inline <code> or identifier/regex/property token
            split_mid_code = (
                el.lines[idx].runs
                and el.lines[idx + 1].runs
                and el.lines[idx].runs[-1].tag == "code"
                and el.lines[idx + 1].runs[0].tag == "code"
                and el.lines[idx].runs[-1].inline_padding_right == 0.0
                and el.lines[idx + 1].runs[0].inline_padding_left == 0.0
                and not el.lines[idx].text.endswith(" ")
                and not el.lines[idx + 1].text.startswith(" ")
            )
            if el.role in _CODE_ROLES or el.role == "tcell":
                looks_split = bool(_MID_TOKEN_CODE_END_RE.search(t1) and _MID_TOKEN_START_RE.search(t2))
            else:
                looks_split = bool(_MID_TOKEN_PROSE_END_RE.search(t1) and _MID_TOKEN_START_RE.search(t2))
            if split_mid_code or looks_split:
                frag1 = t1[-18:]
                frag2 = t2[:18]
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L10",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"'{frag1}' / '{frag2}'",
                    expected="no mid-token line break",
                    bounds=(
                        el.lines[idx].x,
                        el.lines[idx].y,
                        max(el.lines[idx].width, el.lines[idx + 1].width),
                        (el.lines[idx + 1].y + el.lines[idx + 1].height) - el.lines[idx].y,
                    ),
                    message=f"Token appears split across lines in {el.role}: '{frag1}' / '{frag2}'.",
                    recommendation="Break at a clean delimiter or widen the column/use one token per line.",
                    role=el.role,
                )
                break  # report once per element


# ---------------------------------------------------------------------------
# L11: Orphan words and excessively short final lines
# ---------------------------------------------------------------------------


def _check_l11(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    for el in pg.elements:
        if el.role not in ("paragraph", "note", "result"):
            continue
        if el.role == "note" and any(c.role == "list-item" for c in _children_of(pg, el.index)):
            continue
        lines = [ln for ln in el.lines if ln.text.strip()]
        if len(lines) < rules.orphan_min_lines:
            continue
        # Inspect wrapped continuation tails (both final line and any mid-block
        # pre-line wrapped sentence tail whose previous line approached full width).
        if el.white_space == "pre-line":
            candidate_pairs: list[tuple[LineGeometry, LineGeometry]] = []
            for k in range(1, len(lines)):
                prev_ln, cur_ln = lines[k - 1], lines[k]
                if prev_ln.width >= el.content_box_width * 0.78:
                    # cur_ln is a soft-wrapped continuation of prev_ln; check if it ends a sentence/line shortly
                    is_tail = (k == len(lines) - 1) or cur_ln.text.rstrip().endswith((".", ":", "!", "?"))
                    if is_tail:
                        candidate_pairs.append((prev_ln, cur_ln))
        else:
            candidate_pairs = [(lines[-2], lines[-1])]

        for prev, last in candidate_pairs:
            words = last.text.strip().split()
            ratio = (last.width / prev.width) if prev.width > 1.0 else 1.0
            if len(words) <= rules.orphan_max_words or ratio < rules.orphan_min_width_ratio:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L11",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"final line '{last.text.strip()}' ({len(words)} word, {ratio*100:.0f}% of prev line)",
                    expected=f"> {rules.orphan_max_words} word and >= {rules.orphan_min_width_ratio*100:.0f}% width ratio",
                    bounds=(last.x, last.y, max(last.width, 40.0), last.height),
                    message=f"Orphan/short final line in {el.role}: '{last.text.strip()}'.",
                    recommendation="Tighten wording slightly so the trailing word pulls onto the previous line cleanly.",
                    role=el.role,
                )
                break


# ---------------------------------------------------------------------------
# L12: Vertical centering of labels and icons
# ---------------------------------------------------------------------------


def _check_l12(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    for el in pg.elements:
        if el.role in _CENTERED_LABEL_ROLES and len(el.lines) == 1:
            ln = el.lines[0]
            top_gap = ln.y - el.padding_box_y
            bottom_gap = el.padding_box_bottom - (ln.y + ln.height)
            delta = abs(top_gap - bottom_gap)
            if delta > rules.center_tolerance_px:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L12",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"top={top_gap:.1f}px, bottom={bottom_gap:.1f}px (delta={delta:.1f}px)",
                    expected=f"|top - bottom| <= {rules.center_tolerance_px:g}px",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"Single-line label {el.role} is vertically off-center by {delta:.1f}px.",
                    recommendation="Check line-height and flex align-items: center geometry.",
                    role=el.role,
                )
        elif el.role == "browser":
            icons = [c for c in _children_of(pg, el.index) if c.role == "browser-icon"]
            if icons and el.lines:
                ic = icons[0]
                ln = el.lines[0]
                ic_mid = ic.y + ic.height / 2.0
                ln_mid = ln.y + ln.height / 2.0
                delta = abs(ic_mid - ln_mid)
                if delta > rules.center_tolerance_px:
                    _add(
                        out,
                        rules,
                        pg,
                        tip_num,
                        "L12",
                        component="browser-icon",
                        node_id=el.node_id,
                        measured=f"icon_mid={ic_mid:.1f}px vs line_mid={ln_mid:.1f}px (delta={delta:.1f}px)",
                        expected=f"delta <= {rules.center_tolerance_px:g}px",
                        bounds=(ic.x, ic.y, ic.width, ic.height),
                        message=f"Browser lock icon is vertically offset from URL text by {delta:.1f}px.",
                        recommendation="Adjust browser icon vertical-align / cap-height offset.",
                        role="browser-icon",
                    )


# ---------------------------------------------------------------------------
# L13: Subtitle line-count budget
# ---------------------------------------------------------------------------


def _check_l13(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    for el in pg.elements:
        if el.role != "page-title":
            continue
        n_lines = len([ln for ln in el.lines if ln.text.strip()])
        if n_lines > rules.subtitle_max_lines:
            _add(
                out,
                rules,
                pg,
                tip_num,
                "L13",
                component="page-title",
                node_id=el.node_id,
                measured=f"{n_lines} lines",
                expected=f"<= {rules.subtitle_max_lines} line(s)",
                bounds=(el.x, el.y, el.width, el.height),
                message=f"Page subtitle wraps to {n_lines} lines (budget: {rules.subtitle_max_lines}).",
                recommendation="Tighten the subtitle wording to fit on a single line at original font size.",
                role="page-title",
            )


# ---------------------------------------------------------------------------
# L14: Content-area utilization and whitespace balance
# ---------------------------------------------------------------------------


def _check_l14(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    if pg.kind in rules.utilization_exclude_kinds:
        return
    if pg.content_available <= 0:
        return
    ratio = pg.content_used / pg.content_available
    void_px = max(0.0, pg.content_available - pg.content_used)
    low = ratio < rules.min_utilization_ratio
    void_too_large = (
        rules.max_bottom_void_px is not None and void_px > rules.max_bottom_void_px
    )
    if low or void_too_large:
        exp_parts = [f">= {rules.min_utilization_ratio*100:.0f}% utilization"]
        if rules.max_bottom_void_px is not None:
            exp_parts.append(f"bottom void <= {rules.max_bottom_void_px:g}px")
        bounds = None
        if pg.content_rect is not None:
            cx, cy, cw, ch = pg.content_rect
            bounds = (cx, cy + pg.content_used, cw, max(4.0, void_px))
        _add(
            out,
            rules,
            pg,
            tip_num,
            "L14",
            component="content-region",
            node_id=None,
            measured=f"used={pg.content_used:.0f}/{pg.content_available:.0f}px ({ratio*100:.1f}%, void={void_px:.0f}px)",
            expected=", ".join(exp_parts),
            bounds=bounds,
            message=f"Low content-area utilization ({ratio*100:.1f}%, {void_px:.0f}px empty bottom void).",
            recommendation="Rebalance panel heights, vertical padding, or layout structure to utilize spare canvas cleanly.",
        )


# ---------------------------------------------------------------------------
# L15: Font family, weight and size compliance
# ---------------------------------------------------------------------------


def _check_l15(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    seen_issues: set[tuple[str, str]] = set()
    allowed_fams = set(rules.allowed_font_families)
    allowed_sizes = set(round(s, 1) for s in rules.allowed_font_sizes_px)

    for el in pg.elements:
        for ln in el.lines:
            for run in ln.runs:
                if not run.text.strip():
                    continue
                primary = run.font_family[0] if run.font_family else ""
                if allowed_fams and primary and primary not in allowed_fams:
                    key = ("family", f"{el.role}:{primary}")
                    if key not in seen_issues:
                        seen_issues.add(key)
                        _add(
                            out,
                            rules,
                            pg,
                            tip_num,
                            "L15",
                            component=el.role,
                            node_id=el.node_id,
                            measured=f"font-family={primary!r}",
                            expected=f"one of {sorted(allowed_fams)}",
                            bounds=(el.x, el.y, el.width, el.height),
                            message=f"Unregistered font family {primary!r} used in {el.role}.",
                            recommendation="Use theme-pinned local font roles only.",
                            role=el.role,
                        )
                if rules.forbid_synthetic_weights and primary in rules.registered_weights_by_family:
                    valid_w = rules.registered_weights_by_family[primary]
                    if run.font_weight not in valid_w:
                        key = ("weight", f"{el.role}:{primary}:{run.font_weight}")
                        if key not in seen_issues:
                            seen_issues.add(key)
                            _add(
                                out,
                                rules,
                                pg,
                                tip_num,
                                "L15",
                                component=el.role,
                                node_id=el.node_id,
                                measured=f"font-weight={run.font_weight} on {primary!r}",
                                expected=f"registered weights {list(valid_w)} (no synthetic weight)",
                                bounds=(el.x, el.y, el.width, el.height),
                                message=f"Synthetic font weight {run.font_weight} requested on {primary!r} in {el.role}.",
                                recommendation="Use a verified font binary role or regular weight 400.",
                                role=el.role,
                            )
                if allowed_sizes and round(run.font_size, 1) not in allowed_sizes:
                    key = ("size", f"{el.role}:{round(run.font_size, 1)}")
                    if key not in seen_issues:
                        seen_issues.add(key)
                        _add(
                            out,
                            rules,
                            pg,
                            tip_num,
                            "L15",
                            component=el.role,
                            node_id=el.node_id,
                            measured=f"font-size={run.font_size:.1f}px",
                            expected=f"one of {sorted(allowed_sizes)}px",
                            bounds=(el.x, el.y, el.width, el.height),
                            message=f"Off-scale font size {run.font_size:.1f}px in {el.role}.",
                            recommendation="Use configured theme typography scale tokens (no global font shrinking).",
                            role=el.role,
                        )
        # Role-specific expected weight/size
        if el.role in rules.expected_role_sizes_px and el.lines:
            exp_sz = rules.expected_role_sizes_px[el.role]
            actual_sz = el.font_size
            if abs(actual_sz - exp_sz) > 0.5:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L15",
                    component=el.role,
                    node_id=el.node_id,
                    measured=f"font-size={actual_sz:.1f}px",
                    expected=f"{exp_sz:g}px",
                    bounds=(el.x, el.y, el.width, el.height),
                    message=f"{el.role} font size {actual_sz:.1f}px does not match expected {exp_sz:g}px.",
                    recommendation=f"Restore {el.role} font size to {exp_sz:g}px.",
                    role=el.role,
                )


# ---------------------------------------------------------------------------
# L16: Unintended component overlap
# ---------------------------------------------------------------------------


def _is_ancestor(pg: PageGeometry, maybe_anc: int, idx: int) -> bool:
    cur = pg.elements[idx].parent_index
    while cur is not None:
        if cur == maybe_anc:
            return True
        cur = pg.elements[cur].parent_index
    return False


def _check_l16(
    pg: PageGeometry, rules: LayoutRulesConfig, tip_num: int | None, out: list[LayoutFinding]
) -> None:
    leaf_roles = {
        "paragraph",
        "codeblock",
        "request",
        "response",
        "terminal",
        "browser",
        "note",
        "result",
        "table",
        "media",
        "section-tag",
        "section-description",
        "compare-label",
        "step",
    }
    candidates = [
        e
        for e in pg.elements
        if e.role in leaf_roles and _inside_content(pg, e) and e.width > 0 and e.height > 0
    ]
    tol = rules.overlap_tolerance_px
    for i in range(len(candidates)):
        a = candidates[i]
        for j in range(i + 1, len(candidates)):
            b = candidates[j]
            if _is_ancestor(pg, a.index, b.index) or _is_ancestor(pg, b.index, a.index):
                continue
            ix1 = max(a.x, b.x)
            iy1 = max(a.y, b.y)
            ix2 = min(a.right, b.right)
            iy2 = min(a.bottom, b.bottom)
            if (ix2 - ix1) > tol and (iy2 - iy1) > tol:
                _add(
                    out,
                    rules,
                    pg,
                    tip_num,
                    "L16",
                    component=f"{a.role}<->{b.role}",
                    node_id=b.node_id or a.node_id,
                    measured=f"overlap {ix2-ix1:.1f}x{iy2-iy1:.1f}px",
                    expected=f"<= {tol:g}px overlap",
                    bounds=(ix1, iy1, ix2 - ix1, iy2 - iy1),
                    message=f"Components {a.role} and {b.role} overlap by {ix2-ix1:.1f}x{iy2-iy1:.1f}px.",
                    recommendation="Remove conflicting absolute positioning or negative margins.",
                )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _raw_sources_map(build: BuildResult) -> dict[str, str]:
    out: dict[str, str] = {}
    for nid, ref in build.node_map.items():
        raw = getattr(ref.node, "raw", None)
        if isinstance(raw, str):
            out[nid] = raw
    return out


def inspect_layout(
    document: Document,
    build: BuildResult,
    theme: Theme,
    rules: LayoutRulesConfig | None = None,
    *,
    tip_numbers: dict[int, int | None] | None = None,
    geometries: list[PageGeometry] | None = None,
) -> LayoutAuditReport:
    """Run all generic L01-L16 checks against the rendered document geometry."""
    cfg = rules if rules is not None else default_layout_rules(theme)
    if geometries is None:
        if build.rendered is None:
            raise ValueError("build has no rendered backend document to inspect")
        geoms = build.rendered.extract_geometry()
    else:
        geoms = list(geometries)

    raw_sources = _raw_sources_map(build)
    expected_blocks = {i: len(p.children) for i, p in enumerate(document.pages)}

    enriched_geoms: list[PageGeometry] = []
    findings: list[LayoutFinding] = []

    for pg in geoms:
        exp = expected_blocks.get(pg.index, pg.blocks_rendered)
        missing = max(0, exp - pg.blocks_rendered)
        epg = PageGeometry(
            index=pg.index,
            page_id=pg.page_id,
            kind=pg.kind,
            template=pg.template,
            page_rect=pg.page_rect,
            header_rect=pg.header_rect,
            content_rect=pg.content_rect,
            footer_rect=pg.footer_rect,
            elements=pg.elements,
            content_used=pg.content_used,
            content_available=pg.content_available,
            overflow_px=pg.overflow_px,
            width_overflow_px=pg.width_overflow_px,
            blocks_expected=exp,
            blocks_rendered=pg.blocks_rendered,
            blocks_missing=missing,
        )
        enriched_geoms.append(epg)
        tip_num = (
            tip_numbers.get(epg.index)
            if tip_numbers is not None
            else (
                document.pages[epg.index].metadata.get("page_number")
                if epg.index < len(document.pages)
                and isinstance(document.pages[epg.index].metadata.get("page_number"), int)
                else None
            )
        )

        _check_l01(epg, cfg, tip_num, findings)
        _check_l02_l03(epg, cfg, tip_num, findings)
        _check_l04_l05_l06(epg, cfg, tip_num, findings)
        _check_l07(epg, cfg, tip_num, findings)
        _check_l08_l09(epg, cfg, tip_num, findings)
        _check_l10(epg, cfg, tip_num, raw_sources, findings)
        _check_l11(epg, cfg, tip_num, findings)
        _check_l12(epg, cfg, tip_num, findings)
        _check_l13(epg, cfg, tip_num, findings)
        _check_l14(epg, cfg, tip_num, findings)
        _check_l15(epg, cfg, tip_num, findings)
        _check_l16(epg, cfg, tip_num, findings)

    # Sort findings deterministically
    findings.sort(key=lambda f: (f.page_index, f.id, f.node_id or "", f.component))
    summary_by_rule = {rid: {"errors": 0, "warnings": 0} for rid in ALL_RULE_IDS}
    for f in findings:
        bucket = summary_by_rule[f.id]
        if f.severity == "error":
            bucket["errors"] += 1
        else:
            bucket["warnings"] += 1

    error_count = sum(1 for f in findings if f.severity == "error")
    warning_count = sum(1 for f in findings if f.severity == "warning")

    pages_summary: list[dict[str, Any]] = []
    for epg in enriched_geoms:
        pf = [f for f in findings if f.page_index == epg.index]
        tip_num = (
            tip_numbers.get(epg.index)
            if tip_numbers is not None
            else (
                document.pages[epg.index].metadata.get("page_number")
                if epg.index < len(document.pages)
                and isinstance(document.pages[epg.index].metadata.get("page_number"), int)
                else None
            )
        )
        util_ratio = (
            round(epg.content_used / epg.content_available, 4)
            if epg.content_available > 0
            else None
        )
        pages_summary.append(
            {
                "index": epg.index,
                "page_id": epg.page_id,
                "tip_number": tip_num,
                "kind": epg.kind,
                "template": epg.template,
                "content_used_px": round(epg.content_used, 1),
                "content_available_px": round(epg.content_available, 1),
                "utilization_ratio": util_ratio,
                "error_count": sum(1 for f in pf if f.severity == "error"),
                "warning_count": sum(1 for f in pf if f.severity == "warning"),
                "finding_ids": sorted({f.id for f in pf}),
            }
        )

    payload: dict[str, Any] = {
        "schema_version": LAYOUT_AUDIT_SCHEMA_VERSION,
        "document": document.doc_id,
        "theme": theme.id,
        "geometry_source": "weasyprint-box-tree",
        "pages_audited": len(enriched_geoms),
        "error_count": error_count,
        "warning_count": warning_count,
        "passed": error_count == 0,
        "summary_by_rule": summary_by_rule,
        "pages": pages_summary,
        "findings": [f.to_dict() for f in findings],
    }
    return LayoutAuditReport(
        payload=payload,
        findings=tuple(findings),
        geometries=tuple(enriched_geoms),
    )
