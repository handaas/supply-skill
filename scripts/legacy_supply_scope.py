"""Correct display-limit claims when rendering older supply snapshots."""
from typing import Any

from supply_scenarios import DOWNSTREAM_DISPLAY_LIMIT

LIMIT = f"{DOWNSTREAM_DISPLAY_LIMIT:,}"
CAP = f"{LIMIT} 条展示上限"
LIMIT_DISPLAY = f"{LIMIT} 条（展示上限）"
LIMIT_NOTE = f"下游检索已达 {CAP}，实际主体总量未知。"


def _mark_pagination(meta: dict[str, Any], unique: int) -> None:
    total = meta["upstream_total"]
    meta.update(
        upstream_total=None, latest_total=None, total_pages=None, source_exhausted=False,
        remaining_rows=None, unfetched_rows=None, remaining_pages=None,
        visible_total=total, upstream_display_total=total, latest_display_total=meta.get("latest_total"),
        at_display_limit=True, limit_reached=True, display_limit=DOWNSTREAM_DISPLAY_LIMIT,
        total_is_reliable=False, rows_unique=unique,
    )
    if meta.get("stop_reason") == "total_exhausted":
        meta["stop_reason"] = "capped_total"


def _sample(meta: dict[str, Any], unique: int) -> dict[str, Any]:
    raw = meta.get("rows_accepted", meta.get("rows_fetched"))
    note = f"去重后保留 {unique:,} 家企业样本。"
    if isinstance(raw, int):
        note = f"本次采纳原始明细 {raw:,} 条，" + note
    return {
        "at_display_limit": True, "reliable_total": False,
        "upstream_display_total": meta["visible_total"],
        "raw_rows": raw, "unique_enterprises": unique, "note": note + LIMIT_NOTE,
    }


def _fix_standard(bundle: dict[str, Any], meta: dict[str, Any]) -> None:
    from compose_report import build_abstract
    from supply_conclusions import synthesize_supply_conclusions

    core = bundle["core_analysis"]
    unique = len(core.get("enterprise_records") or [])
    _mark_pagination(meta, unique)
    sample = _sample(meta, unique)
    core["downstream_sample"] = sample
    factor = core.get("factory_qualification") or {}
    inspected = factor.pop("全池已验厂数", None)
    if isinstance(inspected, int):
        factor["已验厂登记量"] = inspected

    for row in core.get("sections", []):
        if row.get("key") == "enterprise_records":
            row["note"] = sample["note"]

    for metric in bundle.get("metrics", []):
        if metric.get("label") == "下游企业数":
            metric.update(label="下游企业检索展示上限", value=f"{LIMIT} 条", hint=sample["note"])

    caliber = bundle.setdefault("caliber", {})
    caliber["data_scope"] = " ".join(filter(None, (caliber.get("data_scope"), sample["note"])))
    summary = build_abstract(bundle.get("subject") or {}, core, bundle.get("metrics") or [])
    bundle["abstract"] = bundle["summary"] = summary + sample["note"]
    bundle.pop("executive_highlights", None)
    bundle["executive_summary"] = [sample["note"]]
    bundle["insights"] = []
    core.pop("supply_conclusions", None)
    synthesize_supply_conclusions(bundle)


def _fix_compare_charts(model: dict[str, Any]) -> None:
    materials = model["material_summaries"]
    axes = [
        ("industry_count", "下游行业广度"), ("sample_count", "去重样本数"),
        ("factory_pct", "样本工厂型占比"), ("mature_10y_pct", "样本10年+成熟度"),
    ]
    maxima = {key: max(row.get(key) or 0 for row in materials) for key, _ in axes}
    charts = model.setdefault("charts", {})
    charts["ecosystem_radar"] = {
        "type": "radar",
        "indicators": [{"name": label, "max": 100} for _, label in axes],
        "series": [
            {"name": row["material"], "value": [
                round((row.get(key) or 0) / maxima[key] * 100, 1) if maxima[key] else 0
                for key, _ in axes
            ]}
            for row in materials
        ],
    }
    if chart := charts.get("pool_grouped_bar"):
        chart.update(
            unit="条",
            names=["下游检索展示量", "外贸下游登记量", "已验厂登记量", "在营同名记录(独立)"],
        )


def _filtered_count(record: dict[str, Any], key: str) -> str:
    total = record.get(key)
    if not isinstance(total, int):
        return "未披露"
    return LIMIT_DISPLAY if total >= DOWNSTREAM_DISPLAY_LIMIT else f"{total:,} 条"


