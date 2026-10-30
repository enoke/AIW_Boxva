from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable

import capital_trading_monitor as ctm


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PROBE_SECONDS = 15.0
DEFAULT_OS_EXAMPLE_QUOTES = (
    "CME,ES0000",
    "CME,MES0000",
    "CME,NQ0000",
    "CME,MNQ0000",
    "CBOT,YM0000",
    "CBOT,MYM0000",
)


@dataclass
class Credentials:
    login_id: str
    password: str


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Raw Capital SKCOM login and quote probe.",
    )
    parser.add_argument("--api-root", default="", help="Capital API root folder. Defaults to capital_trading/watch_config.json.")
    parser.add_argument("--login-id", default="H124557979", help="Capital login ID. Can also use CAPITAL_LOGIN_ID.")
    parser.add_argument("--password", default="a1a2a3a4a5", help="Capital password. Can also use CAPITAL_PASSWORD.")
    parser.add_argument("--seconds", type=float, default=DEFAULT_PROBE_SECONDS, help="Seconds to wait for ready and quote callbacks.")
    parser.add_argument("--domestic", nargs="*", default=None, help="Domestic symbols, for example: TX00,MTX00")
    parser.add_argument("--oversea", nargs="*", default=None, help="Oversea quote symbols, for example: CME,ES0000 CBOT,YM0000")
    parser.add_argument("--skip-domestic", action="store_true", help="Skip SKQuoteLib domestic quote probe.")
    parser.add_argument("--skip-oversea", action="store_true", help="Skip SKOSQuoteLib oversea quote probe.")
    parser.add_argument("--json-out", default="", help="Optional JSON output path.")
    return parser.parse_args(argv)


def resolve_credentials(
    args: argparse.Namespace,
    *,
    environ: dict[str, str] | None = None,
    input_func: Callable[[str], str] = input,
    getpass_func: Callable[[str], str] = getpass.getpass,
) -> Credentials:
    env = environ if environ is not None else os.environ
    login_id = str(getattr(args, "login_id", "") or env.get("CAPITAL_LOGIN_ID", "")).strip()
    password = str(getattr(args, "password", "") or env.get("CAPITAL_PASSWORD", ""))
    if not login_id:
        login_id = input_func("Capital login ID: ").strip()
    if not password:
        password = getpass_func("Capital password: ")
    return Credentials(login_id=login_id, password=password)


def split_domestic_symbols(values: list[str] | str | None) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        raw_values = [values]
    else:
        raw_values = list(values)
    symbols: list[str] = []
    seen: set[str] = set()
    for value in raw_values:
        for token in re.split(r"[\s,;]+", str(value or "").strip()):
            symbol = token.strip().upper()
            if symbol and symbol not in seen:
                symbols.append(symbol)
                seen.add(symbol)
    return symbols


def split_oversea_symbols(values: list[str] | str | None) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        raw_values = re.split(r"[\s;]+", values.strip())
    else:
        raw_values = []
        for value in values:
            raw_values.extend(re.split(r"[\s;]+", str(value or "").strip()))
    symbols: list[str] = []
    seen: set[str] = set()
    for value in raw_values:
        token = str(value or "").strip().upper().replace(":", ",")
        if not token or "," not in token:
            continue
        exchange, symbol = [item.strip() for item in token.split(",", 1)]
        if not exchange or not symbol:
            continue
        normalized = f"{exchange},{symbol}"
        if normalized not in seen:
            symbols.append(normalized)
            seen.add(normalized)
    return symbols


def build_domestic_probe_symbols(
    products: list[ctm.CapitalProductConfig],
    override: list[str] | str | None = None,
) -> list[str]:
    override_symbols = split_domestic_symbols(override)
    if override_symbols:
        return override_symbols
    symbols: list[str] = []
    seen: set[str] = set()

    def add(value: Any) -> None:
        symbol = str(value or "").strip().upper()
        if symbol and symbol not in seen:
            symbols.append(symbol)
            seen.add(symbol)

    for product in products:
        if product.market_type != ctm.MARKET_DOMESTIC_FUTURE:
            continue
        for value in (product.quote_symbol, product.capital_symbol, product.product):
            add(value)
        for value in ctm.capital_quote_symbol_variants(product):
            add(value)
    add("TX00")
    add("MTX00")
    add("TMF00")
    return symbols


def _root_symbol(symbol: str) -> str:
    match = re.match(r"([A-Z0-9]+?)(?:20\d{4}|\d{4}|[FGHJKMNQUVXZ]\d{1,4})?$", symbol.upper())
    return (match.group(1) if match else symbol.upper()).strip()


def build_oversea_probe_symbols(
    products: list[ctm.CapitalProductConfig],
    override: list[str] | str | None = None,
) -> list[str]:
    override_symbols = split_oversea_symbols(override)
    if override_symbols:
        return override_symbols
    symbols: list[str] = []
    seen: set[str] = set()

    def add(value: Any) -> None:
        token = str(value or "").strip().upper().replace(":", ",")
        if not token or "," not in token:
            return
        exchange, symbol = [item.strip() for item in token.split(",", 1)]
        if not exchange or not symbol:
            return
        normalized = f"{exchange},{symbol}"
        if normalized not in seen:
            symbols.append(normalized)
            seen.add(normalized)

    for product in products:
        if product.market_type == ctm.MARKET_DOMESTIC_FUTURE:
            continue
        exchange = (product.quote_exchange_no or product.exchange_no or "").strip().upper()
        symbol = (product.quote_symbol or product.capital_symbol or "").strip().upper()
        if exchange and symbol:
            add(f"{exchange},{symbol}")
            root = _root_symbol(product.capital_symbol or symbol)
            if root:
                add(f"{exchange},{root}0000")
    for value in DEFAULT_OS_EXAMPLE_QUOTES:
        add(value)
    return symbols


def _return_code(raw: Any) -> int:
    return ctm._quote_request_return_code(raw)


def _message(center: Any, code: int | None) -> str:
    if code is None:
        return ""
    getter = getattr(center, "SKCenterLib_GetReturnCodeMessage", None)
    if callable(getter):
        try:
            return str(getter(int(code)) or "")
        except Exception:
            pass
    return ctm.capital_return_code_message(int(code))


def _scaled(value: Any, decimal: Any = 0) -> float | None:
    return ctm._scaled_quote_value(value, decimal)


def _safe_raw(raw: Any) -> str:
    text = repr(raw)
    return text if len(text) <= 240 else text[:237] + "..."


def _extract_struct_from_raw(raw: Any, fallback: Any) -> Any:
    if isinstance(raw, (tuple, list)):
        for item in raw:
            if hasattr(item, "bstrStockNo") or hasattr(item, "nClose"):
                return item
    return fallback


class ReplyEventSink:
    def __init__(self, login_id: str = "") -> None:
        self.login_id = login_id
        self.messages: list[dict[str, str]] = []

    def OnReplyMessage(self, bstrUserID, bstrMessage):  # noqa: N802
        self.messages.append(
            {
                "login_id": ctm.mask_capital_identifier(bstrUserID or self.login_id),
                "message": str(bstrMessage or "").strip(),
            }
        )
        return -1


class DomesticQuoteEventSink:
    def __init__(self, sk: Any, quote: Any) -> None:
        self.sk = sk
        self.quote = quote
        self.connection_events: list[dict[str, int]] = []
        self.ready = False
        self.quotes: list[dict[str, Any]] = []
        self.ticks: list[dict[str, Any]] = []

    def OnConnection(self, nKind, nCode):  # noqa: N802
        kind = _return_code(nKind)
        code = _return_code(nCode)
        self.connection_events.append({"kind": kind, "code": code})
        self.connection_events = self.connection_events[-100:]
        if kind == ctm.CAPITAL_QUOTE_READY_CODE and code == 0:
            self.ready = True
        elif kind in {ctm.CAPITAL_QUOTE_DISCONNECT_CODE, ctm.CAPITAL_QUOTE_CONNECTION_ERROR_CODE} or code != 0:
            self.ready = False

    def OnNotifyQuoteLONG(self, sMarketNo, nIndex):  # noqa: N802
        self._record_quote(sMarketNo, nIndex)

    def OnNotifyQuote(self, sMarketNo, nIndex):  # noqa: N802
        self._record_quote(sMarketNo, nIndex)

    def OnNotifyTicksLONG(self, sMarketNo, nIndex, nPtr, nDate, nTimehms, nTimemillismicros, nBid, nAsk, nClose, nQty, nSimulate):  # noqa: N802
        quote = self._record_quote(sMarketNo, nIndex, close_hint=nClose)
        self.ticks.append(
            {
                "market_no": str(sMarketNo),
                "index": _return_code(nIndex),
                "ptr": _return_code(nPtr),
                "date": _return_code(nDate),
                "time": _return_code(nTimehms),
                "close": _scaled(nClose, quote.get("decimal", 0) if quote else 0),
                "qty": _return_code(nQty),
                "symbol": quote.get("symbol", "") if quote else "",
            }
        )
        self.ticks = self.ticks[-500:]

    def _record_quote(self, market_no: Any, stock_index: Any, close_hint: Any = None) -> dict[str, Any] | None:
        try:
            factory = getattr(self.sk, "SKSTOCKLONG", None)
            getter = getattr(self.quote, "SKQuoteLib_GetStockByIndexLONG", None)
            if not callable(factory) or not callable(getter):
                return None
            stock = factory()
            raw = getter(market_no, stock_index, stock)
            code = _return_code(raw)
            stock = _extract_struct_from_raw(raw, stock)
            decimal = _return_code(getattr(stock, "sDecimal", 0))
            price = _scaled(getattr(stock, "nClose", close_hint), decimal)
            item = {
                "market_no": str(market_no),
                "index": _return_code(stock_index),
                "code": code,
                "symbol": str(getattr(stock, "bstrStockNo", "") or "").strip(),
                "name": str(getattr(stock, "bstrStockName", "") or "").strip(),
                "price": price,
                "high": _scaled(getattr(stock, "nHigh", None), decimal),
                "low": _scaled(getattr(stock, "nLow", None), decimal),
                "qty": _return_code(getattr(stock, "nTickQty", 0)),
                "decimal": decimal,
            }
            self.quotes.append(item)
            self.quotes = self.quotes[-500:]
            return item
        except Exception as exc:
            self.quotes.append({"error": str(exc), "market_no": str(market_no), "index": _return_code(stock_index)})
            self.quotes = self.quotes[-500:]
            return None


class OverseaQuoteEventSink:
    def __init__(self, sk: Any, quote: Any) -> None:
        self.sk = sk
        self.quote = quote
        self.connection_events: list[dict[str, int]] = []
        self.ready = False
        self.products: list[str] = []
        self.quotes: list[dict[str, Any]] = []
        self.ticks: list[dict[str, Any]] = []

    def OnConnect(self, nKind, nCode):  # noqa: N802
        kind = _return_code(nKind)
        code = _return_code(nCode)
        self.connection_events.append({"kind": kind, "code": code})
        self.connection_events = self.connection_events[-100:]
        if kind == ctm.CAPITAL_OS_QUOTE_READY_CODE and code == 0:
            self.ready = True
        elif kind in {ctm.CAPITAL_QUOTE_DISCONNECT_CODE, ctm.CAPITAL_QUOTE_CONNECTION_ERROR_CODE} or code != 0:
            self.ready = False

    def OnOverseaProductsDetail(self, bstrValue):  # noqa: N802
        raw = str(bstrValue or "").strip()
        self.products.append(raw)
        self.products = self.products[-2000:]

    def OnNotifyQuoteLONG(self, nIndex):  # noqa: N802
        self._record_quote(nIndex)

    def OnNotifyQuote(self, nIndex):  # noqa: N802
        self._record_quote(nIndex)

    def OnNotifyTicksNineDigitLONG(self, nIndex, nPtr, nDate, nTime, nClose, nQty):  # noqa: N802
        quote = self._record_quote_9(nIndex, close_hint=nClose)
        self._record_tick(nIndex, nPtr, nDate, nTime, nClose, nQty, quote)

    def OnNotifyHistoryTicksNineDigitLONG(self, nIndex, nPtr, nDate, nTime, nClose, nQty):  # noqa: N802
        quote = self._record_quote_9(nIndex, close_hint=nClose)
        self._record_tick(nIndex, nPtr, nDate, nTime, nClose, nQty, quote, history=True)

    def _record_tick(self, nIndex: Any, nPtr: Any, nDate: Any, nTime: Any, nClose: Any, nQty: Any, quote: dict[str, Any] | None, *, history: bool = False) -> None:
        decimal = quote.get("decimal", 0) if quote else 0
        self.ticks.append(
            {
                "history": bool(history),
                "index": _return_code(nIndex),
                "ptr": _return_code(nPtr),
                "date": _return_code(nDate),
                "time": _return_code(nTime),
                "close": _scaled(nClose, decimal),
                "qty": _return_code(nQty),
                "exchange": quote.get("exchange", "") if quote else "",
                "symbol": quote.get("symbol", "") if quote else "",
            }
        )
        self.ticks = self.ticks[-1000:]

    def _record_quote(self, stock_index: Any) -> dict[str, Any] | None:
        factory = getattr(self.sk, "SKFOREIGNLONG", None)
        getter = getattr(self.quote, "SKOSQuoteLib_GetStockByIndexLONG", None)
        return self._record_quote_with_factory(factory, getter, stock_index)

    def _record_quote_9(self, stock_index: Any, close_hint: Any = None) -> dict[str, Any] | None:
        factory = getattr(self.sk, "SKFOREIGN_9LONG", None)
        getter = getattr(self.quote, "SKOSQuoteLib_GetStockByIndexNineDigitLONG", None)
        return self._record_quote_with_factory(factory, getter, stock_index, close_hint=close_hint)

    def _record_quote_with_factory(self, factory: Any, getter: Any, stock_index: Any, close_hint: Any = None) -> dict[str, Any] | None:
        try:
            if not callable(factory) or not callable(getter):
                return None
            stock = factory()
            raw = getter(stock_index, stock)
            code = _return_code(raw)
            stock = _extract_struct_from_raw(raw, stock)
            decimal = _return_code(getattr(stock, "sDecimal", 0))
            price = _scaled(getattr(stock, "nClose", close_hint), decimal)
            item = {
                "index": _return_code(stock_index),
                "code": code,
                "exchange": str(getattr(stock, "bstrExchangeNo", "") or "").strip(),
                "symbol": str(getattr(stock, "bstrStockNo", "") or "").strip(),
                "price": price,
                "high": _scaled(getattr(stock, "nHigh", None), decimal),
                "low": _scaled(getattr(stock, "nLow", None), decimal),
                "qty": _return_code(getattr(stock, "nTickQty", 0)),
                "decimal": decimal,
            }
            self.quotes.append(item)
            self.quotes = self.quotes[-1000:]
            return item
        except Exception as exc:
            self.quotes.append({"error": str(exc), "index": _return_code(stock_index)})
            self.quotes = self.quotes[-1000:]
            return None


def pump_wait(pythoncom_mod: Any, seconds: float, predicate: Callable[[], bool] | None = None, interval: float = 0.05) -> dict[str, Any]:
    started = time.monotonic()
    iterations = 0
    errors: list[str] = []
    timeout = max(0.0, float(seconds or 0.0))
    deadline = started + timeout
    pump = getattr(pythoncom_mod, "PumpWaitingMessages", None)
    while True:
        iterations += 1
        if callable(pump):
            try:
                pump()
            except Exception as exc:
                errors.append(str(exc))
        if predicate is not None and predicate():
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(max(0.0, min(interval, deadline - time.monotonic())))
    return {
        "elapsed_ms": int(round((time.monotonic() - started) * 1000)),
        "iterations": iterations,
        "errors": errors[-10:],
        "ready": bool(predicate()) if predicate is not None else None,
    }


def enter_domestic_monitor(quote: Any, center: Any) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    for method_name in ("SKQuoteLib_EnterMonitor", "SKQuoteLib_EnterMonitorLONG"):
        method = getattr(quote, method_name, None)
        if not callable(method):
            attempts.append({"method": method_name, "ok": False, "error": "unavailable"})
            continue
        try:
            raw = method()
            code = _return_code(raw)
            attempts.append({"method": method_name, "ok": code == 0, "code": code, "message": _message(center, code), "raw": _safe_raw(raw)})
            if code == 0:
                return {"ok": True, "method": method_name, "code": code, "attempts": attempts}
        except Exception as exc:
            attempts.append({"method": method_name, "ok": False, "error": str(exc)})
    code = next((item.get("code") for item in reversed(attempts) if "code" in item), None)
    return {"ok": False, "method": "", "code": code, "attempts": attempts}


def request_domestic_symbol(quote: Any, center: Any, symbol: str) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    request_ticks = getattr(quote, "SKQuoteLib_RequestTicks", None)
    if callable(request_ticks):
        for page_no in (0, 1):
            try:
                raw = request_ticks(page_no, symbol)
                code = _return_code(raw)
                attempts.append({
                    "method": "SKQuoteLib_RequestTicks",
                    "page_no": page_no,
                    "code": code,
                    "message": _message(center, code),
                    "raw": _safe_raw(raw),
                    "flow": "stock-trader-main" if page_no == 0 else "fallback",
                })
            except Exception as exc:
                attempts.append({
                    "method": "SKQuoteLib_RequestTicks",
                    "page_no": page_no,
                    "error": str(exc),
                    "flow": "stock-trader-main" if page_no == 0 else "fallback",
                })
    else:
        attempts.append({"method": "SKQuoteLib_RequestTicks", "ok": False, "error": "unavailable"})
    request_stocks = getattr(quote, "SKQuoteLib_RequestStocks", None)
    if callable(request_stocks):
        try:
            raw = request_stocks(1, symbol)
            code = _return_code(raw)
            attempts.append({"method": "SKQuoteLib_RequestStocks", "page_no": 1, "code": code, "message": _message(center, code), "raw": _safe_raw(raw)})
        except Exception as exc:
            attempts.append({"method": "SKQuoteLib_RequestStocks", "page_no": 1, "error": str(exc)})
    else:
        attempts.append({"method": "SKQuoteLib_RequestStocks", "ok": False, "error": "unavailable"})
    return {"symbol": symbol, "attempts": attempts, "requested": any(item.get("code") == 0 for item in attempts)}


def request_oversea_symbol(os_quote: Any, center: Any, request_value: str) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    request_ticks = getattr(os_quote, "SKOSQuoteLib_RequestTicks", None)
    if callable(request_ticks):
        try:
            raw = request_ticks(0, request_value)
            code = _return_code(raw)
            attempts.append({"method": "SKOSQuoteLib_RequestTicks", "page_no": 0, "code": code, "message": _message(center, code), "raw": _safe_raw(raw)})
        except Exception as exc:
            attempts.append({"method": "SKOSQuoteLib_RequestTicks", "page_no": 0, "error": str(exc)})
    else:
        attempts.append({"method": "SKOSQuoteLib_RequestTicks", "ok": False, "error": "unavailable"})
    return {"symbol": request_value, "attempts": attempts, "requested": any(item.get("code") == 0 for item in attempts)}


def run_domestic_quote_probe(
    *,
    quote: Any,
    center: Any,
    sink: DomesticQuoteEventSink,
    pythoncom_mod: Any,
    symbols: list[str],
    seconds: float,
) -> dict[str, Any]:
    enter = enter_domestic_monitor(quote, center)
    ready_wait: dict[str, Any] = {"ready": False, "iterations": 0, "elapsed_ms": 0, "errors": []}
    symbol_results: list[dict[str, Any]] = []
    if enter.get("ok"):
        ready_wait = pump_wait(pythoncom_mod, seconds, lambda: bool(sink.ready))
        for symbol in symbols:
            symbol_results.append(request_domestic_symbol(quote, center, symbol))
        pump_wait(pythoncom_mod, seconds)
    return {
        "ok": bool(enter.get("ok") and sink.ready and (sink.quotes or sink.ticks)),
        "flow": "stock-trader-main EnterMonitor + RequestTicks(0)",
        "enter": enter,
        "ready_wait": ready_wait,
        "connection_events": list(sink.connection_events),
        "symbols": symbol_results,
        "quotes": list(sink.quotes),
        "ticks": list(sink.ticks),
    }


def run_oversea_quote_probe(
    *,
    os_quote: Any,
    center: Any,
    sink: OverseaQuoteEventSink,
    pythoncom_mod: Any,
    symbols: list[str],
    seconds: float,
) -> dict[str, Any]:
    initialize_raw = os_quote.SKOSQuoteLib_Initialize()
    initialize_code = _return_code(initialize_raw)
    leave = getattr(os_quote, "SKOSQuoteLib_LeaveMonitor", None)
    leave_code = None
    if callable(leave):
        leave_code = _return_code(leave())
    enter_raw = os_quote.SKOSQuoteLib_EnterMonitorLONG()
    enter_code = _return_code(enter_raw)
    ready_wait: dict[str, Any] = {"ready": False, "iterations": 0, "elapsed_ms": 0, "errors": []}
    symbol_results: list[dict[str, Any]] = []
    if initialize_code == 0 and enter_code == 0:
        ready_wait = pump_wait(pythoncom_mod, seconds, lambda: bool(sink.ready))
        for symbol in symbols:
            symbol_results.append(request_oversea_symbol(os_quote, center, symbol))
        pump_wait(pythoncom_mod, seconds)
    return {
        "ok": bool(initialize_code == 0 and enter_code == 0 and sink.ready and (sink.quotes or sink.ticks)),
        "initialize": {"code": initialize_code, "message": _message(center, initialize_code), "raw": _safe_raw(initialize_raw)},
        "leave": {"code": leave_code, "message": _message(center, leave_code) if leave_code is not None else ""},
        "enter": {"code": enter_code, "message": _message(center, enter_code), "raw": _safe_raw(enter_raw)},
        "ready_wait": ready_wait,
        "connection_events": list(sink.connection_events),
        "symbols": symbol_results,
        "quotes": list(sink.quotes),
        "ticks": list(sink.ticks),
    }


def default_json_output_path(base_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return base_dir / ctm.CAPITAL_DATA_DIR_NAME / ctm.CAPITAL_LOG_DIR_NAME / f"capital_quote_login_probe_{stamp}.json"


def write_json_result(path: Path, result: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _print_attempts(title: str, result: dict[str, Any]) -> None:
    print(title)
    for item in result.get("symbols", []):
        attempts = "; ".join(
            f"{attempt.get('method')}[{attempt.get('page_no', '-')}]={attempt.get('code', attempt.get('error', ''))}"
            f"{'/' + str(attempt.get('flow')) if attempt.get('flow') else ''}"
            for attempt in item.get("attempts", [])
        )
        print(f"  {item.get('symbol')}: requested={item.get('requested')} | {attempts}")
    quote = next((item for item in result.get("quotes", []) if item.get("price") is not None), None)
    tick = next((item for item in result.get("ticks", []) if item.get("close") is not None), None)
    if quote:
        print(f"  first quote: {quote.get('exchange', quote.get('market_no', ''))} {quote.get('symbol')} price={quote.get('price')}")
    if tick:
        print(f"  first tick: {tick.get('exchange', tick.get('market_no', ''))} {tick.get('symbol')} close={tick.get('close')} qty={tick.get('qty')}")


def run_raw_probe(args: argparse.Namespace, credentials: Credentials) -> dict[str, Any]:
    config = ctm.load_watch_config(BASE_DIR)
    api_root = Path(str(args.api_root or config.capital_api_root or ctm.DEFAULT_CAPITAL_API_ROOT)).expanduser()
    products = list(config.products)
    domestic_symbols = build_domestic_probe_symbols(products, args.domestic)
    oversea_symbols = build_oversea_probe_symbols(products, args.oversea)
    seconds = max(0.1, float(args.seconds or DEFAULT_PROBE_SECONDS))

    pythoncom_mod = __import__("pythoncom")
    import comtypes.client as cc

    assets = ctm._capital_api_assets(api_root)
    dll_path = assets.get("dll_path")
    if dll_path is None:
        raise FileNotFoundError(f"SKCOM.dll not found under {api_root}")
    dll_path = Path(dll_path)

    result: dict[str, Any] = {
        "ok": False,
        "started_at": ctm.iso_now(),
        "api_root": str(api_root),
        "dll_path": str(dll_path),
        "pythoncom": {
            "file": str(getattr(pythoncom_mod, "__file__", "") or ""),
        },
        "login_id": ctm.mask_capital_identifier(credentials.login_id),
        "domestic_symbols": domestic_symbols,
        "oversea_symbols": oversea_symbols,
        "login": {},
        "domestic": None,
        "oversea": None,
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
        os_quote = None
        if hasattr(sk, "SKOSQuoteLib") and hasattr(sk, "ISKOSQuoteLib"):
            os_quote = cc.CreateObject(sk.SKOSQuoteLib, interface=sk.ISKOSQuoteLib)
        reply = cc.CreateObject(sk.SKReplyLib, interface=sk.ISKReplyLib)

        domestic_sink = DomesticQuoteEventSink(sk, quote)
        reply_sink = ReplyEventSink(credentials.login_id)
        quote_handler = cc.GetEvents(quote, domestic_sink)
        reply_handler = cc.GetEvents(reply, reply_sink)
        os_sink = None
        os_handler = None
        if os_quote is not None:
            os_sink = OverseaQuoteEventSink(sk, os_quote)
            os_handler = cc.GetEvents(os_quote, os_sink)
        _ = (quote_handler, reply_handler, os_handler)

        login_raw = center.SKCenterLib_Login(credentials.login_id, credentials.password)
        login_code = _return_code(login_raw)
        result["login"] = {"code": login_code, "message": _message(center, login_code), "raw": _safe_raw(login_raw)}
        pump_wait(pythoncom_mod, 0.5)

        if login_code == 0 and not args.skip_domestic:
            result["domestic"] = run_domestic_quote_probe(
                quote=quote,
                center=center,
                sink=domestic_sink,
                pythoncom_mod=pythoncom_mod,
                symbols=domestic_symbols,
                seconds=seconds,
            )
        if login_code == 0 and not args.skip_oversea and os_quote is not None and os_sink is not None:
            result["oversea"] = run_oversea_quote_probe(
                os_quote=os_quote,
                center=center,
                sink=os_sink,
                pythoncom_mod=pythoncom_mod,
                symbols=oversea_symbols,
                seconds=seconds,
            )
        result["reply_messages"] = list(reply_sink.messages)
        result["ok"] = bool(
            login_code == 0
            and (args.skip_domestic or (isinstance(result.get("domestic"), dict) and result["domestic"].get("ok")))
            and (args.skip_oversea or os_quote is None or (isinstance(result.get("oversea"), dict) and result["oversea"].get("ok")))
        )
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
        print(f"Probe failed: {exc}", file=sys.stderr)
        write_json_result(json_out, result)
        print(f"JSON written: {json_out}")
        return 1

    print(f"Capital quote login probe: ok={result.get('ok')}")
    print(f"DLL: {result.get('dll_path')}")
    print(f"pythoncom: {result.get('pythoncom', {}).get('file')}")
    print(f"login: {result.get('login', {}).get('code')} {result.get('login', {}).get('message')}")
    if isinstance(result.get("domestic"), dict):
        domestic = result["domestic"]
        print(f"domestic ready events: {domestic.get('connection_events')}")
        _print_attempts("domestic attempts (stock-trader-main RequestTicks(0) flow):", domestic)
    if isinstance(result.get("oversea"), dict):
        oversea = result["oversea"]
        print(f"oversea ready events: {oversea.get('connection_events')}")
        _print_attempts("oversea attempts:", oversea)
    write_json_result(json_out, result)
    print(f"JSON written: {json_out}")
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
