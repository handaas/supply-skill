"""Collect disjoint or overlapping filter groups with a shared page budget."""
from __future__ import annotations

from collections import deque
from typing import Any, Callable

from common import billing_unconfirmed, collect_detail_pages
from page_checkpoint import CheckpointUnavailable


Partition = tuple[str, dict[str, Any]]


def collect_partitioned_pages(
    call: Callable, tool: str, arguments: dict[str, Any],
    partitions: list[Partition], *,
    max_pages: int, get_rows: Callable, get_total: Callable, is_error: Callable,
    collection_mode: str, disjoint: bool, identity: Callable,
    in_scope: Callable | None = None,
    prepare_result: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
    refine: Callable[[dict[str, Any], dict[str, Any]], list[Partition]] | None = None,
    same_day: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    if not 1 <= len(partitions) <= max_pages:
        raise ValueError("分组数量须处于分页额度内")
    rows = []
    details = []
    seen = set()
    discarded = duplicates = 0
    remaining = max_pages
    pending = None
    queued = deque(partitions)
    budget_stopped = []
    interrupted = None
    while queued:
        if same_day is not None and not same_day():
            interrupted = "observation_day_changed"
            break
        # Each remaining group is guaranteed one request. Give unused requests
        # from completed groups to subsequent groups. Refinement uses one page per group.
        label, scope = queued.popleft()
        budget = 1 if refine is not None else remaining // (len(queued) + 1)
        try:
            result = collect_detail_pages(
                call, tool, {**arguments, **scope},
                get_rows=get_rows, get_total=get_total, is_error=is_error, max_pages=budget,
            )
        except CheckpointUnavailable:
            if same_day is None:
                raise
            interrupted = "checkpoint_interrupted"
            queued.appendleft((label, scope))
            break
        if same_day is not None and not same_day() and result["_pagination"]["stop_reason"] != "billing_unconfirmed":
            result["resultList"] = []
            result["_pagination"].update(stop_reason="observation_day_changed", rows_scanned=0,
                                         rows_accepted=0, pages_succeeded=0, source_exhausted=False)
        if prepare_result is not None:
            prepare_result(result, scope)
        info = result["_pagination"]
        remaining -= info["pages_fetched"]
        rejected = repeated = 0
        for row in result["resultList"]:
            if in_scope is not None and not in_scope(row, scope):
                rejected += 1
                continue
            key = identity(row)
            if key is not None:
                if key in seen:
                    repeated += 1
                    continue
                seen.add(key)
            rows.append(row)
        discarded += rejected
        duplicates += repeated
        detail = {"label": label, "rows_out_of_scope": rejected, **info}
        detail["duplicate_rows"] = info.get("duplicate_rows", 0) + repeated
        if in_scope is not None:
            detail["rows_in_scope"] = info["rows_scanned"] - rejected
            if rejected:
                detail.update(
                    source_exhausted=False, upstream_total=None, total_is_reliable=False, remaining_rows=None,
                    unfetched_rows=None, remaining_pages=None, total_pages=None,
                )
                if detail["stop_reason"] == "total_exhausted":
                    detail["stop_reason"] = "partition_scope_mismatch"
        details.append(detail)
        if refine is not None:
            children = refine(detail, scope)
            if children:
                # Keep siblings together and retain room for all earlier groups.
                if len(children) <= remaining - len(queued):
                    queued.extend(children)
                    detail["split_status"] = "split"
                else:
                    detail["split_status"] = "budget"
                    budget_stopped.append(label)
        if info["stop_reason"] == "billing_unconfirmed":
            pending = billing_unconfirmed({"code": "BILLING_UNKNOWN"})
            break
        if same_day is not None and info["stop_reason"] in {"observation_day_changed", "checkpoint_interrupted", "error"}:
            interrupted = info["stop_reason"]
            break

    def sum_field(name: str) -> int:
        return sum(part[name] for part in details)

    reasons = {part["stop_reason"] for part in details}
    scopes_credible = (
        disjoint and not discarded and not duplicates
        and not {"billing_unconfirmed", "error", "total_changed", "count_mismatch"} & reasons
        and all(part["upstream_total"] is not None for part in details)
    )
    total = sum_field("upstream_total") if scopes_credible else None
    exhausted = scopes_credible and all(part["source_exhausted"] for part in details)
    if pending:
        stop = "billing_unconfirmed"
    elif interrupted:
        stop = interrupted
    elif discarded or (disjoint and duplicates):
        stop = "partition_scope_mismatch"
    elif exhausted:
        stop = "total_exhausted"
    elif "error" in reasons:
        stop = "partition_error"
    elif "total_changed" in reasons or "count_mismatch" in reasons:
        stop = "partition_count_inconsistent"
    elif any(part["upstream_total"] is None for part in details):
        stop = "partition_total_missing"
    else:
        stop = "stratified_budget" if disjoint else "overlapping_partitions"
    result = {
        "resultList": rows,
        "_pagination": {
            "collection_mode": collection_mode,
            "page_size": arguments["pageSize"],
            "max_pages": max_pages, "call_budget": max_pages,
            "upstream_total": total,
            "total_pages": sum_field("total_pages") if total is not None else None,
            "pages_fetched": sum_field("pages_fetched"),
            "pages_succeeded": sum_field("pages_succeeded"),
            "rows_fetched": sum_field("rows_fetched"),
            "rows_accepted": len(rows), "rows_scanned": len(rows), "sample_count": len(rows),
            "remaining_rows": max(0, total - len(rows)) if total is not None else None,
            "source_exhausted": exhausted, "stop_reason": stop,
            "rows_out_of_scope": discarded, "duplicate_rows": duplicates,
            "partitions": details,
        },
    }
    if total is not None:
        result["total"] = total
    if pending:
        result["billing_status"] = pending["billing_status"]
        result["_pagination"]["billing_status"] = pending["billing_status"]
        result["_pagination"]["unattempted_partitions"] = [label for label, _ in queued]
        if not rows:
            result.update(pending)
    elif interrupted:
        result["_pagination"]["unattempted_partitions"] = [label for label, _ in queued]
    elif not rows and not result["_pagination"]["pages_succeeded"]:
        result["_error"] = "分组查询失败"
    if refine is not None:
        result["_pagination"]["budget_stopped_partitions"] = budget_stopped
    return result
