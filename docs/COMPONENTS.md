# PageDoc Component Contract v1

## 1. Design rule

The component vocabulary stays intentionally small.

Markdown already owns ordinary prose structures. PageDoc components are reserved for recurring technical semantics or page composition that Markdown cannot express clearly.

Initial top-level semantic components:

- `request`
- `response`
- `code`
- `terminal`
- `browser`
- `note`
- `result`
- `group`
- `compare`
- `flow`
- `media`

Initial layout primitive:

- `row`

Internal child element:

- `step` inside `flow`

## 2. request

Represents one HTTP-style request or request-like protocol artifact.

Body mode: `raw`.

Allowed attributes:

- `title`: optional display title;
- `lang`: optional syntax hint; default `http`;
- `syntax`: `plain` (default), `auto`, or `markup` — see §12a;
- `mark`: optional literal highlight — see §12b.

Example:

```text
<request title="Project list">
GET /api/v1/projects/user/john
Cookie: session=demo
</request>
```

Renderer responsibilities:

- preserve authored line structure;
- style method, path, headers and body when recognizable;
- degrade safely to monospaced raw text when parsing is incomplete;
- never require the author to wrap the body in a fenced code block.

The renderer must not mutate the request bytes/text represented by the source.

## 3. response

Represents one HTTP-style response or response-like result.

Body mode: `raw`.

Allowed attributes:

- `title`: optional display title;
- `status`: optional short status such as `200`, `404`, or `200 OK`;
- `lang`: optional syntax hint; default `auto`;
- `syntax`: `plain` (default), `auto`, or `markup` — see §12a;
- `mark`: optional literal highlight — see §12b.

Example:

```text
<response status="200">
{"projects":["alpha","beta"]}
</response>
```

A theme may style status classes differently, but status color must never be the sole carrier of meaning.

## 4a. code

A literal technical excerpt — an HTML fragment, a configuration block, a
log line, a structured-data body — on a technical surface, when neither
`request`/`response` semantics nor plain fenced-code prose fit (the
component can sit inside `group`/`row`/`compare` and carry `title`,
`syntax`, and `mark`, none of which fenced code can express).

Body mode: `raw`.

Allowed attributes:

- `title`: optional display title;
- `lang`: optional syntax hint; default `auto`;
- `syntax`: `plain` (default), `auto`, or `markup` — see §12a;
- `mark`: optional literal highlight — see §12b.

Example:

```text
<code lang="html" syntax="markup">
<ul id="projects">
  <li>billing</li>
</ul>
</code>
```

## 4b. terminal

A command transcript: lines beginning with `prompt` followed by a space
render the prompt run as a separate span; every other line is output.

Body mode: `raw`.

Allowed attributes:

- `title`: optional display title;
- `prompt`: prompt run; default `$`; empty string disables prompting;
- `lang`: optional syntax hint; default `shell`;
- `syntax`: `plain` (default), `auto`, or `markup` — see §12a;
- `mark`: optional literal highlight — see §12b. A mark must sit entirely
  inside a line's content; it may never overlap the prompt prefix.

Example:

```text
<terminal mark="<session>">
$ curl 'https://app.example.test/x' -H 'Cookie: <session>'
{"ok":true}
</terminal>
```

## 4c. browser

Represents a URL as browser navigation/address-bar UI rather than generic code.

Body mode: `raw`.

Allowed attributes:

- `title`: optional title;
- `status`: optional visible navigation/result status.

The body must contain exactly one non-empty URL line in v1.

Example:

```text
<browser status="404">
https://app.example.test/projects
</browser>
```

Renderer behavior:

- parse scheme, userinfo, host, port, path, query and fragment when possible;
- display an HTTPS lock/secure indicator when the scheme is `https`;
- use redundant text/icon cues rather than color alone;
- show malformed/relative URLs safely as text rather than failing rendering after successful validation.

## 5. note

Represents supporting commentary, an observation, caveat, or contextual explanation.

Body mode: `markdown`.

Allowed attributes:

- `tone`: `note` (default) or `warning`;
- `title`: optional.

Example:

```text
<note>
The response format stays the same, but the selected project changes.
</note>
```

