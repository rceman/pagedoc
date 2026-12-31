"""Registry-driven structural validation.

All component rules come from registry descriptors; this module adds the
cross-node checks (nesting, child counts, component-specific semantic
contracts like browser's single-URL body and media's local-asset rule),
plus the theme-aware layout-preset check that can only run once the
document's theme is known (``validate_layout_presets``).
"""

from __future__ import annotations

import os
import re

from .ast import ComponentNode, PageChild, PageNode
from .errors import Diagnostic
from .registry import ROOT_PARENT, BodyMode, ComponentSpec

_REMOTE_SRC_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")

#: Components whose raw body may carry a ``mark`` literal.
_MARK_COMPONENTS = frozenset({"request", "response", "code", "terminal"})


def validate_page(
    page: PageNode, registry: dict[str, ComponentSpec]
) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    number = page.metadata.get("page_number")
    if number is not None and (
        not isinstance(number, int) or isinstance(number, bool) or number <= 0
    ):
        diagnostics.append(
            Diagnostic(
                page.source.path,
                page.source.start_line,
                1,
                f"front matter 'page_number' must be a positive integer; found {number!r}",
            )
        )
    marker = page.metadata.get("page_marker")
    if marker is not None and not isinstance(marker, str):
        diagnostics.append(
            Diagnostic(
                page.source.path,
                page.source.start_line,
                1,
                f"front matter 'page_marker' must be a string; found {marker!r}",
            )
        )
    stamp = page.metadata.get("page_stamp")
    if stamp is not None and not isinstance(stamp, str):
        diagnostics.append(
            Diagnostic(
                page.source.path,
                page.source.start_line,
                1,
                f"front matter 'page_stamp' must be a string; found {stamp!r}",
            )
        )
    density = page.metadata.get("density")
    if density is not None and not isinstance(density, str):
        diagnostics.append(
            Diagnostic(
                page.source.path,
                page.source.start_line,
                1,
                f"front matter 'density' must be a string; found {density!r}",
            )
        )
    for str_key in ("bookmark_group", "bookmark_label", "nav_target", "nav_label"):
        val = page.metadata.get(str_key)
        if val is not None and not isinstance(val, str):
            diagnostics.append(
                Diagnostic(
                    page.source.path,
                    page.source.start_line,
                    1,
                    f"front matter '{str_key}' must be a string; found {val!r}",
                )
            )
    bm_level = page.metadata.get("bookmark_level")
    if bm_level is not None and (
        not isinstance(bm_level, int)
        or isinstance(bm_level, bool)
        or not (1 <= bm_level <= 6)
    ):
        diagnostics.append(
            Diagnostic(
                page.source.path,
                page.source.start_line,
                1,
                f"front matter 'bookmark_level' must be an integer between 1 and 6; found {bm_level!r}",
            )
        )
    for child in page.children:
        if isinstance(child, ComponentNode):
            _validate_component(child, ROOT_PARENT, registry, diagnostics)
    return diagnostics


def _validate_component(
    node: ComponentNode,
    parent: str,
    registry: dict[str, ComponentSpec],
    diagnostics: list[Diagnostic],
) -> None:
    spec = registry[node.name]
    span = node.source

    if parent not in spec.allowed_parents:
        allowed = ", ".join(sorted(spec.allowed_parents))
        diagnostics.append(
            Diagnostic(
                span.path,
                span.start_line,
                span.start_col,
                f"component <{node.name}> is not allowed inside '{parent}'; allowed parents: {allowed}",
            )
        )

    if spec.body_mode is BodyMode.CHILDREN:
        children = node.children or []
        _check_children(node, spec, children, registry, diagnostics)

    if node.attrs.get("gap") is not None and parent != ROOT_PARENT:
        diagnostics.append(
            Diagnostic(
                span.path,
                span.start_line,
                span.start_col,
                f"attribute 'gap' is only valid on top-level components "
                f"(page children); <{node.name}> is inside '{parent}'",
            )
        )

    if node.name == "compare":
        _check_compare_labels(node, diagnostics)
    elif node.name == "browser":
        _check_browser_body(node, diagnostics)
    elif node.name == "media":
        _check_media_src(node, diagnostics)
    elif node.name == "group":
        _check_group_annotation_order(node, diagnostics)
    if node.name in _MARK_COMPONENTS:
        _check_mark(node, diagnostics)