def _fix_compare_copy(bundle: dict[str, Any], model: dict[str, Any], names: set[str]) -> None:
    materials = model["material_summaries"]
    samples, attributes, hints = [], [], []
    for row in materials:
        name = row["material"]
        count = f"{row['sample_count']:,} 家"
        samples.append(
            f"「{name}」{row['sample_note']}" if name in names
            else f"「{name}」检索显示 {row['pool_total_display']}，本次去重样本 {count}。"
        )
        attributes.append(
            f"「{name}」外贸登记 {row['foreign_total_display']}（{row['foreign_ratio_display']}），"
            f"已验厂登记 {row['inspected_total_display']}（{row['inspected_density_display']}）。"
        )
        hints.append(
            f"{name} {count}（检索展示已达 {LIMIT} 条上限）" if name in names else f"{name} {count}"
        )
    card_tag_pool = "下游企业池与体量对比"
    card_tag_attributes = "外贸渗透与已验厂密度"
    cards = [
        {"tone": "navy", "tag": "下游检索与样本", "title": "下游检索展示量与去重样本", "body": "".join(samples)},
        {"tone": "ok", "tag": "外贸与验厂", "title": "外贸与已验厂登记量", "body": "".join(attributes)},
    ]
    cards.extend(
        card for card in model.get("executive_highlights", [])
        if card["tag"] not in (card_tag_pool, card_tag_attributes)
    )
    model["executive_highlights"] = bundle["executive_highlights"] = cards
    bundle["abstract"] = cards[0]["body"]
    bundle["summary"] = " ".join(card["body"] for card in cards[:2])
    bundle["executive_summary"] = [f"【{c['tag']}】{c['title']}。{c['body']}" for c in cards]
    bundle["insights"] = [
        {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["title"], "interpretation": c["body"]}
        for c in cards
    ]
    for metric in bundle.get("metrics", []):
        if metric.get("label") == "清洗有效企业样本":
            metric["hint"] = "、".join(hints)

    formal = model.setdefault("caliber_formal", {})
    points = [
        point for point in formal.get("attention_points", [])
        if not point.startswith(("检索上限说明", "相对雷达口径"))
    ]
    points = [
        f"{LIMIT_NOTE}触及上限的材料按去重样本列明细，外贸和验厂登记量分别展示。",
        "雷达图按各指标最大值为 100 分相对归一化，用于比较应用行业广度和已采样本特征。",
        *points,
    ]
    formal["attention_points"] = points
    formal["attention_text"] = " ".join(f"{i}. {point}" for i, point in enumerate(points, 1))
    bundle.setdefault("caliber", {})["limit"] = formal["attention_text"]

    for ds in (model, bundle["data_source"]):
        for row in ds.get("data_hygiene", {}).get("findings_and_actions", []):
            if row.get("问题类型") == "检索接口千级展示上限标注":
                row["发现情况"] = f"「{'、'.join(sorted(names))}」{LIMIT_NOTE}"
                row["处理方式"] = "分别列出展示上限、原始明细条数和去重样本数，触及上限的范围仅展示样本比例。"


def mark_legacy_display_limits(bundle: dict[str, Any]) -> bool:
    """Amend the compilation copy iff a known downstream search has an unmarked cap."""
    pagination = bundle["data_source"].get("pagination") or {}
    if not isinstance(pagination, dict):
        return False
    mode = bundle["data_source"]["scenario_mode"]
    core = bundle.get("core_analysis") or {}
    materials = (core.get("material_compare") or {}).get("material_summaries") or []
    candidates = (
        {f"{m['material']}下游企业": m for m in materials} if mode == "compare"
        else {"下游企业": None} if mode == "standard" and core else {}
    )
    capped = set()
    for scope, material in candidates.items():
        meta = pagination.get(scope)
        if not isinstance(meta, dict) or any(
            key in meta for key in ("at_display_limit", "limit_reached", "total_is_reliable")
        ):
            continue
        total = meta.get("upstream_total")
        if not isinstance(total, int) or total < DOWNSTREAM_DISPLAY_LIMIT:
            continue
        if material is None:
            _fix_standard(bundle, meta)
            return True
        _mark_pagination(meta, material["sample_count"])
        sample = _sample(meta, material["sample_count"])
        material.update(
            pool_total=None, pool_total_comparable=False, pool_total_display=LIMIT_DISPLAY,
            sample_evidence=sample, sample_note=sample["note"],
            foreign_ratio_pct=None, foreign_ratio_display="总体占比未知",
            inspected_density_pct=None, inspected_density_display="总体密度未知",
            foreign_total_display=_filtered_count(material, "foreign_total"),
            inspected_total_display=_filtered_count(material, "inspected_total"),
        )
        capped.add(material["material"])

    if not capped:
        return False
    model = core["material_compare"]
    _fix_compare_charts(model)
    _fix_compare_copy(bundle, model, capped)
    return True
