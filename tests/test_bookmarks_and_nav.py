"""Tests for optional hierarchical PDF bookmarks and footer navigation links."""

from __future__ import annotations

from pathlib import Path

import pytest

from pagedoc.ast import PageNode, SourceSpan
from pagedoc.document import load_document
from pagedoc.pipeline import build_document
from pagedoc.registry import get_registry
from pagedoc.render.html import render_page
from pagedoc.theme.loader import load_theme
from pagedoc.validation import validate_page


def _span() -> SourceSpan:
    return SourceSpan(path="test.book.md", start_line=1, start_col=1, end_line=1, end_col=1)


def test_default_html_unchanged_without_bookmark_or_nav_metadata() -> None:
    page = PageNode(metadata={"id": "p1", "title": "Plain"}, source=_span(), children=[])
    html = render_page(page)
    assert "pd-bookmark-group" not in html
    assert "pd-bookmark-entry" not in html
    assert "pd-page--custom-bookmark" not in html
    assert "pd-footer-nav" not in html


def test_bookmark_and_nav_html_emission() -> None:
    page = PageNode(
        metadata={
            "id": "tip-01",
            "title": "First Tip",
            "bookmark_group": "01 — Foundations",
            "bookmark_label": "Tip 01 — First Tip",
            "bookmark_level": 2,
            "nav_target": "#pd-page-contents",
            "nav_label": "Back to Contents",
        },
        source=_span(),
        children=[],
    )
    html = render_page(page)
    assert "pd-page--custom-bookmark" in html
    assert 'data-pd-bookmark-group="01 — Foundations"' in html
    assert 'class="pd-bookmark-entry pd-bookmark-level-2"' in html
    assert 'data-pd-bookmark-label="Tip 01 — First Tip"' in html
    assert '<a class="pd-footer-nav" href="#pd-page-contents" aria-label="Back to Contents"></a>' in html


def test_validation_rejects_bad_bookmark_and_nav_types() -> None:
    reg = get_registry()
    page = PageNode(
        metadata={
            "id": "bad",
            "title": "Bad",
            "bookmark_group": 123,
            "bookmark_label": ["nope"],
            "bookmark_level": 9,
            "nav_target": True,
        },
        source=_span(),
        children=[],
    )
    diags = validate_page(page, reg)
    msgs = "\n".join(d.message for d in diags)
    assert "bookmark_group" in msgs
    assert "bookmark_label" in msgs
    assert "bookmark_level" in msgs
    assert "nav_target" in msgs


def test_weasyprint_hierarchical_bookmarks_and_internal_links(tmp_path: Path) -> None:
    fitz = pytest.importorskip("fitz")

    (tmp_path / "00-contents.book.md").write_text(
        "---\nid: contents\nkind: front-matter\ngroup: Test\ntitle: Contents\n"
        "bookmark_label: Contents\nbookmark_level: 1\n---\n\n"
        "Jump to [First Tip](#pd-page-tip-01).\n",
        encoding="utf-8",
    )
    (tmp_path / "01-tip.book.md").write_text(
        "---\nid: tip-01\ngroup: Test\ntitle: First Tip\n"
        "bookmark_group: '01 — Foundations'\n"
        "bookmark_label: 'Tip 01 — First Tip'\n"
        "bookmark_level: 2\n"
        "nav_target: '#pd-page-contents'\n---\n\n"
        "Body text.\n",
        encoding="utf-8",
    )
    (tmp_path / "theme.yaml").write_text(
        "id: nav-test\npage:\n  width: 600\n  height: 600\n  unit: px\n"
        "regions:\n  header: {x: 0, y: 0, width: 600, height: 80}\n"
        "  content: {x: 20, y: 90, width: 560, height: 420}\n"
        "  footer: {x: 0, y: 520, width: 600, height: 80}\n"
        "css: theme.css\n",
        encoding="utf-8",
    )
    (tmp_path / "theme.css").write_text(
        ".pd-page { position: relative; break-after: page; }\n"
        ".pd-page:last-child { break-after: auto; }\n"
        ".pd-region { position: absolute; }\n"
        ".pd-page--custom-bookmark .pd-page-title { bookmark-level: none; }\n"
        ".pd-bookmark-group { position: absolute; left: 0; top: 0; width: 0; height: 0; "
        "bookmark-level: 1; bookmark-label: attr(data-pd-bookmark-group); }\n"
        ".pd-bookmark-entry { position: absolute; left: 0; top: 0; width: 0; height: 0; "
        "bookmark-label: attr(data-pd-bookmark-label); }\n"
        ".pd-bookmark-level-1 { bookmark-level: 1; }\n"
        ".pd-bookmark-level-2 { bookmark-level: 2; }\n"
        ".pd-footer-nav { position: absolute; left: 10px; top: 10px; width: 60px; height: 60px; display: block; }\n",
        encoding="utf-8",
    )
    manifest = tmp_path / "document.yaml"
    manifest.write_text(
        "id: nav-doc\ntitle: Nav Doc\ntheme: theme.yaml\n"
        "pages:\n  - 00-contents.book.md\n  - 01-tip.book.md\n",
        encoding="utf-8",
    )
    doc = load_document(str(manifest))
    theme = load_theme(doc.theme, doc.manifest_dir)
    build = build_document(doc, theme)
    assert build.rendered is not None
    pdf_path = tmp_path / "out.pdf"
    pdf_path.write_bytes(build.rendered.pdf_bytes())

    pdf = fitz.open(str(pdf_path))
    try:
        toc = pdf.get_toc()
        assert toc == [
            [1, "Contents", 1],
            [1, "01 — Foundations", 2],
            [2, "Tip 01 — First Tip", 2],
        ]
        # Page 1 links to page 2 (0-based index 1)
        p0_links = [lnk for lnk in pdf[0].get_links() if lnk.get("page") == 1]
        assert p0_links, f"Expected internal link to page 2 on Contents, got {pdf[0].get_links()}"
        # Page 2 footer nav links back to page 1 (0-based index 0)
        p1_links = [lnk for lnk in pdf[1].get_links() if lnk.get("page") == 0]
        assert p1_links, f"Expected footer nav link back to Contents, got {pdf[1].get_links()}"
    finally:
        pdf.close()
