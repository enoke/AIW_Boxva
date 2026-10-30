from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import csv
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable

import capital_quote_login_probe as quote_probe
import capital_trading_monitor as ctm


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_HISTORY_SECONDS = 60.0
DEFAULT_QUIET_SECONDS = 3.0
DEFAULT_SYMBOLS = ("TX00", "MTX00")
DEFAULT_DAYS = 365
DEFAULT_MINUTE = 60
DEFAULT_KLINE_TYPE = 0
DEFAULT_OUT_TYPE = 1
DEFAULT_TRADE_SESSION = 0


Credentials = quote_probe.Credentials


def _quote_probe_defaults() -> argparse.Namespace:
    return quote_probe.parse_args([])


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    defaults = _quote_probe_defaults()
    parser = argparse.ArgumentParser(
        description="Raw Capital SKCOM historical KLine probe for domestic futures.",
    )
    parser.add_argument("--api-root", default="", help="Capital API root folder. Defaults to capital_trading/watch_config.json.")
    parser.add_argument("--login-id", default=getattr(defaults, "login_id", "H124557979"), help="Capital login ID. Can also use CAPITAL_LOGIN_ID.")
    parser.add_argument("--password", default=getattr(defaults, "password", "a1a2a3a4a5"), help="Capital password. Can also use CAPITAL_PASSWORD.")
    parser.add_argument("--symbols", nargs="*", default=list(DEFAULT_SYMBOLS), help="Domestic symbols, for example: TX00 MTX00")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="Days back from end date when --start-date is omitted.")
    parser.add_argument("--start-date", default="20240101", help="Start date in YYYYMMDD or YYYY-MM-DD.")
    parser.add_argument("--end-date", default="20260722", help="End date in YYYYMMDD or YYYY-MM-DD. Defaults to today.")
    parser.add_argument("--minute", type=int, default=DEFAULT_MINUTE, help="Minute number for KLineType=0.")
    parser.add_argument("--seconds", type=float, default=DEFAULT_HISTORY_SECONDS, help="Maximum seconds to wait per symbol.")
    parser.add_argument("--quiet-seconds", type=float, default=DEFAULT_QUIET_SECONDS, help="Stop waiting after this many quiet seconds once callbacks arrive.")
    parser.add_argument("--json-out", default="", help="Optional JSON output path.")
    parser.add_argument("--csv-out-dir", default="", help="Optional folder for parsed test CSV output. Does not touch capital/H1K.")
    return parser.parse_args(argv)


def resolve_credentials(
    args: argparse.Namespace,
    *,
    environ: dict[str, str] | None = None,
    input_func: Callable[[str], str] = input,
    getpass_func: Callable[[str], str] = quote_probe.getpass.getpass,
) -> Credentials:
    return quote_probe.resolve_credentials(
        args,
        environ=environ,
        input_func=input_func,
        getpass_func=getpass_func,
    )


def split_symbols(values: list[str] | str | None) -> list[str]:
    return quote_probe.split_domestic_symbols(values)


def _parse_date_token(value: str) -> date | None:
    text = str(value or "").strip()
    for pattern in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            pass
    return None


def _format_yyyymmdd(value: date) -> str:
    return value.strftime("%Y%m%d")


def resolve_date_range(args: argparse.Namespace, *, today: date | None = None) -> tuple[str, str]:
    end_date = _parse_date_token(getattr(args, "end_date", "")) or (today or date.today())
    start_date = _parse_date_token(getattr(args, "start_date", ""))
    if start_date is None:
        days = max(1, int(getattr(args, "days", DEFAULT_DAYS) or DEFAULT_DAYS))
        start_date = end_date - timedelta(days=days)
    if start_date > end_date:
        raise ValueError(f"start date {start_date} is after end date {end_date}")
    return _format_yyyymmdd(start_date), _format_yyyymmdd(end_date)


def _return_code(raw: Any) -> int:
    return quote_probe._return_code(raw)


def _message(center: Any, code: int | None) -> str:
    return quote_probe._message(center, code)


def _safe_raw(raw: Any) -> str:
    return quote_probe._safe_raw(raw)


