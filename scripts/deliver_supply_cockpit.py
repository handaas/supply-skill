#!/usr/bin/env python3
"""V2 Flagship Supply-Chain Downstream Customer & Product Radar HTML for supply-skill."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from static_charts import embed_static_charts


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _chart_box(title: str, chart_type: str, spec: Dict[str, Any], subtitle: str = "") -> str:
    encoded = html.escape(json.dumps(spec, ensure_ascii=False, separators=(",", ":")), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">ECharts</span></div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{encoded}"></div>'
        '</div>'
    )


def describe_search_filters(payload: Mapping[str, Any]) -> List[str]:
    """Surface capital criteria and the result of the independent advanced query."""
    caliber = payload.get("caliber") or {}
    conditions = str(caliber.get("match_type") or "").split("；")
    notes = [part.strip() for part in conditions if part.strip().startswith("注册资本")]
    sources = (payload.get("data_source") or {}).get("source_status") or {}
    scope_note = caliber.get("advanced_filter_note")
    if scope_note:
        notes.append(scope_note)
    elif sources.get("advanced_filter_list") == "error":
        notes.append("已提交高级筛选条件，查询接口受阻，未验证条件生效。")
    return notes


def render_supply_cockpit_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline Supply-Chain Downstream Customer Radar HTML."""
    subject = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    kw = str(subject.get("keywords") or subject.get("matchKeyword") or subject.get("enterprise") or "产业链下游")

    products = list(core.get("product_records") or [])
    industries = list(core.get("industry_dist") or [])
    enterprises = list(core.get("enterprise_records") or [])
    relations = list(core.get("product_relation") or [])
    regions = list(core.get("region_dist") or [])
    fq = core.get("factory_qualification") or {}
    strat = core.get("stratification") or {}
    reason_hl = core.get("reason_highlights") or {}
    filt_rows = list(core.get("filter_records") or [])

    # A retained sample does not establish the total pool.
    total_value = next(
        (m.get("value") for m in (payload.get("metrics") or []) if isinstance(m, Mapping) and m.get("label") == "下游企业数"),
        None,
    )
    ent_total_metric = str(total_value).strip() if total_value is not None else "-"
    ent_total_metric = ent_total_metric or "-"
    ent_sample_metric = str(len(enterprises)) if isinstance(core.get("enterprise_records"), list) else "-"
    sample = core.get("downstream_sample") or {}
    total_label = "下游企业总池"
    total_display = f"{ent_total_metric} 家" if ent_total_metric != "-" else "-"
    if sample and not sample.get("reliable_total"):
        total_label = "下游检索展示量"
        display_total = sample.get("upstream_display_total")
        total_display = f"{display_total:,} 条" if display_total is not None else "-"
        if sample.get("at_display_limit"):
            total_label = "下游检索展示上限"
    # The two counts share a unit only when the denominator is a company count.
    if sample and not sample.get("reliable_total"):
        count_pair = f"{total_display} · {ent_sample_metric} 家"
    else:
        count_pair = f"{ent_total_metric} / {ent_sample_metric} 家"
    pool_verified = fq.get("全池已验厂数")

    chart_blocks: List[str] = []
    if regions:
        chart_blocks.append(_chart_box(
            "下游候选企业城市分布 TOP 10",
            "bar",
            {
                "type": "bar", "orient": "v", "unit": "家",
                "names": [str(r.get("城市") or "-")[:8] for r in regions[:10]],
                "values": [float(str(r.get("企业数") or 0).replace(",", "")) for r in regions[:10]],
            },
            subtitle=f"基于当前去重样本 {len(enterprises)} 家统计，覆盖 {len(regions)} 城",
        ))
    if industries:
        chart_blocks.append(_chart_box(
            "覆盖下游行业产品条目分布",
            "bar",
            {
                "type": "bar", "orient": "h", "unit": "项",
                "names": [str(r.get("下游行业") or "-")[:14] for r in industries[:10]][::-1],
                "values": [
                    float(str(r.get("下游产品条目数") or r.get("记录数") or 0).replace(",", ""))
                    for r in industries[:10]
                ][::-1],
            },
            subtitle="按下游行业展开的配套产品条目数聚合",
        ))
    cap_tiers = [r for r in (strat.get("capital_tiers") or []) if isinstance(r, Mapping) and (r.get("count") or 0) > 0]
    if cap_tiers:
        chart_blocks.append(_chart_box(
            "下游企业注册资本规模结构",
            "pie",
            {
                "type": "pie", "donut": True,
                "data": [{"name": str(r.get("tier") or "-"), "value": int(r.get("count") or 0)} for r in cap_tiers],
            },
            subtitle=(
                f"已确认人民币单位样本 {strat.get('capital_valid_count', 0)} 家 · 中位数 {strat.get('capital_median_wan', '-')} 万元"
                if strat.get("capital_median_wan") is not None else "按注册资本分档聚合"
            ),
        ))
    age_brackets = [r for r in (strat.get("age_brackets") or []) if isinstance(r, Mapping) and (r.get("count") or 0) > 0]
    if age_brackets:
        chart_blocks.append(_chart_box(
            "下游企业成立年限梯队分布",
            "bar",
            {
                "type": "bar", "orient": "v", "unit": "家",
                "names": [str(r.get("bracket") or "-") for r in age_brackets],
                "values": [int(r.get("count") or 0) for r in age_brackets],
            },
            subtitle=(
                f"平均成立年限 {strat.get('age_avg_years', '-')} 年 · 10年以上资深企业 {strat.get('mature_10y_count', 0)} 家"
                if strat.get("age_avg_years") is not None else "按成立年限分档统计"
            ),
        ))
    if not chart_blocks:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        chart_blocks.append(_chart_box(
            "产业链维度覆盖度",
            "gauge",
            {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%"},
        ))

    prod_cards = "".join(
        f'<div class="sc-card"><div class="sc-ind">{_esc(r.get("下游行业") or "-")}</div>'
        f'<div class="sc-prods">{_esc(r.get("下游产品") or "-")}</div></div>'
        for r in products[:16]
    ) or '<div class="empty-tip">当前未返回下游产品目录映射。</div>'

    # Structured application rationale clusters
    clusters = list(reason_hl.get("clusters") or [])
    reason_section_html = ""
    if clusters:
        cl_rows = "".join(
            f'<tr><td>{i}</td><td><span class="badge">{_esc(c.get("downstream_product") or "-")}</span></td>'
            f'<td style="text-align:right;font-weight:700;">{int(c.get("enterprise_count") or 0)} 家</td>'
            f'<td style="text-align:right;">{int(c.get("inspected_count") or 0)} 家</td>'
            f'<td>{_esc(c.get("samples_display") or "-")}</td>'
            f'<td style="font-size:11.5px;color:var(--muted);">{_esc(str(c.get("rationale") or "-")[:130])}</td></tr>'
            for i, c in enumerate(clusters[:12], start=1)
        )
        reason_section_html = (
            '<section class="sec-card" style="overflow-x:auto;">'
            f'<div class="panel-title"><span>高频下游配套产品与应用关联逻辑库</span>'
            f'<span class="badge">覆盖 {reason_hl.get("with_reason_count", 0)} 家（约 {reason_hl.get("coverage_pct", 0):.1f}%）</span></div>'
            '<table><thead><tr><th>#</th><th>命中下游产品</th><th style="text-align:right;">关联企业</th>'
            '<th style="text-align:right;">其中已验厂</th><th>代表候选企业</th><th>核心应用匹配逻辑</th></tr></thead>'
            f'<tbody>{cl_rows}</tbody></table></section>'
        )

    rel_map = {str(r.get("企业名称") or ""): r for r in relations if isinstance(r, Mapping)}
    ent_items: List[Dict[str, str]] = []
    for idx, e in enumerate(enterprises, start=1):
        name = str(e.get("企业名称") or "-")
        raw_mp = e.get("主营产品") or "-"
        if isinstance(raw_mp, str) and raw_mp.startswith("["):
            try:
                parsed = json.loads(raw_mp)
                if isinstance(parsed, list):
                    raw_mp = "、".join(str(x) for x in parsed[:8])
            except Exception:
                pass
        rel = rel_map.get(name) or {}
        reason_txt = str(e.get("推荐理由") or rel.get("关联理由") or "-")
        ds_prod = str(e.get("命中下游产品") or rel.get("下游产品") or "-")
        ent_items.append({
            "index": str(idx),
            "name": name,
            "products": str(raw_mp),
            "region": str(e.get("地区") or e.get("城市") or e.get("省份") or "-"),
            "capital": str(e.get("注册资本") or "-"),
            "found": str(e.get("成立时间") or "-"),
            "factory": str(e.get("工厂型企业") or e.get("是否工厂") or "-"),
            "verified": str(e.get("是否已验厂") or e.get("已验厂") or "-"),
            "priority": str(e.get("跟进优先级") or "-"),
            "downstream_prod": ds_prod,
            "reason": reason_txt,
        })

    fold_limit = 30
    row_parts: List[str] = []
    for i_idx, x in enumerate(ent_items):
        v_cls = "pill-ok" if x["verified"] == "已验厂" else "pill-muted"
        f_cls = "badge" if "工厂" in x["factory"] else "pill-muted"
        extra_cls = ' class="row-extra"' if i_idx >= fold_limit else ""
        reason_sub = (
            f'<div style="font-size:11px;color:var(--muted);margin-top:2px;">应用逻辑：{_esc(x["reason"][:95])}</div>'
            if x["reason"] not in ("", "-") else ""
        )
        row_parts.append(
            f'<tr{extra_cls}><td>{x["index"]}</td><td><strong>{_esc(x["name"])}</strong>{reason_sub}</td>'
            f'<td><span class="badge">{_esc(x["downstream_prod"])}</span></td>'
            f'<td>{_esc(x["products"][:76])}</td>'
            f'<td>{_esc(x["region"])}<div style="font-size:11px;color:var(--muted);">{_esc(x["capital"])} · {_esc(x["found"])}</div></td>'
            f'<td><span class="{f_cls}">{_esc(x["factory"])}</span></td>'
            f'<td><span class="{v_cls}">{_esc(x["verified"])}</span></td></tr>'
        )
    rows_html = "".join(row_parts) or "<tr><td colspan='7'>当前样本无下游企业明细</td></tr>"

    fold_btn = (
        f'<button class="btn-mini" id="btnFold" data-open="0" type="button">展开全部 {len(ent_items)} 家</button>'
        if len(ent_items) > fold_limit else ""
    )

    adv_section_html = ""
    if filt_rows:
        adv_trs = "".join(
            f'<tr><td>{i}</td><td><strong>{_esc(r.get("企业名称") or "-")}</strong></td>'
            f'<td>{_esc(r.get("法定代表人") or "-")}</td><td>{_esc(r.get("注册资本") or "-")}</td>'
            f'<td>{_esc(r.get("成立时间") or "-")}</td><td>{_esc(r.get("企业标签") or "-")}</td></tr>'
            for i, r in enumerate(filt_rows[:50], start=1)
        )
        adv_section_html = (
            '<section class="sec-card" style="overflow-x:auto;">'
            f'<div class="panel-title"><span>独立高级筛选企业样本</span><span class="badge">展示 {min(50, len(filt_rows))} 条 / 共收录 {len(filt_rows)} 条</span></div>'
            '<table><thead><tr><th>#</th><th>企业名称</th><th>法定代表人</th><th>注册资本</th><th>成立时间</th><th>企业标签</th></tr></thead>'
            f'<tbody>{adv_trs}</tbody></table></section>'
        )

    ent_json = json.dumps(ent_items, ensure_ascii=False).replace("<", "\\u003c").replace("</script", "<\\/script")
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    verified_hint = (
        f"样本 {fq.get('样本数', len(enterprises))} 家 · 全池已验厂 {pool_verified:,} 家"
        if isinstance(pool_verified, int) else f"样本数 {fq.get('样本数', len(enterprises))} 家"
    )
    filter_conditions = "".join(f"<p>{_esc(note)}</p>" for note in describe_search_filters(payload))
    filter_scope_html = (
        f'<section class="sec-card" aria-label="筛选条件"><div class="panel-title">筛选条件</div>{filter_conditions}</section>'
        if filter_conditions else ""
    )

    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(kw)} · 产业链下游拓客雷达看板</title>
