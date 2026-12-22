# 产业链下游产品与候选客群挖掘（supply-skill）

基于公开产业链上下游图谱、企业主营产品与第三方验厂数据的下游拓客与材料生态对比工具，支持三大业务场景：
1. **标准单材料下游拓客**（`standard` / `--keywords`）：多页去重采集下游候选制造企业，输出验厂/工厂属性、省市集群、资本年限梯队、工艺关联逻辑与 5 表 CRM 跟进台账。
2. **外贸下游买家与验厂分层挖掘**（`--mode export_buyers`）：聚焦外贸下游买家池，对照常规总池计算外贸渗透率并按验厂、产能、资本、年限与关联逻辑分级排序。
3. **多材料下游应用生态横向对比**（`--compare`）：对比 2–5 种材料的下游行业/产品树、企业池规模、外贸渗透、验厂密度、省域重合与跨材料重合买家。

按场景模式矩阵精准输出 **离线交互式 HTML 看板（三模式全覆盖）**、**机构级可编辑 Word 专报（三模式全覆盖，内嵌 2x 高清图表与彩色数据洞察）**、**5 工作表 Excel 跟进台账（`standard` 模式专属）**与结构化 **`data.json`**。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 supply-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/supply-skill
   国内环境：https://gitee.com/handaas/supply-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 SUPPLY_MCP_URL（默认地址 https://mcp.handaas.com/supply/supply_bigdata，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 SUPPLY_MCP_TOKEN 仅作为本 Skill 专属环境变量 SUPPLY_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 离线交互 HTML 看板、Word 专报（.docx）、Excel 台账（.xlsx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

SUPPLY_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 supply-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r supply-skill/requirements.txt
python3 supply-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export SUPPLY_MCP_URL="https://mcp.handaas.com/supply/supply_bigdata"
export SUPPLY_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `supply-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `SUPPLY_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `SUPPLY_MCP_URL` 与 `SUPPLY_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

```bash
python3 supply-skill/scripts/validate_config.py --allow-placeholders

# 标准拓客离线演练
python3 supply-skill/scripts/collect_data.py --keywords "工业传感器" --dry-run --output-dir supply-skill/output/dry_demo --build

# 外贸买家离线演练
python3 supply-skill/scripts/collect_data.py --mode export_buyers --keywords "碳化硅" --dry-run --output-dir supply-skill/output/dry_export --build

# 多材料对比离线演练
python3 supply-skill/scripts/collect_data.py --compare "碳化硅,氮化镓" --dry-run --output-dir supply-skill/output/dry_compare --build
```

### 2. 真实产业链挖掘与对比

```bash
# 场景 A：单材料多页下游挖掘（HTML看板 + Word专报 + Excel台账 + data.json）
python3 supply-skill/scripts/collect_data.py \
  --keywords "芯片封装材料" \
  --max-pages 6 \
  --output-dir supply-skill/output/supply_chip_materials \
  --build

# 场景 B：外贸下游买家与验厂分层挖掘（HTML看板 + Word专报 + data.json）
python3 supply-skill/scripts/collect_data.py \
  --mode export_buyers \
  --keywords "碳化硅" \
  --output-dir supply-skill/output/supply_sic_export_buyers \
  --build

# 场景 C：多材料下游应用生态横向对比（HTML看板 + Word专报 + data.json）
python3 supply-skill/scripts/collect_data.py \
  --compare "碳化硅,氮化镓" \
  --max-pages 6 \
  --output-dir supply-skill/output/supply_compare_materials \
  --build

# 单独重编译与质检检查
python3 supply-skill/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录>
python3 supply-skill/scripts/verify_gate.py <输出目录>
```

标准拓客支持 `--advanced-address "广东省,深圳市;江苏省,南京市"`，逗号连接地区层级，分号区分多个地区。单独排除部分省级地区可写 `--advanced-address "!北京;!天津"`，按其余已列省级地区查询，未匹配到地区的记录可能不在内。地市或区县排除、正负混选时，请改用正向地区清单。筛选受阻时，报告保留已取得的下游数据。清单未提供匹配总量时，报告仅列实际返回的样本条数。

标准关键词场景支持按省采样下游企业。以下命令为三个省合计分配六页，每省至少分配一页。

```bash
python3 scripts/collect_data.py --keywords 芯片封装材料 \
  --sample-provinces 广东省,江苏省,浙江省 --page-size 50 --max-pages 6 \
  --output-dir output/province-sample --build
```

请指定至少两个不重复的省级地区。采样可沿用主营产品、外贸、验厂和注册资本等条件，固定地区和独立高级筛选需另行查询。结果核对各省返回的地区，跨省重复企业按主体合并。各省披露量分别保留，触及千级展示上限时报告按样本展示。产品目录仍按关键词查询，验厂比例以合并后的企业样本为口径。静态样例可通过不带 `--sample-provinces` 的 `--dry-run` 查看。

下游企业查询显示 1,000 条时，采集命令按受影响的范围提示一次，并在 `data_source.pagination` 的对应查询或分组记录 `display_limit`、`visible_total` 和 `limit_reached`。后续页仍可能返回不同企业。报告列出显示上限和去重后的企业样本，实际总量与全量覆盖率留空。重复企业只计一次，各地区和日期分组的显示数不相加。

分省仍遇到展示上限时，可以加 `--sample-founded-periods` 按成立日期进一步分组。至少填写两个互不重叠的区间，区间包含起止日。省份与区间的每种组合至少分配一页，所有组合共用 `--max-pages`。例如三省与两个日期区间共六组，至少需要六页。

```bash
python3 scripts/collect_data.py --keywords 芯片封装材料 \
  --sample-provinces 广东省,江苏省,浙江省 \
  --sample-founded-periods 2000-01-01:2019-12-31,2020-01-01:2025-12-31 \
  --page-size 50 --max-pages 12 --output-dir output/founded-period-sample
