---
name: supply-skill
description: >-
  基于公开产业链上下游知识图谱与企业主营产品数据的下游产品映射与候选客群挖掘工具，支持依据核心原料、零部件或器件关键词映射下游应用场景，筛选具备制造产能或验厂标识的候选企业，并支持高新、外贸、地区与注册资本组合条件筛选。
  输出交互式 HTML 拓客看板（支持 A4 打印与 PDF 导出）、多工作表 Excel 跟进台账、Markdown 摘要速报与结构化 data.json。
  触发词：产业链下游、下游客户、下游产品映射、供应链拓客、原材料找客户、零部件找买家、产业带筛选。
---

# 产业链下游产品与候选客群挖掘（supply-skill）

基于产业链上下游图谱与公开企业主营产品记录，依据上游原料、器件或工艺关键词映射下游应用场景与配套产品，生成可筛选、可分配跟进的候选制造企业名录。

## 1. 适用业务场景

- **原料/零部件找下游买家**：输入核心原材料或零部件关键词（如碳纤维、工业传感器、伺服电机），自动映射对应下游行业与终端应用场景，输出关联候选企业清单。
- **制造产能与产业带筛选**：区分具备自有制造产能的工厂型与已验厂企业，统计城市集中度（CR3），辅助销售团队按核心产业带划片跟进。
- **多条件高级组合筛选**：叠加地区、主营产品、高新技术企业、外贸属性、注册资本区间等条件，输出独立口径的企业候选池。

## 2. 支持的查询模式与命令参数示例

```bash
# 1. 按原料/器件关键词映射下游行业与候选企业并一键生成交付物
python3 <SKILL_DIR>/scripts/collect_data.py \
  --keywords "伺服电机" \
  --address "广东省" \
  --max-pages 2 \
  --output-dir <输出目录> \
  --build

# 2. 叠加主营产品、高新、外贸与注册资本条件（同步导出 PDF）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --keywords "改性塑料" \
  --main-products "注塑件" \
  --advanced-address "江苏省" \
  --is-high-tech 1 \
  --reg-capital-min 1000 \
  --max-pages 2 \
  --output-dir <输出目录> \
  --build --pdf

# 离线样例验证（不消耗接口额度）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --keywords "工业传感器" \
  --dry-run \
  --output-dir <输出目录> \
  --build
```

已有 `data.json` 时可单独编译与复检：

```bash
python3 <SKILL_DIR>/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录> [--pdf]
python3 <SKILL_DIR>/scripts/verify_gate.py --dir <输出目录>
```

## 3. 交付物清单及用途

| 文件名 | 用途 |
| --- | --- |
| `产业链下游拓客雷达看板_<主体>.html` | 离线交互式 HTML 看板，展示下游行业与城市分布图表、应用场景矩阵与可筛选候选企业台账（支持 CSV 导出与 A4 打印） |
| `产业链下游拓客台账_<主体>.xlsx` | 4 工作表 Excel 台账（含 `总览与口径`、`下游候选企业CRM`、`下游行业与产品映射`、`城市分布与术语注释`） |
| `产业链拓客速报_<主体>.md` | 适合销售团队同步的 Markdown 摘要速报 |
| `data.json` | 清洗后的结构化产业链数据与 `quality_report` |
| `产业链下游拓客雷达看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |

## 4. 数据口径与边界

- **关联文案边界**：候选企业的「关联理由/推荐理由」来源于产业链知识图谱的公开匹配说明，反映行业与产品关联可能性，不构成已确认采购意向、订单或合格供应商资格证明。
- **独立检索口径**：关键词下游候选池与多条件高级筛选池在报告中分层呈现、不作混同；部分注册资本未声明币种或单位时按公开记录原值标注。
- **空值约定**：`-` 表示未披露，`0` 表示确认为零。

## 5. 运行依赖与配置说明

- **运行环境**：Python 3.10+、Node.js（预渲染离线 SVG 图表）；导出 PDF 需 Chromium 或 Playwright。执行 `pip install -r supply-skill/requirements.txt` 安装依赖。
- **服务配置**：远程模式配置专属环境变量 `SUPPLY_MCP_URL` 与 `SUPPLY_MCP_TOKEN`；未配置时自动连接本地 `handaas-mcp-server/supply-mcp-server/server/mcp_server.py`。
- **凭证安全**：令牌仅通过受控环境变量或客户端密钥设置注入，切勿提交到 Git 仓库、写入 URL 或打印到日志中。

详见 [交付物规范](references/deliverable-spec.md) 与 [接口参考](references/mcp-tools-reference.md)。
