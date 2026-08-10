"""Self-contained HTML report for a finished study.

Plain HTML + inline CSS, image paths relative to the run directory: zip the run
folder and the report opens anywhere, no server and no dependencies.
"""

from __future__ import annotations

import html
import os
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from .backends.base import CaseResult
from .units import UNIT_SYSTEM

if TYPE_CHECKING:  # pragma: no cover
    from .runner import RunSummary

REPORT_NAME = "report.html"
ARTIFACT_LABELS = {
    # FEA
    "von_mises": "von Mises 应力云图",
    "displacement": "位移云图",
    "mesh": "网格",
    # CFD
    "velocity": "速度云图与流线",
    "pressure": "静压云图",
    "residuals": "残差曲线",
    "centrelines": "中心线速度剖面",
}

_CSS = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0; padding: 2rem 1.5rem 4rem; font: 15px/1.6 -apple-system, "Segoe UI",
       "Helvetica Neue", "PingFang SC", "Microsoft YaHei", sans-serif; color: #1c2430;
       background: #f6f7f9; }
main { max-width: 1180px; margin: 0 auto; }
h1 { font-size: 1.7rem; margin: 0 0 .3rem; }
h2 { font-size: 1.15rem; margin: 2.2rem 0 .8rem; padding-bottom: .4rem;
     border-bottom: 2px solid #d8dee6; }
h3 { font-size: 1rem; margin: 0 0 .6rem; }
.sub { color: #5b6875; margin: 0 0 1.4rem; font-size: .9rem; }
.cards { display: flex; flex-wrap: wrap; gap: .8rem; margin-bottom: 1rem; }
.stat { background: #fff; border: 1px solid #e2e6ec; border-radius: 10px;
        padding: .7rem 1.1rem; min-width: 140px; }
.stat b { display: block; font-size: 1.35rem; font-weight: 600; }
.stat span { color: #5b6875; font-size: .8rem; }
.table-wrap { overflow-x: auto; background: #fff; border: 1px solid #e2e6ec; border-radius: 10px; }
table { border-collapse: collapse; width: 100%; font-size: .86rem; }
th, td { padding: .5rem .7rem; text-align: right; white-space: nowrap;
         border-bottom: 1px solid #eef1f5; }
th { background: #eef1f5; font-weight: 600; text-align: right; position: sticky; top: 0; }
td:first-child, th:first-child { text-align: left; }
tr:last-child td { border-bottom: none; }
.case { background: #fff; border: 1px solid #e2e6ec; border-radius: 10px;
        padding: 1rem 1.2rem; margin-bottom: 1rem; }
.figs { display: flex; flex-wrap: wrap; gap: 1rem; align-items: flex-start; }
.metrics { flex: 1 1 340px; max-width: 460px; }
.metrics td:first-child { color: #5b6875; }
figure { margin: 0; flex: 1 1 320px; }
figure img { width: 100%; border: 1px solid #e2e6ec; border-radius: 8px; background: #fff; }
figcaption { color: #5b6875; font-size: .8rem; margin-top: .3rem; }
.kv { color: #384453; font-size: .86rem; margin: 0 0 .7rem; }
.kv code { background: #eef1f5; border-radius: 4px; padding: .1rem .35rem; }
.case pre { white-space: pre-wrap; font-size: .82rem; margin: 0 0 .7rem; }
.failed { border-left: 4px solid #d9534f; }
.failed pre { color: #a2312d; }
footer { margin-top: 2.5rem; color: #7a8593; font-size: .8rem; }
@media (prefers-color-scheme: dark) {
  body { background: #14181d; color: #e5e9ee; }
  .stat, .case, .table-wrap { background: #1c2229; border-color: #2c343d; }
  th { background: #232b34; }
  th, td { border-color: #262e37; }
  .sub, .stat span, figcaption { color: #97a3b0; }
  .kv { color: #c3ccd6; } .kv code { background: #232b34; }
}
"""


def write_report(summary: "RunSummary", path: str | Path | None = None) -> Path:
    """Render ``report.html`` into the run directory (or ``path``)."""
    path = Path(path) if path else summary.run_dir / REPORT_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_render(summary, path.parent), encoding="utf-8")
    return path


def _render(summary: "RunSummary", base: Path) -> str:
    frame = summary.dataframe()
    sections = [
        _header(summary),
        _stats(summary),
        _section("汇总表 / Summary", _table(frame)),
        _charts(summary, base),
        _section("工况明细 / Cases", _cases(summary, base)),
        _failures(summary, base),
    ]
    body = "\n".join(section for section in sections if section)
    return (
        "<!doctype html>\n<html lang=\"zh\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>auto-fae · {html.escape(summary.study_name)}</title>\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n<main>\n{body}\n"
        f"<footer>auto-fae · 单位制 {UNIT_SYSTEM} · "
        f"{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}</footer>\n"
        "</main>\n</body>\n</html>\n"
    )


def _header(summary: "RunSummary") -> str:
    return (
        f"<h1>{html.escape(summary.study_name)}</h1>"
        f"<p class=\"sub\">求解器 <code>{html.escape(summary.backend)}</code> · "
        f"结果目录 <code>{html.escape(str(summary.run_dir))}</code></p>"
    )


def _stats(summary: "RunSummary") -> str:
    total = len(summary.results)
    stats = [
        ("工况数", str(total)),
        ("成功", str(total - summary.n_failed)),
        ("失败", str(summary.n_failed)),
        ("总耗时", f"{summary.elapsed_s:.1f} s"),
    ]
    frame = summary.dataframe()
    if "max_von_mises_mpa" in frame and not frame["max_von_mises_mpa"].dropna().empty:
        stats.append(("最大应力", f"{frame['max_von_mises_mpa'].max():.1f} MPa"))
    if "safety_factor" in frame and not frame["safety_factor"].dropna().empty:
        stats.append(("最小安全系数", f"{frame['safety_factor'].min():.2f}"))
    cards = "".join(f"<div class=\"stat\"><b>{value}</b><span>{name}</span></div>"
                    for name, value in stats)
    return f"<div class=\"cards\">{cards}</div>"


def _section(title: str, content: str) -> str:
    return f"<h2>{html.escape(title)}</h2>{content}" if content else ""


def _table(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "<p>没有结果。</p>"
    formatted = frame.copy()
    for column in formatted.columns:
        if pd.api.types.is_float_dtype(formatted[column]):
            formatted[column] = formatted[column].map(lambda v: "" if pd.isna(v) else f"{v:.4g}")
    html_table = formatted.to_html(index=False, border=0, escape=True, na_rep="")
    return f"<div class=\"table-wrap\">{html_table}</div>"


def _charts(summary: "RunSummary", base: Path) -> str:
    if not summary.charts:
        return ""
    figures = "".join(
        f"<figure><img src=\"{html.escape(_relative(path, base))}\" alt=\"{html.escape(key)}\">"
        f"<figcaption>{html.escape(key.replace('__vs__', ' vs '))}</figcaption></figure>"
        for key, path in sorted(summary.charts.items())
    )
    return _section("参数扫描曲线 / Sweep charts", f"<div class=\"figs\">{figures}</div>")


def _cases(summary: "RunSummary", base: Path) -> str:
    return "".join(_case_card(result, base) for result in summary.results.succeeded)


def _case_card(result: CaseResult, base: Path, css_class: str = "case") -> str:
    parameters = " · ".join(
        f"<code>{html.escape(str(key))} = {html.escape(str(value))}</code>"
        for key, value in result.parameters.items()
    )
    metrics = "".join(
        f"<tr><td>{html.escape(key)}</td><td>{_format(value)}</td></tr>"
        for key, value in result.metrics.items()
    )
    figures = "".join(
        f"<figure><img src=\"{html.escape(_relative(path, base))}\" "
        f"alt=\"{html.escape(key)}\">"
        f"<figcaption>{html.escape(ARTIFACT_LABELS.get(key, key))}</figcaption></figure>"
        for key, path in result.artifacts.items()
        if str(path).lower().endswith(".png")
    )
    return (
        f"<div class=\"{css_class}\"><h3>{html.escape(result.name)}</h3>"
        + (f"<p class=\"kv\">{parameters}</p>" if parameters else "")
        + (f"<pre>{html.escape(result.message)}</pre>" if result.message else "")
        + f"<div class=\"figs\"><div class=\"table-wrap metrics\">"
          f"<table>{metrics}</table></div>{figures}</div></div>"
    )


def _failures(summary: "RunSummary", base: Path) -> str:
    """Failed cases keep whatever metrics and figures they managed to produce.

    A diverged CFD run is far easier to diagnose from its residual plot than
    from an error string alone.
    """
    failed = summary.results.failed
    if not failed:
        return ""
    cards = "".join(_case_card(result, base, "case failed") for result in failed)
    return _section("失败工况 / Failures", cards)


def _format(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.5g}"
    return html.escape(str(value))


def _relative(path: str | Path, base: Path) -> str:
    try:
        return os.path.relpath(str(path), str(base)).replace(os.sep, "/")
    except ValueError:  # different drive on Windows
        return str(path)