def _check_children(
    node: ComponentNode,
    spec: ComponentSpec,
    children: list[ComponentNode],
    registry: dict[str, ComponentSpec],
    diagnostics: list[Diagnostic],
) -> None:
    span = node.source
    count = len(children)
    if spec.min_children == spec.max_children:
        if count != spec.min_children:
            diagnostics.append(
                Diagnostic(
                    span.path,
                    span.start_line,
                    span.start_col,
                    f"{node.name} requires exactly {spec.min_children} children; found {count}",
                )
            )
    elif not (spec.min_children <= count <= (spec.max_children or count)):
        diagnostics.append(
            Diagnostic(
                span.path,
                span.start_line,
                span.start_col,
                f"{node.name} requires between {spec.min_children} and {spec.max_children} children; found {count}",
            )
        )
    for child in children:
        if child.name not in spec.allowed_children:
            diagnostics.append(
                Diagnostic(
                    child.source.path,
                    child.source.start_line,
                    child.source.start_col,
                    f"component <{child.name}> is not allowed inside <{node.name}>",
                )
            )
        _validate_component(child, node.name, registry, diagnostics)


def _check_compare_labels(node: ComponentNode, diagnostics: list[Diagnostic]) -> None:
    labels = node.attrs.get("labels")
    if labels is None:
        return
    parts = str(labels).split("|")
    if len(parts) != 2 or not all(p.strip() for p in parts):
        diagnostics.append(
            Diagnostic(
                node.source.path,
                node.source.start_line,
                node.source.start_col,
                "compare attribute 'labels' must contain two labels separated by '|'",
            )
        )


def _check_browser_body(node: ComponentNode, diagnostics: list[Diagnostic]) -> None:
    raw = node.raw or ""
    non_empty = [line for line in raw.split("\n") if line.strip()]
    if len(non_empty) != 1:
        diagnostics.append(
            Diagnostic(
                node.source.path,
                node.source.start_line,
                node.source.start_col,
                f"browser requires exactly one non-empty URL line; found {len(non_empty)}",
            )
        )


def _check_group_annotation_order(
    node: ComponentNode, diagnostics: list[Diagnostic]
) -> None:
    """In a ``group``, annotation children (``note``/``result``) attach to
    the technical rows above them and may only appear as trailing
    children — a technical row after an annotation would float between
    two attached annotations."""

    seen_annotation = False
    for child in node.children or []:
        if child.name in ("note", "result"):
            seen_annotation = True
        elif seen_annotation:
            diagnostics.append(
                Diagnostic(
                    child.source.path,
                    child.source.start_line,
                    child.source.start_col,
                    f"<{child.name}> must not follow a note/result annotation "
                    f"inside <{node.name}>; annotations attach at the end of a group",
                )
            )


def _check_mark(node: ComponentNode, diagnostics: list[Diagnostic]) -> None:
    """``mark`` must be a non-empty literal occurring exactly once in the
    raw body (and, for ``terminal``, entirely inside a line's content —
    never overlapping the prompt run)."""

    span = node.source
    mark = node.attrs.get("mark")
    if mark is None:
        return
    literal = str(mark)
    raw = node.raw or ""
    if not literal:
        diagnostics.append(
            Diagnostic(
                span.path, span.start_line, span.start_col,
                f"attribute 'mark' on <{node.name}> must not be empty",
            )
        )
        return
    if "\n" in literal:
        diagnostics.append(
            Diagnostic(
                span.path, span.start_line, span.start_col,
                f"attribute 'mark' on <{node.name}> must be a single-line literal",
            )
        )
        return
    count = raw.count(literal)
    if count != 1:
        diagnostics.append(
            Diagnostic(
                span.path, span.start_line, span.start_col,
                f"attribute 'mark' on <{node.name}> is {literal!r}, which "
                f"matches {count} times in the body; exactly one match required",
            )
        )
        return
    if node.name == "terminal":
        prompt = str(node.attrs.get("prompt", "$"))
        prefix = f"{prompt} "
        for line in raw.split("\n"):
            pos = line.find(literal)
            if pos < 0:
                continue
            if prompt and line.startswith(prefix) and pos < len(prefix):
                diagnostics.append(
                    Diagnostic(
                        span.path, span.start_line, span.start_col,
                        f"attribute 'mark' on <terminal> is {literal!r}, which "
                        f"overlaps the prompt prefix; marks apply to line "
                        f"content after the prompt",
                    )
                )
            break


def _check_media_src(node: ComponentNode, diagnostics: list[Diagnostic]) -> None:
    src = str(node.attrs.get("src", ""))
    span = node.source
    if _REMOTE_SRC_RE.match(src) or src.startswith("//"):
        diagnostics.append(
            Diagnostic(
                span.path,
                span.start_line,
                span.start_col,
                f"media src '{src}' must be a local path; remote assets are never fetched",
            )
        )
        return
    base_dir = os.path.dirname(span.path)
    resolved = os.path.normpath(os.path.join(base_dir, src))
    if not os.path.isfile(resolved):
        diagnostics.append(
            Diagnostic(
                span.path,
                span.start_line,
                span.start_col,
                f"media asset not found: '{src}'",
            )
        )


