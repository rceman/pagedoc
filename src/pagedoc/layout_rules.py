"""Configurable, theme-driven rules for the PageDoc Layout Inspector.

All thresholds, severities, typography contracts, padding bands, and
declarative exceptions live here or in a consumer-supplied YAML file.
PageDoc never hardcodes consumer book page IDs or domain-specific layout
assumptions.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import yaml

from .theme.model import Theme

#: All 16 generic layout diagnostic IDs.
ALL_RULE_IDS: tuple[str, ...] = tuple(f"L{i:02d}" for i in range(1, 17))

#: Default split between deterministic errors and aesthetic warnings.
DEFAULT_SEVERITIES: dict[str, str] = {
    "L01": "error",    # Multiline text left-edge consistency
    "L02": "warning",  # Horizontal padding consistency
    "L03": "warning",  # Vertical padding consistency
    "L04": "error",    # Equal heights within declared component groups
    "L05": "error",    # Internal boundary alignment across paired cards
    "L06": "warning",  # Text baseline alignment across paired cards
    "L07": "warning",  # Inter-component spacing
    "L08": "error",    # Horizontal and vertical overflow
    "L09": "error",    # Clipping and hidden content
    "L10": "error",    # Unintentional mid-token wrapping
    "L11": "warning",  # Orphan words and excessively short final lines
    "L12": "warning",  # Vertical centering of labels and icons
    "L13": "warning",  # Subtitle line-count budget
    "L14": "warning",  # Content-area utilization and whitespace balance
    "L15": "error",    # Font family, weight and size compliance
    "L16": "error",    # Unintended component overlap
}

RULE_TITLES: dict[str, str] = {
    "L01": "Multiline text left-edge consistency",
    "L02": "Horizontal padding consistency",
    "L03": "Vertical padding consistency",
    "L04": "Equal heights within declared component groups",
    "L05": "Internal boundary alignment across paired cards",
    "L06": "Text baseline alignment",
    "L07": "Inter-component spacing",
    "L08": "Horizontal and vertical overflow",
    "L09": "Clipping and hidden content",
    "L10": "Unintentional mid-token wrapping",
    "L11": "Orphan words and excessively short final lines",
    "L12": "Vertical centering of labels and icons",
    "L13": "Subtitle line-count budget",
    "L14": "Content-area utilization and whitespace balance",
    "L15": "Font family, weight and size compliance",
    "L16": "Unintended component overlap",
}


@dataclass(frozen=True)
class LayoutRulesConfig:
    """Generic configuration for ``inspect_layout()``."""

    # Measurement tolerances in CSS px
    edge_tolerance_px: float = 1.5
    padding_tolerance_px: float = 2.0
    height_tolerance_px: float = 1.5
    seam_tolerance_px: float = 1.5
    baseline_tolerance_px: float = 2.0
    gap_tolerance_px: float = 2.0
    overflow_tolerance_px: float = 0.5
    clip_tolerance_px: float = 1.5
    center_tolerance_px: float = 6.0
    overlap_tolerance_px: float = 1.5

    # Minimum expected horizontal / vertical padding per component role (px)
    min_padding_x_by_role: dict[str, float] = field(
        default_factory=lambda: {
            "paragraph": 12.0,
            "note": 12.0,
            "result": 12.0,
            "codeblock": 12.0,
            "request": 12.0,
            "response": 12.0,
            "terminal": 12.0,
            "tcell": 8.0,
        }
    )
    min_padding_y_by_role: dict[str, float] = field(
        default_factory=lambda: {
            "paragraph": 10.0,
            "note": 10.0,
            "result": 8.0,
            "codeblock": 10.0,
            "request": 10.0,
            "response": 10.0,
            "terminal": 10.0,
            "tcell": 6.0,
        }
    )

    # Allowed inter-component vertical gaps (None -> derive from theme.spacing + theme.gaps)
    allowed_vertical_gaps_px: tuple[float, ...] | None = None
    expected_column_gutter_px: float | None = None

    # Subtitle line-count budget (L13)
    subtitle_max_lines: int = 1

    # Orphan detection (L11)
    orphan_min_lines: int = 2
    orphan_max_words: int = 1
    orphan_min_width_ratio: float = 0.16

    # Content-area utilization (L14)
    min_utilization_ratio: float = 0.60
    max_utilization_ratio: float = 1.00
    max_bottom_void_px: float | None = None
    utilization_exclude_kinds: tuple[str, ...] = ("cover", "front-matter")

    # Typography compliance (L15)
    forbid_synthetic_weights: bool = True
    allowed_font_families: tuple[str, ...] = ()
    allowed_font_sizes_px: tuple[float, ...] = ()
    registered_weights_by_family: dict[str, tuple[int, ...]] = field(default_factory=dict)
    expected_role_weights: dict[str, int] = field(default_factory=dict)
    expected_role_sizes_px: dict[str, float] = field(default_factory=dict)

    # Severities (error | warning | off)
    severities: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_SEVERITIES))

    # Declarative exceptions (never hardcoded page IDs inside PageDoc)
    ignore_rules_for_kinds: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "cover": ALL_RULE_IDS,
            "front-matter": ("L14",),
        }
    )
    ignore_rules_for_templates: dict[str, tuple[str, ...]] = field(default_factory=dict)
    ignore_roles_for_rules: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def severity_for(self, rule_id: str) -> str:
        return self.severities.get(rule_id, DEFAULT_SEVERITIES.get(rule_id, "warning"))

    def is_rule_suppressed(
        self, rule_id: str, *, kind: str, template: str | None, role: str | None = None
    ) -> bool:
        if self.severity_for(rule_id) == "off":
            return True
        if rule_id in self.ignore_rules_for_kinds.get(kind, ()):
            return True
        if template and rule_id in self.ignore_rules_for_templates.get(template, ()):
            return True
        if role and role in self.ignore_roles_for_rules.get(rule_id, ()):
            return True
        return False


def _infer_font_weight_from_source(source: str | None) -> int:
    if not source:
        return 400
    name = os.path.basename(source).lower()
    if "thin" in name:
        return 100
    if "extralight" in name or "ultralight" in name:
        return 200
    if "light" in name:
        return 300
    if "medium" in name:
        return 500
    if "semibold" in name or "demibold" in name:
        return 600
    if "extrabold" in name or "ultrabold" in name:
        return 800
    if "black" in name or "heavy" in name:
        return 900
    if "bold" in name:
        return 700
    return 400


def default_layout_rules(theme: Theme | None = None) -> LayoutRulesConfig:
    """Build generic default rules derived from the loaded Theme."""
    if theme is None:
        return LayoutRulesConfig()
    gaps = {0.0, float(theme.spacing_token("block", 25.0))}
    for v in theme.gaps.values():
        gaps.add(float(v))
    gutter = float(theme.spacing_token("row-gap", theme.spacing_token("block", 25.0)))

    families: list[str] = []
    weights_by_family: dict[str, tuple[int, ...]] = {}
    for role, fspec in sorted(theme.fonts.items()):
        pd_name = f"pd-{role}"
        families.append(pd_name)
        inferred = _infer_font_weight_from_source(fspec.source)
        # @font-face registers the file as weight 400 unless font-weight is set;
        # the face renders its true weight at CSS 400 and synthesizing 700 is faux.
        weights_by_family[pd_name] = (400,) if inferred in (400, 500, 300) else (400, inferred)

    return LayoutRulesConfig(
        allowed_vertical_gaps_px=tuple(sorted(gaps)),
        expected_column_gutter_px=gutter,
        allowed_font_families=tuple(families),
        registered_weights_by_family=weights_by_family,
    )


def _merge_tuple_map(raw: Any, base: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    out = dict(base)
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, (list, tuple)):
                out[str(k)] = tuple(str(x) for x in v)
    return out


def load_layout_rules(
    path: str | os.PathLike[str], theme: Theme | None = None
) -> LayoutRulesConfig:
    """Load consumer layout rules from a YAML file merged onto theme defaults."""
    base = default_layout_rules(theme)
    with open(os.fspath(path), "r", encoding="utf-8") as f:
        data = yaml.safe_load(f.read()) or {}
    if not isinstance(data, dict):
        raise ValueError(f"layout rules YAML must be a mapping: {path}")

    tol = data.get("tolerances") or {}
    pad_x = dict(base.min_padding_x_by_role)
    for k, v in (data.get("min_padding_x_by_role") or {}).items():
        pad_x[str(k)] = float(v)
    pad_y = dict(base.min_padding_y_by_role)
    for k, v in (data.get("min_padding_y_by_role") or {}).items():
        pad_y[str(k)] = float(v)

    sev = dict(base.severities)
    for k, v in (data.get("severities") or {}).items():
        sv = "off" if v is False else str(v).strip().lower()
        if str(k) in DEFAULT_SEVERITIES and sv in ("error", "warning", "off"):
            sev[str(k)] = sv

    gaps_raw = data.get("allowed_vertical_gaps_px")
    allowed_gaps = (
        tuple(float(x) for x in gaps_raw)
        if isinstance(gaps_raw, list)
        else base.allowed_vertical_gaps_px
    )
    gutter_raw = data.get("expected_column_gutter_px")
    gutter = float(gutter_raw) if gutter_raw is not None else base.expected_column_gutter_px

    typo = data.get("typography") or {}
    allowed_families = (
        tuple(str(x) for x in typo["allowed_font_families"])
        if isinstance(typo.get("allowed_font_families"), list)
        else base.allowed_font_families
    )
    allowed_sizes = (
        tuple(float(x) for x in typo["allowed_font_sizes_px"])
        if isinstance(typo.get("allowed_font_sizes_px"), list)
        else base.allowed_font_sizes_px
    )
    reg_weights = dict(base.registered_weights_by_family)
    for k, v in (typo.get("registered_weights_by_family") or {}).items():
        if isinstance(v, list):
            reg_weights[str(k)] = tuple(int(x) for x in v)
    exp_weights = {str(k): int(v) for k, v in (typo.get("expected_role_weights") or {}).items()}
    exp_sizes = {str(k): float(v) for k, v in (typo.get("expected_role_sizes_px") or {}).items()}

    orphan = data.get("orphan") or {}
    util = data.get("utilization") or {}
    exc = data.get("exceptions") or {}

    return LayoutRulesConfig(
        edge_tolerance_px=float(tol.get("edge_px", base.edge_tolerance_px)),
        padding_tolerance_px=float(tol.get("padding_px", base.padding_tolerance_px)),
        height_tolerance_px=float(tol.get("height_px", base.height_tolerance_px)),
        seam_tolerance_px=float(tol.get("seam_px", base.seam_tolerance_px)),
        baseline_tolerance_px=float(tol.get("baseline_px", base.baseline_tolerance_px)),
        gap_tolerance_px=float(tol.get("gap_px", base.gap_tolerance_px)),
        overflow_tolerance_px=float(tol.get("overflow_px", base.overflow_tolerance_px)),
        clip_tolerance_px=float(tol.get("clip_px", base.clip_tolerance_px)),
        center_tolerance_px=float(tol.get("center_px", base.center_tolerance_px)),
        overlap_tolerance_px=float(tol.get("overlap_px", base.overlap_tolerance_px)),
        min_padding_x_by_role=pad_x,
        min_padding_y_by_role=pad_y,
        allowed_vertical_gaps_px=allowed_gaps,
        expected_column_gutter_px=gutter,
        subtitle_max_lines=int(data.get("subtitle_max_lines", base.subtitle_max_lines)),
        orphan_min_lines=int(orphan.get("min_lines", base.orphan_min_lines)),
        orphan_max_words=int(orphan.get("max_words", base.orphan_max_words)),
        orphan_min_width_ratio=float(
            orphan.get("min_width_ratio", base.orphan_min_width_ratio)
        ),
        min_utilization_ratio=float(
            util.get("min_ratio", base.min_utilization_ratio)
        ),
        max_utilization_ratio=float(
            util.get("max_ratio", base.max_utilization_ratio)
        ),
        max_bottom_void_px=(
            float(util["max_bottom_void_px"])
            if util.get("max_bottom_void_px") is not None
            else base.max_bottom_void_px
        ),
        utilization_exclude_kinds=tuple(
            str(x) for x in util.get("exclude_kinds", base.utilization_exclude_kinds)
        ),
        forbid_synthetic_weights=bool(
            typo.get("forbid_synthetic_weights", base.forbid_synthetic_weights)
        ),
        allowed_font_families=allowed_families,
        allowed_font_sizes_px=allowed_sizes,
        registered_weights_by_family=reg_weights,
        expected_role_weights=exp_weights,
        expected_role_sizes_px=exp_sizes,
        severities=sev,
        ignore_rules_for_kinds=_merge_tuple_map(
            exc.get("ignore_rules_for_kinds"), base.ignore_rules_for_kinds
        ),
        ignore_rules_for_templates=_merge_tuple_map(
            exc.get("ignore_rules_for_templates"), base.ignore_rules_for_templates
        ),
        ignore_roles_for_rules=_merge_tuple_map(
            exc.get("ignore_roles_for_rules"), base.ignore_roles_for_rules
        ),
    )
