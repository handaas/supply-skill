#!/usr/bin/env python3
"""Multi-scenario analytical models & schema adapters for supply-skill.

Provides:
  1. Shared parameter normalizer and safe caller for ``advanced_filter_*`` tools.
  2. Enterprise field normalization (confirmed RMB capital parser, founding age,
     ``factoryInspectionType``, ``isFactoryEnterprise``, ``factoryRecommendReason``
     structured parsing, and multi-page deduplication + data hygiene audit).
  3. Scenario 1 (`export_buyers`) — Foreign-trade downstream buyer stratification
     by factory inspection, manufacturing capability, provincial/city cluster,
     capital tier, founding age, and structured application rationale.
  4. Scenario 2 (`compare`) — Multi-material downstream application ecosystem
     benchmarking (industry/product trees, enterprise pool scale, foreign-trade
     ratio, inspected-factory density, provincial cluster overlap, and shared
     dual-material buyers).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from statistics import median
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from common import billing_unconfirmed
from common import attach_pagination, call_tool_once, collect_detail_pages, paid_call_scope
import mcp_client
from v2_visual_kit import sanitize_scope_copy

# --------------------------------------------------------------------------- #
# Scenario metadata & filename registry
# --------------------------------------------------------------------------- #

T_PRODUCTS = "supply_get_down_stream_products"
T_ENTERPRISES = "supply_get_down_stream_enterprises"
T_FILTER_COUNT = "advanced_filter_get_enterprise_count"
T_FILTER_LIST = "advanced_filter_get_enterprise_list"

MAX_DOWNSTREAM_PAGE_SIZE = 50
DOWNSTREAM_DISPLAY_LIMIT = 1_000
MAX_ADVANCED_PAGE_SIZE = 10

SCENARIO_META: Dict[str, Dict[str, str]] = {
    "standard": {
        "label": "产业链下游产品与候选客群挖掘",
        "html_prefix": "产业链下游拓客雷达看板",
        "xlsx_prefix": "产业链下游拓客台账",
        "docx_prefix": "产业链下游拓客分析专报",
        "brief_prefix": "产业链拓客速报",
        "cover_tag": "产业链下游拓客 · 专项分析报告",
    },
    "export_buyers": {
        "label": "外贸下游买家与验厂分层挖掘",
        "html_prefix": "外贸下游买家与验厂分层看板",
        "xlsx_prefix": "外贸下游买家跟进台账",
        "docx_prefix": "外贸下游买家与验厂分层专报",
        "brief_prefix": "外贸下游买家速报",
        "cover_tag": "外贸下游买家 · 验厂与产能分层专报",
    },
    "compare": {
        "label": "多材料下游应用生态横向对比",
        "html_prefix": "多材料下游生态对比看板",
        "xlsx_prefix": "多材料下游生态对比台账",
        "docx_prefix": "多材料下游应用生态对比专报",
        "brief_prefix": "多材料下游生态对比速报",
        "cover_tag": "多材料产业链生态 · 横向对比专报",
    },
}


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in SCENARIO_META:
        return raw
    if core.get("material_compare"):
        return "compare"
    if core.get("export_buyers"):
        return "export_buyers"
    return "standard"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["standard"]))


# --------------------------------------------------------------------------- #
# Advanced Filter Arguments and Error Handling
# --------------------------------------------------------------------------- #

_OPER_STATUS_ALIAS = {
    "存续": "营业",
    "在业": "营业",
    "在营": "营业",
    "在营（开业）": "营业",
    "在营(开业)": "营业",
    "开业": "营业",
    "正常": "营业",
    "正常经营": "营业",
    "存续（在营、开业、在册）": "营业",
    "迁出": "其他",
    "停业": "其他",
    "清算": "其他",
    "歇业": "其他",
    "撤销": "吊销",
}

_PROVINCE_NAMES = {
    **{name: name + "省" for name in (
        "河北 山西 辽宁 吉林 黑龙江 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 海南 四川 贵州 云南 陕西 甘肃 青海 台湾"
    ).split()},
    **{name: name + "市" for name in ("北京", "天津", "上海", "重庆")},
    "内蒙古": "内蒙古自治区", "广西": "广西壮族自治区", "西藏": "西藏自治区",
    "宁夏": "宁夏回族自治区", "新疆": "新疆维吾尔自治区",
    "香港": "香港特别行政区", "澳门": "澳门特别行政区",
}


class UnsupportedAddressExclusion(ValueError):
    """The region cannot be excluded without changing the requested coverage."""


def _split_tokens(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        out: List[str] = []
        for item in raw:
            out.extend(_split_tokens(item))
        return out
    parts = re.split(r"[,，;；、]+", str(raw).strip())
    return [p.strip() for p in parts if p.strip()]


def normalize_oper_status_tokens(raw: Any) -> List[str]:
    """Normalize known aliases while leaving unrecognized values for validation."""
    tokens = [raw.strip()] if isinstance(raw, str) and raw.strip() in _OPER_STATUS_ALIAS else _split_tokens(raw)
    normalized: List[str] = []
    for tok in tokens:
        neg = tok.startswith(("!", "！"))
        body = tok[1:].strip() if neg else tok
        mapped = _OPER_STATUS_ALIAS.get(body, body)
        final_tok = f"!{mapped}" if neg else mapped
        if final_tok not in normalized:
            normalized.append(final_tok)
    return normalized


def normalize_address_nested(raw: Any) -> List[List[str]]:
    """Accept explicit region paths or parse CLI semicolons and exclusion prefixes."""
    from_cli = isinstance(raw, str)
    if isinstance(raw, list) and raw and all(isinstance(group, list) for group in raw):
        groups = raw
    elif isinstance(raw, list) and raw and all(isinstance(part, str) for part in raw):
        groups = [raw]
    elif isinstance(raw, str):
        groups = [re.split(r"[,，/]", group) for group in re.split(r"[;；]", raw)]
    else:
        raise ValueError("高级筛选地区格式有误")
    normalized: List[List[str]] = []
    for group in groups:
        if not group or any(not isinstance(part, str) or not part.strip() for part in group):
            raise ValueError("高级筛选地区格式有误")
        path: List[str] = []
        for part in group:
            part = part.strip()
            # Older CLI inputs also use commas between adjacent cities.
            if from_cli and path and (
                part in _PROVINCE_NAMES
                or part.endswith(("省", "自治区", "特别行政区"))
                or (part.endswith("市") and path[-1].endswith("市"))
            ):
                normalized.append(path)
                path = []
            if part.startswith(("!", "！")):
                region = part[1:].strip()
                if not region or region.startswith(("!", "！")):
                    raise ValueError("高级筛选地区格式有误")
                if path and from_cli:
                    normalized.append(path)
                    path = []
                part = f"!{region}"
            path.append(part)
        normalized.append(path)
    if any(part.startswith("!") for path in normalized for part in path):
        if any(len(path) != 1 or not path[0].startswith("!") for path in normalized):
            raise UnsupportedAddressExclusion
        excluded = {_PROVINCE_NAMES.get(path[0][1:], path[0][1:]) for path in normalized}
        if not excluded < set(_PROVINCE_NAMES.values()):
            raise UnsupportedAddressExclusion
    return normalized


def normalize_advanced_filter_args(raw_args: Mapping[str, Any]) -> Dict[str, Any]:
    """Both advanced tools take nested address paths and a string for operStatus."""
    out: Dict[str, Any] = {}
    for key, val in raw_args.items():
        if val is None or val == "" or val == []:
            continue
        if key == "operStatus":
            toks = normalize_oper_status_tokens(val)
            if not toks:
                raise ValueError("高级筛选经营状态格式有误")
            out[key] = ",".join(toks)
        elif key == "address":
            out[key] = normalize_address_nested(val)
        elif key == "pageSize":
            try:
                out[key] = min(max(int(val), 1), MAX_ADVANCED_PAGE_SIZE)
            except (TypeError, ValueError):
                out[key] = MAX_ADVANCED_PAGE_SIZE
        elif key == "pageIndex":
            try:
                out[key] = max(int(val), 1)
            except (TypeError, ValueError):
                out[key] = 1
        else:
            out[key] = val
    return out


_FILTER_ERRORS = {
    "INVALID_ADDRESS": "高级筛选地区条件校验未通过",
    "UNSUPPORTED_ADDRESS_EXCLUSION": "地区排除仅支持单独排除部分省级行政区。请改用正向地区清单",
    "INVALID_OPER_STATUS": "高级筛选经营状态校验未通过",
    "INVALID_FILTER": "高级筛选条件校验未通过",
    "PARAMETER_ERROR": "高级筛选参数校验未通过",
    "BILLING_UNKNOWN": "查询状态待核",
}
_ERROR_SIGNALS = ("接口调用失败", "查询失败", "状态码：4", "状态码：5", "地址格式错误", "参数错误")


def is_api_error(value: Any) -> bool:
    """Detect upstream errors without treating an explicit zero count as an error."""
    if isinstance(value, dict):
        if value.get("_mcp_error") or value.get("_error") or value.get("isError") is True or value.get("error"):
            return True
        code = str(value.get("code") or "").upper()
        if code in _FILTER_ERRORS or code in {"API_ERROR", "21008"}:
            return True
        value = value.get("text") or value.get("message") or value.get("msgCN")
    return isinstance(value, str) and any(signal in value for signal in _ERROR_SIGNALS)


def safe_call_tool(tool: str, arguments: Mapping[str, Any]) -> Any:
    """Execute one request and return fixed diagnostics on failure."""
    args = dict(arguments)
    is_advanced = tool in (T_FILTER_COUNT, T_FILTER_LIST)
    if tool == T_ENTERPRISES and "pageSize" in args:
        try:
            args["pageSize"] = min(max(int(args["pageSize"]), 1), MAX_DOWNSTREAM_PAGE_SIZE)
        except (TypeError, ValueError):
            args["pageSize"] = MAX_DOWNSTREAM_PAGE_SIZE
    elif is_advanced:
        try:
            args = normalize_advanced_filter_args(args)
        except UnsupportedAddressExclusion:
            code = "UNSUPPORTED_ADDRESS_EXCLUSION"
            return {"_error": _FILTER_ERRORS[code], "code": code}
        except ValueError:
            return {"_error": _FILTER_ERRORS["INVALID_FILTER"], "code": "INVALID_FILTER"}
    try:
        res = call_tool_once(mcp_client.call_tool, tool, args)
        pending = billing_unconfirmed(res)
        if pending:
            return pending
    except Exception:
        return {"_error": "查询未完成"}
    if is_api_error(res):
        if isinstance(res, dict):
            code = str(res.get("code") or "").upper()
            message = res.get("error") or res.get("text") or res.get("message") or res.get("msgCN") or ""
        else:
            code, message = "", res
        if is_advanced and "地址格式错误" in str(message):
            code = "INVALID_ADDRESS"
        elif is_advanced and code == "21008":
            code = "PARAMETER_ERROR"
        if code in _FILTER_ERRORS:
            return {"_error": _FILTER_ERRORS[code], "code": code}
        return {"_error": "接口返回异常"}
    if is_advanced:
        has_total = isinstance(res, dict) and res.get("total") is not None
        has_list = isinstance(res, dict) and isinstance(res.get("resultList"), list)
        if not (has_total or (tool == T_FILTER_LIST and has_list)):
            return {"_error": "企业筛选返回格式异常"}
    return res


def call_advanced_filter_safe(
    tool_name: str, raw_args: Mapping[str, Any],
) -> Tuple[Dict[str, Any], Optional[Dict[str, str]]]:
    """Keep the requested scope when an advanced filter cannot be executed."""
    res = safe_call_tool(tool_name, raw_args)
    if isinstance(res, dict) and not is_api_error(res):
        return res, None
    error = res if isinstance(res, dict) else {"_error": "未取得高级筛选结果"}
    finding = _FILTER_ERRORS.get(error.get("code"), "未取得高级筛选结果")
    return error, {
        "问题类型": "高级筛选数据缺失",
        "发现情况": finding + "。",
        "处理方式": "保留原筛选范围与已取得的下游数据。高级筛选结果待补充。",
    }


# --------------------------------------------------------------------------- #
# Shared Data Parsing, Capital Discipline & Hygiene Helpers
# --------------------------------------------------------------------------- #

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


def _first_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        if is_api_error(value):
            return []
        for key in ("resultList", "list", "items", "data"):
            if isinstance(value.get(key), list):
                return value[key]
    return []


def _safe_total(value: Any) -> Optional[int]:
    if not isinstance(value, dict) or is_api_error(value):
        return None
    raw = value.get("total")
    try:
        return int(raw) if raw is not None and not isinstance(raw, bool) else None
    except (TypeError, ValueError):
        return None


def downstream_count_capped(value: Any) -> bool:
    meta = value.get("meta") if isinstance(value, dict) else None
    return isinstance(meta, dict) and (meta.get("totalCapped") is True or meta.get("limitReached") is True)


def display_limit_notices(report: Mapping[str, Any]) -> List[str]:
    """Summarize affected queries without adding together overlapping partitions."""
    notices = []
    for label, info in report.get("data_source", {}).get("pagination", {}).items():
        affected = sum(bool(p.get("limit_reached")) for p in info.get("partitions", []))
        if not affected and not info.get("limit_reached"):
            continue
        scope = f"{label}中有 {affected} 个分组" if affected else label
        notices.append(f"{scope}达到 {DOWNSTREAM_DISPLAY_LIMIT:,} 条总量显示上限，实际总量未知，按去重样本统计。")
    return notices


def downstream_province(value: Any) -> str:
    name = _text(value)
    name = _PROVINCE_NAMES.get(name, name)
    return name if name in _PROVINCE_NAMES.values() else ""


def _norm_province(raw: Any) -> str:
    s = _text(raw)
    if not s or s == "-":
        return "未披露"
    return s


def _norm_city(raw: Any) -> str:
    s = _text(raw)
    if not s or s == "-":
        return "未披露"
    return s


def _join_products(raw: Any, limit: int = 10) -> Tuple[str, List[str]]:
    items: List[str] = []
    if isinstance(raw, (list, tuple)):
        items = [_text(x) for x in raw if _text(x)]
    else:
        s = _text(raw)
        if s.startswith("[") and s.endswith("]"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    items = [_text(x) for x in parsed if _text(x)]
            except (ValueError, TypeError):
                pass
        elif s and s != "-":
            items = [p.strip() for p in re.split(r"[、,，;；]+", s) if p.strip()]
    deduped = list(dict.fromkeys(items))
    if not deduped:
        return "-", []
    shown = deduped[:limit]
    txt = "、".join(shown) + (f" 等{len(deduped)}项" if len(deduped) > limit else "")
    return txt, deduped


def _fmt_number_clean(num: float) -> str:
    """Format a number preserving meaningful digits without noisy trailing zeros."""
    try:
        d = Decimal(str(round(num, 4))).normalize()
        if d == d.to_integral():
            return f"{int(d):,}"
        s = format(d, "f")
        int_part, _, dec_part = s.partition(".")
        return f"{int(int_part):,}.{dec_part}"
    except (InvalidOperation, ValueError):
        return f"{num:g}"


def parse_capital_info(item: Mapping[str, Any]) -> Tuple[str, Optional[float], str]:
    """Parse registered capital cleanly respecting declared units.

    Returns ``(display_text, confirmed_wan_rmb_or_none, capital_tier_label)``.
    Only converts ``regCapitalRmb`` (yuan) to 万元 when ``regCapital.origin``
    explicitly declares ``万`` and its magnitude matches ``regCapital.value``
    (confirming yuan storage), avoiding unit guesswork.
    """
    reg = item.get("regCapital") if isinstance(item.get("regCapital"), Mapping) else {}
    origin = _text(reg.get("origin"))
    coin = _text(reg.get("coinType"))
    reg_val = reg.get("value")
    rmb_raw = item.get("regCapitalRmb")

    wan_rmb: Optional[float] = None
    display = "-"

    # Case 1: origin explicitly contains 万 (e.g. "620.000000万人民币", "50.000000万", "7736万元人民币")
    m_wan = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*万", origin)
    if m_wan:
        origin_wan = float(m_wan.group(1))
        coin_label = coin or ("人民币" if ("人民币" in origin or "元" in origin) else "")
        unit_suffix = f"万{coin_label}" if coin_label and not coin_label.startswith("万") else "万元"
        display = f"{_fmt_number_clean(origin_wan)}{unit_suffix}"
        # Confirm regCapitalRmb is in yuan: value ~= origin_wan * 10000
        if isinstance(rmb_raw, (int, float)) and rmb_raw > 0:
            if isinstance(reg_val, (int, float)) and reg_val > 0 and origin_wan > 0:
                ratio = reg_val / origin_wan
                if 8000 <= ratio <= 12000:
                    wan_rmb = float(rmb_raw) / 10000.0
            elif coin_label in ("人民币", "", "RMB"):
                ratio = float(rmb_raw) / origin_wan if origin_wan > 0 else 0
                if 8000 <= ratio <= 12000:
                    wan_rmb = float(rmb_raw) / 10000.0
        if wan_rmb is None and coin_label in ("人民币", "", "RMB") and origin_wan > 0:
            wan_rmb = origin_wan
    elif origin:
        # Origin exists without 万 (e.g. "500000元人民币" or raw string)
        m_yuan = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*元", origin)
        if m_yuan and "万" not in origin:
            val_y = float(m_yuan.group(1))
            if val_y > 0:
                wan_rmb = val_y / 10000.0
                display = f"{_fmt_number_clean(wan_rmb)}万元"
            else:
                display = origin
        else:
            display = origin
    elif isinstance(rmb_raw, (int, float)) and rmb_raw > 0:
        display = f"{_fmt_number_clean(float(rmb_raw))}（公开记录原值，单位未声明）"

    tier = capital_tier_label(wan_rmb)
    return display, wan_rmb, tier


def capital_tier_label(wan: Optional[float]) -> str:
    if wan is None or wan <= 0:
        return "未披露"
    if wan < 500:
        return "微型(<500万)"
    if wan < 2000:
        return "小型(500–2000万)"
    if wan < 10000:
        return "中型(2000–10000万)"
    return "大型(≥10000万)"


CAPITAL_TIER_ORDER = ("大型(≥10000万)", "中型(2000–10000万)", "小型(500–2000万)", "微型(<500万)", "未披露")
AGE_BRACKET_ORDER = ("10年以上", "5–10年", "3–5年", "3年以内", "未披露")


def compute_founding_age(found_time: Any, ref_date: Optional[dt.date] = None) -> Tuple[Optional[float], str]:
    s = _text(found_time)
    if not s or s == "-":
        return None, "未披露"
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if not m:
        m_y = re.match(r"(\d{4})", s)
        if not m_y:
            return None, "未披露"
        d_found = dt.date(int(m_y.group(1)), 7, 1)
    else:
        try:
            d_found = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None, "未披露"
    today = ref_date or dt.date.today()
    years = max(0.0, (today - d_found).days / 365.25)
    if years >= 10:
        bracket = "10年以上"
    elif years >= 5:
        bracket = "5–10年"
    elif years >= 3:
        bracket = "3–5年"
    else:
        bracket = "3年以内"
    return round(years, 1), bracket


def parse_recommend_reasons(raw_reason: Any) -> List[Dict[str, str]]:
    items = raw_reason if isinstance(raw_reason, list) else ([raw_reason] if isinstance(raw_reason, Mapping) else [])
    out: List[Dict[str, str]] = []
    for r in items:
        if isinstance(r, Mapping):
            hw = _text(r.get("headWord"))
            tw = _text(r.get("tailWord"))
            rs = _text(r.get("reason"))
            if hw or rs:
                out.append({"headWord": hw or "-", "tailWord": tw or "-", "reason": rs or "-"})
        elif _text(r):
            out.append({"headWord": "-", "tailWord": "-", "reason": _text(r)})
    return out


def extract_structured_enterprise(item: Mapping[str, Any], *, ref_date: Optional[dt.date] = None) -> Dict[str, Any]:
    name = _text(item.get("name")) or "-"
    ent_id = _text(item.get("enterpriseId") or item.get("_id"))
    prov = _norm_province(item.get("province"))
    city = _norm_city(item.get("city"))
    if prov != "未披露" and city != "未披露" and prov != city:
        region = f"{prov}·{city}"
    elif city != "未披露":
        region = city
    elif prov != "未披露":
        region = prov
    else:
        region = "-"
    addr_val = _text(item.get("addressValue")) or "-"
    prod_str, prod_list = _join_products(item.get("mainProducts"), limit=10)
    cap_display, cap_wan, cap_tier = parse_capital_info(item)
    found_time = _text(item.get("foundTime")) or "-"
    age_years, age_bracket = compute_founding_age(found_time, ref_date=ref_date)

    fi_raw = _text(item.get("factoryInspectionType"))
    is_inspected = fi_raw == "已验厂"
    inspection_label = "已验厂" if is_inspected else ("未验厂" if fi_raw else "未披露")

    fe_raw = _text(item.get("isFactoryEnterprise"))
    is_factory = fe_raw == "是"
    factory_label = "工厂型" if is_factory else ("非工厂型" if fe_raw == "否" else "未披露")

    reasons = parse_recommend_reasons(item.get("factoryRecommendReason"))
    first_hw = reasons[0]["headWord"] if reasons else "-"
    first_tw = reasons[0]["tailWord"] if reasons else "-"
    first_reason = reasons[0]["reason"] if reasons else "-"
    has_reason = bool(reasons and first_reason not in ("", "-"))

    # Actionable BD priority tier (deterministic, evidence-backed)
    if is_inspected and is_factory:
        priority = "A级优先（已验厂工厂）"
    elif is_factory and has_reason and ((cap_wan is not None and cap_wan >= 1000) or (age_years is not None and age_years >= 10)):
        priority = "B级重点（规模/资深工厂+强关联）"
    elif is_factory and has_reason:
        priority = "B级重点（工厂+明确关联）"
    else:
        priority = "C级常规（标准候选）"

    return {
        "enterprise_id": ent_id,
        "name": name,
        "province": prov,
        "city": city,
        "region": region,
        "address_value": addr_val,
        "main_products": prod_str,
        "main_products_list": prod_list,
        "capital_display": cap_display,
        "capital_wan": cap_wan,
        "capital_tier": cap_tier,
        "found_time": found_time,
        "age_years": age_years,
        "age_bracket": age_bracket,
        "factory_inspection_raw": fi_raw or "-",
        "is_inspected": is_inspected,
        "inspection_label": inspection_label,
        "is_factory_raw": fe_raw or "-",
        "is_factory": is_factory,
        "factory_label": factory_label,
        "recommend_items": reasons,
        "downstream_product": first_hw,
        "upstream_keyword": first_tw,
        "recommend_reason": first_reason,
        "has_reason": has_reason,
        "priority": priority,
    }


def dedup_enterprises(
    raw_items: Sequence[Mapping[str, Any]],
    *,
    dataset_label: str = "下游候选企业",
    ref_date: Optional[dt.date] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Normalize and deduplicate raw enterprise rows while capturing transparent hygiene metrics."""
    raw_count = len(raw_items)
    seen_keys: set[str] = set()
    clean: List[Dict[str, Any]] = []
    dedup_removed = 0
    invalid_rows = 0
    missing_reason = 0
    undeclared_cap = 0
    missing_region = 0

    for item in raw_items:
        if not isinstance(item, Mapping):
            invalid_rows += 1
            continue
        rec = extract_structured_enterprise(item, ref_date=ref_date)
        if rec["name"] == "-":
            invalid_rows += 1
            continue
        key = rec["enterprise_id"] or re.sub(r"\s+", "", rec["name"]).lower()
        if key in seen_keys:
            dedup_removed += 1
            continue
        seen_keys.add(key)
        if not rec["has_reason"]:
            missing_reason += 1
        if rec["capital_wan"] is None:
            undeclared_cap += 1
        if rec["province"] == "未披露" and rec["city"] == "未披露":
            missing_region += 1
        clean.append(rec)

    findings: List[Dict[str, str]] = []
    anomaly_count = 0
    if dedup_removed > 0:
        findings.append({
            "问题类型": f"{dataset_label}跨页重复记录去重",
            "发现情况": f"在多页采集的 {raw_count} 条原始记录中检出 {dedup_removed} 条重复主体记录。",
            "处理方式": f"已按企业唯一标识与标准化名称自动去重，保留 {len(clean)} 家唯一有效主体进入统计与台账。",
        })
    if invalid_rows:
        anomaly_count += invalid_rows
        findings.append({
            "问题类型": f"{dataset_label}主体标识不足",
            "发现情况": f"有 {invalid_rows} 条记录缺少可展示的企业名称或记录无效。",
            "处理方式": "从企业统计与台账中剔除，单独保留异常条数。",
        })
    if missing_reason > 0:
        anomaly_count += missing_reason
        findings.append({
            "问题类型": f"{dataset_label}关联理由空缺标注",
            "发现情况": f"{dataset_label}去重后的 {len(clean)} 家唯一主体中有 {missing_reason} 家未返回结构化应用关联理由（占比约 {missing_reason / max(1, len(clean)) * 100:.1f}%）。",
            "处理方式": "保留企业完整主营产品与工商属性记录，在台账与优先级分层中以「-」客观标明，不补造应用理由。",
        })
    if undeclared_cap > 0:
        anomaly_count += undeclared_cap
        findings.append({
            "问题类型": f"{dataset_label}注册资本单位与空值校准",
            "发现情况": f"{dataset_label}样本中检出 {undeclared_cap} 家企业注册资本缺失或未明确声明币种/单位。",
            "处理方式": "已严格依据原始币种与单位字段换算已确认的万元人民币口径；未确认记录单列「未披露」，不纳入资本均值与分档统计。",
        })
    if missing_region > 0:
        anomaly_count += missing_region
        findings.append({
            "问题类型": f"{dataset_label}省市地域字段缺失隔离",
            "发现情况": f"{dataset_label}样本中检出 {missing_region} 家企业省市字段均未披露。",
            "处理方式": "在地域聚合中归入「未披露」或单列说明，不干扰核心省市集中度计算。",
        })
    if not findings:
        findings.append({
            "问题类型": f"{dataset_label}全量字段核查通过",
            "发现情况": f"本次共核查 {raw_count} 条记录，去重后 {len(clean)} 家唯一主体，省市、注册资本与关联字段均完整有效。",
            "处理方式": "已完成统一格式归一化与字段校验，直接进入分层建模与图表渲染。",
        })

    summary_text = (
        f"共核查{dataset_label}原始记录 {raw_count} 条，去重归并 {dedup_removed} 条，"
        f"清洗保留 {len(clean)} 家唯一主体；标注缺失/待确认字段 {anomaly_count} 处。"
    )
    audit = {
        "raw_count": raw_count,
        "clean_count": len(clean),
        "dedup_removed": dedup_removed,
        "invalid_rows": invalid_rows,
        "anomaly_count": anomaly_count,
        "findings_and_actions": findings,
        "summary_text": summary_text,
    }
    return clean, audit


