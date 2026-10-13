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


def test_section_structure_and_rendering():
    page = parse_body(
        '<section tag="MINIMUM" description="Least invasive evidence.">\n'
        "<group>\n<code>\nx\n</code>\n<note>\nwhy\n</note>\n</group>\n"
        "</section>\n"
    )
    node = _comp(page)
    assert node.name == "section"
    assert node.attrs["tag"] == "MINIMUM"
    assert node.attrs["description"] == "Least invasive evidence."
    assert [c.name for c in node.children] == ["group"]
    assert validate_page(page, get_registry()) == []


def test_section_requires_tag_and_description():
    for body in (
        "<section>\nx\n</section>\n",
        '<section tag="A">\nx\n</section>\n',
        '<section description="d">\nx\n</section>\n',
    ):
        with pytest.raises(PageDocError):
            parse_body(body)


def test_section_cannot_nest_inside_containers():
    """section is a top-level container; containers may not hold it."""
    page = parse_body(
        '<section tag="A" description="d">\n'
        "<code>\nx\n</code>\n"
        "</section>\n"
    )
    assert validate_page(page, get_registry()) == []
    page2 = parse_body(
        '<group>\n<section tag="A" description="d">\n<code>\nx\n</code>\n</section>\n'
        "<code>\ny\n</code>\n</group>\n"
    )
    diags = validate_page(page2, get_registry())
    assert any("section" in d.message for d in diags)


def test_table_trow_tcell_structure():
    page = parse_body(
        "<table>\n"
        '<trow kind="header">\n<tcell>\nA\n</tcell>\n<tcell>\nB\n</tcell>\n</trow>\n'
        "<trow>\n<tcell>\nline one\n\nline two\n</tcell>\n<tcell>\nx\n</tcell>\n</trow>\n"
        "</table>\n"
    )
    node = _comp(page)
    assert node.name == "table"
    assert [c.name for c in node.children] == ["trow", "trow"]
    assert node.children[0].attrs["kind"] == "header"
    cells = node.children[0].children
    assert [c.name for c in cells] == ["tcell", "tcell"]
    assert validate_page(page, get_registry()) == []


def test_table_rejects_non_trow_children():
    page = parse_body("<table>\n<note>\nx\n</note>\n</table>\n")
    diags = validate_page(page, get_registry())
    assert any("note" in d.message for d in diags)


def test_trow_rejects_non_tcell_children():
    page = parse_body(
        "<table>\n<trow>\n<note>\nx\n</note>\n</trow>\n</table>\n"
    )
    diags = validate_page(page, get_registry())
    assert any("note" in d.message for d in diags)


def test_tcell_outside_trow_rejected():
    page = parse_body("<tcell>\nx\n</tcell>\n")
    diags = validate_page(page, get_registry())
    assert any("tcell" in d.message for d in diags)


def test_table_renders_header_and_multiline_cells():
    page = parse_body(
        "<table>\n"
        '<trow kind="header">\n<tcell>\nStage\n</tcell>\n</trow>\n'
        "<trow>\n<tcell>\nRAW\n\nsecond line\n</tcell>\n</trow>\n"
        "</table>\n"
    )
    node = _comp(page)
    html = node.render(node_registry(page)) if False else _render(node)
    assert 'class="pd-table"' in html
    assert "<thead>" in html and 'class="pd-tcell"' in html
    assert "<th class=\"pd-tcell\">" in html
    assert "RAW" in html and "second line" in html


def test_page_marker_overrides_footer_display():
    from pagedoc.parser import parse_page_text

    page = parse_page_text(
        "---\nid: p1\ngroup: g\ntitle: t\npage_marker: TOC\n---\n\nBody.\n",
        "t.book.md",
        get_registry(),
    )
    from pagedoc.render.html import render_page
    html = render_page(page, get_registry(), None, 0, 3)
    assert 'pd-page-number">TOC<' in html


def _render(node):
    from pagedoc.render.components import render_component
    from pagedoc.registry import get_registry as _reg
    return render_component(node, _reg()[node.name], _reg(), None)


def node_registry(page):
    return get_registry()
