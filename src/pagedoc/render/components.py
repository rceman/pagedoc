"""Component renderers bound to the registry via ``spec.renderer``.

Each renderer emits deterministic, semantic, fully-escaped HTML using the
stable ``pd-*`` classes from THEME_SPEC.md. Raw bodies are emitted as
escaped text (optionally with deterministic token colouring and literal
marks — see render/syntax.py): authored markup can never become
executable markup.

When a ``RenderCtx`` is supplied, every component element carries a
``data-pd-node`` id so backend layout diagnostics can point back to the
authored source span.
"""

from __future__ import annotations

from urllib.parse import SplitResult, urlsplit

from ..ast import ComponentNode
from ..registry import ComponentSpec
from .context import RenderCtx
from .markdown import _ind, esc, esc_attr, render_blocks
from .syntax import render_raw_body, render_technical_line


def render_component(
    node: ComponentNode,
    spec: ComponentSpec,
    registry: dict[str, ComponentSpec],
    ctx: RenderCtx | None = None,
) -> str:
    html = _RENDERERS[spec.renderer](node, spec, registry, ctx)
    gap = node.attrs.get("gap")
    if isinstance(gap, str) and gap:
        # Every renderer emits its root element first; the first class
        # attribute is therefore always the component's own. Theme-owned
        # ``gaps`` presets become ``pd-gap-<name>`` on the root element.
        marker = 'class="'
        idx = html.find(marker)
        if idx >= 0:
            html = (
                html[: idx + len(marker)]
                + f"pd-gap-{esc_attr(gap)} "
                + html[idx + len(marker) :]
            )
    return html


def _nid(node: ComponentNode, ctx: RenderCtx | None) -> str:
    if ctx is None or not ctx.annotate:
        return ""
    return f' data-pd-node="{ctx.node_id(node, "component")}"'


def _render_children(
    nodes: list[ComponentNode], registry: dict[str, ComponentSpec], ctx
) -> str:
    return "\n".join(render_component(c, registry[c.name], registry, ctx) for c in nodes)


def _raw_surface_html(node: ComponentNode, default_lang: str) -> str:
    """Escaped, optionally token-coloured, raw body for one component.

    ``syntax`` defaults to ``plain`` (escaped text, no spans) — matching
    the original escaped-emit contract. ``mark`` wraps one authored
    literal in ``<span class="pd-mark">``; validation guarantees exactly
    one occurrence, so the rendered text equals the authored bytes.
    """

    raw = node.raw or ""
    language = str(node.attrs.get("lang", default_lang))
    syntax = str(node.attrs.get("syntax", "plain"))
    mark = node.attrs.get("mark")
    return render_raw_body(raw, language, syntax, str(mark) if mark else None)


def _render_request(node, spec, registry, ctx) -> str:
    lines = [
        f'<figure class="pd-request pd-tech" data-pd-lang="{esc_attr(node.attrs.get("lang", "http"))}"'
        f"{_nid(node, ctx)}>"
    ]
    title = node.attrs.get("title")
    if title:
        lines.append(_ind(f'<figcaption class="pd-request-title">{esc(title)}</figcaption>'))
    body = _raw_surface_html(node, "http")
    lines.append(_ind(f'<pre class="pd-request-body"><code>{body}</code></pre>'))
    lines.append("</figure>")
    return "\n".join(lines)


def _render_response(node, spec, registry, ctx) -> str:
    lines = [
        f'<figure class="pd-response pd-tech" data-pd-lang="{esc_attr(node.attrs.get("lang", "auto"))}"'
        f"{_nid(node, ctx)}>"
    ]
    title = node.attrs.get("title")
    status = node.attrs.get("status")
    if title or status:
        cap_parts = [esc(title)] if title else []
        if status:
            cap_parts.append(f'<span class="pd-response-status">{esc(status)}</span>')
        lines.append(_ind(f'<figcaption class="pd-response-title">{" ".join(cap_parts)}</figcaption>'))
    body = _raw_surface_html(node, "auto")
    lines.append(_ind(f'<pre class="pd-response-body"><code>{body}</code></pre>'))
    lines.append("</figure>")
    return "\n".join(lines)