def downstream_sample_evidence(payload: Any, hygiene: Mapping[str, Any]) -> Dict[str, Any]:
    """Separate disclosed record counts from identified enterprises."""
    pagination = payload.get("_pagination") if isinstance(payload, dict) else None
    total = _safe_total(payload)
    reason = pagination.get("stop_reason") if isinstance(pagination, dict) else None
    short_gap = False
    if isinstance(pagination, dict) and (sampled := pagination.get("sampled_pages")):
        short_gap = any(page < sampled[-1] for page in pagination.get("short_pages", []))
    at_limit = (total is not None and total >= DOWNSTREAM_DISPLAY_LIMIT) or reason == "capped_total" or downstream_count_capped(payload)
    count_mismatch = bool(hygiene["dedup_removed"] or hygiene["invalid_rows"])
    reliable_total = total is not None and not (at_limit or count_mismatch or short_gap or reason in {
        "billing_unconfirmed", "checkpoint_interrupted", "count_mismatch", "error",
        "repeated_page", "total_changed", "missing_total",
    })
    evidence = {
        "upstream_display_total": total,
        "reliable_total": reliable_total,
        "at_display_limit": at_limit,
        "raw_rows": hygiene["raw_count"],
        "unique_enterprises": hygiene["clean_count"],
        "duplicate_rows": hygiene["dedup_removed"],
        "invalid_rows": hygiene["invalid_rows"],
        "short_page_gap": short_gap,
    }
    if isinstance(pagination, dict):
        if at_limit:
            pagination.update(display_limit=DOWNSTREAM_DISPLAY_LIMIT, limit_reached=True, visible_total=total)
        pagination.update(
            upstream_display_total=total, at_display_limit=at_limit,
            total_is_reliable=reliable_total,
            rows_unique=evidence["unique_enterprises"],
            duplicate_rows=evidence["duplicate_rows"], invalid_rows=evidence["invalid_rows"],
        )
        if not reliable_total and reason not in {"confirmed_empty", "total_changed"}:
            pagination.update(
                source_exhausted=False, remaining_rows=None, unfetched_rows=None, remaining_pages=None,
            )
            if reason == "total_exhausted":
                pagination["stop_reason"] = (
                    "capped_total" if at_limit else "short_page_gap" if short_gap
                    else "duplicate_records" if hygiene["dedup_removed"] else "count_mismatch"
                )
            pagination.setdefault("latest_display_total", pagination.get("latest_total"))
            pagination.update(upstream_total=None, latest_total=None, total_pages=None)
    return evidence


