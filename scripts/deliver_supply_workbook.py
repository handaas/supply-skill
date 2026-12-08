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
    kw = str(subject.get("keywords") or subject.get("matchKeyword") or "产业链下游")

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "总览与口径"
    ws1["A1"] = f"{kw} · 产业链下游拓客跟进台账"
    ws1["A1"].font = TITLE_FONT
    ws1.merge_cells("A1:D1")
    meta_rows = [
        ["检索关键词", kw],
        ["地区限定", subject.get("address") or "全国"],
        ["数据范围", caliber.get("data_scope") or "产业链下游产品目录、下游候选企业及关联应用逻辑"],
        ["参考依据", caliber.get("reference_basis") or "公开企业工商主营、产业链知识图谱及验厂认证公开信息"],
        ["需要注意的点", caliber.get("limit") or "样本反映当前检索条件下命中的下游候选池，商务跟进前建议结合最新采购需求核实。"],
    ]
    _write_table(ws1, 3, ["口径项", "说明"], meta_rows)
    ws1.column_dimensions["A"].width = 18
    ws1.column_dimensions["B"].width = 88

    # Sheet 2: 下游候选企业 CRM 清单
    ws2 = wb.create_sheet("下游候选企业CRM")
    ws2["A1"] = "下游候选企业拓客跟进清单"
    ws2["A1"].font = TITLE_FONT
    ents = list(core.get("enterprise_records") or [])
    rels = {str(r.get("企业名称") or ""): r for r in (core.get("product_relation") or []) if isinstance(r, Mapping)}
    ent_rows = []
    for idx, e in enumerate(ents, start=1):
        nm = str(e.get("企业名称") or "-")
        rel = rels.get(nm) or {}
        ent_rows.append([
            idx, nm, rel.get("下游产品", "-"), e.get("主营产品", "-"),
            e.get("地区") or e.get("城市") or e.get("地址") or "-",
            e.get("工厂型企业") or "-", e.get("是否已验厂") or "-",
            rel.get("关联理由", "-"), "待跟进",
        ])
    end_r = _write_table(ws2, 3, ["序号", "企业名称", "命中下游产品", "主营产品", "地区", "工厂属性", "验厂状态", "产业链关联理由", "跟进状态"], ent_rows)
    if ent_rows:
        dv = DataValidation(type="list", formula1='"待跟进,已触达,送样测试,商务报价,暂不匹配"', allow_blank=True)
        ws2.add_data_validation(dv)
        dv.add(f"I4:I{end_r - 1}")
    for i, w in enumerate((7, 30, 18, 34, 16, 12, 12, 42, 14), start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    # Sheet 3: 下游行业与产品映射
    ws3 = wb.create_sheet("下游行业与产品映射")
    ws3["A1"] = "下游行业与配套产品目录"
    ws3["A1"].font = TITLE_FONT
    prod_rows = [[r.get("下游行业", "-"), r.get("下游产品", "-")] for r in (core.get("product_records") or [])]
    _write_table(ws3, 3, ["下游行业", "配套下游产品"], prod_rows)
    ws3.column_dimensions["A"].width = 24
    ws3.column_dimensions["B"].width = 76

    # Sheet 4: 城市分布与口径注释
    ws4 = wb.create_sheet("城市分布与术语注释")
    ws4["A1"] = "下游企业城市分布与指标口径注释"
    ws4["A1"].font = TITLE_FONT
    reg_rows = [[r.get("城市", "-"), r.get("企业数", "-")] for r in (core.get("region_dist") or [])]
    r_next = _write_table(ws4, 3, ["城市", "候选企业数"], reg_rows)
    gloss_rows = [
        ["下游产品映射", "基于关键词在产业链知识图谱中匹配的应用场景与下游产品类目。"],
        ["工厂型/已验厂占比", "基于本次展示候选企业样本统计的制造属性与第三方验厂状态。"],
        ["高级筛选独立口径", "高级企业筛选面向全库条件过滤，与关键词下游候选池为独立维度。"],
        ["空值符号（- vs 0）", "“-”表示公开渠道未披露该字段；“0”表示经核查确认的零值。"],
    ]
    _write_table(ws4, r_next + 2, ["指标口径与专业术语注释", "口径解释"], gloss_rows)
    ws4.column_dimensions["A"].width = 26
    ws4.column_dimensions["B"].width = 72

    wb.save(out_path)
    return out_path
