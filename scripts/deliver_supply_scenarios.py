#!/usr/bin/env python3
"""Bespoke V2 multi-format deliverables for supply-skill scenarios (`export_buyers`, `compare`, and shared DOCX).

Generates synchronized institutional deliverables:
  1. Flagship Dual-Mode HTML (Interactive Board + offline ECharts SVG + native @media print A4/PDF)
  2. Multi-sheet Excel CRM / Benchmarking Workbook (.xlsx)
  3. Editable Institutional Word Report (.docx) with full-bleed cover & 2x Retina Playwright figures
  4. Executive IM Decision Brief (.md)
"""
from __future__ import annotations

import html
import io
import json
import pathlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from deliver_supply_cockpit import describe_search_filters
from static_charts import embed_static_charts
from supply_scenarios import get_scenario_meta, resolve_scenario_mode
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    V2_ENHANCE_CSS,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)

# --------------------------------------------------------------------------- #
# Scenario-specific Glossaries
# --------------------------------------------------------------------------- #

SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "export_buyers": [
        ("外贸下游买家池", "按核心原料/材料关键词检索并叠加「外贸企业=是」条件命中的下游制造企业集合，用于精准聚焦具备出口导向的下游买家。"),
        ("占常规下游总池比（推算）", "外贸下游买家总数除以同关键词不限外贸属性的常规下游总池数，反映该材料下游客群的外向型渗透水平。"),
        ("第三方已验厂标识", "区分经第三方平台核验的「已验厂」制造企业与常规未验厂工厂，辅助外贸大单优先锁定资质透明主体。"),
        ("结构化应用关联逻辑", "逐家拆解目标企业主营产品与上游材料之间的工艺及性能适配逻辑，便于外贸销售与技术团队快速准备破冰方案。"),
        ("注册资本与成立年限梯队", "仅对原始字段明确声明币种与单位的记录执行万元人民币换算与规模分档，并按成立年限划分资深老厂与新锐主体。"),
        ("在营同名主体（独立参照）", "在设定的地区范围内，经营状态为「营业」且名称含检索材料关键词的企业数。未限定地区时按全国范围查询。该数量与下游买家池口径独立。"),
    ],
    "compare": [
        ("多材料下游生态对照", "在同一时间窗口下对多种材料分别提取下游行业/产品树、下游企业池、外贸渗透度与已验厂密度，直观呈现拓客难易与客群结构差异。"),
        ("下游检索千级上限", "单关键词下游企业检索展示上限为 1,000 条。触达上限时实际企业总量未知。"),
        ("已验厂密度（推算）", "可核对总量时，用独立验厂筛选命中量除以下游检索总量。仅有样本时，列示去重样本中的已验厂占比。"),
        ("省域集群重合度", "同时覆盖两种及以上材料的省份数占全部覆盖省份总数的推算比例，反映多材料区域销售网络的可复用程度。"),
        ("跨材料重合下游买家", "在各材料已采集的企业样本池中，按企业唯一标识与标准化名称求精确交集得到的双材料潜在客户，适合多品类联合方案突破。"),
        ("相对生态雷达", "对可比指标按组内最大值为 100 分进行归一化。"),
    ],
}


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _clean_text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    if isinstance(val, (list, tuple)):
        txt = "、".join(str(x).strip() for x in val if x not in (None, "", [], {}))
    else:
        txt = str(val)
    txt = sanitize_scope_copy(txt).replace("［", "【").replace("］", "】")
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or default


# --------------------------------------------------------------------------- #
# 1. Shared HTML Components (matching V2 visual standard)
# --------------------------------------------------------------------------- #

_SCENARIO_EXTRA_CSS = """
:root{--bg:#f4f7fb;--card:#ffffff;--ink:#0f172a;--muted:#64748b;--navy:#0f3a6e;--accent:#0284c7;--border:#dbe5f0;--badge:#e8f2fc;--badge-fg:#0b4f94;}
body.theme-dark{--bg:#09111f;--card:#101c30;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1d4ed8;--accent:#38bdf8;--border:#1e304d;--badge:#172b4d;--badge-fg:#93c5fd;}
*{box-sizing:border-box;}
html{scroll-behavior:smooth;}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei','Noto Sans CJK SC','Noto Sans SC','Source Han Sans SC','WenQuanYi Micro Hei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}
.topbar{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}
.topbar-title-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}
.topbar h1{margin:0;font-size:21px;letter-spacing:.2px;}
.hero-pill{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}
.sub{font-size:12px;opacity:.92;margin-top:5px;}
.actions{display:flex;gap:8px;flex-wrap:wrap;}
.btn{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}
.btn:hover{background:rgba(255,255,255,.24);}
.btn-primary{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}
.btn-mini{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:5px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}
.btn-mini:hover{background:var(--navy);color:#fff;border-color:var(--navy);}
.wrap{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}
.kpi{background:var(--card);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 15px;}
.kpi .label{font-size:12px;color:var(--muted);font-weight:600;}
.kpi .val{font-size:20px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}
body.theme-dark .kpi .val{color:var(--accent);}
.kpi .hint{font-size:11.5px;color:var(--muted);line-height:1.45;}
.chart-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;}
@media (max-width:920px){.chart-grid{grid-template-columns:1fr;}}
.chart-card{background:var(--bg);border:1px solid var(--border);border-radius:10px;padding:14px;}
.panel-title{font-weight:800;color:var(--navy);font-size:14px;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;}
body.theme-dark .panel-title{color:#93c5fd;}
.chart-sub{font-size:11.5px;color:var(--muted);margin-bottom:6px;}
.sc-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:10px;}
.sc-card{background:var(--bg);border:1px solid var(--border);border-left:4px solid var(--accent);border-radius:8px;padding:10px 12px;}
.sc-ind{font-size:12.5px;font-weight:800;color:var(--navy);margin-bottom:4px;display:flex;justify-content:space-between;align-items:center;}
body.theme-dark .sc-ind{color:#93c5fd;}
.sc-prods{font-size:12px;color:var(--ink);line-height:1.5;}
.filter-bar{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0;align-items:center;}
.filter-bar input{flex:1;min-width:220px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--ink);font-size:12px;}
.filter-bar select{padding:7px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--ink);font-size:12px;}
.cnt-pill{font-size:11.5px;color:var(--muted);font-weight:700;padding:4px 10px;border-radius:999px;background:var(--bg);border:1px solid var(--border);}
.table-wrap{overflow-x:auto;}
table{width:100%;border-collapse:collapse;font-size:12px;}
th{background:var(--navy);color:#fff;text-align:left;padding:9px 10px;white-space:nowrap;}
td{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}
.num-col{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:700;white-space:nowrap;}
.pill-ok{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}
.pill-warn{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}
.pill-muted{display:inline-block;padding:2px 8px;border-radius:999px;background:#f1f5f9;color:#475569;font-size:11px;font-weight:600;white-space:nowrap;}
body.theme-dark .pill-ok{background:rgba(22,163,74,.24);color:#86efac;}
body.theme-dark .pill-warn{background:rgba(217,119,6,.26);color:#fde68a;}
body.theme-dark .pill-muted{background:#1e293b;color:#94a3b8;}
.two-col{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;}
@media (max-width:860px){.two-col{grid-template-columns:1fr;}}
.row-extra{display:none;}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{display:table-row;}
.sub-head-row{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin:14px 0 8px;}
.sub-h3{margin:0;font-size:13.5px;font-weight:800;color:var(--navy);}
body.theme-dark .sub-h3{color:#93c5fd;}
@media print{
  .actions,.filter-bar,.btn-mini,.v2-quicknav{display:none !important;}
  .row-extra{display:table-row !important;}
  .chart-grid,.two-col{grid-template-columns:repeat(2,minmax(0,1fr)) !important;}
}
"""

_INTERACTIVE_JS = r"""
function filterTableRows(inputId, bodyId, selId, selCol){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var sv = (selId && document.getElementById(selId)) ? document.getElementById(selId).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || sv);
  var shown = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var okS = true;
    if(sv && typeof selCol === 'number'){
      var td = tr.children[selCol];
      okS = td ? td.textContent.trim().indexOf(sv) >= 0 : false;
    }
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && okS && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' 条';
}

function toggleFoldRows(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var nextOpen = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', nextOpen ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', nextOpen ? '1' : '0');
    tr.style.display = nextOpen ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '20';
  btn.textContent = nextOpen ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row') && window.getComputedStyle(tr).display !== 'none') vis++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' 条';
}

function exportScenarioCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    if(tr.style.display === 'none' && !tr.classList.contains('row-extra')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(cell){
      var t = (cell.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""');
      cols.push('"' + t + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var charts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var spec = JSON.parse(c.getAttribute('data-spec') || 'null');
      var opt = handaasChartOption(spec);
      if(!opt) return;
      var inst = echarts.init(c);
      inst.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      charts.push(inst);
    }catch(e){}
  });
  if(charts.length){
    window.addEventListener('resize', function(){
      charts.forEach(function(ch){ try{ ch.resize(); }catch(e){} });
    });
  }
})();
"""


def _sec_head(num: str, title: str, sub: str = "", badge: str = "") -> str:
    sub_html = f'<p class="bv-sec-sub">{_esc(sub)}</p>' if sub else ""
    bdg_html = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{sub_html}</div>{bdg_html}</div>'
    )


def _exec_strip_html(cards: Sequence[Mapping[str, Any]], gen_date: str, pill_title: str) -> str:
    parts = []
    for c in cards[:4]:
        tone = str(c.get("tone") or "navy")
        cls = f"exec-card tone-{tone}" if tone in ("accent", "warn", "ok") else "exec-card"
        parts.append(
            f'<article class="{cls}">'
            f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag") or "核心研判")}</span>'
            f'<strong class="exec-title">{_esc(c.get("title") or "")}</strong></div>'
            f'<div class="exec-body">{highlight_conclusion_html(c.get("body") or "")}</div>'
            '</article>'
        )
    return (
        '<section class="exec-strip" id="sec-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(pill_title)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)} ｜ 多维结构化核查</span>'
        '</div>'
        f'<div class="exec-grid">{"".join(parts)}</div>'
        '</section>'
    )


def _caliber_bento_html(cf: Mapping[str, Any]) -> str:
    pts = [p for p in (cf.get("attention_points") or []) if str(p or "").strip()]
    attn_cards = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(pts, start=1)
    )
    attn_block = (
        f'<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div><div class="bv-attn-grid">{attn_cards}</div></div>'
        if attn_cards else ""
    )
    return (
        '<div class="bv-bento-caliber">'
        '<div class="bv-cal-top">'
        f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope") or "-")}</div></div>'
        f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis") or "-")}</div></div>'
        '</div>'
        f'{attn_block}'
        '</div>'
    )


def _hygiene_html(hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_count") or 0)
    cln_c = int(hyg.get("clean_count") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or 0)
    findings = list(hyg.get("findings_and_actions") or [])
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始采集记录</div><div class="bv-fval">{raw_c:,} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c:,} 家</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">去重归并拦截</div><div class="bv-fval">{ded_c:,} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">标注/待确认项</div><div class="bv-fval">{ano_c:,} 处</div></div>'
        '</div>'
    )
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(it.get("问题类型") or "数据核查")}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(it.get("发现情况") or "-")}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(it.get("处理方式") or "-")}</div>'
        '</article>'
        for it in findings
    )
    return funnel + f'<div class="bv-issue-grid">{cards}</div>'


