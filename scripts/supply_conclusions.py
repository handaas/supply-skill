#!/usr/bin/env python3
"""Quantitative executive conclusion synthesizer for supply-skill.

Replaces disclaimer-only legacy insights with structured, metric-backed downstream
industry, candidate enterprise, factory qualification, and regional cluster findings.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping


def _num(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _text(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def synthesize_supply_conclusions(report: Dict[str, Any]) -> Dict[str, Any]:
    """Build ranked, quantitative business conclusions for supply-skill deliverables."""
    if not isinstance(report, dict):
        return report
    core = report.get("core_analysis") if isinstance(report.get("core_analysis"), dict) else {}
    metrics = {str(m.get("label") or ""): str(m.get("value") or "") for m in (report.get("metrics") or []) if isinstance(m, Mapping)}
    subj = report.get("subject") or {}
    kw = _text(subj.get("keywords") or subj.get("matchKeyword") or subj.get("match_raw") or "目标产品")

    ind_rows = [r for r in (core.get("industry_dist") or []) if isinstance(r, Mapping)]
    ent_rows = [r for r in (core.get("enterprise_records") or []) if isinstance(r, Mapping)]
    reg_rows = [r for r in (core.get("region_dist") or []) if isinstance(r, Mapping)]
    prod_rows = [r for r in (core.get("product_records") or []) if isinstance(r, Mapping)]

    if not (ind_rows or ent_rows or prod_rows):
        return report

    conclusions: List[Dict[str, Any]] = []

    # 1. Downstream candidate manufacturer pool & verified factory concentration
    total_ent_str = metrics.get("下游企业数") or str(len(ent_rows))
    total_ent = int(_num(total_ent_str) or len(ent_rows))
    if ent_rows or total_ent > 0:
        factory_cnt = sum(
            1 for r in ent_rows
            if any(k in _text(r.get("工厂标识") or r.get("是否工厂") or r.get("验厂状态") or r.get("标签")) for k in ("是", "工厂", "已验厂", "制造"))
        )
        verified_cnt = sum(
            1 for r in ent_rows
            if any(k in _text(r.get("验厂状态") or r.get("是否验厂") or r.get("工厂标识")) for k in ("已验厂", "第三方"))
        )
        rep_names = [
            _text(r.get("企业名称") or r.get("name"))
            for r in ent_rows
            if _text(r.get("企业名称") or r.get("name")) not in ("", "-")
        ][:3]
        rep_txt = f"（代表企业：{'、'.join(rep_names)}）" if rep_names else ""
        fac_txt = f"；样本 {len(ent_rows)} 家中含明确制造/工厂标识 {factory_cnt} 家" if ent_rows else ""
        if verified_cnt > 0:
            fac_txt += f"（其中已验厂 {verified_cnt} 家）"
        conclusions.append({
            "severity": "核心发现",
            "confidence": f"样本{len(ent_rows)}家/命中{total_ent}家" if total_ent > len(ent_rows) else "全量统计",
            "layer": "下游候选采购主体规模与制造属性",
            "headline": f"围绕「{kw}」命中下游关联候选企业 {total_ent:,} 家{fac_txt}{rep_txt}",
            "evidence": f"已整理 {len(ent_rows)} 家候选主体明细至 Excel 拓展清单（含主营产品、区域与工艺关联依据）",
            "action": "优先筛选带自有制造产能与明确终端应用场景的企业开展样件对接与采购部门核实",
        })

    # 2. Downstream industry breadth & CR3 concentration
    if ind_rows:
        parsed_ind = []
        for r in ind_rows:
            nm = _text(r.get("下游行业") or r.get("行业"))
            cnt = _num(r.get("下游产品条目数") or r.get("产品数") or r.get("数量")) or 0.0
            if nm and nm != "-" and cnt > 0:
                parsed_ind.append((nm, int(cnt)))
        parsed_ind.sort(key=lambda x: -x[1])
        tot_entries = sum(c for _, c in parsed_ind)
        if parsed_ind and tot_entries > 0:
            top1_nm, top1_c = parsed_ind[0]
            top1_pct = top1_c / tot_entries * 100.0
            cr3_c = sum(c for _, c in parsed_ind[:3])
            cr3_pct = cr3_c / tot_entries * 100.0
            top3_str = "、".join(f"{n}({c}项)" for n, c in parsed_ind[:3])
            conclusions.append({
                "severity": "核心发现",
                "confidence": "全量映射统计",
                "layer": "下游应用行业集中度与切入方向",
                "headline": f"下游应用覆盖 {len(parsed_ind)} 个细分行业（共 {tot_entries} 个产品条目），第一大方向为「{top1_nm}」（占比约 {top1_pct:.1f}%），前三大行业合计占比约 {cr3_pct:.1f}%（CR3）",
                "evidence": f"居前行业：{top3_str}",
                "action": f"优先围绕「{top1_nm}」及前三大应用场景准备差异化产品规格书与典型应用案例",
            })

    # 3. Regional industrial cluster distribution
    if reg_rows:
        parsed_reg = []
        for r in reg_rows:
            nm = _text(r.get("城市") or r.get("地区") or r.get("省份"))
            cnt = _num(r.get("企业数") or r.get("数量")) or 0.0
            if nm and nm != "-" and cnt > 0:
                parsed_reg.append((nm, int(cnt)))
        parsed_reg.sort(key=lambda x: -x[1])
        tot_reg = sum(c for _, c in parsed_reg)
        if parsed_reg and tot_reg > 0:
            cr3_r = sum(c for _, c in parsed_reg[:3]) / tot_reg * 100.0
            top_cities = "、".join(f"{n}({c}家)" for n, c in parsed_reg[:3])
            conclusions.append({
                "severity": "核心发现",
                "confidence": f"样本{len(ent_rows)}家统计",
                "layer": "候选企业区域集聚分布",
                "headline": f"当前样本覆盖 {len(parsed_reg)} 个城市，前三大核心集聚城市集中度约 {cr3_r:.1f}%（CR3）：{top_cities}",
                "evidence": f"按已采集的 {len(ent_rows)} 家下游候选企业所在城市统计",
                "action": "建议按核心城市产业带划片安排销售拜访、本地展会对接与集中送样测试",
            })

    if not conclusions:
        return report

    exec_summary = [f"【{c['severity']}】{c['headline']}；建议{c['action']}。" for c in conclusions]
    insights = [
        {
            "feature": f"[{c['severity']}] {c['layer']}",
            "evidence": c["evidence"],
            "interpretation": f"{c['headline']}；建议{c['action']}。",
        }
        for c in conclusions
    ]
    report["executive_summary"] = exec_summary
    report["insights"] = insights
    core["supply_conclusions"] = conclusions
    return report