def _render_codeblock(node, spec, registry, ctx) -> str:
    lines = [
        f'<figure class="pd-codeblock pd-tech" data-pd-lang="{esc_attr(node.attrs.get("lang", "auto"))}"'
        f"{_nid(node, ctx)}>"
    ]
    title = node.attrs.get("title")
    if title:
        lines.append(_ind(f'<figcaption class="pd-codeblock-title">{esc(title)}</figcaption>'))
    body = _raw_surface_html(node, "auto")
    lines.append(_ind(f'<pre class="pd-codeblock-body"><code>{body}</code></pre>'))
    lines.append("</figure>")
    return "\n".join(lines)


def _render_terminal(node, spec, registry, ctx) -> str:
    """Terminal transcript: lines starting with ``prompt``+space render
    the prompt run in a distinct span; other lines are output lines."""

    prompt = str(node.attrs.get("prompt", "$"))
    language = str(node.attrs.get("lang", "shell"))
    syntax = str(node.attrs.get("syntax", "plain"))
    mark = node.attrs.get("mark")
    mark = str(mark) if mark else None
    lines = [f'<div class="pd-terminal pd-tech"{_nid(node, ctx)}>']
    title = node.attrs.get("title")
    if title:
        lines.append(_ind(f'<p class="pd-terminal-title">{esc(title)}</p>'))
    for line in (node.raw or "").split("\n"):
        prefix = f"{prompt} "
        if prompt and line.startswith(prefix):
            content = render_technical_line(
                line[len(prefix):], language, syntax, mark
            )
            lines.append(
                _ind(
                    '<div class="pd-term-line">'
                    f'<span class="pd-term-prompt">{esc(prefix)}</span>'
                    f"{content}</div>"
                )
            )
        else:
            content = render_technical_line(line, language, syntax, mark)
            lines.append(
                _ind(f'<div class="pd-term-line pd-term-output">{content}</div>')
            )
    lines.append("</div>")
    return "\n".join(lines)


def _render_browser(node, spec, registry, ctx) -> str:
    raw = node.raw or ""
    url = next((ln.strip() for ln in raw.split("\n") if ln.strip()), "")
    lines = [f'<div class="pd-browser pd-tech"{_nid(node, ctx)}>']
    title = node.attrs.get("title")
    if title:
        lines.append(_ind(f'<div class="pd-browser-title">{esc(title)}</div>'))
    lines.append(_ind('<div class="pd-browser-bar">'))
    bar = _browser_url_html(url)
    status = node.attrs.get("status")
    if status:
        bar += f'\n<span class="pd-browser-status">{esc(status)}</span>'
    lines.append(_ind(bar, 2))
    lines.append(_ind("</div>"))
    lines.append("</div>")
    return "\n".join(lines)


def _browser_url_html(url: str) -> str:
    """Render one authored URL as structured, escaped segments.

    Fidelity contract: authored URL text is never silently rewritten —
    userinfo (including passwords) is displayed verbatim (HTML-escaped).
    Malformed input degrades to a single escaped raw span; this function
    must never raise on malformed input.
    """

    try:
        parts = urlsplit(url)
    except ValueError:
        # Malformed authorities (e.g. unclosed IPv6 bracket) — raw fallback.
        parts = SplitResult("", "", url, "", "")
    segments: list[str] = []
    if parts.scheme and parts.netloc:
        cls = "pd-browser-secure" if parts.scheme == "https" else "pd-browser-insecure"
        label = "Secure" if parts.scheme == "https" else "Not secure"
        # Semantic hook only — the visible cue (text pill, drawn icon,
        # badge) is theme-owned CSS. Keeping the indicator text-free lets
        # a theme draw a glyph shape without leaking text into the page's
        # extracted reader text; the a11y label stays on the element.
        segments.append(
            f'<span class="{cls}" role="img" aria-label="{label} connection"></span>'
        )
    body: list[str] = []
    if parts.scheme:
        body.append(f'<span class="pd-url-scheme">{esc(parts.scheme)}</span>')
    if parts.netloc:
        body.append('<span class="pd-url-delim">://</span>')
        # Parse the authority ourselves so invalid ports/IPv6 cannot raise
        # (SplitResult.port/.hostname may raise ValueError). Authored
        # text is shown verbatim, escaped.
        netloc = parts.netloc
        userinfo = ""
        hostport = netloc
        if "@" in netloc:
            userinfo, hostport = netloc.rsplit("@", 1)
        if userinfo:
            body.append(f'<span class="pd-url-userinfo">{esc(userinfo)}@</span>')
        if hostport.startswith("[") and "]" in hostport:
            host, _, rest = hostport.partition("]")
            body.append(f'<span class="pd-url-host">{esc(host + "]")}</span>')
            if rest:
                body.append(f'<span class="pd-url-port">{esc(rest)}</span>')
        elif ":" in hostport:
            host, _, port = hostport.rpartition(":")
            body.append(f'<span class="pd-url-host">{esc(host)}</span>')
            body.append(f'<span class="pd-url-port">:{esc(port)}</span>')
        else:
            body.append(f'<span class="pd-url-host">{esc(hostport)}</span>')
    if parts.path:
        body.append(f'<span class="pd-url-path">{esc(parts.path)}</span>')
    if parts.query:
        body.append(f'<span class="pd-url-query">?{esc(parts.query)}</span>')
    if parts.fragment:
        body.append(f'<span class="pd-url-fragment">#{esc(parts.fragment)}</span>')
    if not body:
        body.append(f'<span class="pd-url-raw">{esc(url)}</span>')
    segments.append('<span class="pd-browser-url">' + "".join(body) + "</span>")
    # No whitespace between the indicator and the URL span: adjacent
    # inline markup keeps a flex-free bar free of a stray space glyph.
    return "".join(segments)


