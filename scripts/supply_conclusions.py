#!/usr/bin/env python3
"""Quantitative executive conclusion synthesizer for supply-skill.

Produces ranked, metric-backed executive conclusions covering downstream
candidate scale, verified factory density, industry breadth (CR3),
regional cluster concentration (CR3), and capital/age/rationale depth.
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
    core = report.get("core_analysis")
    if not isinstance(core, dict):
        core = {}
    # Do not overwrite bespoke scenario conclusions
    if core.get("scenario_mode") in ("export_buyers", "compare"):
        return report

    metrics = {str(m.get("label") or ""): str(m.get("value") or "") for m in (report.get("metrics") or []) if isinstance(m, Mapping)}
    subj = report.get("subject") or {}
    kw = _text(subj.get("keywords") or subj.get("matchKeyword") or subj.get("match_raw") or "目标产品")

    ind_rows = [r for r in (core.get("industry_dist") or []) if isinstance(r, Mapping)]
    ent_rows = [r for r in (core.get("enterprise_records") or []) if isinstance(r, Mapping)]
    reg_rows = [r for r in (core.get("region_dist") or []) if isinstance(r, Mapping)]
    prod_rows = [r for r in (core.get("product_records") or []) if isinstance(r, Mapping)]
    fq = core.get("factory_qualification") if isinstance(core.get("factory_qualification"), Mapping) else {}
    strat = core.get("stratification") if isinstance(core.get("stratification"), Mapping) else {}
    reason_hl = core.get("reason_highlights") if isinstance(core.get("reason_highlights"), Mapping) else {}

    if not (ind_rows or ent_rows or prod_rows):
        return report

    conclusions: List[Dict[str, Any]] = []

    # 1. Downstream candidate manufacturer pool & verified factory concentration
    total_ent_str = metrics.get("下游企业数") or str(len(ent_rows))
    total_ent = int(_num(total_ent_str) or len(ent_rows))
    sample = core.get("downstream_sample") or {}
    pagination = (report.get("data_source", {}).get("pagination") or {}).get("下游企业") or {}
    if ent_rows or total_ent > 0:
        factory_cnt = int(fq.get("工厂型企业数") or 0) if fq.get("工厂型企业数") is not None else sum(
            1 for r in ent_rows
            if any(k in _text(r.get("工厂型企业") or r.get("是否工厂") or r.get("工厂标识")) for k in ("是", "工厂型", "制造"))
        )
        verified_cnt = int(fq.get("已验厂数") or 0) if fq.get("已验厂数") is not None else sum(
            1 for r in ent_rows
            if "已验厂" in _text(r.get("是否已验厂") or r.get("验厂状态") or r.get("验厂类型"))
        )
        pool_verified = fq.get("全池已验厂数")
        rep_names = [
            _text(r.get("企业名称") or r.get("name"))
            for r in ent_rows
            if _text(r.get("企业名称") or r.get("name")) not in ("", "-")
        ][:3]
        rep_txt = f"（代表企业：{'、'.join(rep_names)}）" if rep_names else ""
        fac_pct = f"约 {factory_cnt / len(ent_rows) * 100:.1f}%" if ent_rows else "-"
        ver_pct = f"约 {verified_cnt / len(ent_rows) * 100:.1f}%" if ent_rows else "-"
        fac_txt = f"；去重样本 {len(ent_rows)} 家中工厂型制造企业 {factory_cnt} 家（{fac_pct}）、已验厂 {verified_cnt} 家（{ver_pct}）" if ent_rows else ""
        if isinstance(pool_verified, int) and pool_verified > 0:
            fac_txt += f"，全池已验厂 {pool_verified:,} 家"
        if sample and not sample.get("reliable_total"):
            headline = f"围绕「{kw}」识别 {len(ent_rows):,} 家下游关联候选企业{fac_txt}{rep_txt}"
            confidence = "采集样本"
        else:
            headline = f"围绕「{kw}」命中下游关联候选企业 {total_ent:,} 家{fac_txt}{rep_txt}"
            confidence = f"样本{len(ent_rows)}家/命中{total_ent}家" if total_ent > len(ent_rows) else "全量统计"
            if pagination and not pagination.get("source_exhausted"):
                confidence = "采集样本"
        conclusions.append({
            "severity": "核心发现",
            "confidence": confidence,
            "layer": "下游候选采购主体规模与制造属性",
            "headline": headline,
            "evidence": f"已去重整理 {len(ent_rows)} 家候选主体明细至可筛选看板与 Excel 拓展台账（含主营产品、区域、验厂与工艺关联依据）",
            "action": "优先筛选已验厂且具备自有制造产能与明确终端应用场景的企业开展样件对接与采购部门核实",
        })

    # 2. Downstream industry breadth & CR3 concentration
    if ind_rows:
        parsed_ind = []
        for r in ind_rows:
            nm = _text(r.get("下游行业") or r.get("行业"))
            cnt = _num(r.get("下游产品条目数") or r.get("记录数") or r.get("产品数") or r.get("数量")) or 0.0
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
            if nm and nm not in ("-", "未披露") and cnt > 0:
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
                "action": "按核心城市产业带划片安排销售拜访、本地展会对接与集中送样测试",
            })

    # 4. Capital tier, founding maturity & structured application logic coverage
    cap_med = strat.get("capital_median_wan")
    cap_avg = strat.get("capital_avg_wan")
    age_avg = strat.get("age_avg_years")
    mat_10y = strat.get("mature_10y_count")
    rs_cnt = reason_hl.get("with_reason_count")
    rs_cov = reason_hl.get("coverage_pct")
    if cap_med is not None or rs_cnt:
        bits = []
        if cap_med is not None and cap_avg is not None:
            bits.append(f"已确认样本注册资本中位数 {cap_med:,.1f} 万元（均值约 {cap_avg:,.1f} 万元）")
        if age_avg is not None:
            bits.append(f"平均成立年限 {age_avg:.1f} 年（10年以上资深企业 {mat_10y or 0} 家）")
        if rs_cnt:
            top_cl = (reason_hl.get("clusters") or [{}])[0]
            top_hw = top_cl.get("downstream_product")
            bits.append(
                f"含明确工艺关联逻辑 {rs_cnt} 家（覆盖约 {rs_cov:.1f}%）"
                + (f"，第一高频配套产品为「{top_hw}」" if top_hw else "")
            )
        if bits:
            conclusions.append({
                "severity": "结构特征",
                "confidence": f"样本{len(ent_rows)}家统计",
                "layer": "注册资本梯队与工艺关联深度",
                "headline": "；".join(bits),
                "evidence": f"综合注册资本分档、成立年限梯队与结构化下游产品应用逻辑统计",
                "action": "结合高资本资深工厂与明确关联理由清单，优先输出定制化技术切入话术",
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