def _float_token(value: str) -> float | None:
    text = str(value or "").strip().replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _normalize_time_token(value: str) -> str:
    text = re.sub(r"\D", "", str(value or "").strip())
    if not text:
        return ""
    if len(text) <= 2:
        text = text.zfill(2) + "0000"
    elif len(text) <= 4:
        text = text.zfill(4) + "00"
    else:
        text = text.zfill(6)[:6]
    return f"{text[0:2]}:{text[2:4]}:{text[4:6]}"


def parse_kline_data(raw: Any) -> dict[str, Any]:
    text = str(raw or "").strip()
    fields = [field.strip() for field in text.split(",")] if text else []
    result: dict[str, Any] = {
        "raw": text,
        "fields": fields,
        "field_count": len(fields),
        "parsed": False,
        "date": "",
        "time": "",
        "datetime": "",
        "open": None,
        "high": None,
        "low": None,
        "close": None,
        "volume": None,
    }
    if not fields:
        return result

    date_value: date | None = None
    time_value = ""
    numeric_start = 0
    first = fields[0]
    combined = re.match(r"^\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{8})\s+(\d{1,2}:?\d{0,2}:?\d{0,2})\s*$", first)
    if combined:
        date_value = _parse_date_token(combined.group(1))
        time_value = _normalize_time_token(combined.group(2))
        numeric_start = 1
    else:
        date_value = _parse_date_token(first)
        if date_value is not None:
            numeric_start = 1
            first_has_separator = "/" in first or "-" in first
            second = fields[1] if len(fields) > 1 else ""
            second_looks_like_time = bool(
                second
                and (
                    ":" in second
                    or (not first_has_separator and re.fullmatch(r"\d{1,6}", second))
                )
            )
            if second_looks_like_time:
                time_value = _normalize_time_token(fields[1])
                numeric_start = 2

    result["date"] = _format_yyyymmdd(date_value) if date_value is not None else ""
    result["time"] = time_value
    if result["date"] and time_value:
        result["datetime"] = f"{result['date']} {time_value}"
    elif result["date"]:
        result["datetime"] = result["date"]

    numeric_values = [_float_token(field) for field in fields[numeric_start:]]
    numeric_values = [value for value in numeric_values if value is not None]
    if len(numeric_values) >= 4:
        result["open"] = numeric_values[0]
        result["high"] = numeric_values[1]
        result["low"] = numeric_values[2]
        result["close"] = numeric_values[3]
        if len(numeric_values) >= 5:
            result["volume"] = numeric_values[4]
    result["parsed"] = bool(result["date"] and all(result[key] is not None for key in ("open", "high", "low", "close")))
    return result


def summarize_kline_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    parsed_rows = [item.get("parsed", {}) for item in records if isinstance(item.get("parsed"), dict) and item["parsed"].get("parsed")]
    dates = [str(item.get("date", "")) for item in parsed_rows if item.get("date")]
    field_counts = sorted({int(item.get("field_count", 0) or 0) for item in records})
    summary: dict[str, Any] = {
        "callback_count": len(records),
        "parsed_count": len(parsed_rows),
        "field_counts": field_counts,
        "date_start": min(dates) if dates else "",
        "date_end": max(dates) if dates else "",
        "first_raw": records[0]["raw"] if records else "",
        "last_raw": records[-1]["raw"] if records else "",
        "first_parsed": parsed_rows[0] if parsed_rows else None,
        "last_parsed": parsed_rows[-1] if parsed_rows else None,
    }
    return summary


class KLineEventSink:
    def __init__(self) -> None:
        self.connection_events: list[dict[str, int]] = []
        self.ready = False
        self.records: list[dict[str, Any]] = []

    def OnConnection(self, nKind, nCode):  # noqa: N802
        kind = _return_code(nKind)
        code = _return_code(nCode)
        self.connection_events.append({"kind": kind, "code": code})
        self.connection_events = self.connection_events[-100:]
        if kind == ctm.CAPITAL_QUOTE_READY_CODE and code == 0:
            self.ready = True
        elif kind in {ctm.CAPITAL_QUOTE_DISCONNECT_CODE, ctm.CAPITAL_QUOTE_CONNECTION_ERROR_CODE} or code != 0:
            self.ready = False

    def OnNotifyKLineData(self, bstrStockNo, bstrData):  # noqa: N802
        symbol = str(bstrStockNo or "").strip().upper()
        raw = str(bstrData or "").strip()
        self.records.append(
            {
                "symbol": symbol,
                "raw": raw,
                "parsed": parse_kline_data(raw),
            }
        )
        self.records = self.records[-200000:]


