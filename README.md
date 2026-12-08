# 产业链下游产品与候选客群挖掘（supply-skill）

基于公开产业链上下游图谱与企业主营产品数据的下游拓客工具，支持按原料/器件关键词映射下游应用场景与候选制造企业，输出交互式 HTML 看板、4 工作表 Excel 跟进台账、Markdown 摘要速报与结构化 `data.json`。

## 一句话安装

```bash
pip install -r supply-skill/requirements.txt
# （可选）配置远程服务专属环境变量；未配置时自动连接本地 handaas-mcp-server
export SUPPLY_MCP_URL="https://mcp.handaas.com/supply/supply_bigdata"
export SUPPLY_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `SUPPLY_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

`--dry-run` 仅使用内置示例数据验证脚本与输出流程，不调用真实数据接口：

```bash
python3 supply-skill/scripts/validate_config.py --allow-placeholders
python3 supply-skill/scripts/collect_data.py \
  --keywords "工业传感器" \
  --dry-run \
  --output-dir supply-skill/output/dry_demo \
  --build
```

### 2. 真实产业链下游挖掘（含可选 PDF）

```bash
python3 supply-skill/scripts/collect_data.py \
  --keywords "伺服电机" \
  --address "广东省" \
  --max-pages 2 \
  --output-dir supply-skill/output/case1 \
  --build --pdf

# 基于已有 data.json 重编译与质量复检
python3 supply-skill/scripts/build_deliverables.py \
  --input supply-skill/output/case1/data.json \
  --output-dir supply-skill/output/case1 \
  --pdf

python3 supply-skill/scripts/verify_gate.py --dir supply-skill/output/case1
```

## 交付物清单

| 文件 | 用途 |
| --- | --- |
| `产业链下游拓客雷达看板_<主体>.html` | 离线交互式下游拓客看板（内嵌 SVG 图表，支持筛选、CSV 导出与 A4 打印） |
| `产业链下游拓客台账_<主体>.xlsx` | 4 工作表 Excel 跟进台账（总览与口径、下游候选企业 CRM、下游行业产品映射、城市分布与术语） |
| `产业链拓客速报_<主体>.md` | 精简 Markdown 摘要速报 |
| `data.json` | 清洗后的结构化产业链数据与 `quality_report` |
| `产业链下游拓客雷达看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |
