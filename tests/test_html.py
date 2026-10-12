"""HTML rendering structural, escaping and determinism tests."""

import os

import pytest

from conftest import DEFAULT_FM, REPO_ROOT, write_page
from pagedoc.document import load_document
from pagedoc.parser import parse_page_file
from pagedoc.registry import get_registry
from pagedoc.render.components import render_component
from pagedoc.render.html import render_document, render_page
from pagedoc.theme.loader import load_theme


def _render_page_text(body: str) -> str:
    from conftest import parse_body

    page = parse_body(body)
    return render_page(page, get_registry())


def test_stable_component_classes():
    html = _render_page_text(
        '<request title="T">\nGET /x\n</request>\n\n'
        "<response>\n{}\n</response>\n\n"
        "<browser>\nhttps://a.test\n</browser>\n\n"
        "<note>\nn\n</note>\n\n"
        "<result>\nr\n</result>\n"
    )
    for cls in ("pd-request", "pd-response", "pd-browser", "pd-note", "pd-result", "pd-page"):
        assert cls in html


def test_raw_markup_escaped_in_request():
    html = _render_page_text(
        "<request>\n<script>alert(1)</script>\n<img src=\"/a.png\">\n</request>\n"
    )
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;img" in html


def test_raw_markup_escaped_in_response():
    html = _render_page_text("<response>\n<div onload=\"x()\">y</div>\n</response>\n")
    assert "&lt;div" in html
    assert '<div onload="x()">' not in html


def test_raw_body_text_verbatim_in_pre():
    html = _render_page_text("<request>\nGET /x\nAccept: application/json\n</request>\n")
    assert "GET /x\nAccept: application/json" in html


def test_browser_https_shows_secure_indicator():
    html = _render_page_text("<browser>\nhttps://app.example.test/p?q=1#f\n</browser>\n")
    assert "pd-browser-secure" in html
    assert "Secure" in html
    assert "pd-url-scheme" in html and "pd-url-host" in html
    assert "app.example.test" in html
    assert "pd-url-query" in html and "pd-url-fragment" in html


def test_browser_http_not_secure_textual():
    html = _render_page_text("<browser>\nhttp://a.test/\n</browser>\n")
    assert "pd-browser-insecure" in html
    assert "Not secure" in html


def test_browser_malformed_url_safe():
    html = _render_page_text("<browser>\nnot a url <b>\n</browser>\n")
    assert "pd-browser" in html
    assert "not a url &lt;b&gt;" in html
    assert "<b>" not in html.split("pd-browser-url")[1]


def test_row_split_preset_classes():
    html = _render_page_text(
        '<row split="wide-left">\n<request>\nG\n</request>\n<note>\nn\n</note>\n</row>\n'
    )
    assert "pd-row--split-wide-left" in html
    assert 'data-pd-split="wide-left"' in html


def test_row_auto_resolves_deterministically():
    # M2 auto rules: request+note -> wide-left, request+response -> equal
    html = _render_page_text(
        "<row>\n<request>\nG\n</request>\n<note>\nn\n</note>\n</row>\n"
    )
    assert "pd-row--split-wide-left" in html
    assert 'data-pd-split="auto"' in html
    html = _render_page_text(
        "<row>\n<request>\nG\n</request>\n<response>\n200\n</response>\n</row>\n"
    )
    assert "pd-row--split-equal" in html
    assert 'data-pd-split="auto"' in html


def test_compare_labels_and_layout():
    html = _render_page_text(
        '<compare labels="Before|After" layout="vertical">\n'
        "<response>\n{}\n</response>\n<response>\n{}\n</response>\n</compare>\n"
    )
    assert "pd-compare--layout-vertical" in html
    assert "Before" in html and "After" in html
    assert html.count("pd-compare-side") >= 2


def test_flow_renders_steps_with_labels():
    html = _render_page_text(
        "<flow>\n<step label=\"A\">\nx\n</step>\n<step label=\"B\">\ny\n</step>\n</flow>\n"
    )
    assert "pd-flow" in html and "pd-step" in html
    assert html.count("pd-step-label") == 2
    assert ">A<" in html and ">B<" in html


def test_media_img_and_caption(tmp_path):
    (tmp_path / "a.png").write_bytes(b"x")
    page_path = write_page(
        tmp_path, '<media src="a.png" alt="Pic" title="T">\nCaption text.\n</media>\n'
    )
    page = parse_page_file(page_path, get_registry())
    html = render_page(page, get_registry())
    assert 'class="pd-media' in html
    assert 'src="a.png"' in html and 'alt="Pic"' in html
    assert "Caption text." in html


def test_markdown_table_renders():
    html = _render_page_text("| A | B |\n| --- | --- |\n| 1 | 2 |\n")
    assert "<table>" in html and "<th>A</th>" in html and "<td>2</td>" in html


def test_full_document_html(tmp_path):
    (tmp_path / "pages").mkdir()
    write_page(tmp_path, "Page one body.\n", name="pages/01.book.md",
               fm="---\nid: p1\ngroup: G\ntitle: One\n---\n")
    write_page(tmp_path, "Page two body.\n", name="pages/02.book.md",
               fm="---\nid: p2\ngroup: G\ntitle: Two\n---\n")
    manifest = tmp_path / "document.yaml"
    manifest.write_text(
        "id: d\ntitle: Doc\npages:\n  - pages/01.book.md\n  - pages/02.book.md\n",
        encoding="utf-8",
    )
    doc = load_document(str(manifest), get_registry())
    theme = load_theme(doc.theme, doc.manifest_dir)
    html1 = render_document(doc, theme).html
    html2 = render_document(load_document(str(manifest), get_registry()), theme).html
    assert html1 == html2  # deterministic
    assert html1.index('id="pd-page-p1"') < html1.index('id="pd-page-p2"')  # order
    assert "<title>Doc</title>" in html1