class KLineReplyEventSink:
    def __init__(self, login_id: str = "") -> None:
        self.login_id = str(login_id or "").strip()
        self.messages: list[dict[str, str]] = []
        self.connection_events: list[dict[str, Any]] = []
        self.connected = False
        self.completed = False
        self.disconnected_at = ""

    def OnReplyMessage(self, bstrUserID, bstrMessage):  # noqa: N802
        self.messages.append(
            {
                "login_id": ctm.mask_capital_identifier(bstrUserID or self.login_id),
                "message": str(bstrMessage or "").strip(),
            }
        )
        self.messages = self.messages[-200:]
        return -1

    def OnSolaceReplyConnection(self, bstrUserID, nErrorCode) -> None:  # noqa: N802
        code = _return_code(nErrorCode)
        self.connected = code == 0
        self.completed = False
        self.disconnected_at = ""
        self.connection_events.append(
            {
                "event": "connected",
                "login_id": ctm.mask_capital_identifier(bstrUserID or self.login_id),
                "code": code,
                "at": ctm.iso_now(),
            }
        )
        self.connection_events = self.connection_events[-100:]

    def OnConnect(self, bstrUserID, nErrorCode) -> None:  # noqa: N802
        self.OnSolaceReplyConnection(bstrUserID, nErrorCode)

    def OnSolaceReplyDisconnect(self, bstrUserID, nErrorCode) -> None:  # noqa: N802
        code = _return_code(nErrorCode)
        self.connected = False
        self.completed = False
        self.disconnected_at = ctm.iso_now()
        self.connection_events.append(
            {
                "event": "disconnected",
                "login_id": ctm.mask_capital_identifier(bstrUserID or self.login_id),
                "code": code,
                "at": self.disconnected_at,
            }
        )
        self.connection_events = self.connection_events[-100:]

    def OnDisconnect(self, bstrUserID, nErrorCode) -> None:  # noqa: N802
        self.OnSolaceReplyDisconnect(bstrUserID, nErrorCode)

    def OnComplete(self, bstrUserID) -> None:  # noqa: N802
        self.connected = True
        self.completed = True
        self.disconnected_at = ""
        self.connection_events.append(
            {
                "event": "complete",
                "login_id": ctm.mask_capital_identifier(bstrUserID or self.login_id),
                "code": 0,
                "at": ctm.iso_now(),
            }
        )
        self.connection_events = self.connection_events[-100:]


def pump_until_quiet(
    pythoncom_mod: Any,
    *,
    seconds: float,
    quiet_seconds: float,
    count_func: Callable[[], int],
    interval: float = 0.05,
) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + max(0.0, float(seconds or 0.0))
    quiet_timeout = max(0.0, float(quiet_seconds or 0.0))
    iterations = 0
    errors: list[str] = []
    initial_count = count_func()
    last_count = initial_count
    last_change = started
    pump = getattr(pythoncom_mod, "PumpWaitingMessages", None)
    while True:
        iterations += 1
        if callable(pump):
            try:
                pump()
            except Exception as exc:
                errors.append(str(exc))
        now = time.monotonic()
        current_count = count_func()
        if current_count != last_count:
            last_count = current_count
            last_change = now
        if current_count > initial_count and quiet_timeout > 0 and now - last_change >= quiet_timeout:
            break
        if now >= deadline:
            break
        time.sleep(max(0.0, min(interval, deadline - now)))
    return {
        "elapsed_ms": int(round((time.monotonic() - started) * 1000)),
        "iterations": iterations,
        "errors": errors[-10:],
        "initial_count": initial_count,
        "final_count": count_func(),
        "new_count": max(0, count_func() - initial_count),
        "quiet_seconds": quiet_timeout,
    }


