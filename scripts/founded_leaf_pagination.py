"""Continue same-day downstream queries after founding-date refinement."""
from pathlib import Path

from common import _pagination_total, billing_unconfirmed
from page_checkpoint import CheckpointUnavailable, checkpoint_source, open_page_checkpoint


def enterprise_key(row):
    if not isinstance(row, dict):
        return None
    value = row.get("enterpriseId")
    if type(value) not in (str, int):
        return None
    key = str(value).strip()
    return key if key and key != "-" and key != "0" else None


def _tail_allocations(parts, remaining):
    """Allocate one page per eligible leaf in each round before consuming a second."""
    limits = [part["remaining_pages"] for part in parts]
    counts = [0] * len(parts)
    while remaining:
        eligible = [i for i, (count, limit) in enumerate(zip(counts, limits)) if count < limit]
        if not eligible:
            break
        for i in eligible[:remaining]:
            counts[i] += 1
        remaining -= min(remaining, len(eligible))
    return counts


def extend_founded_leaves(
    result, heads, call, tool, arguments, *, get_rows, get_total, is_error, in_scope, same_day, display_limit,
):
    paging = result["_pagination"]
    paging.update(leaf_pages_enabled=True, leaf_pages_fetched=0, leaf_pages_succeeded=0,
                  leaf_pages_requested=0, leaf_pages_reused=0)
    if paging["stop_reason"] in {"billing_unconfirmed", "observation_day_changed", "checkpoint_interrupted", "error"}:
        return
    size = arguments["pageSize"]
    leaves = [
        part for part in paging["partitions"]
        if not part.get("split_status") and part["stop_reason"] == "max_pages"
        and part["total_is_reliable"] and part["rows_in_scope"] == size and part["remaining_pages"]
    ]
    allocations = _tail_allocations(leaves, paging["call_budget"] - paging["pages_fetched"])
    root = Path(__file__).absolute().parents[1]
    for index, (part, pages) in enumerate(zip(leaves, allocations)):
        if not pages:
            continue
        scope = part["filters"]
        args = {**arguments, **scope}
        seen = {enterprise_key(row) for row in heads[part["label"]]}
        try:
            # Do not open a new observation's checkpoint for an earlier head.
            reason = "observation_day_changed"
            if same_day():
                with open_page_checkpoint(root, source=checkpoint_source(root, tool), tool=tool,
                                          arguments=args, page_size=size) as checkpoint:
                    reason = _extend_leaf(
                        result, part, seen, pages, checkpoint, call, tool, args,
                        get_rows, get_total, is_error, in_scope, same_day, display_limit,
                    )
        except CheckpointUnavailable:
            reason = "checkpoint_interrupted"
        if reason:
            paging["stop_reason"] = reason
            part.update(stop_reason=reason, source_exhausted=False, total_is_reliable=False,
                        upstream_total=None, total_pages=None, remaining_rows=None, unfetched_rows=None, remaining_pages=None)
            if reason == "billing_unconfirmed":
                result["billing_status"] = paging["billing_status"] = part["billing_status"] = "unconfirmed"
            paging["unfinished_leaf_partitions"] = [
                part["label"], *(leaf["label"] for leaf, budget in zip(leaves[index + 1:], allocations[index + 1:]) if budget),
            ]
            return


