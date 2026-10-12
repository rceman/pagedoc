"""Literal technical-line rendering: token colouring and literal marks.

Raw component bodies are rendered per line. Two optional, orthogonal
features apply:

- ``syntax`` selects deterministic token colouring for a handful of
  small grammars (``auto`` = language-palette colouring, ``markup`` =
  tag-aware markup colouring, ``plain`` = escaped text, no spans).
- ``mark`` highlights one exact authored literal. The literal text is
  wrapped in ``<span class="pd-mark">`` and nothing else changes, so the
  rendered visible text is always byte-equal to the authored line —
  including whitespace (the ``/publish HTTP/1.1`` invariant).

Everything here is pure string handling: authored text is escaped before
it ever becomes HTML, and unrecognised languages/malformed input fall
back to plain escaped text instead of raising.
"""

from __future__ import annotations

import html
import re

_TOKEN_RE = re.compile(
    r'(</?[A-Za-z0-9]+|[A-Za-z_:][-A-Za-z0-9_:]*(?==)|=|"(?:\\.|[^"])*"|>'
    r'|[^<>=\s]+|\s+)'
)
_HTML_MARKUP_RE = re.compile(r'^\s*</?[A-Za-z][^>]*>')
_GENERIC_CODE_RE = re.compile(
    r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|--.*$|#.*$|//.*$|/\*.*?\*/|'
    r'\b\d+(?:\.\d+)?\b|\b[A-Za-z_$][A-Za-z0-9_$.-]*\b|\s+|.)',
    re.MULTILINE,
)

_JS_KEYWORDS = {
    'const', 'let', 'var', 'function', 'return', 'if', 'else', 'new',
    'true', 'false', 'null', 'undefined', 'throw', 'try', 'catch',
    'await', 'async', 'class', 'this',
}
_SQL_KEYWORDS = {
    'select', 'from', 'where', 'and', 'or', 'not', 'null', 'is', 'like',
    'in', 'as', 'order', 'by', 'group', 'having', 'limit', 'offset',
    'union', 'all', 'insert', 'into', 'values', 'update', 'set', 'delete',
    'join', 'on', 'distinct', 'case', 'when', 'then', 'else', 'end',
    'true', 'false',
}
_HTTP_METHODS = {
    'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD', 'TRACE',
    'CONNECT',
}
_GENERIC_LANGS = frozenset({'javascript', 'json', 'sql'})


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _span(cls: str, text: str) -> str:
    return f'<span class="pd-tok-{cls}">{_esc(text)}</span>'


def _tokens_html(source: str) -> str:
    out: list[str] = []
    for token in _TOKEN_RE.findall(source):
        if token.startswith('<') or token == '>':
            cls = 'tag'
        elif token == '=':
            cls = 'op'
        elif token.startswith('"') and token.endswith('"'):
            cls = 'value'
        elif re.fullmatch(r'[A-Za-z_:][-A-Za-z0-9_:]*', token):
            cls = 'attr'
        else:
            cls = 'text'
        out.append(_span(cls, token))
    return ''.join(out)


def _tokens_html_markup(source: str) -> str:
    """Tag-aware markup colouring: token class depends on whether the
    token appears inside a tag."""
    out: list[str] = []
    in_tag = False
    for token in _TOKEN_RE.findall(source):
        if token.startswith('<'):
            cls = 'tag'
            in_tag = True
        elif token == '>':
            cls = 'tag'
            in_tag = False
        elif token == '=':
            cls = 'op'
        elif in_tag and token.startswith('"') and token.endswith('"'):
            cls = 'value'
        elif in_tag and re.fullmatch(r'[A-Za-z_:][-A-Za-z0-9_:]*', token):
            cls = 'attr'
        else:
            cls = 'text'
        out.append(_span(cls, token))
    return ''.join(out)


def _tokens_generic(source: str, language: str) -> str:
    out: list[str] = []
    keywords = _JS_KEYWORDS if language == 'javascript' else _SQL_KEYWORDS if language == 'sql' else set()
    for token in _GENERIC_CODE_RE.findall(source):
        lower = token.lower()
        if token.isspace():
            cls = 'text'
        elif token.startswith(('--', '#', '//', '/*')):
            cls = 'comment'
        elif (
            token.startswith('"') and token.endswith('"')
        ) or (token.startswith("'") and token.endswith("'")):
            cls = 'value'
        elif re.fullmatch(r'\d+(?:\.\d+)?', token):
            cls = 'number'
        elif lower in keywords:
            cls = 'keyword'
        elif language == 'json' and token in {'true', 'false', 'null'}:
            cls = 'keyword'
        elif token in {
            '=', '==', '===', '!=', '!==', '=>', '+', '-', '*', '/',
            '<', '>', '<=', '>=', ':', ',', ';',
        }:
            cls = 'op'
        else:
            cls = 'text'
        out.append(_span(cls, token))
    return ''.join(out)


