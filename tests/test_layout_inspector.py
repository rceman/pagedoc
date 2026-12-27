"""Regression tests for the generic Layout Inspector (L01-L16),
declared equal-height composition groups (equalize=...), visual debug
artifacts, and publication PDF byte-invariance."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import pagedoc
from pagedoc.layout_rules import LayoutRulesConfig, load_layout_rules


def _make_theme(tmp_path: Path, extra_css: str = "") -> Path:
    theme_dir = tmp_path / "theme"
    theme_dir.mkdir(parents=True, exist_ok=True)
    # Reuse builtin font binaries so typography is 100% portable and local
    builtin_fonts = Path(pagedoc.__file__).resolve().parent / "theme" / "builtin" / "fonts"
    css = f"""
* {{ box-sizing: border-box; }}
body {{ margin: 0; padding: 0; background: #000; font-family: var(--pd-font-prose, sans-serif); }}
p, pre, figure {{ margin: 0; }}
.pd-page {{ position: relative; background: #000; overflow: hidden; }}
.pd-region {{ position: absolute; }}
.pd-page-group {{ height: 100px; display: flex; align-items: center; justify-content: center; font-size: 48px; color: #fff; }}
.pd-page-title {{ height: 100px; display: flex; align-items: center; justify-content: center; font-weight: 400; font-size: 48px; line-height: 54px; color: #1da1f2; white-space: pre-line; text-align: center; }}
.pd-page-content {{ overflow: hidden; }}
.pd-page-content > p {{ padding: 18px 20px; background: #15202b; color: #fff; font-size: 24px; line-height: 32px; white-space: pre-line; }}
.pd-group > * {{ margin: 0; }}
.pd-codeblock {{ background: #fff; color: #000; padding: 18px 20px; }}
.pd-codeblock-body {{ font-family: var(--pd-font-mono, monospace); font-size: 20px; line-height: 28px; white-space: pre-wrap; overflow-wrap: break-word; }}
.pd-codeblock-body code {{ padding: 0; background: none; font: inherit; color: inherit; }}
.pd-note, .pd-result {{ padding: 16px 20px; background: #15202b; color: #fff; font-size: 22px; line-height: 30px; text-align: left; }}
.pd-row {{ display: flex; align-items: flex-start; }}
.pd-row--align-stretch {{ align-items: stretch; }}
.pd-row-cell {{ min-width: 0; }}
.pd-section-heading {{ height: 60px; display: flex; gap: 16px; }}
.pd-section-tag {{ width: 180px; display: flex; align-items: center; justify-content: center; font-family: var(--pd-font-mono, monospace); font-size: 24px; color: #1da1f2; border: 2px solid #1da1f2; }}
.pd-section-description {{ flex: 1; display: flex; align-items: center; padding: 0 16px; font-size: 22px; color: #fff; background: #15202b; border: 2px solid #1da1f2; }}
.pd-section-body > * {{ margin-top: 16px; }}
code {{ font-family: var(--pd-font-mono, monospace); font-size: 0.9em; background: none; padding: 0; }}
{extra_css}
""".strip()
    (theme_dir / "theme.css").write_text(css + "\n", encoding="utf-8")
    yaml_txt = f"""
id: test-inspector-theme
version: 1
page:
  width: 1000
  height: 1500
  unit: px
regions:
  header:
    x: 40
    y: 20
    width: 920
    height: 200
  content:
    x: 40
    y: 240
    width: 920
    height: 1160
  footer:
    x: 40
    y: 1420
    width: 920
    height: 60
spacing:
  block: 20
  internal: 16
  row-gap: 20
splits:
  equal: [1, 1]
  wide-left: [2, 1]
gaps:
  compact: 12
  standard: 20
fonts:
  prose:
    family: "'Inter', sans-serif"
    source: "{(builtin_fonts / 'Inter-Regular.ttf').as_posix()}"
  mono:
    family: "'Roboto Mono', monospace"
    source: "{(builtin_fonts / 'RobotoMono-Regular.ttf').as_posix()}"
css: theme.css
""".strip()
    (theme_dir / "theme.yaml").write_text(yaml_txt + "\n", encoding="utf-8")
    return theme_dir / "theme.yaml"


def _make_doc(tmp_path: Path, body: str, *, title: str = "Single Line Title", extra_css: str = "") -> Path:
    theme_path = _make_theme(tmp_path, extra_css=extra_css)
    pages_dir = tmp_path / "pages"
    pages_dir.mkdir(exist_ok=True)
    page_path = pages_dir / "p1.book.md"
    page_path.write_text(
        f"---\nid: sample-page\ngroup: Demo\ntitle: {json.dumps(title)}\n---\n\n{body}\n",
        encoding="utf-8",
    )
    manifest = tmp_path / "document.yaml"
    manifest.write_text(
        f"id: test-doc\ntitle: Test Doc\ntheme: {theme_path}\npages:\n  - pages/p1.book.md\n",
        encoding="utf-8",
    )
    return manifest


def _ids(report) -> set[str]:
    return {f.id for f in report.findings}


# ---------------------------------------------------------------------------
# P64 regression: L01 multiline inline-code indentation defect vs clean fix
# ---------------------------------------------------------------------------


def test_l01_detects_p64_inline_code_first_line_indent_and_passes_when_fixed(tmp_path: Path):
    body = """
<row split="equal" align="stretch">

<group>
<code lang="html">
<form action="javascript:alert(1)">
  <button>go</button>
</form>
</code>
<note>
Submitting the form via its button or `Enter` runs the URL when allowed by policy.
</note>
</group>

<group>
<code lang="html">
<form action="/safe"><button
  formaction="javascript:alert(1)">go</button></form>
</code>
<note>
`formaction` on `<button>` or `<input type="submit">` overrides the parent form action on submit.
</note>
</group>

</row>
"""
    # Buggy theme: global inline <code> carries padding: 0 10px (exact P64 root cause!)
    buggy_manifest = _make_doc(tmp_path / "buggy", body, extra_css="code { padding: 0 10px; }")
    buggy_report = pagedoc.audit_document(buggy_manifest)
    l01 = [f for f in buggy_report.findings if f.id == "L01"]
    assert l01, "L01 must detect +10px inline-code first-line inset"
    assert all(f.severity == "error" for f in l01)
    assert any("10.0px" in f.measured for f in l01)

    # Fixed theme: zero padding on inline <code> inside notes
    clean_manifest = _make_doc(tmp_path / "clean", body, extra_css=".pd-note code { padding: 0; }")
    clean_report = pagedoc.audit_document(clean_manifest)
    assert "L01" not in _ids(clean_report), f"Expected clean L01, got: {clean_report.findings}"


def test_l01_accepts_intentional_code_indent_centered_text_and_text_indent(tmp_path: Path):
    body = """
<code lang="html">
<form action="/x">
  <button>indented</button>
    <span>deeper</span>
</form>
</code>

<result tone="note">
Centered multi-line result text that wraps cleanly across two balanced lines inside the result bar without failing left-edge rules.
</result>
"""
    manifest = _make_doc(
        tmp_path,
        body,
        extra_css=".pd-result { text-align: center; } .pd-page-content > p { text-indent: 24px; }",
    )
    report = pagedoc.audit_document(manifest)
    assert "L01" not in _ids(report)


# ---------------------------------------------------------------------------
# Phase 3 regression: automatic equal-height composition groups (P64 4-card pattern)
# ---------------------------------------------------------------------------


def test_equalize_group_synchronizes_all_four_paired_panels_and_keeps_standalone_independent(
    tmp_path: Path,
):
    body_unequal = """
<section tag="<a>" description="Pair one">
<row split="equal" align="stretch">
<group>
<code lang="html">
<a href="javascript:alert(1)">go</a>
</code>
<note>
Short caption.
</note>
</group>
<group>
<code lang="html">
<a href="#" onmouseover="alert(1)"
   style="position:fixed;inset:0;
          z-index:99999"></a>
</code>
<note>
Longer caption that wraps cleanly across three full lines inside this narrow paired column so its height differs.
</note>
</group>
</row>
</section>

<section tag="<form>" description="Pair two">
<row split="equal" align="stretch">
<group>
<code lang="html">
<form action="javascript:alert(1)">
  <button>go</button>
</form>
</code>
<note>
Two-line caption explaining form action submit behavior clearly.
</note>
</group>
<group>
<code lang="html">
<form action="/safe"><button>go</button></form>
</code>
<note>
Brief caption.
</note>
</group>
</row>
</section>

<section tag="<math>" description="Independent standalone">
<group>
<code lang="html">
<math><anytag href="javascript:alert(1)">xss</anytag></math>
</code>
<result tone="note">
Standalone full-width example.
</result>
</group>
</section>
"""
    # Without equalize: L04 and L05 must fire!
    m_before = _make_doc(tmp_path / "before", body_unequal)
    rep_before = pagedoc.audit_document(m_before)
    assert "L04" in _ids(rep_before), "L04 must catch unequal paired white panels"
    assert "L05" in _ids(rep_before), "L05 must catch misaligned internal white/dark seams"

    # With equalize="paired-cards" on BOTH paired rows (standalone <math> stays independent):
    body_eq = body_unequal.replace(
        '<row split="equal" align="stretch">',
        '<row split="equal" align="stretch" equalize="paired-cards">',
    )
    m_after = _make_doc(tmp_path / "after", body_eq)
    compiled = pagedoc.compile_document(m_after)
    assert compiled.fits
    rep_after = compiled.audit_layout()
    assert "L04" not in _ids(rep_after), f"Unexpected L04: {[f for f in rep_after.findings if f.id == 'L04']}"
    assert "L05" not in _ids(rep_after), f"Unexpected L05: {[f for f in rep_after.findings if f.id == 'L05']}"
    assert "L06" not in _ids(rep_after), f"Unexpected L06: {[f for f in rep_after.findings if f.id == 'L06']}"

    # Verify exact rendered heights of all 4 paired white panels, all 4 dark captions, and standalone <math>
    pg = rep_after.geometries[0]
    code_boxes = [e for e in pg.elements if e.role == "codeblock"]
    note_boxes = [e for e in pg.elements if e.role == "note"]
    assert len(code_boxes) == 5  # 4 paired + 1 standalone
    assert len(note_boxes) == 4  # 4 paired captions
    paired_code_h = [round(c.height, 1) for c in code_boxes[:4]]
    paired_note_h = [round(n.height, 1) for n in note_boxes]
    standalone_code_h = round(code_boxes[4].height, 1)
    assert len(set(paired_code_h)) == 1, f"All 4 paired white panels must match: {paired_code_h}"
    assert len(set(paired_note_h)) == 1, f"All 4 paired dark captions must match: {paired_note_h}"
    assert standalone_code_h < paired_code_h[0], (
        f"Standalone 1-line example ({standalone_code_h}) must remain independent of 3-line paired height ({paired_code_h[0]})"
    )


# ---------------------------------------------------------------------------
# L02, L03, L07, L08, L09, L10, L11, L12, L13, L14, L15, L16 defect detection
# ---------------------------------------------------------------------------


def test_l02_l03_detect_zero_padding_crowding(tmp_path: Path):
    m = _make_doc(
        tmp_path,
        "<note>\nCrowded note line one\nCrowded note line two\n</note>\n",
        extra_css=".pd-note { padding: 0; }",
    )
    ids = _ids(pagedoc.audit_document(m))
    assert "L02" in ids
    assert "L03" in ids


def test_l10_detects_mid_token_wrap_and_respects_authored_breaks(tmp_path: Path):
    # Deliberate narrow code box forcing z- / index:99999 mid-token wrap
    body = """
<row split="equal" align="stretch">
<code lang="html">
<a href="javascript:alert(1)">ok</a>
</code>
<code lang="html">
<a href="#" style="position:fixed;inset:0;z-index:99999"></a>
</code>
</row>
"""
    m = _make_doc(tmp_path, body)
    rep = pagedoc.audit_document(m)
    assert "L10" in _ids(rep)

    # Clean intentional authored line break after inset:0; must NOT trigger L10
    body_clean = """
<row split="equal" align="stretch">
<code lang="html">
<a href="#ok">x</a>
</code>
<code lang="html">
<a href="#"
   style="position:fixed;inset:0;
          z-index:99999"></a>
</code>
</row>
"""
    m_clean = _make_doc(tmp_path / "clean", body_clean)
    rep_clean = pagedoc.audit_document(m_clean)
    assert "L10" not in _ids(rep_clean)


def test_l11_detects_orphan_word_and_l13_detects_multiline_subtitle_and_l14_detects_low_utilization(
    tmp_path: Path,
):
    body = (
        "<note>\n"
        "This introductory narrative sentence is carefully measured inside the note box so that only one trailing word wraps alone onto the next line below right here: orphanword.\n"
        "</note>\n"
    )
    m = _make_doc(tmp_path, body, title="First Subtitle Line\nSecond Subtitle Line")
    rep = pagedoc.audit_document(m)
    ids = _ids(rep)
    assert "L11" in ids, f"Expected L11 orphan warning, got {rep.findings}"
    assert "L13" in ids, f"Expected L13 subtitle line budget warning, got {rep.findings}"
    assert "L14" in ids, f"Expected L14 low utilization warning, got {rep.findings}"


def test_l09_detects_clipped_overflow_hidden_content(tmp_path: Path):
    body = "<note>\nLine one\n\nLine two\n\nLine three\n\nLine four\n</note>\n"
    m = _make_doc(tmp_path, body, extra_css=".pd-note { height: 50px; overflow: hidden; }")
    rep = pagedoc.audit_document(m)
    assert "L09" in _ids(rep)


def test_l12_detects_offcenter_label_and_l15_detects_synthetic_bold_and_l16_detects_overlap(
    tmp_path: Path,
):
    body = """
<note>
First block with synthetic bold.
</note>

<result tone="note">
Second overlapping block.
</result>
"""
    extra_css = (
        ".pd-page-group { align-items: flex-start; padding-top: 2px; }\n"
        ".pd-note { font-weight: 700; }\n"
        ".pd-result { margin-top: -45px; }\n"
    )
    m = _make_doc(tmp_path, body, extra_css=extra_css)
    rep = pagedoc.audit_document(m)
    ids = _ids(rep)
    assert "L12" in ids, f"Expected L12 off-center label, got {ids}"
    assert "L15" in ids, f"Expected L15 synthetic font-weight 700, got {ids}"
    assert "L16" in ids, f"Expected L16 component overlap, got {ids}"


def test_l07_detects_off_scale_gap_and_yaml_rules_exceptions(tmp_path: Path):
    body = "First block.\n\nSecond block.\n"
    m = _make_doc(tmp_path, body, extra_css=".pd-page-content > p { margin-bottom: 47px; }")
    rep = pagedoc.audit_document(m)
    assert "L07" in _ids(rep)

    # Consumer YAML rules can suppress L07 via severities or exceptions
    rules_yaml = tmp_path / "rules.yaml"
    rules_yaml.write_text("severities:\n  L07: off\n", encoding="utf-8")
    rep_muted = pagedoc.audit_document(m, rules=rules_yaml)
    assert "L07" not in _ids(rep_muted)


# ---------------------------------------------------------------------------
# Phase 4 & 7: Visual Debug Mode + Publication PDF Byte-Invariance
# ---------------------------------------------------------------------------


def test_debug_overlay_outputs_and_pdf_byte_invariance(tmp_path: Path):
    body = "Sample narrative paragraph for debug artifact and byte-invariance check.\n\n<note>\nClean note block.\n</note>\n"
    m = _make_doc(tmp_path, body)

    # Compile 1: pure publication build (inspection never called)
    c_plain = pagedoc.compile_document(m)
    pdf_plain = c_plain.pdf_bytes()

    # Compile 2: run audit_layout + write_debug_artifacts, then emit publication PDF
    c_inspected = pagedoc.compile_document(m)
    pdf_before_audit = c_inspected.pdf_bytes()
    debug_dir = tmp_path / "debug_out"
    manifest_out = c_inspected.write_debug_artifacts(debug_dir, page_labels={0: "P01"})
    pdf_after_audit = c_inspected.pdf_bytes()

    # Strict byte-for-byte publication PDF invariance
    assert hashlib.sha256(pdf_plain).hexdigest() == hashlib.sha256(pdf_before_audit).hexdigest()
    assert hashlib.sha256(pdf_plain).hexdigest() == hashlib.sha256(pdf_after_audit).hexdigest()
    assert pdf_plain == pdf_after_audit

    # Verify all three debug outputs exist and are valid
    json_path = Path(manifest_out["json_report"])
    assert json_path.is_file()
    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["schema_version"] == 1
    assert parsed["pages_audited"] == 1
    assert len(manifest_out["pages"]) == 1
    clean_png = Path(manifest_out["pages"][0]["clean_png"])
    debug_png = Path(manifest_out["pages"][0]["debug_png"])
    assert clean_png.is_file() and clean_png.stat().st_size > 1000
    assert debug_png.is_file() and debug_png.stat().st_size > 1000
    assert clean_png.read_bytes() != debug_png.read_bytes()


def test_l04_compares_overall_side_height_for_asymmetric_group_vs_single_panel(tmp_path: Path):
    """When one <compare> side holds a multi-panel <group> and the other side holds
    a single stretched panel, L04 compares overall side height rather than top-slot
    height against the full single panel (regression from P04)."""
    body = """
<compare labels="REQUEST + RESPONSE|SINGLE CHECKLIST">

<group>

<request>
GET /api/invoices/4821 HTTP/1.1
Host: app.example.test
</request>

<response>
HTTP/1.1 200 OK
Content-Type: application/json

{"id": "4821", "owner": "alice"}
</response>

</group>

<code lang="text">
DO NOT:
- Scan sequential IDs
- Read other customers' data
- Modify state after proof
- Escalate past boundary
</code>

</compare>
"""
    m = _make_doc(
        tmp_path,
        body,
        extra_css=(
            ".pd-compare-sides { display: flex; gap: 20px; }\n"
            ".pd-compare-side { flex: 1 1 0; min-width: 0; }\n"
            ".pd-request-body, .pd-response-body { margin: 0; padding: 20px; }\n"
        ),
    )
    rep = pagedoc.audit_document(m)
    assert "L04" not in _ids(rep), f"Asymmetric group vs single panel should not false-positive L04: {rep.findings}"