def _render_note(node, spec, registry, ctx) -> str:
    tone = node.attrs.get("tone", "note")
    lines = [f'<aside class="pd-note pd-note--tone-{esc_attr(tone)}"{_nid(node, ctx)}>']
    if tone == "warning":
        lines.append(
            _ind('<p class="pd-note-cue"><span class="pd-note-cue-dot"></span>Warning</p>')
        )
    title = node.attrs.get("title")
    if title:
        lines.append(_ind(f'<p class="pd-note-title">{esc(title)}</p>'))
    if node.body:
        lines.append(_ind(render_blocks(node.body, ctx)))
    lines.append("</aside>")
    return "\n".join(lines)


def _render_result(node, spec, registry, ctx) -> str:
    tone = str(node.attrs.get("tone", "note"))
    lines = [
        f'<div class="pd-result pd-result--tone-{esc_attr(tone)}"{_nid(node, ctx)}>'
    ]
    title = node.attrs.get("title")
    if title:
        lines.append(_ind(f'<p class="pd-result-title">{esc(title)}</p>'))
    if node.body:
        lines.append(_ind(render_blocks(node.body, ctx)))
    lines.append("</div>")
    return "\n".join(lines)


def _render_group(node, spec, registry, ctx) -> str:
    """Atomic vertical cluster: children attach with no inter-block gap.

    A ``note``/``result`` child renders as an annotation row attached to
    the technical surface(s) above it; the grouping semantic — "one
    evidence unit" — is what themes bind chrome to.
    """

    lines = [f'<div class="pd-group"{_nid(node, ctx)}>']
    lines.append(_ind(_render_children(node.children or [], registry, ctx)))
    lines.append("</div>")
    return "\n".join(lines)


def _resolve_row_split(node: ComponentNode, spec: ComponentSpec, ctx) -> tuple[str, str]:
    """Return (authored, resolved) split for a row.

    ``auto`` resolves via registry ``auto_split_rules`` keyed on the
    ordered child component types, falling back to ``auto_split``.
    """

    authored = str(node.attrs.get("split", "auto"))
    if authored != "auto":
        return authored, authored
    rules = spec.layout_hints.get("auto_split_rules", {})
    pair = tuple(c.name for c in (node.children or []))
    resolved = rules.get(pair, spec.layout_hints.get("auto_split", "equal"))
    return authored, resolved


def _render_row(node, spec, registry, ctx) -> str:
    authored_split, resolved_split = _resolve_row_split(node, spec, ctx)
    align = str(node.attrs.get("align", "start"))
    node_id = ""
    if ctx is not None:
        node_id = ctx.node_id(node, "component")
        if authored_split == "auto":
            resolved_split = ctx.override(node_id, "split") or resolved_split
        ctx.record_resolved(node_id, "split", resolved_split)
    equalize = node.attrs.get("equalize")
    lines = [
        f'<div class="pd-row pd-row--split-{esc_attr(resolved_split)} pd-row--align-{esc_attr(align)}"'
        f' data-pd-split="{esc_attr(authored_split)}" data-pd-align="{esc_attr(align)}"'
        + (f' data-pd-equalize="{esc_attr(str(equalize))}"' if equalize else "")
        + (f' data-pd-node="{node_id}"' if node_id else "")
        + ">"
    ]
    for child in node.children or []:
        inner = render_component(child, registry[child.name], registry, ctx)
        lines.append(_ind(f'<div class="pd-row-cell">\n{_ind(inner)}\n</div>'))
    lines.append("</div>")
    return "\n".join(lines)