```

每组核对返回的省份和成立日期。超出指定范围或缺少校验字段的记录另计，合格企业跨组合并。报告分别列出各组返回量、展示上限和分页变动，验厂等指标按合并后的企业样本计算。

添加 `--sample-founded-split-depth 2` 可先采各组首屏，再将触及展示上限且首屏校验通过的日期区间对半细分，最多向下两层。可配置一至四层。每次细分至少为两个子区间各预留一页，仍共用原来的 `--max-pages`。报告保留父组和子组的采样结果，按企业标识合并重复主体。

上述参数也可用于 `--compare 碳化硅,氮化镓`。每种材料使用相同的省份与日期区间，各自使用 `--max-pages`。对比中的企业属性按各材料的样本统计。

添加 `--sample-founded-leaf-pages` 后，首屏探查与细分结束后会在当前预算内为符合校验条件的末层区间补采后续页。每个区间从第二页继续，优先给更多区间分配补采页，再安排同一区间的额外页。合并后的样本按来源企业标识去重。报告继续分别披露各组范围与数量。开启断点的运行可用同一批次在同一采集日复用已校验的页面，跨日须重新确认各组首屏。

同一区间续页与前页部分重叠时，只保留通过校验的新增企业，停止该区间翻页。其他区间继续使用已分配的预算。整页重复、日期越界、总量跳变或计费待确认时停止后续补采。

## 模式专属交付物清单

**HTML 阅读顺序**　下游应用先列检索返回量与去重企业样本。达到展示上限时，在摘要中写明可见条数和未确认的总量。材料比较分开报告行业重合与买家重合。出口买家按地区、工厂类型和验厂记录展开。

| 模式 | HTML 看板（含离线 SVG + A4 打印） | Word 专报（`.docx`） | Excel 跟进台账（`.xlsx`） | 结构化数据 |
| --- | --- | --- | --- | --- |
| `standard`（标准拓客） | `产业链下游拓客雷达看板_<主体>.html` | `产业链下游拓客分析专报_<主体>.docx` | `产业链下游拓客台账_<主体>.xlsx` | `data.json` |
| `compare`（多材料对比） | `多材料下游生态对比看板_<主体>.html` | `多材料下游应用生态对比专报_<主体>.docx` | 不输出 | `data.json` |
| `export_buyers`（外贸买家） | `外贸下游买家与验厂分层看板_<主体>.html` | `外贸下游买家与验厂分层专报_<主体>.docx` | 不输出 | `data.json` |

> 注：默认不再产出独立 `.pdf` 与 `.md` 速报，且仅 `standard` 模式保留 5 工作表 Excel 跟进台账；交互式 HTML 看板原生支持 `@media print` A4 打印与实时筛选 CSV 导出。Word 专报严格执行精装标准（独立 A4 场景封面与插图、全包 `微软雅黑` + `zh-CN`、「数据洞察」、2x 高清图谱、文末两个附录）；每次编译自动通过 `verify_gate.py` 交付校验项与 **`node --check` HTML 内联 JS 语法校验**。

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| “芯片封装材料” 供应链潜客推荐报告 | `standard` | [HTML](examples/supply_chip_materials/产业链下游拓客雷达看板_芯片封装材料.html) · [Word](examples/supply_chip_materials/产业链下游拓客分析专报_芯片封装材料.docx) · [Excel](examples/supply_chip_materials/产业链下游拓客台账_芯片封装材料.xlsx) · [JSON](examples/supply_chip_materials/data.json) · [说明](examples/supply_chip_materials/README.md) |
| “碳化硅 vs 氮化镓” 多材料下游应用生态横向对比报告 | `compare` | [HTML](examples/supply_compare_materials/多材料下游生态对比看板_碳化硅_氮化镓.html) · [Word](examples/supply_compare_materials/多材料下游应用生态对比专报_碳化硅_氮化镓.docx) · [JSON](examples/supply_compare_materials/data.json) · [说明](examples/supply_compare_materials/README.md) |
| “碳化硅” 外贸下游买家与验厂分层分析报告 | `export_buyers` | [HTML](examples/supply_sic_export_buyers/外贸下游买家与验厂分层看板_碳化硅.html) · [Word](examples/supply_sic_export_buyers/外贸下游买家与验厂分层专报_碳化硅.docx) · [JSON](examples/supply_sic_export_buyers/data.json) · [说明](examples/supply_sic_export_buyers/README.md) |

## 目录结构与延伸阅读

```text
supply-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规范与数据口径
│   └── mcp-tools-reference.md     # MCP 工具参考 — supply-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [`supply-skill` 交付物规范与数据口径](references/deliverable-spec.md)
- [MCP 工具参考 — supply-mcp-server](references/mcp-tools-reference.md)
