"""Backend-neutral layout result types.

A backend renders generated HTML + theme CSS and reports where rendered
boxes landed, so the engine can enforce the fixed-page contract without
reimplementing text measurement in Python.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class PlacedBox:
    """One rendered element carrying a ``data-pd-node`` id."""

    node_id: str
    x: float
    y: float
    width: float
    height: float

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def right(self) -> float:
        return self.x + self.width


@dataclass
class PageLayout:
    """Layout facts for one physical page of the rendered document."""

    index: int
    page_node_id: str | None = None
    page_id: str = ""
    # Content-region metrics in px (None when the region is missing).
    content_available: float | None = None
    content_used: float | None = None
    overflow_px: float = 0.0
    width_overflow_px: float = 0.0
    # Deepest authored node (by DOM depth) whose rendered bounds cross a
    # region boundary — the most specific actionable offender.
    overflow_node_id: str | None = None
    overflow_axis: str | None = None  # "vertical" | "horizontal"
    last_block_id: str | None = None
    block_count: int = 0
    blocks: list[PlacedBox] = field(default_factory=list)
    # Content-region bounds (x, y, width, height) and every descendant
    # box carrying a data-pd-node id, in document order — the per-block
    # geometry surface consumed by InspectionReport schema v2.
    content_rect: tuple[float, float, float, float] | None = None
    placed: list[PlacedBox] = field(default_factory=list)

    @property
    def fits(self) -> bool:
        return self.overflow_px <= 0 and self.width_overflow_px <= 0


@dataclass
class DocumentLayout:
    """Whole-document layout facts."""

    physical_page_count: int
    pages: list[PageLayout] = field(default_factory=list)

    @property
    def all_fit(self) -> bool:
        return all(p.fits for p in self.pages)


@dataclass(frozen=True)
class TextRunGeometry:
    """One rendered text run inside a ``LineGeometry``."""

    text: str
    x: float
    y: float
    width: float
    height: float
    baseline: float
    tag: str | None
    font_family: tuple[str, ...]
    font_size: float
    font_weight: int
    inline_padding_left: float = 0.0
    inline_padding_right: float = 0.0


@dataclass(frozen=True)
class LineGeometry:
    """One rendered visual line inside an element."""

    x: float
    y: float
    width: float
    height: float
    baseline: float
    first_text_x: float | None
    last_text_right: float | None
    text: str
    runs: tuple[TextRunGeometry, ...] = ()

    @property
    def baseline_y(self) -> float:
        return self.y + self.baseline


@dataclass(frozen=True)
class ElementGeometry:
    """Post-layout geometry and computed styles for one rendered element."""

    index: int
    node_id: str | None
    tag: str | None
    classes: tuple[str, ...]
    role: str
    equalize_group: str | None
    parent_index: int | None
    # Border-box coordinates (matches CSS getBoundingClientRect()).
    x: float
    y: float
    width: float
    height: float
    # CSS padding and border widths (top, right, bottom, left).
    padding: tuple[float, float, float, float]
    border: tuple[float, float, float, float]
    margin: tuple[float, float, float, float]
    text_align: str
    text_indent: float
    white_space: str
    overflow: str
    font_family: tuple[str, ...]
    font_size: float
    font_weight: int
    lines: tuple[LineGeometry, ...] = ()

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def padding_box_x(self) -> float:
        return self.x + self.border[3]

    @property
    def padding_box_y(self) -> float:
        return self.y + self.border[0]

    @property
    def padding_box_right(self) -> float:
        return self.right - self.border[1]

    @property
    def padding_box_bottom(self) -> float:
        return self.bottom - self.border[2]

    @property
    def content_box_x(self) -> float:
        return self.x + self.border[3] + self.padding[3]

    @property
    def content_box_y(self) -> float:
        return self.y + self.border[0] + self.padding[0]

    @property
    def content_box_width(self) -> float:
        return max(0.0, self.width - self.border[3] - self.border[1] - self.padding[3] - self.padding[1])

    @property
    def content_box_height(self) -> float:
        return max(0.0, self.height - self.border[0] - self.border[2] - self.padding[0] - self.padding[2])


@dataclass(frozen=True)
class PageGeometry:
    """Rich post-layout geometry snapshot for one rendered page."""

    index: int
    page_id: str
    kind: str
    template: str | None
    page_rect: tuple[float, float, float, float] | None
    header_rect: tuple[float, float, float, float] | None
    content_rect: tuple[float, float, float, float] | None
    footer_rect: tuple[float, float, float, float] | None
    elements: tuple[ElementGeometry, ...]
    content_used: float
    content_available: float
    overflow_px: float
    width_overflow_px: float
    blocks_expected: int = 0
    blocks_rendered: int = 0
    blocks_missing: int = 0


class RenderedDocument(Protocol):
    """Backend-neutral contract for a fully-laid-out document.

    The measured document IS the emitted document: diagnostics inspect
    ``layout`` and PDF serialization writes the same rendered document —
    there is never a second layout pass for output.
    """

    @property
    def layout(self) -> DocumentLayout: ...

    def write_pdf(self, out_path: str) -> None: ...

    def pdf_bytes(self) -> bytes: ...

    def extract_geometry(self) -> list[PageGeometry]: ...

    def measure_equalize_heights(self) -> dict[str, float]: ...
