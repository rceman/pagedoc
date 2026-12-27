"""WeasyPrint adapter — the sole authoritative fixed-page layout backend.

The central M2 invariant: **what PageDoc measures is exactly what PageDoc
emits.** ``render()`` performs ONE ``HTML.render()`` layout pass and
returns a ``RenderedDocument`` wrapping the resulting WeasyPrint
``Document``. Diagnostics read ``rendered.layout`` (computed from that
same Document's box tree) and ``write_pdf``/``pdf_bytes`` serialize that
same Document — the PDF is never produced by re-laying out the HTML.

Public API used:

- ``weasyprint.HTML(string=..., base_url=...).render()`` -> Document
- ``Document.pages`` -> physical page list
- ``Document.write_pdf(...)`` -> PDF bytes / file

Private API used (isolated here per ARCHITECTURE.md section 12):

- ``Page._page_box``: the rendered box tree root. WeasyPrint exposes no
  public layout-box API; box positions/sizes are required to measure
  content-region usage and attribute overflow to authored nodes. Box
  attributes consumed: ``element.attrib`` (our ``data-pd-*`` markers),
  ``element_tag``, ``position_x``/``position_y``, ``width``, ``height``,
  ``children``. Verified by the compatibility probe (below) against the
  WeasyPrint series listed in ``SUPPORTED_WEASYPRINT_MAJOR``.

Compatibility contract: the supported dependency range is ``>=66,<69``
(pyproject.toml). ``ensure_backend_compatible()`` runs once per process
before the first layout pass and fails fast when the installed version
is outside the supported series or when the private box-tree surface
no longer provides what the adapter reads. It deliberately performs a
real render — a version-string check alone cannot detect a changed
private API.

Determinism: ``SOURCE_DATE_EPOCH`` is set to a fixed value around PDF
serialization because fontTools embeds a timestamp in embedded font
``head`` tables otherwise. This makes PDF output byte-identical for
identical inputs.
"""

from __future__ import annotations

import math
import os
from contextlib import contextmanager
from typing import Iterator

import weasyprint
from weasyprint import HTML

from ..errors import Diagnostic, PageDocError
from .base import (
    DocumentLayout,
    ElementGeometry,
    LineGeometry,
    PageGeometry,
    PageLayout,
    PlacedBox,
    TextRunGeometry,
)

#: WeasyPrint major versions the adapter supports. Each series is verified
#: by ``ensure_backend_compatible()`` (a real probe render, not just a
#: version string check) plus the test suite's layout/raster tests.
SUPPORTED_WEASYPRINT_MAJOR: tuple[int, ...] = (66, 67, 68)

#: The private box-tree surface the measurement walk depends on.
_REQUIRED_BOX_ATTRS: tuple[str, ...] = (
    "position_x",
    "position_y",
    "width",
    "height",
    "children",
)

_probe_done = False

# Fixed epoch (2023-11-14) — only used to neutralize embedded timestamps.
_SOURCE_DATE_EPOCH = "1700000000"

# Sub-pixel slack below which a crossing is considered rendering noise,
# not a real overflow. Half a CSS pixel is invisible at any render scale
# and absorbs backend rounding on collapsed table borders/flex edges.
_EPSILON = 0.5


@contextmanager
def _fixed_epoch() -> Iterator[None]:
    previous = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ["SOURCE_DATE_EPOCH"] = _SOURCE_DATE_EPOCH
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
        else:
            os.environ["SOURCE_DATE_EPOCH"] = previous


class RenderedDocument:
    """A measured WeasyPrint Document ready for serialization.

    ``layout`` is computed once at construction from the box tree of
    ``document``; ``write_pdf``/``pdf_bytes`` serialize the same object.
    """

    def __init__(self, document) -> None:
        self._document = document  # weasyprint.document.Document
        self.layout = _measure(document)

    @property
    def physical_page_count(self) -> int:
        return len(self._document.pages)

    def write_pdf(self, out_path: str) -> None:
        with _fixed_epoch():
            self._document.write_pdf(out_path)

    def pdf_bytes(self) -> bytes:
        with _fixed_epoch():
            return self._document.write_pdf()

    def extract_geometry(self) -> list[PageGeometry]:
        """Read-only extraction of post-layout geometry for all pages."""
        return _extract_document_geometry(self._document, self.layout)

    def measure_equalize_heights(self) -> dict[str, float]:
        """Measure target equalized border-box heights for declared
        ``data-pd-equalize`` composition groups."""
        return _measure_equalize_heights(self._document)


