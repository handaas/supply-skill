#!/usr/bin/env python3
"""V2 Step 1 — Collect, clean & model domain data into clean data.json.

Unified V2 CLI entrypoint for `supply-skill` (works from any host workspace CWD).
Supports 3 closed-loop analytical scenarios:
  1. Standard single-material downstream mining (`--keywords "芯片封装材料"`)
  2. Foreign-trade downstream buyer & factory stratification (`--mode export_buyers --keywords "碳化硅"`)
  3. Multi-material downstream ecosystem comparison (`--compare "碳化硅,氮化镓"`)

Optionally invokes `build_deliverables.py` when `--build` is passed (plus `--pdf`).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
from typing import Any, Dict, List


def _parse_compare_materials(raw: str) -> List[str]:
    return [m.strip() for m in re.split(r"[,，、;；]+", str(raw or "").strip()) if m.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V3 Step 1: Collect, clean & model supply-chain data into data.json.",
        add_help=True,
    )
    parser.add_argument("--mode", choices=["standard", "export_buyers", "compare"], default="standard", help="分析场景模式（standard / export_buyers / compare）")
    parser.add_argument("--keywords", help="核心材料/零部件产品关键词（standard / export_buyers 模式）")
    parser.add_argument("--compare", help="多材料横向对比列表，英文逗号分隔，如：碳化硅,氮化镓（自动启用 compare 模式）")
    parser.add_argument("--address", default=None, help="地区过滤，如 广东省 或 广东省,深圳市")
    parser.add_argument("--sample-provinces", help="下游企业分省采样，如 广东省,江苏省,浙江省")
    parser.add_argument("--sample-founded-periods", help="配合分省采样，指定不重叠的成立日期区间（起日:止日，逗号分隔）")
    parser.add_argument("--sample-founded-split-depth", type=int, choices=range(1, 5), help="首屏触及上限时的成立日期细分层数")
    parser.add_argument("--sample-founded-leaf-pages", action="store_true", help="在同一采集日和分页额度内补采末层区间后续页")
    parser.add_argument("--page-size", type=int, default=None, help="下游企业分页大小（上限 50）")
    parser.add_argument("--max-pages", type=int, default=6, help="最大翻页数（默认 6）")
    parser.add_argument("--dry-run", action="store_true", help="离线样例模式，不调用真实数据接口")
    parser.add_argument("--output", help="Output data.json path")
    parser.add_argument("--output-dir", help="Output directory (writes data.json inside)")
    parser.add_argument("--build", action="store_true", help="Compile confirmed V3 deliverables immediately after collection")
    parser.add_argument("--pdf", action="store_true", help="Compatibility flag. V3 deliverables exclude standalone PDF.")
    args, passthrough = parser.parse_known_args()

    script_dir = pathlib.Path(__file__).resolve().parent
    sys.path.insert(0, str(script_dir))

    out_path = None
    if args.output:
        out_path = pathlib.Path(args.output).expanduser().resolve()
    elif args.output_dir:
        out_path = pathlib.Path(args.output_dir).expanduser().resolve() / "data.json"

    # Determine active mode
    effective_mode = args.mode
    if args.compare:
        effective_mode = "compare"
    sample_options = (
        ("--sample-provinces", args.sample_provinces),
        ("--sample-founded-periods", args.sample_founded_periods),
        ("--sample-founded-split-depth", args.sample_founded_split_depth),
    )
    has_sampling = any(value is not None for _, value in sample_options) or args.sample_founded_leaf_pages
    if has_sampling and (effective_mode == "export_buyers" or args.dry_run):
        parser.error("下游企业分组采样适用于实际查询的标准关键词和多材料对比场景")

    data: Dict[str, Any]
    if effective_mode == "export_buyers":
        from supply_scenarios import build_dry_run_export_buyers, collect_export_buyers_live
        kw = (args.keywords or "").strip()
        if not kw:
            sys.stderr.write("错误：--mode export_buyers 必须提供 --keywords（如 --keywords 碳化硅）\n")
            sys.exit(2)
        if args.dry_run:
            data = build_dry_run_export_buyers(kw)
        else:
            ps = args.page_size if args.page_size is not None else 20
            data = collect_export_buyers_live(kw, address=args.address, page_size=ps, max_pages=args.max_pages)
    elif effective_mode == "compare":
        from supply_scenarios import build_dry_run_compare, collect_material_compare_live
        raw_cmp = args.compare or args.keywords or ""
        mats = _parse_compare_materials(raw_cmp)
        if len(mats) < 2:
            sys.stderr.write("错误：--compare 至少需要 2 个逗号分隔的材料关键词（如 --compare 碳化硅,氮化镓）\n")
            sys.exit(2)
        if args.dry_run:
            data = build_dry_run_compare(mats)
        else:
            ps = args.page_size if args.page_size is not None else 50
            try:
                data = collect_material_compare_live(
                    mats, address=args.address, page_size=ps, max_pages=args.max_pages,
                    sampling_options={option[2:].replace("-", "_"): value for option, value in sample_options}
                    | {"sample_founded_leaf_pages": args.sample_founded_leaf_pages} if has_sampling else None,
                )
            except ValueError as exc:
                parser.error(str(exc))
    else:
        collector = script_dir / "compose_report.py"
        cmd: List[str] = [sys.executable, str(collector)]
        if args.keywords:
            cmd.extend(["--keywords", args.keywords])
        if args.address:
            cmd.extend(["--address", args.address])
        for option, value in sample_options:
            if value is not None:
                cmd.extend([option, str(value)])
        if args.sample_founded_leaf_pages:
            cmd.append("--sample-founded-leaf-pages")
        if args.page_size is not None:
            cmd.extend(["--page-size", str(args.page_size)])
        if args.max_pages is not None:
            cmd.extend(["--max-pages", str(args.max_pages)])
        if args.dry_run:
            cmd.append("--dry-run")
        cmd.extend(passthrough)
        if out_path is not None:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--output", str(out_path)])

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr or proc.stdout)
            sys.exit(proc.returncode)
        if out_path is None:
            try:
                parsed = json.loads(proc.stdout)
            except json.JSONDecodeError:
                parsed = None
            if not isinstance(parsed, dict) or not isinstance(parsed.get("data_source"), dict):
                sys.stdout.write(proc.stdout)
                return
            data = parsed
        else:
            data = json.loads(out_path.read_text(encoding="utf-8"))

    # Persist clean v2 data.json
    data["schema_version"] = "v2"
    if isinstance(data.get("data_source"), dict):
        data["data_source"].pop("semantic_review", None)
        data["data_source"].setdefault("scenario_mode", effective_mode)

    from report_evidence import enrich_report
    enrich_report(data, "supply")
    from supply_scenarios import display_limit_notices
    notices = display_limit_notices(data)
    if notices:
        data["data_source"]["display_limit_notices"] = notices
        for notice in notices:
            print(notice, file=sys.stderr)
    if out_path is None:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    subj = data.get("subject") or {}
    sys.path.insert(0, str(script_dir)) if str(script_dir) not in sys.path else None
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(data, domain_slug="supply-skill", domain_label="产业链下游与验厂寻源", is_dry_run=(bool(getattr(args, 'dry_run', False)) or '--dry-run' in passthrough), cleanup_paths=[out_path] if out_path is not None else ())
    result: Dict[str, Any] = {
        "ok": True,
        "scenario_mode": effective_mode,
        "data_json": str(out_path),
        "subject": subj.get("enterprise") or subj.get("matchKeyword") or subj.get("keywords"),
        "quality_report": (data.get("data_source") or {}).get("quality_report"),
    }
    if args.build:
        from build_deliverables import compile_deliverables
        built = compile_deliverables(data, out_path.parent, emit_pdf=args.pdf)
        result["deliverables"] = built["deliverables"]
        result["verify_gate"] = built["verify_gate"]
        if not built["ok"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