def connect_replylib(
    reply: Any,
    center: Any,
    sink: KLineReplyEventSink,
    pythoncom_mod: Any,
    login_id: str,
    *,
    seconds: float = 1.0,
    quiet_seconds: float = 0.2,
) -> dict[str, Any]:
    method = getattr(reply, "SKReplyLib_ConnectByID", None)
    result: dict[str, Any] = {
        "method": "SKReplyLib_ConnectByID",
        "login_id": ctm.mask_capital_identifier(login_id),
        "code": None,
        "message": "",
        "raw": "",
        "ok": False,
        "failure_reason": "",
        "wait": {"elapsed_ms": 0, "iterations": 0, "errors": [], "initial_count": 0, "final_count": 0, "new_count": 0},
        "connected": bool(sink.connected),
        "completed": bool(sink.completed),
        "event_count": len(sink.connection_events),
        "message_count": len(sink.messages),
        "connection_events": list(sink.connection_events),
        "messages": list(sink.messages[-10:]),
    }
    if not callable(method):
        result["failure_reason"] = "method_unavailable"
        return result
    try:
        raw = method(str(login_id or "").strip())
        code = _return_code(raw)
        result.update(
            {
                "code": code,
                "message": _message(center, code),
                "raw": _safe_raw(raw),
                "ok": code == 0,
                "failure_reason": "" if code == 0 else "reply_connect_failed",
            }
        )
    except Exception as exc:
        result.update({"failure_reason": "reply_connect_exception", "error": str(exc)})
        return result

    result["wait"] = pump_until_quiet(
        pythoncom_mod,
        seconds=max(0.0, float(seconds or 0.0)),
        quiet_seconds=max(0.0, float(quiet_seconds or 0.0)),
        count_func=lambda: len(sink.connection_events) + len(sink.messages),
    )
    result.update(
        {
            "connected": bool(sink.connected),
            "completed": bool(sink.completed),
            "event_count": len(sink.connection_events),
            "message_count": len(sink.messages),
            "connection_events": list(sink.connection_events),
            "messages": list(sink.messages[-10:]),
        }
    )
    return result


def login_center_with_quote(center: Any, login_id: str, password: str) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    quote_login = getattr(center, "SKCenterLib_LoginSetQuote", None)
    normal_login = getattr(center, "SKCenterLib_Login", None)

    if callable(quote_login):
        try:
            raw = quote_login(str(login_id or "").strip(), password, "Y")
            code = _return_code(raw)
            attempt = {
                "method": "SKCenterLib_LoginSetQuote",
                "code": code,
                "message": _message(center, code),
                "raw": _safe_raw(raw),
                "ok": code == 0,
            }
            attempts.append(attempt)
            if code == 0:
                return {
                    "method": "SKCenterLib_LoginSetQuote",
                    "code": code,
                    "message": attempt["message"],
                    "raw": attempt["raw"],
                    "ok": True,
                    "attempts": attempts,
                    "login_set_quote_available": True,
                    "login_set_quote_fallback": False,
                }
        except Exception as exc:
            attempts.append(
                {
                    "method": "SKCenterLib_LoginSetQuote",
                    "code": None,
                    "message": "",
                    "raw": "",
                    "ok": False,
                    "failure_reason": "login_set_quote_exception",
                    "error": str(exc),
                }
            )

    if not callable(normal_login):
        return {
            "method": "",
            "code": None,
            "message": "",
            "raw": "",
            "ok": False,
            "attempts": attempts,
            "login_set_quote_available": callable(quote_login),
            "login_set_quote_fallback": bool(attempts),
            "failure_reason": "login_method_unavailable",
        }

    try:
        raw = normal_login(str(login_id or "").strip(), password)
        code = _return_code(raw)
        attempt = {
            "method": "SKCenterLib_Login",
            "code": code,
            "message": _message(center, code),
            "raw": _safe_raw(raw),
            "ok": code == 0,
        }
        attempts.append(attempt)
        return {
            "method": "SKCenterLib_Login",
            "code": code,
            "message": attempt["message"],
            "raw": attempt["raw"],
            "ok": code == 0,
            "attempts": attempts,
            "login_set_quote_available": callable(quote_login),
            "login_set_quote_fallback": bool(callable(quote_login)),
            "failure_reason": "" if code == 0 else "login_failed",
        }
    except Exception as exc:
        attempts.append(
            {
                "method": "SKCenterLib_Login",
                "code": None,
                "message": "",
                "raw": "",
                "ok": False,
                "failure_reason": "login_exception",
                "error": str(exc),
            }
        )
        return {
            "method": "SKCenterLib_Login",
            "code": None,
            "message": "",
            "raw": "",
            "ok": False,
            "attempts": attempts,
            "login_set_quote_available": callable(quote_login),
            "login_set_quote_fallback": bool(callable(quote_login)),
            "failure_reason": "login_exception",
            "error": str(exc),
        }