Do not create separate `warning`, `tip`, or `aside` components in v1.

## 6. result

Represents the observed conclusion/result of the surrounding example.

Body mode: `markdown`.

Allowed attributes:

- `tone`: `note` (default), `success`, `warning`, or `danger` — the
  semantic outcome of the unit above; color is never the only cue (the
  authored text states the outcome; the theme binds tone to a border);
- `title`: optional.

Example:

```text
<result tone="success">
The second request returns the same data shape with a different project.
</result>
```

A result is semantic, not merely a differently colored note. Inside a
`group` it renders as an annotation attached to the technical surface(s)
above it.

## 7. row

Layout primitive for placing related child components on one row.

Body mode: `children`.

v1 child count: exactly 2.

Allowed attributes:

- `split`: `auto` (default) or any split preset name defined by the
  document theme's `splits` mapping — names are theme-owned, so an
  unknown name fails at theme-aware validation (lint/compile), not at
  parse time;
- `align`: `start` (default), `stretch`.

Example:

```text
<row>

<request>
GET /api/projects
</request>

<note>
The request is shown beside the explanation.
</note>

</row>
```

Rules:

- `row` has no content semantics;
- children keep their own semantics;
- source does not specify pixel widths;
- themes map split presets to actual geometry;
- `auto` may use registry hints, but the resolved preset must be deterministic.

## 8. compare

Semantic two-way comparison.

Body mode: `children`.

Child count: exactly 2.

Allowed attributes:

- `labels`: two labels separated by `|`, for example `Expected|Actual`;
- `layout`: `auto` (default), `horizontal`, `vertical`.

Example:

```text
<compare labels="Expected|Actual">

<response status="200">
{"mode":"compact"}
</response>

<response status="200">
{"mode":"expanded"}
</response>

</compare>
```

Unlike `row`, `compare` tells the renderer and accessibility layer that the children are alternatives/states being compared.

## 9. flow

Represents a transformation, state progression, or causal sequence.

Body mode: `children`.

Allowed attributes:

- `layout`: `auto` (default), `horizontal`, `vertical`;
- `title`: optional.

Children: 2 to 6 `step` nodes.

Example:

```text
<flow>

<step label="Input">
`q=a+b`
</step>

<step label="Decode">
`q = "a b"`
</step>

<step label="Result">
The decoded value is displayed.
</step>

</flow>
```

`step` is not valid as a top-level page component.

Each step body uses Markdown.

The theme may switch `auto` between horizontal and vertical based on deterministic fit rules.

## 10. media

Represents local visual media with semantic metadata.

Body mode: `markdown` for optional caption.

Allowed attributes:

- `src`: required local path;
- `alt`: required;
- `fit`: `contain` (default) or `cover`;
- `title`: optional.

Example:

```text
<media src="../assets/dashboard.png" alt="Project dashboard" fit="contain">
The dashboard after switching to compact mode.
</media>
```

Rules:

- remote URLs are not fetched;
- missing local assets fail lint;
- alt text is required;
- source files do not specify pixel height.

## 10a. group

An atomic vertical cluster — "one evidence unit". Children stack with no
inter-block gap; a `note`/`result` child is an annotation attached to the
technical row(s) above it and may only appear as trailing children.

Body mode: `children`.

Child count: 2 to 12. `group` cannot contain `group`.

Example — URL, code row, and a verdict attached as one unit:

```text
<group>

<browser>
https://app.example.test/api/projects/302
</browser>

<response syntax="plain">
HTTP/1.1 200 OK
</response>

<result tone="success">
The new record contains the private value.
</result>

</group>
```

Inside a `compare` side, `group` gives each side a vertical stack — for
example a request, a separator, and a response rendered as one side of
the comparison.

`group` has no content semantics beyond attachment; each child keeps its
own semantics.

## 11. Markdown table instead of specialized domain components

Use a normal Markdown table for structured records such as accounts, roles, matrix results, parser outputs, environment comparisons, or metadata.

Example:

```markdown
| Account | Role | Access |
| --- | --- | --- |
| John | Administrator | All projects |
| Bob | Member | One project |
```

Do not create a `roles` component for this.

## 12. Generic fenced code

