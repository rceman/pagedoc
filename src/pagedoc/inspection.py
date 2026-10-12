"""Deterministic inspection schema for built documents.

The inspection payload is produced once from the authoritative build
result — the same measured layout that PDF serialization emits. It is
JSON-serializable, timestamp-free, and machine-path-free beyond the
authored manifest/page paths the caller supplied.

Schema version 2. v2 is additive over v1: every page entry additionally
carries ``content_region`` (the measured content rectangle) and
``placed_blocks`` (every authored node box under the content region —
any nesting depth — in document order, with source location and fit).
"""

from __future__ import annotations

import copy
import json
from typing import Any

from .document import Document
from .errors import Diagnostic
from .pipeline import BuildResult
from .theme.model import Theme

INSPECTION_SCHEMA_VERSION = 2


def _placed_block_dict(pl, box, node_map) -> dict[str, Any]:
    ref = node_map.get(box.node_id)
    node = ref.node if ref is not None else None
    source = getattr(node, "source", None)
    node_type = getattr(node, "name", None) or getattr(node, "type", None)
    overflow_y = (
        max(0.0, box.bottom - (pl.content_rect[1] + pl.content_rect[3]))
        if pl.content_rect is not None
        else 0.0
    )
    overflow_x = (
        max(0.0, box.right - (pl.content_rect[0] + pl.content_rect[2]))
        if pl.content_rect is not None
        else 0.0
    )
    return {
        "node_id": box.node_id,
        "type": node_type,
        "kind": ref.kind if ref is not None else None,
        "path": source.path if source is not None else None,
        "line": source.start_line if source is not None else None,
        "col": source.start_col if source is not None else None,
        "x": round(box.x, 1),
        "y": round(box.y, 1),
        "width": round(box.width, 1),
        "height": round(box.height, 1),
        "overflow_x_px": round(overflow_x, 1),
        "overflow_y_px": round(overflow_y, 1),
        "fit": overflow_x <= 0.0 and overflow_y <= 0.0,
    }


def build_inspection(
    document: Document, build: BuildResult, theme: Theme
) -> dict[str, Any]:
    """Construct the deterministic inspection dictionary."""

    expected_blocks = {
        i: len(page.children) for i, page in enumerate(document.pages)
    }
    pages: list[dict[str, Any]] = []
    for pl in build.layout.pages:
        resolved: dict[str, str] = {}
        for key, value in sorted(build.resolved.items()):
            node_id, what = key.rsplit(":", 1)
            ref = build.node_map.get(node_id)
            if ref is not None and ref.page_index == pl.index:
                resolved[node_id] = value
        expected = expected_blocks.get(pl.index, 0)
        missing = max(0, expected - pl.block_count)
        content_region = (
            {
                "x": round(pl.content_rect[0], 1),
                "y": round(pl.content_rect[1], 1),
                "width": round(pl.content_rect[2], 1),
                "height": round(pl.content_rect[3], 1),
            }
            if pl.content_rect is not None
            else None
        )
        pages.append(
            {
                "index": pl.index,
                "page_id": pl.page_id,
                "fit": bool(pl.fits and missing == 0),
                "blocks": pl.block_count,
                "blocks_rendered": pl.block_count,
                "blocks_expected": expected,
                "blocks_missing": missing,
                "content_region": content_region,
                "content_used_px": (
                    round(pl.content_used, 1)
                    if pl.content_used is not None
                    else None
                ),
                "content_available_px": (
                    round(pl.content_available, 1)
                    if pl.content_available is not None
                    else None
                ),
                "overflow_px": round(pl.overflow_px, 1),
                "width_overflow_px": round(pl.width_overflow_px, 1),
                "overflow_node": pl.overflow_node_id,
                "overflow_axis": pl.overflow_axis,
                "last_block": pl.last_block_id,
                "placed_blocks": [
                    _placed_block_dict(pl, box, build.node_map)
                    for box in pl.placed
                ],
                "resolved": resolved,
            }
        )
    return {
        "schema_version": INSPECTION_SCHEMA_VERSION,
        "document": document.doc_id,
        "manifest": document.manifest_path,
        "theme": theme.id,
        "typography_portable": theme.typography_portable,
        "pages_logical": len(document.pages),
        "pages_physical": build.layout.physical_page_count,
        "all_fit": build.fits,
        "composition": build.composition.to_dict(),
        "diagnostics": [
            {"path": d.path, "line": d.line, "col": d.col, "message": d.message}
            for d in build.diagnostics
        ],
        "pages": pages,
    }


class InspectionReport:
    """Immutable, deterministic inspection of a compiled document.

    The constructor takes a deep defensive copy so no caller-owned or
    consumer-mutated structure can alter the report. ``to_dict()``
    returns an independent mutable copy for consumer processing;
    ``to_json()`` is byte-stable regardless of what callers do to values
    previously returned by the public API.
    """

    __slots__ = ("_payload",)

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = copy.deepcopy(payload)

    # ---- scalar accessors -------------------------------------------------
    @property
    def schema_version(self) -> int:
        return self._payload["schema_version"]

    @property
    def document_id(self) -> str:
        return self._payload["document"]

    @property
    def manifest_path(self) -> str:
        return self._payload["manifest"]

    @property
    def theme_id(self) -> str:
        return self._payload["theme"]

    @property
    def pages_logical(self) -> int:
        return self._payload["pages_logical"]

    @property
    def pages_physical(self) -> int:
        return self._payload["pages_physical"]

    @property
    def all_fit(self) -> bool:
        return self._payload["all_fit"]

    @property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        """Frozen diagnostic values — never a view into mutable
        report state. ``to_dict()``/``to_json()`` still serialize the
        schema-v1 diagnostic mappings."""
        return tuple(
            Diagnostic(d["path"], d["line"], d["col"], d["message"])
            for d in self._payload["diagnostics"]
        )

    # ---- serialization ----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """An independent deep copy of the deterministic payload."""
        return json.loads(self.to_json())

    def to_json(self) -> str:
        return json.dumps(self._payload, indent=2, sort_keys=True) + "\n"