def backend_version() -> str:
    """Installed WeasyPrint version string (informational)."""

    return str(getattr(weasyprint, "__version__", "unknown"))


def supported_version(version: str) -> bool:
    """True when ``version`` (e.g. ``"68.0"``) is a supported series."""

    try:
        major = int(str(version).split(".", 1)[0])
    except (TypeError, ValueError):
        return False
    return major in SUPPORTED_WEASYPRINT_MAJOR


def _backend_error(message: str) -> PageDocError:
    return PageDocError(Diagnostic("weasyprint-backend", 0, 0, message))


def ensure_backend_compatible() -> None:
    """Fail fast when the installed WeasyPrint is unsupported.

    Runs at most once per process (before the first real layout pass) and
    performs a real probe render so a changed private box-tree surface is
    detected even on a nominally supported version. Raises
    ``PageDocError`` naming the installed version and the missing surface.
    """

    global _probe_done
    if _probe_done:
        return
    version = backend_version()
    if not supported_version(version):
        supported = ", ".join(f"{m}.x" for m in SUPPORTED_WEASYPRINT_MAJOR)
        raise _backend_error(
            f"unsupported WeasyPrint version {version}; supported series: "
            f"{supported}. The fixed-page adapter reads the private box-tree "
            f"API (Page._page_box), which is only verified on those versions."
        )
    document = HTML(
        string='<div data-pd-page="probe"><div data-pd-region="content">'
        '<div data-pd-node="n0">x</div></div></div>'
    ).render()
    page = document.pages[0]
    root = getattr(page, "_page_box", None)
    if root is None:
        raise _backend_error(
            f"WeasyPrint {version} no longer exposes Page._page_box; "
            f"the adapter cannot measure layout"
        )
    found = {"node": False, "region": False}
    stack = [root]
    while stack:
        box = stack.pop()
        for attr in _REQUIRED_BOX_ATTRS:
            if not hasattr(box, attr):
                raise _backend_error(
                    f"WeasyPrint {version} box tree changed: boxes lack "
                    f"'{attr}'"
                )
        element = getattr(box, "element", None)
        marker = getattr(element, "attrib", {}).get("data-pd-node")
        region = getattr(element, "attrib", {}).get("data-pd-region")
        if marker is not None:
            found["node"] = True
        if region == "content":
            found["region"] = True
        stack.extend(getattr(box, "children", ()) or ())
    missing = [k for k, ok in found.items() if not ok]
    if missing:
        raise _backend_error(
            f"WeasyPrint {version} probe failed: box tree no longer "
            f"exposes {'/'.join(missing)} markers (element.attrib)"
        )
    _probe_done = True


def render(html_text: str, base_url: str) -> RenderedDocument:
    """Perform the authoritative layout pass and return the measured
    document. Serialization reuses the same Document."""

    ensure_backend_compatible()
    return RenderedDocument(HTML(string=html_text, base_url=base_url).render())


def layout_document(html_text: str, base_url: str) -> DocumentLayout:
    """Compatibility helper: render + measure, discarding the document."""

    return render(html_text, base_url).layout


def write_pdf(html_text: str, base_url: str, out_path: str) -> None:
    render(html_text, base_url).write_pdf(out_path)


def pdf_bytes(html_text: str, base_url: str) -> bytes:
    return render(html_text, base_url).pdf_bytes()


# ---------------------------------------------------------------------
# private box-tree inspection — everything below is the documented,
# isolated use of weasyprint.formatting_structure internals
# ---------------------------------------------------------------------


def _attrib(box) -> dict:
    element = getattr(box, "element", None)
    return getattr(element, "attrib", {}) or {}


def _walk(box, depth: int = 0) -> Iterator:
    yield box, depth
    for child in getattr(box, "children", None) or ():
        yield from _walk(child, depth + 1)


