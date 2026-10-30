from __future__ import annotations

from typing import Any

import pandas as pd


SIGNAL_COLUMNS = ("product", "strategy", "entry_mode", "side")
SYNC_BUCKET_VALUES = ("same_day", "already_open", "entered_during")

SUMMARY_COLUMNS = [
    "anchor",
    "companion",
    "sync_bucket",
    "anchor_count",
    "overlap_count",
    "anchor_base_tp_pct",
    "anchor_tp_when_companion_pct",
    "anchor_tp_lift",
    "companion_tp_pct",
    "both_tp_pct",
    "avg_overlap_days",
]

DETAIL_COLUMNS = [
    "anchor_product",
    "anchor_strategy",
    "anchor_mode",
    "anchor_side",
    "anchor_entry",
    "anchor_exit",
    "anchor_exit_reason",
    "anchor_pnl",
    "companion_product",
    "companion_strategy",
    "companion_mode",
    "companion_side",
    "companion_entry",
    "companion_exit",
    "companion_exit_reason",
    "companion_pnl",
    "sync_bucket",
    "overlap_days",
]

SAME_PRODUCT_SUMMARY_COLUMNS = [
    "product",
    "period_start",
    "period_end",
    "days",
    "strategy_count",
    "strategies",
    "final_result",
    "active_trade_count",
    "long_count",
    "short_count",
]

SAME_PRODUCT_DETAIL_COLUMNS = [
    "product",
    "period_start",
    "period_end",
    "strategy",
    "entry_mode",
    "side",
    "entry",
    "exit",
    "result",
    "exit_reason",
    "pnl",
]