def lint_diagnostics(page: PageNode, registry: dict[str, ComponentSpec]) -> list[Diagnostic]:
    return validate_page(page, registry)


def _walk_components(children: list[PageChild]) -> list[ComponentNode]:
    out: list[ComponentNode] = []
    stack: list[PageChild] = list(reversed(children))
    while stack:
        node = stack.pop()
        if isinstance(node, ComponentNode):
            out.append(node)
            stack.extend(reversed(node.children or []))
    return out


def _resolved_row_split(
    node: ComponentNode, spec: ComponentSpec
) -> tuple[str, str]:
    """(authored, resolved) split, mirroring render-time resolution."""

    authored = str(node.attrs.get("split", "auto"))
    if authored != "auto":
        return authored, authored
    rules = spec.layout_hints.get("auto_split_rules", {})
    pair = tuple(c.name for c in (node.children or []))
    resolved = rules.get(pair, spec.layout_hints.get("auto_split", "equal"))
    return authored, resolved


def validate_layout_presets(
    pages: list[PageNode],
    theme,
    registry: dict[str, ComponentSpec],
) -> list[Diagnostic]:
    """Theme-aware check: every ``row split`` value (authored or resolved
    from ``auto``) must name a preset in the theme's ``splits`` mapping.

    Runs at lint and compile time — the parse stage is theme-agnostic by
    design, so unknown preset names fail here with an actionable
    diagnostic naming the theme's defined presets.
    """

    diagnostics: list[Diagnostic] = []
    spec = registry["row"]
    defined = sorted(theme.splits)
    defined_gaps = sorted(theme.gaps)
    defined_media = sorted(theme.media_sizes)
    for page in pages:
        density = page.metadata.get("density")
        if density is not None and str(density) not in theme.gaps:
            diagnostics.append(Diagnostic(
                page.source.path, page.source.start_line, 1,
                f"front matter 'density' must name a gap preset defined by "
                f"theme '{theme.id}' ({', '.join(defined_gaps) or 'none'}); "
                f"found '{density}'",
            ))
        for node in _walk_components(page.children):
            # shared gap preset: any top-level component
            gap = node.attrs.get("gap")
            if gap is not None and str(gap) not in theme.gaps:
                diagnostics.append(Diagnostic(
                    node.source.path, node.source.start_line,
                    node.source.start_col,
                    f"attribute 'gap' on <{node.name}> must name a gap "
                    f"preset defined by theme '{theme.id}' "
                    f"({', '.join(defined_gaps) or 'none'}); "
                    f"found '{gap}'",
                ))
            if node.name == "media":
                size = node.attrs.get("size")
                if size is not None and str(size) != "auto" \
                        and str(size) not in theme.media_sizes:
                    diagnostics.append(Diagnostic(
                        node.source.path, node.source.start_line,
                        node.source.start_col,
                        f"attribute 'size' on <media> must be 'auto' or a "
                        f"media_size preset defined by theme '{theme.id}' "
                        f"({', '.join(defined_media) or 'none'}); "
                        f"found '{size}'",
                    ))
            if node.name == "table":
                tsize = node.attrs.get("size")
                if tsize is not None and str(tsize) != "auto" \
                        and str(tsize) not in theme.media_sizes:
                    diagnostics.append(Diagnostic(
                        node.source.path, node.source.start_line,
                        node.source.start_col,
                        f"attribute 'size' on <table> must be 'auto' or a "
                        f"media_size preset defined by theme '{theme.id}' "
                        f"({', '.join(defined_media) or 'none'}); "
                        f"found '{tsize}'",
                    ))
                tsplit = node.attrs.get("split")
                if tsplit is not None and str(tsplit) != "auto" \
                        and str(tsplit) not in theme.splits:
                    diagnostics.append(Diagnostic(
                        node.source.path, node.source.start_line,
                        node.source.start_col,
                        f"attribute 'split' on <table> must be 'auto' or a "
                        f"split preset defined by theme '{theme.id}' "
                        f"({', '.join(defined) or 'none'}); "
                        f"found '{tsplit}'",
                    ))
            if node.name != "row":
                continue
            authored, resolved = _resolved_row_split(node, spec)
            if resolved in theme.splits:
                continue
            if authored == "auto":
                msg = (
                    f"row resolves to split preset '{resolved}' (via auto rules), "
                    f"which theme '{theme.id}' does not define; defined presets: "
                    f"{', '.join(defined) or 'none'}"
                )
            else:
                msg = (
                    f"attribute 'split' on <row> must be 'auto' or a split "
                    f"preset defined by theme '{theme.id}' "
                    f"({', '.join(defined) or 'none'}); found '{authored}'"
                )
            diagnostics.append(
                Diagnostic(
                    node.source.path, node.source.start_line, node.source.start_col, msg
                )
            )
    return diagnostics
