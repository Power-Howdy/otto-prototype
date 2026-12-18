"""Charts from approved metrics only (PRD §8, FR-25).

The model never supplies numbers. It names a case study, a metric and a chart type; the server
builds the series from the policy-filtered view, so tier rules and blinded labels already apply.
A model-written headline is kept only if every number in it is present in the source data.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from .access.policy import CaseStudyView, MetricView


class ChartPoint(BaseModel):
    label: str
    value: float


class ChartSpec(BaseModel):
    type: Literal["bar", "line", "stat"]
    headline: str
    metric_label: str
    unit: str
    points: list[ChartPoint]
    source: str
    case_study_id: str | None
    metric_id: str | None
    illustrative: bool = False


class ChartError(Exception):
    pass


def _fmt(v: float, unit: str) -> str:
    n = f"{v:g}"
    if unit.startswith("$"):
        return f"${n}{unit[1:]}"
    return f"{n}{unit}"


def _allowed_numbers(m: MetricView) -> set[float]:
    vals = {m.value, abs(m.value)}
    if m.baseline is not None:
        vals |= {m.baseline, round(m.value - m.baseline, 1), abs(round(m.value - m.baseline, 1))}
    for _, v in m.series or []:
        vals.add(v)
    return {round(v, 2) for v in vals}


def headline_ok(headline: str, m: MetricView) -> bool:
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", headline.replace(",", ""))]
    allowed = _allowed_numbers(m)
    return all(round(n, 2) in allowed or round(abs(n), 2) in allowed for n in nums)


def build_chart(view: CaseStudyView, metric_id: str, chart_type: str, headline: str | None) -> ChartSpec:
    m = next((x for x in view.metrics if x.id == metric_id), None)
    if m is None:
        raise ChartError("That metric isn't available to chart.")
    if chart_type == "line" and m.series:
        points = [ChartPoint(label=l, value=v) for l, v in m.series]
        kind = "line"
    elif chart_type in ("bar", "line") and m.baseline is not None:
        points = [ChartPoint(label="Before", value=m.baseline), ChartPoint(label="After", value=m.value)]
        kind = "bar"
    else:
        points = [ChartPoint(label=m.label, value=m.value)]
        kind = "stat"
    default = (f"{m.label}: {_fmt(m.baseline, m.unit)} to {_fmt(m.value, m.unit)}" if m.baseline is not None
               else f"{m.label}: {_fmt(m.value, m.unit)}")
    hl = headline.strip() if headline and headline.strip() and headline_ok(headline, m) else default
    return ChartSpec(type=kind, headline=hl, metric_label=m.label, unit=m.unit, points=points,
                     source=f"Source: {view.title} ({m.period})" if m.period else f"Source: {view.title}",
                     case_study_id=view.id, metric_id=m.id)


def pricing_chart() -> ChartSpec:
    """The approved $100k illustrative range from the pricing KB entry (PRD §10)."""
    return ChartSpec(
        type="bar", headline="Illustrative: a $100k project with 50% at risk", metric_label="Final cost",
        unit="$k", points=[ChartPoint(label="Objectives missed", value=50), ChartPoint(label="Estimate", value=100),
                           ChartPoint(label="Objectives beaten", value=150)],
        source="Illustrative example only, not a quote", case_study_id=None, metric_id=None, illustrative=True)


def verify_chart(spec: ChartSpec, view: CaseStudyView) -> bool:
    """Independent re-check used by evals: every plotted value equals the source metric."""
    if spec.illustrative:
        return [p.value for p in spec.points] == [50, 100, 150]
    m = next((x for x in view.metrics if x.id == spec.metric_id), None)
    if m is None:
        return False
    allowed = _allowed_numbers(m)
    return all(round(p.value, 2) in allowed for p in spec.points) and headline_ok(spec.headline, m)