def build_holding_overlap_correlation(
    df: pd.DataFrame | None,
    options: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    options = options or {}
    prepared, status = prepare_recent_entry_events(df)
    if prepared.empty:
        return _empty_summary(), _empty_detail(), status

    anchors = _apply_signal_filters(
        prepared,
        product=options.get("anchor_product"),
        side=options.get("anchor_side"),
    )
    companions = _apply_signal_filters(
        prepared,
        product=options.get("companion_product"),
        side=options.get("companion_side"),
    )
    if anchors.empty or companions.empty:
        status = dict(status)
        status.update({"summary_rows": 0, "detail_rows": 0})
        return _empty_summary(), _empty_detail(), status

    detail = _build_overlap_details(anchors, companions)
    sync_bucket = _normalize_option(options.get("sync_bucket"))
    if sync_bucket and sync_bucket != "all":
        detail = detail.loc[detail["sync_bucket"].eq(sync_bucket)].copy()
    if detail.empty:
        status = dict(status)
        status.update({"summary_rows": 0, "detail_rows": 0})
        return _empty_summary(), _empty_detail(), status

    min_anchor_count = _positive_int(options.get("min_anchor_count"), default=3)
    summary = _build_summary(detail, anchors)
    summary = summary.loc[summary["anchor_count"] >= min_anchor_count].copy()
    summary = summary.sort_values(
        ["anchor_tp_lift", "anchor_count", "overlap_count", "anchor", "companion", "sync_bucket"],
        ascending=[False, False, False, True, True, True],
        kind="mergesort",
    ).reset_index(drop=True)

    status = dict(status)
    status.update({"summary_rows": int(len(summary)), "detail_rows": int(len(detail))})
    return summary.loc[:, SUMMARY_COLUMNS], detail.loc[:, DETAIL_COLUMNS + ["anchor", "companion", "_anchor_uid"]], status


def build_same_product_strategy_overlap(
    df: pd.DataFrame | None,
    options: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    options = options or {}
    prepared, status = prepare_recent_entry_events(df)
    if prepared.empty:
        return _empty_same_product_summary(), _empty_same_product_detail(), status

    events = _apply_signal_filters(
        prepared,
        product=options.get("product"),
        side=options.get("side"),
    )
    if events.empty:
        status = dict(status)
        status.update({"summary_rows": 0, "detail_rows": 0})
        return _empty_same_product_summary(), _empty_same_product_detail(), status

    min_strategy_count = _positive_int(options.get("min_strategy_count"), default=2)
    summary, detail = _build_same_product_overlap(events, min_strategy_count=min_strategy_count)
    status = dict(status)
    status.update({"summary_rows": int(len(summary)), "detail_rows": int(len(detail))})
    return summary, detail, status


def prepare_recent_entry_events(df: pd.DataFrame | None) -> tuple[pd.DataFrame, dict[str, int]]:
    if df is None:
        return _empty_events(), _base_status(0, 0, 0, 0)
    total_rows = int(len(df))
    if df.empty:
        return _empty_events(), _base_status(total_rows, 0, 0, 0)

    out = df.copy()
    for col in (*SIGNAL_COLUMNS, "status", "entry_date", "exit_date", "exit_reason", "pnl_pct", "profit_factor", "box_pct"):
        if col not in out.columns:
            out[col] = pd.NA

    status_text = out["status"].fillna("").astype(str).str.strip().str.lower()
    entry_ts = pd.to_datetime(out["entry_date"], errors="coerce")
    exit_ts = pd.to_datetime(out["exit_date"], errors="coerce")
    signal_valid = pd.Series(True, index=out.index)
    for col in SIGNAL_COLUMNS:
        signal_valid &= out[col].fillna("").astype(str).str.strip().ne("")
    eligible_mask = status_text.eq("entry") & entry_ts.notna() & exit_ts.notna() & (exit_ts >= entry_ts) & signal_valid

    events = out.loc[eligible_mask].copy()
    eligible_rows = int(len(events))
    if events.empty:
        return _empty_events(), _base_status(total_rows, eligible_rows, 0, 0)

    events["_entry_ts"] = entry_ts.loc[events.index]
    events["_exit_ts"] = exit_ts.loc[events.index]
    events["_entry_day"] = events["_entry_ts"].dt.normalize()
    events["_exit_day"] = events["_exit_ts"].dt.normalize()
    for col in SIGNAL_COLUMNS:
        events[col] = events[col].fillna("").astype(str).str.strip()
    events["_profit_factor_num"] = pd.to_numeric(events["profit_factor"], errors="coerce")
    events["_pnl_num"] = pd.to_numeric(events["pnl_pct"], errors="coerce")
    events["_tp_success"] = events["exit_reason"].map(is_tp_exit)
    events["_source_pos"] = range(len(events))

    sort_cols = [
        "product",
        "strategy",
        "entry_mode",
        "side",
        "_entry_day",
        "_profit_factor_num",
        "_pnl_num",
        "_source_pos",
    ]
    events = events.sort_values(
        sort_cols,
        ascending=[True, True, True, True, True, False, False, True],
        na_position="last",
        kind="mergesort",
    )
    events = events.drop_duplicates(
        subset=["product", "strategy", "entry_mode", "side", "_entry_day"],
        keep="first",
    ).reset_index(drop=True)
    events["_uid"] = range(len(events))
    events["signal_label"] = events.apply(_signal_label, axis=1)

    deduped_rows = int(len(events))
    duplicates_removed = int(eligible_rows - deduped_rows)
    return events, _base_status(total_rows, eligible_rows, deduped_rows, duplicates_removed)


def is_tp_exit(value: Any) -> bool:
    text = "" if value is None else str(value).strip().upper()
    return text == "TP" or text.startswith("TP_")


def is_sl_exit(value: Any) -> bool:
    text = "" if value is None else str(value).strip().upper()
    return text == "SL" or text.startswith("SL_")


def normalize_exit_result(value: Any) -> str:
    if is_tp_exit(value):
        return "TP"
    if is_sl_exit(value):
        return "SL"
    return "Other"


def _build_overlap_details(anchors: pd.DataFrame, companions: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    comp_entry = companions["_entry_ts"]
    comp_exit = companions["_exit_ts"]
    comp_uid = companions["_uid"]

    for _, anchor in anchors.iterrows():
        mask = (comp_entry <= anchor["_exit_ts"]) & (comp_exit >= anchor["_entry_ts"]) & (comp_uid != anchor["_uid"])
        matches = companions.loc[mask]
        if matches.empty:
            continue
        for _, companion in matches.iterrows():
            sync_bucket = _sync_bucket(anchor, companion)
            if sync_bucket not in SYNC_BUCKET_VALUES:
                continue
            overlap_start = max(pd.Timestamp(anchor["_entry_ts"]), pd.Timestamp(companion["_entry_ts"]))
            overlap_end = min(pd.Timestamp(anchor["_exit_ts"]), pd.Timestamp(companion["_exit_ts"]))
            overlap_days = max(0, int((overlap_end.normalize() - overlap_start.normalize()).days) + 1)
            rows.append(
                {
                    "_anchor_uid": int(anchor["_uid"]),
                    "_companion_uid": int(companion["_uid"]),
                    "anchor": anchor["signal_label"],
                    "companion": companion["signal_label"],
                    "anchor_tp_success": bool(anchor["_tp_success"]),
                    "companion_tp_success": bool(companion["_tp_success"]),
                    "both_tp_success": bool(anchor["_tp_success"]) and bool(companion["_tp_success"]),
                    "anchor_product": anchor["product"],
                    "anchor_strategy": anchor["strategy"],
                    "anchor_mode": anchor["entry_mode"],
                    "anchor_side": anchor["side"],
                    "anchor_entry": anchor["_entry_day"],
                    "anchor_exit": anchor["_exit_day"],
                    "anchor_exit_reason": anchor.get("exit_reason", ""),
                    "anchor_pnl": anchor.get("pnl_pct", pd.NA),
                    "companion_product": companion["product"],
                    "companion_strategy": companion["strategy"],
                    "companion_mode": companion["entry_mode"],
                    "companion_side": companion["side"],
                    "companion_entry": companion["_entry_day"],
                    "companion_exit": companion["_exit_day"],
                    "companion_exit_reason": companion.get("exit_reason", ""),
                    "companion_pnl": companion.get("pnl_pct", pd.NA),
                    "sync_bucket": sync_bucket,
                    "overlap_days": overlap_days,
                }
            )
    if not rows:
        return _empty_detail()
    return pd.DataFrame(rows)


def _build_summary(detail: pd.DataFrame, anchors: pd.DataFrame) -> pd.DataFrame:
    base = anchors.groupby("signal_label", dropna=False)["_tp_success"].agg(["size", "mean"]).reset_index()
    base = base.rename(
        columns={
            "signal_label": "anchor",
            "size": "_anchor_base_count",
            "mean": "anchor_base_tp_pct",
        }
    )
    base["anchor_base_tp_pct"] = base["anchor_base_tp_pct"] * 100.0

    pair_anchor = (
        detail.groupby(["anchor", "companion", "sync_bucket", "_anchor_uid"], dropna=False)
        .agg(
            anchor_tp_success=("anchor_tp_success", "max"),
            companion_tp_success=("companion_tp_success", "max"),
            both_tp_success=("both_tp_success", "max"),
            overlap_days=("overlap_days", "mean"),
        )
        .reset_index()
    )
    raw_overlap = (
        detail.groupby(["anchor", "companion", "sync_bucket"], dropna=False)
        .size()
        .rename("overlap_count")
        .reset_index()
    )
    summary = (
        pair_anchor.groupby(["anchor", "companion", "sync_bucket"], dropna=False)
        .agg(
            anchor_count=("_anchor_uid", "nunique"),
            anchor_tp_when_companion_pct=("anchor_tp_success", "mean"),
            companion_tp_pct=("companion_tp_success", "mean"),
            both_tp_pct=("both_tp_success", "mean"),
            avg_overlap_days=("overlap_days", "mean"),
        )
        .reset_index()
    )
    for col in ("anchor_tp_when_companion_pct", "companion_tp_pct", "both_tp_pct"):
        summary[col] = summary[col] * 100.0
    summary = summary.merge(raw_overlap, on=["anchor", "companion", "sync_bucket"], how="left")
    summary = summary.merge(base.loc[:, ["anchor", "anchor_base_tp_pct"]], on="anchor", how="left")
    summary["anchor_tp_lift"] = summary["anchor_tp_when_companion_pct"] - summary["anchor_base_tp_pct"]
    for col in SUMMARY_COLUMNS:
        if col not in summary.columns:
            summary[col] = pd.NA
    return summary.loc[:, SUMMARY_COLUMNS]


def _build_same_product_overlap(
    events: pd.DataFrame,
    *,
    min_strategy_count: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    summary_rows: list[dict[str, Any]] = []
    detail_rows: list[dict[str, Any]] = []
    period_id = 0

    for product, product_events in events.groupby("product", sort=True, dropna=False):
        boundaries: set[pd.Timestamp] = set()
        for _, event in product_events.iterrows():
            entry_day = pd.Timestamp(event["_entry_day"])
            exit_day = pd.Timestamp(event["_exit_day"])
            boundaries.add(entry_day)
            boundaries.add(exit_day + pd.Timedelta(days=1))

        ordered_boundaries = sorted(boundaries)
        for period_start, next_start in zip(ordered_boundaries, ordered_boundaries[1:]):
            period_end = next_start - pd.Timedelta(days=1)
            if period_end < period_start:
                continue

            active = product_events.loc[
                (product_events["_entry_day"] <= period_start)
                & (product_events["_exit_day"] >= period_start)
            ].copy()
            if active.empty:
                continue

            strategies = sorted(
                {
                    str(value).strip()
                    for value in active["strategy"].dropna().tolist()
                    if str(value).strip()
                }
            )
            strategy_count = len(strategies)
            if strategy_count < min_strategy_count:
                continue

            period_id += 1
            side_text = active["side"].fillna("").astype(str).str.strip().str.lower()
            results = [normalize_exit_result(value) for value in active["exit_reason"].tolist()]
            summary_rows.append(
                {
                    "_period_id": period_id,
                    "product": product,
                    "period_start": period_start,
                    "period_end": period_end,
                    "days": int((period_end.normalize() - period_start.normalize()).days) + 1,
                    "strategy_count": strategy_count,
                    "strategies": ", ".join(strategies),
                    "final_result": _summarize_exit_results(results),
                    "active_trade_count": int(len(active)),
                    "long_count": int(side_text.eq("long").sum()),
                    "short_count": int(side_text.eq("short").sum()),
                }
            )

            for _, event in active.sort_values(
                ["strategy", "entry_mode", "side", "_entry_day", "_exit_day"],
                kind="mergesort",
            ).iterrows():
                detail_rows.append(
                    {
                        "_period_id": period_id,
                        "_uid": int(event["_uid"]),
                        "product": product,
                        "period_start": period_start,
                        "period_end": period_end,
                        "strategy": event["strategy"],
                        "entry_mode": event["entry_mode"],
                        "side": event["side"],
                        "entry": event["_entry_day"],
                        "exit": event["_exit_day"],
                        "result": normalize_exit_result(event.get("exit_reason", "")),
                        "exit_reason": event.get("exit_reason", ""),
                        "pnl": event.get("pnl_pct", pd.NA),
                    }
                )

    if not summary_rows:
        return _empty_same_product_summary(), _empty_same_product_detail()

    summary = pd.DataFrame(summary_rows)
    detail = pd.DataFrame(detail_rows)
    summary = summary.sort_values(
        ["strategy_count", "active_trade_count", "period_start", "product"],
        ascending=[False, False, False, True],
        kind="mergesort",
    ).reset_index(drop=True)
    detail = detail.sort_values(
        ["_period_id", "strategy", "entry_mode", "side", "entry"],
        kind="mergesort",
    ).reset_index(drop=True)
    return summary.loc[:, SAME_PRODUCT_SUMMARY_COLUMNS + ["_period_id"]], detail.loc[
        :, SAME_PRODUCT_DETAIL_COLUMNS + ["_period_id", "_uid"]
    ]


def _sync_bucket(anchor: pd.Series, companion: pd.Series) -> str:
    anchor_entry_day = pd.Timestamp(anchor["_entry_day"])
    companion_entry_day = pd.Timestamp(companion["_entry_day"])
    if companion_entry_day == anchor_entry_day:
        return "same_day"
    if companion_entry_day < anchor_entry_day:
        return "already_open"
    return "entered_during"


def _summarize_exit_results(results: list[str]) -> str:
    unique = {result for result in results if result}
    if not unique:
        return "Other"
    if len(unique) == 1:
        return next(iter(unique))
    return "Mixed"


def _apply_signal_filters(df: pd.DataFrame, *, product: Any = None, side: Any = None) -> pd.DataFrame:
    out = df
    product_text = _normalize_option(product)
    if product_text and product_text != "all":
        out = out.loc[out["product"].astype(str).eq(str(product).strip())]
    side_text = _normalize_option(side)
    if side_text and side_text != "all":
        out = out.loc[out["side"].astype(str).str.lower().eq(side_text)]
    return out.copy()


def _normalize_option(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().lower()


def _positive_int(value: Any, *, default: int) -> int:
    try:
        parsed = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default
    return max(1, parsed)


def _signal_label(row: pd.Series) -> str:
    product = str(row.get("product", "")).strip()
    strategy = str(row.get("strategy", "")).strip()
    entry_mode = str(row.get("entry_mode", "")).strip()
    side = str(row.get("side", "")).strip()
    return f"{product} {side} | {strategy}/{entry_mode}"


def _base_status(total_rows: int, eligible_rows: int, deduped_rows: int, duplicates_removed: int) -> dict[str, int]:
    return {
        "total_rows": int(total_rows),
        "eligible_rows": int(eligible_rows),
        "deduped_rows": int(deduped_rows),
        "duplicates_removed": int(duplicates_removed),
        "excluded_rows": int(total_rows - eligible_rows),
        "summary_rows": 0,
        "detail_rows": 0,
    }


def _empty_summary() -> pd.DataFrame:
    return pd.DataFrame(columns=SUMMARY_COLUMNS)


def _empty_detail() -> pd.DataFrame:
    return pd.DataFrame(columns=DETAIL_COLUMNS + ["anchor", "companion", "_anchor_uid"])


def _empty_same_product_summary() -> pd.DataFrame:
    return pd.DataFrame(columns=SAME_PRODUCT_SUMMARY_COLUMNS + ["_period_id"])


def _empty_same_product_detail() -> pd.DataFrame:
    return pd.DataFrame(columns=SAME_PRODUCT_DETAIL_COLUMNS + ["_period_id", "_uid"])


def _empty_events() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            *SIGNAL_COLUMNS,
            "entry_date",
            "exit_date",
            "exit_reason",
            "pnl_pct",
            "profit_factor",
            "_entry_ts",
            "_exit_ts",
            "_entry_day",
            "_exit_day",
            "_tp_success",
            "_uid",
            "signal_label",
        ]
    )
