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


def _chart_box(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    encoded = html.escape(json.dumps(spec, ensure_ascii=False, separators=(",", ":")), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">ECharts</span></div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{encoded}"></div>'
        '</div>'
    )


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
    filt_rows = list(core.get("filter_records") or [])

    chart_blocks: List[str] = []
    if regions:
        chart_blocks.append(_chart_box(
            "下游候选企业城市分布",
            "bar",
            {
                "type": "bar", "orient": "v",
                "names": [str(r.get("城市") or "-")[:10] for r in regions[:10]],
                "values": [float(str(r.get("企业数") or 0).replace(",", "")) for r in regions[:10]],
            },
        ))
    if industries:
        chart_blocks.append(_chart_box(
            "覆盖下游行业分布",
            "bar",
            {
                "type": "bar", "orient": "h",
                "names": [str(r.get("下游行业") or "-")[:14] for r in industries[:8]][::-1],
                "values": [float(str(r.get("记录数") or 1).replace(",", "")) for r in industries[:8]][::-1],
            },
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
        for r in products[:12]
    ) or '<div class="empty-tip">当前未返回下游产品目录映射。</div>'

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
        ent_items.append({
            "index": str(idx),
            "name": name,
            "products": str(raw_mp),
            "region": str(e.get("地区") or e.get("城市") or e.get("地址") or "-"),
            "factory": str(e.get("工厂型企业") or e.get("是否工厂") or "-"),
            "verified": str(e.get("是否已验厂") or e.get("已验厂") or "-"),
            "downstream_prod": str(rel.get("下游产品") or "-"),
            "reason": str(rel.get("关联理由") or "-"),
        })

    rows_html = "".join(
        f'<tr><td>{x["index"]}</td><td><strong>{_esc(x["name"])}</strong>'
        f'<div style="font-size:11px;color:var(--muted);margin-top:2px;">应用逻辑：{_esc(x["reason"][:95])}</div></td>'
        f'<td><span class="badge">{_esc(x["downstream_prod"])}</span></td>'
        f'<td>{_esc(x["products"][:80])}</td><td>{_esc(x["region"])}</td>'
        f'<td>{_esc(x["factory"])}</td><td>{_esc(x["verified"])}</td></tr>'
        for x in ent_items
    ) or "<tr><td colspan='7'>当前样本无下游企业明细</td></tr>"

    ent_json = json.dumps(ent_items, ensure_ascii=False).replace("<", "\\u003c").replace("</script", "<\\/script")
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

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
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 16px;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:22px;font-weight:800;color:var(--accent);margin:4px 0;}}
.kpi .hint{{font-size:11px;color:var(--muted);}}
.sec-card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;}}
.panel-title{{font-size:14.5px;font-weight:800;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;}}
.charts-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(440px,1fr));gap:14px;}}
.chart-card{{background:var(--bg);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.sc-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px;}}
.sc-card{{background:var(--bg);border:1px solid var(--border);border-left:4px solid var(--accent);border-radius:8px;padding:10px 12px;}}
.sc-ind{{font-size:12.5px;font-weight:800;color:var(--navy);margin-bottom:4px;}}
body.theme-dark .sc-ind{{color:#93c5fd;}}
.sc-prods{{font-size:12px;color:var(--ink);line-height:1.5;}}
.filter-bar{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input{{flex:1;min-width:220px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--ink);font-size:12px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:9px 10px;white-space:nowrap;}}
td{{padding:9px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;}}
.empty-tip{{font-size:12px;color:var(--muted);padding:8px 0;}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(kw)} · 产业链下游拓客雷达看板</h1>
    <div class="sub">下游产品类目：{len(products)} 类 | 展示候选企业：{len(enterprises)} 家 | 工厂型占比：{_esc(fq.get("工厂型企业占比", "-"))} | 高级筛选命中：{len(filt_rows)} 家</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出筛选 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 导出 PDF</button>
  </div>
</header>
<main class="wrap">
  <section class="kpi-grid">
    <div class="kpi"><div class="label">下游行业 / 产品目录</div><div class="val">{len(industries)} 类 / {len(products)} 组</div><div class="hint">基于关键词产业链映射</div></div>
    <div class="kpi"><div class="label">展示下游候选企业</div><div class="val">{len(enterprises)} 家</div><div class="hint">附产品应用关联逻辑</div></div>
    <div class="kpi"><div class="label">样本工厂型 / 已验厂</div><div class="val">{_esc(fq.get("工厂型企业占比", "-"))} / {_esc(fq.get("已验厂占比", "-"))}</div><div class="hint">样本数 {fq.get("样本数", len(enterprises))} 家</div></div>
    <div class="kpi"><div class="label">覆盖核心城市</div><div class="val">{len(regions)} 城</div><div class="hint">便于区域划片扫盘</div></div>
  </section>
  <section class="sec-card">
    <div class="panel-title"><span>下游行业与城市分布可视化</span><span class="badge">离线矢量 SVG</span></div>
    <div class="charts-grid">{"".join(chart_blocks)}</div>
  </section>
  <section class="sec-card">
    <div class="panel-title"><span>下游应用场景与配套产品矩阵</span><span class="badge">{len(products)} 个行业方向</span></div>
    <div class="sc-grid">{prod_cards}</div>
  </section>
  <section class="sec-card" style="overflow-x:auto;">
    <div class="panel-title"><span>下游候选企业拓客台账（<span id="cnt">{len(ent_items)}</span> 家）</span><span class="badge">支持检索与 CSV 导出</span></div>
    <div class="filter-bar"><input id="kwFilter" type="text" placeholder="按企业名称、下游产品、主营产品或地区实时筛选..."></div>
    <table>
      <thead><tr><th>#</th><th>企业名称与产业链关联逻辑</th><th>命中下游产品</th><th>主营产品</th><th>地区</th><th>工厂属性</th><th>验厂状态</th></tr></thead>
      <tbody id="entBody">{rows_html}</tbody>
    </table>
  </section>
</main>
<script>
const ENT_DATA = {ent_json};
(function(){{
  const inp=document.getElementById('kwFilter'), tbody=document.getElementById('entBody'), cnt=document.getElementById('cnt');
  let cur=ENT_DATA.slice();
  function esc(s){{return String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));}}
  function draw(){{
    const q=(inp.value||'').trim().toLowerCase();
    cur=ENT_DATA.filter(x=>!q||(x.name+' '+x.products+' '+x.downstream_prod+' '+x.region+' '+x.reason).toLowerCase().includes(q));
    cnt.textContent=cur.length;
    tbody.innerHTML=cur.map(x=>`<tr><td>${{x.index}}</td><td><strong>${{esc(x.name)}}</strong><div style="font-size:11px;color:var(--muted);margin-top:2px;">应用逻辑：${{esc(x.reason.slice(0,95))}}</div></td><td><span class="badge">${{esc(x.downstream_prod)}}</span></td><td>${{esc(x.products.slice(0,80))}}</td><td>${{esc(x.region)}}</td><td>${{esc(x.factory)}}</td><td>${{esc(x.verified)}}</td></tr>`).join('') || "<tr><td colspan='7'>无匹配记录</td></tr>";
  }}
  inp.addEventListener('input',draw);
  document.getElementById('btnCsv').onclick=()=>{{
    const head=['序号','企业名称','命中下游产品','主营产品','地区','工厂属性','验厂状态','关联理由'];
    const lines=[head.join(',')].concat(cur.map(x=>[x.index,x.name,x.downstream_prod,x.products,x.region,x.factory,x.verified,x.reason].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',')));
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
      var ch=echarts.init(el,null,{{renderer:'svg'}}); ch.setOption(opt); f.setAttribute('data-chart-state','interactive');
    }}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)