def test_browser_userinfo_password_preserved():
    """Authored URL credentials must render verbatim (escaped), not redacted."""

    html = _render_page_text(
        "<browser>\nhttps://john:secret@example.test/path\n</browser>\n"
    )
    assert "john:secret@" in html
    assert "***" not in html
    assert "example.test" in html and "/path" in html


def test_browser_invalid_port_no_crash():
    html = _render_page_text("<browser>\nhttp://example.test:not-a-port/\n</browser>\n")
    assert "pd-browser" in html
    assert "example.test" in html
    assert "not-a-port" in html  # authored text preserved verbatim


def test_browser_malformed_ipv6_no_crash():
    html = _render_page_text("<browser>\nhttp://[::1/path\n</browser>\n")
    assert "pd-browser" in html
    assert "[::1" in html or "::1" in html


def test_browser_valid_ipv6_and_port():
    html = _render_page_text("<browser>\nhttps://[2001:db8::1]:8443/x\n</browser>\n")
    assert "[2001:db8::1]" in html
    assert ":8443" in html


def test_browser_malformed_userinfo_no_crash():
    html = _render_page_text("<browser>\nftp://u@@host.test/\n</browser>\n")
    assert "pd-browser" in html
    assert "u@" in html and "host.test" in html


def test_request_raw_ampersand_preserved_and_escaped_in_html():
    """Raw protocol text keeps literal &; HTML output escapes it."""

    html = _render_page_text(
        "<request>\nGET /v1/x?a=1&b=2 HTTP/1.1\n</request>\n"
    )
    assert "a=1&amp;b=2" in html  # escaped in HTML serialization
    assert "a=1&b=2" not in html.split("pd-request-body")[1].split("</pre>")[0]


def test_gallery_request_note_source_uses_raw_ampersand():
    src = open(
        os.path.join(
            REPO_ROOT, "examples", "layout-gallery", "pages",
            "04-request-note.book.md",
        )
    ).read()
    assert "lat=56.95&lon=24.10" in src
    assert "lat=56.95&amp;lon=24.10" not in src


def test_browser_indicator_is_semantic_only():
    """The secure/insecure hook carries an a11y label but no visible text —
    the visible cue is theme CSS, so it never leaks into extracted text."""

    html = _render_page_text("<browser>\nhttps://a.test/x\n</browser>\n")
    assert 'class="pd-browser-secure"' in html
    assert 'aria-label="Secure connection"' in html
    assert '>Secure connection</span>' not in html


def test_codeblock_renders_mark_and_tokens():
    html = _render_page_text(
        '<code lang="http" syntax="auto" mark="P-101">\n'
        'HTTP/1.1 200 OK\n\n{"id":"P-101"}\n</code>\n'
    )
    assert 'class="pd-codeblock pd-tech"' in html
    assert '<span class="pd-mark">P-101</span>' in html
    assert '<span class="pd-tok-keyword">HTTP/1.1</span>' in html


def test_codeblock_raw_markup_never_executes():
    html = _render_page_text(
        '<code>\n<script>alert(1)</script>\n</code>\n'
    )
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_terminal_prompt_and_output_lines():
    html = _render_page_text("<terminal>\n$ curl /x\nok\n</terminal>\n")
    assert 'class="pd-terminal pd-tech"' in html
    assert '<span class="pd-term-prompt">$ </span>' in html
    assert 'class="pd-term-line pd-term-output"' in html
    assert '>curl /x</' in html


def test_terminal_custom_prompt():
    html = _render_page_text(
        '<terminal prompt="bob@host:~$">\nbob@host:~$ id\nuid=1\n</terminal>\n'
    )
    assert '<span class="pd-term-prompt">bob@host:~$ </span>' in html


def test_terminal_empty_prompt_all_output():
    html = _render_page_text('<terminal prompt="">\nline1\n</terminal>\n')
    assert "pd-term-prompt" not in html
    assert 'class="pd-term-line pd-term-output">line1' in html


def test_group_renders_attached_children():
    html = _render_page_text(
        "<group>\n<browser>\nhttps://a.test\n</browser>\n"
        '<result tone="success">\nDone.\n</result>\n</group>\n'
    )
    assert 'class="pd-group"' in html
    assert 'class="pd-result pd-result--tone-success"' in html


def test_group_in_compare_side():
    html = _render_page_text(
        '<compare labels="A|B">\n'
        "<group>\n<code>\nx\n</code>\n<code>\ny\n</code>\n</group>\n"
        "<group>\n<code>\np\n</code>\n<code>\nq\n</code>\n</group>\n"
        "</compare>\n"
    )
    assert html.count('class="pd-compare-side"') == 2
    assert html.count('class="pd-group"') == 2


def test_render_is_deterministic_for_new_components():
    body = (
        "<group>\n<browser>\nhttps://a.test\n</browser>\n"
        '<code lang="http" syntax="auto">\nHTTP/1.1 200 OK\n</code>\n'
        '<result tone="note">\nn\n</result>\n</group>\n'
        '<terminal mark="/x">\n$ curl /x\ndone\n</terminal>\n'
    )
    assert _render_page_text(body) == _render_page_text(body)
