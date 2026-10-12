"""Component parsing happy-path tests."""

import pytest

from conftest import parse_body
from pagedoc.ast import ComponentNode
from pagedoc.errors import PageDocError
from pagedoc.registry import get_registry
from pagedoc.validation import validate_page


def _comp(page, idx=0) -> ComponentNode:
    node = page.children[idx]
    assert isinstance(node, ComponentNode)
    return node


def test_request_raw_body():
    page = parse_body(
        '<request title="Lookup">\nGET /api/items/42\nAccept: application/json\n</request>\n'
    )
    node = _comp(page)
    assert node.name == "request"
    assert node.raw == "GET /api/items/42\nAccept: application/json"
    assert node.attrs == {"title": "Lookup", "lang": "http"}
    assert node.source.start_line == 7
    assert node.source.end_line == 10


def test_response_raw_body():
    page = parse_body('<response status="200">\n{"id":42}\n</response>\n')
    node = _comp(page)
    assert node.name == "response"
    assert node.raw == '{"id":42}'
    assert node.attrs == {"status": "200", "lang": "auto"}


def test_literal_html_inside_raw_request():
    page = parse_body(
        "<request>\nPOST /x HTTP/1.1\nContent-Type: text/html\n\n"
        '<img src="/asset.png">\n<script>example()</script>\n</request>\n'
    )
    node = _comp(page)
    assert node.name == "request"
    assert '<img src="/asset.png">' in node.raw
    assert "<script>example()</script>" in node.raw


def test_raw_body_preserves_inner_blank_lines():
    page = parse_body("<request>\nGET /x\n\nHTTP-body\n</request>\n")
    assert _comp(page).raw == "GET /x\n\nHTTP-body"


def test_note_markdown_body():
    page = parse_body("<note>\nSome *supporting* text.\n</note>\n")
    node = _comp(page)
    assert node.name == "note"
    assert node.attrs["tone"] == "note"
    assert node.body is not None
    assert node.body[0].type == "paragraph"


def test_note_tone_warning():
    page = parse_body('<note tone="warning">\nCareful.\n</note>\n')
    assert _comp(page).attrs["tone"] == "warning"


def test_result_markdown_body():
    page = parse_body('<result title="Outcome">\nIt works.\n</result>\n')
    node = _comp(page)
    assert node.name == "result"
    assert node.attrs["title"] == "Outcome"
    assert node.body[0].type == "paragraph"


def test_row_valid_nesting():
    page = parse_body(
        "<row>\n\n<request>\nGET /x\n</request>\n\n<note>\nWhy.\n</note>\n\n</row>\n"
    )
    node = _comp(page)
    assert node.name == "row"
    assert [c.name for c in node.children] == ["request", "note"]
    assert node.attrs == {"split": "auto", "align": "start"}
    assert validate_page(page, get_registry()) == []


def test_row_split_and_align():
    page = parse_body(
        '<row split="wide-left" align="stretch">\n'
        "<request>\nGET /x\n</request>\n<note>\nN.\n</note>\n</row>\n"
    )
    node = _comp(page)
    assert node.attrs == {"split": "wide-left", "align": "stretch"}


def test_compare():
    page = parse_body(
        '<compare labels="Expected|Actual">\n'
        "<response>\n{}\n</response>\n<response>\n{}\n</response>\n</compare>\n"
    )
    node = _comp(page)
    assert node.name == "compare"
    assert node.attrs["labels"] == "Expected|Actual"
    assert node.attrs["layout"] == "auto"
    assert [c.name for c in node.children] == ["response", "response"]


def test_flow_with_steps():
    page = parse_body(
        "<flow>\n"
        '<step label="Input">\n`a`\n</step>\n'
        '<step label="Out">\ndone\n</step>\n'
        "</flow>\n"
    )
    node = _comp(page)
    assert node.name == "flow"
    assert [c.name for c in node.children] == ["step", "step"]
    assert node.children[0].attrs["label"] == "Input"
    assert node.children[0].body[0].type == "paragraph"
    assert validate_page(page, get_registry()) == []