def _extend_leaf(
    result, part, seen, limit, checkpoint, call, tool, arguments,
    get_rows, get_total, is_error, in_scope, same_day, display_limit,
):
    paging = result["_pagination"]
    total = part["upstream_total"]
    size = part["page_size"]
    part["leaf_pages_fetched"] = 0
    for page in range(2, limit + 2):
        if not same_day():
            return "observation_day_changed"
        part["failed_page"] = page
        payload = checkpoint.load(page) if checkpoint is not None else None
        if payload is None and checkpoint is not None:
            if checkpoint.billing_page is not None:
                return "billing_unconfirmed"
            if checkpoint.interrupted_page is not None:
                return "checkpoint_interrupted"
            if not same_day():
                return "observation_day_changed"
            checkpoint.begin(page)
        reused = payload is not None
        writing = checkpoint is not None and not reused
        for stats in (paging, part):
            stats["pages_fetched"] += 1
            stats["leaf_pages_fetched"] += 1
        part["attempted_pages"].append(page)
        if reused:
            paging["leaf_pages_reused"] += 1
            part["checkpoint_pages"].append(page)
        else:
            paging["leaf_pages_requested"] += 1
            if "pages_requested" in part:
                part["pages_requested"] += 1
            try:
                payload = call(tool, {**arguments, "pageIndex": page})
            except Exception:
                # Keep the pending request marker to avoid an ambiguous replay.
                return "error"
        if billing_unconfirmed(payload):
            if writing:
                checkpoint.mark_billing(page)
            return "billing_unconfirmed"
        if not same_day():
            if writing:
                checkpoint.finish(page)
            return "observation_day_changed"
        if is_error(payload):
            if writing:
                checkpoint.finish(page)
            return "error"

        rows = get_rows(payload)
        meta = payload.get("meta") if isinstance(payload, dict) else None
        current_total = _pagination_total(get_total(payload))
        part["latest_total"] = current_total
        for stats in (paging, part):
            stats["rows_fetched"] += len(rows)
        if len(rows) < size:
            part["short_pages"].append(page)
        outside = sum(not in_scope(row, part["filters"]) for row in rows)
        keys = {enterprise_key(row) for row in rows}
        if isinstance(meta, dict) and meta.get("truncated"):
            reason = "truncated_page"
        elif (isinstance(meta, dict) and meta.get("totalCapped")) or (
            current_total is not None and current_total >= display_limit
        ):
            reason = "capped_total"
        elif current_total is None:
            part["missing_total_pages"].append(page)
            reason = "missing_total"
        elif current_total != total:
            reason = "total_changed"
        elif len(rows) != min(size, total - (page - 1) * size):
            reason = "count_mismatch"
        elif outside:
            part["rows_out_of_scope"] += outside
            paging["rows_out_of_scope"] += outside
            reason = "partition_scope_mismatch"
        elif len(keys) != len(rows) or not keys.difference(seen):
            reason = "duplicate_records"
        else:
            reason = None
        if reason:
            if checkpoint is not None:
                checkpoint.invalidate()
            return reason
        if writing:
            checkpoint.save(page, payload, total=current_total)
        # A tied sort can repeat part of the previous page. Retain new IDs only,
        # stop this leaf and leave the remaining independent leaf budgets intact.
        overlap = len(keys & seen)
        if overlap:
            rows = [row for row in rows if enterprise_key(row) not in seen]
            paging["leaf_overlap_rows"] = paging.get("leaf_overlap_rows", 0) + overlap
            part["duplicate_rows"] += overlap
        seen.update(keys)
        result["resultList"].extend(rows)
        paging["leaf_pages_succeeded"] += 1
        part["sampled_pages"].append(page)
        part["rows_in_scope"] += len(rows)
        part["rows_unique"] += len(rows)
        for stats in (paging, part):
            stats["pages_succeeded"] += 1
            for field in ("rows_accepted", "rows_scanned", "sample_count"):
                stats[field] += len(rows)
        part["remaining_rows"] = part["unfetched_rows"] = total - len(seen)
        part["remaining_pages"] = part["total_pages"] - page
        part["failed_page"] = None
        if overlap:
            part.update(stop_reason="partial_overlap", source_exhausted=False, total_is_reliable=False,
                        upstream_total=None, total_pages=None, remaining_rows=None,
                        unfetched_rows=None, remaining_pages=None)
            return None
        if not part["remaining_pages"]:
            part.update(source_exhausted=True, stop_reason="total_exhausted")
    return None
