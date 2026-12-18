#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into mode-confirmed deliverables.

Enforces the exact V3 mode-specific deliverable matrix for `supply-skill`:
  - `standard`:      HTML看板 + Word专报 (.docx) + Excel台账 (.xlsx) + data.json (NO .md / .pdf)
  - `compare`:       HTML看板 + Word专报 (.docx) + data.json (NO .xlsx / .md / .pdf)
  - `export_buyers`: HTML看板 + Word专报 (.docx) + data.json (NO .xlsx / .md / .pdf)

Retires `.md` IM briefs and standalone `.pdf` exports across all 3 modes (`--pdf` is accepted
as a harmless compatibility no-op CLI flag), purges all stale retired files in `output_dir`,
applies institutional reading-flow (`数据洞察` + bottom directly expanded appendix), and
executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Set

from common import REPORT_TYPE, json_dumps, print_json
from deliver_supply_cockpit import render_supply_cockpit_html
from deliver_supply_scenarios import (
    build_supply_docx,
    render_compare_cockpit_html,
    render_export_buyers_cockpit_html,
)
from deliver_supply_workbook import build_supply_workbook
from supply_scenarios import get_scenario_meta, resolve_scenario_mode
from v2_visual_kit import (
    enhance_flagship_html,
    sanitize_scope_copy,
)
from verify_gate import verify_directory


DELIVERABLE_MATRIX: Dict[str, Dict[str, bool]] = {
    "standard": {"emit_html": True, "emit_docx": True, "emit_xlsx": True, "emit_md": False, "emit_pdf": False},
    "compare": {"emit_html": True, "emit_docx": True, "emit_xlsx": False, "emit_md": False, "emit_pdf": False},
    "export_buyers": {"emit_html": True, "emit_docx": True, "emit_xlsx": False, "emit_md": False, "emit_pdf": False},
}


def get_deliverable_spec(mode: str) -> Dict[str, bool]:
    key = str(mode or "standard").strip().lower()
    return dict(DELIVERABLE_MATRIX.get(key, DELIVERABLE_MATRIX["standard"]))


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s,，]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "产业链下游")[:40]


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights, Mapping) and isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        cards = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
        out["executive_highlights"] = cards
        core = out.get("core_analysis") or {}
        for k in ("export_buyers", "material_compare"):
            if isinstance(core.get(k), dict):
                core[k]["executive_highlights"] = cards
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


_REPORT_COPY = (
    ('。高验厂密度赛道可直接依托平台验厂筛选大厂，低验厂赛道建议通过主营产品与注册资本二次筛优。', '。有验厂记录的企业可先查验厂日期和适用产品。其他企业可通过产品资料和现场核查确认生产能力。'),
    ('当前采集样本中两类材料下游客群高度分立，建议分赛道拓客并在重合行业联合切入', '两份名单的客户构成有差异。可分别联系客户，并核实共同应用行业是否需要两类材料'),
    ('多材料下游生态全景指标对照与四维可视化', '不同材料的下游行业与客户分布'),
    ('重合行业可作为复合方案联合切入抓手', '可先核实这些行业是否有同时采购两类材料的需求'),
    ('多材料下游生态全景指标对照与图表', '不同材料的下游行业与客户分布'),
    ('优先锁定真实终端', '优先核实终端'),
    ('联合切入抓手', '合作方向'),
    ('实务推进上应', '建议'),
    ('买家触达顺序', '买家联系顺序'),
    ('下游买家触达', '联系下游买家'),
    ('合作切入抓手', '合作建议'),
    ('分赛道拓客', '按行业联系客户'),
    ('优势印证', '比较结果'),
    ('优先触达', '优先联系'),
    ('触达效率', '联系效率'),
    ('触达渠道', '联系方式'),
    ('销售打法', '销售安排'),
    ('触达建议', '联系建议'),
    ('采购触达', '采购联系'),
    ('核心抓手', '核查重点'),
    ('分赛道', '按行业'),
)
_REPORT_FIELDS = frozenset({
    "summary", "abstract", "executive_summary", "headline", "body", "feature", "evidence",
    "interpretation", "topic", "sentence", "conclusion", "tag", "scope_note", "data_scope",
    "attention_points", "attention_text", "reference_basis", "limit", "hint", "label", "match_type",
    "action", "summary_text", "summary_line", "action_takeaway", "methodology_note", "fto_disclaimer",
    "executive_judgment", "source_tag", "pool_tag", "处理方式", "发现情况", "问题类型",
    'layer', 'rationale',
})


def _refresh_report_copy(bundle: Dict[str, Any]) -> None:
    """Update earlier report prose only. Keep record titles, source text, codes and totals intact."""
    def rewrite(value, field):
        if isinstance(value, str) and field in _REPORT_FIELDS:
            for old, new in _REPORT_COPY:
                value = value.replace(old, new)
            return value
        if isinstance(value, list):
            for index, item in enumerate(value):
                value[index] = rewrite(item, field)
            return value
        if isinstance(value, dict):
            for key, item in value.items():
                value[key] = rewrite(item, key)
            return value
        return value

    # Titles in original records (news, patents, projects) and all identifier fields stay as supplied.
    for key in ("title", "subtitle", "summary", "abstract", "executive_summary", "executive_highlights",
                "insights", "data_insights", "decision_evidence", "metrics", "caliber", "caliber_formal",
                "synthesized_conclusions", "core_analysis"):
        if key in bundle:
            bundle[key] = rewrite(bundle[key], "headline" if key in ("title", "subtitle") else key)
    for item in bundle.get("executive_highlights") or []:
        if isinstance(item, dict) and "title" in item:
            item["title"] = rewrite(item["title"], "headline")
    for key in ("quality_report", "data_hygiene"):
        source = bundle.get("data_source") or {}
        if key in source:
            source[key] = rewrite(source[key], key)


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "scenario_mode", "keywordType", "schema_version",
        "report_type", "domain", "kind", "path", "url",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v2"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    mode = resolve_scenario_mode(out)
    ds["scenario_mode"] = mode
    if isinstance(out.get("core_analysis"), dict):
        out["core_analysis"]["scenario_mode"] = mode
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    return out


