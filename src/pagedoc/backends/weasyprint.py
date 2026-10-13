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

import os
from contextlib import contextmanager
from typing import Iterator

import weasyprint
from weasyprint import HTML

from ..errors import Diagnostic, PageDocError
from .base import DocumentLayout, PageLayout, PlacedBox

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