def _measure(document) -> DocumentLayout:
    layout = DocumentLayout(physical_page_count=len(document.pages))
    for idx, page in enumerate(document.pages):
        layout.pages.append(_measure_page(page, idx))
    return layout


def _measure_page(page, index: int) -> PageLayout:
    root = page._page_box  # private API: see module docstring
    result = PageLayout(index=index)

    page_box = None
    content_box = None
    for box, _depth in _walk(root):
        attrs = _attrib(box)
        if "data-pd-page" in attrs and page_box is None:
            page_box = box
            result.page_id = attrs["data-pd-page"]
            result.page_node_id = attrs.get("data-pd-node")
        if attrs.get("data-pd-region") == "content" and content_box is None:
            content_box = box
    if content_box is None:
        return result

    region_top = content_box.position_y
    region_bottom = region_top + content_box.height
    region_left = content_box.position_x
    region_right = region_left + content_box.width
    result.content_available = content_box.height
    result.content_rect = (
        content_box.position_x,
        content_box.position_y,
        content_box.width,
        content_box.height,
    )

    # Every authored-node box under the content region (document order),
    # plus the top-level subset used by the block-count contract.
    placed: list[PlacedBox] = []
    blocks: list[PlacedBox] = []
    direct = {
        id(child)
        for child in getattr(content_box, "children", None) or ()
    }
    for box, _depth in _walk(content_box):
        nid = _attrib(box).get("data-pd-node")
        if not nid:
            continue
        placed_box = PlacedBox(
            node_id=nid,
            x=box.position_x,
            y=box.position_y,
            width=box.width,
            height=box.height,
        )
        placed.append(placed_box)
        if id(box) in direct:
            blocks.append(placed_box)
    result.placed = placed
    result.blocks = blocks
    result.block_count = len(blocks)

    max_bottom = region_top
    max_right = region_left
    # Deepest authored node whose rendered bounds cross a region boundary.
    # (node_id, depth, vertical overhang, horizontal overhang)
    best: tuple[str, int, float, float] | None = None
    for box, depth in _walk(content_box):
        if box is content_box:
            continue  # region edges themselves are not overflow
        bottom = box.position_y + box.height
        right = box.position_x + box.width
        if bottom > max_bottom:
            max_bottom = bottom
        if right > max_right:
            max_right = right
        nid = _attrib(box).get("data-pd-node")
        if not nid:
            continue
        v_over = bottom - region_bottom
        h_over = right - region_right
        if v_over <= _EPSILON and h_over <= _EPSILON:
            continue
        cand = (nid, depth, max(v_over, 0.0), max(h_over, 0.0))
        if best is None or depth > best[1] or (depth == best[1] and max(v_over, h_over) > max(best[2], best[3])):
            best = cand

    result.content_used = max(0.0, max_bottom - region_top)
    v_total = max(0.0, max_bottom - region_bottom)
    h_total = max(0.0, max_right - region_right)
    result.overflow_px = v_total if v_total > _EPSILON else 0.0
    result.width_overflow_px = h_total if h_total > _EPSILON else 0.0

    last_block: PlacedBox | None = None
    for blk in blocks:
        if last_block is None or blk.bottom >= last_block.bottom:
            last_block = blk
    result.last_block_id = last_block.node_id if last_block else None

    if best is not None:
        nid, _depth, v_over, h_over = best
        result.overflow_node_id = nid
        result.overflow_axis = "vertical" if v_over >= h_over else "horizontal"
    return result


# ---------------------------------------------------------------------
# rich post-layout geometry & equal-height measurement (read-only)
# ---------------------------------------------------------------------

_TRACKED_CLASSES = frozenset(
    {
        "pd-page-group",
        "pd-page-title",
        "pd-page-number",
        "pd-section",
        "pd-section-heading",
        "pd-section-tag",
        "pd-section-description",
        "pd-row",
        "pd-row-cell",
        "pd-compare",
        "pd-compare-sides",
        "pd-compare-side",
        "pd-compare-label",
        "pd-group",
        "pd-codeblock",
        "pd-request",
        "pd-response",
        "pd-terminal",
        "pd-browser",
        "pd-browser-secure",
        "pd-browser-bar",
        "pd-note",
        "pd-result",
        "pd-table-wrap",
        "pd-table",
        "pd-trow",
        "pd-tcell",
        "pd-media",
        "pd-media-caption",
        "pd-flow",
        "pd-step",
        "pd-request-title",
        "pd-response-title",
        "pd-codeblock-title",
    }
)