def downstream_sample_note(evidence: Mapping[str, Any]) -> str:
    note = (
        f"本次采纳原始明细 {evidence['raw_rows']:,} 条，合并重复记录 {evidence['duplicate_rows']:,} 条，"
        f"保留 {evidence['unique_enterprises']:,} 家可识别企业。"
    )
    if evidence["invalid_rows"]:
        note += f"另有 {evidence['invalid_rows']:,} 条记录未纳入企业样本。"
    if evidence["at_display_limit"]:
        note += f"来源展示已达 {DOWNSTREAM_DISPLAY_LIMIT:,} 条上限，实际主体总量未知。"
    if evidence["short_page_gap"]:
        note += "采集期间有中间页未返回足额记录，按已取得的样本统计。"
    return note


def aggregate_reason_highlights(enterprises: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Structure ``factoryRecommendReason`` into downstream application product clusters & rationale library."""
    by_hw: Dict[str, Dict[str, Any]] = {}
    reason_texts: Counter[str] = Counter()
    with_reason_cnt = 0

    for ent in enterprises:
        items = ent.get("recommend_items") or []
        if ent.get("has_reason"):
            with_reason_cnt += 1
        seen_hw_for_ent: set[str] = set()
        for r in items:
            hw = str(r.get("headWord") or "-").strip()
            rs = str(r.get("reason") or "-").strip()
            tw = str(r.get("tailWord") or "-").strip()
            if rs and rs != "-":
                reason_texts[rs] += 1
            if hw and hw != "-":
                slot = by_hw.setdefault(hw, {
                    "downstream_product": hw,
                    "upstream_keyword": tw,
                    "enterprise_count": 0,
                    "inspected_count": 0,
                    "sample_enterprises": [],
                    "rationale": rs,
                })
                if hw not in seen_hw_for_ent:
                    seen_hw_for_ent.add(hw)
                    slot["enterprise_count"] += 1
                    if ent.get("is_inspected"):
                        slot["inspected_count"] += 1
                    if len(slot["sample_enterprises"]) < 4:
                        slot["sample_enterprises"].append(str(ent.get("name") or "-"))
                if (not slot["rationale"] or slot["rationale"] == "-") and rs != "-":
                    slot["rationale"] = rs

    clusters = sorted(by_hw.values(), key=lambda x: (-x["enterprise_count"], -x["inspected_count"], x["downstream_product"]))
    total_e = len(enterprises)
    for c in clusters:
        c["share_display"] = f"约 {c['enterprise_count'] / max(1, total_e) * 100:.1f}%"
        c["samples_display"] = "、".join(c["sample_enterprises"])

    repeated_templates = sum(1 for _, cnt in reason_texts.items() if cnt >= 2)
    return {
        "with_reason_count": with_reason_cnt,
        "without_reason_count": max(0, total_e - with_reason_cnt),
        "coverage_pct": round(with_reason_cnt / max(1, total_e) * 100, 1) if total_e else 0.0,
        "distinct_products": len(clusters),
        "distinct_rationales": len(reason_texts),
        "repeated_template_count": repeated_templates,
        "clusters": clusters,
    }


def _parse_product_tree(raw_products: Any) -> Tuple[List[Dict[str, Any]], int]:
    """Parse ``supply_get_down_stream_products`` into normalized industry rows + total entries."""
    rows: List[Dict[str, Any]] = []
    total_entries = 0
    for item in _first_list(raw_products):
        if not isinstance(item, Mapping):
            continue
        ind = _text(item.get("industry")) or "未分类行业"
        prods_raw = item.get("products")
        if isinstance(prods_raw, list):
            prods = [_text(p) for p in prods_raw if _text(p)]
        else:
            prods = [p.strip() for p in re.split(r"[、,，;；]+", _text(prods_raw)) if p.strip()]
        prods = list(dict.fromkeys(prods))
        total_entries += len(prods)
        rows.append({
            "industry": ind,
            "products": prods,
            "products_display": "、".join(prods) if prods else "-",
            "product_count": len(prods),
        })
    rows.sort(key=lambda x: (-x["product_count"], x["industry"]))
    return rows, total_entries


def _cr_top(counter: Counter[str], top_n: int = 3) -> Tuple[List[Dict[str, Any]], float]:
    filtered = [(k, v) for k, v in counter.items() if k not in ("", "-", "未披露") and v > 0]
    filtered.sort(key=lambda kv: (-kv[1], kv[0]))
    tot = sum(v for _, v in filtered)
    rows = [
        {
            "name": k,
            "count": v,
            "share_pct": round(v / max(1, tot) * 100, 1),
            "share_display": f"约 {v / max(1, tot) * 100:.1f}%",
        }
        for k, v in filtered
    ]
    cr = round(sum(v for _, v in filtered[:top_n]) / max(1, tot) * 100, 1) if tot else 0.0
    return rows, cr


def _compute_stratification(enterprises: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    total = len(enterprises)
    inspected_cnt = sum(1 for e in enterprises if e.get("is_inspected"))
    uninspected_cnt = total - inspected_cnt
    factory_cnt = sum(1 for e in enterprises if e.get("is_factory"))
    non_factory_cnt = total - factory_cnt

    prov_counter = Counter(str(e.get("province") or "未披露") for e in enterprises)
    city_counter = Counter(str(e.get("city") or "未披露") for e in enterprises)
    prov_rows, prov_cr3 = _cr_top(prov_counter, 3)
    city_rows, city_cr3 = _cr_top(city_counter, 3)

    cap_counter = Counter(str(e.get("capital_tier") or "未披露") for e in enterprises)
    cap_rows = [
        {
            "tier": t,
            "count": cap_counter.get(t, 0),
            "share_pct": round(cap_counter.get(t, 0) / max(1, total) * 100, 1) if total else 0.0,
            "share_display": f"约 {cap_counter.get(t, 0) / max(1, total) * 100:.1f}%" if total else "-",
        }
        for t in CAPITAL_TIER_ORDER
        if cap_counter.get(t, 0) > 0
    ]
    cap_vals = [float(e["capital_wan"]) for e in enterprises if isinstance(e.get("capital_wan"), (int, float)) and e["capital_wan"] > 0]
    cap_avg = round(sum(cap_vals) / len(cap_vals), 1) if cap_vals else None
    cap_med = round(float(median(cap_vals)), 1) if cap_vals else None

    age_counter = Counter(str(e.get("age_bracket") or "未披露") for e in enterprises)
    age_rows = [
        {
            "bracket": b,
            "count": age_counter.get(b, 0),
            "share_pct": round(age_counter.get(b, 0) / max(1, total) * 100, 1) if total else 0.0,
            "share_display": f"约 {age_counter.get(b, 0) / max(1, total) * 100:.1f}%" if total else "-",
        }
        for b in AGE_BRACKET_ORDER
        if age_counter.get(b, 0) > 0
    ]
    age_vals = [float(e["age_years"]) for e in enterprises if isinstance(e.get("age_years"), (int, float))]
    age_avg = round(sum(age_vals) / len(age_vals), 1) if age_vals else None
    age_med = round(float(median(age_vals)), 1) if age_vals else None
    mature_10y_cnt = age_counter.get("10年以上", 0)

    prio_counter = Counter(str(e.get("priority") or "C级常规（标准候选）") for e in enterprises)
    prio_rows = [
        {
            "tier": k,
            "count": v,
            "share_display": f"约 {v / max(1, total) * 100:.1f}%" if total else "-",
        }
        for k, v in sorted(prio_counter.items())
    ]

    return {
        "total_sample": total,
        "inspected_count": inspected_cnt,
        "uninspected_count": uninspected_cnt,
        "inspected_pct": round(inspected_cnt / max(1, total) * 100, 1) if total else 0.0,
        "factory_count": factory_cnt,
        "non_factory_count": non_factory_cnt,
        "factory_pct": round(factory_cnt / max(1, total) * 100, 1) if total else 0.0,
        "provinces": prov_rows,
        "province_count": len(prov_rows),
        "province_cr3": prov_cr3,
        "cities": city_rows,
        "city_count": len(city_rows),
        "city_cr3": city_cr3,
        "capital_tiers": cap_rows,
        "capital_valid_count": len(cap_vals),
        "capital_avg_wan": cap_avg,
        "capital_median_wan": cap_med,
        "age_brackets": age_rows,
        "age_valid_count": len(age_vals),
        "age_avg_years": age_avg,
        "age_median_years": age_med,
        "mature_10y_count": mature_10y_cnt,
        "mature_10y_pct": round(mature_10y_cnt / max(1, total) * 100, 1) if total else 0.0,
        "priority_tiers": prio_rows,
    }


# --------------------------------------------------------------------------- #
# Scenario 1: Foreign-Trade Downstream Buyers & Factory Stratification
# --------------------------------------------------------------------------- #

def _build_export_buyers_bundle(
    *,
    keywords: str,
    raw_products: Any,
    raw_foreign_ent: Any,
    general_pool_total: Optional[int],
    namesake_operating_total: Optional[int],
    extra_hygiene_notes: Sequence[Mapping[str, str]],
    dry_run: bool,
    address_filter: str = "",
) -> Dict[str, Any]:
    product_tree, total_prod_entries = _parse_product_tree(raw_products)
    raw_rows = _first_list(raw_foreign_ent)
    enterprises, hygiene = dedup_enterprises(raw_rows, dataset_label="外贸下游候选企业")
    evidence = downstream_sample_evidence(raw_foreign_ent, hygiene)
    foreign_total = evidence["upstream_display_total"] if evidence["reliable_total"] else len(enterprises)
    general_capped = general_pool_total is not None and general_pool_total >= DOWNSTREAM_DISPLAY_LIMIT
    if general_capped:
        general_pool_total = None
    if extra_hygiene_notes:
        hygiene["findings_and_actions"].extend(dict(x) for x in extra_hygiene_notes)
        hygiene["anomaly_count"] += len(extra_hygiene_notes)

    # Sort enterprises: 已验厂 first, then has_reason, then higher capital, then older age
    enterprises.sort(
        key=lambda e: (
            0 if e["is_inspected"] else 1,
            0 if e["is_factory"] else 1,
            0 if e["has_reason"] else 1,
            -(e["capital_wan"] or 0.0),
            -(e["age_years"] or 0.0),
            e["name"],
        )
    )

    strat = _compute_stratification(enterprises)
    reason_hl = aggregate_reason_highlights(enterprises)

    # Foreign-trade ratio against general downstream pool
    ft_ratio_pct: Optional[float] = None
    ft_ratio_display = "-"
    if evidence["reliable_total"] and general_pool_total and 0 <= foreign_total <= general_pool_total:
        ft_ratio_pct = round(foreign_total / general_pool_total * 100, 1)
        ft_ratio_display = f"约 {ft_ratio_pct:.1f}%"

    # Coverage ratio
    full_pulled = evidence["reliable_total"] and len(enterprises) == foreign_total
    coverage_label = f"全量采集 {len(enterprises)}/{foreign_total} 家" if full_pulled else f"分页采样 {len(enterprises)}/{foreign_total} 家"
    if not evidence["reliable_total"]:
        coverage_label = downstream_sample_note(evidence)
    limit_note = f"，常规下游企业达到 {DOWNSTREAM_DISPLAY_LIMIT:,} 条总量显示上限，实际总量未知" if general_capped else ""
    if evidence["at_display_limit"]:
        limit_note += f"，外贸检索达到 {DOWNSTREAM_DISPLAY_LIMIT:,} 条总量显示上限，按样本统计"

    # Build 4 ECharts specs
    prov_top = strat["provinces"][:10]
    city_top = strat["cities"][:10]
    charts: Dict[str, Any] = {
        "province_hbar": {
            "type": "bar",
            "orient": "h",
            "unit": "家",
            "names": [r["name"] for r in prov_top][::-1] or ["暂无"],
            "values": [r["count"] for r in prov_top][::-1] or [0],
        },
        "city_bar": {
            "type": "bar",
            "orient": "v",
            "unit": "家",
            "names": [r["name"][:8] for r in city_top] or ["暂无"],
            "values": [r["count"] for r in city_top] or [0],
        },
        "capital_pie": {
            "type": "pie",
            "donut": True,
            "data": [{"name": r["tier"], "value": r["count"]} for r in strat["capital_tiers"]] or [{"name": "未披露", "value": 1}],
        },
        "age_bar": {
            "type": "bar",
            "orient": "v",
            "unit": "家",
            "names": [r["bracket"] for r in strat["age_brackets"]] or ["未披露"],
            "values": [r["count"] for r in strat["age_brackets"]] or [0],
        },
    }

    namesake_keyword = keywords.split(",", 1)[0].strip()
    namesake_scope = f"地区「{address_filter}」" if address_filter else "全国"

    # Build 4 quantitative executive highlights
    top_prov = strat["provinces"][0] if strat["provinces"] else {"name": "-", "count": 0, "share_display": "-"}
    top_city = strat["cities"][0] if strat["cities"] else {"name": "-", "count": 0, "share_display": "-"}
    inspected_names = [e["name"] for e in enterprises if e["is_inspected"]][:3]
    top_hw = reason_hl["clusters"][0] if reason_hl["clusters"] else None

    exec_highlights = [
        {
            "tone": "ok",
            "tag": "外贸客群规模",
            "title": f"外贸下游买家 {foreign_total:,} 家（{coverage_label}）",
            "body": (
                f"围绕「{keywords}」共识别外贸属性下游买家 {foreign_total:,} 家"
                + (f"，占常规下游总池（{general_pool_total:,} 家）{ft_ratio_display}" if ft_ratio_pct is not None else limit_note)
                + f"；覆盖 {len(product_tree)} 个下游应用行业与 {total_prod_entries} 项配套产品"
                + (f"（{namesake_scope}在营名称含「{namesake_keyword}」主体 {namesake_operating_total:,} 家作独立市场体量参照）" if namesake_operating_total is not None else "")
                + "，建议优先聚焦高出口倾向制造主体开展商务触达。"
            ),
        },
        {
            "tone": "navy" if strat["inspected_count"] > 0 else "warn",
            "tag": "验厂与制造分层",
            "title": f"工厂型占比约 {strat['factory_pct']:.1f}% · 已验厂 {strat['inspected_count']} 家",
            "body": (
                f"已采集 {strat['total_sample']} 家外贸买家中，工厂型制造企业 {strat['factory_count']} 家（约 {strat['factory_pct']:.1f}%），"
                f"第三方已验厂主体 {strat['inspected_count']} 家（约 {strat['inspected_pct']:.1f}%）"
                + (f"，标杆已验厂企业包括「{'、'.join(inspected_names)}」" if inspected_names else "")
                + "；未验厂外贸工厂占比高，建议对高潜大单目标结合现场验厂与样件验证推进。"
            ),
        },
        {
            "tone": "accent",
            "tag": "产业带集聚格局",
            "title": f"核心产业带聚焦「{top_prov['name']}」与「{top_city['name']}」",
            "body": (
                f"外贸买家分布于 {strat['province_count']} 个省份、{strat['city_count']} 个城市；"
                f"第一大省份为「{top_prov['name']}」（{top_prov['count']} 家，{top_prov['share_display']}），省域 CR3 约 {strat['province_cr3']:.1f}%；"
                f"第一大城市为「{top_city['name']}」（{top_city['count']} 家，{top_city['share_display']}），城市 CR3 约 {strat['city_cr3']:.1f}%，适合按核心产业带划片集中拜访与送样。"
            ),
        },
        {
            "tone": "navy",
            "tag": "资本梯队与应用逻辑",
            "title": (
                f"10年以上资深厂占约 {strat['mature_10y_pct']:.1f}% · 关联覆盖约 {reason_hl['coverage_pct']:.1f}%"
            ),
            "body": (
                (f"样本确认注册资本均值约 {strat['capital_avg_wan']:,.1f} 万元（中位数 {strat['capital_median_wan']:,.1f} 万元），" if strat["capital_avg_wan"] is not None else "")
                + (f"平均成立年限 {strat['age_avg_years']:.1f} 年（10 年以上资深企业 {strat['mature_10y_count']} 家）；" if strat["age_avg_years"] is not None else "")
                + f"共 {reason_hl['with_reason_count']} 家附带结构化产业链应用逻辑（覆盖约 {reason_hl['coverage_pct']:.1f}%）"
                + (f"，高频切入产品为「{top_hw['downstream_product']}」（{top_hw['enterprise_count']} 家），可直接复用至销售技术破冰话术。" if top_hw else "。")
            ),
        },
    ]

    caliber_formal = {
        "data_scope": (
            f"分析对象为「{keywords}」外贸属性下游买家专项挖掘"
            + (f"（限定地区：{address_filter}）" if address_filter else "（全国范围）")
            + f"；覆盖下游产品目录（{len(product_tree)} 个行业 / {total_prod_entries} 项产品）、外贸下游买家清单（{coverage_label}）"
            + (f"、常规下游总池参照（{general_pool_total:,} 家）" if general_pool_total is not None else limit_note)
            + (f"，并附{namesake_scope}在营名称含「{namesake_keyword}」企业 {namesake_operating_total:,} 家作独立行业体量参照。" if namesake_operating_total is not None else "。")
        ),
        "reference_basis": "公开产业链上下游知识图谱、企业工商注册资本与成立年限公示、第三方验厂认证及外贸制造属性标签。",
        "attention_points": [
            "口径分层边界：外贸下游买家清单（限定外贸属性=是）与常规下游总池、独立在营同名主体统计分层对照，不作混同计算。",
            "验厂与关联边界：「已验厂」反映第三方平台核验标识，「关联理由」反映工艺/材料应用匹配逻辑，均不直接等同于即时采购订单或合格供应商认证。",
            "资本与年限口径：仅对原始字段明确声明币种与单位（万/元人民币）的注册资本执行万元换算与分档统计，未声明单位记录单列「未披露」。",
            "空值符号约定：「-」表示公开渠道未披露该字段，「0」表示经核查确认的零值；商务触达前建议结合客户近期出口与采购动态核实。",
        ],
    }
    if extra_hygiene_notes:
        caliber_formal["attention_points"].append("本次未取得原筛选范围内的在营同名主体数量。")
    caliber_formal["attention_text"] = " ".join(f"{i}. {p}" for i, p in enumerate(caliber_formal["attention_points"], start=1))

    metrics = [
        {"label": "外贸下游买家数" if evidence["reliable_total"] else "外贸买家样本", "value": f"{foreign_total:,} 家", "hint": f"{coverage_label}（限定外贸属性=是）"},
        {"label": "占常规下游总池", "value": ft_ratio_display, "hint": f"常规下游总池 {general_pool_total:,} 家" if general_pool_total is not None else "未返回常规总池对照"},
        {"label": "工厂型 / 已验厂", "value": f"{strat['factory_count']} / {strat['inspected_count']} 家", "hint": f"工厂型约 {strat['factory_pct']:.1f}% · 已验厂约 {strat['inspected_pct']:.1f}%"},
        {"label": "核心产业带(省/市)", "value": f"{top_prov['name']} / {top_city['name']}", "hint": f"省域 CR3 约 {strat['province_cr3']:.1f}% · 城市 CR3 约 {strat['city_cr3']:.1f}%"},
        {"label": "下游行业 / 产品条目", "value": f"{len(product_tree)} 类 / {total_prod_entries} 项", "hint": "关键词映射的下游应用场景与配套产品"},
        {"label": "含结构化关联理由", "value": f"{reason_hl['with_reason_count']} 家", "hint": f"覆盖率约 {reason_hl['coverage_pct']:.1f}%，涉及 {reason_hl['distinct_products']} 类下游产品"},
    ]
    if strat["capital_median_wan"] is not None:
        metrics.append({"label": "中位注册资本", "value": f"{strat['capital_median_wan']:,.1f} 万元", "hint": f"已确认单位样本 {strat['capital_valid_count']} 家，均值约 {strat['capital_avg_wan']:,.1f} 万元"})
    if namesake_operating_total is not None:
        metrics.append({"label": "地区在营同名主体" if address_filter else "全国在营同名主体", "value": f"{namesake_operating_total:,} 家", "hint": f"{namesake_scope}内独立参照（经营状态=营业）"})

    export_model = {
        "keyword": keywords,
        "address_filter": address_filter or "全国",
        "foreign_total": foreign_total,
        "sample_evidence": evidence,
        "general_pool_total": general_pool_total,
        "foreign_ratio_pct": ft_ratio_pct,
        "foreign_ratio_display": ft_ratio_display,
        "namesake_operating_total": namesake_operating_total,
        "full_pulled": full_pulled,
        "coverage_label": coverage_label,
        "product_tree": product_tree,
        "total_product_entries": total_prod_entries,
        "stratification": strat,
        "reason_highlights": reason_hl,
        "enterprises": enterprises,
        "charts": charts,
        "executive_highlights": exec_highlights,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene,
    }

    populated = sum(
        1 for x in (product_tree, enterprises, strat["provinces"], strat["capital_tiers"], strat["age_brackets"], reason_hl["clusters"])
        if x
    )
    quality_report = {
        "total_sections": 6,
        "populated_sections": populated,
        "empty_sections": 6 - populated,
        "coverage_pct": round(populated / 6 * 100),
    }

    exec_summary = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_highlights]
    insights = [
        {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["title"], "interpretation": c["body"]}
        for c in exec_highlights
    ]

    return {
        "schema_version": "v2",
        "report_type": "supply_export_buyers",
        "title": f"“{keywords}” 外贸下游买家与验厂分层分析报告",
        "subject": {
            "keywords": keywords,
            "matchKeyword": keywords,
            "is_foreign_trade": "是",
            "address": address_filter,
            "scenario_mode": "export_buyers",
        },
        "abstract": exec_highlights[0]["body"],
        "summary": " ".join(c["body"] for c in exec_highlights[:2]),
        "executive_highlights": exec_highlights,
        "executive_summary": exec_summary,
        "metrics": metrics,
        "caliber": {
            "match_target": f"「{keywords}」外贸下游买家",
            "match_type": f"关键词={keywords}；外贸企业=是" + (f"；地区={address_filter}" if address_filter else ""),
            "data_scope": caliber_formal["data_scope"],
            "reference_basis": caliber_formal["reference_basis"],
            "limit": caliber_formal["attention_text"],
            "products": ["下游产品", "下游企业", "高级筛选企业数量"],
        },
        "core_analysis": {
            "scenario_mode": "export_buyers",
            "export_buyers": export_model,
            "product_records": [{"下游行业": r["industry"], "下游产品": r["products_display"]} for r in product_tree],
            "enterprise_records": [
                {
                    "企业名称": e["name"],
                    "主营产品": e["main_products"],
                    "省份": e["province"],
                    "城市": e["city"],
                    "地区": e["region"],
                    "注册资本": e["capital_display"],
                    "成立时间": e["found_time"],
                    "工厂型企业": e["factory_label"],
                    "是否已验厂": e["inspection_label"],
                    "推荐理由": e["recommend_reason"],
                }
                for e in enterprises
            ],
        },
        "representative_records": [
            {
                "企业名称": e["name"],
                "地区": e["region"],
                "验厂状态": e["inspection_label"],
                "主营产品": e["main_products"],
            }
            for e in enterprises[:15]
        ],
        "insights": insights,
        "data_source": {
            "mcp_server": "supply-mcp-server",
            "scenario_mode": "export_buyers",
            "products": [
                {"name": "下游产品", "product_id": "68c02b268cc760ff46ee93c3"},
                {"name": "下游企业", "product_id": "68c02fb58cc760ff46ee948e"},
                {"name": "高级筛选企业数量", "product_id": "690342962e32082a0cfd003a"},
            ],
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "data_hygiene": hygiene,
            "quality_report": quality_report,
        },
    }


@paid_call_scope
def collect_export_buyers_live(
    keywords: str,
    *,
    address: Optional[str] = None,
    page_size: int = 20,
    max_pages: int = 6,
) -> Dict[str, Any]:
    """Collect real live foreign-trade downstream buyer dataset via single-MCP closed loop."""
    ps = min(max(int(page_size), 1), MAX_DOWNSTREAM_PAGE_SIZE)
    raw_products = safe_call_tool(T_PRODUCTS, {"keywords": keywords})

    ft_args: Dict[str, Any] = {"keywords": keywords, "isForeignTrade": "是", "pageSize": ps}
    if address:
        ft_args["address"] = address
    raw_foreign = collect_detail_pages(
        safe_call_tool,
        T_ENTERPRISES,
        ft_args,
        get_rows=_first_list,
        get_total=_safe_total,
        is_error=is_api_error,
        max_pages=max_pages,
    )

    gen_args: Dict[str, Any] = {"keywords": keywords, "pageSize": 1, "pageIndex": 1}
    if address:
        gen_args["address"] = address
    raw_general = safe_call_tool(T_ENTERPRISES, gen_args)
    general_total = _safe_total(raw_general)

    # The independent count uses the same requested region, when supplied.
    adv_args: Dict[str, Any] = {"operStatus": "营业", "name": keywords.split(",")[0].strip()}
    if address:
        adv_args["address"] = address
    adv_res, adv_note = call_advanced_filter_safe(T_FILTER_COUNT, adv_args)
    namesake_total = _safe_total(adv_res)

    extra_notes = [adv_note] if adv_note else []
    report = _build_export_buyers_bundle(
        keywords=keywords,
        raw_products=raw_products,
        raw_foreign_ent=raw_foreign,
        general_pool_total=general_total,
        namesake_operating_total=namesake_total,
        extra_hygiene_notes=extra_notes,
        dry_run=False,
        address_filter=address or "",
    )
    if isinstance(raw_foreign, dict) and isinstance(raw_foreign.get("_pagination"), dict):
        report.setdefault("data_source", {})["pagination"] = {"外贸下游买家": raw_foreign["_pagination"]}
    return report


def build_dry_run_export_buyers(keywords: str = "碳化硅") -> Dict[str, Any]:
    """Offline dry-run fixture for export_buyers scenario (zero external network calls)."""
    kw = (keywords or "碳化硅").strip()
    raw_products = {
        "total": 4,
        "resultList": [
            {"industry": "新能源汽车", "products": ["车载逆变器", "车载充电机", "电驱功率模块", "高压直流变换器"]},
            {"industry": "光伏行业", "products": ["光伏逆变器", "储能变流器", "组串式逆变模块"]},
            {"industry": "轨道交通", "products": ["牵引变流器", "辅助电源模块", "制动系统功率器件"]},
            {"industry": "精密机械", "products": ["碳化硅喷嘴", "高温窑具", "机械密封环", "耐磨陶瓷件"]},
        ],
    }
    raw_foreign = {
        "total": 6,
        "resultList": [
            {
                "enterpriseId": "DRY-EX-01",
                "name": "示例华东精密陶瓷科技有限公司",
                "province": "山东省",
                "city": "潍坊市",
                "addressValue": "高新区光电产业园",
                "factoryInspectionType": "已验厂",
                "isFactoryEnterprise": "是",
                "foundTime": "2011-04-18",
                "regCapital": {"coinType": "人民币", "origin": "2500.000000万人民币", "value": 25000000.0},
                "regCapitalRmb": 25000000.0,
                "mainProducts": ["碳化硅喷嘴", "脱硫喷嘴", "高温烧结窑具", "碳化硅耐磨件"],
                "factoryRecommendReason": [{"headWord": "碳化硅喷嘴", "tailWord": kw, "reason": f"{kw}具有高硬度、耐高温高压及抗腐蚀特性，可直接用于高温脱硫与工业喷嘴制造。"}],
            },
            {
                "enterpriseId": "DRY-EX-02",
                "name": "示例华南功率半导体有限公司",
                "province": "广东省",
                "city": "深圳市",
                "addressValue": "宝安区集成电路产业基地",
                "factoryInspectionType": "已验厂",
                "isFactoryEnterprise": "是",
                "foundTime": "2014-08-22",
                "regCapital": {"coinType": "人民币", "origin": "5000.000000万人民币", "value": 50000000.0},
                "regCapitalRmb": 50000000.0,
                "mainProducts": ["功率器件", "车载逆变器模块", "光伏逆变模组"],
                "factoryRecommendReason": [{"headWord": "功率器件", "tailWord": kw, "reason": f"{kw}宽禁带高耐压特性适用于新能源汽车与光伏逆变器功率器件封装。"}],
            },
            {
                "enterpriseId": "DRY-EX-03",
                "name": "示例浙东特种密封件制造厂",
                "province": "浙江省",
                "city": "宁波市",
                "addressValue": "鄞州区工业园区",
                "factoryInspectionType": "其他",
                "isFactoryEnterprise": "是",
                "foundTime": "2008-03-10",
                "regCapital": {"coinType": "人民币", "origin": "1200.000000万人民币", "value": 12000000.0},
                "regCapitalRmb": 12000000.0,
                "mainProducts": ["机械密封环", "泵用陶瓷轴承", "耐磨衬板"],
                "factoryRecommendReason": [{"headWord": "机械密封环", "tailWord": kw, "reason": f"{kw}低摩擦系数与优异热导率可显著提升化工泵机械密封环寿命。"}],
            },
            {
                "enterpriseId": "DRY-EX-04",
                "name": "示例齐鲁工业窑炉材料有限公司",
                "province": "山东省",
                "city": "潍坊市",
                "addressValue": "寒亭区新材料大道",
                "factoryInspectionType": "其他",
                "isFactoryEnterprise": "是",
                "foundTime": "2017-06-05",
                "regCapital": {"coinType": "人民币", "origin": "800.000000万人民币", "value": 8000000.0},
                "regCapitalRmb": 8000000.0,
                "mainProducts": ["碳化硅辊棒", "碳化硅方梁", "辐射管"],
                "factoryRecommendReason": [{"headWord": "碳化硅喷嘴", "tailWord": kw, "reason": f"{kw}耐急冷急热与高温抗折强度高，适用于工业窑炉耐火结构件。"}],
            },
            {
                "enterpriseId": "DRY-EX-05",
                "name": "示例西北高温陶瓷设备有限公司",
                "province": "陕西省",
                "city": "西安市",
                "addressValue": "经开区装备制造园",
                "factoryInspectionType": "其他",
                "isFactoryEnterprise": "是",
                "foundTime": "2020-09-15",
                "regCapital": {"coinType": "人民币", "origin": "300.000000万人民币", "value": 3000000.0},
                "regCapitalRmb": 3000000.0,
                "mainProducts": ["高温坩埚", "保护套管", "特种陶瓷件"],
            },
            {
                "enterpriseId": "DRY-EX-06",
                "name": "示例苏南光电热管理科技有限公司",
                "province": "江苏省",
                "city": "苏州市",
                "addressValue": "工业园区纳米城",
                "factoryInspectionType": "其他",
                "isFactoryEnterprise": "是",
                "foundTime": "2022-11-01",
                "regCapital": {"coinType": "人民币", "origin": "15000.000000万人民币", "value": 150000000.0},
                "regCapitalRmb": 150000000.0,
                "mainProducts": ["热沉基板", "功率散热模块", "陶瓷覆铜板"],
                "factoryRecommendReason": [{"headWord": "功率器件", "tailWord": kw, "reason": f"{kw}高热导率适配高功率密度散热基板制造。"}],
            },
        ],
    }
    return _build_export_buyers_bundle(
        keywords=kw,
        raw_products=raw_products,
        raw_foreign_ent=raw_foreign,
        general_pool_total=15,
        namesake_operating_total=88,
        extra_hygiene_notes=[],
        dry_run=True,
    )


# --------------------------------------------------------------------------- #
# Scenario 2: Multi-Material Downstream Ecosystem Comparison (`compare`)
# --------------------------------------------------------------------------- #

def _build_material_compare_bundle(
    material_inputs: Sequence[Mapping[str, Any]],
    *,
    dry_run: bool,
    sampling_scope: str = "",
) -> Dict[str, Any]:
    mat_summaries: List[Dict[str, Any]] = []
    industry_matrix: Dict[str, Dict[str, int]] = defaultdict(dict)  # industry -> mat -> product_count
    industry_products: Dict[str, Dict[str, str]] = defaultdict(dict)
    province_matrix: Dict[str, Dict[str, int]] = defaultdict(dict)  # prov -> mat -> sample_count
    enterprise_map: Dict[str, Dict[str, Any]] = {}  # key -> {info, materials: set, reasons: dict}
    all_rep_enterprises: List[Dict[str, Any]] = []
    combined_hygiene_findings: List[Dict[str, str]] = []
    total_raw = 0
    total_clean = 0
    total_dedup = 0
    total_invalid = 0
    total_anomalies = 0

    mat_names: List[str] = []
    for mi in material_inputs:
        mat = str(mi.get("material") or "").strip()
        if not mat:
            continue
        mat_names.append(mat)
        prod_tree, prod_entries = _parse_product_tree(mi.get("raw_products"))
        raw_ent = mi.get("raw_enterprises")
        raw_rows = _first_list(raw_ent)
        pool_total = _safe_total(raw_ent)
        ft_total = mi.get("foreign_total")
        fi_total = mi.get("inspected_total")
        namesake_total = mi.get("namesake_total")

        clean_ents, hyg = dedup_enterprises(raw_rows, dataset_label=f"「{mat}」下游企业")
        evidence = downstream_sample_evidence(raw_ent, hyg)
        total_raw += hyg["raw_count"]
        total_clean += hyg["clean_count"]
        total_dedup += hyg["dedup_removed"]
        total_invalid += hyg["invalid_rows"]
        total_anomalies += hyg["anomaly_count"]
        for f in hyg["findings_and_actions"]:
            if "全量字段核查通过" not in f.get("问题类型", ""):
                combined_hygiene_findings.append(f)

        strat = _compute_stratification(clean_ents)
        reason_hl = aggregate_reason_highlights(clean_ents)

        pool_capped = evidence["at_display_limit"]
        pool_comparable = evidence["reliable_total"] and bool(pool_total)
        ft_capped = mi.get("foreign_capped") or isinstance(ft_total, int) and ft_total >= DOWNSTREAM_DISPLAY_LIMIT
        fi_capped = mi.get("inspected_capped") or isinstance(fi_total, int) and fi_total >= DOWNSTREAM_DISPLAY_LIMIT
        ft_ratio_pct = (round(ft_total / pool_total * 100, 1)
                        if pool_comparable and pool_total and isinstance(ft_total, int) and not ft_capped
                        and 0 <= ft_total <= pool_total else None)
        fi_density_pct = (round(fi_total / pool_total * 100, 1)
                          if pool_comparable and pool_total and isinstance(fi_total, int) and not fi_capped
                          and 0 <= fi_total <= pool_total else None)
        if fi_density_pct is not None:
            fi_density_display = f"约 {fi_density_pct:.1f}% · {fi_total:,}/{pool_total:,}"
        else:
            fi_density_display = f"样本约 {strat['inspected_pct']:.1f}%" if clean_ents else "-"

        # Record industry & province matrices
        for pr in prod_tree:
            industry_matrix[pr["industry"]][mat] = pr["product_count"]
            industry_products[pr["industry"]][mat] = pr["products_display"]
        for p_row in strat["provinces"]:
            province_matrix[p_row["name"]][mat] = p_row["count"]

        # Track overlapping enterprises across materials
        clean_ents.sort(
            key=lambda e: (
                0 if e["is_inspected"] else 1,
                0 if e["has_reason"] else 1,
                -(e["capital_wan"] or 0.0),
                e["name"],
            )
        )
        for ent in clean_ents:
            ekey = ent["enterprise_id"] or re.sub(r"\s+", "", ent["name"]).lower()
            slot = enterprise_map.setdefault(ekey, {
                "enterprise_id": ent["enterprise_id"],
                "name": ent["name"],
                "province": ent["province"],
                "city": ent["city"],
                "region": ent["region"],
                "main_products": ent["main_products"],
                "capital_display": ent["capital_display"],
                "found_time": ent["found_time"],
                "inspection_label": ent["inspection_label"],
                "factory_label": ent["factory_label"],
                "materials": [],
                "reasons": {},
                "downstream_products": {},
            })
            if mat not in slot["materials"]:
                slot["materials"].append(mat)
            if ent["has_reason"]:
                slot["reasons"][mat] = ent["recommend_reason"]
            if ent["downstream_product"] != "-":
                slot["downstream_products"][mat] = ent["downstream_product"]

        for ent in clean_ents[:25]:
            all_rep_enterprises.append({**ent, "material": mat})

        top_provs = "、".join(f"{r['name']}({r['count']}家)" for r in strat["provinces"][:3]) or "-"
        top_inds = "、".join(f"{r['industry']}({r['product_count']}项)" for r in prod_tree[:3]) or "-"

        mat_summaries.append({
            "material": mat,
            "industry_count": len(prod_tree),
            "product_entry_count": prod_entries,
            "product_tree": prod_tree,
            "top_industries_display": top_inds,
            "pool_total": pool_total,
            "pool_total_comparable": evidence["reliable_total"],
            "pool_total_display": (
                f"{DOWNSTREAM_DISPLAY_LIMIT:,} 条（千级上限）" if pool_capped
                else f"{pool_total:,} {'家' if evidence['reliable_total'] else '条'}" if pool_total is not None else "-"
            ),
            "sample_evidence": evidence,
            "sample_note": downstream_sample_note(evidence),
            "sample_count": len(clean_ents),
            "foreign_total": ft_total,
            "foreign_total_display": (f"{DOWNSTREAM_DISPLAY_LIMIT:,} 条（千级上限）" if ft_capped
                                      else f"{ft_total:,} 条" if isinstance(ft_total, int) else "-"),
            "foreign_ratio_pct": ft_ratio_pct,
            "foreign_ratio_display": f"约 {ft_ratio_pct:.1f}%" if ft_ratio_pct is not None else "未计算总体占比",
            "inspected_total": fi_total,
            "inspected_total_display": (f"{DOWNSTREAM_DISPLAY_LIMIT:,} 条（千级上限）" if fi_capped
                                        else f"{fi_total:,} 条" if isinstance(fi_total, int) else "-"),
            "inspected_sample_count": strat["inspected_count"],
            "inspected_density_pct": fi_density_pct,
            "inspected_density_display": fi_density_display,
            "factory_pct": strat["factory_pct"],
            "province_count": strat["province_count"],
            "province_cr3": strat["province_cr3"],
            "top_provinces_display": top_provs,
            "capital_avg_wan": strat["capital_avg_wan"],
            "capital_median_wan": strat["capital_median_wan"],
            "age_avg_years": strat["age_avg_years"],
            "mature_10y_pct": strat["mature_10y_pct"],
            "reason_coverage_pct": reason_hl["coverage_pct"],
            "namesake_operating_total": namesake_total,
            "namesake_display": f"{namesake_total:,} 家" if isinstance(namesake_total, int) else "-",
        })

    if not combined_hygiene_findings:
        combined_hygiene_findings.append({
            "问题类型": "多材料样本交叉核查通过",
            "发现情况": f"共核查 {'、'.join(mat_names)} 下游原始记录 {total_raw} 条，跨材料合并后有 {len(enterprise_map)} 家唯一主体，结构字段完整。",
            "处理方式": "各材料独立采集并按统一省市、验厂及资本口径完成对齐对比。",
        })
    capped_mats = [m["material"] for m in mat_summaries if m["sample_evidence"]["at_display_limit"]]
    if capped_mats:
        combined_hygiene_findings.append({
            "问题类型": "检索接口千级展示上限标注",
            "发现情况": f"「{'、'.join(capped_mats)}」的下游检索触达 1,000 条展示上限，实际主体总量未知。",
            "处理方式": "分别列出展示上限、原始明细条数及去重后的企业样本数，触达上限的材料仅展示样本比例。",
        })

    hygiene = {
        "raw_count": total_raw,
        "clean_count": total_clean,
        "distinct_enterprise_count": len(enterprise_map),
        "dedup_removed": total_dedup,
        "invalid_rows": total_invalid,
        "anomaly_count": total_anomalies,
        "findings_and_actions": combined_hygiene_findings,
        "summary_text": f"共核查 {len(mat_names)} 种材料下游原始记录 {total_raw} 条，材料内去重 {total_dedup} 条，跨材料合并后有 {len(enterprise_map)} 家主体样本。标注缺失或上限事项 {len(combined_hygiene_findings)} 类。",
    }

    # Industry overlap vs exclusive breakdown
    shared_industries: List[Dict[str, Any]] = []
    exclusive_industries: List[Dict[str, Any]] = []
    all_industry_rows: List[Dict[str, Any]] = []
    for ind, m_counts in sorted(industry_matrix.items(), key=lambda kv: (-len(kv[1]), -sum(kv[1].values()), kv[0])):
        row = {
            "industry": ind,
            "covered_materials": [m for m in mat_names if m in m_counts],
            "counts": {m: m_counts.get(m, 0) for m in mat_names},
            "products_by_material": {m: industry_products[ind].get(m, "-") for m in mat_names},
            "is_shared": len(m_counts) >= 2,
            "total_entries": sum(m_counts.values()),
        }
        all_industry_rows.append(row)
        if row["is_shared"]:
            shared_industries.append(row)
        else:
            exclusive_industries.append(row)

    # Provincial overlap & divergence
    prov_rows: List[Dict[str, Any]] = []
    for prov, m_counts in sorted(province_matrix.items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
        if prov == "未披露":
            continue
        counts = {m: m_counts.get(m, 0) for m in mat_names}
        total_p = sum(counts.values())
        lead_mat = max(mat_names, key=lambda m: counts.get(m, 0))
        prov_rows.append({
            "province": prov,
            "counts": counts,
            "total_sample": total_p,
            "covered_count": sum(1 for v in counts.values() if v > 0),
            "lead_material": lead_mat,
            "is_shared": sum(1 for v in counts.values() if v > 0) >= 2,
        })
    shared_provinces = [p for p in prov_rows if p["is_shared"]]
    prov_jaccard = round(len(shared_provinces) / max(1, len(prov_rows)) * 100, 1) if prov_rows else 0.0

    # Overlapping dual-material downstream enterprises
    overlapping_enterprises = [
        {
            "name": v["name"],
            "region": v["region"],
            "materials": v["materials"],
            "materials_display": " + ".join(v["materials"]),
            "inspection_label": v["inspection_label"],
            "factory_label": v["factory_label"],
            "capital_display": v["capital_display"],
            "found_time": v["found_time"],
            "main_products": v["main_products"],
            "downstream_products": "；".join(f"{k}:{val}" for k, val in v["downstream_products"].items()) or "-",
        }
        for v in enterprise_map.values()
        if len(v["materials"]) >= 2
    ]
    overlapping_enterprises.sort(key=lambda x: (-len(x["materials"]), 0 if x["inspection_label"] == "已验厂" else 1, x["name"]))

    # Charts (4 ECharts specs)
    top_provs_chart = prov_rows[:10]
    top_inds_chart = all_industry_rows[:10]
    # Radar relative scores (0-100 normalized to max across compared materials)
    def _norm100(val: Optional[float], max_v: float) -> float:
        if val is None or max_v <= 0:
            return 0.0
        return round(min(100.0, float(val) / max_v * 100.0), 1)

    comparable_pool = all(m["pool_total_comparable"] for m in mat_summaries)
    comparable_density = all(m["inspected_density_pct"] is not None for m in mat_summaries)
    radar_axes = [("industry_count", "下游行业广度")]
    if comparable_pool:
        radar_axes.append(("pool_total", "下游企业池规模"))
    else:
        radar_axes.extend([("sample_count", "去重样本数"), ("factory_pct", "样本工厂型占比")])
    if all(m["foreign_ratio_pct"] is not None for m in mat_summaries):
        radar_axes.append(("foreign_ratio_pct", "外贸渗透度"))
    if comparable_density:
        radar_axes.append(("inspected_density_pct", "已验厂密度"))
    radar_axes.append(("mature_10y_pct", "样本10年+成熟度"))
    radar_max = {key: max((m[key] or 0 for m in mat_summaries), default=0) for key, _ in radar_axes}

    charts: Dict[str, Any] = {
        "pool_grouped_bar": {
            "type": "bar",
            "orient": "v",
            "unit": "条",
            "names": ["下游检索展示量", "外贸下游登记量", "已验厂登记量", "在营同名记录(独立)"],
            "series": [
                {
                    "name": m["material"],
                    "data": [
                        m["pool_total"],
                        m["foreign_total"],
                        m["inspected_total"],
                        m["namesake_operating_total"],
                    ],
                }
                for m in mat_summaries
            ],
        },
        "province_grouped_bar": {
            "type": "bar",
            "orient": "v",
            "unit": "家",
            "names": [p["province"].replace("省", "").replace("市", "") for p in top_provs_chart] or ["暂无"],
            "series": [
                {"name": m["material"], "data": [p["counts"].get(m["material"], 0) for p in top_provs_chart] or [0]}
                for m in mat_summaries
            ],
        },
        "industry_grouped_bar": {
            "type": "bar",
            "orient": "h",
            "unit": "项",
            "names": [r["industry"] for r in top_inds_chart][::-1] or ["暂无"],
            "series": [
                {"name": m["material"], "data": [r["counts"].get(m["material"], 0) for r in top_inds_chart][::-1] or [0]}
                for m in mat_summaries
            ],
        },
        "ecosystem_radar": {
            "type": "radar",
            "indicators": [{"name": label, "max": 100} for _, label in radar_axes],
            "series": [
                {
                    "name": m["material"],
                    "value": [_norm100(m[key], radar_max[key]) for key, _ in radar_axes],
                }
                for m in mat_summaries
            ],
        },
    }

    # Build 4 quantitative executive highlights
    subject_label = " vs ".join(mat_names)
    pool_title = "下游检索展示量与样本规模"
    if comparable_pool:
        lead_pool = max(mat_summaries, key=lambda x: x["pool_total"])
        if sum(m["pool_total"] == lead_pool["pool_total"] for m in mat_summaries) == 1:
            pool_title = f"「{lead_pool['material']}」下游检索登记量最高"
    density_title = "外贸、已验厂登记量与样本属性"
    if comparable_density:
        lead_fi = max(mat_summaries, key=lambda x: x["inspected_density_pct"])
        if sum(m["inspected_density_pct"] == lead_fi["inspected_density_pct"] for m in mat_summaries) == 1:
            density_title = f"「{lead_fi['material']}」已验厂密度最高（{lead_fi['inspected_density_display']}）"
    shared_ind_names = [r["industry"] for r in shared_industries]
    m0 = mat_summaries[0]
    m1 = mat_summaries[1] if len(mat_summaries) >= 2 else mat_summaries[0]

    exec_highlights = [
        {
            "tone": "navy",
            "tag": "下游企业池与体量对比",
            "title": pool_title,
            "body": (
                "".join(
                    f"「{m['material']}」检索展示 {m['pool_total_display']}。{m['sample_note']}"
                    for m in mat_summaries
                )
            ),
        },
        {
            "tone": "ok",
            "tag": "外贸渗透与已验厂密度",
            "title": density_title,
            "body": (
                "；".join(
                    f"「{m['material']}」外贸下游 {m['foreign_total_display']}（占比 {m['foreign_ratio_display']}），已验厂 {m['inspected_total_display']}（密度 {m['inspected_density_display']}）"
                    for m in mat_summaries
                )
                + "。有验厂记录的企业可先查验厂日期和适用产品。其他企业可通过产品资料和现场核查确认生产能力。"
            ),
        },
        {
            "tone": "accent",
            "tag": "下游行业重合与专属生态",
            "title": (
                f"重合下游行业 {len(shared_industries)} 个（{'、'.join(shared_ind_names[:3])}）"
                if shared_industries
                else "下游应用行业呈完全错位互补格局"
            ),
            "body": (
                f"全部 {len(all_industry_rows)} 个下游行业中，重合应用方向 {len(shared_industries)} 个"
                + (f"（{'、'.join(shared_ind_names)}）" if shared_ind_names else "")
                + f"，各材料专属行业 {len(exclusive_industries)} 个："
                + "；".join(
                    f"「{m['material']}」核心覆盖 {m['top_industries_display']}"
                    for m in mat_summaries
                )
                + "，可先核实这些行业是否有同时采购两类材料的需求。"
            ),
        },
        {
            "tone": "warn" if not overlapping_enterprises else "ok",
            "tag": "省域集群与跨材料重合买家",
            "title": (
                f"发现 {len(overlapping_enterprises)} 家双材料重合买家 · 省域重合度约 {prov_jaccard:.1f}%"
                if overlapping_enterprises
                else "样本跨材料重合买家 0 家"
            ),
            "body": (
                f"省域分布共覆盖 {len(prov_rows)} 个省份，重合省份 {len(shared_provinces)} 个（重合度约 {prov_jaccard:.1f}%）："
                + f"「{m0['material']}」主产带聚焦 {m0['top_provinces_display']}，"
                + (f"「{m1['material']}」聚焦 {m1['top_provinces_display']}；" if len(mat_summaries) >= 2 else "")
                + (
                    f"共识别 {len(overlapping_enterprises)} 家同时命中多材料的下游企业（如「{overlapping_enterprises[0]['name']}」），适合优先推进多品类打包方案。"
                    if overlapping_enterprises
                    else "当前采集样本中未出现同时命中两类材料的重合企业。"
                )
            ),
        },
    ]

    caliber_formal = {
        "data_scope": (
            f"对标材料为「{subject_label}」，分别采集各材料下游产品目录和多页下游企业样本（跨材料合并后 {len(enterprise_map)} 家唯一主体）。"
            + (sampling_scope if sampling_scope else "同时采集外贸属性下游企业计数和已验厂企业计数。")
            + "全库在营同名主体数作独立参照。"
        ),
        "reference_basis": "公开产业链上下游知识图谱、企业工商注册与成立年限公示、第三方验厂及外贸属性标签。",
        "attention_points": [
            "下游企业检索按单关键词展示，触达 1,000 条上限时实际主体总量未知，外贸及验厂比例按可核实的口径列示。",
            "重合企业样本边界：跨材料重合下游企业基于本次各材料已采集的样本池做唯一标识与名称精确交集，受分页样本覆盖范围约束。",
            "相对雷达图以各材料可比指标的组内最大值为 100 分。跨材料总量无法核实时，用各材料样本数及样本属性进行对照。",
            "同名主体独立参照：全库在营同名主体统计仅反映企业名称含材料关键词的注册主体数，与下游应用买家池口径独立、不作混同。",
        ],
    }
    caliber_formal["attention_text"] = " ".join(f"{i}. {p}" for i, p in enumerate(caliber_formal["attention_points"], start=1))

    metrics = [
        {"label": "对标材料数量", "value": f"{len(mat_summaries)} 类", "hint": subject_label},
        {"label": "合并下游行业数", "value": f"{len(all_industry_rows)} 个", "hint": f"重合行业 {len(shared_industries)} 个 · 专属行业 {len(exclusive_industries)} 个"},
        {"label": "跨材料去重企业样本", "value": f"{len(enterprise_map):,} 家", "hint": " ".join(f"「{m['material']}」{m['sample_note']}" for m in mat_summaries)},
        {"label": "已验厂企业对照", "value": " / ".join(f"{m['material']} {m['inspected_total_display']}" for m in mat_summaries), "hint": "独立验厂过滤接口计数"},
        {"label": "重合省域 / 重合度", "value": f"{len(shared_provinces)} 省（约 {prov_jaccard:.1f}%）", "hint": f"共覆盖 {len(prov_rows)} 个省份"},
        {"label": "跨材料重合买家", "value": f"{len(overlapping_enterprises)} 家", "hint": "基于已采样本唯一标识与名称精确交集"},
    ]

    compare_model = {
        "subject_name": subject_label,
        "materials": mat_names,
        "material_summaries": mat_summaries,
        "all_industries": all_industry_rows,
        "shared_industries": shared_industries,
        "exclusive_industries": exclusive_industries,
        "province_comparison": prov_rows,
        "shared_provinces_count": len(shared_provinces),
        "province_jaccard_pct": prov_jaccard,
        "overlapping_enterprises": overlapping_enterprises,
        "representative_enterprises": all_rep_enterprises,
        "charts": charts,
        "executive_highlights": exec_highlights,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene,
    }

    populated = sum(
        1 for x in (mat_summaries, all_industry_rows, prov_rows, all_rep_enterprises, charts)
        if x
    )
    quality_report = {
        "total_sections": 5,
        "populated_sections": populated,
        "empty_sections": 5 - populated,
        "coverage_pct": round(populated / 5 * 100),
    }

    return {
        "schema_version": "v2",
        "report_type": "supply_material_compare",
        "title": f"“{subject_label}” 多材料下游应用生态横向对比报告",
        "subject": {
            "keywords": ",".join(mat_names),
            "matchKeyword": subject_label,
            "materials": mat_names,
            "scenario_mode": "compare",
        },
        "abstract": exec_highlights[0]["body"],
        "summary": " ".join(c["body"] for c in exec_highlights[:2]),
        "executive_highlights": exec_highlights,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_highlights],
        "metrics": metrics,
        "caliber": {
            "match_target": subject_label,
            "match_type": f"多材料横向对比：{'、'.join(mat_names)}",
            "data_scope": caliber_formal["data_scope"],
            "reference_basis": caliber_formal["reference_basis"],
            "limit": caliber_formal["attention_text"],
            "products": ["下游产品", "下游企业", "高级筛选企业数量"],
        },
        "core_analysis": {
            "scenario_mode": "compare",
            "material_compare": compare_model,
        },
        "representative_records": [
            {
                "材料": e["material"],
                "企业名称": e["name"],
                "地区": e["region"],
                "验厂状态": e["inspection_label"],
                "主营产品": e["main_products"],
            }
            for e in all_rep_enterprises[:20]
        ],
        "insights": [
            {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["title"], "interpretation": c["body"]}
            for c in exec_highlights
        ],
        "data_source": {
            "mcp_server": "supply-mcp-server",
            "scenario_mode": "compare",
            "products": [
                {"name": "下游产品", "product_id": "68c02b268cc760ff46ee93c3"},
                {"name": "下游企业", "product_id": "68c02fb58cc760ff46ee948e"},
                {"name": "高级筛选企业数量", "product_id": "690342962e32082a0cfd003a"},
            ],
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "data_hygiene": hygiene,
            "quality_report": quality_report,
        },
    }


@paid_call_scope
def collect_material_compare_live(
    materials: Sequence[str],
    *,
    address: Optional[str] = None,
    page_size: int = 50,
    max_pages: int = 6,
    sampling_options: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Collect real live multi-material downstream ecosystem comparison via single-MCP loop."""
    ps = min(max(int(page_size), 1), MAX_DOWNSTREAM_PAGE_SIZE)
    clean_mats = [m.strip() for m in materials if str(m or "").strip()]
    if len(clean_mats) < 2:
        raise ValueError("--compare 至少需要 2 个逗号分隔的材料/产品关键词（如：碳化硅,氮化镓）")
    if sampling_options is not None:
        from compose_report import _collect_downstream_by_province, _downstream_sampling_options
        from page_checkpoint import _observation_day

        provinces, periods, split_depth, leaf_pages = _downstream_sampling_options(
            {**sampling_options, "address": address}, max_pages,
        )
        observation_day = _observation_day() if leaf_pages else None
    else:
        provinces = []

    inputs: List[Dict[str, Any]] = []
    pag_sources: Dict[str, Any] = {}
    interrupted = False
    for mat in clean_mats[:5]:
        if inputs and provinces and leaf_pages and _observation_day() != observation_day:
            interrupted = True
            break
        raw_prods = safe_call_tool(T_PRODUCTS, {"keywords": mat})
        ent_args: Dict[str, Any] = {"keywords": mat, "pageSize": ps}
        if address:
            ent_args["address"] = address
        if provinces:
            raw_ents = _collect_downstream_by_province(
                ent_args, provinces, max_pages, founded_periods=periods, split_depth=split_depth,
                leaf_pages=leaf_pages, observation_day=observation_day,
            )
        else:
            raw_ents = collect_detail_pages(
                safe_call_tool, T_ENTERPRISES, ent_args, get_rows=_first_list, get_total=_safe_total,
                is_error=is_api_error, max_pages=max_pages,
            )
        pag_sources[f"{mat}下游企业"] = raw_ents

        ft_args: Dict[str, Any] = {"keywords": mat, "isForeignTrade": "是", "pageSize": 1, "pageIndex": 1}
        fi_args: Dict[str, Any] = {"keywords": mat, "factoryInspectionType": "是", "pageSize": 1, "pageIndex": 1}
        if address:
            ft_args["address"] = address
            fi_args["address"] = address
        hold = provinces and raw_ents["_pagination"]["stop_reason"] in {
            "billing_unconfirmed", "observation_day_changed", "checkpoint_interrupted", "error",
        }
        ft_res = None if provinces else safe_call_tool(T_ENTERPRISES, ft_args)
        fi_res = None if provinces else safe_call_tool(T_ENTERPRISES, fi_args)
        adv_res = None
        if not hold:
            adv_res, _ = call_advanced_filter_safe(T_FILTER_COUNT, {"operStatus": "营业", "name": mat})

        inputs.append({
            "material": mat,
            "raw_products": raw_prods,
            "raw_enterprises": raw_ents,
            "foreign_total": _safe_total(ft_res),
            "foreign_capped": downstream_count_capped(ft_res),
            "inspected_total": _safe_total(fi_res),
            "inspected_capped": downstream_count_capped(fi_res),
            "namesake_total": _safe_total(adv_res),
        })
        if hold:
            interrupted = True
            break

    sampling_scope = ""
    if provinces:
        sampling_scope = f"各材料的企业样本覆盖本次选择的省份（{'、'.join(provinces)}）"
        if periods:
            sampling_scope += "及成立日期区间（" + "、".join(f"{start} 至 {end}" for start, end in periods) + "）"
        sampling_scope += "，属性按样本计算。"
        if leaf_pages:
            pages = sum(raw["_pagination"]["leaf_pages_succeeded"] for raw in pag_sources.values())
            sampling_scope += f"同一采集日内为通过校验的末层区间补采 {pages} 页。"
            repeated = sum(raw["_pagination"].get("leaf_overlap_rows", 0) for raw in pag_sources.values())
            if repeated:
                sampling_scope += f"剔除跨页重复记录 {repeated} 条，保留新增企业，出现重叠的区间停止翻页。"
            affected = [
                name for name, raw in pag_sources.items()
                if raw["_pagination"].get("unfinished_leaf_partitions")
            ]
            if affected:
                sampling_scope += f"{'、'.join(affected)}的末层补采中止，报告采用已校验的样本。"
        if len(inputs) < len(clean_mats[:5]):
            sampling_scope += f"尚未采集{'、'.join(clean_mats[len(inputs):5])}。"
        elif interrupted:
            sampling_scope += "部分企业明细采集已中止，报告采用已校验的样本。"
    report = _build_material_compare_bundle(inputs, dry_run=False, sampling_scope=sampling_scope)
    pag_map = {k: v["_pagination"] for k, v in pag_sources.items() if isinstance(v, dict) and isinstance(v.get("_pagination"), dict)}
    if pag_map:
        report.setdefault("data_source", {})["pagination"] = pag_map
    return report


def build_dry_run_compare(materials: Sequence[str] = ("碳化硅", "氮化镓")) -> Dict[str, Any]:
    """Offline dry-run fixture for multi-material comparison scenario."""
    mats = [m.strip() for m in materials if str(m or "").strip()]
    if len(mats) < 2:
        mats = ["碳化硅", "氮化镓"]
    m1, m2 = mats[0], mats[1]
    inputs = [
        {
            "material": m1,
            "raw_products": {
                "total": 4,
                "resultList": [
                    {"industry": "航空航天", "products": ["高温结构件", "发动机热端器件", "耐热喷管"]},
                    {"industry": "新能源汽车", "products": ["电驱逆变器", "车载充电机", "DC-DC模块"]},
                    {"industry": "光伏行业", "products": ["光伏逆变器", "储能变流器"]},
                    {"industry": "精密机械", "products": ["碳化硅喷嘴", "高温窑具", "机械密封环"]},
                ],
            },
            "raw_enterprises": {
                "total": 60,
                "resultList": [
                    {
                        "enterpriseId": "DRY-C-1", "name": "示例华东宽禁带半导体有限公司",
                        "province": "广东省", "city": "深圳市", "factoryInspectionType": "已验厂", "isFactoryEnterprise": "是",
                        "foundTime": "2012-05-10", "regCapital": {"coinType": "人民币", "origin": "5000.00万人民币", "value": 50000000.0}, "regCapitalRmb": 50000000.0,
                        "mainProducts": ["功率模块", "电驱逆变器"], "factoryRecommendReason": [{"headWord": "功率模块", "tailWord": m1, "reason": f"{m1}适用于高压高效率功率模块。"}],
                    },
                    {
                        "enterpriseId": "DRY-C-2", "name": "示例齐鲁特种陶瓷制造有限公司",
                        "province": "山东省", "city": "潍坊市", "factoryInspectionType": "其他", "isFactoryEnterprise": "是",
                        "foundTime": "2010-08-18", "regCapital": {"coinType": "人民币", "origin": "1200.00万人民币", "value": 12000000.0}, "regCapitalRmb": 12000000.0,
                        "mainProducts": ["碳化硅喷嘴", "耐磨陶瓷"], "factoryRecommendReason": [{"headWord": "碳化硅喷嘴", "tailWord": m1, "reason": f"{m1}具备优异耐高温耐磨性能。"}],
                    },
                ],
            },
            "foreign_total": 28,
            "inspected_total": 4,
            "namesake_total": 220,
        },
        {
            "material": m2,
            "raw_products": {
                "total": 5,
                "resultList": [
                    {"industry": "航空航天", "products": ["相控阵雷达功放", "星载通信器件"]},
                    {"industry": "电子行业", "products": ["快充充电器", "功率晶体管", "集成电路", "LED驱动"]},
                    {"industry": "光电行业", "products": ["光学光源", "激光二极管", "光电传感器"]},
                    {"industry": "能源行业", "products": ["数据中心电源", "通信基站电源"]},
                    {"industry": "医疗行业", "products": ["医疗影像电源", "激光治疗仪"]},
                ],
            },
            "raw_enterprises": {
                "total": 480,
                "resultList": [
                    {
                        "enterpriseId": "DRY-C-1", "name": "示例华东宽禁带半导体有限公司",
                        "province": "广东省", "city": "深圳市", "factoryInspectionType": "已验厂", "isFactoryEnterprise": "是",
                        "foundTime": "2012-05-10", "regCapital": {"coinType": "人民币", "origin": "5000.00万人民币", "value": 50000000.0}, "regCapitalRmb": 50000000.0,
                        "mainProducts": ["功率模块", "氮化镓快充器件"], "factoryRecommendReason": [{"headWord": "快充器件", "tailWord": m2, "reason": f"{m2}高频开关特性适配高密度快充器件。"}],
                    },
                    {
                        "enterpriseId": "DRY-C-3", "name": "示例长三角光电元器件有限公司",
                        "province": "浙江省", "city": "杭州市", "factoryInspectionType": "已验厂", "isFactoryEnterprise": "是",
                        "foundTime": "2015-03-20", "regCapital": {"coinType": "人民币", "origin": "3000.00万人民币", "value": 30000000.0}, "regCapitalRmb": 30000000.0,
                        "mainProducts": ["LED器件", "激光二极管"], "factoryRecommendReason": [{"headWord": "LED器件", "tailWord": m2, "reason": f"{m2}直接带隙特性适合蓝绿光LED制造。"}],
                    },
                ],
            },
            "foreign_total": 310,
            "inspected_total": 145,
            "namesake_total": 18,
        },
    ]
    return _build_material_compare_bundle(inputs, dry_run=True)
