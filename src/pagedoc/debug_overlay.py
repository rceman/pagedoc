"""Visual Debug Overlay renderer for the PageDoc Layout Inspector (Phase 4).

Generates three separate outputs without ever modifying the publication PDF:
  1. Clean rendered page PNG (rasterized from the untouched PDF bytes)
  2. Colorblind-safe diagnostic overlay PNG (Cyan bounds, Yellow padding/gaps,
     Purple text baselines, Orange violation badges + distinct line patterns)
  3. Machine-readable deterministic JSON inspection report
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .backends.base import PageGeometry
from .layout_inspector import LayoutAuditReport, LayoutFinding

# Colorblind-safe Okabe-Ito-derived RGBA palette:
_CYAN = (0, 180, 216, 220)           # Solid: component boundaries
_YELLOW_FILL = (240, 228, 66, 48)    # Translucent fill: padding & gutters
_YELLOW_STROKE = (240, 228, 66, 210) # Dashed: padding & spacing bounds
_PURPLE = (204, 121, 167, 220)       # Dotted: text baselines
_ORANGE = (230, 159, 0, 255)         # Double-dashed + badge: detected violations
_BADGE_BG = (16, 18, 26, 235)
_WHITE = (255, 255, 255, 255)

_BOUNDARY_ROLES = frozenset(
    {
        "page-title",
        "section-tag",
        "section-description",
        "row",
        "compare",
        "group",
        "codeblock",
        "request",
        "response",
        "terminal",
        "browser",
        "note",
        "result",
        "table",
        "paragraph",
    }
)


def _draw_dashed_line(draw, p1, p2, color, width: int = 2, dash: int = 12, gap: int = 8) -> None:
    x1, y1 = p1
    x2, y2 = p2
    dx = x2 - x1
    dy = y2 - y1
    dist = (dx * dx + dy * dy) ** 0.5
    if dist <= 0:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(pos + dash, dist)
        draw.line(
            [(x1 + ux * pos, y1 + uy * pos), (x1 + ux * end, y1 + uy * end)],
            fill=color,
            width=width,
        )
        pos += dash + gap


def _draw_dashed_rect(draw, rect, color, width: int = 2, dash: int = 14, gap: int = 8) -> None:
    x1, y1, x2, y2 = rect
    _draw_dashed_line(draw, (x1, y1), (x2, y1), color, width, dash, gap)
    _draw_dashed_line(draw, (x2, y1), (x2, y2), color, width, dash, gap)
    _draw_dashed_line(draw, (x2, y2), (x1, y2), color, width, dash, gap)
    _draw_dashed_line(draw, (x1, y2), (x1, y1), color, width, dash, gap)


def _load_font(size: int):
    from PIL import ImageFont

    candidates = [
        Path(__file__).resolve().parent / "theme" / "builtin" / "fonts" / "RobotoMono-Regular.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
    ]
    for p in candidates:
        if p.is_file():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def draw_debug_overlay(
    clean_img,
    geometry: PageGeometry,
    findings: tuple[LayoutFinding, ...],
):
    """Composite a colorblind-safe diagnostic overlay onto a copy of ``clean_img``."""
    from PIL import Image, ImageDraw

    base = clean_img.convert("RGBA")
    W, H = base.size
    scale_x = W / geometry.page_rect[2] if geometry.page_rect and geometry.page_rect[2] > 0 else 1.0
    scale_y = H / geometry.page_rect[3] if geometry.page_rect and geometry.page_rect[3] > 0 else 1.0

    def sx(v: float) -> float:
        return v * scale_x

    def sy(v: float) -> float:
        return v * scale_y

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font_sm = _load_font(max(16, int(20 * scale_x)))
    font_lg = _load_font(max(16, int(20 * scale_x)))

    # 1) Content region outer guide (subtle dashed cyan)
    if geometry.content_rect is not None:
        cx, cy, cw, ch = geometry.content_rect
        _draw_dashed_rect(
            draw, (sx(cx), sy(cy), sx(cx + cw), sy(cy + ch)), (0, 180, 216, 130), width=2, dash=18, gap=10
        )

    # 2) Yellow padding regions & Cyan component boundaries & Purple baselines
    for el in geometry.elements:
        if el.width <= 0 or el.height <= 0:
            continue
        if el.role in _BOUNDARY_ROLES:
            x1, y1, x2, y2 = sx(el.x), sy(el.y), sx(el.right), sy(el.bottom)
            # Yellow translucent padding bands (top, right, bottom, left)
            pt, pr, pb, pl = el.padding
            bt, br, bb, bl = el.border
            px1, py1 = sx(el.x + bl), sy(el.y + bt)
            px2, py2 = sx(el.right - br), sy(el.bottom - bb)
            cx1, cy1 = sx(el.x + bl + pl), sy(el.y + bt + pt)
            cx2, cy2 = sx(el.right - br - pr), sy(el.bottom - bb - pb)
            if pt > 0.5:
                draw.rectangle([px1, py1, px2, cy1], fill=_YELLOW_FILL)
            if pb > 0.5:
                draw.rectangle([px1, cy2, px2, py2], fill=_YELLOW_FILL)
            if pl > 0.5:
                draw.rectangle([px1, cy1, cx1, cy2], fill=_YELLOW_FILL)
            if pr > 0.5:
                draw.rectangle([cx2, cy1, px2, cy2], fill=_YELLOW_FILL)
            if any(v > 0.5 for v in (pt, pr, pb, pl)):
                _draw_dashed_rect(draw, (cx1, cy1, cx2, cy2), _YELLOW_STROKE, width=2, dash=8, gap=6)

            # Cyan solid component border
            draw.rectangle([x1, y1, x2, y2], outline=_CYAN, width=2)

        # Purple dotted text baselines
        for ln in el.lines:
            if ln.first_text_x is None or ln.last_text_right is None:
                continue
            by = sy(ln.baseline_y)
            _draw_dashed_line(
                draw,
                (sx(ln.first_text_x), by),
                (sx(ln.last_text_right), by),
                _PURPLE,
                width=2,
                dash=4,
                gap=6,
            )

    # 3) Orange violation overlays (double-dashed box + labeled dark pill)
    placed_badges: list[tuple[float, float, float, float]] = []
    for f in findings:
        if f.bounds is None:
            continue
        bx, by, bw, bh = f.bounds
        x1, y1, x2, y2 = sx(bx), sy(by), sx(bx + max(bw, 24.0)), sy(by + max(bh, 18.0))
        _draw_dashed_rect(draw, (x1, y1, x2, y2), _ORANGE, width=4, dash=14, gap=6)
        _draw_dashed_rect(draw, (x1 + 5, y1 + 5, max(x1 + 6, x2 - 5), max(y1 + 6, y2 - 5)), _ORANGE, width=2, dash=6, gap=6)

        sev_tag = "ERR" if f.severity == "error" else "WARN"
        label = f"[{f.id} {sev_tag}] {f.measured} | exp: {f.expected}"
        if len(label) > 78:
            label = label[:75] + "..."
        tb = draw.textbbox((0, 0), label, font=font_sm)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        pill_x = max(8.0, min(x1, W - tw - 24.0))
        pill_y = max(8.0, y1 - th - 14.0)
        # Nudge badge downward if it collides with an earlier badge
        for _ in range(12):
            box_c = (pill_x, pill_y, pill_x + tw + 16, pill_y + th + 10)
            if any(
                not (box_c[2] < ob[0] or box_c[0] > ob[2] or box_c[3] < ob[1] or box_c[1] > ob[3])
                for ob in placed_badges
            ):
                pill_y = min(H - th - 16.0, pill_y + th + 14.0)
            else:
                break
        pill_rect = (pill_x, pill_y, pill_x + tw + 16, pill_y + th + 10)
        placed_badges.append(pill_rect)
        draw.rectangle(pill_rect, fill=_BADGE_BG, outline=_ORANGE, width=3)
        draw.text((pill_x + 8, pill_y + 4), label, fill=_ORANGE if f.severity == "error" else _WHITE, font=font_sm)

    # 4) Compact legend strip anchored in the top-left corner (outside content text)
    err_n = sum(1 for f in findings if f.severity == "error")
    warn_n = sum(1 for f in findings if f.severity == "warning")
    legend = (
        f"LAYOUT INSPECTOR  |  page={geometry.page_id}  |  errors={err_n}  warnings={warn_n}  ||  "
        "CYAN [solid]=bounds   YELLOW [dashed]=padding/gaps   PURPLE [dotted]=baselines   ORANGE [double]=violations"
    )
    lb = draw.textbbox((0, 0), legend, font=font_lg)
    lw, lh = lb[2] - lb[0], lb[3] - lb[1]
    draw.rectangle([16, 12, min(W - 16, 40 + lw), 28 + lh], fill=_BADGE_BG, outline=_CYAN, width=2)
    draw.text((28, 18), legend, fill=_WHITE, font=font_lg)

    return Image.alpha_composite(base, overlay).convert("RGB")


def render_debug_artifacts(
    compiled,
    audit_report: LayoutAuditReport,
    out_dir: str | os.PathLike[str],
    *,
    page_indices: list[int] | None = None,
    page_labels: dict[int, str] | None = None,
    dpi: int = 96,
) -> dict[str, Any]:
    """Emit (1) clean PNGs, (2) diagnostic overlay PNGs, and (3) JSON report.

    Reads the canonical untouched PDF bytes from ``compiled`` and never alters
    publication PDF serialization.
    """
    import pypdfium2 as pdfium

    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)

    # Write machine-readable JSON inspection report
    json_path = dest / "layout-audit.json"
    json_path.write_text(audit_report.to_json(), encoding="utf-8")

    # Rasterize untouched publication PDF bytes
    pdf_bytes = compiled._build.rendered.pdf_bytes()
    pdf_doc = pdfium.PdfDocument(pdf_bytes)
    scale = dpi / 72.0
    indices = (
        page_indices
        if page_indices is not None
        else list(range(len(audit_report.geometries)))
    )

    emitted_pages: list[dict[str, Any]] = []
    try:
        for idx in indices:
            if idx < 0 or idx >= len(audit_report.geometries):
                continue
            geom = audit_report.geometries[idx]
            label = (
                page_labels[idx]
                if page_labels and idx in page_labels
                else f"{idx:03d}-{geom.page_id}"
            )
            clean_img = pdf_doc[idx].render(scale=scale).to_pil()
            clean_path = dest / f"{label}.clean.png"
            clean_img.save(clean_path)

            page_findings = audit_report.findings_for_page(idx)
            debug_img = draw_debug_overlay(clean_img, geom, page_findings)
            debug_path = dest / f"{label}.debug.png"
            debug_img.save(debug_path)

            emitted_pages.append(
                {
                    "index": idx,
                    "page_id": geom.page_id,
                    "label": label,
                    "clean_png": str(clean_path),
                    "debug_png": str(debug_path),
                    "errors": sum(1 for f in page_findings if f.severity == "error"),
                    "warnings": sum(1 for f in page_findings if f.severity == "warning"),
                }
            )
    finally:
        pdf_doc.close()

    return {
        "json_report": str(json_path),
        "pages": emitted_pages,
    }