Use fenced code blocks for code, SQL, shell snippets, HTML, configuration, logs, or terminal output when no stronger semantic PageDoc component is needed.

Example:

````markdown
```sql
SELECT id, name FROM projects;
```
````

## 12a. `syntax` — deterministic token colouring on raw surfaces

`request`, `response`, `code`, and `terminal` accept `syntax`:

- `plain` (default): escaped text only — the same contract raw bodies
  have always had;
- `auto`: colour tokens for the authored `lang` (`html`, `javascript`,
  `json`, `sql`, `http`, `url`); unrecognized languages fall back to
  escaped text;
- `markup`: tag-aware markup colouring (tags vs attribute names vs
  attribute values vs text) — meaningful for `lang="html"` or content
  that opens with a tag.

Colouring only ever wraps authored text in `pd-tok-*` spans; it never
alters the text.

## 12b. `mark` — literal highlight without text mutation

`request`, `response`, `code`, and `terminal` accept `mark`, one exact
literal that is wrapped in `<span class="pd-mark">`:

```text
<request mark="publish" syntax="plain">
POST /api/projects/P-202/publish HTTP/1.1
</request>
```

Rules:

- the literal must occur **exactly once** in the body — zero or repeated
  matches fail validation;
- the literal must not contain a newline;
- on `terminal`, the literal may not overlap the prompt run;
- the rendered visible text equals the authored bytes, whitespace
  included — marking `publish` never produces `/publishHTTP/1.1`.

## 13. Component registry contract

Each component descriptor should define:

- name;
- body mode;
- allowed attributes;
- required attributes;
- attribute enums/validators;
- allowed parents;
- allowed child types;
- min/max child count;
- semantic CSS class;
- renderer binding;
- deterministic layout hints where applicable.

The registry is the canonical component contract. Parser, validator, renderer, and documentation must not maintain divergent copies of these rules.

## 12. section

A labeled ruleset: a `tag`/`description` heading strip above child
entries.

Body mode: `children`.

Allowed attributes:

- `tag`: required short label (for example `MINIMUM`, `SOURCE`);
- `description`: required one-line summary.

Children: 0 to 12 top-level components (`group`, `row`, `code`,
`table`, `media`, `note`, `result`, …). `section` cannot be nested
inside `section` or any container — it is a top-level page component.

Example — one two-column rule row:

```text
<section tag="STOP" description="Pause before the next step creates external impact">

<row>

<group>

<code syntax="plain">
other users / employees are off limits
</code>

<note>
Do not fire visible payloads at another person's session without permission.
</note>

</group>

<group>

<code syntax="plain">
load / cost / destructive changes
</code>

<note>
Do not create real cost or irreversible damage just to raise severity.
</note>

</group>

</row>

</section>
```

The section heading is semantic chrome (the label and its summary);
colour and geometry are theme-owned. A `group` child keeps its attached
annotation semantics.

## 13. table / trow / tcell

A genuine table whose cells hold block-level Markdown — unlike the
Markdown pipe-table (inline single-line cells), this form preserves
multi-line cell content and per-cell source spans.

Body mode: `children` for `table` and `trow`; `markdown` for `tcell`.

Structure: `table` contains 1-32 `trow` children; each `trow` contains
1-8 `tcell` children.

Allowed `trow` attributes:

- `kind`: `body` (default) or `header` — header rows emit `th` cells
  inside `thead`.

Example:

```text
<table>

<trow kind="header">

<tcell>
Stage
</tcell>

<tcell>
Route A
</tcell>

</trow>

<trow>

<tcell>
RAW RESPONSE
</tcell>

<tcell>
&lt;div id="out"&gt;escaped markup&lt;/div&gt;

second line of the same cell
</tcell>

</trow>

</table>
```

Rules:

- column widths are theme-owned; authors do not specify pixel widths;
- cell bodies are Markdown (inline code, emphasis, multiple paragraphs);
- `trow`/`tcell` are only valid inside `table`/`trow`.

## 14. Front matter: `page_marker`

Optional front-matter key `page_marker` (string) overrides the footer
display string — used by front-matter pages (for example `TOC`) or any
page whose displayed marker is not its physical page number. When
absent, `page_number` (or the page's position) is shown as before.