def _glossary_html(items: Sequence[Tuple[str, str]]) -> str:
    cards = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(t)}</div><div class="bv-gloss-def">{_esc(d)}</div></div>'
        for t, d in items
    )
    return f'<div class="bv-gloss-grid">{cards}</div>'


def _chart_card_html(title: str, subtitle: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False, separators=(",", ":")), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">ECharts</span></div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _html_shell(
    *,
    title: str,
    subject_name: str,
    hero_sub: str,
    hero_pill: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
    gen_date: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块快速导航"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>{_SCENARIO_EXTRA_CSS}\n{V2_ENHANCE_CSS}</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-title-row"><h1>{_esc(subject_name)} · {_esc(title)}</h1><span class="hero-pill">{_esc(hero_pill)}</span></div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')" type="button">切换显示主题</button>
    <button class="btn btn-primary" onclick="window.print()" type="button">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
<footer class="v2-print-footer">{_esc(subject_name)} · {_esc(title)} · 生成日期 {_esc(gen_date)}</footer>
</main>
<script>{vendor_js}</script>
<script>{_INTERACTIVE_JS}</script>
</body>
</html>"""
    return embed_static_charts(doc, vendor_path)


# --------------------------------------------------------------------------- #
# 2. Scenario HTML Renderers (`export_buyers` & `compare`)
# --------------------------------------------------------------------------- #

def render_export_buyers_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("export_buyers") or {}
    kw = str(m.get("keyword") or (payload.get("subject") or {}).get("keywords") or "目标材料")
    strat = m.get("stratification") or {}
    reason_hl = m.get("reason_highlights") or {}
    charts = m.get("charts") or {}
    ents: List[Dict[str, Any]] = list(m.get("enterprises") or [])
    prod_tree: List[Dict[str, Any]] = list(m.get("product_tree") or [])
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "外贸下游买家与验厂分层核心研判"))

    # 01 Caliber
    blocks.append(
        '<section class="v2-sec" id="sec-caliber">'
        + _sec_head("01", "口径与边界", "明确外贸买家限定条件、常规下游对照口径、验厂与资本统计边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Hygiene
    hyg = m.get("data_hygiene") or {}
    blocks.append(
        '<section class="v2-sec" id="sec-hygiene">'
        + _sec_head("02", "数据问题发现以及处理方式", str(hyg.get("summary_text") or ""), "透明披露 · 自动去重")
        + _hygiene_html(hyg)
        + '</section>'
    )

    # 03 KPI Strip + 4 Charts + Stratification Matrices
    gen_tot = m.get("general_pool_total")
    ft_tot = int(m.get("foreign_total") or 0)
    ft_label = "外贸买家样本" if m.get("sample_evidence", {}).get("reliable_total") is False else "外贸下游买家总数"
    ft_hint = f"占常规下游总池（{gen_tot:,} 家）{m.get('foreign_ratio_display', '-')} · {m.get('coverage_label', '')}" if gen_tot else str(m.get("coverage_label") or "")
    cap_med = strat.get("capital_median_wan")
    cap_avg = strat.get("capital_avg_wan")
    cap_val_txt = f"{cap_med:,.1f} 万元" if cap_med is not None else "-"
    cap_hint = (
        f"均值约 {cap_avg:,.1f} 万元 · 10年以上资深厂 {strat.get('mature_10y_count', 0)} 家（约 {strat.get('mature_10y_pct', 0):.1f}%）"
        if cap_avg is not None else f"10年以上资深厂 {strat.get('mature_10y_count', 0)} 家"
    )
    top_prov = (strat.get("provinces") or [{"name": "-", "count": 0}])[0]
    top_city = (strat.get("cities") or [{"name": "-", "count": 0}])[0]
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">{ft_label}</div><div class="val">{ft_tot:,} 家</div><div class="hint">{_esc(ft_hint)}</div></div>'
        f'<div class="kpi"><div class="label">工厂型 / 已验厂主体</div><div class="val">{strat.get("factory_count", 0)} / {strat.get("inspected_count", 0)} 家</div>'
        f'<div class="hint">工厂型约 {strat.get("factory_pct", 0):.1f}% · 已验厂约 {strat.get("inspected_pct", 0):.1f}%</div></div>'
        f'<div class="kpi"><div class="label">核心产业带（省 / 市）</div><div class="val">{_esc(top_prov["name"])} · {_esc(top_city["name"])}</div>'
        f'<div class="hint">省域 CR3 约 {strat.get("province_cr3", 0):.1f}% · 城市 CR3 约 {strat.get("city_cr3", 0):.1f}%</div></div>'
        f'<div class="kpi"><div class="label">中位注册资本 / 资深厂</div><div class="val">{_esc(cap_val_txt)}</div><div class="hint">{_esc(cap_hint)}</div></div>'
        '</div>'
    )
    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html("外贸买家省域产业带集群分布", f"覆盖 {strat.get('province_count', 0)} 省，省域 CR3 约 {strat.get('province_cr3', 0):.1f}%", charts.get("province_hbar") or {})
        + _chart_card_html("核心集聚城市分布 TOP 10", f"覆盖 {strat.get('city_count', 0)} 城，城市 CR3 约 {strat.get('city_cr3', 0):.1f}%", charts.get("city_bar") or {})
        + _chart_card_html("注册资本规模分档结构", f"已确认单位样本 {strat.get('capital_valid_count', 0)} 家", charts.get("capital_pie") or {})
        + _chart_card_html("企业成立年限梯队分布", f"平均成立 {strat.get('age_avg_years') or '-'} 年，中位数 {strat.get('age_median_years') or '-'} 年", charts.get("age_bar") or {})
        + '</div>'
    )

    # Stratification mini-tables (验厂×产能 + BD优先级)
    fac_rows = [
        ("已验厂 · 工厂型企业", sum(1 for e in ents if e["is_inspected"] and e["is_factory"]), "最高优先级：已通过第三方验厂且具备自有产线，适合直连外贸大单"),
        ("未验厂 · 工厂型企业", sum(1 for e in ents if not e["is_inspected"] and e["is_factory"]), "次优主力池：具备制造能力与出口属性，建议按资本/年限筛优后安排验厂"),
        ("非工厂型 / 贸易及其他", sum(1 for e in ents if not e["is_factory"]), "渠道协同池：偏向外贸贸易或集成商，适合作为出口分销渠道对接"),
    ]
    fac_tr = "".join(
        f'<tr><td><strong>{_esc(lbl)}</strong></td><td class="num-col">{cnt} 家</td>'
        f'<td class="num-col">约 {cnt / max(1, len(ents)) * 100:.1f}%</td><td style="font-size:11.5px;color:var(--muted);">{_esc(desc)}</td></tr>'
        for lbl, cnt, desc in fac_rows
    )
    prio_tr = "".join(
        f'<tr><td><strong>{_esc(r["tier"])}</strong></td><td class="num-col">{r["count"]} 家</td><td class="num-col">{_esc(r["share_display"])}</td></tr>'
        for r in (strat.get("priority_tiers") or [])
    ) or '<tr><td colspan="3">暂无分层统计</td></tr>'

    strat_tables = (
        '<div class="two-col" style="margin-top:14px;">'
        '<div class="table-wrap"><div class="sub-head-row"><h3 class="sub-h3">验厂状态 × 制造属性交叉分层</h3></div>'
        '<table><thead><tr><th>分层类型</th><th class="num-col">企业数</th><th class="num-col">占比(推算)</th><th>商务跟进建议</th></tr></thead>'
        f'<tbody>{fac_tr}</tbody></table></div>'
        '<div class="table-wrap"><div class="sub-head-row"><h3 class="sub-h3">BD 拓客跟进优先级梯队</h3></div>'
        '<table><thead><tr><th>跟进优先级</th><th class="num-col">企业数</th><th class="num-col">占比(推算)</th></tr></thead>'
        f'<tbody>{prio_tr}</tbody></table></div>'
        '</div>'
    )
    blocks.append(
        '<section class="v2-sec" id="sec-strat">'
        + _sec_head("03", "外贸买家规模、产业带与多层画像", "省市集群、资本梯队、成立年限与验厂产能交叉透视", f"已验厂 {strat.get('inspected_count', 0)} 家")
        + kpi_html + charts_html + strat_tables
        + '</section>'
    )

    # 04 Downstream Product Tree + Structured factoryRecommendReason Highlights
    prod_cards = "".join(
        f'<div class="sc-card"><div class="sc-ind"><span>{_esc(r["industry"])}</span><span class="badge">{r["product_count"]} 项</span></div>'
        f'<div class="sc-prods">{_esc(r["products_display"])}</div></div>'
        for r in prod_tree
    ) or '<div style="font-size:12px;color:var(--muted);">当前未返回下游产品目录。</div>'

    clusters = list(reason_hl.get("clusters") or [])
    cl_tr = "".join(
        f'<tr><td>{i}</td><td><span class="badge">{_esc(c["downstream_product"])}</span></td>'
        f'<td class="num-col">{c["enterprise_count"]} 家</td><td class="num-col">{c["inspected_count"]} 家</td>'
        f'<td>{_esc(c["samples_display"])}</td>'
        f'<td style="font-size:11.5px;color:var(--muted);">{_esc(c["rationale"][:140])}</td></tr>'
        for i, c in enumerate(clusters, start=1)
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">当前样本暂未返回结构化工艺关联理由。</td></tr>'

    blocks.append(
        '<section class="v2-sec" id="sec-logic">'
        + _sec_head(
            "04",
            "下游应用产品树与结构化关联逻辑库",
            f"覆盖 {len(prod_tree)} 个下游行业（{m.get('total_product_entries', 0)} 项产品）；{reason_hl.get('with_reason_count', 0)}/{len(ents)} 家附带工艺应用关联说明（约 {reason_hl.get('coverage_pct', 0):.1f}%）",
            f"{len(clusters)} 类核心关联产品",
        )
        + f'<div class="sc-grid">{prod_cards}</div>'
        + '<div class="sub-head-row" style="margin-top:16px;"><h3 class="sub-h3">结构化下游产品应用逻辑聚类（销售破冰话术库）</h3></div>'
        + '<div class="table-wrap"><table><thead><tr><th>#</th><th>命中下游产品</th><th class="num-col">关联企业</th><th class="num-col">已验厂</th><th>代表外贸企业</th><th>产业链应用匹配理由</th></tr></thead>'
        + f'<tbody>{cl_tr}</tbody></table></div>'
        + '</section>'
    )

    # 05 Full Export Buyers CRM Ledger (all 28/28 visible by default if <= 40, foldable otherwise)
    fold_lim = 40
    tr_parts: List[str] = []
    for idx, e in enumerate(ents, start=1):
        ec = ' class="row-extra"' if idx > fold_lim else ""
        v_cls = "pill-ok" if e["is_inspected"] else "pill-muted"
        f_cls = "badge" if e["is_factory"] else "pill-muted"
        p_cls = "pill-ok" if e["priority"].startswith("A级") else ("pill-warn" if e["priority"].startswith("B级") else "pill-muted")
        rs_sub = (
            f'<div style="font-size:11px;color:var(--muted);margin-top:2px;">应用逻辑：{_esc(e["recommend_reason"][:100])}</div>'
            if e["has_reason"] else ""
        )
        age_sub = f"{e['found_time']}（{e['age_years']}年）" if e.get("age_years") is not None else e["found_time"]
        tr_parts.append(
            f'<tr{ec}><td>{idx}</td>'
            f'<td><strong>{_esc(e["name"])}</strong>{rs_sub}</td>'
            f'<td><span class="{p_cls}">{_esc(e["priority"].split("（")[0])}</span><div style="font-size:10.5px;color:var(--muted);margin-top:2px;"><span class="{v_cls}">{_esc(e["inspection_label"])}</span> <span class="{f_cls}">{_esc(e["factory_label"])}</span></div></td>'
            f'<td><span class="badge">{_esc(e["downstream_product"])}</span></td>'
            f'<td>{_esc(e["main_products"][:76])}</td>'
            f'<td>{_esc(e["region"])}<div style="font-size:11px;color:var(--muted);">{_esc(e["capital_display"])}</div></td>'
            f'<td style="white-space:nowrap;">{_esc(age_sub)}</td></tr>'
        )
    ent_tr = "".join(tr_parts) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">当前检索条件下未命中外贸下游企业。</td></tr>'
    fold_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(ents)}" data-limit="{fold_lim}" '
        f'onclick="toggleFoldRows(\'exBuyerBody\',this)">展开全部 {len(ents)} 家</button>'
        if len(ents) > fold_lim else ""
    )
    blocks.append(
        '<section class="v2-sec" id="sec-ledger">'
        + _sec_head("05", f"外贸下游买家名录（共 {len(ents)} 家）", "按验厂状态、制造属性、关联深度与资本规模综合排序，支持实时检索与 CSV 导出", m.get("coverage_label", ""))
        + '<div class="filter-bar">'
        + '<input id="exFilter" type="search" placeholder="筛选企业名称、主营产品、省市、下游产品或关联理由..." oninput="filterTableRows(\'exFilter\',\'exBuyerBody\',\'exSel\',2)">'
        + '<select id="exSel" onchange="filterTableRows(\'exFilter\',\'exBuyerBody\',\'exSel\',2)">'
        + '<option value="">全部验厂与分级</option><option value="已验厂">仅看已验厂</option><option value="A级">仅看 A级优先</option><option value="B级">仅看 B级重点</option>'
        + '</select>'
        + f'<span class="cnt-pill" id="exBuyerBody_cnt">当前显示 {min(len(ents), fold_lim)} 条</span>'
        + f'{fold_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'exBuyerTable\',\'外贸下游买家清单_{_esc(kw)}.csv\')">导出 CSV</button>'
        + '</div>'
        + '<div class="table-wrap"><table id="exBuyerTable"><thead><tr><th>#</th><th>企业名称与产业链关联逻辑</th><th>分级 / 验厂与产能</th><th>命中产品</th><th>主营产品</th><th>省市 / 注册资本</th><th>成立时间</th></tr></thead>'
        + f'<tbody id="exBuyerBody">{ent_tr}</tbody></table></div>'
        + '</section>'
    )

    # 06 Glossary
    blocks.append(
        '<section class="v2-sec" id="sec-glossary">'
        + _sec_head("注释", "指标口径与专业术语注释", "便于外贸销售、供应链与管理层统一解读指标口径", "术语注释")
        + _glossary_html(SCENARIO_GLOSSARY["export_buyers"])
        + '</section>'
    )

    nav_links = [
        ("#sec-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-strat", "多层画像"),
        ("#sec-logic", "产品与应用逻辑"),
        ("#sec-ledger", "外贸买家台账"),
        ("#sec-glossary", "术语注释"),
    ]
    return _html_shell(
        title="外贸下游买家与验厂分层看板",
        subject_name=kw,
        hero_sub=f"生成日期：{gen_date} ｜ 数据模式：{'样例演练' if ds.get('dry_run') else '公开数据实采'} ｜ 覆盖范围：{m.get('address_filter', '全国')} ｜ {m.get('coverage_label', '')}",
        hero_pill="外贸下游买家专项",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_compare_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("material_compare") or {}
    sname = str(m.get("subject_name") or (payload.get("subject") or {}).get("matchKeyword") or "多材料对比")
    mats: List[str] = list(m.get("materials") or [])
    summaries: List[Dict[str, Any]] = list(m.get("material_summaries") or [])
    all_inds: List[Dict[str, Any]] = list(m.get("all_industries") or [])
    prov_rows: List[Dict[str, Any]] = list(m.get("province_comparison") or [])
    overlaps: List[Dict[str, Any]] = list(m.get("overlapping_enterprises") or [])
    reps: List[Dict[str, Any]] = list(m.get("representative_enterprises") or [])
    charts = m.get("charts") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "多材料下游应用生态横向对比核心研判"))

    # 01 Caliber
    blocks.append(
        '<section class="v2-sec" id="sec-caliber">'
        + _sec_head("01", "口径与边界", "明确多材料对标范围、千级上限标注、样本重合口径与雷达归一化规则", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Hygiene
    hyg = m.get("data_hygiene") or {}
    blocks.append(
        '<section class="v2-sec" id="sec-hygiene">'
        + _sec_head("02", "数据问题发现以及处理方式", str(hyg.get("summary_text") or ""), "透明披露 · 统一口径")
        + _hygiene_html(hyg)
        + '</section>'
    )

    # 03 Material Comparison Matrix + 4 Charts
    mat_tr_parts: List[str] = []
    for s in summaries:
        cap_med_s = f"{s['capital_median_wan']:,.1f} 万" if s.get("capital_median_wan") is not None else "-"
        cap_avg_s = f"{s['capital_avg_wan']:,.1f} 万" if s.get("capital_avg_wan") is not None else "-"
        age_avg_s = f"{s['age_avg_years']:.1f} 年" if s.get("age_avg_years") is not None else "-"
        sample_note = s.get("sample_note") or f"已采去重 {s['sample_count']} 家"
        mat_tr_parts.append(
            f'<tr><td><strong>{_esc(s["material"])}</strong></td>'
            f'<td class="num-col">{s["industry_count"]} 类 / {s["product_entry_count"]} 项</td>'
            f'<td class="num-col"><strong>{_esc(s["pool_total_display"])}</strong><div style="font-size:10.5px;color:var(--muted);">{_esc(sample_note)}</div></td>'
            f'<td class="num-col">{_esc(s["foreign_total_display"])}<div style="font-size:10.5px;color:var(--muted);">{_esc(s["foreign_ratio_display"])}</div></td>'
            f'<td class="num-col"><span class="pill-ok">{_esc(s["inspected_total_display"])}</span><div style="font-size:10.5px;color:var(--muted);">{_esc(s["inspected_density_display"])}</div></td>'
            f'<td class="num-col">{_esc(cap_med_s)}<div style="font-size:10.5px;color:var(--muted);">均值 {_esc(cap_avg_s)}</div></td>'
            f'<td class="num-col">{_esc(age_avg_s)}<div style="font-size:10.5px;color:var(--muted);">10年+ 约 {s["mature_10y_pct"]:.1f}%</div></td>'
            f'<td>{_esc(s["top_provinces_display"])}</td>'
            f'<td class="num-col">{_esc(s["namesake_display"])}</td></tr>'
        )
    mat_tr = "".join(mat_tr_parts) or '<tr class="empty-row"><td colspan="9">暂无材料对标数据</td></tr>'

    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html("下游检索、外贸与已验厂登记量对比", "各分类展示来源登记量，具体展示上限见材料明细。", charts.get("pool_grouped_bar") or {})
        + _chart_card_html("重点省份下游企业样本集群对照 TOP 10", "直观呈现不同材料的区域主产带分化与重合", charts.get("province_grouped_bar") or {})
        + _chart_card_html("下游应用行业产品条目覆盖对照", "按合并下游行业统计各材料映射的配套产品条目数", charts.get("industry_grouped_bar") or {})
        + _chart_card_html("不同材料下游客户特征对比", "每项指标以对比组中的最高值计 100 分，其余材料按比例折算。", charts.get("ecosystem_radar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="v2-sec" id="sec-matrix">'
        + _sec_head("03", "不同材料的下游行业与客户分布", "对比各材料的下游行业、客户数量、外贸与验厂情况以及企业规模。", f"{len(summaries)} 类材料对照")
        + '<div class="table-wrap"><table id="matCompareTable"><thead><tr>'
        + '<th>对标材料</th><th class="num-col">下游行业 / 产品</th><th class="num-col">下游检索展示量与样本</th>'
        + '<th class="num-col">外贸下游 / 占比</th><th class="num-col">已验厂 / 密度</th>'
        + '<th class="num-col">注册资本中位</th><th class="num-col">平均年限</th>'
        + '<th>核心省域集群 TOP 3</th><th class="num-col">在营同名(独立)</th></tr></thead>'
        + f'<tbody>{mat_tr}</tbody></table></div>'
        + charts_html
        + '</section>'
    )

    # 04 Downstream Industry Tree Overlap & Provincial Cluster Comparison
    ind_hdr_extra = "".join(f'<th>{_esc(mt)} 配套下游产品</th>' for mt in mats)
    ind_tr = "".join(
        f'<tr><td><strong>{_esc(r["industry"])}</strong></td>'
        f'<td><span class="{"pill-ok" if r["is_shared"] else "badge"}">{"重合行业" if r["is_shared"] else "专属行业"}</span></td>'
        + "".join(
            f'<td><strong style="color:var(--navy);">{r["counts"].get(mt, 0)} 项</strong>'
            f'<div style="font-size:11px;color:var(--muted);">{_esc(r["products_by_material"].get(mt, "-")[:90])}</div></td>'
            for mt in mats
        )
        + '</tr>'
        for r in all_inds
    ) or f'<tr class="empty-row"><td colspan="{2 + len(mats)}">暂无下游行业对比数据</td></tr>'

    prov_hdr_extra = "".join(f'<th class="num-col">{_esc(mt)} 样本数</th>' for mt in mats)
    prov_tr = "".join(
        f'<tr><td><strong>{_esc(p["province"])}</strong></td>'
        + "".join(f'<td class="num-col">{p["counts"].get(mt, 0)} 家</td>' for mt in mats)
        + f'<td class="num-col"><strong>{p["total_sample"]} 家</strong></td>'
        + f'<td><span class="{"pill-ok" if p["is_shared"] else "pill-muted"}">{"重合省域" if p["is_shared"] else "单材独有"}</span></td>'
        + f'<td><span class="badge">{_esc(p["lead_material"])} 主导</span></td></tr>'
        for p in prov_rows[:15]
    ) or f'<tr class="empty-row"><td colspan="{4 + len(mats)}">暂无省域对比数据</td></tr>'

    blocks.append(
        '<section class="v2-sec" id="sec-eco">'
        + _sec_head(
            "04",
            "下游应用行业重合矩阵与省域产业带对比",
            f"重合行业 {len(m.get('shared_industries') or [])} 个 / 专属行业 {len(m.get('exclusive_industries') or [])} 个；省域重合 {m.get('shared_provinces_count', 0)} 省（重合度约 {m.get('province_jaccard_pct', 0):.1f}%）",
            "行业生态 · 区域分化",
        )
        + '<div class="sub-head-row"><h3 class="sub-h3">下游应用行业与配套产品对照矩阵</h3></div>'
        + f'<div class="table-wrap"><table><thead><tr><th>下游行业</th><th>涉及材料</th>{ind_hdr_extra}</tr></thead><tbody>{ind_tr}</tbody></table></div>'
        + '<div class="sub-head-row" style="margin-top:16px;"><h3 class="sub-h3">省域产业带样本集聚对照（TOP 15 省份）</h3></div>'
        + f'<div class="table-wrap"><table><thead><tr><th>省份</th>{prov_hdr_extra}<th class="num-col">合计样本</th><th>重合属性</th><th>主导材料</th></tr></thead><tbody>{prov_tr}</tbody></table></div>'
        + '</section>'
    )

    # 05 Dual-material Overlapping Enterprises + Representative Buyers Ledger
    ov_tr = "".join(
        f'<tr><td>{i}</td><td><strong>{_esc(o["name"])}</strong></td>'
        f'<td><span class="pill-ok">{_esc(o["materials_display"])}</span></td>'
        f'<td>{_esc(o["region"])}</td><td>{_esc(o["inspection_label"])} / {_esc(o["factory_label"])}</td>'
        f'<td>{_esc(o["capital_display"])}</td><td>{_esc(o["main_products"][:80])}</td></tr>'
        for i, o in enumerate(overlaps[:30], start=1)
    ) or (
        '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">'
            f'当前采集的 {hyg.get("distinct_enterprise_count", hyg.get("clean_count", 0))} 家样本中，同时命中「{_esc(sname)}」的重合下游企业为 0 家；'
        '说明两类材料在当前公开下游名录中客群呈显著分化特征（例如碳化硅偏高温陶瓷/耐火喷嘴与轨交机械，氮化镓偏电子元器件与光电器件），建议按材料分设销售通道并在重合行业（如航空航天）开展联合切入。'
        '</td></tr>'
    )

    rep_lim = 24
    rep_tr_parts: List[str] = []
    for idx, e in enumerate(reps, start=1):
        ec = ' class="row-extra"' if idx > rep_lim else ""
        v_cls = "pill-ok" if e["is_inspected"] else "pill-muted"
        rs_sub = f'<div style="font-size:11px;color:var(--muted);margin-top:2px;">应用逻辑：{_esc(e["recommend_reason"][:85])}</div>' if e["has_reason"] else ""
        rep_tr_parts.append(
            f'<tr{ec}><td><span class="badge">{_esc(e["material"])}</span></td>'
            f'<td><strong>{_esc(e["name"])}</strong>{rs_sub}</td>'
            f'<td>{_esc(e["downstream_product"])}</td>'
            f'<td>{_esc(e["main_products"][:70])}</td>'
            f'<td>{_esc(e["region"])}</td>'
            f'<td>{_esc(e["capital_display"])}<div style="font-size:11px;color:var(--muted);">{_esc(e["found_time"])}</div></td>'
            f'<td><span class="{v_cls}">{_esc(e["inspection_label"])}</span></td></tr>'
        )
    rep_tr = "".join(rep_tr_parts) or '<tr class="empty-row"><td colspan="7">暂无代表企业明细</td></tr>'
    mat_opts = "".join(f'<option value="{_esc(mt)}">仅看 {_esc(mt)}</option>' for mt in mats)
    rep_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(reps)}" data-limit="{rep_lim}" '
        f'onclick="toggleFoldRows(\'cmpRepBody\',this)">展开全部 {len(reps)} 家</button>'
        if len(reps) > rep_lim else ""
    )

    blocks.append(
        '<section class="v2-sec" id="sec-buyers">'
        + _sec_head("05", "跨材料重合买家与各材料标杆制造企业", "精确核查多材料重叠买家，并按材料精选高优先级标杆制造客户明细", f"重合买家 {len(overlaps)} 家")
        + f'<div class="sub-head-row"><h3 class="sub-h3">跨材料重合下游企业清单（共 {len(overlaps)} 家）</h3></div>'
        + '<div class="table-wrap"><table><thead><tr><th>#</th><th>企业名称</th><th>命中材料</th><th>地区</th><th>验厂 / 产能</th><th>注册资本</th><th>主营产品</th></tr></thead>'
        + f'<tbody>{ov_tr}</tbody></table></div>'
        + '<div class="sub-head-row" style="margin-top:16px;"><h3 class="sub-h3">各材料高优先级代表下游制造企业</h3></div>'
        + '<div class="filter-bar">'
        + '<input id="cmpFilter" type="search" placeholder="筛选企业名称、主营产品、地区或关联理由..." oninput="filterTableRows(\'cmpFilter\',\'cmpRepBody\',\'cmpMatSel\',0)">'
        + f'<select id="cmpMatSel" onchange="filterTableRows(\'cmpFilter\',\'cmpRepBody\',\'cmpMatSel\',0)"><option value="">全部对标材料</option>{mat_opts}</select>'
        + f'<span class="cnt-pill" id="cmpRepBody_cnt">当前显示 {min(len(reps), rep_lim)} 条</span>'
        + f'{rep_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'cmpRepTable\',\'多材料代表下游买家_{_esc(sname)}.csv\')">导出 CSV</button>'
        + '</div>'
        + '<div class="table-wrap"><table id="cmpRepTable"><thead><tr><th>材料</th><th>企业名称与关联逻辑</th><th>命中产品</th><th>主营产品</th><th>地区</th><th>注册资本 / 成立</th><th>验厂状态</th></tr></thead>'
        + f'<tbody id="cmpRepBody">{rep_tr}</tbody></table></div>'
        + '</section>'
    )

    # 06 Glossary
    blocks.append(
        '<section class="v2-sec" id="sec-glossary">'
        + _sec_head("注释", "指标口径与专业术语注释", "便于战略规划、市场与销售团队统一对齐对比口径", "术语注释")
        + _glossary_html(SCENARIO_GLOSSARY["compare"])
        + '</section>'
    )

    nav_links = [
        ("#sec-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-matrix", "全景对照"),
        ("#sec-eco", "行业与省域"),
        ("#sec-buyers", "重合与代表买家"),
        ("#sec-glossary", "术语注释"),
    ]
    return _html_shell(
        title="多材料下游生态对比看板",
        subject_name=sname,
        hero_sub=f"生成日期：{gen_date} ｜ 数据模式：{'样例演练' if ds.get('dry_run') else '公开数据实采'} ｜ 对标材料：{'、'.join(mats)}",
        hero_pill="多材料生态对比",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


# --------------------------------------------------------------------------- #
# 3. Multi-sheet Excel Workbooks (`export_buyers` & `compare`)
# --------------------------------------------------------------------------- #

_NAVY_FILL = PatternFill("solid", fgColor="0F3A6E")
_ZEBRA_FILL = PatternFill("solid", fgColor="F8FAFC")
_HEAD_FONT = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Microsoft YaHei", size=13, bold=True, color="0F3A6E")
_BODY_FONT = Font(name="Microsoft YaHei", size=10, color="0F172A")
_THIN = Side(border_style="thin", color="CBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _xl_table(ws, start_row: int, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> int:
    for c_i, h in enumerate(headers, start=1):
        cell = ws.cell(row=start_row, column=c_i, value=str(h))
        cell.fill = _NAVY_FILL
        cell.font = _HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[start_row].height = 24
    r = start_row + 1
    for r_i, row in enumerate(rows):
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(row=r, column=c_i, value=_clean_text(val))
            cell.font = _BODY_FONT
            cell.border = _BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if r_i % 2 == 1:
                cell.fill = _ZEBRA_FILL
        r += 1
    return r


def _set_widths(ws, widths: Sequence[int]) -> None:
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w


def build_export_buyers_workbook(payload: Mapping[str, Any], out_path: pathlib.Path) -> pathlib.Path:
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    m = (payload.get("core_analysis") or {}).get("export_buyers") or {}
    kw = str(m.get("keyword") or "目标材料")
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}
    strat = m.get("stratification") or {}
    reason_hl = m.get("reason_highlights") or {}
    ents = list(m.get("enterprises") or [])

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "总览与口径"
    ws1["A1"] = f"{kw} · 外贸下游买家与验厂分层跟进台账"
    ws1["A1"].font = _TITLE_FONT
    ws1.merge_cells("A1:C1")
    r = _xl_table(ws1, 3, ["口径与核心项", "说明"], [
        ["目标材料关键词", kw],
        ["地区限定", m.get("address_filter", "全国")],
        ["数据范围", cf.get("data_scope", "-")],
        ["参考依据", cf.get("reference_basis", "-")],
        ["需要注意的点", cf.get("attention_text", "-")],
        ["数据核查总览", hyg.get("summary_text", "-")],
    ])
    m_rows = [[x.get("label", "-"), x.get("value", "-"), x.get("hint", "-")] for x in (payload.get("metrics") or [])]
    _xl_table(ws1, r + 2, ["核心量化指标", "数值", "口径说明"], m_rows)
    _set_widths(ws1, [24, 34, 60])

    ws2 = wb.create_sheet("外贸下游买家CRM")
    ws2["A1"] = f"{kw} · 外贸下游买家清单（共 {len(ents)} 家，按验厂/产能/关联/资本排序）"
    ws2["A1"].font = _TITLE_FONT
    crm_rows = [
        [
            idx, e["name"], e["priority"], e["inspection_label"], e["factory_label"],
            e["downstream_product"], e["main_products"], e["province"], e["city"],
            e["capital_display"], e["capital_tier"], e["found_time"],
            f"{e['age_years']}年" if e.get("age_years") is not None else "-",
            e["recommend_reason"], "待跟进",
        ]
        for idx, e in enumerate(ents, start=1)
    ]
    end_r = _xl_table(
        ws2, 3,
        ["序号", "企业名称", "跟进优先级", "验厂状态", "工厂属性", "命中下游产品", "主营产品", "省份", "城市", "注册资本", "资本分档", "成立时间", "成立年限", "产业链关联理由", "跟进状态"],
        crm_rows,
    )
    if crm_rows:
        dv = DataValidation(type="list", formula1='"待跟进,已触达,送样测试,验厂审核,商务报价,暂不匹配"', allow_blank=True)
        ws2.add_data_validation(dv)
        dv.add(f"O4:O{end_r - 1}")
    _set_widths(ws2, [7, 30, 22, 11, 11, 16, 34, 11, 11, 16, 16, 12, 10, 44, 13])

    ws3 = wb.create_sheet("验厂资本与年限分层")
    ws3["A1"] = "验厂状态、注册资本与成立年限分层统计"
    ws3["A1"].font = _TITLE_FONT
    r3 = _xl_table(ws3, 3, ["注册资本分档", "企业数", "占比(推算)"], [[x["tier"], x["count"], x["share_display"]] for x in (strat.get("capital_tiers") or [])])
    r3 = _xl_table(ws3, r3 + 2, ["成立年限梯队", "企业数", "占比(推算)"], [[x["bracket"], x["count"], x["share_display"]] for x in (strat.get("age_brackets") or [])])
    _xl_table(ws3, r3 + 2, ["BD 跟进优先级", "企业数", "占比(推算)"], [[x["tier"], x["count"], x["share_display"]] for x in (strat.get("priority_tiers") or [])])
    _set_widths(ws3, [30, 14, 18])

    ws4 = wb.create_sheet("核心应用关联逻辑库")
    ws4["A1"] = "结构化下游产品应用逻辑聚类（销售破冰话术参考）"
    ws4["A1"].font = _TITLE_FONT
    cl_rows = [
        [i, c["downstream_product"], c["enterprise_count"], c["inspected_count"], c["share_display"], c["samples_display"], c["rationale"]]
        for i, c in enumerate(reason_hl.get("clusters") or [], start=1)
    ] or [["-", "暂无聚类", 0, 0, "-", "-", "-"]]
    _xl_table(ws4, 3, ["#", "命中下游产品", "关联企业数", "已验厂数", "样本占比", "代表外贸企业", "应用匹配逻辑"], cl_rows)
    _set_widths(ws4, [6, 20, 13, 12, 13, 36, 52])

    ws5 = wb.create_sheet("产品目录与地域分布")
    ws5["A1"] = "下游行业产品树与省市集群分布"
    ws5["A1"].font = _TITLE_FONT
    r5 = _xl_table(ws5, 3, ["下游行业", "产品数", "配套下游产品"], [[p["industry"], p["product_count"], p["products_display"]] for p in (m.get("product_tree") or [])])
    r5 = _xl_table(ws5, r5 + 2, ["省份", "外贸买家数", "占比(推算)"], [[p["name"], p["count"], p["share_display"]] for p in (strat.get("provinces") or [])])
    r5 = _xl_table(ws5, r5 + 2, ["城市", "外贸买家数", "占比(推算)"], [[c["name"], c["count"], c["share_display"]] for c in (strat.get("cities") or [])])
    _xl_table(ws5, r5 + 2, ["术语名称", "口径定义"], [[t, d] for t, d in SCENARIO_GLOSSARY["export_buyers"]])
    _set_widths(ws5, [24, 16, 72])

    wb.save(out_path)
    return out_path


def build_compare_workbook(payload: Mapping[str, Any], out_path: pathlib.Path) -> pathlib.Path:
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    m = (payload.get("core_analysis") or {}).get("material_compare") or {}
    sname = str(m.get("subject_name") or "多材料对比")
    mats: List[str] = list(m.get("materials") or [])
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "对标总览与口径"
    ws1["A1"] = f"{sname} · 多材料下游应用生态横向对比台账"
    ws1["A1"].font = _TITLE_FONT
    ws1.merge_cells("A1:C1")
    r = _xl_table(ws1, 3, ["口径与核查项", "说明"], [
        ["对标材料", "、".join(mats)],
        ["数据范围", cf.get("data_scope", "-")],
        ["参考依据", cf.get("reference_basis", "-")],
        ["需要注意的点", cf.get("attention_text", "-")],
        ["数据核查总览", hyg.get("summary_text", "-")],
    ])
    _xl_table(ws1, r + 2, ["术语名称", "口径定义"], [[t, d] for t, d in SCENARIO_GLOSSARY["compare"]])
    _set_widths(ws1, [26, 78])

    ws2 = wb.create_sheet("材料生态指标对照")
    ws2["A1"] = "多材料核心生态量化指标横向对照"
    ws2["A1"].font = _TITLE_FONT
    s_rows = [
        [
            s["material"], s["industry_count"], s["product_entry_count"], s["pool_total_display"],
            s["sample_count"], s["foreign_total_display"], s["foreign_ratio_display"],
            s["inspected_total_display"], s["inspected_density_display"],
            f"约 {s['factory_pct']:.1f}%",
            f"{s['capital_median_wan']:,.1f}万" if s.get("capital_median_wan") is not None else "-",
            f"{s['age_avg_years']:.1f}年" if s.get("age_avg_years") is not None else "-",
            s["top_provinces_display"], s["namesake_display"], s.get("sample_note", "-"),
        ]
        for s in (m.get("material_summaries") or [])
    ]
    _xl_table(
        ws2, 3,
        ["材料", "下游行业数", "产品条目数", "下游检索展示量", "已采去重样本", "外贸下游数", "外贸占比", "已验厂数", "已验厂密度", "工厂型占比", "中位注册资本", "平均成立年限", "核心省域 TOP 3", "在营同名(独立)", "原始记录与去重口径"],
        s_rows,
    )
    _set_widths(ws2, [14, 12, 12, 18, 13, 16, 14, 12, 20, 12, 14, 13, 30, 14, 60])

    ws3 = wb.create_sheet("下游行业与产品对比")
    ws3["A1"] = "下游应用行业重合矩阵与配套产品明细"
    ws3["A1"].font = _TITLE_FONT
    ind_hdrs = ["下游行业", "生态归属"] + [f"{mt}条目数" for mt in mats] + [f"{mt}配套产品" for mt in mats]
    ind_rows = [
        [r["industry"], "重合行业" if r["is_shared"] else "专属行业"]
        + [r["counts"].get(mt, 0) for mt in mats]
        + [r["products_by_material"].get(mt, "-") for mt in mats]
        for r in (m.get("all_industries") or [])
    ]
    _xl_table(ws3, 3, ind_hdrs, ind_rows)
    _set_widths(ws3, [18, 12] + [12] * len(mats) + [42] * len(mats))

    ws4 = wb.create_sheet("省域集群与重合买家")
    ws4["A1"] = "省域产业带对比与跨材料重合下游企业"
    ws4["A1"].font = _TITLE_FONT
    p_hdrs = ["省份"] + [f"{mt}样本数" for mt in mats] + ["合计样本", "重合属性", "主导材料"]
    p_rows = [
        [p["province"]] + [p["counts"].get(mt, 0) for mt in mats] + [p["total_sample"], "重合省域" if p["is_shared"] else "单材独有", p["lead_material"]]
        for p in (m.get("province_comparison") or [])
    ]
    r4 = _xl_table(ws4, 3, p_hdrs, p_rows)
    ov_rows = [
        [i, o["name"], o["materials_display"], o["region"], o["inspection_label"], o["capital_display"], o["main_products"]]
        for i, o in enumerate(m.get("overlapping_enterprises") or [], start=1)
    ] or [["-", "当前样本跨材料重合买家 0 家（客群呈分化格局）", "-", "-", "-", "-", "-"]]
    _xl_table(ws4, r4 + 2, ["#", "重合企业名称", "命中材料", "地区", "验厂状态", "注册资本", "主营产品"], ov_rows)
    _set_widths(ws4, [16, 30, 18, 18, 14, 16, 44])

    ws5 = wb.create_sheet("各材料代表企业明细")
    ws5["A1"] = "各材料高优先级代表制造企业台账"
    ws5["A1"].font = _TITLE_FONT
    rep_rows = [
        [i, e["material"], e["name"], e["inspection_label"], e["factory_label"], e["downstream_product"], e["main_products"], e["region"], e["capital_display"], e["found_time"], e["recommend_reason"]]
        for i, e in enumerate(m.get("representative_enterprises") or [], start=1)
    ]
    _xl_table(ws5, 3, ["#", "所属材料", "企业名称", "验厂状态", "工厂属性", "命中产品", "主营产品", "地区", "注册资本", "成立时间", "产业链关联理由"], rep_rows)
    _set_widths(ws5, [6, 12, 30, 11, 11, 16, 34, 16, 16, 12, 42])

    wb.save(out_path)
    return out_path


# --------------------------------------------------------------------------- #
# 4. Institutional Editable Word Report (.docx) — All 3 Modes
# --------------------------------------------------------------------------- #

_NAVY = "0B3768"
_ACCENT = "0369A1"
_SLATE = "334155"
_MUTED = "64748B"
_INK = "0F172A"
_RISK = "B91C1C"
_WARN = "B45309"
_UP = "047857"
_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"
_AMBER_BG = "FEF3C7"
_GREEN_BG = "ECFDF5"

_TONE_STYLE: Dict[str, Tuple[str, str]] = {
    "navy": (_NAVY, _LIGHT_BG),
    "accent": (_ACCENT, _LIGHT_BG),
    "warn": (_WARN, _AMBER_BG),
    "ok": (_UP, _GREEN_BG),
}


def _set_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _set_margins(cell, *, top: int = 70, bottom: int = 70, left: int = 100, right: int = 100) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _set_table_borders(table, inner_color: str = "CBD5E1") -> None:
    tbl_pr = table._tbl.tblPr
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        '</w:tblBorders>'
    )
    tbl_pr.append(borders)


def _style_run(run, *, size: float = 9.0, bold: bool = False, color: str = _INK) -> None:
    font_name = "PingFang SC"
    run.font.name = font_name
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_fonts.set(qn("w:eastAsia"), font_name)
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _add_section_heading(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(title), size=11.5, bold=True, color=_NAVY)
    p_pr = p._p.get_or_add_pPr()
    p_pr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_NAVY}"/></w:pBdr>'))
    if subtitle:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(4)
        sp.paragraph_format.keep_with_next = True
        _style_run(sp.add_run(_clean_text(subtitle, "")), size=8.5, color=_MUTED)


def _add_sub_heading(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(title), size=10.0, bold=True, color=_ACCENT)


def _add_callout(doc: docx.Document, title: str, body: str, *, tone: str = "navy") -> None:
    bd_hex, bg_hex = _TONE_STYLE.get(tone, _TONE_STYLE["navy"])
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tbl._tbl.tblPr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/><w:bottom w:val="none"/><w:right w:val="none"/>'
        f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{bd_hex}"/>'
        '</w:tblBorders>'
    ))
    row = tbl.rows[0]
    row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    cell = row.cells[0]
    cell.width = Cm(17.2)
    _set_shading(cell, bg_hex)
    _set_margins(cell, top=80, bottom=80, left=135, right=120)
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(3)
    _style_run(p0.add_run(_clean_text(title, "")), size=9.5, bold=True, color=bd_hex)
    p1 = cell.add_paragraph()
    p1.paragraph_format.space_before = Pt(0)
    p1.paragraph_format.space_after = Pt(0)
    _style_run(p1.add_run(_clean_text(body, "-")), size=8.7, color=_SLATE)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _add_styled_table(
    doc: docx.Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths_cm: Sequence[float],
) -> None:
    if not rows:
        return
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)
    hdr_row = tbl.rows[0]
    hdr_pr = hdr_row._tr.get_or_add_trPr()
    hdr_pr.append(OxmlElement("w:tblHeader"))
    hdr_pr.append(OxmlElement("w:cantSplit"))
    for i, h in enumerate(headers):
        c = hdr_row.cells[i]
        c.width = Cm(widths_cm[i])
        _set_shading(c, _NAVY)
        _set_margins(c, top=70, bottom=70, left=85, right=85)
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = c.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        _style_run(p.add_run(str(h)), size=8.6, bold=True, color="FFFFFF")
    for r_i, r_vals in enumerate(rows):
        row = tbl.rows[r_i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = _ZEBRA_BG if r_i % 2 == 1 else "FFFFFF"
        for c_i, val in enumerate(r_vals):
            c = row.cells[c_i]
            c.width = Cm(widths_cm[c_i])
            _set_shading(c, bg)
            _set_margins(c, top=55, bottom=55, left=85, right=85)
            c.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            txt = _clean_text(val, "-")
            _style_run(p.add_run(txt), size=8.3, bold=(c_i == 0), color=_INK if txt != "-" else _MUTED)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _extract_echarts_svgs(cockpit_html: str) -> List[Tuple[str, str, str, int]]:
    out: List[Tuple[str, str, str, int]] = []
    if not cockpit_html or "<svg" not in cockpit_html:
        return out
    for idx, m in enumerate(
        re.finditer(
            r'<div class="chart-card">[\s\S]*?<div class="panel-title"><span>([^<]+)</span>[\s\S]*?(<svg[\s\S]*?</svg>)',
            cockpit_html,
        ),
        start=1,
    ):
        title = html.unescape(m.group(1)).strip()
        svg = m.group(2)
        out.append((f"chart_{idx}", title, svg, 960))
    return out


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs_to_png(items: Sequence[Tuple[str, str, int]]) -> Dict[str, bytes]:
    if not items:
        return {}
    blocks = [
        f'<div class="svg-wrap" id="svg_{i}" style="display:inline-block;background:#ffffff;padding:8px 10px;width:{int(w)}px;box-sizing:border-box;">{svg}</div>'
        for i, (_k, svg, w) in enumerate(items)
    ]
    doc_html = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:0;padding:12px;background:#ffffff;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei','Noto Sans CJK SC','Noto Sans SC','Source Han Sans SC','WenQuanYi Micro Hei',sans-serif;}"
        ".svg-wrap{margin-bottom:16px;}.svg-wrap svg{display:block;width:100%;height:auto;}"
        "</style></head><body>" + "".join(blocks) + "</body></html>"
    )
    png_map: Dict[str, bytes] = {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            page = browser.new_page(viewport={"width": 1200, "height": 900}, device_scale_factor=2)
            page.set_content(doc_html, wait_until="load")
            for i, (key, _svg, _w) in enumerate(items):
                loc = page.locator(f"#svg_{i}")
                if loc.count() > 0:
                    png_map[key] = loc.screenshot(type="png")
            browser.close()
    except Exception:
        return {}
    return png_map


def _add_figure(doc: docx.Document, caption: str, png_bytes: bytes, width_cm: float = 15.8) -> None:
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(4)
    p_img.paragraph_format.space_after = Pt(2)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(io.BytesIO(png_bytes), width=Cm(width_cm))
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(0)
    p_cap.paragraph_format.space_after = Pt(6)
    _style_run(p_cap.add_run(caption), size=8.3, color=_MUTED)


def _add_cover_banner(doc: docx.Document, *, tag: str, subject_name: str, title: str, gen_date: str, dry_run: bool, subtitle: str) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tbl._tbl.tblPr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="24" w:space="0" w:color="D4AF6A"/>'
        '<w:left w:val="none"/><w:right w:val="none"/>'
        '<w:bottom w:val="single" w:sz="18" w:space="0" w:color="1A6FD1"/>'
        '</w:tblBorders>'
    ))
    cell = tbl.rows[0].cells[0]
    cell.width = Cm(17.2)
    _set_shading(cell, "0B2545")
    _set_margins(cell, top=220, bottom=220, left=220, right=200)
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_after = Pt(6)
    _style_run(p0.add_run(tag), size=9.5, bold=True, color="E2C17A")
    p1 = cell.add_paragraph()
    p1.paragraph_format.space_after = Pt(6)
    _style_run(p1.add_run(f"{subject_name} · {title}"), size=17.5, bold=True, color="FFFFFF")
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_after = Pt(4)
    _style_run(p2.add_run(subtitle), size=9.2, color="CBD5E1")
    p3 = cell.add_paragraph()
    p3.paragraph_format.space_after = Pt(0)
    _style_run(p3.add_run(f"生成日期：{gen_date}   ｜   数据模式：{'样例演练' if dry_run else '公开数据实采'}"), size=8.5, color="93C5FD")
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(6)


def build_supply_docx(payload: Mapping[str, Any], out_path: pathlib.Path, *, cockpit_html: str = "") -> pathlib.Path:
    """Build editable institutional Word report (.docx) for standard, export_buyers, and compare modes."""
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    mode = resolve_scenario_mode(payload)
    meta = get_scenario_meta(mode)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    subj = payload.get("subject") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    is_dry = bool(ds.get("dry_run"))

    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(1.9)
    sec0.right_margin = Cm(1.9)

    charts = _extract_echarts_svgs(cockpit_html)
    png_map = _rasterize_svgs_to_png([(cid, svg, w) for cid, _t, svg, w in charts])

    if mode == "export_buyers":
        m = core.get("export_buyers") or {}
        sname = str(m.get("keyword") or subj.get("keywords") or "目标材料")
        strat = m.get("stratification") or {}
        reason_hl = m.get("reason_highlights") or {}
        prod_tree = list(m.get("product_tree") or [])
        ents = list(m.get("enterprises") or [])
        cf = m.get("caliber_formal") or {}
        _add_cover_banner(
            doc, tag=meta["cover_tag"], subject_name=sname, title=meta["docx_prefix"],
            gen_date=gen_date, dry_run=is_dry,
            subtitle=f"外贸下游买家 {m.get('foreign_total', 0):,} 家（{m.get('coverage_label', '')}）· 覆盖 {len(prod_tree)} 个下游行业与 {m.get('total_product_entries', 0)} 项产品",
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED)

        # Ch1: 外贸买家核心量化概览、工厂/贸易型分层与跟进优先级结构
        _add_section_heading(
            doc,
            "一、外贸买家核心量化概览、工厂/贸易型分层与跟进优先级结构",
            "汇集外贸买家体量、验厂与工厂属性分层、BD 跟进优先级梯队及四维产业带可视化",
        )
        kpi_metrics = [x for x in (payload.get("metrics") or []) if isinstance(x, Mapping)]
        if kpi_metrics:
            _add_sub_heading(doc, "1.1 外贸下游买家核心量化指标概览")
            _add_styled_table(
                doc,
                ["核心量化指标", "当前观测值", "口径与业务说明"],
                [[str(x.get("label") or "-"), str(x.get("value") or "-"), str(x.get("hint") or "-")] for x in kpi_metrics[:8]],
                [4.0, 3.6, 9.6],
            )
        fac_rows = [
            ("已验厂 · 工厂型企业", sum(1 for e in ents if e.get("is_inspected") and e.get("is_factory")), "最高优先级：已通过第三方验厂且具备自有产线，适合直连外贸大单"),
            ("未验厂 · 工厂型企业", sum(1 for e in ents if not e.get("is_inspected") and e.get("is_factory")), "次优主力池：具备制造能力与出口属性，建议按资本/年限筛优后安排验厂"),
            ("非工厂型 / 贸易及其他", sum(1 for e in ents if not e.get("is_factory")), "渠道协同池：偏向外贸贸易或集成商，适合作为出口分销渠道对接"),
        ]
        _add_sub_heading(doc, "1.2 验厂状态 × 工厂/贸易型分层统计表")
        _add_styled_table(
            doc,
            ["分层类型", "企业数", "占比(推算)", "商务跟进建议"],
            [[lbl, f"{cnt} 家", f"约 {cnt / max(1, len(ents)) * 100:.1f}%", desc] for lbl, cnt, desc in fac_rows],
            [3.8, 1.8, 2.2, 9.4],
        )
        prio_tiers = list(strat.get("priority_tiers") or [])
        if prio_tiers:
            _add_sub_heading(doc, "1.3 BD 拓客跟进优先级分层统计表")
            _add_styled_table(
                doc,
                ["跟进优先级梯队", "企业数", "占比(推算)"],
                [[r.get("tier", "-"), f"{int(r.get('count') or 0)} 家", r.get("share_display", "-")] for r in prio_tiers],
                [8.4, 4.0, 4.8],
            )
        for idx, (cid, ctitle, _svg, _w) in enumerate(charts, start=1):
            if png_map.get(cid):
                _add_figure(doc, f"图 {idx}：{ctitle}", png_map[cid], width_cm=15.6)

        # Ch2: 下游应用产品树与结构化关联逻辑库
        _add_section_heading(
            doc,
            "二、下游应用产品树与结构化关联逻辑库",
            f"覆盖 {len(prod_tree)} 个下游行业（{m.get('total_product_entries', 0)} 项产品）；含关联逻辑 {reason_hl.get('with_reason_count', 0)} 家（约 {reason_hl.get('coverage_pct', 0):.1f}%）",
        )
        if prod_tree:
            _add_sub_heading(doc, "2.1 下游应用行业与配套产品树")
            _add_styled_table(
                doc,
                ["下游行业", "产品条目数", "配套下游产品"],
                [[r.get("industry", "-"), f"{int(r.get('product_count') or 0)} 项", r.get("products_display", "-")] for r in prod_tree],
                [3.0, 2.0, 12.2],
            )
        clusters = list(reason_hl.get("clusters") or [])
        if clusters:
            _add_sub_heading(doc, "2.2 结构化下游产品应用逻辑聚类（销售破冰话术库）")
            _add_styled_table(
                doc,
                ["#", "命中下游产品", "关联企业", "已验厂", "代表外贸企业", "产业链应用匹配理由"],
                [
                    [str(i), c.get("downstream_product", "-"), f"{int(c.get('enterprise_count') or 0)} 家", f"{int(c.get('inspected_count') or 0)} 家", c.get("samples_display", "-"), str(c.get("rationale") or "-")[:120]]
                    for i, c in enumerate(clusters[:12], start=1)
                ],
                [0.8, 2.6, 1.5, 1.4, 4.3, 6.6],
            )

        # Ch3: 外贸下游买家完整跟进名录
        show_n = min(40, len(ents))
        scope_lbl = f"全量 {len(ents)} 家" if len(ents) <= show_n else f"精选前 {show_n} / 共 {len(ents)} 家"
        _add_section_heading(
            doc,
            f"三、外贸下游买家完整跟进名录（{scope_lbl}，含产业链关联逻辑与验厂/产能）",
            "按验厂状态、制造属性、关联深度与资本规模综合排序，附结构化产业链关联逻辑",
        )
        _add_styled_table(
            doc,
            ["#", "企业名称", "分级 / 验厂与产能", "命中产品与产业链关联逻辑", "主营产品", "省市 / 资本与成立"],
            [
                [
                    str(i),
                    e.get("name", "-"),
                    f"{str(e.get('priority') or '-').split('（')[0]}｜{e.get('inspection_label', '-')}/{e.get('factory_label', '-')}",
                    f"【{e.get('downstream_product', '-')}】{__import__('docx_report_kit')._fit_complete_clauses(str(e.get('recommend_reason') or '暂无专项说明'), max_chars=115, end_period=False)}" if e.get("has_reason") else str(e.get("downstream_product") or "-"),
                    __import__("docx_report_kit")._fit_complete_clauses(str(e.get("main_products") or "-"), max_chars=92, end_period=False),
                    f"{e.get('region', '-')}｜{e.get('capital_display', '-')}｜{e.get('found_time', '-')}",
                ]
                for i, e in enumerate(ents[:show_n], start=1)
            ],
            [0.8, 3.2, 2.5, 4.4, 3.3, 3.0],
        )

        _add_section_heading(doc, "附录一：口径与边界", "数据范围、参考依据与阅读提示")
        _add_styled_table(doc, ["口径项", "详细说明"], [
            ["数据范围", cf.get("data_scope", "-")],
            ["参考依据", cf.get("reference_basis", "-")],
            ["需要注意的点", cf.get("attention_text", "-")],
        ], [3.4, 13.8])

        _add_section_heading(doc, "附录二：指标口径与专业术语注释", "")
        _add_styled_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in SCENARIO_GLOSSARY["export_buyers"]], [4.4, 12.8])

    elif mode == "compare":
        m = core.get("material_compare") or {}
        sname = str(m.get("subject_name") or "多材料对比")
        mats: List[str] = list(m.get("materials") or [])
        summaries = list(m.get("material_summaries") or [])
        all_inds = list(m.get("all_industries") or [])
        prov_rows = list(m.get("province_comparison") or [])
        overlaps = list(m.get("overlapping_enterprises") or [])
        reps = list(m.get("representative_enterprises") or [])
        cf = m.get("caliber_formal") or {}
        _add_cover_banner(
            doc, tag=meta["cover_tag"], subject_name=sname, title=meta["docx_prefix"],
            gen_date=gen_date, dry_run=is_dry,
            subtitle=f"对标材料：{'、'.join(mats)} · 合并下游行业 {len(all_inds)} 个 · 跨材料去重样本 {(m.get('data_hygiene') or {}).get('distinct_enterprise_count', (m.get('data_hygiene') or {}).get('clean_count', 0)):,} 家",
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED)

        # Ch1: 不同材料的下游行业与客户分布
        _add_section_heading(doc, "一、不同材料的下游行业与客户分布", "从下游行业广度、企业池体量、外贸渗透、验厂密度、资本成熟度与区域集群六维对比")
        _add_sub_heading(doc, "1.1 多材料下游生态核心指标对照总表")
        _add_styled_table(
            doc,
            ["对标材料", "行业 / 产品", "下游检索展示量与样本", "外贸下游 / 占比", "已验厂 / 密度", "资本中位 / 均龄", "核心省域 / 同名主体"],
            [
                [
                    s.get("material", "-"),
                    f"{s.get('industry_count', 0)} 类 / {s.get('product_entry_count', 0)} 项",
                    f"{s.get('pool_total_display', '-')}。{s.get('sample_note') or '样本 ' + str(s.get('sample_count', 0)) + ' 家'}",
                    f"{s.get('foreign_total_display', '-')}（{s.get('foreign_ratio_display', '-')}）",
                    f"{s.get('inspected_total_display', '-')}（{s.get('inspected_density_display', '-')}）",
                    "{} / {}".format(
                        f"{s['capital_median_wan']:,.1f}万" if s.get("capital_median_wan") is not None else "-",
                        f"{s['age_avg_years']:.1f}年" if s.get("age_avg_years") is not None else "-",
                    ),
                    f"{s.get('top_provinces_display', '-')}｜同名 {s.get('namesake_display', '-')}",
                ]
                for s in summaries
            ],
            [1.6, 1.9, 2.5, 2.5, 2.5, 2.4, 3.8],
        )
        for idx, (cid, ctitle, _svg, _w) in enumerate(charts, start=1):
            if png_map.get(cid):
                _add_figure(doc, f"图 {idx}：{ctitle}", png_map[cid], width_cm=15.6)

        # Ch2: 下游应用行业重合矩阵与省域产业带分布对比
        _add_section_heading(
            doc,
            "二、下游应用行业重合矩阵与省域产业带分布对比",
            f"重合行业 {len(m.get('shared_industries') or [])} 个 / 专属行业 {len(m.get('exclusive_industries') or [])} 个；省域重合 {m.get('shared_provinces_count', 0)} 省（重合度约 {m.get('province_jaccard_pct', 0):.1f}%）",
        )
        _add_sub_heading(doc, "2.1 下游应用行业重合与专属分布矩阵")
        n_m = max(1, len(mats))
        ind_m_w = round(11.8 / n_m, 2)
        ind_widths = [3.2, 2.2] + [ind_m_w] * (n_m - 1) + [round(17.2 - 5.4 - ind_m_w * (n_m - 1), 2)]
        _add_styled_table(
            doc,
            ["下游行业", "生态归属"] + [f"{mt} 配套下游产品" for mt in mats],
            [
                [r["industry"], "重合行业" if r["is_shared"] else "专属行业"]
                + [
                    f"{r['counts'].get(mt, 0)} 项：{__import__('docx_report_kit')._fit_complete_clauses(str((r.get('products_by_material') or {}).get(mt) or '-'), max_chars=105, end_period=False)}"
                    if r["counts"].get(mt, 0) > 0 else "0 项（未覆盖）"
                    for mt in mats
                ]
                for r in all_inds
            ],
            ind_widths,
        )
        if prov_rows:
            top_p = prov_rows[:15]
            _add_sub_heading(doc, f"2.2 省域产业带分布对比矩阵（TOP {len(top_p)} 省份）")
            p_m_w = round(6.4 / n_m, 2)
            prov_widths = [2.4] + [p_m_w] * n_m + [2.2, 2.4, round(17.2 - 2.4 - p_m_w * n_m - 4.6, 2)]
            _add_styled_table(
                doc,
                ["省份"] + [f"{mt} 样本数" for mt in mats] + ["合计样本", "重合属性", "主导材料"],
                [
                    [p["province"]]
                    + [f"{int((p.get('counts') or {}).get(mt) or 0)} 家" for mt in mats]
                    + [f"{int(p.get('total_sample') or 0)} 家", "重合省域" if p.get("is_shared") else "单材独有", f"{p.get('lead_material', '-')} 主导"]
                    for p in top_p
                ],
                prov_widths,
            )

        # Ch3: 跨材料重合买家与各材料标杆制造企业代表名录
        show_rep_n = min(35, len(reps))
        rep_scope = f"前 {show_rep_n} / 共 {len(reps)} 家" if len(reps) > show_rep_n else f"全量 {len(reps)} 家"
        _add_section_heading(
            doc,
            f"三、跨材料重合买家与各材料标杆制造企业代表名录（{rep_scope}，含关联逻辑）",
            "精确核查跨材料重叠买家，并按材料均衡精选高优先级标杆制造客户及产业链关联逻辑",
        )
        _add_sub_heading(doc, f"3.1 跨材料重合下游买家清单（共 {len(overlaps)} 家）")
        _add_styled_table(
            doc,
            ["#", "企业名称", "命中材料", "地区", "验厂 / 产能", "注册资本", "主营产品"],
            [
                [str(i), o["name"], o["materials_display"], o["region"], f"{o['inspection_label']}/{o['factory_label']}", o.get("capital_display", "-"), __import__("docx_report_kit")._fit_complete_clauses(str(o.get("main_products") or "-"), max_chars=92, end_period=False)]
                for i, o in enumerate(overlaps[:20], start=1)
            ]
            or [["-", "无重合主体", "-", "-", "-", "-", "两份名单的客户构成有差异。可分别联系客户，并核实共同应用行业是否需要两类材料"]],
            [0.8, 3.6, 2.2, 2.2, 2.2, 2.0, 4.2],
        )
        if reps:
            # Round-robin balance across materials so every compared material is evenly represented
            by_mat: Dict[str, List[Mapping[str, Any]]] = {mt: [] for mt in mats}
            for e in reps:
                mt_k = str(e.get("material") or "")
                by_mat.setdefault(mt_k, []).append(e)
            balanced_reps: List[Mapping[str, Any]] = []
            idx_ptrs = {k: 0 for k in by_mat}
            mat_order = [k for k in by_mat if by_mat[k]]
            while len(balanced_reps) < show_rep_n and mat_order:
                progressed = False
                for k in mat_order:
                    if idx_ptrs[k] < len(by_mat[k]) and len(balanced_reps) < show_rep_n:
                        balanced_reps.append(by_mat[k][idx_ptrs[k]])
                        idx_ptrs[k] += 1
                        progressed = True
                if not progressed:
                    break
            _add_sub_heading(doc, f"3.2 各材料标杆下游制造企业代表名录（精选前 {len(balanced_reps)} / 共 {len(reps)} 家）")
            _add_styled_table(
                doc,
                ["材料", "企业名称", "命中产品与产业链关联逻辑", "主营产品", "地区 / 资本与成立", "验厂状态"],
                [
                    [
                        e.get("material", "-"),
                        e.get("name", "-"),
                        f"【{e.get('downstream_product', '-')}】{__import__('docx_report_kit')._fit_complete_clauses(str(e.get('recommend_reason') or ''), max_chars=115, end_period=False)}" if e.get("has_reason") else str(e.get("downstream_product") or "-"),
                        __import__("docx_report_kit")._fit_complete_clauses(str(e.get("main_products") or "-"), max_chars=92, end_period=False),
                        f"{e.get('region', '-')}｜{e.get('capital_display', '-')}｜{e.get('found_time', '-')}",
                        e.get("inspection_label", "-"),
                    ]
                    for e in balanced_reps
                ],
                [1.5, 3.3, 4.6, 3.2, 3.0, 1.6],
            )

        _add_section_heading(doc, "附录一：口径与边界", "数据范围、参考依据与阅读提示")
        _add_styled_table(doc, ["口径项", "详细说明"], [
            ["数据范围", cf.get("data_scope", "-")],
            ["参考依据", cf.get("reference_basis", "-")],
            ["需要注意的点", cf.get("attention_text", "-")],
        ], [3.4, 13.8])

        _add_section_heading(doc, "附录二：指标口径与专业术语注释", "")
        _add_styled_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in SCENARIO_GLOSSARY["compare"]], [4.4, 12.8])

    else:  # standard
        sname = str(subj.get("keywords") or subj.get("matchKeyword") or "产业链下游")
        ents = list(core.get("enterprise_records") or [])
        prods = list(core.get("product_records") or [])
        relations = list(core.get("product_relation") or [])
        reason_hl = core.get("reason_highlights") or {}
        fq = core.get("factory_qualification") or {}
        strat = core.get("stratification") or {}
        cal = payload.get("caliber") or {}
        _add_cover_banner(
            doc, tag=meta["cover_tag"], subject_name=sname, title=meta["docx_prefix"],
            gen_date=gen_date, dry_run=is_dry,
            subtitle=f"下游行业 {len(prods)} 类 · 去重下游候选企业样本 {len(ents)} 家 · 含验厂/工厂属性与工艺关联逻辑",
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED)

        # Ch1: 产业链下游核心量化概览与四维可视化图谱
        _add_section_heading(doc, "一、产业链下游核心量化概览与四维可视化图谱", "汇集产业链下游规模、验厂与制造属性结构、城市集聚度及四维分布图谱")
        kpi_metrics = [x for x in (payload.get("metrics") or []) if isinstance(x, Mapping)]
        kpi_rows = [[str(x.get("label") or "-"), str(x.get("value") or "-"), str(x.get("hint") or "-")] for x in kpi_metrics[:6]]
        if fq:
            pool_ver = fq.get("全池已验厂数")
            ver_hint = f"样本已验厂 {fq.get('已验厂数', 0)}/{fq.get('样本数', len(ents))} 家" + (f"；全池已验厂 {pool_ver:,} 家" if isinstance(pool_ver, int) else "")
            kpi_rows.append(["样本工厂型 / 已验厂占比", f"{fq.get('工厂型企业占比', '-')} / {fq.get('已验厂占比', '-')}", ver_hint])
        if strat.get("capital_median_wan") is not None:
            kpi_rows.append([
                "样本中位注册资本 / 资深厂",
                f"{float(strat['capital_median_wan']):,.1f} 万元 / 10年+ {int(strat.get('mature_10y_count') or 0)} 家",
                f"已确认人民币单位样本 {int(strat.get('capital_valid_count') or 0)} 家；平均成立年限 {strat.get('age_avg_years', '-')} 年",
            ])
        if kpi_rows:
            _add_sub_heading(doc, "1.1 产业链下游核心量化指标总览")
            _add_styled_table(doc, ["核心量化指标", "当前观测值", "业务口径说明"], kpi_rows, [4.2, 3.8, 9.2])
        for idx, (cid, ctitle, _svg, _w) in enumerate(charts, start=1):
            if png_map.get(cid):
                _add_figure(doc, f"图 {idx}：{ctitle}", png_map[cid], width_cm=15.6)

        # Ch2: 下游应用行业与高频命中产品矩阵
        clusters = list(reason_hl.get("clusters") or [])
        _add_section_heading(
            doc,
            "二、下游应用行业与高频命中产品矩阵",
            f"涵盖 {len(prods)} 个下游行业方向及 Top {min(12, len(clusters))} 高频命中下游产品应用匹配逻辑",
        )
        _add_sub_heading(doc, "2.1 下游应用行业与配套产品目录")
        _add_styled_table(doc, ["下游行业", "配套下游产品"], [[r.get("下游行业"), r.get("下游产品")] for r in prods[:16]], [3.8, 13.4])
        if clusters:
            _add_sub_heading(doc, f"2.2 命中下游产品关联企业排行（Top {min(12, len(clusters))}）")
            _add_styled_table(
                doc,
                ["#", "命中下游产品", "关联企业", "其中已验厂", "代表候选企业", "核心应用匹配逻辑"],
                [
                    [
                        str(i),
                        c.get("downstream_product", "-"),
                        f"{int(c.get('enterprise_count') or 0)} 家",
                        f"{int(c.get('inspected_count') or 0)} 家",
                        c.get("samples_display", "-"),
                        __import__("docx_report_kit")._fit_complete_clauses(str(c.get("rationale") or "-"), max_chars=140, end_period=False),
                    ]
                    for i, c in enumerate(clusters[:12], start=1)
                ],
                [0.8, 2.5, 1.5, 1.5, 4.3, 6.6],
            )

        # Ch3: 标杆候选制造企业优先跟进名录（精选前 40 / 共 273 家，含产业链关联逻辑）
        show_n = min(40, len(ents))
        scope_lbl = (
            f"展示前 {show_n} 家，采集留存 {len(ents)} 家"
            if len(ents) > show_n else f"采集留存 {len(ents)} 家"
        )
        rel_map = {str(r.get("企业名称") or ""): r for r in relations if isinstance(r, Mapping)}
        _add_section_heading(
            doc,
            f"三、标杆候选制造企业优先跟进名录（{scope_lbl}，含产业链关联逻辑）",
            "按验厂认证、制造产能与资本规模综合排序，附命中下游产品与产业链关联逻辑",
        )
        ent_rows = []
        for i, e in enumerate(ents[:show_n], start=1):
            ename = str(e.get("企业名称") or "-")
            rel = rel_map.get(ename) or {}
            ds_prod = str(e.get("命中下游产品") or rel.get("下游产品") or "-")
            reason_txt = str(e.get("推荐理由") or rel.get("关联理由") or "").strip()
            logic_cell = f"【{ds_prod}】{__import__('docx_report_kit')._fit_complete_clauses(reason_txt, max_chars=115, end_period=False)}" if reason_txt and reason_txt != "-" else ds_prod
            raw_mp = e.get("主营产品") or "-"
            if isinstance(raw_mp, str) and raw_mp.startswith("["):
                try:
                    parsed_mp = json.loads(raw_mp)
                    if isinstance(parsed_mp, list):
                        raw_mp = "、".join(str(x) for x in parsed_mp[:8])
                except Exception:
                    pass
            ent_rows.append([
                str(i),
                ename,
                logic_cell,
                __import__("docx_report_kit")._fit_complete_clauses(str(raw_mp), max_chars=92, end_period=False),
                f"{e.get('地区') or e.get('城市') or '-'}｜{e.get('注册资本') or '-'}｜{e.get('成立时间') or '-'}",
                f"{e.get('工厂型企业', '-')}/{e.get('是否已验厂', '-')}",
            ])
        _add_styled_table(
            doc,
            ["#", "企业名称", "产业链关联逻辑", "主营产品", "地区 / 资本与成立", "工厂 / 验厂"],
            ent_rows,
            [0.8, 3.3, 4.7, 3.3, 3.1, 2.0],
        )

        _add_section_heading(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        filter_notes = describe_search_filters(payload)
        _add_styled_table(doc, ["口径项", "详细说明"], [
            ["数据范围", cal.get("data_scope") or "-"],
            ["参考依据", cal.get("reference_basis") or "公开产业链上下游知识图谱、企业主营产品、第三方验厂认证与工商公示信息。"],
            *([["筛选条件", "\n".join(filter_notes)]] if filter_notes else []),
            [
                "需要注意的点",
                cal.get("limit")
                or "、".join(str(x).strip() for x in (cal.get("attention_points") or []) if str(x).strip())
                or "候选企业的采购需求和合作状态需结合近期公开信息或直接沟通核实。",
            ],
        ], [3.4, 13.8])

        _add_section_heading(doc, "附录二：指标口径与专业术语注释", "")
        _add_styled_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in DOMAIN_GLOSSARY], [4.4, 12.8])

    doc.save(str(out_path))
    return out_path


# --------------------------------------------------------------------------- #
# 5. Executive IM Decision Brief Renderer (`export_buyers` & `compare`)
# --------------------------------------------------------------------------- #

def render_scenario_brief_md(payload: Mapping[str, Any]) -> str:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    if mode == "export_buyers":
        m = core.get("export_buyers") or {}
        kw = str(m.get("keyword") or "目标材料")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        strat = m.get("stratification") or {}
        reason_hl = m.get("reason_highlights") or {}
        ents = list(m.get("enterprises") or [])

        lines = [
            f"# 外贸下游买家速报 · {kw}",
            "",
            "## 一、核心决策研判",
            "",
        ]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "",
            "## 二、口径与边界",
            "",
            f"- **数据范围**：{cf.get('data_scope', '-')}",
            f"- **参考依据**：{cf.get('reference_basis', '-')}",
            f"- **需要注意的点**：{cf.get('attention_text', '-')}",
            "",
            "## 三、核心量化指标一览",
            "",
            "| 指标 | 数值 | 口径说明 |",
            "| --- | --- | --- |",
        ])
        for met in (payload.get("metrics") or []):
            lines.append(f"| **{met.get('label', '-')}** | `{met.get('value', '-')}` | {sanitize_scope_copy(met.get('hint', '-'))} |")
        lines.extend([
            "",
            "## 四、重点省域集群、高潜外贸买家与关联逻辑",
            "",
            "- **核心省份 TOP 5**：" + ("、".join(f"{r['name']}({r['count']}家/{r['share_display']})" for r in (strat.get("provinces") or [])[:5]) or "-"),
            "- **高频下游配套产品**：" + ("、".join(f"{c['downstream_product']}({c['enterprise_count']}家)" for c in (reason_hl.get("clusters") or [])[:5]) or "-"),
            "",
            "### 优先跟进外贸买家 TOP 8",
            "",
        ])
        for e in ents[:8]:
            mp_list = e.get("main_products_list") or []
            mp_brief = ("、".join(mp_list[:6]) + (f" 等{len(mp_list)}项" if len(mp_list) > 6 else "")) if mp_list else e["main_products"]
            lines.append(f"- **{e['name']}**（{e['region']}｜{e['inspection_label']}·{e['factory_label']}｜{e['capital_display']}｜成立 {e['found_time']}）— 主营：{mp_brief}")
        lines.extend([
            "",
            "## 五、数据问题发现以及处理方式",
            "",
            f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
        ])
        for fa in (hyg.get("findings_and_actions") or []):
            lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
        lines.extend(["", "## 六、指标口径与专业术语注释", ""])
        for t, d in SCENARIO_GLOSSARY["export_buyers"]:
            lines.append(f"- **{t}**：{d}")
        lines.extend(["", "---", f"注：完整交互式看板、A4 PDF、可编辑 Excel 与 Word 专报请查看同目录文件（生成日期：{gen_date}）。"])
        return "\n".join(lines).rstrip() + "\n"

    # compare
    m = core.get("material_compare") or {}
    sname = str(m.get("subject_name") or "多材料对比")
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}
    lines = [
        f"# 多材料下游生态对比速报 · {sname}",
        "",
        "## 一、核心对比研判",
        "",
    ]
    for c in (m.get("executive_highlights") or [])[:4]:
        lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
    lines.extend([
        "",
        "## 二、口径与边界",
        "",
        f"- **数据范围**：{cf.get('data_scope', '-')}",
        f"- **参考依据**：{cf.get('reference_basis', '-')}",
        f"- **需要注意的点**：{cf.get('attention_text', '-')}",
        "",
        "## 三、多材料核心生态量化指标对照",
        "",
        "| 对标材料 | 下游行业/产品 | 下游企业总池 | 外贸下游 / 占比 | 已验厂 / 密度 | 核心省域 TOP 3 | 在营同名(独立) |",
        "| --- | --- | --- | --- | --- | --- | ---: |",
    ])
    for s in (m.get("material_summaries") or []):
        lines.append(
            f"| **{s['material']}** | `{s['industry_count']} 类 / {s['product_entry_count']} 项` | `{s['pool_total_display']}` | "
            f"`{s['foreign_total_display']}`（{s['foreign_ratio_display']}） | `{s['inspected_total_display']}`（{s['inspected_density_display']}） | "
            f"{s['top_provinces_display']} | `{s['namesake_display']}` |"
        )
    shared_inds = [r["industry"] for r in (m.get("shared_industries") or [])]
    overlaps = list(m.get("overlapping_enterprises") or [])
    lines.extend([
        "",
        "## 四、行业重合、省域集群与跨材料重合买家",
        "",
        f"- **重合下游行业（{len(shared_inds)} 个）**：{'、'.join(shared_inds) if shared_inds else '无重合（完全错位互补）'}",
        f"- **省域重合覆盖**：重合 {m.get('shared_provinces_count', 0)} 个省份（省域重合度约 {m.get('province_jaccard_pct', 0):.1f}%）",
        f"- **跨材料重合下游买家（{len(overlaps)} 家）**：" + (
            "、".join(o["name"] for o in overlaps[:6]) if overlaps else "当前样本为 0 家（两类材料下游客群显著分化，建议按行业联系客户并在重合行业联合切入）"
        ),
        "",
        "## 五、核心指标摘要",
        "",
        "| 指标 | 数值 | 口径说明 |",
        "| --- | --- | --- |",
    ])
    for met in (payload.get("metrics") or []):
        lines.append(f"| **{met.get('label', '-')}** | `{met.get('value', '-')}` | {sanitize_scope_copy(met.get('hint', '-'))} |")
    lines.extend([
        "",
        "## 六、数据问题发现以及处理方式",
        "",
        f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
    ])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
    lines.extend(["", "## 七、指标口径与专业术语注释", ""])
    for t, d in SCENARIO_GLOSSARY["compare"]:
        lines.append(f"- **{t}**：{d}")
    lines.extend(["", "---", f"注：完整交互式对比看板、A4 PDF、可编辑 Excel 与 Word 专报请查看同目录文件（生成日期：{gen_date}）。"])
    return "\n".join(lines).rstrip() + "\n"
