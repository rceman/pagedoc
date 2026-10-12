"""Literal technical-surface rendering: tokens, marks, whitespace.

The hard invariant (regression anchor): rendered visible text of a
marked or tokenised line is byte-equal to the authored text — the
``POST /publish HTTP/1.1`` line must never come out as
``POST /publishHTTP/1.1``.
"""

from __future__ import annotations

from pagedoc.render.syntax import (
    render_raw_body,
    render_technical_line,
    tokenize,
)


def _visible(html_text: str) -> str:
    """Strip markup back to visible text (spans have no textual effect)."""

    import html
    import re

    return html.unescape(re.sub(r'<[^>]+>', '', html_text))


def test_plain_syntax_is_escaped_text_only():
    html = render_technical_line("GET /x HTTP/1.1", "http", "plain")
    assert html == "GET /x HTTP/1.1"


def test_http_method_keyword_span():
    html = render_technical_line("GET /x HTTP/1.1", "http", "auto")
    assert '<span class="pd-tok-keyword">GET</span>' in html
    assert _visible(html) == "GET /x HTTP/1.1"


def test_http_status_line():
    html = render_technical_line("HTTP/1.1 200 OK", "http", "auto")
    assert '<span class="pd-tok-keyword">HTTP/1.1</span>' in html
    assert '<span class="pd-tok-number"> 200</span>' in html
    assert _visible(html) == "HTTP/1.1 200 OK"


def test_http_header_line():
    html = render_technical_line("Host: app.example.test", "http", "auto")
    assert '<span class="pd-tok-header">Host</span>' in html
    assert _visible(html) == "Host: app.example.test"


def test_html_markup_mode_is_tag_aware():
    html = render_technical_line('<ul id="projects">', "html", "markup")
    assert '<span class="pd-tok-tag">&lt;ul</span>' in html
    assert '<span class="pd-tok-attr">id</span>' in html
    assert '<span class="pd-tok-value">"projects"</span>' in html
    assert _visible(html) == '<ul id="projects">'


def test_unknown_language_falls_back_to_plain():
    html = render_technical_line("x = <b>y</b>", "cobol", "auto")
    assert _visible(html) == "x = <b>y</b>"
    assert "<b>" not in html  # authored markup can never become markup


def test_mark_preserves_whitespace_exactly():
    """The P30 regression anchor: marking 'publish' must not eat the
    separating space before HTTP/1.1."""

    line = "POST /api/projects/P-202/publish HTTP/1.1"
    html = render_technical_line(line, "http", "plain", mark="publish")
    assert '<span class="pd-mark">publish</span>' in html
    assert _visible(html) == line
    # and critically: the space after 'publish' is intact
    assert "publish HTTP/1.1" in _visible(html)


def test_mark_inside_json_body():
    line = '{"project_id":"P-101"}'
    html = render_technical_line(line, "http", "plain", mark="P-101")
    assert '<span class="pd-mark">P-101</span>' in html
    assert _visible(html) == line


def test_mark_combines_with_token_colouring():
    html = render_technical_line("GET /x HTTP/1.1", "http", "auto", mark="/x")
    assert '<span class="pd-mark">/x</span>' in html
    assert '<span class="pd-tok-keyword">GET</span>' in html
    assert _visible(html) == "GET /x HTTP/1.1"


def test_mark_with_leading_whitespace_preserved():
    line = "  POST /x HTTP/1.1"
    html = render_technical_line(line, "http", "plain", mark="POST")
    assert _visible(html) == "  POST /x HTTP/1.1"


def test_raw_body_lines_joined_with_newline():
    html = render_raw_body("a\nb", "text", "plain")
    assert html == "a\nb"


def test_empty_lines_preserved():
    html = render_raw_body("a\n\nb", "text", "plain")
    assert html == "a\n\nb"


def test_tokenize_is_deterministic():
    a = render_technical_line('<div class="x">y</div>', "html", "markup")
    b = render_technical_line('<div class="x">y</div>', "html", "markup")
    assert a == b