def wait_for_stock_ready(
    pythoncom_mod: Any,
    sink: KLineEventSink,
    *,
    seconds: float,
    interval: float = 0.1,
) -> dict[str, Any]:
    started = time.monotonic()
    timeout = max(0.0, float(seconds or 0.0))
    deadline = started + timeout
    interval = max(0.0, float(interval or 0.0))
    initial_event_count = len(sink.connection_events)
    iterations = 0
    errors: list[str] = []
    pump = getattr(pythoncom_mod, "PumpWaitingMessages", None)
    while True:
        iterations += 1
        if callable(pump):
            try:
                pump()
            except Exception as exc:
                errors.append(str(exc))
        if sink.ready:
            break
        now = time.monotonic()
        if now >= deadline:
            break
        time.sleep(max(0.0, min(interval, deadline - now)))
    final_event_count = len(sink.connection_events)
    return {
        "ready": bool(sink.ready),
        "timed_out": not bool(sink.ready),
        "timeout_seconds": timeout,
        "elapsed_ms": int(round((time.monotonic() - started) * 1000)),
        "iterations": iterations,
        "errors": errors[-10:],
        "event_count_before": initial_event_count,
        "event_count_after": final_event_count,
        "event_count_delta": final_event_count - initial_event_count,
        "last_event": sink.connection_events[-1] if sink.connection_events else None,
        "expected_event": ctm.CAPITAL_QUOTE_READY_CODE,
    }


def request_kline_symbol(
    quote: Any,
    center: Any,
    *,
    symbol: str,
    start_date: str,
    end_date: str,
    minute: int,
    kline_type: int = DEFAULT_KLINE_TYPE,
    out_type: int = DEFAULT_OUT_TYPE,
    trade_session: int = DEFAULT_TRADE_SESSION,
) -> dict[str, Any]:
    method = getattr(quote, "SKQuoteLib_RequestKLineAMByDate", None)
    if not callable(method):
        return {
            "method": "SKQuoteLib_RequestKLineAMByDate",
            "symbol": symbol,
            "code": None,
            "message": "",
            "raw": "",
            "ok": False,
            "failure_reason": "method_unavailable",
        }
    try:
        raw = method(symbol, int(kline_type), int(out_type), int(trade_session), start_date, end_date, int(minute))
        code = _return_code(raw)
        return {
            "method": "SKQuoteLib_RequestKLineAMByDate",
            "symbol": symbol,
            "code": code,
            "message": _message(center, code),
            "raw": _safe_raw(raw),
            "ok": code == 0,
            "failure_reason": "" if code == 0 else "request_return_code",
        }
    except Exception as exc:
        return {
            "method": "SKQuoteLib_RequestKLineAMByDate",
            "symbol": symbol,
            "code": None,
            "message": "",
            "raw": "",
            "ok": False,
            "failure_reason": "request_exception",
            "error": str(exc),
        }


def _records_for_symbol(records: list[dict[str, Any]], symbol: str, start_index: int) -> list[dict[str, Any]]:
    target = str(symbol or "").strip().upper()
    new_records = records[start_index:]
    matched = [item for item in new_records if str(item.get("symbol", "")).upper() == target]
    return matched if matched else new_records