def _tokens_http(source: str) -> str:
    stripped = source.strip()
    if not stripped:
        return _esc(source)
    first = stripped.split(' ', 1)[0]
    if first in _HTTP_METHODS:
        rest = stripped[len(first):]
        return _span('keyword', first) + _span('text', rest)
    if stripped.startswith('HTTP/'):
        parts = stripped.split(' ', 2)
        rendered = [_span('keyword', parts[0])]
        if len(parts) > 1:
            rendered.append(_span('number', ' ' + parts[1]))
        if len(parts) > 2:
            rendered.append(_span('text', ' ' + parts[2]))
        return ''.join(rendered)
    if ':' in source and not source.lstrip().startswith(('http://', 'https://')):
        name, value = source.split(':', 1)
        if re.fullmatch(r'[A-Za-z0-9-]+', name.strip()):
            return _span('header', name) + _span('op', ':') + _span('value', value)
    return _esc(source)


def _tokens_url(source: str) -> str:
    match = re.match(
        r'^(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*://)(?P<authority>[^/?#]*)'
        r'(?P<path>[^?#]*)(?P<query>\?[^#]*)?(?P<fragment>#.*)?$',
        source,
    )
    if not match:
        return _esc(source)
    authority = match.group('authority')
    if '@' in authority:
        userinfo, host = authority.rsplit('@', 1)
        authority_html = (
            _span('userinfo', userinfo) + _span('op', '@') + _span('host', host)
        )
    else:
        authority_html = _span('host', authority)
    return ''.join([
        _span('scheme', match.group('scheme')),
        authority_html,
        _span('text', match.group('path') or ''),
        _span('query', match.group('query') or ''),
        _span('fragment', match.group('fragment') or ''),
    ])


def tokenize(text: str, language: str, syntax: str) -> str:
    """Deterministic token colouring for one *core* text fragment.

    ``plain`` (or any unknown language) emits escaped text only; the
    function never raises and never alters the text content.
    """

    if syntax == 'plain':
        return _esc(text)
    if language == 'html' or (
        language == 'auto' and _HTML_MARKUP_RE.search(text)
    ):
        if syntax == 'markup':
            return _tokens_html_markup(text)
        return _tokens_html(text)
    if language in _GENERIC_LANGS:
        return _tokens_generic(text, language)
    if language == 'http':
        return _tokens_http(text)
    if language == 'url':
        return _tokens_url(text)
    return _esc(text)


def _render_fragment(fragment: str, language: str, syntax: str) -> str:
    """Tokenize a fragment without touching its surrounding whitespace."""

    core = fragment.strip()
    if not core:
        return _esc(fragment)
    lead = fragment[: len(fragment) - len(fragment.lstrip())]
    trail = fragment[len(fragment.rstrip()):]
    return _esc(lead) + tokenize(core, language, syntax) + _esc(trail)


def render_technical_line(
    text: str,
    language: str,
    syntax: str,
    mark: str | None = None,
) -> str:
    """Render one authored line, optionally wrapping ``mark``.

    The mark literal may span token boundaries; fragments around it are
    tokenized independently and all whitespace is preserved verbatim.
    Validation guarantees ``mark`` occurs exactly once in the body.
    """

    if mark and mark in text:
        start = text.index(mark)
        end = start + len(mark)
        return (
            _render_fragment(text[:start], language, syntax)
            + f'<span class="pd-mark">{_esc(mark)}</span>'
            + _render_fragment(text[end:], language, syntax)
        )
    return _render_fragment(text, language, syntax)


def render_raw_body(
    raw: str,
    language: str,
    syntax: str,
    mark: str | None = None,
) -> str:
    """Render a component's raw body: per line, deterministic, escaped."""

    return '\n'.join(
        render_technical_line(line, language, syntax, mark)
        for line in raw.split('\n')
    )
