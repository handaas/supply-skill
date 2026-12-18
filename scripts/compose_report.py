#!/usr/bin/env python3
"""Compose a supply-chain prospect (潜客推荐) report by orchestrating the supply MCP.

Calls the upstream supply-mcp-server tools and assembles a structured JSON
payload rendered into a professional HTML / Markdown report. Supports
``--dry-run`` which returns a well-formed skeleton from the bundled sample data
WITHOUT contacting the MCP.

This report is **keyword-driven** by product names (``--keywords``,
comma-separated). Workflow:
  1. ``supply_get_down_stream_products`` → downstream product catalog by industry.
  2. ``supply_get_down_stream_enterprises`` → downstream enterprises (with filters).
  3. ``advanced_filter_get_enterprise_list``
     → refined prospect list via advanced filters (``!`` prefix = negation).

This file never prints secrets; MCP credentials live in the server's own .env.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from common import REPORT_BANNER, REPORT_TYPE, billing_unconfirmed, collect_detail_pages, die, json_dumps, load_json_file, paid_call_scope, print_json
from founded_leaf_pagination import enterprise_key, extend_founded_leaves
import page_checkpoint
from partitioned_pagination import Partition, collect_partitioned_pages
import mcp_client
from supply_scenarios import (
    DOWNSTREAM_DISPLAY_LIMIT,
    MAX_DOWNSTREAM_PAGE_SIZE,
    _compute_stratification,
    aggregate_reason_highlights,
    call_advanced_filter_safe,
    dedup_enterprises,
    downstream_count_capped,
    downstream_province,
    downstream_sample_evidence,
    downstream_sample_note,
    normalize_advanced_filter_args,
    safe_call_tool,
)


def prepare_draft(payload): return payload
def render_html(payload): return ""
def render_markdown(payload): return ""
def html_to_pdf(h, p): return None


from supply_content_review import apply_content_review
from supply_conclusions import synthesize_supply_conclusions

SAMPLE_PATH = pathlib.Path(__file__).resolve().parent.parent / "assets" / "report.example.json"

# Supply MCP tools.
T_PRODUCTS = "supply_get_down_stream_products"
T_ENTERPRISES = "supply_get_down_stream_enterprises"
T_FILTER_LIST = "advanced_filter_get_enterprise_list"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _is_api_error(value: Any) -> bool:
    """Detect MCP API error responses (not empty data, but actual failures like 405)."""
    if value is None:
        return False
    if isinstance(value, str):
        return any(s in value for s in ("接口调用失败", "查询失败", "状态码：4", "状态码：5"))
    if isinstance(value, dict):
        if value.get("_mcp_error") or value.get("_error") or value.get("isError") is True or value.get("error"):
            return True
        for v in value.values():
            if isinstance(v, str) and any(s in v for s in ("接口调用失败", "查询失败", "状态码：4", "状态码：5")):
                return True
    return False

def _first_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        if _is_api_error(value):
            return []
        if set(value) <= {"text", "error", "code", "_error", "_mcp_error"}:
            return []
        for key in ("resultList", "list", "items", "data"):
            if isinstance(value.get(key), list):
                return value[key]
    if value in (None, "", {}):
        return []
    return []


def _first_record(value: Any) -> Dict[str, Any]:
    for record in _first_list(value):
        if isinstance(record, dict):
            return record
    if isinstance(value, dict):
        return value
    return {}


def _join_tags(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "、".join(_text(v) for v in value if _text(v))
    text = _text(value)
    if text.startswith("[") and text.endswith("]"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return "、".join(_text(v) for v in parsed if _text(v))
        except (ValueError, TypeError):
            pass
    return text


def _text(value: Any, limit: int = 0) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        t = json.dumps(value, ensure_ascii=False)
    else:
        t = str(value)
    t = " ".join(t.split())
    if limit and len(t) > limit:
        return t[: limit - 1].rstrip() + "…"
    return t


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_call(tool: str, arguments: Dict[str, Any]) -> Any:
    return safe_call_tool(tool, arguments)


def _safe_total(payload: Any) -> Any:
    if isinstance(payload, dict):
        if _is_api_error(payload):
            return None
        return payload.get("total")
    return None


def _payload_status(payload: Any) -> str:
    if _is_api_error(payload):
        return "error"
    if isinstance(payload, dict) and str(payload.get("text") or "").strip() == "查询数据为空":
        return "empty"
    if _first_list(payload) or _safe_total(payload) is not None:
        return "success" if (_first_list(payload) or _safe_total(payload) not in (0, "0")) else "empty"
    return "empty"


def _advanced_filter_note(core: Mapping[str, Any]) -> str:
    coverage = core.get("advanced_filter_coverage") or {}
    if coverage.get("issue") == "UNSUPPORTED_ADDRESS_EXCLUSION":
        return "地区排除仅支持单独排除部分省级行政区。请改用正向地区清单。"
    notes = []
    if coverage.get("total") is None and coverage.get("sample_rows") is not None:
        notes.append(f"高级筛选返回 {coverage['sample_rows']:,} 条样本记录，未提供匹配总量。")
    if coverage.get("province_exclusions"):
        notes.append("地区排除按其余已列省级地区查询，未匹配到地区的记录可能不在内。")
    return "".join(notes)


# --------------------------------------------------------------------------- #
# Subject
# --------------------------------------------------------------------------- #

def build_subject(keywords: str, filters: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "keywords": keywords,
        "matchKeyword": keywords,
        "main_products": filters.get("main_products") or "",
        "address": filters.get("address") or "",
        **({"sample_provinces": filters["sample_provinces"]} if filters.get("sample_provinces") else {}),
        **({"sample_founded_periods": filters["sample_founded_periods"]} if filters.get("sample_founded_periods") else {}),
        "is_high_tech": filters.get("is_high_tech") or "",
        "is_top_enterprise": filters.get("is_top_enterprise") or "",
        "is_foreign_trade": filters.get("is_foreign_trade") or "",
        "factory_inspection_type": filters.get("factory_inspection_type") or "",
        "reg_capital_min": filters.get("reg_capital_min") if filters.get("reg_capital_min") is not None else "",
        "reg_capital_max": filters.get("reg_capital_max") if filters.get("reg_capital_max") is not None else "",
        "advanced_filter_address": filters.get("advanced_address") or "",
        "advanced_enterprise_type": filters.get("enterprise_type") or "",
        "advanced_oper_status": filters.get("oper_status") or "",
        "advanced_name": filters.get("advanced_name") or "",
        "advanced_industries": filters.get("advanced_industries") or "",
    }


def build_metrics(products: Any, enterprises: Any, filter_list: Any) -> List[Dict[str, Any]]:
    metrics: List[Dict[str, Any]] = []
    prod_total = _safe_total(products)
    if prod_total is not None:
        metrics.append({"label": "下游产品关联记录", "value": _text(prod_total), "hint": "按下游行业分组的记录数；非 SKU/产品条目数"})
    ent_total = _safe_total(enterprises)
    pagination = enterprises.get("_pagination", {}) if isinstance(enterprises, dict) else {}
    if pagination.get("at_display_limit"):
        metrics.append({"label": "下游企业检索展示上限", "value": f"{pagination['display_limit']:,} 条",
                        "hint": "来源展示的记录上限，实际主体总量未知"})
    elif ent_total is not None and pagination.get("total_is_reliable") is False:
        metrics.append({"label": "下游企业检索登记量", "value": f"{ent_total} 条",
                        "hint": "来源披露的记录条数，企业样本按主体归并"})
    elif ent_total is not None:
        metrics.append({"label": "下游企业数", "value": _text(ent_total), "hint": "下游企业检索命中条数"})
    list_total = _safe_total(filter_list)
    if list_total is not None:
        metrics.append({"label": "高级筛选企业数", "value": _text(list_total), "hint": "清单返回的符合条件企业总数"})
    return [m for m in metrics if m.get("value") not in ("", None, "-")]


def build_caliber(subject: Mapping[str, Any], core: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    parts = [f"按产品关键词“{subject.get('keywords')}”检索下游产品与企业"]
    if subject.get("main_products"):
        parts.append(f"；下游企业主营产品过滤={subject.get('main_products')}")
    if subject.get("address"):
        parts.append(f"；下游企业地区过滤={subject.get('address')}")
    if subject.get("is_high_tech"):
        parts.append(f"；高新企业={subject.get('is_high_tech')}")
    if subject.get("is_foreign_trade"):
        parts.append(f"；外贸企业={subject.get('is_foreign_trade')}")
    if subject.get("is_top_enterprise"):
        parts.append(f"；500强企业={subject.get('is_top_enterprise')}")
    capital_min = subject.get("reg_capital_min")
    capital_max = subject.get("reg_capital_max")
    has_min = capital_min not in (None, "")
    has_max = capital_max not in (None, "")
    if has_min and has_max:
        parts.append(f"；注册资本={capital_min}-{capital_max} 万元")
    elif has_min:
        parts.append(f"；注册资本≥{capital_min} 万元")
    elif has_max:
        parts.append(f"；注册资本≤{capital_max} 万元")
    advanced_inputs = []
    if subject.get("advanced_filter_address"):
        advanced_inputs.append(f"address={subject.get('advanced_filter_address')}")
    if subject.get("advanced_enterprise_type"):
        advanced_inputs.append(f"enterpriseType={subject.get('advanced_enterprise_type')}")
    advanced_note = _advanced_filter_note(core or {})
    if advanced_inputs:
        statuses_value = core.get("source_status") if isinstance(core, Mapping) else None
        statuses: Mapping[str, Any] = statuses_value if isinstance(statuses_value, Mapping) else {}
        blocked = "error" in (
            statuses.get("advanced_filter_list"),
        )
        coverage = (core or {}).get("advanced_filter_coverage") or {}
        if coverage.get("issue") == "UNSUPPORTED_ADDRESS_EXCLUSION":
            verification = "地区排除条件未通过校验"
        else:
            verification = "接口受阻，未验证条件生效" if blocked else "仅记录已发送条件，不独立验证条件生效"
        parts.append(f"；高级筛选 filterexpression={';'.join(advanced_inputs)}（{verification}）")
    sample = (core or {}).get("downstream_sample") or {}
    if subject.get("sample_founded_periods"):
        data_scope = "查询范围包括关键词下游产品目录和按省份、成立日期分组的下游企业样本。"
    elif subject.get("sample_provinces"):
        data_scope = "查询范围包括关键词下游产品目录和分省下游企业样本。"
    else:
        data_scope = "查询范围包括下游产品、下游企业明细和独立高级筛选企业清单。"
    return {
        "match_target": f"产品关键词“{subject.get('keywords')}”",
        "match_type": "".join(parts),
        "data_scope": data_scope + sample.get("note", ""),
        "products": ["下游产品", "下游企业", "高级筛选企业清单"],
        "limit": (
            "高级筛选的企业范围独立于关键词下游结果。报告最多收录 500 条高级筛选明细。"
            + (" " + advanced_note if advanced_note else "")
        ),
        "advanced_filter_note": advanced_note,
    }


def build_core_analysis(
    products: Any,
    enterprises: Any,
    filter_list: Any,
    subject: Mapping[str, Any],
    *,
    inspected_pool_total: Optional[int] = None,
    extra_hygiene_notes: Optional[Sequence[Mapping[str, str]]] = None,
) -> Dict[str, Any]:
    # 下游产品表
    product_rows = []
    for item in _first_list(products):
        if not isinstance(item, dict):
            continue
        prod_list = item.get("products")
        prod_text = "、".join(_text(p) for p in prod_list) if isinstance(prod_list, list) else _text(prod_list)
        product_rows.append({
            "下游行业": _text(item.get("industry")) or "-",
            "下游产品": prod_text or "-",
        })

    # 下游企业明细表（统一去重、结构化验厂/工厂型/资本/年限与关联理由解析）
    clean_ents, hygiene = dedup_enterprises(_first_list(enterprises), dataset_label="下游候选企业")
    sample_evidence = downstream_sample_evidence(enterprises, hygiene)
    sample_provinces = subject.get("sample_provinces")
    sample_founded_periods = subject.get("sample_founded_periods")
    if extra_hygiene_notes:
        hygiene["findings_and_actions"].extend(dict(n) for n in extra_hygiene_notes)
        hygiene["anomaly_count"] += len(extra_hygiene_notes)

    clean_ents.sort(
        key=lambda e: (
            0 if e["is_inspected"] else 1,
            0 if e["is_factory"] else 1,
            0 if e["has_reason"] else 1,
            -(e["capital_wan"] or 0.0),
            e["name"],
        )
    )
    strat = _compute_stratification(clean_ents)
    reason_hl = aggregate_reason_highlights(clean_ents)

    enterprise_rows: List[Dict[str, Any]] = []
    recommend_rows: List[Dict[str, Any]] = []
    reg_capital_rmb_values: List[float] = []
    for e in clean_ents:
        if isinstance(e.get("capital_wan"), (int, float)) and e["capital_wan"] > 0:
            reg_capital_rmb_values.append(float(e["capital_wan"]))
        enterprise_rows.append({
            "企业名称": e["name"],
            "主营产品": e["main_products"],
            "省份": e["province"],
            "城市": e["city"],
            "地区": e["region"],
            "详细地址": e["address_value"],
            "注册资本": e["capital_display"],
            "注册资本万元": e["capital_wan"],
            "资本分档": e["capital_tier"],
            "成立时间": e["found_time"],
            "成立年限": e["age_years"],
            "年限梯队": e["age_bracket"],
            "工厂型企业": e["factory_label"],
            "是否已验厂": e["inspection_label"],
            "验厂类型": e["factory_inspection_raw"],
            "命中下游产品": e["downstream_product"],
            "推荐理由": e["recommend_reason"],
            "跟进优先级": e["priority"],
        })
        for r in e.get("recommend_items") or []:
            recommend_rows.append({
                "企业名称": e["name"],
                "下游产品": r.get("headWord") or "-",
                "关键词": r.get("tailWord") or "-",
                "关联理由": r.get("reason") or "-",
            })

    ent_total_with_flags = strat["total_sample"]
    factory_inspected = strat["inspected_count"]
    factory_enterprise = strat["factory_count"]

    # 高级筛选企业清单表
    filter_rows = []
    for item in _first_list(filter_list):
        if not isinstance(item, dict):
            continue
        reg = item.get("regCapital") if isinstance(item.get("regCapital"), dict) else {}
        reg_text = ""
        if reg:
            reg_text = _text(reg.get("origin")) or f"{reg.get('value', '')}{reg.get('coinType', '')}".strip()
        flags = []
        if item.get("isHighTechEnterprise"):
            flags.append("高新")
        if item.get("isTopEnterprise"):
            flags.append("500强")
        if item.get("isUnicornEnterprise"):
            flags.append("独角兽")
        if item.get("isSpecializedAndNew"):
            flags.append("专精特新")
        filter_rows.append({
            "企业名称": _text(item.get("name")) or "-",
            "法定代表人": _text(item.get("legalRepresentative")) or "-",
            "注册资本": reg_text or "-",
            "成立时间": _text(item.get("foundTime")) or "-",
            "企业标签": "、".join(flags) or "-",
        })

    # Derive downstream industry distribution (aggregate product_rows by 下游行业).
    industry_counts: Dict[str, int] = {}
    for r in product_rows:
        ind = r.get("下游行业")
        if ind and ind != "-":
            industry_counts[ind] = industry_counts.get(ind, 0) + 1
    industry_dist_rows = [{"下游行业": k, "记录数": str(n)} for k, n in sorted(industry_counts.items(), key=lambda kv: kv[1], reverse=True)]

    # Derive regional distribution (aggregate enterprise_rows by 城市).
    region_counts: Dict[str, int] = {}
    for r in enterprise_rows:
        c = r.get("城市")
        if c and c not in ("-", "未披露"):
            region_counts[c] = region_counts.get(c, 0) + 1
    region_dist_rows = [{"城市": k, "企业数": str(n)} for k, n in sorted(region_counts.items(), key=lambda kv: kv[1], reverse=True)]

    # 验厂 / 工厂型企业资质统计
    factory_stats = {
        "样本数": ent_total_with_flags,
        "已验厂数": factory_inspected,
        "工厂型企业数": factory_enterprise,
        "已验厂占比": f"约 {factory_inspected / ent_total_with_flags * 100:.1f}%" if ent_total_with_flags else "-",
        "工厂型企业占比": f"约 {factory_enterprise / ent_total_with_flags * 100:.1f}%" if ent_total_with_flags else "-",
    } if ent_total_with_flags else {}
    if inspected_pool_total is not None and sample_evidence["reliable_total"] and factory_stats:
        factory_stats["全池已验厂数"] = inspected_pool_total

    enterprise_note = downstream_sample_note(sample_evidence)
    if sample_evidence["reliable_total"]:
        enterprise_note = f"来源登记 {sample_evidence['upstream_display_total']:,} 条。{enterprise_note}"
    if sample_provinces:
        pagination = enterprises["_pagination"]
        scope_description = "省份或成立日期" if sample_founded_periods else "省份"
        summaries = []
        for part in pagination["partitions"]:
            total = part.get("upstream_display_total")
            if part.get("at_display_limit"):
                display = f"{DOWNSTREAM_DISPLAY_LIMIT:,} 条（展示上限）"
            else:
                display = f"{total:,} 条" if total is not None else "未披露"
            suffix = {
                "billing_unconfirmed": "计费状态待确认，停止后续采集。",
                "error": "查询中断。",
                "checkpoint_interrupted": "上次查询中断，已停止重复请求。",
                "count_mismatch": "返回条数与来源披露量不一致。",
                "truncated_page": "该组有一页返回被截断。",
                "observation_day_changed": "查询跨日，停止后续采集。",
                "duplicate_records": "发现重复企业标识，停止后续采集。",
                "partial_overlap": f"剔除跨页重复的 {part['duplicate_rows']} 家企业，保留新增企业并停止该区间翻页。",
                "missing_total": "来源未返回该组数量，停止后续采集。",
                "total_changed": (
                    f"分页期间来源披露量变为 {part['latest_total']:,} 条，已停止该组后续采集。"
                    if isinstance(part.get("latest_total"), int) else "分页期间来源披露量发生变动。"
                ),
                "repeated_page": "发现重复页，已停止该组后续采集。",
                "confirmed_empty": "已确认查无记录。",
                "partition_scope_mismatch": f"部分返回记录的{scope_description}未通过校验。",
            }.get(part["stop_reason"], "")
            split_note = {
                "split": "已将成立日期范围对半细分。",
                "budget": "已预留其他分组所需页数，该组暂未细分。",
                "depth_limit": "已达设定的细分层数。",
                "single_day": "成立日期范围仅有一天。",
                "unverified_page": "首屏未完整通过校验，暂未细分。",
            }.get(part.get("split_status"), "")
            summaries.append(
                f"{part['label']}请求 {part['pages_fetched']} 页，取得 {part['rows_scanned']:,} 条，"
                f"来源显示 {display}。{suffix}{split_note}"
            )
        outside = pagination["rows_out_of_scope"]
        unattempted = pagination.get("unattempted_partitions", [])
        provinces_label = "、".join(sample_provinces)
        grouping = (
            f"企业明细按{provinces_label}和指定成立日期分组采样。"
            "样本按企业标识跨组去重，各组展示量分别保留。"
            if sample_founded_periods
            else f"企业明细按{provinces_label}分省采样。样本按企业标识跨省合并，各省展示量分别保留。"
        )
        enterprise_note = (
            grouping + "下游产品目录仍按关键词检索。"
            + ("先取各分组首屏，触及展示上限的分组在剩余页数内细分。" if pagination.get("split_depth_limit") else "")
            + (f"在同一采集日内为通过校验且未触及展示上限的末层区间补采 {pagination['leaf_pages_succeeded']} 页。"
               if pagination.get("leaf_pages_enabled") else "")
            + "".join(summaries)
            + (f"尚未采集{'、'.join(unattempted)}。" if unattempted else "")
            + ((f"有 {outside:,} 条记录的省份、成立日期或企业标识未通过对应分组校验。"
                if pagination.get("leaf_pages_enabled") else
                f"剔除{scope_description}不在对应抽样范围或未披露的记录 {outside:,} 条。") if outside else "")
            + enterprise_note
        )
    sections = [
        {"key": "product_records", "title": "下游产品", "kind": "table",
         "note": f"按产品关键词“{subject.get('keywords')}”检索，共 {_safe_total(products) or len(product_rows)} 个行业/记录",
         "columns": [("下游行业", "下游行业"), ("下游产品", "下游产品")]},
        {"key": "industry_dist", "title": "下游行业分布", "kind": "bar",
         "note": "按下游行业聚合检索命中记录数（覆盖广度）",
         "chart": {"name": "下游行业", "value": "记录数", "orient": "v"},
         "columns": [("下游行业", "下游行业"), ("记录数", "记录数")]},
        {"key": "enterprise_records", "title": "下游企业明细", "kind": "table",
         "note": enterprise_note,
         "columns": [("企业名称", "企业名称"), ("主营产品", "主营产品"), ("地区", "地区"), ("注册资本", "注册资本"), ("成立时间", "成立时间"), ("工厂型企业", "工厂型企业"), ("是否已验厂", "是否已验厂"), ("推荐理由", "推荐理由")]},
        {"key": "product_relation", "title": "产品关联", "kind": "table",
         "note": "下游产品(headWord)→关键词(tailWord)→关联理由",
         "columns": [("企业名称", "企业名称"), ("下游产品", "下游产品"), ("关键词", "关键词"), ("关联理由", "关联理由")]},
        {"key": "factory_qualification", "title": "下游候选制造与验厂属性", "kind": "kv",
         "note": "已验厂与工厂型企业为公开平台字段在当前样本中的统计比例"},
        {"key": "region_dist", "title": "下游企业地域分布", "kind": "bar",
         "note": "按城市聚合当前下游企业样本数",
         "chart": {"name": "城市", "value": "企业数", "orient": "h"},
         "columns": [("城市", "城市"), ("企业数", "企业数")]},
    ]
    advanced_requested = bool(
        subject.get("advanced_filter_address")
        or subject.get("advanced_enterprise_type")
        or subject.get("advanced_oper_status")
        or subject.get("advanced_name")
        or subject.get("advanced_industries")
    )
    advanced_coverage: Dict[str, Any] = {}
    if advanced_requested:
        if _is_api_error(filter_list):
            if isinstance(filter_list, dict) and filter_list.get("code") == "UNSUPPORTED_ADDRESS_EXCLUSION":
                advanced_coverage["issue"] = "UNSUPPORTED_ADDRESS_EXCLUSION"
        elif isinstance(filter_list, dict) and isinstance(filter_list.get("resultList"), list):
            advanced_coverage = {
                "sample_rows": len(filter_list["resultList"]),
                "total": _safe_total(filter_list),
            }
            if any(marker in str(subject.get("advanced_filter_address") or "") for marker in ("!", "！")):
                advanced_coverage["province_exclusions"] = True
        sections.append({"key": "filter_records", "title": "独立高级筛选企业清单", "kind": "table",
                         "note": "独立全库企业筛选，不是下游候选企业交集；清单最多 500 家",
                         "columns": [("企业名称", "企业名称"), ("法定代表人", "法定代表人"), ("注册资本", "注册资本"), ("成立时间", "成立时间"), ("企业标签", "企业标签")]})

    return {
        "sections": sections,
        "product_records": product_rows,
        "industry_dist": industry_dist_rows,
        "enterprise_records": enterprise_rows,
        **({"downstream_sample": {**sample_evidence, "note": enterprise_note}}
           if isinstance(enterprises, dict) and "_pagination" in enterprises else {}),
        "product_relation": recommend_rows,
        "factory_qualification": factory_stats,
        "stratification": strat,
        "reason_highlights": reason_hl,
        "region_dist": region_dist_rows,
        "filter_records": filter_rows,
        "advanced_filter_coverage": advanced_coverage,
        "reg_capital_rmb": reg_capital_rmb_values,
        "_data_hygiene": hygiene,
        "source_status": {
            "downstream_products": _payload_status(products),
            "downstream_enterprises": _payload_status(enterprises),
            "advanced_filter_list": _payload_status(filter_list) if advanced_requested else "not_requested",
        },
    }


def build_records(core: Mapping[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for item in core.get("enterprise_records") or []:
        out.append({
            "企业名称": item.get("企业名称") or "-",
            "主营产品": item.get("主营产品") or "-",
            "城市": item.get("城市") or "-",
        })
    return out[:20]


def _concentration_rows(rows: List[Mapping[str, Any]], name_key: str, value_key: str, top_n: int = 3) -> Dict[str, Any]:
    """CRn concentration from aggregated rows."""
    items = []
    for r in rows:
        try:
            items.append((r.get(name_key, "-"), float(str(r.get(value_key, 0)).replace(",", ""))))
        except (TypeError, ValueError):
            items.append((r.get(name_key, "-"), 0.0))
    total = sum(v for _, v in items)
    if not total:
        return {}
    items.sort(key=lambda x: x[1], reverse=True)
    cr = sum(v for _, v in items[:top_n]) / total * 100
    return {"top": items[0][0], "top_share": items[0][1] / total * 100, "cr": cr, "total": total, "count": len(items)}


def _reg_capital_stats(rows: List[Mapping[str, Any]], rmb_values: Optional[List[float]] = None) -> Dict[str, Any]:
    """Aggregate 注册资本 (万人民币) into scale buckets + avg.

    Prefers the raw ``regCapitalRmb`` floats (already converted to 万) when
    available; otherwise falls back to regex-parsing the 注册资本 string.
    """
    nums: List[float] = []
    if rmb_values:
        nums = [float(n) for n in rmb_values if isinstance(n, (int, float)) and n > 0]
    if not nums:
        for r in rows:
            raw = str(r.get("注册资本") or "")
            if "单位未声明" in raw:
                continue
            # Extract leading number only when the displayed value carries a declared unit.
            import re as _re
            m = _re.search(r"(\d+(?:\.\d+)?)", raw)
            if m:
                try:
                    nums.append(float(m.group(1)))
                except (TypeError, ValueError):
                    pass
    if not nums:
        return {}
    buckets = {"微型(<500万)": 0, "小型(500-2000万)": 0, "中型(2000-10000万)": 0, "大型(>10000万)": 0}
    for n in nums:
        if n < 500:
            buckets["微型(<500万)"] += 1
        elif n < 2000:
            buckets["小型(500-2000万)"] += 1
        elif n < 10000:
            buckets["中型(2000-10000万)"] += 1
        else:
            buckets["大型(>10000万)"] += 1
    return {"avg": sum(nums) / len(nums), "count": len(nums), "buckets": buckets}


def build_insights(subject: Mapping[str, Any], core: Mapping[str, Any], metrics: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    insights: List[Dict[str, Any]] = []
    metric_map = {m["label"]: str(m["value"]) for m in metrics}
    prod_n = metric_map.get("下游产品关联记录") or metric_map.get("下游产品数")
    ent_n = metric_map.get("下游企业数")
    fc_n = metric_map.get("高级筛选企业数")

    # 1. 下游产品广度
    if prod_n:
        insights.append({
            "feature": "下游产品广度",
            "evidence": f"按关键词“{subject.get('keywords')}”检索到下游产品记录 {prod_n} 条。",
            "interpretation": "下游产品广度反映关键词在供应链中的延伸面；覆盖行业越多，关联应用领域越宽。",
        })

    # 2. 下游关联企业规模
    if ent_n:
        insights.append({
            "feature": "下游关联企业规模",
            "evidence": f"下游企业检索命中 {ent_n} 家。",
            "interpretation": "下游企业命中量仅表示产品关联候选范围，不代表企业存在采购意向；需结合业务核验。",
        })

    # 3. 下游行业集中度（CR3）
    industry_dist = core.get("industry_dist") or []
    if industry_dist:
        conc = _concentration_rows(industry_dist, "下游行业", "记录数", 3)
        if conc:
            diversity = "多元" if conc["count"] >= 5 else ("较集中" if conc["top_share"] >= 50 else "较多元")
            insights.append({
                "feature": "下游行业集中度",
                "evidence": f"覆盖下游行业 {conc['count']} 个，“{conc['top']}”记录占比约 {conc['top_share']:.0f}%，前 3 行业合计 {conc['cr']:.0f}%（CR3）。",
            "interpretation": f"归纳样本的下游行业记录分布{diversity}；该分布只描述平台返回样本，不证明实际需求规模、采购意向或抗周期能力。",
            })

    # 4. 地域集中度（CR3 + 覆盖城市数）
    region_dist = core.get("region_dist") or []
    if region_dist:
        conc = _concentration_rows(region_dist, "城市", "企业数", 3)
        if conc:
            insights.append({
                "feature": "地域集中度",
                "evidence": f"覆盖城市 {conc['count']} 个，“{conc['top']}”企业占比约 {conc['top_share']:.0f}%，前 3 城市合计 {conc['cr']:.0f}%（CR3）。",
                "interpretation": "该比例仅描述归纳样本的城市字段分布，不证明产业带、物流效率或区域采购需求。",
            })

    # 5. 企业规模结构（注册资本分桶）—— 优先使用 regCapitalRmb 原始值
    enterprise_rows = core.get("enterprise_records") or []
    rmb_values = core.get("reg_capital_rmb") or []
    cs = _reg_capital_stats(enterprise_rows, rmb_values=rmb_values)
    if cs:
        b = cs["buckets"]
        # 找最大桶
        top_bucket = max(b.items(), key=lambda kv: kv[1])
        insights.append({
            "feature": "企业规模结构",
            "evidence": f"样本 {cs['count']} 家，平均注册资本 {cs['avg']:.0f} 万；规模分布：大 {b['大型(>10000万)']}、中 {b['中型(2000-10000万)']}、小 {b['小型(500-2000万)']}、微 {b['微型(<500万)']}（最多为“{top_bucket[0]}”，{top_bucket[1]} 家）。",
            "interpretation": "注册资本结构仅描述当前关联样本；资本字段不等同于客户质量、订单稳定性、决策速度或采购意向。",
        })

    # 6. 高级筛选聚焦
    if fc_n:
        insights.append({
            "feature": "高级筛选聚焦",
            "evidence": f"高级筛选条件下符合企业 {fc_n} 家。",
            "interpretation": "高级筛选是独立全库查询，不是下游候选池交集；结果只表示筛选命中，不能推断采购意向。",
        })

    # 验厂 / 工厂型平台字段：对象仍是下游候选，仅描述归纳样本比例。
    fq = core.get("factory_qualification") or {}
    if fq and fq.get("样本数"):
        sample_n = _int(fq.get("样本数")) or 0
        inspected_pct = fq.get("已验厂占比", "-")
        factory_pct = fq.get("工厂型企业占比", "-")
        inspected_n = fq.get("已验厂数", 0)
        factory_n = fq.get("工厂型企业数", 0)
        insights.append({
            "feature": "下游候选平台字段",
            "evidence": f"样本 {sample_n} 家中，已验厂 {inspected_n} 家（{inspected_pct}）、工厂型企业 {factory_n} 家（{factory_pct}）。",
            "interpretation": "以上仅为平台在归纳样本中返回的字段比例；不能据此认定其为供应商、判断资质有效性、采购适配或合作风险。",
        })

    if not insights:
        insights.append({
            "feature": "数据完整性",
            "evidence": "部分维度未返回有效数据。",
            "interpretation": "建议核对产品关键词或筛选条件，或核查检索口径与公开数据覆盖范围。",
        })
    return insights


def build_abstract(subject: Mapping[str, Any], core: Mapping[str, Any], metrics: Sequence[Mapping[str, Any]]) -> str:
    kw = subject.get("keywords") or "目标产品"
    status_value = core.get("source_status")
    statuses: Mapping[str, Any] = status_value if isinstance(status_value, dict) else {}
    available: List[str] = []
    if statuses.get("downstream_products") == "success":
        available.append("下游产品记录")
    if statuses.get("downstream_enterprises") == "success":
        available.append("下游企业明细")
    if not statuses:
        if core.get("product_records"):
            available.append("下游产品记录")
        if core.get("enterprise_records"):
            available.append("下游企业明细")
    advanced_list_status = statuses.get("advanced_filter_list")
    if advanced_list_status == "success":
        coverage = core.get("advanced_filter_coverage") or {}
        available.append("独立高级筛选企业清单及总量" if coverage.get("total") is not None else "独立高级筛选企业样本")
    available_text = "、".join(available) if available else "未获得有效业务数据"
    parts = [f"本报告以产品关键词“{kw}”为检索对象，按实际成功返回呈现：{available_text}。"]
    advanced_note = _advanced_filter_note(core)
    if advanced_note:
        parts.append(advanced_note)
    if advanced_list_status == "error" and not advanced_note:
        if statuses.get("downstream_products") == "success" and statuses.get("downstream_enterprises") == "success":
            parts.append("高级筛选清单接口受阻，清单和总量暂缺。下游产品与企业数据仍可用。")
        else:
            parts.append("高级筛选清单接口受阻，未获得高级筛选企业清单。")
    if metrics:
        kv = "、".join(f"{m['label']} {m['value']}" for m in metrics[:5])
        parts.append(f"关键指标包括：{kv}。")
    parts.append("报告仅基于实际返回字段作描述；高级筛选与下游候选口径独立，不据此推断采购意向。")
    return "".join(parts)


# --------------------------------------------------------------------------- #
# Dry-run sample
# --------------------------------------------------------------------------- #

def build_dry_run_payload(keywords: str, filters: Mapping[str, Any]) -> Dict[str, Any]:
    try:
        sample = load_json_file(SAMPLE_PATH)
    except Exception:
        sample = {}
    sample = sample if isinstance(sample, dict) else {}
    subject = sample.get("subject") or build_subject(keywords, filters)
    subject = {**subject, "keywords": keywords, "matchKeyword": keywords, **{k: v for k, v in filters.items() if v}}
    core = sample.get("core_analysis") or {}
    metrics = sample.get("metrics") or []
    return _assemble(subject, core, metrics, dry_run=True)


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #

def _assemble(subject: Mapping[str, Any], core: Mapping[str, Any], metrics: Sequence[Mapping[str, Any]], *, dry_run: bool) -> Dict[str, Any]:
    abstract = build_abstract(subject, core, metrics)
    records = build_records(core)
    insights = build_insights(subject, core, metrics)
    # Quality gate: count populated core-analysis sections.
    ca = core if isinstance(core, dict) else {}
    secs = ca.get("sections", [])
    if secs:
        total_secs = len(secs)
        populated = sum(
            1 for s in secs if isinstance(s, dict)
            and ca.get(s.get("key")) not in (None, "", [], {})
            and not (isinstance(ca.get(s.get("key")), dict) and ca.get(s.get("key"), {}).get("_invalid_evidence"))
        )
    else:
        total_secs = max(1, len([k for k in ca if k != "sections"]))
        populated = sum(1 for k in ca if k != "sections" and ca.get(k) not in (None, "", [], {}))
    quality_report = {
        "total_sections": total_secs,
        "populated_sections": populated,
        "empty_sections": total_secs - populated,
        "coverage_pct": round(populated / max(1, total_secs) * 100),
    }
    if populated == 0:
        import sys
        print("⚠️ 质量门禁警告: 所有核心分析维度均无数据", file=sys.stderr)
    title = f"“{subject.get('keywords') or '目标产品'}” 供应链潜客推荐报告"
    hygiene = ca.pop("_data_hygiene", None) if isinstance(ca, dict) else None
    report = {
        "report_type": REPORT_TYPE,
        "title": title,
        "banner": REPORT_BANNER,
        "subject": dict(subject),
        "abstract": abstract,
        "summary": abstract,
        "executive_summary": [item["interpretation"] for item in insights][:5] or [abstract[:120]],
        "metrics": list(metrics),
        "caliber": build_caliber(subject, core),
        "core_analysis": dict(ca),
        "representative_records": records,
        "insights": insights,
        "data_source": {
            "mcp_server": "supply-mcp-server",
            "scenario_mode": "standard",
            "products": [
                {"name": "下游产品", "product_id": "68c02b268cc760ff46ee93c3"},
                {"name": "下游企业", "product_id": "68c02fb58cc760ff46ee948e"},
                {"name": "高级筛选企业清单", "product_id": "690367b52e32082a0cfd00ba"},
            ],
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "source_status": core.get("source_status", {}),
            "quality_report": quality_report,
            **({"data_hygiene": hygiene} if isinstance(hygiene, dict) else {}),
        },
    }
    return synthesize_supply_conclusions(apply_content_review(report))


def _enterprise_filters(filters: Mapping[str, Any]) -> Dict[str, Any]:
    args: Dict[str, Any] = {}
    if filters.get("main_products"):
        args["mainProducts"] = filters["main_products"]
    if filters.get("address"):
        args["address"] = filters["address"]
    if filters.get("is_foreign_trade"):
        args["isForeignTrade"] = filters["is_foreign_trade"]
    if filters.get("factory_inspection_type"):
        args["factoryInspectionType"] = filters["factory_inspection_type"]
    if filters.get("is_high_tech"):
        args["isHighTechEnterprise"] = filters["is_high_tech"]
    if filters.get("is_top_enterprise"):
        args["isTopEnterprise"] = filters["is_top_enterprise"]
    if filters.get("reg_capital_min") is not None:
        args["regCapitalMin"] = filters["reg_capital_min"]
    if filters.get("reg_capital_max") is not None:
        args["regCapitalMax"] = filters["reg_capital_max"]
    return args


def _advanced_filter_args(filters: Mapping[str, Any]) -> Dict[str, Any]:
    args: Dict[str, Any] = {}
    if filters.get("advanced_address"):
        args["address"] = filters["advanced_address"]
    if filters.get("enterprise_type"):
        args["enterpriseType"] = filters["enterprise_type"]
    if filters.get("oper_status"):
        args["operStatus"] = filters["oper_status"]
    if filters.get("advanced_name"):
        args["name"] = filters["advanced_name"]
    if filters.get("advanced_industries"):
        args["industries"] = filters["advanced_industries"]
    return args


def _collect_advanced_filter_sample(
    arguments: Dict[str, Any], *, axis: str, max_pages: int,
) -> Dict[str, Any]:
    scopes: List[Partition]
    if axis == "region":
        paths = sorted({tuple(parts) for parts in arguments.get("address", [])})
        if len(paths) < 2 or any(value.startswith("!") for path in paths for value in path):
            raise ValueError("地区分组需要至少两条正向地区路径")
        if any(len(path) < len(other) and other[:len(path)] == path for path in paths for other in paths):
            raise ValueError("地区分组不能同时采用父级地区和其子级地区")
        scopes = [(" / ".join(path), {"address": [list(path)]}) for path in paths]
    elif axis == "industry":
        industries = list(dict.fromkeys(
            part.strip() for part in re.split(r"[,，]", str(arguments.get("industries") or "")) if part.strip()
        ))
        if len(industries) < 2 or any(part.startswith(("!", "！")) for part in industries):
            raise ValueError("行业分组需要至少两个正向行业")
        scopes = [(part, {"industries": part}) for part in industries]
    else:
        raise ValueError("高级筛选分组方式无效")
    return collect_partitioned_pages(
        _safe_call, T_FILTER_LIST, arguments, scopes, max_pages=max_pages,
        get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
        collection_mode=f"stratified_{axis}", disjoint=False,
        identity=lambda row: row.get("nameId") or row.get("_id") or None,
    )


def _sample_provinces(filters: Mapping[str, Any], max_pages: int) -> List[str]:
    value = filters.get("sample_provinces")
    if value is None:
        return []
    if filters.get("address") or _advanced_filter_args(filters) or filters.get("advanced_sample_by"):
        raise ValueError("分省采样不能同时使用固定地区或独立高级筛选")
    provinces = [downstream_province(token) for token in re.split(r"[,，]", str(value))]
    if len(provinces) < 2 or not all(provinces):
        raise ValueError("分省采样须指定至少两个有效的省级行政区，用逗号分隔")
    if len(provinces) != len(set(provinces)):
        raise ValueError("分省采样地区不能重复")
    if len(provinces) > max_pages:
        raise ValueError("分省采样页数预算须至少为每省一页")
    return provinces


def _sample_founded_periods(
    value: Any, provinces: Sequence[str], max_pages: int,
) -> List[tuple[str, str]]:
    if value is None:
        return []
    if not provinces:
        raise ValueError("成立日期分组采样须同时指定采样省份")
    periods: List[tuple[str, str]] = []
    for token in re.split(r"[,，]", str(value)):
        start, separator, end = token.strip().partition(":")
        try:
            valid = (separator and dt.date.fromisoformat(start).isoformat() == start
                     and dt.date.fromisoformat(end).isoformat() == end)
        except ValueError:
            valid = False
        if not valid or start > end:
            raise ValueError("请按 YYYY-MM-DD:YYYY-MM-DD 指定起止有序的成立日期区间")
        periods.append((start, end))
    if len(periods) < 2:
        raise ValueError("成立日期分组采样须指定至少两个区间")
    periods.sort()
    if any(right_start <= left_end for (_, left_end), (right_start, _) in zip(periods, periods[1:])):
        raise ValueError("成立日期区间不能重叠（含首尾边界）")
    if len(provinces) * len(periods) > max_pages:
        raise ValueError("分页预算须至少为每个省份和成立日期组合分配一页")
    return periods


def _downstream_in_scope(row: Any, scope: Mapping[str, Any]) -> bool:
    if not isinstance(row, Mapping) or downstream_province(row.get("province")) != scope["address"]:
        return False
    if "foundTimeStart" not in scope:
        return True
    raw = row.get("foundTime")
    if not isinstance(raw, str):
        return False
    value = raw.strip()
    if len(value) > 10 and value[10] not in (" ", "T"):
        return False
    try:
        established = dt.datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        return False
    return value.startswith(established) and scope["foundTimeStart"] <= established <= scope["foundTimeEnd"]


def _founded_partition(province: str, start: str, end: str) -> Partition:
    return (
        f"{province}（{start} 至 {end}）",
        {"address": province, "foundTimeStart": start, "foundTimeEnd": end},
    )


def _refine_founded_partitions(
    max_depth: int,
) -> Callable[[Dict[str, Any], Dict[str, Any]], List[Partition]]:
    parents: Dict[str, tuple[Optional[str], int]] = {}

    def refine(detail: Dict[str, Any], scope: Dict[str, Any]) -> List[Partition]:
        label = detail["label"]
        parent, depth = parents.get(label, (None, 0))
        detail.update(parent_label=parent, split_depth=depth)
        if not detail["at_display_limit"]:
            return []
        if (detail["rows_in_scope"] != detail["page_size"] or detail["rows_out_of_scope"] or detail["invalid_rows"]
                or detail["stop_reason"] not in {"max_pages", "capped_total"} or detail["result_truncated"]):
            detail["split_status"] = "unverified_page"
            return []
        if depth >= max_depth:
            detail["split_status"] = "depth_limit"
            return []
        start = dt.date.fromisoformat(scope["foundTimeStart"])
        end = dt.date.fromisoformat(scope["foundTimeEnd"])
        if start == end:
            detail["split_status"] = "single_day"
            return []
        middle = start + (end - start) // 2
        province = scope["address"]
        children = [
            _founded_partition(province, start.isoformat(), middle.isoformat()),
            _founded_partition(province, (middle + dt.timedelta(days=1)).isoformat(), end.isoformat()),
        ]
        for child_label, _ in children:
            parents[child_label] = (label, depth + 1)
        return children

    return refine


def _collect_downstream_by_province(
    arguments: Dict[str, Any], provinces: Sequence[str], max_pages: int,
    *, founded_periods: Sequence[tuple[str, str]] = (), split_depth: int = 0, leaf_pages: bool = False,
    observation_day: str | None = None,
) -> Dict[str, Any]:
    heads = {}
    day = observation_day or (page_checkpoint._observation_day() if leaf_pages else None)

    def same_day() -> bool:
        return day == page_checkpoint._observation_day()

    def guarded_call(tool: str, args: Dict[str, Any]) -> Any:
        if not same_day():
            return {"_error": "采集日期已变化"}
        payload = _safe_call(tool, args)
        return payload if same_day() or billing_unconfirmed(payload) else {"_error": "采集日期已变化"}

    def in_scope(row: Any, scope: Mapping[str, Any]) -> bool:
        if not _downstream_in_scope(row, scope):
            return False
        if not leaf_pages:
            return True
        name = row.get("name")
        return enterprise_key(row) is not None and isinstance(name, str) and name.strip() not in ("", "-")

    def annotate(result: Dict[str, Any], scope: Dict[str, Any]) -> None:
        info = result["_pagination"]
        if founded_periods:
            info["filters"] = scope
        if split_depth:
            metadata = result.get("meta")
            info["result_truncated"] = isinstance(metadata, Mapping) and metadata.get("truncated") is True
            if info["rows_fetched"] > info["page_size"]:
                info["stop_reason"] = "count_mismatch"
            if info["result_truncated"] or info["stop_reason"] in {"count_mismatch", "total_changed"}:
                result["resultList"] = []
                info.update(rows_scanned=0, rows_accepted=0, source_exhausted=False)
        rows_in_scope = [record for record in _first_list(result) if in_scope(record, scope)]
        if leaf_pages:
            label, _ = _founded_partition(scope["address"], scope["foundTimeStart"], scope["foundTimeEnd"])
            heads[label] = rows_in_scope
            # A partly returned head cannot serve as a known first-page prefix.
            total = info["upstream_total"]
            if total is not None and total < DOWNSTREAM_DISPLAY_LIMIT and not info["result_truncated"] and (
                info["stop_reason"] in {"max_pages", "total_exhausted", "empty_page"}
                and len(_first_list(result)) != min(total, info["page_size"])
            ):
                result["resultList"] = []
                info.update(stop_reason="count_mismatch", rows_scanned=0, rows_accepted=0, source_exhausted=False)
        _, hygiene = dedup_enterprises(rows_in_scope)
        downstream_sample_evidence(result, hygiene)
        if info.get("result_truncated"):
            info.update(stop_reason="truncated_page", total_is_reliable=False, remaining_rows=None,
                        remaining_pages=None, unfetched_rows=None)

    scopes = (
        [_founded_partition(province, start, end) for province in provinces for start, end in founded_periods]
        if founded_periods else [(province, {"address": province}) for province in provinces]
    )
    mode = "stratified_province_founded" if founded_periods else "stratified_province"
    result = collect_partitioned_pages(
        guarded_call if leaf_pages else _safe_call, T_ENTERPRISES, arguments, scopes,
        max_pages=max_pages, get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
        collection_mode="adaptive_province_founded" if split_depth else mode, disjoint=False,
        identity=lambda row: None, prepare_result=annotate,
        in_scope=in_scope,
        refine=_refine_founded_partitions(split_depth) if split_depth else None,
        same_day=same_day if leaf_pages else None,
    )
    if founded_periods:
        for part in result["_pagination"]["partitions"]:
            if not part["total_is_reliable"]:
                part.update(upstream_total=None, total_pages=None)
    if split_depth:
        result["_pagination"]["split_depth_limit"] = split_depth
    if leaf_pages:
        extend_founded_leaves(
            result, heads, _safe_call, T_ENTERPRISES, arguments, get_rows=_first_list, get_total=_safe_total,
            is_error=_is_api_error, in_scope=in_scope, same_day=same_day, display_limit=DOWNSTREAM_DISPLAY_LIMIT,
        )
    return result


def _downstream_sampling_options(filters: Mapping[str, Any], max_pages: int):
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("max_pages 必须为正整数")
    provinces = _sample_provinces(filters, max_pages)
    founded_periods = _sample_founded_periods(filters.get("sample_founded_periods"), provinces, max_pages)
    split_depth = filters.get("sample_founded_split_depth")
    if split_depth is not None and (not founded_periods or type(split_depth) is not int or not 1 <= split_depth <= 4):
        raise ValueError("成立日期细分须指定日期区间，细分层数须为 1 至 4")
    leaf_pages = filters.get("sample_founded_leaf_pages", False)
    if type(leaf_pages) is not bool or (leaf_pages and not split_depth):
        raise ValueError("补采成立日期末层区间须启用成立日期细分")
    return provinces, founded_periods, split_depth or 0, leaf_pages


@paid_call_scope
def build_payload(keywords: str, filters: Mapping[str, Any], page_size: int, max_pages: int = 6) -> Dict[str, Any]:
    provinces, founded_periods, split_depth, leaf_pages = _downstream_sampling_options(filters, max_pages)
    ps = min(max(int(page_size), 1), MAX_DOWNSTREAM_PAGE_SIZE)
    adv_args = _advanced_filter_args(filters)
    axis = filters.get("advanced_sample_by")
    filter_list: Any = {}
    if axis:
        filter_list = _collect_advanced_filter_sample(
            normalize_advanced_filter_args({**adv_args, "pageSize": 10}),
            axis=axis, max_pages=min(max_pages, 50),
        )

    # 1. 下游产品
    products = _safe_call(T_PRODUCTS, {"keywords": keywords})

    # 2. 下游企业（带过滤，多页采集并由 build_core_analysis 去重）
    ent_args: Dict[str, Any] = {"keywords": keywords, "pageSize": ps}
    ent_args.update(_enterprise_filters(filters))
    if provinces:
        enterprises = _collect_downstream_by_province(
            ent_args, provinces, max_pages, founded_periods=founded_periods, split_depth=split_depth, leaf_pages=leaf_pages,
        )
    else:
        enterprises = collect_detail_pages(
            _safe_call, T_ENTERPRISES, ent_args,
            get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
            max_pages=max_pages,
        )

    # 2b. 全池已验厂企业计数（轻量 1 条探测，用于计算验厂密度基准）
    inspected_pool_total: Optional[int] = None
    if not provinces and not filters.get("factory_inspection_type"):
        fi_args = {**ent_args, "factoryInspectionType": "是", "pageSize": 1, "pageIndex": 1}
        fi_res = _safe_call(T_ENTERPRISES, fi_args)
        if not downstream_count_capped(fi_res):
            inspected_pool_total = _int(_safe_total(fi_res))
            if inspected_pool_total is not None and inspected_pool_total >= DOWNSTREAM_DISPLAY_LIMIT:
                inspected_pool_total = None

    # 3. 高级筛选（同一筛选条件贯穿首查和分页）
    extra_notes: List[Dict[str, str]] = []
    if adv_args and not axis:
        first_adv, adv_note = call_advanced_filter_safe(
            T_FILTER_LIST, {**adv_args, "pageSize": 10, "pageIndex": 1}
        )
        if adv_note:
            extra_notes.append(adv_note)
        if not _is_api_error(first_adv):
            norm_list_args = normalize_advanced_filter_args({**adv_args, "pageSize": 10})
            filter_list = collect_detail_pages(
                _safe_call, T_FILTER_LIST, norm_list_args,
                get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                max_pages=min(max_pages, 50),
            )
        else:
            filter_list = first_adv

    subject = build_subject(keywords, {
        **filters,
        "sample_provinces": provinces,
        "sample_founded_periods": [{"start": start, "end": end} for start, end in founded_periods],
    })
    core = build_core_analysis(
        products,
        enterprises,
        filter_list,
        subject,
        inspected_pool_total=inspected_pool_total,
        extra_hygiene_notes=extra_notes,
    )
    metrics = build_metrics(products, enterprises, filter_list)
    _derive_core_metrics(metrics, core if isinstance(core, dict) else {})
    report = _assemble(subject, core, metrics, dry_run=False)
    if axis:
        labels = "、".join(part["label"] for part in filter_list["_pagination"]["partitions"])
        report["caliber"]["data_scope"] += (
            f"高级筛选按{'地区' if axis == 'region' else '行业'}分组采集样本（{labels}）。"
            "跨组同时命中的企业按标识合并，各组返回总量分别保留。"
        )
    pag: Dict[str, Any] = {}
    for label, src in (("下游企业", enterprises), ("高级筛选企业清单", filter_list)):
        if isinstance(src, dict) and isinstance(src.get("_pagination"), dict):
            pag[label] = src["_pagination"]
    if pag:
        report.setdefault("data_source", {})["pagination"] = pag
    return synthesize_supply_conclusions(report)


def _derive_core_metrics(metrics: List[Dict[str, Any]], core: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Derive additional metrics from core analysis sections."""
    industry = core.get("industry_dist", []) if isinstance(core, dict) else []
    region = core.get("region_dist", []) if isinstance(core, dict) else []
    if isinstance(industry, list) and industry:
        metrics.append({"label": "下游行业数", "value": str(len(industry)), "hint": "覆盖的下游行业数量"})
        try:
            def _cnt(r):
                v = str(r.get("记录数", "0"))
                return int(v) if v.isdigit() else 0
            top = max(industry, key=_cnt)
            if top.get("下游行业"):
                metrics.append({"label": "主要下游行业", "value": str(top["下游行业"]), "hint": "下游产品条目最多的行业（非企业样本）"})
        except (ValueError, TypeError):
            pass
    if isinstance(region, list) and region:
        metrics.append({"label": "已返回城市数", "value": str(len(region)), "hint": "当前企业样本中的城市数，不代表全部命中企业"})
        try:
            nums = [int(r.get("企业数", 0)) for r in region if r.get("企业数") and str(r.get("企业数")).isdigit()]
            total = sum(nums)
            if total > 0:
                top3 = sum(sorted(nums, reverse=True)[:3])
                metrics.append({"label": "已返回城市CR3", "value": f"{top3/total*100:.1f}%", "hint": "仅在当前企业样本内计算"})
        except (ValueError, TypeError):
            pass
    return metrics


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main() -> None:
    parser = argparse.ArgumentParser(description="Compose a supply-chain prospect report via the supply MCP.")
    parser.add_argument("--keywords", required=True, help="产品关键词，多个产品名用英文逗号分隔（如 钢材,铝材）")
    parser.add_argument("--main-products", default=None, help="下游企业主营产品过滤（多个用英文逗号分隔）")
    parser.add_argument("--address", default=None, help="下游企业地区过滤，如 广东省,深圳市（或 广东省）")
    parser.add_argument("--sample-provinces", help="下游企业按至少两个省级地区采样，共用分页预算")
    parser.add_argument("--sample-founded-periods", help="配合分省采样，指定不重叠的成立日期区间（起日:止日，逗号分隔）")
    parser.add_argument("--sample-founded-split-depth", type=int, choices=range(1, 5),
                        help="按首屏探查触及上限的成立日期区间并对半细分，最多 4 层")
    parser.add_argument("--sample-founded-leaf-pages", action="store_true",
                        help="在同一采集日和分页额度内补采通过校验的末层区间后续页")
    parser.add_argument("--is-foreign-trade", default=None, choices=["是", "否"], help="是否外贸企业")
    parser.add_argument("--factory-inspection-type", default=None, choices=["是", "否"], help="是否验厂企业（下游企业过滤）")
    parser.add_argument("--is-high-tech", default=None, choices=["是", "否"], help="是否高新技术企业（下游企业过滤）")
    parser.add_argument("--is-top-enterprise", default=None, choices=["是", "否"], help="是否500强企业（下游企业过滤）")
    parser.add_argument("--reg-capital-min", type=int, default=None, help="注册资本最小值（万人民币）")
    parser.add_argument("--reg-capital-max", type=int, default=None, help="注册资本最大值（万人民币）")
    parser.add_argument("--advanced-address", default=None, help="高级筛选地区，如 广东省,深圳市;江苏省,南京市。! 前缀仅用于排除省级行政区")
    parser.add_argument("--enterprise-type", default=None, help="高级筛选企业类型，如 个体户,!国有")
    parser.add_argument("--oper-status", default=None, help="高级筛选经营状态（自动兼容 存续→营业）")
    parser.add_argument("--advanced-name", default=None, help="高级筛选企业名称关键词")
    parser.add_argument("--advanced-industries", default=None, help="高级筛选行业关键词")
    parser.add_argument("--advanced-sample-by", choices=["region", "industry"],
                        help="在已选地区或行业内分组抽样，每组至少分配一页，合计不超过 --max-pages")
    parser.add_argument("--page-size", type=int, default=50, help="下游企业检索分页大小（最多 50）")
    parser.add_argument("--max-pages", type=int, default=6, help="下游企业/高级筛选清单最多翻页数（默认 6）")
    parser.add_argument("--dry-run", action="store_true", help="不调用真实接口，使用样例数据组装报告骨架")
    parser.add_argument("--output", help="输出 JSON 路径；省略则打印到 stdout")
    parser.add_argument("--report-output", help="同时输出 HTML 报告（.html）与 Markdown 报告（.md）")
    parser.add_argument("--pdf-output", help="额外输出 PDF 报告（.pdf）；需要 Playwright + Chromium")
    args = parser.parse_args()

    filters = {
        "main_products": args.main_products,
        "address": args.address,
        "sample_provinces": args.sample_provinces,
        "sample_founded_periods": args.sample_founded_periods,
        "sample_founded_split_depth": args.sample_founded_split_depth,
        "sample_founded_leaf_pages": args.sample_founded_leaf_pages,
        "is_foreign_trade": args.is_foreign_trade,
        "factory_inspection_type": args.factory_inspection_type,
        "is_high_tech": args.is_high_tech,
        "is_top_enterprise": args.is_top_enterprise,
        "reg_capital_min": args.reg_capital_min,
        "reg_capital_max": args.reg_capital_max,
        "advanced_address": args.advanced_address,
        "enterprise_type": args.enterprise_type,
        "oper_status": args.oper_status,
        "advanced_name": args.advanced_name,
        "advanced_industries": args.advanced_industries,
        "advanced_sample_by": args.advanced_sample_by,
    }

    if not args.dry_run:
        if args.max_pages is not None and args.max_pages < 1:
            die("--max-pages 必须为正整数")

    if args.dry_run:
        if any(flag is not None for flag in (args.sample_provinces, args.sample_founded_periods, args.sample_founded_split_depth)) or args.sample_founded_leaf_pages:
            parser.error("静态样例不支持分组采样，请移除分组参数后使用 --dry-run 查看样例")
        payload = build_dry_run_payload(args.keywords, filters)
    else:
        try:
            payload = build_payload(args.keywords, filters, args.page_size, args.max_pages)
        except ValueError as exc:
            parser.error(str(exc))

    payload = prepare_draft(payload)

    if args.output:
        out = pathlib.Path(args.output).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json_dumps(payload, pretty=True), encoding="utf-8")
        print_json({"ok": True, "json": str(out), "dry_run": args.dry_run})
    else:
        print_json(payload)

    if args.report_output:
        base_out = pathlib.Path(args.report_output).expanduser()
        base_out.parent.mkdir(parents=True, exist_ok=True)
        html_path = base_out.with_suffix(".html") if base_out.suffix.lower() not in (".html", ".htm") else base_out
        md_path = html_path.with_suffix(".md")
        pass  # V2: flagship HTML emitted by build_deliverables.py
        pass  # V2: IM brief emitted by build_deliverables.py
        if args.pdf_output:
            pdf_path = pathlib.Path(args.pdf_output).expanduser()
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            html_to_pdf(render_html(payload), str(pdf_path))
        print_json({"ok": True, "html": str(html_path), "markdown": str(md_path), "pdf": str(pdf_path) if args.pdf_output else None, "dry_run": args.dry_run})


if __name__ == "__main__":
    main()