def run_domestic_kline_probe(
    *,
    quote: Any,
    center: Any,
    sink: KLineEventSink,
    pythoncom_mod: Any,
    symbols: list[str],
    start_date: str,
    end_date: str,
    minute: int,
    seconds: float,
    quiet_seconds: float,
    kline_type: int = DEFAULT_KLINE_TYPE,
    out_type: int = DEFAULT_OUT_TYPE,
    trade_session: int = DEFAULT_TRADE_SESSION,
) -> dict[str, Any]:
    enter = quote_probe.enter_domestic_monitor(quote, center)
    ready_wait: dict[str, Any] = {"ready": False, "iterations": 0, "elapsed_ms": 0, "errors": []}
    if enter.get("ok"):
        ready_wait = wait_for_stock_ready(
            pythoncom_mod,
            sink,
            seconds=max(0.1, float(seconds or 0.0)),
        )
    ready_received = bool(ready_wait.get("ready"))

    symbol_results: list[dict[str, Any]] = []
    for symbol in symbols:
        before_index = len(sink.records)
        request = request_kline_symbol(
            quote,
            center,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            minute=minute,
            kline_type=kline_type,
            out_type=out_type,
            trade_session=trade_session,
        )
        wait = {"elapsed_ms": 0, "iterations": 0, "errors": [], "initial_count": before_index, "final_count": len(sink.records), "new_count": 0}
        if request.get("ok"):
            wait = pump_until_quiet(
                pythoncom_mod,
                seconds=seconds,
                quiet_seconds=quiet_seconds,
                count_func=lambda: len(sink.records),
            )
        records = _records_for_symbol(sink.records, symbol, before_index)
        summary = summarize_kline_records(records)
        failure_reason = str(request.get("failure_reason") or "")
        if not ready_received and request.get("code") == 1095:
            failure_reason = "quote_not_ready_1095"
        elif request.get("ok") and not records:
            failure_reason = "no_callback"
        elif request.get("ok") and summary.get("parsed_count", 0) <= 0:
            failure_reason = "unparsed_callback"
        symbol_results.append(
            {
                "symbol": symbol,
                "request": request,
                "wait": wait,
                "summary": summary,
                "records": records,
                "ok": bool(request.get("ok") and summary.get("parsed_count", 0) > 0),
                "failure_reason": failure_reason,
            }
        )

    return {
        "ok": any(item.get("ok") for item in symbol_results),
        "flow": "SKQuoteLib_RequestKLineAMByDate domestic futures history",
        "ready_required": True,
        "ready_received": ready_received,
        "ready_failure_reason": "" if ready_received else ("enter_monitor_failed" if not enter.get("ok") else "stocks_ready_3003_timeout"),
        "enter": enter,
        "ready_wait": ready_wait,
        "connection_events": list(sink.connection_events),
        "symbols": symbol_results,
    }


def default_json_output_path(base_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return base_dir / ctm.CAPITAL_DATA_DIR_NAME / ctm.CAPITAL_LOG_DIR_NAME / f"capital_kline_history_probe_{stamp}.json"


def write_json_result(path: Path, result: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def set_capital_log_path(center: Any, log_path: Path) -> dict[str, Any]:
    setter = getattr(center, "SKCenterLib_SetLogPath", None)
    if not callable(setter):
        return {"path": str(log_path), "error": "SKCenterLib_SetLogPath unavailable"}
    try:
        log_path.mkdir(parents=True, exist_ok=True)
        raw = setter(str(log_path))
        code = _return_code(raw)
        return {
            "path": str(log_path),
            "code": code,
            "message": _message(center, code),
            "raw": _safe_raw(raw),
        }
    except Exception as exc:
        return {"path": str(log_path), "error": str(exc)}


def _csv_value(value: Any) -> Any:
    return "" if value is None else value


def write_parsed_csvs(csv_out_dir: Path, result: dict[str, Any]) -> list[str]:
    csv_out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    domestic = result.get("domestic")
    if not isinstance(domestic, dict):
        return written
    for item in domestic.get("symbols", []):
        symbol = str(item.get("symbol", "") or "").strip().upper()
        if not symbol:
            continue
        rows = [
            record.get("parsed", {})
            for record in item.get("records", [])
            if isinstance(record.get("parsed"), dict) and record["parsed"].get("parsed")
        ]
        if not rows:
            continue
        path = csv_out_dir / f"{symbol}_H1K_probe.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=["Date", "Time", "Open", "High", "Low", "Close", "Volume", "Raw"])
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        "Date": _csv_value(row.get("date")),
                        "Time": _csv_value(row.get("time")),
                        "Open": _csv_value(row.get("open")),
                        "High": _csv_value(row.get("high")),
                        "Low": _csv_value(row.get("low")),
                        "Close": _csv_value(row.get("close")),
                        "Volume": _csv_value(row.get("volume")),
                        "Raw": _csv_value(row.get("raw")),
                    }
                )
        written.append(str(path))
    return written


def run_raw_probe(args: argparse.Namespace, credentials: Credentials) -> dict[str, Any]:
    config = ctm.load_watch_config(BASE_DIR)
    api_root = Path(str(args.api_root or config.capital_api_root or ctm.DEFAULT_CAPITAL_API_ROOT)).expanduser()
    symbols = split_symbols(getattr(args, "symbols", None)) or list(DEFAULT_SYMBOLS)
    start_date, end_date = resolve_date_range(args)
    minute = max(1, int(getattr(args, "minute", DEFAULT_MINUTE) or DEFAULT_MINUTE))
    seconds = max(0.1, float(getattr(args, "seconds", DEFAULT_HISTORY_SECONDS) or DEFAULT_HISTORY_SECONDS))
    quiet_seconds = max(0.0, float(getattr(args, "quiet_seconds", DEFAULT_QUIET_SECONDS) or DEFAULT_QUIET_SECONDS))

    pythoncom_mod = __import__("pythoncom")
    import comtypes.client as cc

    assets = ctm._capital_api_assets(api_root)
    dll_path = assets.get("dll_path")
    if dll_path is None:
        raise FileNotFoundError(f"SKCOM.dll not found under {api_root}")
    dll_path = Path(dll_path)
    log_path = dll_path.parent / "CapitalLog_Quote"

    result: dict[str, Any] = {
        "ok": False,
        "started_at": ctm.iso_now(),
        "api_root": str(api_root),
        "dll_path": str(dll_path),
        "log_path": str(log_path),
        "pythoncom": {"file": str(getattr(pythoncom_mod, "__file__", "") or "")},
        "login_id": ctm.mask_capital_identifier(credentials.login_id),
        "symbols": symbols,
        "start_date": start_date,
        "end_date": end_date,
        "days": int(getattr(args, "days", DEFAULT_DAYS) or DEFAULT_DAYS),
        "minute": minute,
        "kline_type": DEFAULT_KLINE_TYPE,
        "out_type": DEFAULT_OUT_TYPE,
        "trade_session": DEFAULT_TRADE_SESSION,
        "ready_required": True,
        "ready_received": False,
        "ready_failure_reason": "",
        "set_log_path": {},
        "login": {},
        "reply_connect": {},
        "domestic": None,
        "csv_outputs": [],
    }

    old_cwd = os.getcwd()
    dll_dir_handle = None
    pythoncom_mod.CoInitialize()
    try:
        if hasattr(os, "add_dll_directory"):
            dll_dir_handle = os.add_dll_directory(str(dll_path.parent))
        os.chdir(str(dll_path.parent))
        cc.GetModule(str(dll_path))
        import comtypes.gen.SKCOMLib as sk  # type: ignore

        center = cc.CreateObject(sk.SKCenterLib, interface=sk.ISKCenterLib)
        quote = cc.CreateObject(sk.SKQuoteLib, interface=sk.ISKQuoteLib)
        reply = cc.CreateObject(sk.SKReplyLib, interface=sk.ISKReplyLib)

        kline_sink = KLineEventSink()
        reply_sink = KLineReplyEventSink(credentials.login_id)
        quote_handler = cc.GetEvents(quote, kline_sink)
        reply_handler = cc.GetEvents(reply, reply_sink)
        _ = (quote_handler, reply_handler)

        result["set_log_path"] = set_capital_log_path(center, log_path)
        result["login"] = login_center_with_quote(center, credentials.login_id, credentials.password)
        login_code = _return_code(result["login"].get("code"))
        quote_probe.pump_wait(pythoncom_mod, 0.5)

        if login_code == 0:
            result["reply_connect"] = connect_replylib(
                reply,
                center,
                reply_sink,
                pythoncom_mod,
                credentials.login_id,
                seconds=min(3.0, max(0.5, seconds)),
            )
            result["domestic"] = run_domestic_kline_probe(
                quote=quote,
                center=center,
                sink=kline_sink,
                pythoncom_mod=pythoncom_mod,
                symbols=symbols,
                start_date=start_date,
                end_date=end_date,
                minute=minute,
                seconds=seconds,
                quiet_seconds=quiet_seconds,
            )
            if isinstance(result["domestic"], dict):
                result["ready_received"] = bool(result["domestic"].get("ready_received"))
                result["ready_failure_reason"] = str(result["domestic"].get("ready_failure_reason") or "")
        result["reply_messages"] = list(reply_sink.messages)
        result["reply_connection_events"] = list(reply_sink.connection_events)
        result["ok"] = bool(login_code == 0 and isinstance(result.get("domestic"), dict) and result["domestic"].get("ok"))
        csv_out_dir = str(getattr(args, "csv_out_dir", "") or "").strip()
        if csv_out_dir:
            result["csv_outputs"] = write_parsed_csvs(Path(csv_out_dir).expanduser(), result)
        return result
    finally:
        try:
            os.chdir(old_cwd)
        except Exception:
            pass
        if dll_dir_handle is not None:
            try:
                dll_dir_handle.close()
            except Exception:
                pass
        try:
            pythoncom_mod.CoUninitialize()
        except Exception:
            pass


def _print_symbol_result(item: dict[str, Any]) -> None:
    request = item.get("request", {})
    summary = item.get("summary", {})
    print(
        f"  {item.get('symbol')}: ok={item.get('ok')} code={request.get('code')} "
        f"callbacks={summary.get('callback_count')} parsed={summary.get('parsed_count')} "
        f"range={summary.get('date_start') or '-'}..{summary.get('date_end') or '-'} "
        f"reason={item.get('failure_reason') or '-'}"
    )
    if summary.get("first_raw"):
        print(f"    first raw: {summary.get('first_raw')}")
    if summary.get("last_raw") and summary.get("last_raw") != summary.get("first_raw"):
        print(f"    last raw: {summary.get('last_raw')}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    credentials = resolve_credentials(args)
    json_out = Path(args.json_out).expanduser() if args.json_out else default_json_output_path(BASE_DIR)
    try:
        result = run_raw_probe(args, credentials)
    except Exception as exc:
        result = {
            "ok": False,
            "started_at": ctm.iso_now(),
            "login_id": ctm.mask_capital_identifier(credentials.login_id),
            "error": str(exc),
        }
        print(f"KLine history probe failed: {exc}", file=sys.stderr)
        write_json_result(json_out, result)
        print(f"JSON written: {json_out}")
        return 1

    print(f"Capital KLine history probe: ok={result.get('ok')}")
    print(f"DLL: {result.get('dll_path')}")
    print(f"Capital log path: {result.get('log_path')}")
    print(f"pythoncom: {result.get('pythoncom', {}).get('file')}")
    set_log_path = result.get("set_log_path") if isinstance(result.get("set_log_path"), dict) else {}
    if set_log_path:
        print(f"set log path: {set_log_path.get('code', '-')} {set_log_path.get('message', set_log_path.get('error', ''))}")
    login = result.get("login") if isinstance(result.get("login"), dict) else {}
    print(f"login: {login.get('method') or '-'} {login.get('code')} {login.get('message')}")
    reply_connect = result.get("reply_connect") if isinstance(result.get("reply_connect"), dict) else {}
    if reply_connect:
        wait = reply_connect.get("wait") if isinstance(reply_connect.get("wait"), dict) else {}
        print(
            "reply connect: "
            f"code={reply_connect.get('code')} "
            f"message={reply_connect.get('message') or reply_connect.get('error') or '-'} "
            f"connected={reply_connect.get('connected')} "
            f"completed={reply_connect.get('completed')} "
            f"elapsed_ms={wait.get('elapsed_ms')} "
            f"events={reply_connect.get('connection_events')}"
        )
    print(f"KLine: symbols={', '.join(result.get('symbols', []))} range={result.get('start_date')}..{result.get('end_date')} minute={result.get('minute')}")
    domestic = result.get("domestic")
    if isinstance(domestic, dict):
        ready_wait = domestic.get("ready_wait") if isinstance(domestic.get("ready_wait"), dict) else {}
        print(
            "ready: "
            f"received={domestic.get('ready_received')} "
            f"reason={domestic.get('ready_failure_reason') or '-'} "
            f"elapsed_ms={ready_wait.get('elapsed_ms')} "
            f"iterations={ready_wait.get('iterations')} "
            f"events={domestic.get('connection_events')}"
        )
        for item in domestic.get("symbols", []):
            _print_symbol_result(item)
    if result.get("csv_outputs"):
        print("CSV outputs:")
        for path in result.get("csv_outputs", []):
            print(f"  {path}")
    write_json_result(json_out, result)
    print(f"JSON written: {json_out}")
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