<style>
:root{{--bg:#f4f7fb;--card:#ffffff;--ink:#0f172a;--muted:#64748b;--navy:#0f3a6e;--accent:#0284c7;--border:#dbe5f0;--badge:#e8f2fc;--badge-fg:#0b4f94;}}
body.theme-dark{{--bg:#09111f;--card:#101c30;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1d4ed8;--accent:#38bdf8;--border:#1e304d;--badge:#172b4d;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:18px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}}
.sub{{font-size:12px;opacity:.9;margin-top:4px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:5px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 16px;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:21px;font-weight:800;color:var(--accent);margin:4px 0;font-variant-numeric:tabular-nums;}}
.kpi .hint{{font-size:11px;color:var(--muted);}}
.sec-card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;}}
.panel-title{{font-size:14.5px;font-weight:800;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin-bottom:6px;}}
.charts-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;}}
@media (max-width:920px){{.charts-grid{{grid-template-columns:1fr;}}}}
.chart-card{{background:var(--bg);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.sc-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px;}}
.sc-card{{background:var(--bg);border:1px solid var(--border);border-left:4px solid var(--accent);border-radius:8px;padding:10px 12px;}}
.sc-ind{{font-size:12.5px;font-weight:800;color:var(--navy);margin-bottom:4px;}}
body.theme-dark .sc-ind{{color:#93c5fd;}}
.sc-prods{{font-size:12px;color:var(--ink);line-height:1.5;}}
.filter-bar{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px;align-items:center;}}
.filter-bar input{{flex:1;min-width:220px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--ink);font-size:12px;}}
.filter-bar select{{padding:7px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--ink);font-size:12px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:9px 10px;white-space:nowrap;}}
td{{padding:9px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-muted{{display:inline-block;padding:2px 8px;border-radius:999px;background:#f1f5f9;color:#475569;font-size:11px;font-weight:600;white-space:nowrap;}}
body.theme-dark .pill-ok{{background:rgba(22,163,74,.25);color:#86efac;}}
body.theme-dark .pill-muted{{background:#1e293b;color:#94a3b8;}}
.row-extra{{display:none;}}
.empty-tip{{font-size:12px;color:var(--muted);padding:8px 0;}}
@media print{{
  .actions,.filter-bar,.btn-mini{{display:none !important;}}
  .row-extra{{display:table-row !important;}}
  .charts-grid{{grid-template-columns:repeat(2,minmax(0,1fr)) !important;}}
}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(kw)} · 产业链下游拓客雷达看板</h1>
    <div class="sub">下游行业：{len(industries)} 类 ｜ {_esc(total_label)}：{_esc(total_display)} ｜ 去重样本：{ent_sample_metric} 家 ｜ 工厂型占比：{_esc(fq.get("工厂型企业占比", "-"))} ｜ 已验厂占比：{_esc(fq.get("已验厂占比", "-"))}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')" type="button">切换显示主题</button>
    <button class="btn" id="btnCsv" type="button">导出筛选 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 导出 PDF</button>
  </div>
</header>
<main class="wrap">
  <section class="kpi-grid">
    <div class="kpi"><div class="label">下游行业 / 产品目录</div><div class="val">{len(industries)} 类 / {sum(int(float(str(r.get("下游产品条目数") or r.get("记录数") or 0).replace(",", ""))) for r in industries)} 项</div><div class="hint">基于关键词产业链映射</div></div>
    <div class="kpi"><div class="label">{_esc(total_label)} · 去重样本</div><div class="val">{_esc(count_pair)}</div><div class="hint">{_esc(sample.get("note") or "已自动去重并按验厂与资本排序")}</div></div>
    <div class="kpi"><div class="label">样本工厂型 / 已验厂</div><div class="val">{_esc(fq.get("工厂型企业占比", "-"))} / {_esc(fq.get("已验厂占比", "-"))}</div><div class="hint">{_esc(verified_hint)}</div></div>
    <div class="kpi"><div class="label">覆盖核心城市 / CR3</div><div class="val">{len(regions)} 城</div><div class="hint">省域与城市产业带集聚定位</div></div>
  </section>
  {filter_scope_html}
  <section class="sec-card">
    <div class="panel-title"><span>下游行业、区域与企业结构可视化</span><span class="badge">离线矢量 SVG</span></div>
    <div class="charts-grid">{"".join(chart_blocks)}</div>
  </section>
  <section class="sec-card">
    <div class="panel-title"><span>下游应用场景与配套产品矩阵</span><span class="badge">{len(products)} 个行业方向</span></div>
    <div class="sc-grid">{prod_cards}</div>
  </section>
  {reason_section_html}
  <section class="sec-card" style="overflow-x:auto;">
    <div class="panel-title">
      <span>下游候选企业拓客台账（共 <span id="cnt">{len(ent_items)}</span> 家，首屏展示前 {min(len(ent_items), fold_limit)} 家）</span>
      <div style="display:flex;gap:8px;align-items:center;">{fold_btn}<span class="badge">支持检索与 CSV 导出</span></div>
    </div>
    <div class="filter-bar">
      <input id="kwFilter" type="text" placeholder="按企业名称、下游产品、主营产品、地区或关联理由实时筛选...">
      <select id="verFilter">
        <option value="">全部验厂状态</option>
        <option value="已验厂">仅看已验厂</option>
        <option value="有理由">仅看含应用关联理由</option>
      </select>
    </div>
    <table>
      <thead><tr><th>#</th><th>企业名称与产业链关联逻辑</th><th>命中下游产品</th><th>主营产品</th><th>地区 / 资本与成立时间</th><th>工厂属性</th><th>验厂状态</th></tr></thead>
      <tbody id="entBody">{rows_html}</tbody>
    </table>
  </section>
  {adv_section_html}
</main>
<script>
const ENT_DATA = {ent_json};
const FOLD_LIMIT = {fold_limit};
(function(){{
  const inp=document.getElementById('kwFilter'), sel=document.getElementById('verFilter'),
        tbody=document.getElementById('entBody'), cnt=document.getElementById('cnt'),
        foldBtn=document.getElementById('btnFold');
  let cur=ENT_DATA.slice(), expanded=false;
  function esc(s){{return String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));}}
  function draw(){{
    const q=(inp.value||'').trim().toLowerCase();
    const v=sel?sel.value:'';
    cur=ENT_DATA.filter(x=>{{
      const okQ=!q||(x.name+' '+x.products+' '+x.downstream_prod+' '+x.region+' '+x.reason).toLowerCase().includes(q);
      const okV=!v||(v==='已验厂'?x.verified==='已验厂':(x.reason&&x.reason!=='-'));
      return okQ && okV;
    }});
    cnt.textContent=cur.length;
    const showAll = expanded || !!q || !!v;
    const slice = showAll ? cur : cur.slice(0, FOLD_LIMIT);
    tbody.innerHTML=slice.map(x=>{{
      const vc = x.verified==='已验厂'?'pill-ok':'pill-muted';
      const fc = x.factory.indexOf('工厂')>=0?'badge':'pill-muted';
      const rs = (x.reason && x.reason!=='-') ? `<div style="font-size:11px;color:var(--muted);margin-top:2px;">应用逻辑：${{esc(x.reason.slice(0,95))}}</div>` : '';
      return `<tr><td>${{x.index}}</td><td><strong>${{esc(x.name)}}</strong>${{rs}}</td><td><span class="badge">${{esc(x.downstream_prod)}}</span></td><td>${{esc(x.products.slice(0,76))}}</td><td>${{esc(x.region)}}<div style="font-size:11px;color:var(--muted);">${{esc(x.capital)}} · ${{esc(x.found)}}</div></td><td><span class="${{fc}}">${{esc(x.factory)}}</span></td><td><span class="${{vc}}">${{esc(x.verified)}}</span></td></tr>`;
    }}).join('') || "<tr><td colspan='7'>无匹配记录</td></tr>";
  }}
  inp.addEventListener('input',draw);
  if(sel) sel.addEventListener('change',draw);
  if(foldBtn){{
    foldBtn.onclick=()=>{{
      expanded=!expanded;
      foldBtn.textContent=expanded?`收起至前 ${{FOLD_LIMIT}} 家`:`展开全部 ${{ENT_DATA.length}} 家`;
      draw();
    }};
  }}
  document.getElementById('btnCsv').onclick=()=>{{
    const head=['序号','企业名称','命中下游产品','主营产品','地区','注册资本','成立时间','工厂属性','验厂状态','跟进优先级','关联理由'];
    const lines=[head.join(',')].concat(cur.map(x=>[x.index,x.name,x.downstream_prod,x.products,x.region,x.capital,x.found,x.factory,x.verified,x.priority,x.reason].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',')));
    const a=document.createElement('a'); a.href=URL.createObjectURL(new Blob(['\\uFEFF'+lines.join('\\n')],{{type:'text/csv;charset=utf-8;'}})); a.download='产业链下游拓客清单.csv'; a.click();
  }};
}})();
</script>
<script>{vendor_js}</script>
<script>
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function') return;
  document.querySelectorAll('.chart-frame').forEach(function(f){{
    var el=f.querySelector('.chart-canvas'); if(!el) return;
    try{{ var opt=handaasChartOption(JSON.parse(el.getAttribute('data-spec')||'{{}}')); if(!opt) return;
      var ch=echarts.init(el,null,{{renderer:'svg'}}); ch.setOption(opt); f.setAttribute('data-chart-state','ready');
    }}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)