def _resolved_layout(node: ComponentNode, spec: ComponentSpec, ctx) -> tuple[str, str]:
    """(authored, resolved) orientation for compare/flow.

    ``auto`` prefers the registry ``auto_layout`` hint (horizontal); a
    prior backend pass may have recorded a vertical override in
    ``ctx.resolutions``.
    """

    authored = str(node.attrs.get("layout", "auto"))
    if authored != "auto":
        return authored, authored
    resolved = spec.layout_hints.get("auto_layout", "horizontal")
    return authored, resolved


def _render_compare(node, spec, registry, ctx) -> str:
    authored_layout, resolved = _resolved_layout(node, spec, ctx)
    node_id = ""
    if ctx is not None:
        node_id = ctx.node_id(node, "component")
        if authored_layout == "auto":
            resolved = ctx.override(node_id, "layout") or resolved
        ctx.record_resolved(node_id, "layout", resolved)
    labels = node.attrs.get("labels")
    label_parts = [p.strip() for p in str(labels).split("|")] if labels else []
    equalize = node.attrs.get("equalize")
    lines = [
        f'<div class="pd-compare pd-compare--layout-{esc_attr(resolved)}"'
        f' data-pd-layout="{esc_attr(authored_layout)}"'
        + (f' data-pd-equalize="{esc_attr(str(equalize))}"' if equalize else "")
        + (f' data-pd-node="{node_id}"' if node_id else "")
        + ">",
        _ind('<div class="pd-compare-sides">'),
    ]
    for idx, child in enumerate(node.children or []):
        side = ['<div class="pd-compare-side">']
        if idx < len(label_parts):
            side.append(_ind(f'<p class="pd-compare-label">{esc(label_parts[idx])}</p>'))
        inner = render_component(child, registry[child.name], registry, ctx)
        side.append(_ind(inner))
        side.append("</div>")
        lines.append(_ind("\n".join(side), 2))
    lines.append(_ind("</div>"))
    lines.append("</div>")
    return "\n".join(lines)


def _render_flow(node, spec, registry, ctx) -> str:
    authored_layout, resolved = _resolved_layout(node, spec, ctx)
    node_id = ""
    if ctx is not None:
        node_id = ctx.node_id(node, "component")
        if authored_layout == "auto":
            resolved = ctx.override(node_id, "layout") or resolved
        ctx.record_resolved(node_id, "layout", resolved)
    lines = [
        f'<div class="pd-flow pd-flow--layout-{esc_attr(resolved)}"'
        f' data-pd-layout="{esc_attr(authored_layout)}"'
        + (f' data-pd-node="{node_id}"' if node_id else "")
        + ">"
    ]
    title = node.attrs.get("title")
    if title:
        lines.append(_ind(f'<p class="pd-flow-title">{esc(title)}</p>'))
    lines.append(_ind('<ol class="pd-flow-steps">'))
    for child in node.children or []:
        inner = render_component(child, registry[child.name], registry, ctx)
        lines.append(_ind(inner, 2))
    lines.append(_ind("</ol>"))
    lines.append("</div>")
    return "\n".join(lines)


def _render_step(node, spec, registry, ctx) -> str:
    lines = [f'<li class="pd-step"{_nid(node, ctx)}>']
    lines.append(_ind(f'<p class="pd-step-label">{esc(node.attrs.get("label", ""))}</p>'))
    if node.body:
        lines.append(_ind(render_blocks(node.body, ctx)))
    lines.append("</li>")
    return "\n".join(lines)


def _render_media(node, spec, registry, ctx) -> str:
    fit = str(node.attrs.get("fit", "contain"))
    size = str(node.attrs.get("size", "auto"))
    src = str(node.attrs.get("src", ""))
    alt = str(node.attrs.get("alt", ""))
    if ctx is not None:
        src = ctx.media_url(src)
    size_cls = f" pd-media--size-{esc_attr(size)}" if size != "auto" else ""
    lines = [f'<figure class="pd-media pd-media--fit-{esc_attr(fit)}{size_cls}"{_nid(node, ctx)}>']
    lines.append(_ind(f'<img class="pd-media-img" src="{esc_attr(src)}" alt="{esc_attr(alt)}">'))
    title = node.attrs.get("title")
    caption = render_blocks(node.body, ctx) if node.body else ""
    if title or caption:
        inner = ""
        if title:
            inner += f'<span class="pd-media-title">{esc(title)}</span>'
        if caption:
            inner += ("\n" if inner else "") + caption
        lines.append(_ind(f'<figcaption class="pd-media-caption">\n{_ind(inner)}\n</figcaption>'))
    lines.append("</figure>")
    return "\n".join(lines)