_LEAF_LINE_ROLES = frozenset(
    {
        "page-group",
        "page-title",
        "page-number",
        "section-tag",
        "section-description",
        "compare-label",
        "figcaption",
        "paragraph",
        "list-item",
        "note",
        "result",
        "codeblock",
        "request",
        "response",
        "terminal",
        "browser",
        "tcell",
        "media-caption",
        "step",
    }
)


def _border_rect(box) -> tuple[float, float, float, float]:
    bx = float(box.border_box_x()) if hasattr(box, "border_box_x") else float(box.position_x)
    by = float(box.border_box_y()) if hasattr(box, "border_box_y") else float(box.position_y)
    bw = float(box.border_width()) if hasattr(box, "border_width") else float(box.width)
    bh = float(box.border_height()) if hasattr(box, "border_height") else float(box.height)
    return (bx, by, bw, bh)


def _classify_role(tag: str | None, classes: tuple[str, ...]) -> str:
    cset = set(classes)
    for cls, role in (
        ("pd-page-group", "page-group"),
        ("pd-page-title", "page-title"),
        ("pd-page-number", "page-number"),
        ("pd-section-tag", "section-tag"),
        ("pd-section-description", "section-description"),
        ("pd-section-heading", "section-heading"),
        ("pd-section", "section"),
        ("pd-row-cell", "row-cell"),
        ("pd-row", "row"),
        ("pd-compare-label", "compare-label"),
        ("pd-compare-side", "compare-side"),
        ("pd-compare", "compare"),
        ("pd-group", "group"),
        ("pd-codeblock", "codeblock"),
        ("pd-request", "request"),
        ("pd-response", "response"),
        ("pd-terminal", "terminal"),
        ("pd-browser-secure", "browser-icon"),
        ("pd-browser", "browser"),
        ("pd-note", "note"),
        ("pd-result", "result"),
        ("pd-table", "table"),
        ("pd-table-wrap", "table-wrap"),
        ("pd-trow", "trow"),
        ("pd-tcell", "tcell"),
        ("pd-media-caption", "media-caption"),
        ("pd-media", "media"),
        ("pd-flow", "flow"),
        ("pd-step", "step"),
    ):
        if cls in cset:
            return role
    if tag == "figcaption":
        return "figcaption"
    if tag == "p":
        return "paragraph"
    if tag == "li":
        return "list-item"
    return tag or "box"


def _font_weight_int(val) -> int:
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val).strip().lower()
    if s == "bold":
        return 700
    if s == "normal":
        return 400
    try:
        return int(float(s))
    except ValueError:
        return 400


def _text_indent_px(st) -> float:
    if st is None:
        return 0.0
    ti = st["text_indent"]
    val = getattr(ti, "value", None)
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(ti, (int, float)):
        return float(ti)
    return 0.0


def _collect_line_runs(line_box) -> tuple[TextRunGeometry, ...]:
    runs: list[TextRunGeometry] = []

    def _walk_inline(b, inl_pl: float = 0.0, inl_pr: float = 0.0) -> None:
        tname = type(b).__name__
        if tname == "TextBox":
            st = getattr(b, "style", None)
            ff = tuple(str(f) for f in (st["font_family"] if st else ()))
            fs = float(st["font_size"]) if st else 0.0
            fw = _font_weight_int(st["font_weight"]) if st else 400
            runs.append(
                TextRunGeometry(
                    text=str(b.text),
                    x=float(b.position_x),
                    y=float(b.position_y),
                    width=float(b.width),
                    height=float(b.height),
                    baseline=float(getattr(b, "baseline", 0.0) or 0.0),
                    tag=getattr(b, "element_tag", None),
                    font_family=ff,
                    font_size=fs,
                    font_weight=fw,
                    inline_padding_left=inl_pl,
                    inline_padding_right=inl_pr,
                )
            )
            return
        pl = float(getattr(b, "padding_left", 0.0) or 0.0) if tname == "InlineBox" else 0.0
        pr = float(getattr(b, "padding_right", 0.0) or 0.0) if tname == "InlineBox" else 0.0
        children = getattr(b, "children", ()) or ()
        for idx, ch in enumerate(children):
            _walk_inline(
                ch,
                inl_pl=pl if idx == 0 else 0.0,
                inl_pr=pr if idx == len(children) - 1 else 0.0,
            )

    for ch in getattr(line_box, "children", ()) or ():
        _walk_inline(ch)
    return tuple(runs)


