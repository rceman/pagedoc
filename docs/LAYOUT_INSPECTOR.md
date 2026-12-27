# Layout Inspector & Equal-Height Composition (`L01`–`L16`)

PageDoc provides a built-in, offline, read-only post-layout quality inspector
and an automatic equal-height composition engine. Both consume authoritative
rendered geometry from the layout backend (`Page._page_box`, isolated inside
`pagedoc/backends/weasyprint.py` behind backend-neutral dataclasses in
`pagedoc/backends/base.py`).

## Declared Equal-Height Composition Groups (`equalize`)

Repeated paired components of the same type can share a common height across
one or more `<row>` / `<compare>` containers on a page by declaring a shared
group name:

```markdown
<row split="equal" align="stretch" equalize="paired-cards">
...
</row>
```

When a document declares `equalize`, `build_document()` performs:

1. **Natural measurement pass:** temporarily disables flexbox stretch on
   participating `[data-pd-equalize]` containers so every slot takes its true
   natural height, then measures the tallest border-box height `H_max` for each
   `(page, group, slot_index, slot_role)` bucket.
2. **Authoritative synchronized pass:** injects deterministic `min-height` rules
   for the participating `data-pd-node` elements and runs normal overflow/fit
   validation on the final rendered document.

Components outside the declared group (such as standalone full-width examples)
remain independent. Pages without `equalize` run zero extra passes.

## Generic Layout Checks (`L01`–`L16`)

| ID | Rule | Default Severity |
|---|---|---|
| `L01` | Multiline text left-edge consistency | `error` |
| `L02` | Horizontal padding consistency | `warning` |
| `L03` | Vertical padding consistency | `warning` |
| `L04` | Equal heights within declared component groups | `error` |
| `L05` | Internal boundary alignment across paired cards | `error` |
| `L06` | Text baseline alignment across paired cards | `warning` |
| `L07` | Inter-component spacing | `warning` |
| `L08` | Horizontal and vertical overflow | `error` |
| `L09` | Clipping and hidden content | `error` |
| `L10` | Unintentional mid-token wrapping | `error` |
| `L11` | Orphan words and excessively short final lines | `warning` |
| `L12` | Vertical centering of labels and icons | `warning` |
| `L13` | Subtitle line-count budget | `warning` |
| `L14` | Content-area utilization and whitespace balance | `warning` |
| `L15` | Font family, weight and size compliance | `error` |
| `L16` | Unintended component overlap | `error` |

Intentional code indentation, centered text, explicit `text-indent`, nested
lists, and declarative YAML exceptions (`ignore_rules_for_kinds`,
`ignore_rules_for_templates`, `ignore_roles_for_rules`) are respected. No
consumer page IDs are hardcoded in PageDoc.

## Visual Debug Overlay Mode & CLI

```bash
pagedoc audit document.yaml --rules layout-rules.yaml --json-out audit.json --debug-dir out/debug
```

Debug mode emits three separate artifacts without altering publication PDFs:

1. `<label>.clean.png` — untouched page raster from canonical PDF bytes
2. `<label>.debug.png` — colorblind-safe overlay (`Cyan` solid bounds, `Yellow`
   dashed padding/spacing, `Purple` dotted text baselines, `Orange`
   double-dashed violations with `[Lxx]` measured vs expected badges)
3. `layout-audit.json` — deterministic machine-readable audit report