def _render_section(node, spec, registry, ctx) -> str:
    """Labeled section: a tag/description heading above child content.

    Generic "named ruleset" — the heading states the label and its
    summary; children (groups, rows, tables, media, …) are the section's
    entries. Colour/geometry is theme-owned.
    """

    tag = str(node.attrs.get("tag", ""))
    description = str(node.attrs.get("description", ""))
    lines = [
        f'<section class="pd-section"{_nid(node, ctx)}>',
        _ind('<div class="pd-section-heading">'),
        _ind(f'<span class="pd-section-tag">{esc(tag)}</span>', 2),
        _ind(f'<p class="pd-section-description">{esc(description)}</p>', 2),
        _ind("</div>"),
    ]
    children = node.children or []
    if children:
        lines.append(_ind('<div class="pd-section-body">'))
        for child in children:
            inner = render_component(child, registry[child.name], registry, ctx)
            lines.append(_ind(inner, 2))
        lines.append(_ind("</div>"))
    lines.append("</section>")
    return "\n".join(lines)


def _render_table(node, spec, registry, ctx) -> str:
    """Component table: trow/tcell children, header rows emit ``th``.

    Unlike the Markdown pipe-table (inline single-line cells), this form
    holds block-level cell content and keeps every cell's source span.
    """

    rows = node.children or []
    header_rows = [r for r in rows if str(r.attrs.get("kind", "body")) == "header"]
    body_rows = [r for r in rows if str(r.attrs.get("kind", "body")) != "header"]
    split = str(node.attrs.get("split", "auto"))
    split_cls = f" pd-table--split-{esc_attr(split)}" if split != "auto" else ""
    size = str(node.attrs.get("size", "auto"))
    wrap_cls = (
        f" pd-table-wrap--size-{esc_attr(size)}" if size != "auto" else ""
    )
    lines = [f'<div class="pd-table-wrap{wrap_cls}"{_nid(node, ctx)}>']
    lines.append(_ind(f'<table class="pd-table{split_cls}">'))
    if header_rows:
        lines.append(_ind("<thead>"))
        for row in header_rows:
            lines.append(_ind(_render_trow(row, spec, registry, ctx), 2))
        lines.append(_ind("</thead>"))
    if body_rows:
        lines.append(_ind("<tbody>"))
        for row in body_rows:
            lines.append(_ind(_render_trow(row, spec, registry, ctx), 2))
        lines.append(_ind("</tbody>"))
    lines.append("</table>")
    lines.append("</div>")
    return "\n".join(lines)


def _render_trow(node, spec, registry, ctx) -> str:
    is_header = str(node.attrs.get("kind", "body")) == "header"
    tag = "th" if is_header else "td"
    # compact markup: whitespace between <td> tags and cell content would
    # become literal text nodes inside the cell — anonymous boxes that
    # inflate table row heights.
    cells = [f'<tr class="pd-trow pd-trow--{"header" if is_header else "body"}"{_nid(node, ctx)}>']
    cells += [_render_tcell_html(cell, tag, ctx) for cell in (node.children or [])]
    cells.append("</tr>")
    return "".join(cells)


def _render_tcell_html(node, tag: str, ctx) -> str:
    inner = render_blocks(node.body, ctx) if node.body else ""
    return f'<{tag} class="pd-tcell"{_nid(node, ctx)}>{inner}</{tag}>'


def _render_tcell(node, spec, registry, ctx) -> str:
    # Standalone dispatch (validation guarantees a trow parent): emit a
    # body cell; header rows override via _render_trow above.
    return _render_tcell_html(node, "td", ctx)


_RENDERERS = {
    "request": _render_request,
    "response": _render_response,
    "codeblock": _render_codeblock,
    "terminal": _render_terminal,
    "browser": _render_browser,
    "note": _render_note,
    "result": _render_result,
    "group": _render_group,
    "row": _render_row,
    "compare": _render_compare,
    "flow": _render_flow,
    "step": _render_step,
    "media": _render_media,
    "section": _render_section,
    "table": _render_table,
    "trow": _render_trow,
    "tcell": _render_tcell,
}