def _purge_stale_deliverables(out_dir: pathlib.Path, keep_paths: Set[pathlib.Path]) -> List[str]:
    """Remove any retired (.md, .pdf, .pptx, retired mode .xlsx, legacy report.html/md) or stale files in out_dir."""
    removed: List[str] = []
    deliverable_suffixes = {".html", ".docx", ".xlsx", ".md", ".pdf", ".pptx"}
    for child in sorted(out_dir.iterdir()):
        if not child.is_file():
            continue
        if child.suffix.lower() not in deliverable_suffixes:
            continue
        if child.resolve() in keep_paths:
            continue
        child.unlink(missing_ok=True)
        removed.append(child.name)
    return removed


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    # emit_pdf is accepted as a harmless no-op under V3 (standalone .pdf retired; Word .docx emitted instead).
    _ = emit_pdf

    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="supply-skill", domain_label="产业链下游与验厂寻源")

    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bundle = _clean_v2_bundle(payload)
    if not bundle.get("report_type") and not bundle.get("domain"):
        bundle["report_type"] = REPORT_TYPE
    from legacy_supply_scope import mark_legacy_display_limits
    if mark_legacy_display_limits(bundle):
        # A historical override can still cite the former capped denominator.
        bundle.pop("data_insights_source", None)
        bundle["data_source"].pop("ai_insights_applied", None)
        bundle["data_source"].pop("ai_insights_at", None)
    elif isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, ai_insights)

    from report_evidence import enrich_report
    enrich_report(bundle, "supply")
    _refresh_report_copy(bundle)

    if bundle.get("data_insights_source") != "ai_override":
        from data_insights_engine import build_data_insights as _build_di
        bundle["data_insights"] = _build_di(bundle)

    mode = resolve_scenario_mode(bundle)
    spec = get_deliverable_spec(mode)
    meta = get_scenario_meta(mode)
    subj = bundle.get("subject") or {}
    if mode == "compare":
        raw_label = str(subj.get("keywords") or subj.get("matchKeyword") or "多材料对比")
    else:
        raw_label = str(subj.get("keywords") or subj.get("matchKeyword") or subj.get("enterprise") or "产业链下游")
    safe_name = _safe_filename(raw_label)

    html_path = (out_dir / f"{meta['html_prefix']}_{safe_name}.html").resolve()
    xlsx_path = (out_dir / f"{meta['xlsx_prefix']}_{safe_name}.xlsx").resolve()
    docx_path = (out_dir / f"{meta['docx_prefix']}_{safe_name}.docx").resolve()
    data_path = (out_dir / "data.json").resolve()

    from report_layout_flow import (
        apply_institutional_docx_flow as _apply_docx_flow,
        apply_institutional_html_flow as _apply_html_flow,
    )

    if mode == "export_buyers":
        final_html = _apply_html_flow(render_export_buyers_cockpit_html(bundle), bundle)
        html_path.write_text(final_html, encoding="utf-8")
        build_supply_docx(bundle, docx_path, cockpit_html=final_html)
    elif mode == "compare":
        final_html = _apply_html_flow(render_compare_cockpit_html(bundle), bundle)
        html_path.write_text(final_html, encoding="utf-8")
        build_supply_docx(bundle, docx_path, cockpit_html=final_html)
    else:
        raw_html = render_supply_cockpit_html(bundle)
        final_html = enhance_flagship_html(raw_html, bundle)
        html_path.write_text(final_html, encoding="utf-8")
        if spec["emit_xlsx"]:
            build_supply_workbook(bundle, xlsx_path)
        build_supply_docx(bundle, docx_path, cockpit_html=final_html)

    if docx_path.is_file():
        _apply_docx_flow(docx_path, bundle)

    deliverables: List[Dict[str, str]] = [
        {"kind": "cockpit_html", "title": f"{meta['html_prefix']}（交互+打印A4）", "path": str(html_path)},
        {"kind": "docx", "title": f"{meta['docx_prefix']}（Word可编辑）", "path": str(docx_path)},
    ]
    emitted_paths: Set[pathlib.Path] = {html_path, docx_path, data_path}
    if spec["emit_xlsx"] and xlsx_path.is_file():
        deliverables.append({"kind": "xlsx", "title": f"{meta['xlsx_prefix']}（Excel）", "path": str(xlsx_path)})
        emitted_paths.add(xlsx_path)
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})

    purged_files = _purge_stale_deliverables(out_dir, emitted_paths)

    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    from html_report_style import apply_html_style
    apply_html_style(deliverables, bundle)

    from workbook_style import style_deliverables
    style_deliverables(deliverables, bundle)

    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "scenario_mode": mode,
        "output_dir": str(out_dir),
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "purged_stale_files": purged_files,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into mode-confirmed deliverables.")
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