def _collect_direct_lines(root_box, stop_elements: set[int]) -> tuple[LineGeometry, ...]:
    """Collect LineBoxes belonging to ``root_box`` without entering other
    tracked descendant elements (e.g., figcaption inside figure)."""
    root_el = id(getattr(root_box, "element", None))
    lines: list[LineGeometry] = []

    def _walk_lines(b) -> None:
        el = getattr(b, "element", None)
        if el is not None and id(el) != root_el and id(el) in stop_elements:
            return
        if type(b).__name__ == "LineBox":
            runs = _collect_line_runs(b)
            non_ws = [r for r in runs if r.text.strip()]
            first_x = non_ws[0].x if non_ws else None
            last_r = max((r.x + r.width for r in non_ws), default=None)
            full_text = "".join(r.text for r in runs)
            lines.append(
                LineGeometry(
                    x=float(b.position_x),
                    y=float(b.position_y),
                    width=float(b.width),
                    height=float(b.height),
                    baseline=float(getattr(b, "baseline", 0.0) or 0.0),
                    first_text_x=first_x,
                    last_text_right=last_r,
                    text=full_text,
                    runs=runs,
                )
            )
            return
        for ch in getattr(b, "children", ()) or ():
            _walk_lines(ch)

    for ch in getattr(root_box, "children", ()) or ():
        _walk_lines(ch)
    return tuple(lines)


_INNER_P_OWNERS = frozenset({"note", "result", "tcell", "media-caption", "step", "list-item"})


def _is_tracked_element(box, parent_role: str | None = None) -> bool:
    el = getattr(box, "element", None)
    if el is None:
        return False
    attrs = getattr(el, "attrib", {}) or {}
    cls_str = attrs.get("class", "")
    classes = cls_str.split() if cls_str else []
    tag = getattr(box, "element_tag", None)
    if any(c in _TRACKED_CLASSES for c in classes):
        return True
    if tag in ("figcaption", "li"):
        return True
    if tag == "p":
        if "pd-note-title" in classes or "pd-result-title" in classes:
            return True
        if "data-pd-node" in attrs and parent_role not in _INNER_P_OWNERS:
            return True
    return False


def _extract_document_geometry(document, doc_layout: DocumentLayout) -> list[PageGeometry]:
    out: list[PageGeometry] = []
    for idx, page in enumerate(document.pages):
        pl = doc_layout.pages[idx] if idx < len(doc_layout.pages) else PageLayout(index=idx)
        out.append(_extract_page_geometry(page, idx, pl))
    return out