def test_browser():
    page = parse_body(
        '<browser status="404">\nhttps://app.example.test/projects\n</browser>\n'
    )
    node = _comp(page)
    assert node.name == "browser"
    assert node.raw == "https://app.example.test/projects"
    assert node.attrs["status"] == "404"
    assert validate_page(page, get_registry()) == []


def test_media_local_asset(tmp_path):
    asset = tmp_path / "pic.png"
    asset.write_bytes(b"\x89PNG\r\n\x1a\n")
    from conftest import write_page
    from pagedoc.parser import parse_page_file

    page_path = write_page(
        tmp_path, '<media src="pic.png" alt="Screenshot">\nCaption.\n</media>\n'
    )
    page = parse_page_file(page_path, get_registry())
    assert validate_page(page, get_registry()) == []
    node = _comp(page)
    assert node.attrs["src"] == "pic.png"
    assert node.attrs["fit"] == "contain"


def test_crlf_source_parses():
    from pagedoc.parser import parse_page_text

    text = "---\r\nid: p\ngroup: G\ntitle: T\r\n---\r\n\r\n<request>\r\nGET /x\r\n</request>\r\n"
    page = parse_page_text(text, "p.book.md")
    node = page.children[0]
    assert node.raw == "GET /x"


def test_attribute_quote_escape():
    page = parse_body('<note title="say \\"hi\\"">\nx\n</note>\n')
    assert _comp(page).attrs["title"] == 'say "hi"'


def test_code_component_parses():
    page = parse_body(
        '<code lang="http" syntax="plain">\nHTTP/1.1 200 OK\n</code>\n'
    )
    node = _comp(page)
    assert node.name == "code"
    assert node.raw == "HTTP/1.1 200 OK"
    assert node.attrs["lang"] == "http"
    assert node.attrs["syntax"] == "plain"
    assert validate_page(page, get_registry()) == []


def test_terminal_component_parses_with_defaults():
    page = parse_body("<terminal>\n$ curl /x\nout\n</terminal>\n")
    node = _comp(page)
    assert node.name == "terminal"
    assert node.attrs["prompt"] == "$"
    assert node.attrs["lang"] == "shell"
    assert validate_page(page, get_registry()) == []


def test_group_component_parses_children():
    page = parse_body(
        "<group>\n<browser>\nhttps://a.test/x\n</browser>\n"
        "<code>\ny\n</code>\n<result>\nz\n</result>\n</group>\n"
    )
    group = _comp(page)
    assert group.name == "group"
    assert [c.name for c in group.children] == ["browser", "code", "result"]
    assert validate_page(page, get_registry()) == []


def test_group_inside_compare_side():
    page = parse_body(
        '<compare labels="A|B">\n'
        "<group>\n<browser>\nhttps://a.test\n</browser>\n<code>\nx\n</code>\n</group>\n"
        "<group>\n<browser>\nhttps://a.test\n</browser>\n<code>\ny\n</code>\n</group>\n"
        "</compare>\n"
    )
    compare = _comp(page)
    assert [c.name for c in compare.children] == ["group", "group"]
    assert validate_page(page, get_registry()) == []


def test_result_tone_attribute():
    page = parse_body('<result tone="danger">\nBlocked.\n</result>\n')
    node = _comp(page)
    assert node.attrs["tone"] == "danger"
    assert validate_page(page, get_registry()) == []


def test_mark_attribute_round_trips_in_ast():
    page = parse_body('<request mark="/x">\nGET /x\n</request>\n')
    node = _comp(page)
    assert node.attrs["mark"] == "/x"
    out = page.to_dict()
    assert out["children"][0]["attrs"]["mark"] == "/x"


def test_row_split_accepts_theme_preset_names():
    """Preset names are theme-owned; parse must not reject unknown names
    (theme-aware lint decides)."""

    page = parse_body(
        '<row split="nine-sixteen">\n<request>\nA\n</request>\n'
        "<response>\nB\n</response>\n</row>\n"
    )
    node = _comp(page)
    assert node.attrs["split"] == "nine-sixteen"
