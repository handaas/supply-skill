#!/usr/bin/env python3
"""V2 Supply-Chain Downstream Customer CRM Workbook (.xlsx) for supply-skill."""
from __future__ import annotations

import json
import pathlib
from typing import Any, Dict, List, Mapping

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

NAVY_FILL = PatternFill("solid", fgColor="0F3A6E")
SUB_FILL = PatternFill("solid", fgColor="E8F2FC")
ZEBRA_FILL = PatternFill("solid", fgColor="F8FAFC")
HEAD_FONT = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Microsoft YaHei", size=13, bold=True, color="0F3A6E")
BODY_FONT = Font(name="Microsoft YaHei", size=10, color="0F172A")
THIN = Side(border_style="thin", color="CBD5E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _safe(v: Any) -> str:
    if v in (None, "", [], {}):
        return "-"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    s = str(v)
    if s.startswith("["):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                return "、".join(str(x) for x in arr[:10])
        except Exception:
            pass
    return s


def _supply_excel_copy(value: Any) -> str:
    text = str(value if value is not None else "-")
    for old, new in (
        ("公开企业工商主营、产业链知识图谱及验厂认证公开信息", "公开工商登记、主营产品、产业链目录和验厂记录"),
        ("下游产品、下游企业明细、高级筛选企业清单", "下游产品、相关企业和按企业条件筛选的名录。"),
        ("本次采纳原始明细", "本次查阅企业记录"),
        ("高级筛选是独立的全库企业筛选，不与关键词下游产品/企业结果求交集；清单最多返回 500 条。", "按企业条件从全库筛选，最多显示 500 条。下游产品和企业另按关键词查询。"),
        ("，二者分层对照", ""),
        ("仅对明确声明人民币及单位的记录执行万元换算与分档", "只对注明人民币和金额单位的记录换算为万元并分组"),
        ("未声明单位记录单列未披露", "未注明金额单位的记录列为未披露"),
        ("下游产品关联记录", "下游行业分组记录"),
        ("按下游行业分组的记录数；非 SKU/产品条目数", "按下游行业分组后的记录数"),
        ("有下游行业标签的分组数；未返回行业的记录不计入", "只统计列明行业名称的分组"),
        ("下游产品条目最多的有标签行业（非企业样本）", "有行业名称的分组中，下游产品条目最多的一组"),
        ("已返回城市数", "样本覆盖城市数"),
        ("当前企业样本中的城市数，不代表全部命中企业", "按本表企业名单统计涉及的城市"),
        ("已返回城市CR3", "企业数前三城市的合计占比（CR3）"),
    ):
        text = text.replace(old, new)
    return text



def _write_table(ws, start_row: int, headers: List[str], rows: List[List[Any]]) -> int:
    for col, h in enumerate(headers, start=1):
        c = ws.cell(row=start_row, column=col, value=h)
        c.fill = NAVY_FILL
        c.font = HEAD_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = BORDER
    ws.row_dimensions[start_row].height = 24
    r = start_row + 1
    for idx, row in enumerate(rows):
        for col, val in enumerate(row, start=1):
            c = ws.cell(row=r, column=col, value=_safe(val))
            c.font = BODY_FONT
            c.border = BORDER
            c.alignment = Alignment(vertical="top", wrap_text=True)
            if idx % 2 == 1:
                c.fill = ZEBRA_FILL
        r += 1
    return r


def build_supply_workbook(payload: Mapping[str, Any], out_path: pathlib.Path) -> pathlib.Path:
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subject = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    caliber = payload.get("caliber") or {}
    strat = core.get("stratification") or {}
    reason_hl = core.get("reason_highlights") or {}
    kw = str(subject.get("keywords") or subject.get("matchKeyword") or "产业链下游")

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "总览与口径"
    ws1["A1"] = f"{kw} · 产业链下游拓客跟进台账"
    ws1["A1"].font = TITLE_FONT
    ws1.merge_cells("A1:D1")
    meta_rows = [
        ["检索关键词", kw],
        ["下游企业地区", "、".join(subject.get("sample_provinces") or []) or subject.get("address") or "全国"],
        ["数据范围", _supply_excel_copy(caliber.get("data_scope") or "下游产品目录、相关企业名录和产品用途")],
        ["参考依据", _supply_excel_copy(caliber.get("reference_basis") or "公开工商登记、主营产品、产业链目录和验厂记录")],
        ["需要注意的点", _supply_excel_copy(caliber.get("limit") or "名单按所选产品和地区检索。跟进前请向企业确认采购需求。")],
    ]
    r_next = _write_table(ws1, 3, ["口径项", "说明"], meta_rows)
    metrics = [m for m in (payload.get("metrics") or []) if isinstance(m, Mapping)]
    if metrics:
        m_rows = [[_supply_excel_copy(m.get("label")), m.get("value", "-"), _supply_excel_copy(m.get("hint"))] for m in metrics]
        _write_table(ws1, r_next + 2, ["样本统计", "数值", "口径说明"], m_rows)
    ws1.column_dimensions["A"].width = 22
    ws1.column_dimensions["B"].width = 36
    ws1.column_dimensions["C"].width = 54

    # Sheet 2: 下游候选企业 CRM 清单
    ws2 = wb.create_sheet("下游候选企业")
    ws2["A1"] = "下游候选企业与商务跟进"
    ws2["A1"].font = TITLE_FONT
    ents = list(core.get("enterprise_records") or [])
    rels = {str(r.get("企业名称") or ""): r for r in (core.get("product_relation") or []) if isinstance(r, Mapping)}
    ent_rows = []
    for idx, e in enumerate(ents, start=1):
        nm = str(e.get("企业名称") or "-")
        rel = rels.get(nm) or {}
        ent_rows.append([
            idx, nm, e.get("命中下游产品") or rel.get("下游产品", "-"), e.get("主营产品", "-"),
            e.get("地区") or e.get("城市") or e.get("省份") or "-",
            e.get("注册资本", "-"), e.get("成立时间", "-"),
            e.get("工厂型企业") or "-", e.get("是否已验厂") or "-",
            e.get("跟进优先级") or "-",
            e.get("推荐理由") or rel.get("关联理由", "-"), "待跟进",
        ])
    end_r = _write_table(
        ws2, 3,
        ["序号", "企业名称", "相关下游产品", "主营产品", "地区", "注册资本", "成立时间", "工厂属性", "验厂状态", "跟进优先级", "产业链关联理由", "跟进状态"],
        ent_rows,
    )
    if ent_rows:
        dv = DataValidation(type="list", formula1='"待跟进,已联系,送样测试,商务报价,暂不匹配"', allow_blank=True)
        ws2.add_data_validation(dv)
        dv.add(f"L4:L{end_r - 1}")
    for i, w in enumerate((7, 30, 16, 32, 16, 16, 12, 11, 11, 22, 42, 13), start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    # Sheet 3: 下游行业与产品
    ws3 = wb.create_sheet("下游行业与产品")
    ws3["A1"] = "下游行业与配套产品目录"
    ws3["A1"].font = TITLE_FONT
    prod_rows = [[r.get("下游行业", "-"), r.get("下游产品", "-")] for r in (core.get("product_records") or [])]
    r3 = _write_table(ws3, 3, ["下游行业", "配套下游产品"], prod_rows)
    clusters = list(reason_hl.get("clusters") or [])
    if clusters:
        cl_rows = [
            [c.get("downstream_product", "-"), c.get("enterprise_count", 0), c.get("inspected_count", 0), c.get("samples_display", "-"), c.get("rationale", "-")]
            for c in clusters
        ]
        _write_table(ws3, r3 + 2, ["关联企业较多的产品", "关联企业数", "其中已验厂", "代表企业", "产品用途"], cl_rows)
    for i, w in enumerate((22, 44, 14, 34, 48), start=1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    # Sheet 4: 注册资本、成立年限及跟进
    ws4 = wb.create_sheet("注册资本、成立年限及跟进")
    ws4["A1"] = "注册资本、成立年限和跟进顺序"
    ws4["A1"].font = TITLE_FONT
    cap_rows = [[r.get("tier", "-"), r.get("count", 0), r.get("share_display", "-")] for r in (strat.get("capital_tiers") or [])]
    r4 = _write_table(ws4, 3, ["注册资本分档", "企业数", "占比（推算）"], cap_rows or [["暂无", 0, "-"]])
    age_rows = [[r.get("bracket", "-"), r.get("count", 0), r.get("share_display", "-")] for r in (strat.get("age_brackets") or [])]
    r4 = _write_table(ws4, r4 + 2, ["成立年限", "企业数", "占比（推算）"], age_rows or [["暂无", 0, "-"]])
    prio_rows = [[r.get("tier", "-"), r.get("count", 0), r.get("share_display", "-")] for r in (strat.get("priority_tiers") or [])]
    _write_table(ws4, r4 + 2, ["商务跟进优先级", "企业数", "占比（推算）"], prio_rows or [["暂无", 0, "-"]])
    for i, w in enumerate((28, 14, 18), start=1):
        ws4.column_dimensions[get_column_letter(i)].width = w

    # Sheet 5: 城市分布与口径注释
    ws5 = wb.create_sheet("城市分布与术语注释")
    ws5["A1"] = "下游企业城市分布与统计说明"
    ws5["A1"].font = TITLE_FONT
    reg_rows = [[r.get("城市", "-"), r.get("企业数", "-")] for r in (core.get("region_dist") or [])]
    r_next5 = _write_table(ws5, 3, ["城市", "候选企业数"], reg_rows)
    gloss_rows = [
        ["下游产品映射", "按关键词查找产业链目录中的下游产品及其用途。"],
        ["工厂型/已验厂占比", "以名单中的去重企业数为分母，分别计算制造企业、已通过第三方验厂企业的占比。"],
        ["按企业条件筛选", "按企业条件筛选的范围为企业名录。表中下游企业按产品关键词查找。"],
        ["缺失值和零值", "“-”表示公开渠道未披露该字段；“0”表示经核查确认的零值。"],
    ]
    _write_table(ws5, r_next5 + 2, ["统计项目", "说明"], gloss_rows)
    ws5.column_dimensions["A"].width = 26
    ws5.column_dimensions["B"].width = 72

    wb.save(out_path)
    return out_path
