# supply-skill：业务场景示例交付物

本目录与 [README.md](../README.md)、[PRODUCT_README.md](../PRODUCT_README.md) 中的业务场景一一对应，提供可直接打开查阅的最新完整交付物组合。

| 场景标题 | 模式 | 示例对象 | 快速查看交付物 |
| --- | --- | --- | --- |
| [“芯片封装材料” 供应链潜客推荐报告](supply_chip_materials/README.md) | `standard` | 芯片封装材料 | [HTML](supply_chip_materials/产业链下游拓客雷达看板_芯片封装材料.html) · [Word](supply_chip_materials/产业链下游拓客分析专报_芯片封装材料.docx) · [Excel](supply_chip_materials/产业链下游拓客台账_芯片封装材料.xlsx) · [JSON](supply_chip_materials/data.json) |
| [“碳化硅 vs 氮化镓” 多材料下游应用生态横向对比报告](supply_compare_materials/README.md) | `compare` | 碳化硅 vs 氮化镓 | [HTML](supply_compare_materials/多材料下游生态对比看板_碳化硅_氮化镓.html) · [Word](supply_compare_materials/多材料下游应用生态对比专报_碳化硅_氮化镓.docx) · [JSON](supply_compare_materials/data.json) |
| [“碳化硅” 外贸下游买家与验厂分层分析报告](supply_sic_export_buyers/README.md) | `export_buyers` | 碳化硅 | [HTML](supply_sic_export_buyers/外贸下游买家与验厂分层看板_碳化硅.html) · [Word](supply_sic_export_buyers/外贸下游买家与验厂分层专报_碳化硅.docx) · [JSON](supply_sic_export_buyers/data.json) |

## 说明与归档

- 场景元数据清单：[scenarios.json](scenarios.json)
- 以上示例均由实测数据按当前规范离线复编而成；各项指标口径、样本边界及局限详见各场景子目录 `README.md` 与报告文末「口径与边界」。
- 早期历史验收批次（2026-10-27）原始记录保留在本地 `test-records/live-replaced-20261027/`（仅本地审计留档，不随远端仓库发布）。
- 若场景包含 HTML 交互看板/报告，支持在浏览器中直接打开、离线交互筛选以及通过打印功能导出 PDF。