def _extract_page_geometry(page, index: int, pl: PageLayout) -> PageGeometry:
    root = page._page_box
    page_id = pl.page_id
    kind = "page"
    template: str | None = None
    page_rect: tuple[float, float, float, float] | None = None
    header_rect: tuple[float, float, float, float] | None = None
    content_rect: tuple[float, float, float, float] | None = pl.content_rect
    footer_rect: tuple[float, float, float, float] | None = None

    # Pass A: discover page metadata, regions, and primary box for each tracked DOM element.
    tracked_boxes: list[tuple[object, int | None]] = []
    tracked_roles: list[str] = []
    seen_el_to_idx: dict[int, int] = {}

    def _discover(b, parent_el_idx: int | None) -> None:
        nonlocal page_id, kind, template, page_rect, header_rect, content_rect, footer_rect
        attrs = _attrib(b)
        el = getattr(b, "element", None)
        el_id = id(el) if el is not None else None
        if "data-pd-page" in attrs and page_rect is None:
            page_id = attrs["data-pd-page"]
            page_rect = _border_rect(b)
            for cls in attrs.get("class", "").split():
                if cls.startswith("pd-page--kind-"):
                    kind = cls.removeprefix("pd-page--kind-")
                elif cls.startswith("pd-page--template-"):
                    template = cls.removeprefix("pd-page--template-")
        region = attrs.get("data-pd-region")
        if region == "header" and header_rect is None:
            header_rect = _border_rect(b)
        elif region == "content" and content_rect is None:
            content_rect = _border_rect(b)
        elif region == "footer" and footer_rect is None:
            footer_rect = _border_rect(b)

        cur_parent = parent_el_idx
        parent_role = tracked_roles[parent_el_idx] if parent_el_idx is not None else None
        if el_id is not None and el_id not in seen_el_to_idx and _is_tracked_element(b, parent_role):
            cur_idx = len(tracked_boxes)
            seen_el_to_idx[el_id] = cur_idx
            tracked_boxes.append((b, parent_el_idx))
            classes = tuple(attrs.get("class", "").split())
            tracked_roles.append(_classify_role(getattr(b, "element_tag", None), classes))
            cur_parent = cur_idx

        for ch in getattr(b, "children", ()) or ():
            _discover(ch, cur_parent)

    _discover(root, None)
    tracked_el_ids = set(seen_el_to_idx.keys())

    # Pass B: materialize immutable ElementGeometry entries.
    elements: list[ElementGeometry] = []
    for elem_idx, (b, parent_idx) in enumerate(tracked_boxes):
        attrs = _attrib(b)
        classes = tuple(attrs.get("class", "").split())
        tag = getattr(b, "element_tag", None)
        role = _classify_role(tag, classes)
        bx, by, bw, bh = _border_rect(b)
        pad = (
            float(getattr(b, "padding_top", 0.0) or 0.0),
            float(getattr(b, "padding_right", 0.0) or 0.0),
            float(getattr(b, "padding_bottom", 0.0) or 0.0),
            float(getattr(b, "padding_left", 0.0) or 0.0),
        )
        bdr = (
            float(getattr(b, "border_top_width", 0.0) or 0.0),
            float(getattr(b, "border_right_width", 0.0) or 0.0),
            float(getattr(b, "border_bottom_width", 0.0) or 0.0),
            float(getattr(b, "border_left_width", 0.0) or 0.0),
        )
        mgn = (
            float(getattr(b, "margin_top", 0.0) or 0.0),
            float(getattr(b, "margin_right", 0.0) or 0.0),
            float(getattr(b, "margin_bottom", 0.0) or 0.0),
            float(getattr(b, "margin_left", 0.0) or 0.0),
        )
        st = getattr(b, "style", None)
        ta = str(st["text_align_all"]) if st else "start"
        ti = _text_indent_px(st)
        ws = str(st["white_space"]) if st else "normal"
        ovf = str(st["overflow"]) if st else "visible"
        ff = tuple(str(f) for f in (st["font_family"] if st else ()))
        fs = float(st["font_size"]) if st else 0.0
        fw = _font_weight_int(st["font_weight"]) if st else 400
        lines = (
            _collect_direct_lines(b, tracked_el_ids)
            if role in _LEAF_LINE_ROLES
            else ()
        )
        elements.append(
            ElementGeometry(
                index=elem_idx,
                node_id=attrs.get("data-pd-node"),
                tag=tag,
                classes=classes,
                role=role,
                equalize_group=attrs.get("data-pd-equalize"),
                parent_index=parent_idx,
                x=bx,
                y=by,
                width=bw,
                height=bh,
                padding=pad,
                border=bdr,
                margin=mgn,
                text_align=ta,
                text_indent=ti,
                white_space=ws,
                overflow=ovf,
                font_family=ff,
                font_size=fs,
                font_weight=fw,
                lines=lines,
            )
        )

    return PageGeometry(
        index=index,
        page_id=page_id,
        kind=kind,
        template=template,
        page_rect=page_rect,
        header_rect=header_rect,
        content_rect=content_rect,
        footer_rect=footer_rect,
        elements=tuple(elements),
        content_used=float(pl.content_used or 0.0),
        content_available=float(pl.content_available or 0.0),
        overflow_px=float(pl.overflow_px or 0.0),
        width_overflow_px=float(pl.width_overflow_px or 0.0),
        blocks_rendered=pl.block_count,
    )


def _slot_role(classes: tuple[str, ...]) -> str:
    cset = set(classes)
    if "pd-tech" in cset:
        return "tech"
    if "pd-note" in cset or "pd-result" in cset:
        return "annotation"
    if "pd-table-wrap" in cset or "pd-table" in cset:
        return "table"
    if "pd-media" in cset:
        return "media"
    return classes[0] if classes else "panel"


def _measure_equalize_heights(document) -> dict[str, float]:
    """Return ``{node_id: target_height_px}`` for every slot participating
    in a declared ``data-pd-equalize`` composition group on each page."""
    targets: dict[str, float] = {}
    for page_idx, page in enumerate(document.pages):
        root = page._page_box
        # Map (group_name, slot_idx, slot_role) -> list of (node_id, natural_height)
        buckets: dict[tuple[str, int, str], list[tuple[str, float]]] = {}
        seen_containers: set[int] = set()

        for box, _depth in _walk(root):
            el = getattr(box, "element", None)
            if el is None or id(el) in seen_containers:
                continue
            attrs = _attrib(box)
            eq_group = attrs.get("data-pd-equalize")
            if not eq_group:
                continue
            seen_containers.add(id(el))

            # Locate direct cell/side boxes (.pd-row-cell or .pd-compare-side).
            cells: list = []
            seen_cells: set[int] = set()
            for sub, _ in _walk(box):
                sel = getattr(sub, "element", None)
                if sel is None or id(sel) in seen_cells:
                    continue
                scls = _attrib(sub).get("class", "").split()
                if "pd-row-cell" in scls or "pd-compare-side" in scls:
                    seen_cells.add(id(sel))
                    cells.append(sub)

            for cell in cells:
                # Find the primary authored child inside this cell (skip compare-label).
                card = None
                seen_in_cell: set[int] = set()
                for sub, _ in _walk(cell):
                    if sub is cell:
                        continue
                    sel = getattr(sub, "element", None)
                    if sel is None or id(sel) in seen_in_cell:
                        continue
                    sattrs = _attrib(sub)
                    scls = sattrs.get("class", "").split()
                    if "pd-compare-label" in scls:
                        seen_in_cell.add(id(sel))
                        continue
                    if sattrs.get("data-pd-node"):
                        card = sub
                        break
                if card is None:
                    continue
                card_cls = _attrib(card).get("class", "").split()
                if "pd-group" in card_cls:
                    # Collect immediate authored children of the group by slot index.
                    slot_children: list = []
                    seen_slots: set[int] = set()
                    card_el_id = id(getattr(card, "element", None))
                    for ch in getattr(card, "children", ()) or ():
                        for sub, _ in _walk(ch):
                            sel = getattr(sub, "element", None)
                            if sel is None or id(sel) == card_el_id or id(sel) in seen_slots:
                                continue
                            sattrs = _attrib(sub)
                            if sattrs.get("data-pd-node"):
                                seen_slots.add(id(sel))
                                slot_children.append(sub)
                                break
                    for s_idx, slot_box in enumerate(slot_children):
                        nid = _attrib(slot_box).get("data-pd-node")
                        if not nid:
                            continue
                        s_role = _slot_role(tuple(_attrib(slot_box).get("class", "").split()))
                        _, _, _, bh = _border_rect(slot_box)
                        buckets.setdefault((eq_group, s_idx, s_role), []).append((nid, bh))
                else:
                    nid = _attrib(card).get("data-pd-node")
                    if nid:
                        s_role = _slot_role(tuple(card_cls))
                        _, _, _, bh = _border_rect(card)
                        buckets.setdefault((eq_group, 0, s_role), []).append((nid, bh))

        for items in buckets.values():
            if len(items) < 2:
                continue
            max_h = max(h for _, h in items)
            # Round up to clean 0.5px precision to prevent sub-pixel clipping.
            target_h = math.ceil(max_h * 2.0) / 2.0
            for nid, _ in items:
                targets[nid] = target_h
    return targets
