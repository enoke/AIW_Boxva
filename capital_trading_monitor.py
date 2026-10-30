from __future__ import annotations

import ctypes
import csv
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import importlib.util
import json
import logging
import math
import os
import platform
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pandas as pd


DEFAULT_CAPITAL_API_ROOT = Path(
    r"C:\Users\enoke\Desktop\Program\active_full_20260605_2152\CapitalAPI_2.13.58\CapitalAPI_2.13.58"
)
CONFIG_DIR_NAME = "capital_trading"
CAPITAL_DATA_DIR_NAME = "capital"
CAPITAL_H1K_DIR_NAME = "H1K"
CAPITAL_LOG_DIR_NAME = "logs"
CAPITAL_ORDER_DIR_NAME = "orders"
SMART_AUDIT_DIR_NAME = "smart_audit"
SMART_H1K_DIR_NAME = "smart_h1k"
WATCH_CONFIG_FILENAME = "watch_config.json"
PAPER_TRADES_FILENAME = "paper_trades.csv"
LIVE_ORDERS_FILENAME = "live_orders.csv"
CAPITAL_FLOW_EVENTS_FILENAME = "capital_flow_events.csv"
SMART_EXIT_EVENTS_FILENAME = "smart_exit_events.csv"
SMART_ENTRY_EVENTS_FILENAME = "smart_entry_events.csv"
VIRTUAL_ORDERS_FILENAME = "virtual_orders.csv"
VIRTUAL_SMART_EXIT_EVENTS_FILENAME = "virtual_smart_exit_events.csv"
CAPITAL_ACCOUNT_TYPES = ("TS", "OS", "TF", "OF")
CAPITAL_AUTHORITY_FORMAL = 0
CAPITAL_ACCOUNT_TIMEOUT_SECONDS = 5.0
SMART_QUOTE_FUTURE_TOLERANCE_SECONDS = 2.0
DEFAULT_FUTU_OPEND_HOST = "127.0.0.1"
DEFAULT_FUTU_OPEND_PORT = 11111
CAPITAL_RETURN_CODE_HINTS = {
    321: (
        "321: Capital API verification / test may be incomplete. "
        "Complete the API verification step in Capital's download area before logging in."
    ),
    600: "600: certificate verification failed. Confirm a valid Capital order certificate is installed.",
    602: (
        "602: likely certificate / two-factor login check failed. Confirm a valid Capital order certificate is installed, "
        "and for AP/APH accounts generate the two-factor key with CustCertID before login."
    ),
    604: "604: certificate expired or revoked. Apply for or renew the certificate in Capital's certificate area.",
    1038: "1038: certificate has not been verified. Run SKOrderLib.ReadCertByID before sending live orders.",
    1045: "1045: certificate not found. Import the Capital order certificate into IE / Windows certificates first.",
    1103: "1103: AP/APH GenerateKeyCert failed or was not executed before login.",
    1129: "1129: login failed and is cooling down. Wait at least five seconds before retrying.",
    2005: "2005: certificate already verified. No need to run ReadCertByID again.",
    2017: "2017: register SKReplyLib OnReplyMessage before login.",
    2018: "2018: API order agreement is not signed or cannot be checked; accounts may not be returned.",
    2028: "2028: this identity should not run GenerateKeyCert; use normal login.",
    9997: "9997: login failed five times. Restart the API process before retrying.",
}

SIDE_LONG = "long"
SIDE_SHORT = "short"
STATUS_WATCHING = "watching"
STATUS_OPEN = "open"
STATUS_CLOSED = "closed"
STATUS_DISABLED = "disabled"
STATUS_ERROR = "error"
SMART_STATUS_IDLE = "idle"
SMART_STATUS_ARMED = "armed"
SMART_STATUS_TRIGGERED = "triggered"
SMART_STATUS_CLOSED = "closed"
SMART_STATUS_ERROR = "error"
SMART_STATUS_EXPIRED = "expired"
SMART_ENTRY_TRIGGER_BREAKOUT = "BREAKOUT"
SMART_ENTRY_TRIGGER_BREAKDOWN = "BREAKDOWN"
SMART_EXIT_INTERVAL_SECONDS = (1, 5, 10, 20, 60, 600)
DEFAULT_SMART_EXIT_INTERVAL_SECONDS = 600
SMART_TRIGGER_TIME_CLOSE = "TIME_CLOSE"
SMART_TRIGGER_TIME_EXPIRED = "TIME_EXPIRED"
SMART_TIME_WINDOW_BEFORE = "before"
SMART_TIME_WINDOW_ACTIVE = "active"
SMART_TIME_WINDOW_EXPIRED = "expired"
SMART_QUOTE_SOURCE_CAPITAL = "capital_quote"
SMART_QUOTE_SOURCE_YAHOO = "yahoo"
SMART_QUOTE_SOURCE_FUTU = "futu"
SMART_QUOTE_SOURCES = (SMART_QUOTE_SOURCE_CAPITAL, SMART_QUOTE_SOURCE_YAHOO, SMART_QUOTE_SOURCE_FUTU)
MARKET_DOMESTIC_FUTURE = "domestic_future"
MARKET_OVERSEA_FUTURE = "oversea_future"
DISABLED_CAPITAL_PRODUCT_KEYS = {"TW"}
DEFAULT_CAPITAL_PRODUCT_NAME = "SP"
DEFAULT_CAPITAL_H1_PRODUCT = "ES=F"
DEFAULT_CAPITAL_SYMBOL = "ES"
DEFAULT_CAPITAL_MARKET_TYPE = MARKET_OVERSEA_FUTURE
DEFAULT_CAPITAL_EXCHANGE = "CME"
CAPITAL_QUOTE_READY_CODE = 3003
CAPITAL_OS_QUOTE_READY_CODE = 3001
CAPITAL_QUOTE_DISCONNECT_CODE = 3002
CAPITAL_QUOTE_CONNECTION_ERROR_CODE = 3021
CAPITAL_QUOTE_PERMISSION_CODE = 3031
CAPITAL_QUOTE_STOCK_MARKET_NOS = (2, 9, 3, 10)
CAPITAL_QUOTE_PROBE_TIMEOUT_SECONDS = 5.0
CAPITAL_QUOTE_READY_TIMEOUT_SECONDS = 10.0
CAPITAL_QUOTE_RETRY_COOLDOWN_SECONDS = 30.0
DEFAULT_CAPITAL_OS_SETTLE_YM = "202609"
PRICE_TYPE_MKT = "MKT"
PRICE_TYPE_LMT = "LMT"
CAPITAL_EXCHANGE_OPTIONS_BY_PRODUCT = {
    "SP": ("CME",),
    "NAS": ("CME",),
    "RUS": ("CME",),
    "NIP": ("CME",),
    "EN": ("CME",),
    "EU": ("CME",),
    "JP": ("CME",),
    "CAD": ("CME",),
    "MSP": ("CME",),
    "MNQ": ("CME",),
    "MRU": ("CME",),
    "DOW": ("CBOT",),
    "MDW": ("CBOT",),
    "OIL": ("NYMEX",),
    "GOLD": ("COMEX",),
    "USI": ("ICE",),
}
CAPITAL_OS_EXAMPLE_QUOTE_ROOTS_BY_PRODUCT = {
    "SP": ("ES",),
    "MSP": ("MES",),
    "NAS": ("NQ",),
    "MNQ": ("MNQ",),
    "DOW": ("YM",),
    "MDW": ("MYM",),
    "RUS": ("RTY",),
    "MRU": ("M2K",),
    "OIL": ("CL",),
    "GOLD": ("GC",),
}
CAPITAL_SIGNAL_PRODUCT_BY_PRODUCT = {
    "SP": "SP",
    "MSP": "SP",
    "NAS": "NAS",
    "MNQ": "NAS",
    "DOW": "DOW",
    "MDW": "DOW",
    "RUS": "RUS",
    "MRU": "RUS",
}
CAPITAL_SIGNAL_ROOT_BY_ROOT = {
    "ES": "ES",
    "MES": "ES",
    "NQ": "NQ",
    "MNQ": "NQ",
    "YM": "YM",
    "MYM": "YM",
    "RTY": "RTY",
    "M2K": "RTY",
}
CAPITAL_MICRO_PRODUCT_BY_SIGNAL_PRODUCT = {
    "SP": "MSP",
    "NAS": "MNQ",
    "DOW": "MDW",
    "RUS": "MRU",
}
CAPITAL_MICRO_ROOT_BY_SIGNAL_ROOT = {
    "ES": "MES",
    "NQ": "MNQ",
    "YM": "MYM",
    "RTY": "M2K",
}
CAPITAL_OS_EXAMPLE_QUOTE_EXCHANGE_BY_ROOT = {
    "ES": "CME",
    "MES": "CME",
    "NQ": "CME",
    "MNQ": "CME",
    "YM": "CBOT",
    "MYM": "CBOT",
    "RTY": "CME",
    "M2K": "CME",
    "CL": "NYMEX",
    "GC": "COMEX",
    "NIY": "CME",
    "6B": "CME",
    "6E": "CME",
    "6J": "CME",
    "6C": "CME",
    "DX": "ICE",
}
CAPITAL_OS_FUTURES_MONTH_CODES = "FGHJKMNQUVXZ"

LIVE_ORDER_COLUMNS = [
    "submitted_at",
    "product",
    "market_type",
    "account_type",
    "account",
    "symbol",
    "exchange_no",
    "settle_ym",
    "side",
    "qty",
    "price_type",
    "price",
    "trade_type",
    "day_trade",
    "new_close",
    "reserved",
    "return_code",
    "return_message",
    "order_message",
]

CAPITAL_FLOW_EVENT_COLUMNS = [
    "event_time",
    "flow_id",
    "source",
    "stage",
    "status",
    "product",
    "market_type",
    "signal_product",
    "quote_symbol",
    "account_type",
    "account",
    "symbol",
    "exchange_no",
    "settle_ym",
    "side",
    "qty",
    "price_type",
    "new_close",
    "request_id",
    "rule_id",
    "elapsed_ms",
    "return_code",
    "message",
    "details_json",
]

PAPER_TRADE_COLUMNS = [
    "watch_id",
    "product",
    "side",
    "qty",
    "entry_time",
    "entry_price",
    "exit_time",
    "exit_price",
    "exit_reason",
    "pnl_points",
]

SMART_EXIT_EVENT_COLUMNS = [
    "event_time",
    "smart_exit_id",
    "product",
    "market_type",
    "account_type",
    "account",
    "symbol",
    "exchange_no",
    "settle_ym",
    "position_side",
    "qty",
    "tp_price",
    "sl_price",
    "trigger_reason",
    "trigger_bar_time",
    "trigger_price",
    "real_trade",
    "sent_live_order",
    "return_code",
    "return_message",
    "order_message",
]

SMART_ENTRY_EVENT_COLUMNS = [
    "event_time",
    "smart_entry_id",
    "product",
    "market_type",
    "account_type",
    "account",
    "symbol",
    "exchange_no",
    "settle_ym",
    "entry_side",
    "qty",
    "breakout_price",
    "breakdown_price",
    "trigger_reason",
    "trigger_bar_time",
    "trigger_price",
    "real_trade",
    "sent_live_order",
    "return_code",
    "return_message",
    "order_message",
]

SMART_ORDER_H1K_COLUMNS = [
    "Date",
    "Open",
    "High",
    "Low",
    "Close",
    "Volume",
    "Complete",
    "Source",
    "QuoteSymbol",
    "FirstQuoteTime",
    "LastQuoteTime",
]

SMART_ORDER_H1_AUDIT_COLUMNS = [
    "observed_at",
    "order_kind",
    "order_id",
    "order_product",
    "signal_product",
    "quote_symbol",
    "bar_time",
    "bar_status",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "quote_price",
    "quote_time",
    "quote_source",
    "evaluation_now",
    "last_checked_before",
    "last_checked_after",
    "decision",
    "decision_detail",
    "rule_status",
]

SMART_ORDER_AUDIT_EVENT_COLUMNS = [
    "event_id",
    "event_time",
    "order_kind",
    "order_id",
    "order_product",
    "signal_product",
    "event",
    "bar_time",
    "price",
    "rule_status",
    "decision",
    "message",
    "return_code",
]

_SMART_AUDIT_LOCK = threading.Lock()
_CAPITAL_FLOW_LOCK = threading.Lock()

VIRTUAL_ORDER_COLUMNS = [
    "submitted_at",
    "mode",
    "product",
    "market_type",
    "symbol",
    "exchange_no",
    "settle_ym",
    "side",
    "qty",
    "price_type",
    "price",
    "trade_type",
    "day_trade",
    "new_close",
    "reserved",
    "fill_status",
    "fill_price",
    "fill_source",
    "message",
]

VIRTUAL_SMART_EXIT_EVENT_COLUMNS = [
    *SMART_EXIT_EVENT_COLUMNS,
    "mode",
    "fill_status",
    "fill_price",
    "fill_source",
]

LATEST_H1_COLUMNS = [
    "watch_id",
    "product",
    "side",
    "h1_time",
    "open",
    "high",
    "low",
    "close",
    "entry_gap",
    "tp_gap",
    "sl_gap",
    "status",
]


@dataclass
class CapitalProductConfig:
    product: str = DEFAULT_CAPITAL_PRODUCT_NAME
    h1_product: str = DEFAULT_CAPITAL_H1_PRODUCT
    capital_symbol: str = DEFAULT_CAPITAL_SYMBOL
    settle_ym: str = ""
    default_qty: int = 1
    market_type: str = DEFAULT_CAPITAL_MARKET_TYPE
    exchange_no: str = DEFAULT_CAPITAL_EXCHANGE
    quote_symbol: str = ""
    quote_exchange_no: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalProductConfig":
        product = str(payload.get("product", DEFAULT_CAPITAL_PRODUCT_NAME)).strip() or DEFAULT_CAPITAL_PRODUCT_NAME
        market_type = str(payload.get("market_type", "")).strip().lower()
        if market_type not in {MARKET_DOMESTIC_FUTURE, MARKET_OVERSEA_FUTURE}:
            market_type = MARKET_DOMESTIC_FUTURE if product.upper() == "TW" else MARKET_OVERSEA_FUTURE
        capital_symbol = str(payload.get("capital_symbol", DEFAULT_CAPITAL_SYMBOL)).strip() or DEFAULT_CAPITAL_SYMBOL
        quote_symbol = str(payload.get("quote_symbol", capital_symbol)).strip() or capital_symbol
        default_exchange = ""
        if market_type == MARKET_OVERSEA_FUTURE:
            default_exchange = next(iter(CAPITAL_EXCHANGE_OPTIONS_BY_PRODUCT.get(product.upper(), ())), "")
        exchange_no = str(payload.get("exchange_no", default_exchange)).strip() or default_exchange
        settle_ym = str(payload.get("settle_ym", "")).strip()
        if market_type == MARKET_OVERSEA_FUTURE and not settle_ym:
            settle_ym = DEFAULT_CAPITAL_OS_SETTLE_YM
        return cls(
            product=product,
            h1_product=str(payload.get("h1_product", payload.get("product", DEFAULT_CAPITAL_H1_PRODUCT))).strip()
            or DEFAULT_CAPITAL_H1_PRODUCT,
            capital_symbol=capital_symbol,
            settle_ym=settle_ym,
            default_qty=max(1, _int_value(payload.get("default_qty", 1), 1)),
            market_type=market_type,
            exchange_no=exchange_no,
            quote_symbol=quote_symbol,
            quote_exchange_no=str(payload.get("quote_exchange_no", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "h1_product": self.h1_product,
            "capital_symbol": self.capital_symbol,
            "settle_ym": self.settle_ym,
            "default_qty": int(self.default_qty),
            "market_type": self.market_type,
            "exchange_no": self.exchange_no,
            "quote_symbol": self.quote_symbol or self.capital_symbol,
            "quote_exchange_no": self.quote_exchange_no,
        }


DEFAULT_CAPITAL_FUTURES_PRODUCTS = (
    CapitalProductConfig(product="SP", h1_product="ES=F", capital_symbol="ES", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="NAS", h1_product="NQ=F", capital_symbol="NQ", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="DOW", h1_product="YM=F", capital_symbol="YM", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CBOT"),
    CapitalProductConfig(product="RUS", h1_product="RTY=F", capital_symbol="RTY", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="MSP", h1_product="MES=F", capital_symbol="MES", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="MNQ", h1_product="MNQ=F", capital_symbol="MNQ", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="MDW", h1_product="MYM=F", capital_symbol="MYM", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CBOT"),
    CapitalProductConfig(product="MRU", h1_product="M2K=F", capital_symbol="M2K", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="NIP", h1_product="NIY=F", capital_symbol="NIY", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="Oil", h1_product="CL=F", capital_symbol="CL", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="NYMEX"),
    CapitalProductConfig(product="Gold", h1_product="GC=F", capital_symbol="GC", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="COMEX"),
    CapitalProductConfig(product="EN", h1_product="GBPUSD=X", capital_symbol="6B", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="EU", h1_product="EURUSD=X", capital_symbol="6E", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="JP", h1_product="USDJPY=X", capital_symbol="6J", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="USI", h1_product="DX-Y.NYB", capital_symbol="DX", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="ICE"),
    CapitalProductConfig(product="CAD", h1_product="USDCAD=X", capital_symbol="6C", settle_ym=DEFAULT_CAPITAL_OS_SETTLE_YM, default_qty=1, market_type=MARKET_OVERSEA_FUTURE, exchange_no="CME"),
    CapitalProductConfig(product="TXF", h1_product="CAPITAL:TXF", capital_symbol="TXF", default_qty=1, market_type=MARKET_DOMESTIC_FUTURE),
    CapitalProductConfig(product="MXF", h1_product="CAPITAL:MXF", capital_symbol="MXF", default_qty=1, market_type=MARKET_DOMESTIC_FUTURE),
    CapitalProductConfig(product="TMF", h1_product="CAPITAL:TMF", capital_symbol="TMF", default_qty=1, market_type=MARKET_DOMESTIC_FUTURE),
)

CAPITAL_PRODUCT_DISPLAY_NAMES = {
    "TXF": "TXF（大台）",
    "MXF": "MXF（小台）",
    "TMF": "TMF（微台）",
}


def capital_product_display_name(product: str) -> str:
    text = str(product or "").strip()
    return CAPITAL_PRODUCT_DISPLAY_NAMES.get(text.upper(), text)


def capital_signal_product_name(product_name: str) -> str:
    text = str(product_name or "").strip()
    if not text:
        return ""
    return CAPITAL_SIGNAL_PRODUCT_BY_PRODUCT.get(text.upper(), text)


def capital_signal_root(symbol: str) -> str:
    text = str(symbol or "").strip()
    if not text:
        return ""
    return CAPITAL_SIGNAL_ROOT_BY_ROOT.get(text.upper(), text)


def is_disabled_capital_product(product: str) -> bool:
    return str(product or "").strip().upper() in DISABLED_CAPITAL_PRODUCT_KEYS


def default_capital_products() -> list[CapitalProductConfig]:
    return [CapitalProductConfig.from_dict(product.to_dict()) for product in DEFAULT_CAPITAL_FUTURES_PRODUCTS]


def merge_default_capital_products(products: list[CapitalProductConfig]) -> list[CapitalProductConfig]:
    merged = [product for product in products if not is_disabled_capital_product(product.product)]
    seen = {product.product.strip().upper() for product in merged if product.product.strip()}
    for product in DEFAULT_CAPITAL_FUTURES_PRODUCTS:
        key = product.product.strip().upper()
        if key in seen:
            continue
        merged.append(CapitalProductConfig.from_dict(product.to_dict()))
        seen.add(key)
    return merged


def capital_exchange_options(product: str, market_type: str = MARKET_OVERSEA_FUTURE) -> list[str]:
    if str(market_type or "").strip().lower() != MARKET_OVERSEA_FUTURE:
        return []
    key = str(product or "").strip().upper()
    return list(CAPITAL_EXCHANGE_OPTIONS_BY_PRODUCT.get(key, ()))


def capital_yearmonth_options(saved_ym: str = "", months: int = 12, today: Any = None) -> list[str]:
    saved = str(saved_ym or "").strip()
    months = max(1, int(months or 1))
    base = pd.Timestamp(today if today is not None else datetime.today())
    if pd.isna(base):
        base = pd.Timestamp(datetime.today())
    year = int(base.year)
    month = int(base.month)
    values: list[str] = []
    if saved:
        values.append(saved)
    for offset in range(months):
        total_month = month + offset
        ym_year = year + (total_month - 1) // 12
        ym_month = ((total_month - 1) % 12) + 1
        value = f"{ym_year:04d}{ym_month:02d}"
        if value not in values:
            values.append(value)
    return values


@dataclass
class CapitalWatch:
    id: str
    enabled: bool
    product: str
    side: str
    entry_price: float
    tp_price: float
    sl_price: float
    qty: int
    status: str = STATUS_WATCHING
    last_checked_bar: str = ""
    entry_time: str = ""
    filled_entry_price: float | None = None
    exit_time: str = ""
    exit_price: float | None = None
    exit_reason: str = ""
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalWatch":
        now = iso_now()
        side = normalize_side(str(payload.get("side", SIDE_LONG)))
        status = str(payload.get("status", STATUS_WATCHING)).strip().lower() or STATUS_WATCHING
        if status not in {STATUS_WATCHING, STATUS_OPEN, STATUS_CLOSED, STATUS_DISABLED, STATUS_ERROR}:
            status = STATUS_WATCHING
        enabled = _bool_value(payload.get("enabled", True))
        if not enabled and status == STATUS_WATCHING:
            status = STATUS_DISABLED
        return cls(
            id=str(payload.get("id", "")).strip() or new_watch_id(),
            enabled=enabled,
            product=str(payload.get("product", DEFAULT_CAPITAL_PRODUCT_NAME)).strip() or DEFAULT_CAPITAL_PRODUCT_NAME,
            side=side,
            entry_price=_float_value(payload.get("entry_price", 0.0), 0.0),
            tp_price=_float_value(payload.get("tp_price", 0.0), 0.0),
            sl_price=_float_value(payload.get("sl_price", 0.0), 0.0),
            qty=max(1, _int_value(payload.get("qty", 1), 1)),
            status=status,
            last_checked_bar=str(payload.get("last_checked_bar", "")).strip(),
            entry_time=str(payload.get("entry_time", "")).strip(),
            filled_entry_price=_optional_float(payload.get("filled_entry_price")),
            exit_time=str(payload.get("exit_time", "")).strip(),
            exit_price=_optional_float(payload.get("exit_price")),
            exit_reason=str(payload.get("exit_reason", "")).strip(),
            created_at=str(payload.get("created_at", "")).strip() or now,
            updated_at=str(payload.get("updated_at", "")).strip() or now,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "enabled": bool(self.enabled),
            "product": self.product,
            "side": self.side,
            "entry_price": self.entry_price,
            "tp_price": self.tp_price,
            "sl_price": self.sl_price,
            "qty": int(self.qty),
            "status": self.status,
            "last_checked_bar": self.last_checked_bar,
            "entry_time": self.entry_time,
            "filled_entry_price": self.filled_entry_price,
            "exit_time": self.exit_time,
            "exit_price": self.exit_price,
            "exit_reason": self.exit_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class WatchConfig:
    capital_api_root: str = str(DEFAULT_CAPITAL_API_ROOT)
    monitor_interval_seconds: int = 300
    futu_opend_host: str = DEFAULT_FUTU_OPEND_HOST
    futu_opend_port: int = DEFAULT_FUTU_OPEND_PORT
    products: list[CapitalProductConfig] = field(default_factory=default_capital_products)
    watches: list[CapitalWatch] = field(default_factory=list)
    # Products whose Capital quote snapshots are kept available for the smart-order UI.
    # Entries are product names; the GUI resolves micro products to their signal product.
    smart_quote_products: list[str] = field(default_factory=list)
    # Display-only products for the independent smart-exit and smart-entry charts.
    smart_exit_chart_product: str = ""
    smart_entry_chart_product: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "WatchConfig":
        products_payload = payload.get("products", [])
        watches_payload = payload.get("watches", [])
        products = [
            CapitalProductConfig.from_dict(item)
            for item in products_payload
            if isinstance(item, dict) and not is_disabled_capital_product(item.get("product", ""))
        ]
        products = merge_default_capital_products(products)
        watches = [
            CapitalWatch.from_dict(item)
            for item in watches_payload
            if isinstance(item, dict) and not is_disabled_capital_product(item.get("product", ""))
        ]
        products_by_key = {product.product.strip().upper(): product for product in products}
        smart_quote_products: list[str] = []
        for item in payload.get("smart_quote_products", []):
            product_name = str(item or "").strip()
            key = product_name.upper()
            configured_product = products_by_key.get(key)
            canonical_name = configured_product.product if configured_product is not None else ""
            quote_capable = bool(
                configured_product is not None
                and str(configured_product.capital_symbol or configured_product.quote_symbol or "").strip()
            )
            if canonical_name and quote_capable and canonical_name not in smart_quote_products:
                smart_quote_products.append(canonical_name)

        def chart_product_name(value: Any) -> str:
            configured_product = products_by_key.get(str(value or "").strip().upper())
            if configured_product is None:
                return ""
            if not str(configured_product.capital_symbol or configured_product.quote_symbol or "").strip():
                return ""
            return configured_product.product

        return cls(
            capital_api_root=str(payload.get("capital_api_root", DEFAULT_CAPITAL_API_ROOT)).strip()
            or str(DEFAULT_CAPITAL_API_ROOT),
            monitor_interval_seconds=max(5, _int_value(payload.get("monitor_interval_seconds", 300), 300)),
            futu_opend_host=str(payload.get("futu_opend_host", DEFAULT_FUTU_OPEND_HOST)).strip()
            or DEFAULT_FUTU_OPEND_HOST,
            futu_opend_port=max(1, min(65535, _int_value(payload.get("futu_opend_port", DEFAULT_FUTU_OPEND_PORT), DEFAULT_FUTU_OPEND_PORT))),
            products=products,
            watches=watches,
            smart_quote_products=smart_quote_products,
            smart_exit_chart_product=chart_product_name(payload.get("smart_exit_chart_product", "")),
            smart_entry_chart_product=chart_product_name(payload.get("smart_entry_chart_product", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "capital_api_root": self.capital_api_root,
            "monitor_interval_seconds": int(self.monitor_interval_seconds),
            "futu_opend_host": self.futu_opend_host,
            "futu_opend_port": int(self.futu_opend_port),
            "products": [product.to_dict() for product in self.products],
            "watches": [watch.to_dict() for watch in self.watches],
            "smart_quote_products": list(self.smart_quote_products),
            "smart_exit_chart_product": self.smart_exit_chart_product,
            "smart_entry_chart_product": self.smart_entry_chart_product,
        }


@dataclass
class ReadinessReport:
    ok: bool
    messages: list[str]
    details: dict[str, Any]

    @property
    def summary(self) -> str:
        return "OK" if self.ok else "Not ready"


@dataclass
class CapitalAccount:
    login_id: str = ""
    account_type: str = ""
    branch: str = ""
    account: str = ""
    full_account: str = ""
    raw: str = ""

    def __post_init__(self) -> None:
        self.login_id = str(self.login_id).strip()
        self.account_type = str(self.account_type).strip().upper()
        self.branch = str(self.branch).strip()
        self.account = str(self.account).strip()
        self.full_account = str(self.full_account).strip() or f"{self.branch}{self.account}"
        self.raw = str(self.raw).strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "login_id": self.login_id,
            "account_type": self.account_type,
            "branch": self.branch,
            "account": self.account,
            "full_account": self.full_account,
            "raw": self.raw,
        }


@dataclass
class CapitalLoginResult:
    ok: bool
    code: int | None = None
    message: str = ""
    accounts: list[CapitalAccount] = field(default_factory=list)
    raw_account_data: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": bool(self.ok),
            "code": self.code,
            "message": self.message,
            "accounts": [account.to_dict() for account in self.accounts],
            "raw_account_data": self.raw_account_data,
            "details": dict(self.details),
        }


def _capital_com_exception_message(exc: Exception) -> str:
    message = f"COM login path failed: {exc}"
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        if getattr(sys, "frozen", False):
            return (
                f"{message} (missing module: {exc.name}; packaged app is missing this dependency; "
                "rebuild the app with package.py)"
            )
        install_command = f'"{sys.executable}" -m pip install -r requirements_kline_gui.txt'
        return (
            f"{message} (missing module: {exc.name}; Python: {sys.executable}; "
            f"run: {install_command})"
        )
    return message


def _capital_com_exception_details(exc: Exception) -> dict[str, Any]:
    details: dict[str, Any] = {
        "error": str(exc),
        "python_executable": sys.executable,
        "python_version": sys.version.split()[0],
    }
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        details["missing_module"] = exc.name
        if getattr(sys, "frozen", False):
            details["dependency_hint"] = "Packaged app is missing this dependency; rebuild with package.py."
        else:
            details["install_command"] = f'"{sys.executable}" -m pip install -r requirements_kline_gui.txt'
    return details


@dataclass
class CapitalCertResult:
    ok: bool
    code: int | None = None
    message: str = ""
    login_id: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": bool(self.ok),
            "code": self.code,
            "message": self.message,
            "login_id": self.login_id,
            "details": dict(self.details),
        }


@dataclass
class CapitalQuoteSnapshot:
    product: str = ""
    quote_symbol: str = ""
    price: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    received_at: str = ""
    source: str = "capital_quote"
    message: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> "CapitalQuoteSnapshot":
        payload = payload or {}
        return cls(
            product=str(payload.get("product", "")).strip(),
            quote_symbol=str(payload.get("quote_symbol", "")).strip(),
            price=_optional_float(payload.get("price")),
            high=_optional_float(payload.get("high")),
            low=_optional_float(payload.get("low")),
            close=_optional_float(payload.get("close")),
            received_at=str(payload.get("received_at", "")).strip(),
            source=str(payload.get("source", "capital_quote")).strip() or "capital_quote",
            message=str(payload.get("message", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "quote_symbol": self.quote_symbol,
            "price": self.price,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "received_at": self.received_at,
            "source": self.source,
            "message": self.message,
        }

    def is_fresh(
        self,
        max_age_seconds: float = 5.0,
        now: Any = None,
        future_tolerance_seconds: float = SMART_QUOTE_FUTURE_TOLERANCE_SECONDS,
    ) -> bool:
        if self.price is None or self.price <= 0:
            return False
        received = parse_timestamp(self.received_at)
        if pd.isna(received):
            return False
        now_ts = normalize_capital_timestamp(now if now is not None else datetime.now())
        if pd.isna(now_ts):
            return False
        age = (pd.Timestamp(now_ts) - pd.Timestamp(received)).total_seconds()
        return -float(future_tolerance_seconds) <= age <= float(max_age_seconds)


@dataclass
class CapitalQuoteCandidate:
    product: str = ""
    current_quote_symbol: str = ""
    candidate_quote_symbol: str = ""
    market_type: str = ""
    market_no: str = ""
    exchange_no: str = ""
    settle_ym: str = ""
    quote_exchange_no: str = ""
    order_exchange_no: str = ""
    order_symbol: str = ""
    last_trade_date: str = ""
    source: str = ""
    raw: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalQuoteCandidate":
        return cls(
            product=str(payload.get("product", "")).strip(),
            current_quote_symbol=str(payload.get("current_quote_symbol", "")).strip(),
            candidate_quote_symbol=str(payload.get("candidate_quote_symbol", "")).strip(),
            market_type=str(payload.get("market_type", "")).strip(),
            market_no=str(payload.get("market_no", "")).strip(),
            exchange_no=str(payload.get("exchange_no", "")).strip(),
            settle_ym=str(payload.get("settle_ym", "")).strip(),
            quote_exchange_no=str(payload.get("quote_exchange_no", payload.get("exchange_no", ""))).strip(),
            order_exchange_no=str(payload.get("order_exchange_no", payload.get("exchange_no", ""))).strip(),
            order_symbol=str(payload.get("order_symbol", "")).strip(),
            last_trade_date=str(payload.get("last_trade_date", "")).strip(),
            source=str(payload.get("source", "")).strip(),
            raw=str(payload.get("raw", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "current_quote_symbol": self.current_quote_symbol,
            "candidate_quote_symbol": self.candidate_quote_symbol,
            "market_type": self.market_type,
            "market_no": self.market_no,
            "exchange_no": self.exchange_no,
            "settle_ym": self.settle_ym,
            "quote_exchange_no": self.quote_exchange_no,
            "order_exchange_no": self.order_exchange_no,
            "order_symbol": self.order_symbol,
            "last_trade_date": self.last_trade_date,
            "source": self.source,
            "raw": self.raw,
        }


@dataclass
class CapitalQuoteProbeResult:
    product: str = ""
    current_quote_symbol: str = ""
    candidate_quote_symbol: str = ""
    market_type: str = ""
    market_no: str = ""
    exchange_no: str = ""
    settle_ym: str = ""
    quote_exchange_no: str = ""
    order_exchange_no: str = ""
    order_symbol: str = ""
    last_trade_date: str = ""
    quote_library: str = ""
    method: str = ""
    return_code: str = ""
    quote_received: bool = False
    price: float | None = None
    age_seconds: float | None = None
    status: str = ""
    message: str = ""
    source: str = ""
    attempts: list[dict[str, Any]] = field(default_factory=list)
    raw: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalQuoteProbeResult":
        attempts = payload.get("attempts", [])
        if not isinstance(attempts, list):
            attempts = []
        return cls(
            product=str(payload.get("product", "")).strip(),
            current_quote_symbol=str(payload.get("current_quote_symbol", "")).strip(),
            candidate_quote_symbol=str(payload.get("candidate_quote_symbol", "")).strip(),
            market_type=str(payload.get("market_type", "")).strip(),
            market_no=str(payload.get("market_no", "")).strip(),
            exchange_no=str(payload.get("exchange_no", "")).strip(),
            settle_ym=str(payload.get("settle_ym", "")).strip(),
            quote_exchange_no=str(payload.get("quote_exchange_no", payload.get("exchange_no", ""))).strip(),
            order_exchange_no=str(payload.get("order_exchange_no", payload.get("exchange_no", ""))).strip(),
            order_symbol=str(payload.get("order_symbol", "")).strip(),
            last_trade_date=str(payload.get("last_trade_date", "")).strip(),
            quote_library=str(payload.get("quote_library", "")).strip(),
            method=str(payload.get("method", "")).strip(),
            return_code=str(payload.get("return_code", "")).strip(),
            quote_received=_bool_value(payload.get("quote_received", False)),
            price=_optional_float(payload.get("price")),
            age_seconds=_optional_float(payload.get("age_seconds")),
            status=str(payload.get("status", "")).strip(),
            message=str(payload.get("message", "")).strip(),
            source=str(payload.get("source", "")).strip(),
            attempts=[dict(item) for item in attempts if isinstance(item, dict)],
            raw=str(payload.get("raw", "")).strip(),
        )

    @property
    def success(self) -> bool:
        return self.status in {"success", "success_snapshot"} and self.quote_received and self.price is not None and self.price > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "current_quote_symbol": self.current_quote_symbol,
            "candidate_quote_symbol": self.candidate_quote_symbol,
            "market_type": self.market_type,
            "market_no": self.market_no,
            "exchange_no": self.exchange_no,
            "settle_ym": self.settle_ym,
            "quote_exchange_no": self.quote_exchange_no,
            "order_exchange_no": self.order_exchange_no,
            "order_symbol": self.order_symbol,
            "last_trade_date": self.last_trade_date,
            "quote_library": self.quote_library,
            "method": self.method,
            "return_code": self.return_code,
            "quote_received": bool(self.quote_received),
            "price": self.price,
            "age_seconds": self.age_seconds,
            "status": self.status,
            "message": self.message,
            "source": self.source,
            "attempts": [dict(item) for item in self.attempts],
            "raw": self.raw,
        }


@dataclass
class CapitalQuoteDiscoveryResult:
    ok: bool = False
    message: str = ""
    probed_at: str = ""
    rows: list[CapitalQuoteProbeResult] = field(default_factory=list)
    candidates: list[CapitalQuoteCandidate] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalQuoteDiscoveryResult":
        rows_payload = payload.get("rows", [])
        candidates_payload = payload.get("candidates", [])
        errors_payload = payload.get("errors", [])
        return cls(
            ok=_bool_value(payload.get("ok", False)),
            message=str(payload.get("message", "")).strip(),
            probed_at=str(payload.get("probed_at", "")).strip(),
            rows=[
                CapitalQuoteProbeResult.from_dict(item)
                for item in rows_payload
                if isinstance(item, dict)
            ],
            candidates=[
                CapitalQuoteCandidate.from_dict(item)
                for item in candidates_payload
                if isinstance(item, dict)
            ],
            errors=[str(item) for item in errors_payload] if isinstance(errors_payload, list) else [],
            details=dict(payload.get("details", {})) if isinstance(payload.get("details", {}), dict) else {},
        )

    def successful_quote_symbols(self) -> dict[str, str]:
        values: dict[str, str] = {}
        for row in self.rows:
            if row.success and row.product and row.candidate_quote_symbol and row.product not in values:
                values[row.product] = row.candidate_quote_symbol
        return values

    def successful_quote_rows(self) -> dict[str, CapitalQuoteProbeResult]:
        values: dict[str, CapitalQuoteProbeResult] = {}
        for row in self.rows:
            if row.success and row.product and row.product not in values:
                values[row.product] = row
        return values

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": bool(self.ok),
            "message": self.message,
            "probed_at": self.probed_at,
            "rows": [row.to_dict() for row in self.rows],
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "errors": list(self.errors),
            "details": dict(self.details),
        }


@dataclass
class CapitalOrderRequest:
    login_id: str = ""
    account_type: str = ""
    full_account: str = ""
    product: str = ""
    market_type: str = MARKET_DOMESTIC_FUTURE
    capital_symbol: str = ""
    exchange_no: str = ""
    settle_ym: str = ""
    side: str = "buy"
    qty: int = 1
    price_type: str = PRICE_TYPE_LMT
    price: str = ""
    trade_type: str = "ROD"
    day_trade: bool = False
    new_close: str = "auto"
    reserved: bool = False

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalOrderRequest":
        return cls(
            login_id=str(payload.get("login_id", "")).strip(),
            account_type=str(payload.get("account_type", "")).strip().upper(),
            full_account=str(payload.get("full_account", "")).strip(),
            product=str(payload.get("product", "")).strip(),
            market_type=str(payload.get("market_type", MARKET_DOMESTIC_FUTURE)).strip().lower(),
            capital_symbol=str(payload.get("capital_symbol", "")).strip(),
            exchange_no=str(payload.get("exchange_no", "")).strip(),
            settle_ym=str(payload.get("settle_ym", "")).strip(),
            side=str(payload.get("side", "buy")).strip().lower(),
            qty=max(0, _int_value(payload.get("qty", 1), 1)),
            price_type=str(payload.get("price_type", PRICE_TYPE_LMT)).strip().upper(),
            price=str(payload.get("price", "")).strip(),
            trade_type=str(payload.get("trade_type", "ROD")).strip().upper(),
            day_trade=_bool_value(payload.get("day_trade", False)),
            new_close=str(payload.get("new_close", "auto")).strip().lower(),
            reserved=_bool_value(payload.get("reserved", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "login_id": self.login_id,
            "account_type": self.account_type,
            "full_account": self.full_account,
            "product": self.product,
            "market_type": self.market_type,
            "capital_symbol": self.capital_symbol,
            "exchange_no": self.exchange_no,
            "settle_ym": self.settle_ym,
            "side": self.side,
            "qty": int(self.qty),
            "price_type": self.price_type,
            "price": self.price,
            "trade_type": self.trade_type,
            "day_trade": bool(self.day_trade),
            "new_close": self.new_close,
            "reserved": bool(self.reserved),
        }


@dataclass
class CapitalOrderResult:
    ok: bool
    code: int | None = None
    message: str = ""
    order_message: str = ""
    request: CapitalOrderRequest | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_log_row(self) -> dict[str, Any]:
        request = self.request or CapitalOrderRequest()
        return {
            "submitted_at": iso_now(),
            "product": request.product,
            "market_type": request.market_type,
            "account_type": request.account_type,
            "account": mask_capital_identifier(request.full_account),
            "symbol": request.capital_symbol,
            "exchange_no": request.exchange_no,
            "settle_ym": request.settle_ym,
            "side": request.side,
            "qty": int(request.qty),
            "price_type": request.price_type,
            "price": request.price,
            "trade_type": request.trade_type,
            "day_trade": bool(request.day_trade),
            "new_close": request.new_close,
            "reserved": bool(request.reserved),
            "return_code": self.code,
            "return_message": self.message,
            "order_message": self.order_message,
        }


@dataclass
class CapitalPositionRow:
    account_type: str = ""
    account: str = ""
    market_type: str = ""
    market: str = ""
    product: str = ""
    settle_ym: str = ""
    side: str = ""
    qty: str = ""
    day_trade_qty: str = ""
    price: str = ""
    market_price: str = ""
    pnl: str = ""
    status: str = ""
    raw: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalPositionRow":
        return cls(
            account_type=str(payload.get("account_type", "")).strip().upper(),
            account=str(payload.get("account", "")).strip(),
            market_type=str(payload.get("market_type", "")).strip(),
            market=str(payload.get("market", "")).strip(),
            product=str(payload.get("product", "")).strip(),
            settle_ym=str(payload.get("settle_ym", "")).strip(),
            side=str(payload.get("side", "")).strip(),
            qty=str(payload.get("qty", "")).strip(),
            day_trade_qty=str(payload.get("day_trade_qty", "")).strip(),
            price=str(payload.get("price", "")).strip(),
            market_price=str(payload.get("market_price", payload.get("last_price", ""))).strip(),
            pnl=str(payload.get("pnl", payload.get("unrealized_pnl", ""))).strip(),
            status=str(payload.get("status", "")).strip(),
            raw=str(payload.get("raw", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_type": self.account_type,
            "account": self.account,
            "market_type": self.market_type,
            "market": self.market,
            "product": self.product,
            "settle_ym": self.settle_ym,
            "side": self.side,
            "qty": self.qty,
            "day_trade_qty": self.day_trade_qty,
            "price": self.price,
            "market_price": self.market_price,
            "pnl": self.pnl,
            "status": self.status,
            "raw": self.raw,
        }


@dataclass
class CapitalActiveOrderRow:
    account_type: str = ""
    account: str = ""
    market_type: str = ""
    market: str = ""
    product: str = ""
    settle_ym: str = ""
    side: str = ""
    qty: str = ""
    filled_qty: str = ""
    remaining_qty: str = ""
    price: str = ""
    status: str = ""
    order_no: str = ""
    seq_no: str = ""
    raw: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalActiveOrderRow":
        return cls(
            account_type=str(payload.get("account_type", "")).strip().upper(),
            account=str(payload.get("account", "")).strip(),
            market_type=str(payload.get("market_type", "")).strip(),
            market=str(payload.get("market", "")).strip(),
            product=str(payload.get("product", "")).strip(),
            settle_ym=str(payload.get("settle_ym", "")).strip(),
            side=str(payload.get("side", "")).strip(),
            qty=str(payload.get("qty", "")).strip(),
            filled_qty=str(payload.get("filled_qty", "")).strip(),
            remaining_qty=str(payload.get("remaining_qty", "")).strip(),
            price=str(payload.get("price", "")).strip(),
            status=str(payload.get("status", "")).strip(),
            order_no=str(payload.get("order_no", "")).strip(),
            seq_no=str(payload.get("seq_no", "")).strip(),
            raw=str(payload.get("raw", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_type": self.account_type,
            "account": self.account,
            "market_type": self.market_type,
            "market": self.market,
            "product": self.product,
            "settle_ym": self.settle_ym,
            "side": self.side,
            "qty": self.qty,
            "filled_qty": self.filled_qty,
            "remaining_qty": self.remaining_qty,
            "price": self.price,
            "status": self.status,
            "order_no": self.order_no,
            "seq_no": self.seq_no,
            "raw": self.raw,
        }


@dataclass
class CapitalAccountSnapshotResult:
    ok: bool
    message: str = ""
    positions: list[CapitalPositionRow] = field(default_factory=list)
    active_orders: list[CapitalActiveOrderRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    queried_at: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalAccountSnapshotResult":
        return cls(
            ok=_bool_value(payload.get("ok", False)),
            message=str(payload.get("message", "")).strip(),
            positions=[CapitalPositionRow.from_dict(row) for row in payload.get("positions", []) if isinstance(row, dict)],
            active_orders=[CapitalActiveOrderRow.from_dict(row) for row in payload.get("active_orders", []) if isinstance(row, dict)],
            errors=[str(error) for error in payload.get("errors", [])],
            queried_at=str(payload.get("queried_at", "")).strip(),
            details=dict(payload.get("details", {}) if isinstance(payload.get("details", {}), dict) else {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": bool(self.ok),
            "message": self.message,
            "positions": [row.to_dict() for row in self.positions],
            "active_orders": [row.to_dict() for row in self.active_orders],
            "errors": list(self.errors),
            "queried_at": self.queried_at,
            "details": dict(self.details),
        }


@dataclass
class CapitalSmartOrderBase:
    id: str = ""
    enabled: bool = False
    real_trade: bool = False
    login_id: str = ""
    account_type: str = ""
    full_account: str = ""
    product: str = ""
    market_type: str = MARKET_DOMESTIC_FUTURE
    capital_symbol: str = ""
    exchange_no: str = ""
    settle_ym: str = ""
    position_side: str = SIDE_LONG
    qty: int = 1
    tp_enabled: bool = True
    sl_enabled: bool = True
    time_close_enabled: bool = False
    tp_price: float = 0.0
    sl_price: float = 0.0
    trade_type: str = "ROD"
    day_trade: bool = False
    check_interval_seconds: int = DEFAULT_SMART_EXIT_INTERVAL_SECONDS
    quote_source: str = SMART_QUOTE_SOURCE_CAPITAL
    active_from: str = ""
    active_until: str = ""
    stop_at: str = ""
    auto_close_at: str = ""
    reserved: bool = False
    status: str = SMART_STATUS_IDLE
    last_checked_bar: str = ""
    trigger_time: str = ""
    trigger_reason: str = ""
    trigger_price: float | None = None
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def _base_kwargs_from_dict(cls, payload: dict[str, Any]) -> dict[str, Any]:
        now = iso_now()
        status = str(payload.get("status", SMART_STATUS_IDLE)).strip().lower() or SMART_STATUS_IDLE
        if status not in {
            SMART_STATUS_IDLE,
            SMART_STATUS_ARMED,
            SMART_STATUS_TRIGGERED,
            SMART_STATUS_CLOSED,
            SMART_STATUS_ERROR,
            SMART_STATUS_EXPIRED,
        }:
            status = SMART_STATUS_IDLE
        market_type = str(payload.get("market_type", MARKET_DOMESTIC_FUTURE)).strip().lower()
        if market_type not in {MARKET_DOMESTIC_FUTURE, MARKET_OVERSEA_FUTURE}:
            market_type = MARKET_DOMESTIC_FUTURE
        active_from = normalize_smart_exit_datetime(payload.get("active_from", ""))
        active_until = normalize_smart_exit_datetime(
            payload.get("active_until", payload.get("stop_at", ""))
        )
        return {
            "id": str(payload.get("id", "")).strip() or new_smart_exit_id(),
            "enabled": _bool_value(payload.get("enabled", False)),
            "real_trade": _bool_value(payload.get("real_trade", False)),
            "login_id": str(payload.get("login_id", "")).strip(),
            "account_type": str(payload.get("account_type", "")).strip().upper(),
            "full_account": str(payload.get("full_account", "")).strip(),
            "product": str(payload.get("product", "")).strip(),
            "market_type": market_type,
            "capital_symbol": str(payload.get("capital_symbol", "")).strip(),
            "exchange_no": str(payload.get("exchange_no", "")).strip(),
            "settle_ym": str(payload.get("settle_ym", "")).strip(),
            "position_side": normalize_side(str(payload.get("position_side", SIDE_LONG))),
            "qty": max(0, _int_value(payload.get("qty", 1), 1)),
            "check_interval_seconds": normalize_smart_exit_interval(
                payload.get("check_interval_seconds", DEFAULT_SMART_EXIT_INTERVAL_SECONDS)
            ),
            "quote_source": normalize_smart_exit_quote_source(payload.get("quote_source", SMART_QUOTE_SOURCE_CAPITAL)),
            "active_from": active_from,
            "active_until": active_until,
            "stop_at": active_until,
            "status": status,
            "last_checked_bar": str(payload.get("last_checked_bar", "")).strip(),
            "trigger_time": str(payload.get("trigger_time", "")).strip(),
            "trigger_reason": str(payload.get("trigger_reason", "")).strip(),
            "trigger_price": _optional_float(payload.get("trigger_price")),
            "created_at": str(payload.get("created_at", "")).strip() or now,
            "updated_at": str(payload.get("updated_at", "")).strip() or now,
        }

    def _base_to_dict(self) -> dict[str, Any]:
        active_from = normalize_smart_exit_datetime(self.active_from)
        active_until = normalize_smart_exit_datetime(self.active_until or self.stop_at)
        return {
            "id": self.id,
            "enabled": bool(self.enabled),
            "real_trade": bool(self.real_trade),
            "login_id": self.login_id,
            "account_type": self.account_type,
            "full_account": self.full_account,
            "product": self.product,
            "market_type": self.market_type,
            "capital_symbol": self.capital_symbol,
            "exchange_no": self.exchange_no,
            "settle_ym": self.settle_ym,
            "position_side": self.position_side,
            "qty": int(self.qty),
            "check_interval_seconds": normalize_smart_exit_interval(self.check_interval_seconds),
            "quote_source": normalize_smart_exit_quote_source(self.quote_source),
            "active_from": active_from,
            "active_until": active_until,
            "stop_at": active_until,
            "status": self.status,
            "last_checked_bar": self.last_checked_bar,
            "trigger_time": self.trigger_time,
            "trigger_reason": self.trigger_reason,
            "trigger_price": self.trigger_price,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class CapitalSmartExit(CapitalSmartOrderBase):
    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalSmartExit":
        auto_close_at = normalize_smart_exit_datetime(payload.get("auto_close_at", ""))
        time_close_enabled = (
            _bool_value(payload.get("time_close_enabled"))
            if "time_close_enabled" in payload
            else bool(auto_close_at)
        )
        return cls(
            **cls._base_kwargs_from_dict(payload),
            tp_enabled=_bool_value(payload.get("tp_enabled", True)),
            sl_enabled=_bool_value(payload.get("sl_enabled", True)),
            time_close_enabled=time_close_enabled,
            tp_price=_float_value(payload.get("tp_price", 0.0), 0.0),
            sl_price=_float_value(payload.get("sl_price", 0.0), 0.0),
            trade_type=str(payload.get("trade_type", "ROD")).strip().upper() or "ROD",
            day_trade=_bool_value(payload.get("day_trade", False)),
            auto_close_at=auto_close_at,
            reserved=_bool_value(payload.get("reserved", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        payload = self._base_to_dict()
        payload.update(
            {
            "tp_enabled": bool(self.tp_enabled),
            "sl_enabled": bool(self.sl_enabled),
            "time_close_enabled": bool(self.time_close_enabled),
            "tp_price": float(self.tp_price),
            "sl_price": float(self.sl_price),
            "trade_type": self.trade_type,
            "day_trade": bool(self.day_trade),
            "stop_at": normalize_smart_exit_datetime(self.active_until or self.stop_at),
            "auto_close_at": normalize_smart_exit_datetime(self.auto_close_at),
            "reserved": bool(self.reserved),
            }
        )
        return payload


@dataclass
class CapitalSmartEntry(CapitalSmartOrderBase):
    breakout_enabled: bool = True
    breakout_price: float = 0.0
    breakdown_enabled: bool = False
    breakdown_price: float = 0.0
    entry_side: str = SIDE_LONG

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalSmartEntry":
        base = cls._base_kwargs_from_dict(payload)
        entry_side = normalize_side(str(payload.get("entry_side", payload.get("position_side", SIDE_LONG))))
        base["position_side"] = entry_side
        return cls(
            **base,
            breakout_enabled=_bool_value(payload.get("breakout_enabled", True)),
            breakout_price=_float_value(payload.get("breakout_price", 0.0), 0.0),
            breakdown_enabled=_bool_value(payload.get("breakdown_enabled", False)),
            breakdown_price=_float_value(payload.get("breakdown_price", 0.0), 0.0),
            entry_side=entry_side,
            trade_type=str(payload.get("trade_type", "ROD")).strip().upper() or "ROD",
            day_trade=_bool_value(payload.get("day_trade", False)),
            reserved=_bool_value(payload.get("reserved", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        payload = self._base_to_dict()
        payload.update(
            {
                "breakout_enabled": bool(self.breakout_enabled),
                "breakout_price": float(self.breakout_price),
                "breakdown_enabled": bool(self.breakdown_enabled),
                "breakdown_price": float(self.breakdown_price),
                "entry_side": normalize_side(self.entry_side),
                "trade_type": self.trade_type,
                "day_trade": bool(self.day_trade),
                "reserved": bool(self.reserved),
            }
        )
        return payload


@dataclass
class CapitalSmartEvaluationAudit:
    order_kind: str = ""
    order_id: str = ""
    order_product: str = ""
    signal_product: str = ""
    evaluation_now: str = ""
    last_checked_before: str = ""
    last_checked_after: str = ""
    latest_bar_time: str = ""
    latest_completed_bar: str = ""
    decision_bar_time: str = ""
    decision_price: float | None = None
    decision: str = ""
    detail: str = ""
    rule_status: str = ""
    triggered: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_kind": self.order_kind,
            "order_id": self.order_id,
            "order_product": self.order_product,
            "signal_product": self.signal_product,
            "evaluation_now": self.evaluation_now,
            "last_checked_before": self.last_checked_before,
            "last_checked_after": self.last_checked_after,
            "latest_bar_time": self.latest_bar_time,
            "latest_completed_bar": self.latest_completed_bar,
            "decision_bar_time": self.decision_bar_time,
            "decision_price": self.decision_price,
            "decision": self.decision,
            "detail": self.detail,
            "rule_status": self.rule_status,
            "triggered": bool(self.triggered),
        }


@dataclass
class CapitalSmartExitEvent:
    smart_exit_id: str = ""
    product: str = ""
    market_type: str = ""
    account_type: str = ""
    full_account: str = ""
    capital_symbol: str = ""
    exchange_no: str = ""
    settle_ym: str = ""
    position_side: str = SIDE_LONG
    qty: int = 1
    tp_price: float = 0.0
    sl_price: float = 0.0
    trigger_reason: str = ""
    trigger_bar_time: str = ""
    trigger_price: float | None = None
    real_trade: bool = False
    sent_live_order: bool = False
    return_code: int | None = None
    return_message: str = ""
    order_message: str = ""
    event_time: str = ""

    @classmethod
    def from_smart_exit(
        cls,
        smart_exit: CapitalSmartExit,
        *,
        trigger_reason: str,
        trigger_bar_time: str,
        trigger_price: float | None,
    ) -> "CapitalSmartExitEvent":
        return cls(
            smart_exit_id=smart_exit.id,
            product=smart_exit.product,
            market_type=smart_exit.market_type,
            account_type=smart_exit.account_type,
            full_account=smart_exit.full_account,
            capital_symbol=smart_exit.capital_symbol,
            exchange_no=smart_exit.exchange_no,
            settle_ym=smart_exit.settle_ym,
            position_side=smart_exit.position_side,
            qty=int(smart_exit.qty),
            tp_price=float(smart_exit.tp_price),
            sl_price=float(smart_exit.sl_price),
            trigger_reason=trigger_reason,
            trigger_bar_time=trigger_bar_time,
            trigger_price=trigger_price,
            real_trade=bool(smart_exit.real_trade),
            event_time=iso_now(),
        )

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalSmartExitEvent":
        return cls(
            smart_exit_id=str(payload.get("smart_exit_id", "")).strip(),
            product=str(payload.get("product", "")).strip(),
            market_type=str(payload.get("market_type", "")).strip(),
            account_type=str(payload.get("account_type", "")).strip(),
            full_account=str(payload.get("full_account", payload.get("account", ""))).strip(),
            capital_symbol=str(payload.get("capital_symbol", payload.get("symbol", ""))).strip(),
            exchange_no=str(payload.get("exchange_no", "")).strip(),
            settle_ym=str(payload.get("settle_ym", "")).strip(),
            position_side=normalize_side(str(payload.get("position_side", SIDE_LONG))),
            qty=max(0, _int_value(payload.get("qty", 1), 1)),
            tp_price=_float_value(payload.get("tp_price", 0.0), 0.0),
            sl_price=_float_value(payload.get("sl_price", 0.0), 0.0),
            trigger_reason=str(payload.get("trigger_reason", "")).strip(),
            trigger_bar_time=str(payload.get("trigger_bar_time", "")).strip(),
            trigger_price=_optional_float(payload.get("trigger_price")),
            real_trade=_bool_value(payload.get("real_trade", False)),
            sent_live_order=_bool_value(payload.get("sent_live_order", False)),
            return_code=_optional_int(payload.get("return_code")),
            return_message=str(payload.get("return_message", "")).strip(),
            order_message=str(payload.get("order_message", "")).strip(),
            event_time=str(payload.get("event_time", "")).strip() or iso_now(),
        )

    def to_log_row(self) -> dict[str, Any]:
        return {
            "event_time": self.event_time or iso_now(),
            "smart_exit_id": self.smart_exit_id,
            "product": self.product,
            "market_type": self.market_type,
            "account_type": self.account_type,
            "account": mask_capital_identifier(self.full_account),
            "symbol": self.capital_symbol,
            "exchange_no": self.exchange_no,
            "settle_ym": self.settle_ym,
            "position_side": self.position_side,
            "qty": int(self.qty),
            "tp_price": self.tp_price,
            "sl_price": self.sl_price,
            "trigger_reason": self.trigger_reason,
            "trigger_bar_time": self.trigger_bar_time,
            "trigger_price": self.trigger_price,
            "real_trade": bool(self.real_trade),
            "sent_live_order": bool(self.sent_live_order),
            "return_code": self.return_code,
            "return_message": self.return_message,
            "order_message": self.order_message,
        }


@dataclass
class CapitalSmartEntryEvent:
    smart_entry_id: str = ""
    product: str = ""
    market_type: str = ""
    account_type: str = ""
    full_account: str = ""
    capital_symbol: str = ""
    exchange_no: str = ""
    settle_ym: str = ""
    entry_side: str = SIDE_LONG
    qty: int = 1
    breakout_price: float = 0.0
    breakdown_price: float = 0.0
    trigger_reason: str = ""
    trigger_bar_time: str = ""
    trigger_price: float | None = None
    real_trade: bool = False
    sent_live_order: bool = False
    return_code: int | None = None
    return_message: str = ""
    order_message: str = ""
    event_time: str = ""

    @classmethod
    def from_smart_entry(
        cls,
        smart_entry: CapitalSmartEntry,
        *,
        trigger_reason: str,
        trigger_bar_time: str,
        trigger_price: float | None,
        entry_side: str | None = None,
    ) -> "CapitalSmartEntryEvent":
        side = normalize_side(entry_side or smart_entry.entry_side or smart_entry.position_side)
        return cls(
            smart_entry_id=smart_entry.id,
            product=smart_entry.product,
            market_type=smart_entry.market_type,
            account_type=smart_entry.account_type,
            full_account=smart_entry.full_account,
            capital_symbol=smart_entry.capital_symbol,
            exchange_no=smart_entry.exchange_no,
            settle_ym=smart_entry.settle_ym,
            entry_side=side,
            qty=int(smart_entry.qty),
            breakout_price=float(smart_entry.breakout_price),
            breakdown_price=float(smart_entry.breakdown_price),
            trigger_reason=trigger_reason,
            trigger_bar_time=trigger_bar_time,
            trigger_price=trigger_price,
            real_trade=bool(smart_entry.real_trade),
            event_time=iso_now(),
        )

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CapitalSmartEntryEvent":
        return cls(
            smart_entry_id=str(payload.get("smart_entry_id", "")).strip(),
            product=str(payload.get("product", "")).strip(),
            market_type=str(payload.get("market_type", "")).strip(),
            account_type=str(payload.get("account_type", "")).strip(),
            full_account=str(payload.get("full_account", payload.get("account", ""))).strip(),
            capital_symbol=str(payload.get("capital_symbol", payload.get("symbol", ""))).strip(),
            exchange_no=str(payload.get("exchange_no", "")).strip(),
            settle_ym=str(payload.get("settle_ym", "")).strip(),
            entry_side=normalize_side(str(payload.get("entry_side", SIDE_LONG))),
            qty=max(0, _int_value(payload.get("qty", 1), 1)),
            breakout_price=_float_value(payload.get("breakout_price", 0.0), 0.0),
            breakdown_price=_float_value(payload.get("breakdown_price", 0.0), 0.0),
            trigger_reason=str(payload.get("trigger_reason", "")).strip(),
            trigger_bar_time=str(payload.get("trigger_bar_time", "")).strip(),
            trigger_price=_optional_float(payload.get("trigger_price")),
            real_trade=_bool_value(payload.get("real_trade", False)),
            sent_live_order=_bool_value(payload.get("sent_live_order", False)),
            return_code=_optional_int(payload.get("return_code")),
            return_message=str(payload.get("return_message", "")).strip(),
            order_message=str(payload.get("order_message", "")).strip(),
            event_time=str(payload.get("event_time", "")).strip() or iso_now(),
        )

    def to_log_row(self) -> dict[str, Any]:
        return {
            "event_time": self.event_time or iso_now(),
            "smart_entry_id": self.smart_entry_id,
            "product": self.product,
            "market_type": self.market_type,
            "account_type": self.account_type,
            "account": mask_capital_identifier(self.full_account),
            "symbol": self.capital_symbol,
            "exchange_no": self.exchange_no,
            "settle_ym": self.settle_ym,
            "entry_side": normalize_side(self.entry_side),
            "qty": int(self.qty),
            "breakout_price": self.breakout_price,
            "breakdown_price": self.breakdown_price,
            "trigger_reason": self.trigger_reason,
            "trigger_bar_time": self.trigger_bar_time,
            "trigger_price": self.trigger_price,
            "real_trade": bool(self.real_trade),
            "sent_live_order": bool(self.sent_live_order),
            "return_code": self.return_code,
            "return_message": self.return_message,
            "order_message": self.order_message,
        }


class BrokerAdapter:
    def send_future_order(self, order: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class PaperBroker(BrokerAdapter):
    def send_future_order(self, order: dict[str, Any]) -> dict[str, Any]:
        return {"mode": "paper", "accepted": True, "order": dict(order)}


class CapitalSkcomBroker(BrokerAdapter):
    def __init__(self, capital_api_root: str | Path) -> None:
        self.capital_api_root = Path(capital_api_root)

    def send_future_order(self, order: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("Capital SKCOM live order routing is intentionally disabled in v1.")


def config_dir(base_dir: Path) -> Path:
    return Path(base_dir) / CONFIG_DIR_NAME


def watch_config_path(base_dir: Path) -> Path:
    return config_dir(base_dir) / WATCH_CONFIG_FILENAME


def paper_trades_path(base_dir: Path) -> Path:
    return config_dir(base_dir) / PAPER_TRADES_FILENAME


def capital_h1k_dir(base_dir: Path) -> Path:
    return Path(base_dir) / CAPITAL_DATA_DIR_NAME / CAPITAL_H1K_DIR_NAME


def capital_log_dir(base_dir: Path) -> Path:
    return Path(base_dir) / CAPITAL_DATA_DIR_NAME / CAPITAL_LOG_DIR_NAME


def capital_log_path(base_dir: Path, log_date: Any = None) -> Path:
    if log_date is None:
        date_text = datetime.now().strftime("%Y%m%d")
    else:
        try:
            date_text = pd.Timestamp(log_date).strftime("%Y%m%d")
        except Exception:
            date_text = datetime.now().strftime("%Y%m%d")
    return capital_log_dir(base_dir) / f"capital_api_{date_text}.log"


def capital_order_dir(base_dir: Path) -> Path:
    return Path(base_dir) / CAPITAL_DATA_DIR_NAME / CAPITAL_ORDER_DIR_NAME


def live_orders_path(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / LIVE_ORDERS_FILENAME


def capital_flow_events_path(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / CAPITAL_FLOW_EVENTS_FILENAME


def smart_exit_events_path(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / SMART_EXIT_EVENTS_FILENAME


def smart_entry_events_path(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / SMART_ENTRY_EVENTS_FILENAME


def normalize_smart_audit_kind(value: Any) -> str:
    kind = str(value or "").strip().lower()
    if kind not in {"entry", "exit"}:
        raise ValueError(f"Unsupported smart audit kind: {value}")
    return kind


def smart_order_audit_root(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / SMART_AUDIT_DIR_NAME


def smart_order_h1k_root(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / SMART_H1K_DIR_NAME


def smart_order_audit_dir(base_dir: Path, order_kind: Any, order_id: Any) -> Path:
    kind = normalize_smart_audit_kind(order_kind)
    safe_id = safe_capital_product_filename(str(order_id or "").strip())
    if not safe_id:
        raise ValueError("Smart audit order id is required.")
    root = smart_order_audit_root(base_dir) / kind
    path = root / safe_id
    if path.resolve().parent != root.resolve():
        raise ValueError(f"Unsafe smart audit order id: {order_id}")
    return path


def smart_order_h1k_dir(base_dir: Path, order_kind: Any, order_id: Any) -> Path:
    kind = normalize_smart_audit_kind(order_kind)
    safe_id = safe_capital_product_filename(str(order_id or "").strip())
    if not safe_id:
        raise ValueError("Smart H1K order id is required.")
    root = smart_order_h1k_root(base_dir) / kind
    path = root / safe_id
    if path.resolve().parent != root.resolve():
        raise ValueError(f"Unsafe smart H1K order id: {order_id}")
    return path


def smart_order_audit_metadata_path(base_dir: Path, order_kind: Any, order_id: Any) -> Path:
    return smart_order_audit_dir(base_dir, order_kind, order_id) / "metadata.json"


def smart_order_h1_audit_path(base_dir: Path, order_kind: Any, order_id: Any) -> Path:
    return smart_order_audit_dir(base_dir, order_kind, order_id) / "h1_updates.csv"


def smart_order_h1k_path(base_dir: Path, order_kind: Any, order_id: Any) -> Path:
    return smart_order_h1k_dir(base_dir, order_kind, order_id) / "h1k.csv"


def smart_order_event_audit_path(base_dir: Path, order_kind: Any, order_id: Any) -> Path:
    return smart_order_audit_dir(base_dir, order_kind, order_id) / "events.csv"


def virtual_orders_path(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / VIRTUAL_ORDERS_FILENAME


def virtual_smart_exit_events_path(base_dir: Path) -> Path:
    return capital_order_dir(base_dir) / VIRTUAL_SMART_EXIT_EVENTS_FILENAME


def mask_capital_identifier(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 2:
        return "*" * len(text)
    if len(text) <= 4:
        return f"{text[0]}***{text[-1]}"
    return f"{text[:2]}***{text[-2:]}"


def write_capital_file_log(base_dir: Path | None, event: str, level: str = "INFO", **details: Any) -> None:
    if base_dir is None:
        return
    safe_details = _sanitize_capital_log_value(details)
    path = capital_log_path(Path(base_dir))
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"AIW_Boxva.capital.{Path(base_dir).resolve()}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    log_level = getattr(logging, str(level).upper(), logging.INFO)
    try:
        logger.log(
            log_level,
            "%s %s",
            str(event).strip() or "capital_event",
            json.dumps(safe_details, ensure_ascii=False, sort_keys=True, default=str),
        )
    finally:
        logger.removeHandler(handler)
        handler.close()


def safe_capital_product_filename(product: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._=-]+", "_", str(product).strip())
    cleaned = cleaned.strip(" ._")
    if not cleaned or cleaned in {".", ".."}:
        cleaned = "product"
    return cleaned


def capital_h1k_path(base_dir: Path, product: str) -> Path:
    root = capital_h1k_dir(base_dir)
    path = root / f"{safe_capital_product_filename(product)}.csv"
    resolved_root = root.resolve()
    resolved_path = path.resolve()
    if resolved_path.parent != resolved_root:
        raise ValueError(f"Unsafe capital product path: {product}")
    return path


def load_watch_config(base_dir: Path) -> WatchConfig:
    path = watch_config_path(base_dir)
    if not path.exists():
        return WatchConfig()
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return WatchConfig()
    return WatchConfig.from_dict(payload if isinstance(payload, dict) else {})


def save_watch_config(base_dir: Path, config: WatchConfig) -> None:
    path = watch_config_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def load_paper_trades(base_dir: Path) -> pd.DataFrame:
    path = paper_trades_path(base_dir)
    if not path.exists():
        return pd.DataFrame(columns=PAPER_TRADE_COLUMNS)
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.DataFrame(columns=PAPER_TRADE_COLUMNS)
    for column in PAPER_TRADE_COLUMNS:
        if column not in df.columns:
            df[column] = pd.NA
    return df.loc[:, PAPER_TRADE_COLUMNS]


def load_live_orders(base_dir: Path) -> pd.DataFrame:
    path = live_orders_path(base_dir)
    if not path.exists():
        return pd.DataFrame(columns=LIVE_ORDER_COLUMNS)
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.DataFrame(columns=LIVE_ORDER_COLUMNS)
    for column in LIVE_ORDER_COLUMNS:
        if column not in df.columns:
            df[column] = pd.NA
    return df.loc[:, LIVE_ORDER_COLUMNS]


def load_capital_flow_events(base_dir: Path) -> pd.DataFrame:
    path = capital_flow_events_path(base_dir)
    if not path.exists():
        return pd.DataFrame(columns=CAPITAL_FLOW_EVENT_COLUMNS)
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.DataFrame(columns=CAPITAL_FLOW_EVENT_COLUMNS)
    for column in CAPITAL_FLOW_EVENT_COLUMNS:
        if column not in df.columns:
            df[column] = pd.NA
    return df.loc[:, CAPITAL_FLOW_EVENT_COLUMNS]


def append_paper_trades(base_dir: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path = paper_trades_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    new_df = pd.DataFrame(rows)
    for column in PAPER_TRADE_COLUMNS:
        if column not in new_df.columns:
            new_df[column] = pd.NA
    new_df = new_df.loc[:, PAPER_TRADE_COLUMNS]
    if path.exists():
        old = load_paper_trades(base_dir)
        out = pd.concat([old, new_df], ignore_index=True)
    else:
        out = new_df
    out.to_csv(path, index=False, encoding="utf-8-sig")


def _capital_flow_details_json(details: Any) -> str:
    if details in (None, ""):
        return ""
    safe_details = _sanitize_capital_log_value(details)
    try:
        return json.dumps(safe_details, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return json.dumps(str(safe_details), ensure_ascii=False)


def append_capital_flow_event(
    base_dir: Path | None,
    *,
    source: str,
    stage: str,
    status: str = "",
    flow_id: str = "",
    product: str = "",
    market_type: str = "",
    signal_product: str = "",
    quote_symbol: str = "",
    account_type: str = "",
    account: str = "",
    symbol: str = "",
    exchange_no: str = "",
    settle_ym: str = "",
    side: str = "",
    qty: Any = "",
    price_type: str = "",
    new_close: str = "",
    request_id: Any = "",
    rule_id: Any = "",
    elapsed_ms: Any = "",
    return_code: Any = "",
    message: str = "",
    details: Any = None,
    event_time: str = "",
) -> None:
    if base_dir is None:
        return
    path = capital_flow_events_path(Path(base_dir))
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = {
        "event_time": str(event_time or iso_now()),
        "flow_id": str(flow_id or uuid.uuid4().hex),
        "source": str(source or "").strip(),
        "stage": str(stage or "").strip().upper(),
        "status": str(status or "").strip(),
        "product": str(product or "").strip(),
        "market_type": str(market_type or "").strip(),
        "signal_product": str(signal_product or "").strip(),
        "quote_symbol": str(quote_symbol or "").strip(),
        "account_type": str(account_type or "").strip(),
        "account": mask_capital_identifier(account),
        "symbol": str(symbol or "").strip(),
        "exchange_no": str(exchange_no or "").strip(),
        "settle_ym": str(settle_ym or "").strip(),
        "side": str(side or "").strip(),
        "qty": qty,
        "price_type": str(price_type or "").strip(),
        "new_close": str(new_close or "").strip(),
        "request_id": request_id,
        "rule_id": str(rule_id or "").strip(),
        "elapsed_ms": elapsed_ms,
        "return_code": return_code,
        "message": str(message or "").strip(),
        "details_json": _capital_flow_details_json(details),
    }
    with _CAPITAL_FLOW_LOCK:
        pd.DataFrame([normalized], columns=CAPITAL_FLOW_EVENT_COLUMNS).to_csv(
            path,
            mode="a",
            header=not path.exists() or path.stat().st_size <= 0,
            index=False,
            encoding="utf-8-sig",
        )


def append_capital_order_flow_event(
    base_dir: Path | None,
    *,
    source: str,
    stage: str,
    request: CapitalOrderRequest | dict[str, Any] | None = None,
    status: str = "",
    flow_id: str = "",
    request_id: Any = "",
    rule_id: Any = "",
    elapsed_ms: Any = "",
    return_code: Any = "",
    message: str = "",
    details: Any = None,
    signal_product: str = "",
    quote_symbol: str = "",
    event_time: str = "",
) -> None:
    order_request = (
        request
        if isinstance(request, CapitalOrderRequest)
        else CapitalOrderRequest.from_dict(request or {})
    )
    append_capital_flow_event(
        base_dir,
        source=source,
        stage=stage,
        status=status,
        flow_id=flow_id,
        product=order_request.product,
        market_type=order_request.market_type,
        signal_product=signal_product,
        quote_symbol=quote_symbol,
        account_type=order_request.account_type,
        account=order_request.full_account,
        symbol=order_request.capital_symbol,
        exchange_no=order_request.exchange_no,
        settle_ym=order_request.settle_ym,
        side=order_request.side,
        qty=order_request.qty,
        price_type=order_request.price_type,
        new_close=order_request.new_close,
        request_id=request_id,
        rule_id=rule_id,
        elapsed_ms=elapsed_ms,
        return_code=return_code,
        message=message,
        details=details,
        event_time=event_time,
    )


def append_live_order(base_dir: Path, result: CapitalOrderResult) -> None:
    path = live_orders_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = result.to_log_row()
    new_df = pd.DataFrame([row])
    for column in LIVE_ORDER_COLUMNS:
        if column not in new_df.columns:
            new_df[column] = pd.NA
    new_df = new_df.loc[:, LIVE_ORDER_COLUMNS]
    if path.exists():
        old = _read_existing_log_csv(path, LIVE_ORDER_COLUMNS)
        for column in LIVE_ORDER_COLUMNS:
            if column not in old.columns:
                old[column] = pd.NA
        out = pd.concat([old.loc[:, LIVE_ORDER_COLUMNS], new_df], ignore_index=True)
    else:
        out = new_df
    out.to_csv(path, index=False, encoding="utf-8-sig")


def append_smart_exit_events(base_dir: Path, events: list[CapitalSmartExitEvent | dict[str, Any]]) -> None:
    if not events:
        return
    path = smart_exit_events_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for event in events:
        if isinstance(event, CapitalSmartExitEvent):
            rows.append(event.to_log_row())
        elif isinstance(event, dict):
            rows.append(CapitalSmartExitEvent.from_dict(event).to_log_row())
    if not rows:
        return
    new_df = pd.DataFrame(rows)
    for column in SMART_EXIT_EVENT_COLUMNS:
        if column not in new_df.columns:
            new_df[column] = pd.NA
    new_df = new_df.loc[:, SMART_EXIT_EVENT_COLUMNS]
    if path.exists():
        old = _read_existing_log_csv(path, SMART_EXIT_EVENT_COLUMNS)
        for column in SMART_EXIT_EVENT_COLUMNS:
            if column not in old.columns:
                old[column] = pd.NA
        out = pd.concat([old.loc[:, SMART_EXIT_EVENT_COLUMNS], new_df], ignore_index=True)
    else:
        out = new_df
    out.to_csv(path, index=False, encoding="utf-8-sig")


def append_smart_entry_events(base_dir: Path, events: list[CapitalSmartEntryEvent | dict[str, Any]]) -> None:
    if not events:
        return
    path = smart_entry_events_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for event in events:
        if isinstance(event, CapitalSmartEntryEvent):
            rows.append(event.to_log_row())
        elif isinstance(event, dict):
            rows.append(CapitalSmartEntryEvent.from_dict(event).to_log_row())
    if not rows:
        return
    new_df = pd.DataFrame(rows)
    for column in SMART_ENTRY_EVENT_COLUMNS:
        if column not in new_df.columns:
            new_df[column] = pd.NA
    new_df = new_df.loc[:, SMART_ENTRY_EVENT_COLUMNS]
    if path.exists():
        old = _read_existing_log_csv(path, SMART_ENTRY_EVENT_COLUMNS)
        for column in SMART_ENTRY_EVENT_COLUMNS:
            if column not in old.columns:
                old[column] = pd.NA
        out = pd.concat([old.loc[:, SMART_ENTRY_EVENT_COLUMNS], new_df], ignore_index=True)
    else:
        out = new_df
    out.to_csv(path, index=False, encoding="utf-8-sig")


def initialize_smart_order_audit(
    base_dir: Path,
    order_kind: Any,
    smart_order: CapitalSmartOrderBase,
    *,
    signal_product: str = "",
    quote_symbol: str = "",
) -> Path:
    kind = normalize_smart_audit_kind(order_kind)
    path = smart_order_audit_metadata_path(base_dir, kind, smart_order.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    rule = smart_order.to_dict()
    rule["login_id"] = mask_capital_identifier(rule.get("login_id"))
    rule["full_account"] = mask_capital_identifier(rule.get("full_account"))
    payload = {
        "order_kind": kind,
        "order_id": smart_order.id,
        "order_product": smart_order.product,
        "signal_product": str(signal_product or smart_order.product).strip(),
        "quote_symbol": str(quote_symbol or "").strip(),
        "created_at": smart_order.created_at or iso_now(),
        "active_from": smart_order.active_from,
        "active_until": smart_order.active_until or smart_order.stop_at,
        "rule": rule,
    }
    temp_path = path.with_suffix(".json.tmp")
    with _SMART_AUDIT_LOCK:
        temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp_path, path)
    return path


def _smart_audit_compare_value(value: Any) -> Any:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, (int, float)):
        return round(float(value), 10)
    return str(value).strip()


def _smart_audit_fingerprint(row: dict[str, Any], columns: list[str]) -> tuple[Any, ...]:
    return tuple(_smart_audit_compare_value(row.get(column)) for column in columns)


def _read_smart_audit_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size <= 0:
        return pd.DataFrame(columns=columns)
    try:
        out = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.DataFrame(columns=columns)
    for column in columns:
        if column not in out.columns:
            out[column] = pd.NA
    return out.loc[:, columns]


def append_smart_order_h1_audit(
    base_dir: Path,
    order_kind: Any,
    order_id: Any,
    row: dict[str, Any],
) -> bool:
    kind = normalize_smart_audit_kind(order_kind)
    path = smart_order_h1_audit_path(base_dir, kind, order_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = {column: row.get(column, "") for column in SMART_ORDER_H1_AUDIT_COLUMNS}
    normalized["observed_at"] = str(normalized.get("observed_at") or iso_now())
    normalized["order_kind"] = kind
    normalized["order_id"] = str(order_id or "").strip()
    compare_columns = [
        column
        for column in SMART_ORDER_H1_AUDIT_COLUMNS
        if column not in {"observed_at", "evaluation_now", "quote_time"}
    ]
    with _SMART_AUDIT_LOCK:
        old = _read_smart_audit_csv(path, SMART_ORDER_H1_AUDIT_COLUMNS)
        same_bar = old.loc[old["bar_time"].astype(str) == str(normalized.get("bar_time", ""))]
        if not same_bar.empty:
            previous = same_bar.iloc[-1].to_dict()
            if _smart_audit_fingerprint(previous, compare_columns) == _smart_audit_fingerprint(
                normalized, compare_columns
            ):
                return False
        pd.DataFrame([normalized], columns=SMART_ORDER_H1_AUDIT_COLUMNS).to_csv(
            path,
            mode="a",
            header=not path.exists() or path.stat().st_size <= 0,
            index=False,
            encoding="utf-8-sig",
        )
    return True


def append_smart_order_audit_event(
    base_dir: Path,
    order_kind: Any,
    order_id: Any,
    event: str,
    **details: Any,
) -> bool:
    kind = normalize_smart_audit_kind(order_kind)
    path = smart_order_event_audit_path(base_dir, kind, order_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = {
        "event_id": str(details.get("event_id") or uuid.uuid4().hex),
        "event_time": str(details.get("event_time") or iso_now()),
        "order_kind": kind,
        "order_id": str(order_id or "").strip(),
        "order_product": str(details.get("order_product") or "").strip(),
        "signal_product": str(details.get("signal_product") or "").strip(),
        "event": str(event or "").strip().upper(),
        "bar_time": str(details.get("bar_time") or "").strip(),
        "price": details.get("price"),
        "rule_status": str(details.get("rule_status") or "").strip(),
        "decision": str(details.get("decision") or "").strip(),
        "message": str(details.get("message") or "").strip(),
        "return_code": details.get("return_code"),
    }
    compare_columns = [
        column
        for column in SMART_ORDER_AUDIT_EVENT_COLUMNS
        if column not in {"event_id", "event_time"}
    ]
    wrote = False
    with _SMART_AUDIT_LOCK:
        old = _read_smart_audit_csv(path, SMART_ORDER_AUDIT_EVENT_COLUMNS)
        if not old.empty:
            previous = old.iloc[-1].to_dict()
            if _smart_audit_fingerprint(previous, compare_columns) == _smart_audit_fingerprint(
                normalized, compare_columns
            ):
                return False
        pd.DataFrame([normalized], columns=SMART_ORDER_AUDIT_EVENT_COLUMNS).to_csv(
            path,
            mode="a",
            header=not path.exists() or path.stat().st_size <= 0,
            index=False,
            encoding="utf-8-sig",
        )
        wrote = True
    if wrote:
        append_capital_flow_event(
            base_dir,
            source=f"smart_{kind}",
            stage=normalized["event"],
            status=normalized["rule_status"],
            flow_id=f"smart_{kind}:{normalized['order_id']}",
            product=normalized["order_product"],
            signal_product=normalized["signal_product"],
            rule_id=normalized["order_id"],
            return_code=normalized["return_code"],
            message=normalized["message"],
            details={
                "smart_audit_event_id": normalized["event_id"],
                "bar_time": normalized["bar_time"],
                "price": normalized["price"],
                "decision": normalized["decision"],
            },
            event_time=normalized["event_time"],
        )
    return wrote


def load_smart_order_h1_audit(
    base_dir: Path,
    order_kind: Any,
    order_id: Any,
    *,
    latest_per_bar: bool = True,
) -> pd.DataFrame:
    path = smart_order_h1_audit_path(base_dir, order_kind, order_id)
    out = _read_smart_audit_csv(path, SMART_ORDER_H1_AUDIT_COLUMNS)
    if out.empty:
        return out
    if latest_per_bar:
        out = out.drop_duplicates("bar_time", keep="last")
    return out.sort_values(["bar_time", "observed_at"]).reset_index(drop=True)


def load_smart_order_audit_events(base_dir: Path, order_kind: Any, order_id: Any) -> pd.DataFrame:
    path = smart_order_event_audit_path(base_dir, order_kind, order_id)
    out = _read_smart_audit_csv(path, SMART_ORDER_AUDIT_EVENT_COLUMNS)
    if out.empty:
        return out
    return out.sort_values("event_time").reset_index(drop=True)


def list_smart_order_audits(base_dir: Path, order_kind: Any) -> list[dict[str, Any]]:
    kind = normalize_smart_audit_kind(order_kind)
    root = smart_order_audit_root(base_dir) / kind
    if not root.exists():
        return []
    rows: list[dict[str, Any]] = []
    for rule_dir in root.iterdir():
        if not rule_dir.is_dir():
            continue
        metadata_path = rule_dir / "metadata.json"
        payload: dict[str, Any] = {}
        if metadata_path.exists():
            try:
                loaded = json.loads(metadata_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    payload = loaded
            except Exception:
                payload = {}
        payload.setdefault("order_kind", kind)
        payload.setdefault("order_id", rule_dir.name)
        payload.setdefault("order_product", "")
        payload.setdefault("signal_product", "")
        payload.setdefault("created_at", "")
        rows.append(payload)
    rows.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    return rows


def smart_order_h1_audit_rows(
    smart_order: CapitalSmartOrderBase,
    h1_df: pd.DataFrame,
    audit: CapitalSmartEvaluationAudit,
    *,
    quote_snapshot: dict[str, Any] | CapitalQuoteSnapshot | None = None,
    quote_symbol: str = "",
    quote_source: str = "",
) -> list[dict[str, Any]]:
    bars = _clean_h1_bars(h1_df)
    if bars.empty:
        return []
    evaluation_now = audit.evaluation_now or iso_now()
    completed = completed_h1_bars(bars, now=evaluation_now)
    completed_times = {
        format_timestamp(value)
        for value in completed.get("Date", pd.Series(dtype="datetime64[ns]")).tolist()
    }
    created_at = normalize_capital_timestamp(smart_order.created_at)
    active_from = normalize_capital_timestamp(smart_order.active_from)
    starts = [value for value in (created_at, active_from) if not pd.isna(value)]
    audit_start = max(starts) if starts else pd.NaT
    if not pd.isna(audit_start):
        bars = bars.loc[bars["Date"] + pd.Timedelta(hours=1) >= pd.Timestamp(audit_start)]
    if bars.empty:
        return []
    quote = (
        quote_snapshot
        if isinstance(quote_snapshot, CapitalQuoteSnapshot)
        else CapitalQuoteSnapshot.from_dict(quote_snapshot)
    )
    latest_bar_time = format_timestamp(bars.iloc[-1]["Date"])
    selected_times = {latest_bar_time}
    if audit.decision_bar_time:
        selected_times.add(str(audit.decision_bar_time))
    last_checked_before = parse_timestamp(audit.last_checked_before)
    if not pd.isna(last_checked_before):
        for value in completed.get("Date", pd.Series(dtype="datetime64[ns]")).tolist():
            if pd.Timestamp(value) > last_checked_before:
                selected_times.add(format_timestamp(value))
    rows: list[dict[str, Any]] = []
    for _, bar in bars.iterrows():
        bar_time = format_timestamp(bar["Date"])
        if bar_time not in selected_times:
            continue
        complete = bar_time in completed_times
        decision = "K_COMPLETED" if complete else "K_FORMING"
        detail = ""
        if bar_time == audit.decision_bar_time:
            decision = audit.decision or decision
            detail = audit.detail
        is_latest = bar_time == latest_bar_time
        rows.append(
            {
                "observed_at": iso_now(),
                "order_kind": audit.order_kind,
                "order_id": smart_order.id,
                "order_product": smart_order.product,
                "signal_product": audit.signal_product or smart_order.product,
                "quote_symbol": str(quote_symbol or quote.quote_symbol or "").strip(),
                "bar_time": bar_time,
                "bar_status": "已完成" if complete else "形成中",
                "open": float(bar["Open"]),
                "high": float(bar["High"]),
                "low": float(bar["Low"]),
                "close": float(bar["Close"]),
                "volume": float(bar.get("Volume", 0) or 0),
                "quote_price": quote.price if is_latest else None,
                "quote_time": quote.received_at if is_latest else "",
                "quote_source": str(quote_source or quote.source or "").strip(),
                "evaluation_now": evaluation_now,
                "last_checked_before": audit.last_checked_before,
                "last_checked_after": audit.last_checked_after,
                "decision": decision,
                "decision_detail": detail,
                "rule_status": audit.rule_status,
            }
        )
    return rows


def smart_order_quote_wait_audit_row(
    smart_order: CapitalSmartOrderBase,
    *,
    order_kind: Any,
    signal_product: str = "",
    quote_symbol: str = "",
    quote_snapshot: dict[str, Any] | CapitalQuoteSnapshot | None = None,
    evaluation_now: Any = None,
    decision: str = "NO_FRESH_QUOTE",
    decision_detail: str = "尚未收到最新報價",
    quote_source: str = "",
) -> dict[str, Any]:
    now_text = format_timestamp(evaluation_now if evaluation_now is not None else datetime.now()) or iso_now()
    now_ts = normalize_capital_timestamp(now_text)
    bar_time = ""
    if not pd.isna(now_ts):
        bar_time = format_timestamp(pd.Timestamp(now_ts).floor("h"))
    quote = (
        quote_snapshot
        if isinstance(quote_snapshot, CapitalQuoteSnapshot)
        else CapitalQuoteSnapshot.from_dict(quote_snapshot)
    )
    return {
        "observed_at": iso_now(),
        "order_kind": normalize_smart_audit_kind(order_kind),
        "order_id": smart_order.id,
        "order_product": smart_order.product,
        "signal_product": str(signal_product or smart_order.product).strip(),
        "quote_symbol": str(quote_symbol or quote.quote_symbol or "").strip(),
        "bar_time": bar_time,
        "bar_status": "等待報價",
        "open": "",
        "high": "",
        "low": "",
        "close": "",
        "volume": "",
        "quote_price": quote.price,
        "quote_time": quote.received_at,
        "quote_source": str(quote_source or quote.source or "").strip(),
        "evaluation_now": now_text,
        "last_checked_before": smart_order.last_checked_bar,
        "last_checked_after": smart_order.last_checked_bar,
        "decision": str(decision or "NO_FRESH_QUOTE").strip(),
        "decision_detail": str(decision_detail or "尚未收到最新報價").strip(),
        "rule_status": smart_order.status,
    }


def append_virtual_order(base_dir: Path, row: dict[str, Any]) -> None:
    path = virtual_orders_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(row)
    payload.setdefault("submitted_at", iso_now())
    payload.setdefault("mode", "virtual")
    new_df = pd.DataFrame([payload])
    for column in VIRTUAL_ORDER_COLUMNS:
        if column not in new_df.columns:
            new_df[column] = pd.NA
    new_df = new_df.loc[:, VIRTUAL_ORDER_COLUMNS]
    if path.exists():
        old = _read_existing_log_csv(path, VIRTUAL_ORDER_COLUMNS)
        for column in VIRTUAL_ORDER_COLUMNS:
            if column not in old.columns:
                old[column] = pd.NA
        out = pd.concat([old.loc[:, VIRTUAL_ORDER_COLUMNS], new_df], ignore_index=True)
    else:
        out = new_df
    out.to_csv(path, index=False, encoding="utf-8-sig")


def append_virtual_smart_exit_event(base_dir: Path, row: CapitalSmartExitEvent | dict[str, Any]) -> None:
    path = virtual_smart_exit_events_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(row, CapitalSmartExitEvent):
        payload = row.to_log_row()
    else:
        payload = dict(row)
    payload.setdefault("event_time", iso_now())
    payload.setdefault("mode", "virtual")
    new_df = pd.DataFrame([payload])
    for column in VIRTUAL_SMART_EXIT_EVENT_COLUMNS:
        if column not in new_df.columns:
            new_df[column] = pd.NA
    new_df = new_df.loc[:, VIRTUAL_SMART_EXIT_EVENT_COLUMNS]
    if path.exists():
        old = _read_existing_log_csv(path, VIRTUAL_SMART_EXIT_EVENT_COLUMNS)
        for column in VIRTUAL_SMART_EXIT_EVENT_COLUMNS:
            if column not in old.columns:
                old[column] = pd.NA
        out = pd.concat([old.loc[:, VIRTUAL_SMART_EXIT_EVENT_COLUMNS], new_df], ignore_index=True)
    else:
        out = new_df
    out.to_csv(path, index=False, encoding="utf-8-sig")


def _read_existing_log_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    try:
        return pd.read_csv(path, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    except Exception:
        return pd.DataFrame(columns=columns)


def load_capital_h1k(path: Path) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    return _clean_h1_bars(df)


def save_capital_h1k(path: Path, df: pd.DataFrame) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = _clean_h1_bars(df)
    write_df = out.copy()
    if not write_df.empty:
        write_df["Date"] = pd.to_datetime(write_df["Date"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
    write_df.to_csv(path, index=False, encoding="utf-8-sig")


def _empty_smart_order_h1k() -> pd.DataFrame:
    return pd.DataFrame(columns=SMART_ORDER_H1K_COLUMNS)


def _normalize_smart_order_h1k(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return _empty_smart_order_h1k()
    out = df.copy()
    for column in SMART_ORDER_H1K_COLUMNS:
        if column not in out.columns:
            out[column] = False if column == "Complete" else ""
    out = out.loc[:, SMART_ORDER_H1K_COLUMNS]
    if "Date" not in out.columns:
        return _empty_smart_order_h1k()
    out = normalize_capital_h1_dates(out)
    for column in ("Open", "High", "Low", "Close", "Volume"):
        out[column] = pd.to_numeric(out[column], errors="coerce")
    out["Complete"] = out["Complete"].map(_truthy_h1_complete_value)
    out = out.dropna(subset=["Date", "Open", "High", "Low", "Close"])
    if out.empty:
        return _empty_smart_order_h1k()
    out = out.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)
    return out.loc[:, SMART_ORDER_H1K_COLUMNS]


def _mark_smart_order_h1k_complete(df: pd.DataFrame, now: Any = None) -> pd.DataFrame:
    out = _normalize_smart_order_h1k(df)
    if out.empty:
        return out
    now_ts = normalize_capital_timestamp(now if now is not None else datetime.now())
    if pd.isna(now_ts):
        return out
    out["Complete"] = out["Complete"] | (out["Date"] + pd.Timedelta(hours=1) <= pd.Timestamp(now_ts))
    return out.loc[:, SMART_ORDER_H1K_COLUMNS]


def load_smart_order_h1k(base_dir: Path, order_kind: Any, order_id: Any, *, now: Any = None) -> pd.DataFrame:
    path = smart_order_h1k_path(base_dir, order_kind, order_id)
    if not path.exists():
        return _empty_smart_order_h1k()
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return _empty_smart_order_h1k()
    return _mark_smart_order_h1k_complete(df, now=now)


def save_smart_order_h1k(base_dir: Path, order_kind: Any, order_id: Any, df: pd.DataFrame) -> Path:
    path = smart_order_h1k_path(base_dir, order_kind, order_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = _normalize_smart_order_h1k(df)
    write_df = out.copy()
    if not write_df.empty:
        write_df["Date"] = pd.to_datetime(write_df["Date"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
    write_df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def initialize_smart_order_h1k(
    base_dir: Path,
    order_kind: Any,
    order_id: Any,
    *,
    overwrite: bool = False,
) -> Path:
    path = smart_order_h1k_path(base_dir, order_kind, order_id)
    if overwrite or not path.exists():
        save_smart_order_h1k(base_dir, order_kind, order_id, _empty_smart_order_h1k())
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    return path


def update_smart_order_h1k_from_quote(
    base_dir: Path,
    order_kind: Any,
    order_id: Any,
    snapshot: CapitalQuoteSnapshot | dict[str, Any] | None,
    *,
    now: Any = None,
    market_type: str = MARKET_OVERSEA_FUTURE,
    active_from: Any = None,
    max_age_seconds: float = 5.0,
    future_tolerance_seconds: float = SMART_QUOTE_FUTURE_TOLERANCE_SECONDS,
) -> tuple[pd.DataFrame, bool, str]:
    quote = snapshot if isinstance(snapshot, CapitalQuoteSnapshot) else CapitalQuoteSnapshot.from_dict(snapshot)
    now_ts = normalize_capital_timestamp(now if now is not None else datetime.now())
    bars = load_smart_order_h1k(base_dir, order_kind, order_id, now=now_ts)
    changed = False

    if quote.price is None or quote.price <= 0:
        save_smart_order_h1k(base_dir, order_kind, order_id, bars)
        return bars, False, "no_quote_price"
    quote_ts = normalize_capital_timestamp(quote.received_at)
    if pd.isna(quote_ts):
        save_smart_order_h1k(base_dir, order_kind, order_id, bars)
        return bars, False, "no_quote_time"
    if pd.isna(now_ts):
        save_smart_order_h1k(base_dir, order_kind, order_id, bars)
        return bars, False, "invalid_evaluation_time"
    age = (pd.Timestamp(now_ts) - pd.Timestamp(quote_ts)).total_seconds()
    if age < -float(future_tolerance_seconds):
        save_smart_order_h1k(base_dir, order_kind, order_id, bars)
        return bars, False, "quote_time_after_evaluation"
    if age > float(max_age_seconds):
        save_smart_order_h1k(base_dir, order_kind, order_id, bars)
        return bars, False, "stale_quote"
    active_from_ts = normalize_capital_timestamp(active_from)
    if not pd.isna(active_from_ts) and pd.Timestamp(quote_ts) < pd.Timestamp(active_from_ts):
        save_smart_order_h1k(base_dir, order_kind, order_id, bars)
        return bars, False, "quote_before_activation"

    bucket = _quote_h1_bucket(quote, market_type)
    if bucket is None:
        save_smart_order_h1k(base_dir, order_kind, order_id, bars)
        return bars, False, "invalid_quote_bucket"
    accepted = True
    price = float(quote.price)
    quote_time_text = format_timestamp(quote_ts)
    quote_symbol = str(quote.quote_symbol or "").strip()
    source = str(quote.source or "").strip() or "capital_quote"

    if bars.empty:
        row_index = None
    else:
        matches = bars.index[bars["Date"] == pd.Timestamp(bucket)].tolist()
        row_index = matches[-1] if matches else None
    complete = bool(pd.Timestamp(now_ts) >= pd.Timestamp(bucket) + pd.Timedelta(hours=1))
    if row_index is None:
        new_row = {
            "Date": pd.Timestamp(bucket),
            "Open": price,
            "High": price,
            "Low": price,
            "Close": price,
            "Volume": 0.0,
            "Complete": complete,
            "Source": source,
            "QuoteSymbol": quote_symbol,
            "FirstQuoteTime": quote_time_text,
            "LastQuoteTime": quote_time_text,
        }
        bars = pd.concat([bars, pd.DataFrame([new_row])], ignore_index=True, sort=False)
        changed = True
    else:
        last_quote_ts = normalize_capital_timestamp(bars.at[row_index, "LastQuoteTime"])
        previous_high = _optional_float(bars.at[row_index, "High"])
        previous_low = _optional_float(bars.at[row_index, "Low"])
        previous_close = _optional_float(bars.at[row_index, "Close"])
        previous_complete = bool(bars.at[row_index, "Complete"])
        previous_source = str(bars.at[row_index, "Source"] or "")
        previous_quote_symbol = str(bars.at[row_index, "QuoteSymbol"] or "")
        previous_first_quote_time = str(bars.at[row_index, "FirstQuoteTime"] or "")
        previous_last_quote_time = str(bars.at[row_index, "LastQuoteTime"] or "")
        if pd.isna(last_quote_ts) or pd.Timestamp(quote_ts) >= pd.Timestamp(last_quote_ts):
            high = previous_high if previous_high is not None else price
            low = previous_low if previous_low is not None else price
            new_high = max(float(high), price)
            new_low = min(float(low), price)
            new_complete = previous_complete or complete
            bars.at[row_index, "High"] = new_high
            bars.at[row_index, "Low"] = new_low
            bars.at[row_index, "Close"] = price
            bars.at[row_index, "Source"] = source
            bars.at[row_index, "QuoteSymbol"] = quote_symbol
            if not str(bars.at[row_index, "FirstQuoteTime"] or "").strip():
                bars.at[row_index, "FirstQuoteTime"] = quote_time_text
            bars.at[row_index, "LastQuoteTime"] = quote_time_text
            bars.at[row_index, "Complete"] = new_complete
            changed = (
                previous_high != new_high
                or previous_low != new_low
                or previous_close != price
                or previous_complete != new_complete
                or previous_source != source
                or previous_quote_symbol != quote_symbol
                or (
                    not previous_first_quote_time.strip()
                    and str(bars.at[row_index, "FirstQuoteTime"] or "") != previous_first_quote_time
                )
                or previous_last_quote_time != quote_time_text
            )
        else:
            new_complete = previous_complete or complete
            bars.at[row_index, "Complete"] = new_complete
            changed = previous_complete != new_complete

    bars = _mark_smart_order_h1k_complete(bars, now=now_ts)
    save_smart_order_h1k(base_dir, order_kind, order_id, bars)
    return bars, accepted, "updated" if changed else "unchanged"


def parse_capital_account_payload(login_id: str, raw: str | None) -> list[CapitalAccount]:
    raw_text = str(raw or "").strip()
    if not raw_text:
        return []
    accounts: list[CapitalAccount] = []
    seen: set[tuple[str, str, str, str]] = set()
    for segment in raw_text.replace("\r", "#").replace("\n", "#").split("#"):
        segment = segment.strip()
        if not segment:
            continue
        fields = [field.strip() for field in segment.split(",")]
        if len(fields) < 4:
            continue
        account_type = fields[0].upper()
        branch = fields[1]
        account = fields[3]
        if account_type not in CAPITAL_ACCOUNT_TYPES or not branch or not account:
            continue
        key = (str(login_id).strip(), account_type, branch, account)
        if key in seen:
            continue
        seen.add(key)
        accounts.append(
            CapitalAccount(
                login_id=str(login_id).strip(),
                account_type=account_type,
                branch=branch,
                account=account,
                full_account=f"{branch}{account}",
                raw=segment,
            )
        )
    return accounts


def _capital_api_assets(capital_api_root: str | Path) -> dict[str, Path | None]:
    root = Path(str(capital_api_root)).expanduser()
    arch_dir = "x64" if platform.architecture()[0] == "64bit" else "x86"
    wrapper_path = root / "SKDLLPythonTester" / "SKDLLPython.py"
    libs_dll = root / "SKDLLPythonTester" / "libs" / "SKCOM.dll"
    component_dll = root / "\u5143\u4ef6" / arch_dir / "SKCOM.dll"
    tester_path = root / "\u5143\u4ef6" / arch_dir / "SKCOMTester.exe"
    dll_path = libs_dll if libs_dll.exists() else component_dll if component_dll.exists() else None
    return {
        "root": root,
        "wrapper_path": wrapper_path,
        "libs_dll": libs_dll,
        "component_dll": component_dll,
        "dll_path": dll_path,
        "tester_path": tester_path,
    }


def capital_skcom_tester_path(capital_api_root: str | Path) -> Path:
    assets = _capital_api_assets(capital_api_root)
    root = Path(assets["root"] or Path(str(capital_api_root)).expanduser())
    preferred = Path(assets["tester_path"] or "")
    candidates = [
        preferred,
        root / "\u5143\u4ef6" / "x64" / "SKCOMTester.exe",
        root / "\u5143\u4ef6" / "x86" / "SKCOMTester.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return preferred


def _legacy_check_capital_api_readiness(capital_api_root: str | Path) -> ReadinessReport:
    root = Path(str(capital_api_root)).expanduser()
    details: dict[str, Any] = {
        "root": str(root),
        "python_architecture": platform.architecture()[0],
        "platform": sys.platform,
    }
    messages: list[str] = [f"Python architecture: {details['python_architecture']}"]

    wrapper_path = root / "SKDLLPythonTester" / "SKDLLPython.py"
    libs_dll = root / "SKDLLPythonTester" / "libs" / "SKCOM.dll"
    arch_dir = "x64" if platform.architecture()[0] == "64bit" else "x86"
    component_dll = root / "元件" / arch_dir / "SKCOM.dll"
    assets = _capital_api_assets(capital_api_root)
    root = assets["root"] or root
    wrapper_path = assets["wrapper_path"] or wrapper_path
    libs_dll = assets["libs_dll"] or libs_dll
    component_dll = assets["component_dll"] or component_dll
    tester_path = assets["tester_path"] or capital_skcom_tester_path(capital_api_root)
    details["root"] = str(root)
    details.update(
        {
            "wrapper_path": str(wrapper_path),
            "wrapper_exists": wrapper_path.exists(),
            "libs_dll": str(libs_dll),
            "libs_dll_exists": libs_dll.exists(),
            "component_dll": str(component_dll),
            "component_dll_exists": component_dll.exists(),
            "tester_path": str(tester_path),
            "tester_exists": tester_path.exists(),
        }
    )

    if not root.exists():
        messages.append(f"CapitalAPI root not found: {root}")
        return ReadinessReport(False, messages, details)
    if wrapper_path.exists():
        messages.append(f"Wrapper found: {wrapper_path}")
    else:
        messages.append(f"Wrapper missing: {wrapper_path}")
    if libs_dll.exists():
        messages.append(f"Wrapper DLL found: {libs_dll}")
    elif component_dll.exists():
        messages.append(f"Component DLL found: {component_dll}")
    else:
        messages.append("SKCOM.dll not found under SKDLLPythonTester/libs or components folder.")
    if tester_path.exists():
        messages.append(f"SKCOMTester found: {tester_path}")
    else:
        messages.append(f"SKCOMTester missing: {tester_path}")

    imported = False
    import_error = ""
    if wrapper_path.exists() and (libs_dll.exists() or component_dll.exists()):
        old_path = list(sys.path)
        dll_dir_handle = None
        try:
            libs_dir = libs_dll.parent if libs_dll.exists() else component_dll.parent
            if hasattr(os, "add_dll_directory"):
                dll_dir_handle = os.add_dll_directory(str(libs_dir))
            sys.path.insert(0, str(wrapper_path.parent))
            module_name = f"_capital_sk_check_{uuid.uuid4().hex}"
            spec = importlib.util.spec_from_file_location(module_name, wrapper_path)
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot create import spec for {wrapper_path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            imported = True
            messages.append("SKDLLPython.py imported successfully.")
        except Exception as exc:
            import_error = str(exc)
            messages.append(f"SKDLLPython.py import failed: {exc}")
        finally:
            sys.path = old_path
            if dll_dir_handle is not None:
                dll_dir_handle.close()
    details["wrapper_imported"] = imported
    details["import_error"] = import_error
    ok = root.exists() and wrapper_path.exists() and (libs_dll.exists() or component_dll.exists()) and imported
    return ReadinessReport(ok, messages, details)


def check_capital_api_readiness(capital_api_root: str | Path) -> ReadinessReport:
    assets = _capital_api_assets(capital_api_root)
    root = Path(assets["root"] or Path(str(capital_api_root)).expanduser())
    wrapper_path = Path(assets["wrapper_path"] or "")
    libs_dll = Path(assets["libs_dll"] or "")
    component_dll = Path(assets["component_dll"] or "")
    dll_path = assets["dll_path"]
    tester_path = Path(assets["tester_path"] or capital_skcom_tester_path(capital_api_root))
    com_available = dll_path is not None and Path(dll_path).exists()
    comtypes_available = importlib.util.find_spec("comtypes") is not None
    details: dict[str, Any] = {
        "root": str(root),
        "python_architecture": platform.architecture()[0],
        "platform": sys.platform,
        "wrapper_path": str(wrapper_path),
        "wrapper_exists": wrapper_path.exists(),
        "libs_dll": str(libs_dll),
        "libs_dll_exists": libs_dll.exists(),
        "component_dll": str(component_dll),
        "component_dll_exists": component_dll.exists(),
        "dll_path": str(dll_path) if dll_path else "",
        "com_available": com_available,
        "comtypes_available": comtypes_available,
        "tester_path": str(tester_path),
        "tester_exists": tester_path.exists(),
    }
    messages: list[str] = [f"Python architecture: {details['python_architecture']}"]

    if not root.exists():
        messages.append(f"CapitalAPI root not found: {root}")
        return ReadinessReport(False, messages, details)
    if libs_dll.exists():
        messages.append(f"Wrapper DLL found: {libs_dll}")
    elif component_dll.exists():
        messages.append(f"Component DLL found: {component_dll}")
    else:
        messages.append("SKCOM.dll not found under SKDLLPythonTester/libs or components folder.")
    if com_available:
        messages.append(f"COM DLL available: {dll_path}")
    else:
        messages.append("COM DLL not available.")
    if comtypes_available:
        messages.append("comtypes installed: COM login path available.")
    else:
        messages.append(
            f"comtypes missing: install with `{sys.executable} -m pip install comtypes` "
            "for standard COM login."
        )
    if wrapper_path.exists():
        messages.append(f"Wrapper found: {wrapper_path}")
    else:
        messages.append(f"Wrapper optional fallback missing: {wrapper_path}")
    if tester_path.exists():
        messages.append(f"SKCOMTester found: {tester_path}")
    else:
        messages.append(f"SKCOMTester missing: {tester_path}")

    imported = False
    import_error = ""
    if wrapper_path.exists() and (libs_dll.exists() or component_dll.exists()):
        old_path = list(sys.path)
        dll_dir_handle = None
        try:
            libs_dir = libs_dll.parent if libs_dll.exists() else component_dll.parent
            if hasattr(os, "add_dll_directory"):
                dll_dir_handle = os.add_dll_directory(str(libs_dir))
            sys.path.insert(0, str(wrapper_path.parent))
            module_name = f"_capital_sk_check_{uuid.uuid4().hex}"
            spec = importlib.util.spec_from_file_location(module_name, wrapper_path)
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot create import spec for {wrapper_path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            imported = True
            messages.append("SKDLLPython.py imported successfully.")
        except Exception as exc:
            import_error = str(exc)
            messages.append(f"SKDLLPython.py import failed: {exc}")
        finally:
            sys.path = old_path
            if dll_dir_handle is not None:
                dll_dir_handle.close()
    wrapper_available = wrapper_path.exists() and (libs_dll.exists() or component_dll.exists()) and imported
    details["wrapper_imported"] = imported
    details["wrapper_available"] = wrapper_available
    details["import_error"] = import_error
    ok = root.exists() and (com_available or wrapper_available)
    return ReadinessReport(ok, messages, details)


class _CapitalOrderEventSink:
    def __init__(self, login_id: str) -> None:
        self.login_id = str(login_id).strip()
        self.raw_segments: list[str] = []
        self.accounts: list[CapitalAccount] = []
        self.open_interest_segments: list[str] = []
        self.open_interest_json_segments: list[str] = []
        self.oversea_open_interest_segments: list[str] = []
        self.open_interest_statuses: list[dict[str, Any]] = []
        self.oversea_open_interest_statuses: list[dict[str, Any]] = []
        self._seen: set[tuple[str, str, str, str]] = set()

    def OnAccount(self, bstrLogInID, bstrAccountData) -> None:  # noqa: N802 - SKCOM event name
        event_login_id = str(bstrLogInID or self.login_id).strip()
        raw = str(bstrAccountData or "").strip()
        if raw:
            self.raw_segments.append(raw)
        for account in parse_capital_account_payload(event_login_id, raw):
            key = (account.login_id, account.account_type, account.branch, account.account)
            if key in self._seen:
                continue
            self._seen.add(key)
            self.accounts.append(account)

    def OnOpenInterest(self, bstrData) -> None:  # noqa: N802 - SKCOM event name
        raw = str(bstrData or "").strip()
        if raw:
            self.open_interest_segments.append(raw)

    def OnOpenInterestJson(self, bstrData) -> None:  # noqa: N802 - SKCOM event name
        raw = str(bstrData or "").strip()
        if raw:
            self.open_interest_json_segments.append(raw)

    def OnOFOpenInterestGWReport(self, bstrData) -> None:  # noqa: N802 - SKCOM event name
        raw = str(bstrData or "").strip()
        if raw:
            self.oversea_open_interest_segments.append(raw)

    def OnOverseaFutureOpenInterest(self, bstrData) -> None:  # noqa: N802 - SKCOM event name
        raw = str(bstrData or "").strip()
        if raw:
            self.oversea_open_interest_segments.append(raw)

    def OnOpenInterestGWStatus(self, nQueryStatus, bstrErrorMsg) -> None:  # noqa: N802 - SKCOM event name
        self.open_interest_statuses.append(
            {
                "status": _int_value(nQueryStatus, -1),
                "message": str(bstrErrorMsg or "").strip(),
            }
        )

    def OnOverseaFutureOpenInterestGWStatus(self, nQueryStatus, bstrErrorMsg) -> None:  # noqa: N802 - SKCOM event name
        self.oversea_open_interest_statuses.append(
            {
                "status": _int_value(nQueryStatus, -1),
                "message": str(bstrErrorMsg or "").strip(),
            }
        )


class _CapitalReplyEventSink:
    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []
        self.new_data_segments: list[str] = []
        self.connection_events: list[dict[str, Any]] = []
        self.completed = False
        self.connected = False
        self.disconnected_at = ""
        self._lock = threading.Lock()

    def OnReplyMessage(self, bstrUserID, bstrMessages):  # noqa: N802 - SKCOM event name
        self.messages.append(
            {
                "login_id": mask_capital_identifier(bstrUserID),
                "message": str(bstrMessages or "").strip(),
            }
        )
        return -1

    def OnSolaceReplyConnection(self, bstrUserID, nErrorCode) -> None:  # noqa: N802 - SKCOM event name
        code = _int_value(nErrorCode, -1)
        with self._lock:
            self.connected = code == 0
            self.completed = False
            self.connection_events.append({"event": "connected", "code": code, "at": iso_now()})
            self.connection_events = self.connection_events[-50:]

    def OnConnect(self, bstrUserID, nErrorCode) -> None:  # noqa: N802 - SKCOM event name
        self.OnSolaceReplyConnection(bstrUserID, nErrorCode)

    def OnSolaceReplyDisconnect(self, bstrUserID, nErrorCode) -> None:  # noqa: N802 - SKCOM event name
        code = _int_value(nErrorCode, -1)
        with self._lock:
            self.connected = False
            self.completed = False
            self.disconnected_at = iso_now()
            self.connection_events.append({"event": "disconnected", "code": code, "at": self.disconnected_at})
            self.connection_events = self.connection_events[-50:]

    def OnDisconnect(self, bstrUserID, nErrorCode) -> None:  # noqa: N802 - SKCOM event name
        self.OnSolaceReplyDisconnect(bstrUserID, nErrorCode)

    def OnComplete(self, bstrUserID) -> None:  # noqa: N802 - SKCOM event name
        with self._lock:
            self.connected = True
            self.completed = True
            self.disconnected_at = ""
            self.connection_events.append({"event": "complete", "code": 0, "at": iso_now()})
            self.connection_events = self.connection_events[-50:]

    def OnReplyClear(self, bstrMarket) -> None:  # noqa: N802 - SKCOM event name
        market = str(bstrMarket or "").strip().upper()
        market_types = {"R2": {"TF", "TO"}, "R4": {"OF", "OO"}}.get(market, set())
        if not market_types:
            return
        with self._lock:
            kept: list[str] = []
            for raw in self.new_data_segments:
                fields = _capital_csv_rows(raw)
                row_market = fields[0][0][1].upper() if fields and len(fields[0][0]) > 1 else ""
                if row_market not in market_types:
                    kept.append(raw)
            self.new_data_segments = kept
            self.connection_events.append({"event": "clear", "market": market, "code": 0, "at": iso_now()})
            self.connection_events = self.connection_events[-50:]

    def OnReplyClearMessage(self, bstrUserID) -> None:  # noqa: N802 - SKCOM event name
        with self._lock:
            self.connection_events.append({"event": "clear_message", "code": 0, "at": iso_now()})
            self.connection_events = self.connection_events[-50:]

    def OnNewData(self, bstrUserID, bstrData) -> None:  # noqa: N802 - SKCOM event name
        raw = _com_text_value(bstrData)
        if not raw:
            return
        with self._lock:
            self.new_data_segments.append(raw)
            self.new_data_segments = self.new_data_segments[-20000:]

    def snapshot(self) -> tuple[list[str], bool, bool, str, list[dict[str, Any]]]:
        with self._lock:
            return (
                list(self.new_data_segments),
                bool(self.completed),
                bool(self.connected),
                self.disconnected_at,
                list(self.connection_events),
            )


def _capital_domestic_tick_timestamp(date_value: Any, time_value: Any, micro_value: Any = 0) -> pd.Timestamp | None:
    date_text = re.sub(r"\D", "", str(_com_scalar_value(date_value) or "")).zfill(8)[-8:]
    time_text = re.sub(r"\D", "", str(_com_scalar_value(time_value) or "")).zfill(6)[-6:]
    if not re.fullmatch(r"20\d{6}", date_text) or not re.fullmatch(r"\d{6}", time_text):
        return None
    try:
        stamp = pd.Timestamp(
            year=int(date_text[:4]),
            month=int(date_text[4:6]),
            day=int(date_text[6:8]),
            hour=int(time_text[:2]),
            minute=int(time_text[2:4]),
            second=int(time_text[4:6]),
            tz="Asia/Taipei",
        )
        micros = max(0, _int_value(micro_value, 0))
        if micros:
            stamp += pd.Timedelta(microseconds=micros)
        return stamp
    except (TypeError, ValueError):
        return None


def capital_domestic_h1_bucket(timestamp: Any) -> pd.Timestamp | None:
    """Return the Taiwan futures session-aligned H1 bucket start."""
    try:
        stamp = pd.Timestamp(timestamp)
    except Exception:
        return None
    if pd.isna(stamp):
        return None
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("Asia/Taipei")
    else:
        stamp = stamp.tz_convert("Asia/Taipei")
    minute_of_day = stamp.hour * 60 + stamp.minute
    day_start = 8 * 60 + 45
    day_end = 13 * 60 + 45
    night_start = 15 * 60
    night_end = 5 * 60
    if day_start <= minute_of_day < day_end:
        offset = (minute_of_day - day_start) // 60
        return stamp.normalize() + pd.Timedelta(minutes=day_start + offset * 60)
    if minute_of_day >= night_start:
        offset = (minute_of_day - night_start) // 60
        return stamp.normalize() + pd.Timedelta(minutes=night_start + offset * 60)
    if minute_of_day < night_end:
        session_start = stamp.normalize() - pd.Timedelta(days=1) + pd.Timedelta(minutes=night_start)
        offset = (minute_of_day + 24 * 60 - night_start) // 60
        return session_start + pd.Timedelta(hours=offset)
    return None


def capital_oversea_h1_bucket(timestamp: Any) -> pd.Timestamp | None:
    """Return the first-version oversea tick H1 bucket start."""
    try:
        stamp = pd.Timestamp(timestamp)
    except Exception:
        return None
    if pd.isna(stamp):
        return None
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("Asia/Taipei")
    else:
        stamp = stamp.tz_convert("Asia/Taipei")
    return stamp.floor("h")


def _record_capital_tick_bar(
    *,
    lock: threading.Lock,
    bars_by_product: dict[str, dict[pd.Timestamp, dict[str, Any]]],
    seen_tick_keys: set[tuple[Any, ...]],
    seen_tick_order: deque[tuple[Any, ...]],
    product: str,
    symbol: str,
    timestamp: pd.Timestamp | None,
    bucket: pd.Timestamp | None,
    price: float | None,
    qty: int,
    tick_key: tuple[Any, ...],
    source: str,
) -> None:
    product_key = str(product or "").strip().upper()
    if not product_key or timestamp is None or bucket is None or price is None:
        return
    with lock:
        if tick_key in seen_tick_keys:
            return
        seen_tick_keys.add(tick_key)
        seen_tick_order.append(tick_key)
        while len(seen_tick_order) > 20000:
            expired = seen_tick_order.popleft()
            seen_tick_keys.discard(expired)
        product_bars = bars_by_product.setdefault(product_key, {})
        row = product_bars.get(bucket)
        if row is None:
            product_bars[bucket] = {
                "Date": bucket.isoformat(),
                "Open": price,
                "High": price,
                "Low": price,
                "Close": price,
                "Volume": max(0, int(qty or 0)),
                "Complete": False,
                "Contract": symbol,
                "Source": source,
            }
        else:
            row["High"] = max(float(row["High"]), price)
            row["Low"] = min(float(row["Low"]), price)
            row["Close"] = price
            row["Volume"] = max(0, _int_value(row.get("Volume"), 0)) + max(0, int(qty or 0))
            if symbol:
                row["Contract"] = symbol
            row["Source"] = source


class _CapitalQuoteEventSink:
    def __init__(
        self,
        sk: Any,
        quote: Any,
        snapshots: dict[str, CapitalQuoteSnapshot],
        symbol_to_product: dict[str, str],
        lock: threading.Lock,
        domestic_h1_bars: dict[str, dict[pd.Timestamp, dict[str, Any]]] | None = None,
        seen_tick_keys: set[tuple[Any, ...]] | None = None,
        seen_tick_order: deque[tuple[Any, ...]] | None = None,
    ) -> None:
        self.sk = sk
        self.quote = quote
        self.snapshots = snapshots
        self.symbol_to_product = symbol_to_product
        self.lock = lock
        self.domestic_h1_bars = domestic_h1_bars if domestic_h1_bars is not None else {}
        self.seen_tick_keys = seen_tick_keys if seen_tick_keys is not None else set()
        self.seen_tick_order = seen_tick_order if seen_tick_order is not None else deque()
        self.last_messages: list[str] = []
        self.connection_events: list[dict[str, int]] = []
        self.stock_list_rows: list[dict[str, str]] = []
        self.oversea_product_rows: list[dict[str, str]] = []
        self.quote_ready = False

    def OnConnection(self, nKind, nCode):  # noqa: N802 - SKCOM event name
        kind = _int_value(nKind, -1)
        code = _int_value(nCode, -1)
        self.connection_events.append({"kind": kind, "code": code})
        self.connection_events = self.connection_events[-50:]
        if kind == CAPITAL_QUOTE_READY_CODE:
            self.quote_ready = code == 0
        elif kind == CAPITAL_QUOTE_DISCONNECT_CODE or code != 0:
            self.quote_ready = False
        self.last_messages.append(f"connection kind={kind} code={code}")
        self.last_messages = self.last_messages[-20:]

    def OnNotifyQuoteLONG(self, sMarketNo, nStockidx):  # noqa: N802 - SKCOM event name
        self._update_from_index(sMarketNo, nStockidx)

    def OnNotifyTicksLONG(  # noqa: N802 - SKCOM event name
        self,
        sMarketNo,
        nStockidx,
        nPtr,
        lDate,
        lTimehms,
        lTimemillismicros,
        _nBid,
        _nAsk,
        nClose,
        nQty,
        nSimulate,
    ):
        quote_info = self._update_from_index(sMarketNo, nStockidx, close_hint=nClose)
        self._record_domestic_tick(
            sMarketNo,
            nStockidx,
            nPtr,
            lDate,
            lTimehms,
            lTimemillismicros,
            nClose,
            nQty,
            nSimulate,
            quote_info,
        )

    def OnNotifyHistoryTicksLONG(  # noqa: N802 - SKCOM event name
        self,
        sMarketNo,
        nStockidx,
        nPtr,
        lDate,
        lTimehms,
        lTimemillismicros,
        _nBid,
        _nAsk,
        nClose,
        nQty,
        nSimulate,
    ):
        quote_info = self._update_from_index(sMarketNo, nStockidx, close_hint=nClose)
        self._record_domestic_tick(
            sMarketNo,
            nStockidx,
            nPtr,
            lDate,
            lTimehms,
            lTimemillismicros,
            nClose,
            nQty,
            nSimulate,
            quote_info,
        )

    def _update_from_index(self, market_no: Any, stock_index: Any, close_hint: Any = None) -> tuple[str, str, int] | None:
        try:
            stock = self.sk.SKSTOCKLONG()
            market_no_arg = _com_scalar_value(market_no)
            stock_index_arg = _com_scalar_value(stock_index)
            try:
                result = self.quote.SKQuoteLib_GetStockByIndexLONG(market_no_arg, stock_index_arg, stock)
            except TypeError as exc:
                self.last_messages.append(f"quote index normalized call failed: {exc}")
                self.last_messages = self.last_messages[-20:]
                result = self.quote.SKQuoteLib_GetStockByIndexLONG(market_no, stock_index, stock)
            if isinstance(result, (tuple, list)) and len(result) >= 2:
                code = _quote_request_return_code(result)
                if code != 0:
                    self.last_messages.append(f"quote index lookup failed: {code}")
                    self.last_messages = self.last_messages[-20:]
                    return None
                possible_stock = next((item for item in result[:-1] if hasattr(item, "bstrStockNo") or hasattr(item, "nClose")), None)
                if possible_stock is not None:
                    stock = possible_stock
            elif _quote_request_return_code(result) != 0:
                code = _quote_request_return_code(result)
                self.last_messages.append(f"quote index lookup failed: {code}")
                self.last_messages = self.last_messages[-20:]
                return None
            symbol = str(getattr(stock, "bstrStockNo", "") or "").strip()
            if not symbol:
                return None
            product = self.symbol_to_product.get(symbol.upper())
            if not product:
                return None
            decimal = _int_value(getattr(stock, "sDecimal", 0), 0)
            price = _scaled_quote_value(getattr(stock, "nClose", close_hint), decimal)
            if price is None and close_hint is not None:
                price = _scaled_quote_value(close_hint, decimal)
            high = _scaled_quote_value(getattr(stock, "nHigh", None), decimal)
            low = _scaled_quote_value(getattr(stock, "nLow", None), decimal)
            if price is None:
                return None
            snapshot = CapitalQuoteSnapshot(
                product=product,
                quote_symbol=symbol,
                price=price,
                high=high,
                low=low,
                close=price,
                received_at=iso_now(),
                source="capital_quote",
                message=f"market={market_no_arg} index={stock_index_arg}",
            )
            with self.lock:
                self.snapshots[product] = snapshot
            return product, symbol, decimal
        except Exception as exc:
            self.last_messages.append(f"quote event failed: {exc}")
            self.last_messages = self.last_messages[-20:]
            return None

    def _record_domestic_tick(
        self,
        market_no: Any,
        stock_index: Any,
        pointer: Any,
        date_value: Any,
        time_value: Any,
        micro_value: Any,
        close_value: Any,
        qty_value: Any,
        simulate_value: Any,
        quote_info: tuple[str, str, int] | None,
    ) -> None:
        if quote_info is None or _int_value(simulate_value, 0) != 0:
            return
        product, symbol, decimal = quote_info
        if product.upper() not in {"TXF", "MXF", "TMF"}:
            return
        timestamp = _capital_domestic_tick_timestamp(date_value, time_value, micro_value)
        bucket = capital_domestic_h1_bucket(timestamp)
        price = _scaled_quote_value(close_value, decimal)
        if timestamp is None or bucket is None or price is None:
            return
        qty = max(0, _int_value(qty_value, 0))
        tick_key = (
            "TW",
            _int_value(market_no, -1),
            _int_value(stock_index, -1),
            _int_value(pointer, -1),
            _int_value(date_value, 0),
            _int_value(time_value, 0),
            _int_value(micro_value, 0),
        )
        _record_capital_tick_bar(
            lock=self.lock,
            bars_by_product=self.domestic_h1_bars,
            seen_tick_keys=self.seen_tick_keys,
            seen_tick_order=self.seen_tick_order,
            product=product,
            symbol=symbol,
            timestamp=timestamp,
            bucket=bucket,
            price=price,
            qty=qty,
            tick_key=tick_key,
            source="capital_tick",
        )

    def OnNotifyStockList(self, *args):  # noqa: N802 - SKCOM event name
        if not args:
            return
        market_no = ""
        raw = ""
        if len(args) == 1:
            raw = str(args[0] or "")
        else:
            market_no = str(_com_scalar_value(args[0]) or "").strip()
            raw_candidates = [str(arg or "") for arg in args[1:]]
            raw = max(raw_candidates, key=len, default="")
        rows = parse_capital_quote_catalog_rows(market_no, raw, source="stock_list")
        self.stock_list_rows.extend(rows)
        self.stock_list_rows = self.stock_list_rows[-5000:]

    def OnOverseaFuture(self, *args):  # noqa: N802 - SKCOM event name
        self._append_oversea_product_event("oversea_future", args)

    def OnOverseaProductsDetail(self, *args):  # noqa: N802 - SKCOM event name
        self._append_oversea_product_event("oversea_product_detail", args)

    def _append_oversea_product_event(self, source: str, args: tuple[Any, ...]) -> None:
        raw = "|".join(str(_com_scalar_value(arg) or "") for arg in args)
        rows = parse_capital_quote_catalog_rows("", raw, source=source)
        if not rows and raw.strip():
            rows = [{"market_no": "", "stock_no": "", "name": "", "exchange_no": "", "settle_ym": "", "source": source, "raw": raw.strip()}]
        self.oversea_product_rows.extend(rows)
        self.oversea_product_rows = self.oversea_product_rows[-5000:]


class _CapitalOSQuoteEventSink:
    def __init__(
        self,
        sk: Any,
        quote: Any,
        snapshots: dict[str, CapitalQuoteSnapshot],
        symbol_to_product: dict[str, str],
        lock: threading.Lock,
        tick_h1_bars: dict[str, dict[pd.Timestamp, dict[str, Any]]] | None = None,
        seen_tick_keys: set[tuple[Any, ...]] | None = None,
        seen_tick_order: deque[tuple[Any, ...]] | None = None,
    ) -> None:
        self.sk = sk
        self.quote = quote
        self.snapshots = snapshots
        self.symbol_to_product = symbol_to_product
        self.lock = lock
        self.tick_h1_bars = tick_h1_bars if tick_h1_bars is not None else {}
        self.seen_tick_keys = seen_tick_keys if seen_tick_keys is not None else set()
        self.seen_tick_order = seen_tick_order if seen_tick_order is not None else deque()
        self.connection_events: list[dict[str, int]] = []
        self.product_rows: list[dict[str, str]] = []
        self.catalog_errors: list[str] = []
        self.last_messages: list[str] = []
        self.quote_ready = False
        self.catalog_complete = False

    def OnConnect(self, nCode, nSocketCode):  # noqa: N802 - SKCOM event name
        code = _int_value(nCode, -1)
        socket_code = _int_value(nSocketCode, -1)
        self.connection_events.append({"kind": code, "code": socket_code})
        self.connection_events = self.connection_events[-50:]
        if code == CAPITAL_OS_QUOTE_READY_CODE and socket_code == 0:
            self.quote_ready = True
        elif code in {CAPITAL_QUOTE_DISCONNECT_CODE, CAPITAL_QUOTE_CONNECTION_ERROR_CODE} or socket_code != 0:
            self.quote_ready = False
        self.last_messages.append(f"os connection kind={code} socket_code={socket_code}")
        self.last_messages = self.last_messages[-20:]

    def OnOverseaProductsDetail(self, bstrValue):  # noqa: N802 - SKCOM event name
        raw = str(bstrValue or "").strip()
        if raw == "##":
            self.catalog_complete = True
            self.last_messages.append("os product catalog complete")
            self.last_messages = self.last_messages[-20:]
            return
        if raw.startswith("@@"):
            fields = [field.strip() for field in raw.split(",")]
            code = _int_value(fields[1] if len(fields) > 1 else -1, -1)
            if code != 0:
                self.catalog_errors.append(raw)
                self.catalog_errors = self.catalog_errors[-50:]
            else:
                self.last_messages.append(raw)
                self.last_messages = self.last_messages[-20:]
            return
        row = parse_capital_os_product_detail(raw)
        if row is not None:
            self.product_rows.append(row)
            self.product_rows = self.product_rows[-10000:]

    def OnNotifyQuoteLONG(self, nStockIdx):  # noqa: N802 - SKCOM event name
        self._update_from_index(nStockIdx)

    def OnNotifyQuote(self, sStockIdx):  # noqa: N802 - SKCOM event name
        self._update_from_index(sStockIdx)

    def OnNotifyTicksNineDigitLONG(  # noqa: N802 - SKCOM event name
        self,
        nIndex,
        nPtr,
        nDate,
        nTime,
        nClose,
        nQty,
    ):
        quote_info = self._update_from_nine_digit_index(nIndex, close_hint=nClose)
        self._record_os_tick(nIndex, nPtr, nDate, nTime, nClose, nQty, quote_info)

    def OnNotifyHistoryTicksNineDigitLONG(  # noqa: N802 - SKCOM event name
        self,
        nIndex,
        nPtr,
        nDate,
        nTime,
        nClose,
        nQty,
    ):
        quote_info = self._update_from_nine_digit_index(nIndex, close_hint=nClose)
        self._record_os_tick(nIndex, nPtr, nDate, nTime, nClose, nQty, quote_info)

    def _update_from_index(self, stock_index: Any) -> tuple[str, str, str, int] | None:
        try:
            stock = self.sk.SKFOREIGNLONG()
            index_arg = _int_value(stock_index, -1)
            if index_arg < 0:
                return None
            raw = self.quote.SKOSQuoteLib_GetStockByIndexLONG(index_arg, stock)
            code = _quote_request_return_code(raw)
            if code != 0:
                self.last_messages.append(f"os quote index lookup failed: {code}")
                self.last_messages = self.last_messages[-20:]
                return None
            if isinstance(raw, (tuple, list)):
                possible_stock = next(
                    (item for item in raw[:-1] if hasattr(item, "bstrStockNo") or hasattr(item, "nClose")),
                    None,
                )
                if possible_stock is not None:
                    stock = possible_stock
            symbol = str(getattr(stock, "bstrStockNo", "") or "").strip()
            exchange = str(getattr(stock, "bstrExchangeNo", "") or "").strip()
            if not symbol:
                return
            product = self.symbol_to_product.get(f"{exchange.upper()},{symbol.upper()}")
            if not product:
                product = self.symbol_to_product.get(symbol.upper())
            if not product:
                return None
            decimal = _int_value(getattr(stock, "sDecimal", 0), 0)
            price = _scaled_quote_value(getattr(stock, "nClose", None), decimal)
            high = _scaled_quote_value(getattr(stock, "nHigh", None), decimal)
            low = _scaled_quote_value(getattr(stock, "nLow", None), decimal)
            if price is None:
                return None
            snapshot = CapitalQuoteSnapshot(
                product=product,
                quote_symbol=symbol,
                price=price,
                high=high,
                low=low,
                close=price,
                received_at=iso_now(),
                source="capital_os_quote",
                message=f"exchange={exchange} index={index_arg}",
            )
            with self.lock:
                self.snapshots[product] = snapshot
            return product, symbol, exchange, decimal
        except Exception as exc:
            self.last_messages.append(f"os quote update failed: {exc}")
            self.last_messages = self.last_messages[-20:]
            return None

    def _update_from_nine_digit_index(self, stock_index: Any, close_hint: Any = None) -> tuple[str, str, str, int] | None:
        try:
            factory = getattr(self.sk, "SKFOREIGN_9LONG", None)
            getter = getattr(self.quote, "SKOSQuoteLib_GetStockByIndexNineDigitLONG", None)
            if not callable(factory) or not callable(getter):
                return self._update_from_index(stock_index)
            stock = factory()
            index_arg = _int_value(stock_index, -1)
            if index_arg < 0:
                return None
            raw = getter(index_arg, stock)
            code = _quote_request_return_code(raw)
            if code != 0:
                self.last_messages.append(f"os tick index lookup failed: {code}")
                self.last_messages = self.last_messages[-20:]
                return None
            if isinstance(raw, (tuple, list)):
                possible_stock = next(
                    (item for item in raw[:-1] if hasattr(item, "bstrStockNo") or hasattr(item, "nClose")),
                    None,
                )
                if possible_stock is not None:
                    stock = possible_stock
            symbol = str(getattr(stock, "bstrStockNo", "") or "").strip()
            exchange = str(getattr(stock, "bstrExchangeNo", "") or "").strip()
            if not symbol:
                return None
            product = self.symbol_to_product.get(f"{exchange.upper()},{symbol.upper()}")
            if not product:
                product = self.symbol_to_product.get(symbol.upper())
            if not product:
                return None
            decimal = _int_value(getattr(stock, "sDecimal", 0), 0)
            price = _scaled_quote_value(close_hint if close_hint is not None else getattr(stock, "nClose", None), decimal)
            high = _scaled_quote_value(getattr(stock, "nHigh", None), decimal)
            low = _scaled_quote_value(getattr(stock, "nLow", None), decimal)
            if price is None:
                return None
            snapshot = CapitalQuoteSnapshot(
                product=product,
                quote_symbol=symbol,
                price=price,
                high=high,
                low=low,
                close=price,
                received_at=iso_now(),
                source="capital_os_tick",
                message=f"exchange={exchange} tick_index={index_arg}",
            )
            with self.lock:
                self.snapshots[product] = snapshot
            return product, symbol, exchange, decimal
        except Exception as exc:
            self.last_messages.append(f"os tick update failed: {exc}")
            self.last_messages = self.last_messages[-20:]
            return None

    def _record_os_tick(
        self,
        stock_index: Any,
        pointer: Any,
        date_value: Any,
        time_value: Any,
        close_value: Any,
        qty_value: Any,
        quote_info: tuple[str, str, str, int] | None,
    ) -> None:
        if quote_info is None:
            return
        product, symbol, exchange, decimal = quote_info
        timestamp = _capital_domestic_tick_timestamp(date_value, time_value)
        bucket = capital_oversea_h1_bucket(timestamp)
        price = _scaled_quote_value(close_value, decimal)
        if timestamp is None or bucket is None or price is None:
            return
        qty = max(0, _int_value(qty_value, 0))
        tick_key = (
            "OS",
            str(exchange or "").upper(),
            _int_value(stock_index, -1),
            _int_value(pointer, -1),
            _int_value(date_value, 0),
            _int_value(time_value, 0),
        )
        _record_capital_tick_bar(
            lock=self.lock,
            bars_by_product=self.tick_h1_bars,
            seen_tick_keys=self.seen_tick_keys,
            seen_tick_order=self.seen_tick_order,
            product=product,
            symbol=symbol,
            timestamp=timestamp,
            bucket=bucket,
            price=price,
            qty=qty,
            tick_key=tick_key,
            source="capital_os_tick",
        )


class CapitalSkcomSession:
    def __init__(
        self,
        capital_api_root: str | Path,
        base_dir: Path | None = None,
        authority_flag: int = CAPITAL_AUTHORITY_FORMAL,
        timeout_seconds: float = CAPITAL_ACCOUNT_TIMEOUT_SECONDS,
    ) -> None:
        self.capital_api_root = Path(str(capital_api_root)).expanduser()
        self.base_dir = base_dir
        self.authority_flag = int(authority_flag)
        self.timeout_seconds = float(timeout_seconds)
        self.login_id = ""
        self.accounts: list[CapitalAccount] = []
        self.details: dict[str, Any] = {}
        self.cert_read_ok = False
        self.cert_result: CapitalCertResult | None = None
        self._comtypes = None
        self._comtypes_client = None
        self._sk = None
        self._center = None
        self._reply = None
        self._order = None
        self._quote = None
        self._os_quote = None
        self._reply_sink: _CapitalReplyEventSink | None = None
        self._order_sink: _CapitalOrderEventSink | None = None
        self._quote_sink: _CapitalQuoteEventSink | None = None
        self._os_quote_sink: _CapitalOSQuoteEventSink | None = None
        self._reply_event_handler = None
        self._order_event_handler = None
        self._quote_event_handler = None
        self._os_quote_event_handler = None
        self._quote_connected = False
        self._quote_enter_code: int | None = None
        self._quote_enter_method = ""
        self._quote_enter_attempts: list[dict[str, Any]] = []
        self._quote_last_failure_at: float | None = None
        self._quote_last_failure_result: dict[str, Any] = {}
        self._os_quote_initialized = False
        self._os_quote_initialize_code: int | None = None
        self._os_quote_connected = False
        self._os_quote_enter_code: int | None = None
        self._os_quote_last_failure_at: float | None = None
        self._os_quote_last_failure_result: dict[str, Any] = {}
        self._os_commodity_load_code: int | None = None
        self._com_thread_id: int | None = None
        self._quote_snapshots: dict[str, CapitalQuoteSnapshot] = {}
        self._last_pumped_quote_snapshot_tokens: dict[str, tuple[str, float | None, str]] = {}
        self._quote_symbol_to_product: dict[str, str] = {}
        self._resolved_quote_candidates: dict[str, CapitalQuoteCandidate] = {}
        self._domestic_h1_bars: dict[str, dict[pd.Timestamp, dict[str, Any]]] = {}
        self._domestic_seen_tick_keys: set[tuple[Any, ...]] = set()
        self._domestic_seen_tick_order: deque[tuple[Any, ...]] = deque()
        self._quote_lock = threading.Lock()
        self._reply_connect_code: int | None = None
        self._reply_connect_requested = False
        self._order_report_lock = threading.Lock()
        self._last_order_report_at: float | None = None
        self._dll_dir_handle = None
        self._old_cwd: str | None = None
        self._coinited = False
        self._com_init_library = ""
        self._pythoncom = None

    @property
    def is_connected(self) -> bool:
        return bool(self.login_id and self._center is not None and self._order is not None)

    def login(
        self,
        login_id: str,
        password: str,
        is_ap_aph: bool = False,
        cust_cert_id: str = "",
    ) -> CapitalLoginResult:
        started = time.monotonic()
        self.close()
        login_id = str(login_id).strip()
        password = str(password)
        cust_cert_id = str(cust_cert_id or "").strip()
        write_capital_file_log(
            self.base_dir,
            "session_login_start",
            login_id=login_id,
            authority_flag=self.authority_flag,
            is_ap_aph=is_ap_aph,
            cust_cert_id=cust_cert_id,
            capital_api_root=str(self.capital_api_root),
        )
        if not login_id:
            return CapitalLoginResult(False, message="Login ID is required.")
        if not password:
            return CapitalLoginResult(False, message="Password is required.")
        if is_ap_aph and not cust_cert_id:
            return CapitalLoginResult(False, message="CustCertID is required for AP/APH login.")

        readiness = check_capital_api_readiness(self.capital_api_root)
        write_capital_file_log(
            self.base_dir,
            "session_login_readiness",
            login_id=login_id,
            ok=readiness.ok,
            messages=readiness.messages,
            details=readiness.details,
        )
        if not readiness.ok or not readiness.details.get("com_available"):
            return CapitalLoginResult(
                False,
                message="Capital COM API is not ready: " + "; ".join(readiness.messages),
                details={"readiness": readiness.details},
            )

        try:
            self._open_com_objects(login_id)
            details = dict(self.details)
            if self.base_dir is not None:
                log_dir = Path(self.base_dir) / CAPITAL_DATA_DIR_NAME / "SKCOMLog"
                log_dir.mkdir(parents=True, exist_ok=True)
                try:
                    details["set_log_path_code"] = int(self._center.SKCenterLib_SetLogPath(str(log_dir)))
                except Exception as exc:
                    details["set_log_path_error"] = str(exc)

            set_authority_code = int(self._center.SKCenterLib_SetAuthority(self.authority_flag))
            details["set_authority_code"] = set_authority_code
            if is_ap_aph:
                generate_key_code = int(self._center.SKCenterLib_GenerateKeyCert(login_id, cust_cert_id))
                generate_key_message = _capital_com_message(self._center, generate_key_code)
                details["generate_key_cert_code"] = generate_key_code
                details["generate_key_cert_message"] = generate_key_message
                write_capital_file_log(
                    self.base_dir,
                    "session_login_generate_key_cert",
                    level="INFO" if generate_key_code == 0 else "ERROR",
                    login_id=login_id,
                    cust_cert_id=cust_cert_id,
                    code=generate_key_code,
                    message=generate_key_message,
                )
                if generate_key_code != 0:
                    self.details = details
                    result = CapitalLoginResult(
                        False,
                        code=generate_key_code,
                        message=f"SKCenterLib_GenerateKeyCert failed: {generate_key_message or generate_key_code}",
                        details=details,
                    )
                    self.close()
                    return result

            login_method = "SKCenterLib_Login"
            login_call = getattr(self._center, "SKCenterLib_Login", None)
            if callable(login_call):
                login_code = int(login_call(login_id, password))
                login_message = _capital_com_message(self._center, login_code)
            else:
                quote_login = getattr(self._center, "SKCenterLib_LoginSetQuote", None)
                if not callable(quote_login):
                    raise AttributeError("Neither SKCenterLib_Login nor SKCenterLib_LoginSetQuote is available.")
                login_method = "SKCenterLib_LoginSetQuote"
                login_code = int(quote_login(login_id, password, "Y"))
                login_message = _capital_com_message(self._center, login_code)
                details["login_set_quote_compatibility_fallback"] = True
            details["login_code"] = login_code
            details["login_method"] = login_method
            details["reply_message_count"] = len(self._reply_sink.messages if self._reply_sink else [])
            if self._reply_sink and self._reply_sink.messages:
                details["reply_messages"] = self._reply_sink.messages[-5:]
            if login_code != 0:
                self.details = details
                result = CapitalLoginResult(False, code=login_code, message=f"{login_method} failed: {login_message or login_code}", details=details)
                self.close()
                return result

            init_code = int(self._order.SKOrderLib_Initialize())
            details["initialize_code"] = init_code
            details["initialize_message"] = _capital_com_message(self._center, init_code)
            if init_code != 0:
                self.details = details
                result = CapitalLoginResult(
                    False,
                    code=init_code,
                    message=f"SKOrderLib_Initialize failed: {details['initialize_message'] or init_code}",
                    details=details,
                )
                self.close()
                return result
            account_result = self.refresh_accounts()
            details.update(account_result.details)
            details["elapsed_ms"] = _elapsed_ms(started)
            if account_result.ok:
                self.login_id = login_id
                self.accounts = list(account_result.accounts)
                cert_result = self.read_cert_by_id(login_id)
                details["read_cert_code"] = cert_result.code
                details["read_cert_message"] = cert_result.message
                details["read_cert_ok"] = cert_result.ok
                details["read_cert_details"] = dict(cert_result.details)
                reply_state = self.connect_reply_monitor(wait_complete=False)
                details.update({f"reply_{key}": value for key, value in reply_state.items()})
                self.details = details
                result = CapitalLoginResult(
                    True,
                    code=login_code,
                    message=f"Capital login OK; {len(self.accounts)} account(s) loaded. Cert: {'OK' if cert_result.ok else cert_result.message}",
                    accounts=list(self.accounts),
                    raw_account_data=account_result.raw_account_data,
                    details=details,
                )
                write_capital_file_log(
                    self.base_dir,
                    "session_login_ok",
                    login_id=login_id,
                    account_count=len(self.accounts),
                    accounts=_masked_accounts(self.accounts),
                    read_cert_ok=cert_result.ok,
                    read_cert_code=cert_result.code,
                    read_cert_message=cert_result.message,
                    elapsed_ms=_elapsed_ms(started),
                )
                return result

            self.details = details
            result = CapitalLoginResult(
                False,
                code=account_result.code,
                message=account_result.message,
                raw_account_data=account_result.raw_account_data,
                details=details,
            )
            self.close()
            return result
        except Exception as exc:
            write_capital_file_log(
                self.base_dir,
                "session_login_exception",
                level="ERROR",
                login_id=login_id,
                error=str(exc),
                elapsed_ms=_elapsed_ms(started),
            )
            self.close()
            return CapitalLoginResult(
                False,
                message=_capital_com_exception_message(exc),
                details={"mode": "session", **_capital_com_exception_details(exc)},
            )

    def connect_reply_monitor(self, *, wait_complete: bool = False, timeout_seconds: float | None = None) -> dict[str, Any]:
        """Connect ReplyLib and optionally wait for its initial order/fill replay."""
        if not self.is_connected or self._reply is None or self._reply_sink is None:
            return {
                "ok": False,
                "code": -1,
                "message": "Capital ReplyLib is not ready.",
                "ready": False,
                "connected": False,
                "stale": False,
            }

        segments, completed, connected, disconnected_at, events = self._reply_sink.snapshot()
        last_connection_event = next(
            (event for event in reversed(events) if event.get("event") == "connected"),
            {},
        )
        connection_event_code = _int_value(last_connection_event.get("code"), 0) if last_connection_event else 0
        should_connect = (
            not self._reply_connect_requested
            or _int_value(self._reply_connect_code, -1) != 0
            or connection_event_code != 0
            or (not connected and bool(disconnected_at))
        )
        if should_connect:
            try:
                self._reply_connect_code = int(self._reply.SKReplyLib_ConnectByID(self.login_id))
                self._reply_connect_requested = True
            except Exception as exc:
                self._reply_connect_code = -1
                write_capital_file_log(
                    self.base_dir,
                    "reply_connect_exception",
                    level="ERROR",
                    login_id=self.login_id,
                    error=str(exc),
                )
                return {
                    "ok": False,
                    "code": -1,
                    "message": f"SKReplyLib_ConnectByID failed: {exc}",
                    "ready": False,
                    "connected": False,
                    "stale": bool(segments),
                }

        if wait_complete and self._reply_connect_code == 0 and not completed:
            deadline = time.monotonic() + max(0.05, float(timeout_seconds or self.timeout_seconds))
            while time.monotonic() < deadline:
                _pump_com_events(self._comtypes_client, 0.05)
                segments, completed, connected, disconnected_at, events = self._reply_sink.snapshot()
                if completed or (disconnected_at and not connected):
                    break

        segments, completed, connected, disconnected_at, events = self._reply_sink.snapshot()
        code = _int_value(self._reply_connect_code, -1)
        ready = bool(completed and connected)
        stale = bool(disconnected_at and not completed)
        last_connection_event = next(
            (event for event in reversed(events) if event.get("event") == "connected"),
            {},
        )
        connection_event_code = _int_value(last_connection_event.get("code"), 0) if last_connection_event else 0
        effective_code = connection_event_code if connection_event_code != 0 else code
        message = _capital_com_message(self._center, effective_code) if effective_code != 0 else ""
        state = {
            "ok": code == 0 and connection_event_code == 0,
            "code": code,
            "connection_event_code": connection_event_code,
            "message": message,
            "ready": ready,
            "connected": bool(connected),
            "stale": stale,
            "completed": bool(completed),
            "raw_count": len(segments),
            "disconnected_at": disconnected_at,
            "event_count": len(events),
        }
        write_capital_file_log(
            self.base_dir,
            "reply_sync_state",
            level="INFO" if code == 0 else "WARNING",
            login_id=self.login_id,
            **state,
        )
        return state

    def refresh_accounts(self) -> CapitalLoginResult:
        if self._order is None or self._center is None:
            return CapitalLoginResult(False, message="Capital session is not connected.")
        self._order_sink = _CapitalOrderEventSink(self.login_id)
        self._order_event_handler = self._comtypes_client.GetEvents(self._order, self._order_sink)
        account_code = int(self._order.GetUserAccount())
        details = {
            "mode": "session",
            "get_user_account_code": account_code,
            "get_user_account_message": _capital_com_message(self._center, account_code),
        }
        if account_code != 0:
            return CapitalLoginResult(False, code=account_code, message=f"GetUserAccount failed: {details['get_user_account_message'] or account_code}", details=details)

        deadline = time.monotonic() + max(0.5, self.timeout_seconds)
        quiet_deadline: float | None = None
        last_segment_count = 0
        while time.monotonic() < deadline:
            _pump_com_events(self._comtypes_client, 0.05)
            if len(self._order_sink.raw_segments) != last_segment_count:
                last_segment_count = len(self._order_sink.raw_segments)
                quiet_deadline = time.monotonic() + 0.5
            if quiet_deadline is not None and time.monotonic() >= quiet_deadline:
                break

        raw_account_data = "#".join(self._order_sink.raw_segments)
        accounts = self._order_sink.accounts or parse_capital_account_payload(self.login_id, raw_account_data)
        details["account_event_count"] = len(self._order_sink.raw_segments)
        details["raw_account_data_length"] = len(raw_account_data)
        if accounts:
            self.accounts = accounts
            return CapitalLoginResult(True, code=0, message=f"{len(accounts)} account(s) loaded.", accounts=accounts, raw_account_data=raw_account_data, details=details)
        return CapitalLoginResult(False, code=0, message=f"No account event within {self.timeout_seconds:g} seconds.", raw_account_data=raw_account_data, details=details)

    def read_cert_by_id(self, login_id: str = "") -> CapitalCertResult:
        target_login_id = str(login_id or self.login_id).strip()
        write_capital_file_log(self.base_dir, "read_cert_start", login_id=target_login_id)
        if self._order is None or self._center is None or not target_login_id:
            result = CapitalCertResult(
                False,
                message="Capital session is not connected or Login ID is missing.",
                login_id=target_login_id,
                details={"mode": "session"},
            )
            self.cert_read_ok = False
            self.cert_result = result
            write_capital_file_log(
                self.base_dir,
                "read_cert_result",
                level="ERROR",
                login_id=target_login_id,
                ok=result.ok,
                code=result.code,
                message=result.message,
            )
            return result
        try:
            code = int(self._order.ReadCertByID(target_login_id))
            message = _capital_com_message(self._center, code)
            ok = code in {0, 2005}
            result = CapitalCertResult(
                ok,
                code=code,
                message=message or ("SK_SUCCESS" if ok else str(code)),
                login_id=target_login_id,
                details={"mode": "session", "read_cert_code": code},
            )
        except Exception as exc:
            result = CapitalCertResult(
                False,
                message=f"ReadCertByID failed: {exc}",
                login_id=target_login_id,
                details={"mode": "session", "error": str(exc)},
            )
        self.cert_read_ok = bool(result.ok)
        self.cert_result = result
        write_capital_file_log(
            self.base_dir,
            "read_cert_result",
            level="INFO" if result.ok else "ERROR",
            login_id=target_login_id,
            ok=result.ok,
            code=result.code,
            message=result.message,
            details=result.details,
        )
        return result

    def _enter_quote_monitor(self, *, prefer_reference: bool = False) -> int | None:
        if self._quote is None:
            self._quote_enter_method = ""
            self._quote_enter_attempts = []
            return None
        method_names = (
            ("SKQuoteLib_EnterMonitor", "SKQuoteLib_EnterMonitorLONG")
            if prefer_reference
            else ("SKQuoteLib_EnterMonitorLONG", "SKQuoteLib_EnterMonitor")
        )
        attempts: list[dict[str, Any]] = []
        for method_name in method_names:
            method = getattr(self._quote, method_name, None)
            if not callable(method):
                attempts.append(_quote_attempt(f"{method_name}_unavailable", error="Method is unavailable."))
                continue
            try:
                raw = method()
                code = _quote_request_return_code(raw)
            except Exception as exc:
                attempts.append(_quote_attempt(method_name, error=str(exc)))
                continue
            attempts.append(_quote_attempt(method_name, raw=raw, code=code))
            self._quote_enter_method = method_name
            self._quote_enter_attempts = attempts
            return code
        self._quote_enter_method = ""
        self._quote_enter_attempts = attempts
        return None

    def connect_quote_monitor(
        self,
        *,
        wait_ready: bool = False,
        ready_timeout_seconds: float = CAPITAL_QUOTE_READY_TIMEOUT_SECONDS,
        force_retry: bool = False,
        prefer_reference_enter_monitor: bool = False,
    ) -> dict[str, Any]:
        if not self.is_connected or self._sk is None or self._comtypes_client is None:
            return {
                "ok": False,
                "code": None,
                "message": "Capital session is not connected.",
                "ready": False,
                "failure_stage": "session",
            }
        if self._com_thread_id is not None and threading.get_ident() != self._com_thread_id:
            return {
                "ok": False,
                "code": None,
                "message": "Quote COM call must run on the Capital COM worker thread.",
                "ready": False,
                "failure_stage": "com_thread",
                **self._quote_connection_details(),
            }
        if self._quote is None or self._quote_sink is None:
            return {
                "ok": False,
                "code": None,
                "message": "QuoteLib was not initialized before login.",
                "ready": False,
                "failure_stage": "quote_initialization",
                **self._quote_connection_details(),
            }

        if self._quote_sink.quote_ready:
            ready_wait = self._ready_wait_snapshot(
                sink=self._quote_sink,
                expected_event=CAPITAL_QUOTE_READY_CODE,
                event_handler_registered=self._quote_event_handler is not None,
                ready=True,
                note="already_ready",
            )
            result = {
                "ok": True,
                "code": self._quote_enter_code if self._quote_enter_code is not None else 0,
                "message": "Quote monitor Stocks Ready (3003/code 0).",
                "ready": True,
                "retry_count": 0,
                "failure_stage": "",
                "ready_wait": ready_wait,
                **self._quote_connection_details(),
            }
            self._quote_last_failure_at = None
            self._quote_last_failure_result = {}
            return result

        cooldown_remaining = self._quote_retry_cooldown_remaining()
        if not force_retry and cooldown_remaining > 0 and self._quote_last_failure_result:
            result = dict(self._quote_last_failure_result)
            result["cooldown_remaining_seconds"] = cooldown_remaining
            result["cooldown_active"] = True
            result["message"] = (
                f"{str(result.get('message', '')).rstrip('.')}；"
                f"{cooldown_remaining:.1f} 秒後可再試。"
            )
            return result

        timeout = max(0.0, float(ready_timeout_seconds or 0.0))
        try:
            if not self._quote_connected:
                self._quote_enter_code = self._enter_quote_monitor(prefer_reference=prefer_reference_enter_monitor)
                self._quote_connected = self._quote_enter_code == 0
            ready_wait = (
                self._wait_for_quote_ready_diagnostic(timeout if wait_ready else min(timeout, 0.8))
                if self._quote_connected
                else self._ready_wait_snapshot(
                    sink=self._quote_sink,
                    expected_event=CAPITAL_QUOTE_READY_CODE,
                    event_handler_registered=self._quote_event_handler is not None,
                    ready=False,
                    note="enter_monitor_not_connected",
                )
            )
            ready = bool(ready_wait.get("ready"))
            if ready:
                result = {
                    "ok": True,
                    "code": self._quote_enter_code,
                    "message": "Quote monitor Stocks Ready (3003/code 0).",
                    "ready": True,
                    "retry_count": 0,
                    "failure_stage": "",
                    "ready_wait": ready_wait,
                    **self._quote_connection_details(),
                }
                self._quote_last_failure_at = None
                self._quote_last_failure_result = {}
                write_capital_file_log(self.base_dir, "quote_monitor_connect", level="INFO", **result)
                return result
            if not wait_ready:
                result = {
                    "ok": bool(self._quote_connected),
                    "code": self._quote_enter_code,
                    "message": "Quote monitor connected; waiting for Stocks Ready 3003.",
                    "ready": False,
                    "retry_count": 0,
                    "failure_stage": "waiting_stocks_ready",
                    "ready_wait": ready_wait,
                    **self._quote_connection_details(),
                }
                write_capital_file_log(self.base_dir, "quote_monitor_connect", level="INFO", **result)
                return result

            first_attempt = {**self._quote_connection_details(), "ready_wait": ready_wait}
            leave_code = self._leave_quote_monitor()
            _pump_com_events(self._comtypes_client, 0.2)
            self._rebind_quote_events()
            self._quote_enter_code = self._enter_quote_monitor(prefer_reference=prefer_reference_enter_monitor)
            self._quote_connected = self._quote_enter_code == 0
            ready_wait = (
                self._wait_for_quote_ready_diagnostic(timeout)
                if self._quote_connected
                else self._ready_wait_snapshot(
                    sink=self._quote_sink,
                    expected_event=CAPITAL_QUOTE_READY_CODE,
                    event_handler_registered=self._quote_event_handler is not None,
                    ready=False,
                    note="reenter_monitor_not_connected",
                )
            )
            ready = bool(ready_wait.get("ready"))
            if ready:
                result = {
                    "ok": True,
                    "code": self._quote_enter_code,
                    "message": "Quote monitor recovered and received Stocks Ready (3003/code 0).",
                    "ready": True,
                    "retry_count": 1,
                    "leave_code": leave_code,
                    "failure_stage": "",
                    "first_attempt": first_attempt,
                    "ready_wait": ready_wait,
                    **self._quote_connection_details(),
                }
                self._quote_last_failure_at = None
                self._quote_last_failure_result = {}
                write_capital_file_log(self.base_dir, "quote_monitor_reconnect", level="INFO", **result)
                return result

            failure_stage, message = self._quote_failure_description()
            result = {
                "ok": False,
                "code": self._quote_enter_code,
                "message": message,
                "ready": False,
                "retry_count": 1,
                "leave_code": leave_code,
                "failure_stage": failure_stage,
                "first_attempt": first_attempt,
                "ready_wait": ready_wait,
                "cooldown_active": True,
                "cooldown_remaining_seconds": CAPITAL_QUOTE_RETRY_COOLDOWN_SECONDS,
                **self._quote_connection_details(),
            }
            self._quote_last_failure_at = time.monotonic()
            self._quote_last_failure_result = dict(result)
            write_capital_file_log(self.base_dir, "quote_monitor_reconnect", level="ERROR", **result)
            return result
        except Exception as exc:
            self._quote_connected = False
            result = {
                "ok": False,
                "code": self._quote_enter_code,
                "message": f"Quote monitor failed: {exc}",
                "ready": False,
                "retry_count": 0,
                "failure_stage": "exception",
                **self._quote_connection_details(),
            }
            self._quote_last_failure_at = time.monotonic()
            self._quote_last_failure_result = dict(result)
            write_capital_file_log(self.base_dir, "quote_monitor_connect_exception", level="ERROR", error=str(exc), result=result)
            return result

    def pump_com_events(self, duration_seconds: float = 0.02) -> dict[str, Any]:
        if self._comtypes_client is None:
            return {"ok": False, "message": "Capital COM is not initialized."}
        if self._com_thread_id is not None and threading.get_ident() != self._com_thread_id:
            return {"ok": False, "message": "COM event pump must run on the Capital COM worker thread."}
        pump_stats = _pump_com_events_with_stats(self._comtypes_client, max(0.0, min(float(duration_seconds or 0.0), 0.05)))
        with self._quote_lock:
            current_tokens = {
                product: (str(snapshot.received_at or ""), snapshot.price, str(snapshot.source or ""))
                for product, snapshot in self._quote_snapshots.items()
            }
            updated_quote_products = sorted(
                product
                for product, token in current_tokens.items()
                if self._last_pumped_quote_snapshot_tokens.get(product) != token
            )
            self._last_pumped_quote_snapshot_tokens = current_tokens
        cooldown_remaining = self._quote_retry_cooldown_remaining()
        return {
            "ok": True,
            **self._quote_connection_details(),
            "os_quote": self._os_quote_connection_details(),
            "pump": pump_stats,
            "updated_quote_products": updated_quote_products,
            "cooldown_active": cooldown_remaining > 0,
            "cooldown_remaining_seconds": cooldown_remaining,
            "failure_stage": str(self._quote_last_failure_result.get("failure_stage", "")),
        }

    def connect_os_quote_monitor(
        self,
        *,
        wait_ready: bool = True,
        ready_timeout_seconds: float = CAPITAL_QUOTE_READY_TIMEOUT_SECONDS,
        force_retry: bool = False,
    ) -> dict[str, Any]:
        if not self.is_connected or self._sk is None or self._comtypes_client is None:
            return {
                "ok": False,
                "code": None,
                "message": "Capital session is not connected.",
                "ready": False,
                "quote_library": "SKOSQuoteLib",
                "failure_stage": "session",
            }
        if self._com_thread_id is not None and threading.get_ident() != self._com_thread_id:
            return {
                "ok": False,
                "code": None,
                "message": "Oversea quote COM call must run on the Capital COM worker thread.",
                "ready": False,
                "quote_library": "SKOSQuoteLib",
                "failure_stage": "com_thread",
                **self._os_quote_connection_details(),
            }
        if self._os_quote is None or self._os_quote_sink is None:
            return {
                "ok": False,
                "code": None,
                "message": "SKOSQuoteLib is unavailable in the installed Capital API.",
                "ready": False,
                "quote_library": "SKOSQuoteLib",
                "failure_stage": "os_quote_initialization",
                **self._os_quote_connection_details(),
            }
        if self._os_quote_sink.quote_ready:
            commodity_state = self._load_os_commodity()
            ready_wait = self._ready_wait_snapshot(
                sink=self._os_quote_sink,
                expected_event=CAPITAL_OS_QUOTE_READY_CODE,
                event_handler_registered=self._os_quote_event_handler is not None,
                ready=True,
                note="already_ready",
            )
            self._os_quote_last_failure_at = None
            self._os_quote_last_failure_result = {}
            return {
                "ok": True,
                "code": self._os_quote_enter_code if self._os_quote_enter_code is not None else 0,
                "message": "Oversea quote monitor ready (OnConnect 3001/code 0).",
                "ready": True,
                "quote_library": "SKOSQuoteLib",
                "retry_count": 0,
                "failure_stage": "",
                "commodity_load": commodity_state,
                "ready_wait": ready_wait,
                **self._os_quote_connection_details(),
            }

        cooldown_remaining = self._os_quote_retry_cooldown_remaining()
        if not force_retry and cooldown_remaining > 0 and self._os_quote_last_failure_result:
            result = dict(self._os_quote_last_failure_result)
            result["cooldown_remaining_seconds"] = cooldown_remaining
            result["cooldown_active"] = True
            result["message"] = (
                f"{str(result.get('message', '')).rstrip('.')}；"
                f"{cooldown_remaining:.1f} 秒後可再試。"
            )
            return result

        timeout = max(0.0, float(ready_timeout_seconds or 0.0))
        try:
            if not self._os_quote_initialized:
                raw_initialize = self._os_quote.SKOSQuoteLib_Initialize()
                self._os_quote_initialize_code = _quote_request_return_code(raw_initialize)
                self._os_quote_initialized = self._os_quote_initialize_code == 0
                if not self._os_quote_initialized:
                    raise RuntimeError(
                        f"SKOSQuoteLib_Initialize returned {self._os_quote_initialize_code}: "
                        f"{_capital_com_message(self._center, self._os_quote_initialize_code)}"
                    )
            if not self._os_quote_connected:
                raw_enter = self._os_quote.SKOSQuoteLib_EnterMonitorLONG()
                self._os_quote_enter_code = _quote_request_return_code(raw_enter)
                self._os_quote_connected = self._os_quote_enter_code == 0
            ready_wait = (
                self._wait_for_os_quote_ready_diagnostic(timeout if wait_ready else min(timeout, 0.8))
                if self._os_quote_connected
                else self._ready_wait_snapshot(
                    sink=self._os_quote_sink,
                    expected_event=CAPITAL_OS_QUOTE_READY_CODE,
                    event_handler_registered=self._os_quote_event_handler is not None,
                    ready=False,
                    note="enter_monitor_not_connected",
                )
            )
            ready = bool(ready_wait.get("ready"))
            if ready:
                commodity_state = self._load_os_commodity()
                result = {
                    "ok": True,
                    "code": self._os_quote_enter_code,
                    "message": "Oversea quote monitor ready (OnConnect 3001/code 0).",
                    "ready": True,
                    "quote_library": "SKOSQuoteLib",
                    "retry_count": 0,
                    "failure_stage": "",
                    "commodity_load": commodity_state,
                    "ready_wait": ready_wait,
                    **self._os_quote_connection_details(),
                }
                self._os_quote_last_failure_at = None
                self._os_quote_last_failure_result = {}
                write_capital_file_log(self.base_dir, "os_quote_monitor_connect", level="INFO", **result)
                return result
            if not wait_ready:
                return {
                    "ok": bool(self._os_quote_connected),
                    "code": self._os_quote_enter_code,
                    "message": "Oversea quote monitor connected; waiting for OnConnect 3001.",
                    "ready": False,
                    "quote_library": "SKOSQuoteLib",
                    "retry_count": 0,
                    "failure_stage": "waiting_os_quote_3001",
                    "ready_wait": ready_wait,
                    **self._os_quote_connection_details(),
                }

            first_attempt = {**self._os_quote_connection_details(), "ready_wait": ready_wait}
            leave_code = self._leave_os_quote_monitor()
            _pump_com_events(self._comtypes_client, 0.2)
            self._rebind_os_quote_events()
            raw_enter = self._os_quote.SKOSQuoteLib_EnterMonitorLONG()
            self._os_quote_enter_code = _quote_request_return_code(raw_enter)
            self._os_quote_connected = self._os_quote_enter_code == 0
            ready_wait = (
                self._wait_for_os_quote_ready_diagnostic(timeout)
                if self._os_quote_connected
                else self._ready_wait_snapshot(
                    sink=self._os_quote_sink,
                    expected_event=CAPITAL_OS_QUOTE_READY_CODE,
                    event_handler_registered=self._os_quote_event_handler is not None,
                    ready=False,
                    note="reenter_monitor_not_connected",
                )
            )
            ready = bool(ready_wait.get("ready"))
            if ready:
                commodity_state = self._load_os_commodity()
                result = {
                    "ok": True,
                    "code": self._os_quote_enter_code,
                    "message": "Oversea quote monitor recovered and received OnConnect 3001/code 0.",
                    "ready": True,
                    "quote_library": "SKOSQuoteLib",
                    "retry_count": 1,
                    "leave_code": leave_code,
                    "failure_stage": "",
                    "first_attempt": first_attempt,
                    "commodity_load": commodity_state,
                    "ready_wait": ready_wait,
                    **self._os_quote_connection_details(),
                }
                self._os_quote_last_failure_at = None
                self._os_quote_last_failure_result = {}
                write_capital_file_log(self.base_dir, "os_quote_monitor_reconnect", level="INFO", **result)
                return result

            failure_stage, message = self._os_quote_failure_description()
            result = {
                "ok": False,
                "code": self._os_quote_enter_code,
                "message": message,
                "ready": False,
                "quote_library": "SKOSQuoteLib",
                "retry_count": 1,
                "leave_code": leave_code,
                "failure_stage": failure_stage,
                "first_attempt": first_attempt,
                "ready_wait": ready_wait,
                "cooldown_active": True,
                "cooldown_remaining_seconds": CAPITAL_QUOTE_RETRY_COOLDOWN_SECONDS,
                **self._os_quote_connection_details(),
            }
            self._os_quote_last_failure_at = time.monotonic()
            self._os_quote_last_failure_result = dict(result)
            write_capital_file_log(self.base_dir, "os_quote_monitor_reconnect", level="ERROR", **result)
            return result
        except Exception as exc:
            self._os_quote_connected = False
            result = {
                "ok": False,
                "code": self._os_quote_enter_code,
                "message": f"Oversea quote monitor failed: {exc}",
                "ready": False,
                "quote_library": "SKOSQuoteLib",
                "retry_count": 0,
                "failure_stage": "exception",
                **self._os_quote_connection_details(),
            }
            self._os_quote_last_failure_at = time.monotonic()
            self._os_quote_last_failure_result = dict(result)
            write_capital_file_log(self.base_dir, "os_quote_monitor_exception", level="ERROR", error=str(exc), result=result)
            return result

    def _os_quote_connection_details(self) -> dict[str, Any]:
        is_connected_state: int | None = None
        is_connected = getattr(self._os_quote, "SKOSQuoteLib_IsConnected", None)
        if callable(is_connected):
            try:
                is_connected_state = _quote_request_return_code(is_connected())
            except Exception:
                is_connected_state = None
        return {
            "initialize_code": self._os_quote_initialize_code,
            "enter_code": self._os_quote_enter_code,
            "ready": bool(getattr(self._os_quote_sink, "quote_ready", False)),
            "connection_events": list(getattr(self._os_quote_sink, "connection_events", []) if self._os_quote_sink else []),
            "is_connected_state": is_connected_state,
            "event_handler_registered": self._os_quote_event_handler is not None,
            "last_messages": list(getattr(self._os_quote_sink, "last_messages", []) if self._os_quote_sink else []),
            "catalog_complete": bool(getattr(self._os_quote_sink, "catalog_complete", False)),
            "commodity_load_code": self._os_commodity_load_code,
        }

    def _os_quote_retry_cooldown_remaining(self) -> float:
        if self._os_quote_last_failure_at is None:
            return 0.0
        elapsed = max(0.0, time.monotonic() - self._os_quote_last_failure_at)
        return max(0.0, CAPITAL_QUOTE_RETRY_COOLDOWN_SECONDS - elapsed)

    def _os_quote_terminal_connection_event(self) -> dict[str, int] | None:
        events = list(self._os_quote_sink.connection_events if self._os_quote_sink else [])
        for event in reversed(events):
            kind = _int_value(event.get("kind"), -1)
            code = _int_value(event.get("code"), -1)
            if kind == CAPITAL_OS_QUOTE_READY_CODE and code == 0:
                return None
            if kind in {CAPITAL_QUOTE_DISCONNECT_CODE, CAPITAL_QUOTE_CONNECTION_ERROR_CODE} or code != 0:
                return {"kind": kind, "code": code}
        return None

    def _os_quote_failure_description(self) -> tuple[str, str]:
        terminal = self._os_quote_terminal_connection_event()
        if terminal is not None:
            return (
                "os_connection_event",
                f"Capital oversea quote connection failed at event {terminal['kind']}/code {terminal['code']}: "
                f"{_capital_com_message(self._center, terminal['code']) or terminal['code']}.",
            )
        if self._os_quote_enter_code not in {None, 0}:
            return (
                "os_enter_monitor",
                f"SKOSQuoteLib_EnterMonitorLONG failed with code {self._os_quote_enter_code}: "
                f"{_capital_com_message(self._center, self._os_quote_enter_code) or self._os_quote_enter_code}.",
            )
        return (
            "os_quote_3001_timeout",
            "Capital oversea quote monitor did not receive OnConnect 3001/code 0 after one reconnect.",
        )

    def _leave_os_quote_monitor(self) -> int | None:
        self._os_quote_connected = False
        if self._os_quote_sink is not None:
            self._os_quote_sink.quote_ready = False
        leave = getattr(self._os_quote, "SKOSQuoteLib_LeaveMonitor", None)
        if not callable(leave):
            return None
        try:
            return _quote_request_return_code(leave())
        except Exception:
            return None

    def _rebind_os_quote_events(self) -> None:
        if self._os_quote is None or self._sk is None or self._comtypes_client is None:
            raise RuntimeError("SKOSQuoteLib is unavailable for event rebinding.")
        self._disconnect_event_handler(self._os_quote_event_handler)
        self._os_quote_sink = _CapitalOSQuoteEventSink(
            self._sk,
            self._os_quote,
            self._quote_snapshots,
            self._quote_symbol_to_product,
            self._quote_lock,
            self._domestic_h1_bars,
            self._domestic_seen_tick_keys,
            self._domestic_seen_tick_order,
        )
        self._os_quote_event_handler = self._comtypes_client.GetEvents(self._os_quote, self._os_quote_sink)

    def _ready_wait_snapshot(
        self,
        *,
        sink: Any,
        expected_event: int,
        event_handler_registered: bool,
        ready: bool,
        note: str = "",
    ) -> dict[str, Any]:
        events = list(getattr(sink, "connection_events", []) if sink else [])
        return {
            "expected_event": expected_event,
            "timeout_seconds": 0.0,
            "elapsed_ms": 0,
            "ready": bool(ready),
            "timed_out": False,
            "event_count_before": len(events),
            "event_count_after": len(events),
            "event_count_delta": 0,
            "last_event": events[-1] if events else None,
            "terminal_event": None,
            "event_handler_registered": bool(event_handler_registered),
            "pump": _new_com_pump_stats(),
            "note": note,
        }

    def _wait_for_ready_event_diagnostic(
        self,
        *,
        sink: Any,
        timeout_seconds: float,
        expected_event: int,
        event_handler_registered: bool,
        terminal_event_getter: Any,
    ) -> dict[str, Any]:
        timeout = max(0.0, float(timeout_seconds or 0.0))
        events_before = list(getattr(sink, "connection_events", []) if sink else [])
        pump_stats = _new_com_pump_stats()
        started = time.monotonic()
        if sink is None or self._comtypes_client is None:
            return {
                "expected_event": expected_event,
                "timeout_seconds": timeout,
                "elapsed_ms": _elapsed_ms(started),
                "ready": False,
                "timed_out": False,
                "event_count_before": len(events_before),
                "event_count_after": len(events_before),
                "event_count_delta": 0,
                "last_event": events_before[-1] if events_before else None,
                "terminal_event": None,
                "event_handler_registered": bool(event_handler_registered),
                "pump": pump_stats,
                "note": "sink_or_com_client_unavailable",
            }

        def _ready() -> bool:
            return bool(getattr(sink, "quote_ready", False))

        if timeout <= 0:
            _merge_com_pump_stats(pump_stats, _pump_com_events_with_stats(self._comtypes_client, 0.05))
        else:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                _merge_com_pump_stats(pump_stats, _pump_com_events_with_stats(self._comtypes_client, 0.05))
                if _ready():
                    break
                if terminal_event_getter() is not None:
                    break

        events_after = list(getattr(sink, "connection_events", []) if sink else [])
        terminal_event = terminal_event_getter()
        ready = _ready()
        return {
            "expected_event": expected_event,
            "timeout_seconds": timeout,
            "elapsed_ms": _elapsed_ms(started),
            "ready": ready,
            "timed_out": bool(not ready and terminal_event is None),
            "event_count_before": len(events_before),
            "event_count_after": len(events_after),
            "event_count_delta": len(events_after) - len(events_before),
            "last_event": events_after[-1] if events_after else None,
            "terminal_event": terminal_event,
            "event_handler_registered": bool(event_handler_registered),
            "pump": pump_stats,
            "note": "",
        }

    def _wait_for_os_quote_ready_diagnostic(self, timeout_seconds: float) -> dict[str, Any]:
        return self._wait_for_ready_event_diagnostic(
            sink=self._os_quote_sink,
            timeout_seconds=timeout_seconds,
            expected_event=CAPITAL_OS_QUOTE_READY_CODE,
            event_handler_registered=self._os_quote_event_handler is not None,
            terminal_event_getter=self._os_quote_terminal_connection_event,
        )

    def _wait_for_os_quote_ready(self, timeout_seconds: float) -> bool:
        return bool(self._wait_for_os_quote_ready_diagnostic(timeout_seconds).get("ready"))

    def _wait_for_quote_ready_diagnostic(self, timeout_seconds: float = CAPITAL_QUOTE_READY_TIMEOUT_SECONDS) -> dict[str, Any]:
        return self._wait_for_ready_event_diagnostic(
            sink=self._quote_sink,
            timeout_seconds=timeout_seconds,
            expected_event=CAPITAL_QUOTE_READY_CODE,
            event_handler_registered=self._quote_event_handler is not None,
            terminal_event_getter=self._quote_terminal_connection_event,
        )

    def _wait_for_quote_ready(self, timeout_seconds: float = CAPITAL_QUOTE_READY_TIMEOUT_SECONDS) -> bool:
        return bool(self._wait_for_quote_ready_diagnostic(timeout_seconds).get("ready"))

    def _load_os_commodity(self, *, force: bool = False) -> dict[str, Any]:
        if self._os_commodity_load_code == 0 and not force:
            return {"ok": True, "code": 0, "message": "SK_SUCCESS", "cached": True}
        load = getattr(self._order, "SKOrderLib_LoadOSCommodity", None)
        if not callable(load):
            self._os_commodity_load_code = None
            return {"ok": False, "code": None, "message": "SKOrderLib_LoadOSCommodity is unavailable."}
        try:
            self._os_commodity_load_code = _quote_request_return_code(load())
            message = _capital_com_message(self._center, self._os_commodity_load_code)
            result = {
                "ok": self._os_commodity_load_code == 0,
                "code": self._os_commodity_load_code,
                "message": message or str(self._os_commodity_load_code),
                "cached": False,
            }
        except Exception as exc:
            self._os_commodity_load_code = None
            result = {"ok": False, "code": None, "message": f"SKOrderLib_LoadOSCommodity failed: {exc}", "cached": False}
        write_capital_file_log(
            self.base_dir,
            "os_commodity_load",
            level="INFO" if result["ok"] else "ERROR",
            **result,
        )
        return result

    def _quote_connection_details(self) -> dict[str, Any]:
        is_connected_state: int | None = None
        if self._quote is not None:
            is_connected = getattr(self._quote, "SKQuoteLib_IsConnected", None)
            if callable(is_connected):
                try:
                    is_connected_state = int(is_connected())
                except Exception:
                    is_connected_state = None
        return {
            "enter_code": self._quote_enter_code,
            "enter_method": self._quote_enter_method,
            "enter_attempts": [dict(item) for item in self._quote_enter_attempts],
            "ready": bool(getattr(self._quote_sink, "quote_ready", False)),
            "connection_events": list(getattr(self._quote_sink, "connection_events", []) if self._quote_sink else []),
            "is_connected_state": is_connected_state,
            "event_handler_registered": self._quote_event_handler is not None,
            "last_messages": list(getattr(self._quote_sink, "last_messages", []) if self._quote_sink else []),
        }

    def _quote_retry_cooldown_remaining(self) -> float:
        if self._quote_last_failure_at is None:
            return 0.0
        elapsed = max(0.0, time.monotonic() - self._quote_last_failure_at)
        return max(0.0, CAPITAL_QUOTE_RETRY_COOLDOWN_SECONDS - elapsed)

    def _quote_terminal_connection_event(self) -> dict[str, int] | None:
        events = list(self._quote_sink.connection_events if self._quote_sink else [])
        for event in reversed(events):
            kind = _int_value(event.get("kind"), -1)
            code = _int_value(event.get("code"), -1)
            if kind == CAPITAL_QUOTE_READY_CODE and code == 0:
                return None
            if kind in {CAPITAL_QUOTE_DISCONNECT_CODE, CAPITAL_QUOTE_CONNECTION_ERROR_CODE} or code != 0:
                return {"kind": kind, "code": code}
        return None

    def _quote_failure_description(self) -> tuple[str, str]:
        terminal = self._quote_terminal_connection_event()
        if terminal is not None:
            kind = terminal["kind"]
            code = terminal["code"]
            return (
                "connection_event",
                f"Capital quote connection failed at event {kind}/code {code}: "
                f"{_capital_com_message(self._center, code) or code}.",
            )
        if self._quote_enter_code not in {None, 0}:
            method_name = self._quote_enter_method or "SKQuoteLib_EnterMonitor"
            return (
                "enter_monitor",
                f"{method_name} failed with code {self._quote_enter_code}: "
                f"{_capital_com_message(self._center, self._quote_enter_code) or self._quote_enter_code}.",
            )
        return (
            "stocks_ready_timeout",
            "Capital quote monitor connected, but Stocks Ready 3003 was not received after one reconnect; "
            "this indicates Capital quote/account initialization or COM event delivery failure.",
        )

    def _leave_quote_monitor(self) -> int | None:
        self._quote_connected = False
        if self._quote_sink is not None:
            self._quote_sink.quote_ready = False
        leave = getattr(self._quote, "SKQuoteLib_LeaveMonitor", None)
        if not callable(leave):
            return None
        try:
            return int(leave())
        except Exception:
            return None

    def _rebind_quote_events(self) -> None:
        if self._quote is None or self._sk is None or self._comtypes_client is None:
            raise RuntimeError("QuoteLib is unavailable for event rebinding.")
        self._disconnect_event_handler(self._quote_event_handler)
        self._quote_sink = _CapitalQuoteEventSink(
            self._sk,
            self._quote,
            self._quote_snapshots,
            self._quote_symbol_to_product,
            self._quote_lock,
            self._domestic_h1_bars,
            self._domestic_seen_tick_keys,
            self._domestic_seen_tick_order,
        )
        self._quote_event_handler = self._comtypes_client.GetEvents(self._quote, self._quote_sink)

    def domestic_h1_rows(self, product: str, now: Any = None) -> list[dict[str, Any]]:
        """Return a thread-safe snapshot of Capital Tick-built domestic H1 bars."""
        product_key = str(product or "").strip().upper()
        if product_key not in {"TXF", "MXF", "TMF"}:
            return []
        return self.tick_h1_rows(product_key, now=now)

    def tick_h1_rows(self, product: str, now: Any = None) -> list[dict[str, Any]]:
        """Return a thread-safe snapshot of Capital Tick-built H1 bars."""
        product_key = str(product or "").strip().upper()
        if not product_key:
            return []
        try:
            current = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="Asia/Taipei")
            if current.tzinfo is None:
                current = current.tz_localize("Asia/Taipei")
            else:
                current = current.tz_convert("Asia/Taipei")
        except Exception:
            current = pd.Timestamp.now(tz="Asia/Taipei")
        with self._quote_lock:
            bars = self._domestic_h1_bars.get(product_key, {})
            rows: list[dict[str, Any]] = []
            for bucket, original in sorted(bars.items(), key=lambda item: item[0]):
                row = dict(original)
                row["Complete"] = bool(current >= bucket + pd.Timedelta(hours=1))
                rows.append(row)
            return rows

    @staticmethod
    def _disconnect_event_handler(handler: Any) -> None:
        disconnect = getattr(handler, "disconnect", None)
        if callable(disconnect):
            try:
                disconnect()
            except Exception:
                pass

    def subscribe_quote(
        self,
        product: str,
        quote_symbol: str,
        *,
        market_type: str = "",
        quote_exchange_no: str = "",
        exchange_no: str = "",
        settle_ym: str = "",
        capital_symbol: str = "",
    ) -> dict[str, Any]:
        product = str(product or "").strip()
        quote_symbol = str(quote_symbol or "").strip()
        normalized_market = str(market_type or "").strip().lower()
        if normalized_market not in {MARKET_DOMESTIC_FUTURE, MARKET_OVERSEA_FUTURE}:
            normalized_market = MARKET_DOMESTIC_FUTURE if product.upper() == "TW" else MARKET_OVERSEA_FUTURE
        if normalized_market == MARKET_OVERSEA_FUTURE:
            return self._subscribe_os_quote(
                product,
                quote_symbol,
                quote_exchange_no=quote_exchange_no,
                exchange_no=exchange_no,
                settle_ym=settle_ym,
                capital_symbol=capital_symbol,
            )
        if not product or not quote_symbol:
            return {
                "ok": False,
                "code": None,
                "message": "Product and quote symbol are required.",
                "attempts": [],
                "resolved_symbol": quote_symbol,
                "market_no": "",
                "quote_library": "SKQuoteLib",
            }
        connect_result = self.connect_quote_monitor(
            wait_ready=True,
            ready_timeout_seconds=max(CAPITAL_QUOTE_READY_TIMEOUT_SECONDS, self.timeout_seconds),
            prefer_reference_enter_monitor=True,
        )
        if not connect_result.get("ok"):
            if self._domestic_reference_subscribe_allowed(connect_result):
                return self._subscribe_quote_reference_domestic_direct(
                    product,
                    quote_symbol,
                    connect_result=connect_result,
                    settle_ym=settle_ym,
                    capital_symbol=capital_symbol,
                )
            result = dict(connect_result)
            message = str(result.get("message", "")).strip() or "Quote monitor is not connected."
            result["message"] = f"{message.rstrip('.')}; Yahoo/H1 fallback"
            result.setdefault("attempts", [])
            result.setdefault("resolved_symbol", quote_symbol)
            result.setdefault("market_no", "")
            result.setdefault("quote_library", "SKQuoteLib")
            write_capital_file_log(
                self.base_dir,
                "quote_subscribe_fallback",
                level="ERROR",
                product=product,
                quote_symbol=quote_symbol,
                connect_result=connect_result,
                message=result["message"],
            )
            return result
        with self._quote_lock:
            self._quote_symbol_to_product[quote_symbol.upper()] = product
        _pump_com_events(self._comtypes_client, 0.2)

        attempts: list[dict[str, Any]] = []
        raw: Any | None = None
        code: int | None = None
        settle_ym = str(settle_ym or "").strip()
        capital_symbol = str(capital_symbol or quote_symbol).strip()
        resolution_key = f"{product.upper()}|{capital_symbol.upper()}|{settle_ym}"
        resolved_candidate = self._resolved_quote_candidates.get(resolution_key)
        catalog_errors: list[str] = []

        if resolved_candidate is not None:
            raw, code, cached_attempts = _request_quote_candidate_compatible(self._quote, resolved_candidate)
            attempts.extend(cached_attempts)
            if code != 0:
                self._resolved_quote_candidates.pop(resolution_key, None)
                resolved_candidate = None

        if code != 0 and self._quote_sink is not None:
            catalog_rows, catalog_errors, _catalog_details = self.query_quote_catalog_rows()
            configured = CapitalProductConfig(
                product=product,
                capital_symbol=capital_symbol,
                quote_symbol=quote_symbol,
                settle_ym=settle_ym,
                market_type=MARKET_DOMESTIC_FUTURE,
            )
            candidates = build_capital_quote_candidates([configured], catalog_rows)
            if re.fullmatch(r"20\d{4}", settle_ym):
                candidates = [
                    candidate
                    for candidate in candidates
                    if _catalog_row_matches_settle_ym(
                        {"stock_no": candidate.candidate_quote_symbol, "settle_ym": "", "raw": ""},
                        capital_symbol.upper(),
                        settle_ym,
                    )
                ]
            else:
                candidates = [
                    candidate
                    for candidate in candidates
                    if candidate.source not in {"configured", "configured_domestic_market"}
                ]
            candidates = [candidate for candidate in candidates if _int_value(candidate.market_no, 2) == 2]
            for candidate in candidates:
                raw, code, candidate_attempts = _request_quote_candidate_compatible(self._quote, candidate)
                attempts.extend(candidate_attempts)
                if code == 0:
                    resolved_candidate = candidate
                    self._resolved_quote_candidates[resolution_key] = candidate
                    with self._quote_lock:
                        self._quote_symbol_to_product[candidate.candidate_quote_symbol.upper()] = product
                    break

        if code != 0 and not re.fullmatch(r"20\d{4}", settle_ym):
            raw, code, tick_attempts = _request_quote_ticks_compatible(self._quote, quote_symbol)
            attempts.extend(tick_attempts)
            if code != 0:
                raw, code, legacy_attempts = _request_quote_stocks_compatible(self._quote, quote_symbol)
                attempts.extend(legacy_attempts)
        if code is not None:
            message = _capital_com_message(self._center, code)
            _pump_com_events(self._comtypes_client, 0.2)
            ok = code == 0
            if not ok:
                reason = _quote_subscription_failure_reason(code, catalog_errors)
                message = f"{reason}; CSV fallback"
            elif resolved_candidate is not None:
                message = f"SK_SUCCESS; resolved quote symbol {resolved_candidate.candidate_quote_symbol}"
            write_capital_file_log(
                self.base_dir,
                "quote_subscribe" if ok else "quote_subscribe_fallback",
                level="INFO" if ok else "ERROR",
                product=product,
                quote_symbol=quote_symbol,
                code=code,
                message=message,
                attempts=attempts,
                resolved_candidate=resolved_candidate.to_dict() if resolved_candidate is not None else {},
            )
            return {
                **connect_result,
                "ok": ok,
                "code": code,
                "message": message or str(code),
                "attempts": attempts,
                "resolved_symbol": resolved_candidate.candidate_quote_symbol if resolved_candidate is not None else quote_symbol,
                "market_no": resolved_candidate.market_no if resolved_candidate is not None else "",
                "quote_library": "SKQuoteLib",
            }

        last_error = attempts[-1].get("error", "unknown error") if attempts else "unknown error"
        message = f"Quote API signature is incompatible or unavailable: {last_error}; CSV fallback"
        write_capital_file_log(
            self.base_dir,
            "quote_subscribe_fallback",
            level="ERROR",
            product=product,
            quote_symbol=quote_symbol,
            attempts=attempts,
            error=last_error,
            message=message,
        )
        return {
            **connect_result,
            "ok": False,
            "code": None,
            "message": message,
            "attempts": attempts,
            "resolved_symbol": quote_symbol,
            "market_no": "",
            "quote_library": "SKQuoteLib",
        }

    @staticmethod
    def _domestic_reference_subscribe_allowed(connect_result: dict[str, Any]) -> bool:
        ready_wait = connect_result.get("ready_wait") if isinstance(connect_result.get("ready_wait"), dict) else {}
        return bool(
            not connect_result.get("ok")
            and connect_result.get("failure_stage") == "stocks_ready_timeout"
            and _int_value(connect_result.get("enter_code"), -1) == 0
            and not ready_wait.get("terminal_event")
        )

    def _subscribe_quote_reference_domestic_direct(
        self,
        product: str,
        quote_symbol: str,
        *,
        connect_result: dict[str, Any],
        settle_ym: str = "",
        capital_symbol: str = "",
    ) -> dict[str, Any]:
        configured = CapitalProductConfig(
            product=product,
            capital_symbol=str(capital_symbol or quote_symbol).strip(),
            quote_symbol=quote_symbol,
            settle_ym=str(settle_ym or "").strip(),
            market_type=MARKET_DOMESTIC_FUTURE,
        )
        candidates = build_capital_reference_domestic_quote_candidates([configured], [])
        attempts: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        last_row: CapitalQuoteProbeResult | None = None
        resolution_key = f"{product.upper()}|{configured.capital_symbol.upper()}|{configured.settle_ym}"
        timeout = max(0.2, min(float(self.timeout_seconds or CAPITAL_QUOTE_PROBE_TIMEOUT_SECONDS), CAPITAL_QUOTE_PROBE_TIMEOUT_SECONDS))
        for candidate in candidates:
            row = self._subscribe_quote_reference_ticks_zero_candidate(candidate, timeout_seconds=timeout)
            last_row = row
            rows.append(row.to_dict())
            attempts.extend(row.attempts)
            if not row.success:
                continue
            self._resolved_quote_candidates[resolution_key] = candidate
            self._quote_last_failure_at = None
            self._quote_last_failure_result = {}
            result = {
                **connect_result,
                "ok": True,
                "code": _int_value(row.return_code, 0),
                "message": f"stock-trader-main RequestTicks(0) subscribed {candidate.candidate_quote_symbol}; {row.message}".strip(),
                "attempts": attempts,
                "resolved_symbol": candidate.candidate_quote_symbol,
                "market_no": candidate.market_no,
                "quote_library": "SKQuoteLib",
                "quote_received": True,
                "price": row.price,
                "method": row.method,
                "reference_domestic_subscribe": True,
                "reference_domestic_rows": rows,
                "resolved_candidate": candidate.to_dict(),
            }
            write_capital_file_log(
                self.base_dir,
                "quote_reference_subscribe",
                level="INFO",
                product=product,
                quote_symbol=quote_symbol,
                result=result,
            )
            return result

        successful_request = any(_int_value(attempt.get("code"), -1) == 0 for attempt in attempts)
        failure_stage = "reference_domestic_no_quote" if successful_request else "reference_domestic_request_failed"
        last_message = str(last_row.message if last_row is not None else "").strip()
        code = _int_value(last_row.return_code, None) if last_row is not None and last_row.return_code else None
        message = (
            "EnterMonitor succeeded but Stocks Ready 3003 was not received; "
            "stock-trader-main RequestTicks(0) did not produce a valid quote"
        )
        if last_message:
            message = f"{message}: {last_message}"
        message = f"{message}; Yahoo/H1 fallback"
        result = {
            **connect_result,
            "ok": False,
            "code": code,
            "message": message,
            "failure_stage": failure_stage,
            "attempts": attempts,
            "resolved_symbol": quote_symbol,
            "market_no": "",
            "quote_library": "SKQuoteLib",
            "quote_received": False,
            "reference_domestic_subscribe": True,
            "reference_domestic_rows": rows,
        }
        write_capital_file_log(
            self.base_dir,
            "quote_reference_subscribe_fallback",
            level="ERROR",
            product=product,
            quote_symbol=quote_symbol,
            result=result,
        )
        return result

    def _subscribe_quote_reference_ticks_zero_candidate(
        self,
        candidate: CapitalQuoteCandidate,
        *,
        timeout_seconds: float,
    ) -> CapitalQuoteProbeResult:
        if self._quote is None or self._comtypes_client is None:
            return CapitalQuoteProbeResult.from_dict(
                {
                    **candidate.to_dict(),
                    "status": "failed",
                    "message": "Quote monitor is not connected.",
                }
            )
        product = candidate.product
        symbol = candidate.candidate_quote_symbol
        with self._quote_lock:
            self._quote_symbol_to_product[symbol.upper()] = product
            self._quote_snapshots.pop(product, None)
        raw, code, attempts = _request_quote_candidate_reference_ticks_zero(self._quote, candidate)
        method = _first_success_quote_method(attempts) or (attempts[-1].get("method", "") if attempts else "")
        return_code = "" if code is None else str(code)
        if code != 0:
            message = f"RequestTicks(0) subscribe failed: {code}; attempts: {_quote_attempt_summary(attempts)}"
            return CapitalQuoteProbeResult(
                product=product,
                current_quote_symbol=candidate.current_quote_symbol,
                candidate_quote_symbol=symbol,
                market_type=candidate.market_type,
                market_no=candidate.market_no,
                exchange_no=candidate.exchange_no,
                settle_ym=candidate.settle_ym,
                quote_library="SKQuoteLib",
                method=method,
                return_code=return_code,
                quote_received=False,
                status="failed",
                message=message,
                source=candidate.source,
                attempts=attempts,
                raw=candidate.raw,
            )

        snapshot = self._wait_for_quote_snapshot(candidate, timeout_seconds=timeout_seconds)
        if snapshot is None or snapshot.price is None or snapshot.price <= 0:
            message = f"RequestTicks(0) OK but no valid price within {timeout_seconds:g}s; attempts: {_quote_attempt_summary(attempts)}"
            return CapitalQuoteProbeResult(
                product=product,
                current_quote_symbol=candidate.current_quote_symbol,
                candidate_quote_symbol=symbol,
                market_type=candidate.market_type,
                market_no=candidate.market_no,
                exchange_no=candidate.exchange_no,
                settle_ym=candidate.settle_ym,
                quote_library="SKQuoteLib",
                method=method,
                return_code=return_code,
                quote_received=False,
                status="no_quote",
                message=message,
                source=candidate.source,
                attempts=attempts,
                raw=candidate.raw,
            )
        age_seconds = _quote_snapshot_age_seconds(snapshot)
        return CapitalQuoteProbeResult(
            product=product,
            current_quote_symbol=candidate.current_quote_symbol,
            candidate_quote_symbol=symbol,
            market_type=candidate.market_type,
            market_no=candidate.market_no,
            exchange_no=candidate.exchange_no,
            settle_ym=candidate.settle_ym,
            quote_library="SKQuoteLib",
            method=method,
            return_code=return_code,
            quote_received=True,
            price=snapshot.price,
            age_seconds=age_seconds,
            status="success_snapshot" if snapshot.source == "capital_quote_snapshot" else "success",
            message=f"stock-trader-main reference-style RequestTicks(0) received Capital quote. {snapshot.message or ''}".strip(),
            source=candidate.source,
            attempts=attempts,
            raw=candidate.raw,
        )

    def _subscribe_os_quote(
        self,
        product: str,
        quote_symbol: str,
        *,
        quote_exchange_no: str = "",
        exchange_no: str = "",
        settle_ym: str = "",
        capital_symbol: str = "",
    ) -> dict[str, Any]:
        product = str(product or "").strip()
        quote_symbol = str(quote_symbol or "").strip()
        quote_exchange_no = str(quote_exchange_no or "").strip()
        exchange_no = str(exchange_no or "").strip()
        settle_ym = str(settle_ym or "").strip()
        capital_symbol = str(capital_symbol or quote_symbol).strip()
        if not product or not quote_symbol:
            return {
                "ok": False,
                "code": None,
                "message": "Product and oversea quote symbol are required.",
                "attempts": [],
                "resolved_symbol": quote_symbol,
                "market_no": "",
                "quote_library": "SKOSQuoteLib",
                "quote_exchange_no": quote_exchange_no,
                "order_symbol": capital_symbol,
            }
        connect_result = self.connect_os_quote_monitor(
            wait_ready=True,
            ready_timeout_seconds=max(CAPITAL_QUOTE_READY_TIMEOUT_SECONDS, self.timeout_seconds),
        )
        if not connect_result.get("ok"):
            result = dict(connect_result)
            message = str(result.get("message", "")).strip() or "Oversea quote monitor is not connected."
            result.update(
                {
                    "message": f"{message.rstrip('.')}; Yahoo/H1 fallback",
                    "attempts": [],
                    "resolved_symbol": quote_symbol,
                    "market_no": "",
                    "quote_library": "SKOSQuoteLib",
                    "quote_exchange_no": quote_exchange_no,
                    "order_symbol": capital_symbol,
                }
            )
            write_capital_file_log(
                self.base_dir,
                "os_quote_subscribe_fallback",
                level="ERROR",
                product=product,
                quote_symbol=quote_symbol,
                result=result,
            )
            return result

        configured = CapitalProductConfig(
            product=product,
            capital_symbol=capital_symbol,
            quote_symbol=quote_symbol,
            market_type=MARKET_OVERSEA_FUTURE,
            exchange_no=exchange_no,
            settle_ym=settle_ym,
            quote_exchange_no=quote_exchange_no,
        )
        cache_key = _resolved_quote_cache_key(product, settle_ym)
        cached = self._resolved_quote_candidates.get(cache_key)
        attempts: list[dict[str, Any]] = []
        candidates: list[CapitalQuoteCandidate] = []
        catalog_errors: list[str] = []
        catalog_details: dict[str, Any] = {}
        candidates.extend(build_capital_os_example_quote_candidates([configured]))
        if cached is not None:
            candidates.append(cached)
        if quote_exchange_no and quote_symbol:
            candidates.append(
                CapitalQuoteCandidate(
                    product=product,
                    current_quote_symbol=quote_symbol,
                    candidate_quote_symbol=quote_symbol,
                    market_type=MARKET_OVERSEA_FUTURE,
                    exchange_no=exchange_no,
                    settle_ym=settle_ym,
                    quote_exchange_no=quote_exchange_no,
                    order_exchange_no=exchange_no,
                    order_symbol=_join_order_symbol(capital_symbol, settle_ym),
                    source="configured_os_quote",
                )
            )
        resolved_candidate: CapitalQuoteCandidate | None = None
        raw: Any | None = None
        code: int | None = None
        attempted_keys: set[tuple[str, str]] = set()

        def try_candidates(values: list[CapitalQuoteCandidate]) -> CapitalQuoteCandidate | None:
            nonlocal raw, code
            for candidate in values:
                candidate_key = (
                    candidate.quote_exchange_no.strip().upper(),
                    candidate.candidate_quote_symbol.strip().upper(),
                )
                if candidate_key in attempted_keys:
                    continue
                attempted_keys.add(candidate_key)
                mapping_key = f"{candidate.quote_exchange_no.upper()},{candidate.candidate_quote_symbol.upper()}"
                with self._quote_lock:
                    self._quote_symbol_to_product[mapping_key] = product
                    self._quote_symbol_to_product[candidate.candidate_quote_symbol.upper()] = product
                raw, code, candidate_attempts = _request_os_quote_candidate(self._os_quote, candidate)
                attempts.extend(candidate_attempts)
                if code == 0:
                    self._resolved_quote_candidates[cache_key] = candidate
                    return candidate
            return None

        resolved_candidate = try_candidates(candidates)
        if resolved_candidate is None:
            catalog_rows, catalog_errors, catalog_details = self.query_os_quote_catalog_rows(
                force_refresh=bool(cached or candidates)
            )
            catalog_candidates = build_capital_os_quote_candidates([configured], catalog_rows)
            candidates.extend(catalog_candidates)
            resolved_candidate = try_candidates(catalog_candidates)
        if resolved_candidate is None:
            reason = "No matching Capital oversea quote product was found in SKOSQuoteLib_GetOverseaProductDetail."
            if code not in {None, 0}:
                reason = _quote_subscription_failure_reason(code, catalog_errors)
            elif catalog_errors:
                reason = "; ".join(catalog_errors[-3:])
            message = f"{reason}; Yahoo/H1 fallback"
            result = {
                **connect_result,
                "ok": False,
                "code": code,
                "message": message,
                "attempts": attempts,
                "resolved_symbol": quote_symbol,
                "market_no": "",
                "quote_library": "SKOSQuoteLib",
                "quote_exchange_no": quote_exchange_no,
                "order_symbol": _join_order_symbol(capital_symbol, settle_ym),
                "catalog": catalog_details,
            }
            write_capital_file_log(self.base_dir, "os_quote_subscribe_fallback", level="ERROR", product=product, result=result)
            return result

        _pump_com_events(self._comtypes_client, 0.2)
        message = (
            f"SK_SUCCESS; SKOSQuoteLib subscribed "
            f"{resolved_candidate.quote_exchange_no},{resolved_candidate.candidate_quote_symbol}"
        )
        result = {
            **connect_result,
            "ok": True,
            "code": 0,
            "message": message,
            "attempts": attempts,
            "resolved_symbol": resolved_candidate.candidate_quote_symbol,
            "market_no": "",
            "quote_library": "SKOSQuoteLib",
            "quote_exchange_no": resolved_candidate.quote_exchange_no,
            "order_exchange_no": resolved_candidate.order_exchange_no,
            "order_symbol": resolved_candidate.order_symbol,
            "settle_ym": resolved_candidate.settle_ym,
            "last_trade_date": resolved_candidate.last_trade_date,
            "resolved_candidate": resolved_candidate.to_dict(),
            "catalog": catalog_details,
        }
        write_capital_file_log(self.base_dir, "os_quote_subscribe", level="INFO", product=product, result=result)
        return result

    def query_os_quote_catalog_rows(
        self,
        *,
        force_refresh: bool = False,
        timeout_seconds: float = CAPITAL_QUOTE_READY_TIMEOUT_SECONDS,
    ) -> tuple[list[dict[str, str]], list[str], dict[str, Any]]:
        sink = self._os_quote_sink
        if self._os_quote is None or sink is None or self._comtypes_client is None:
            return [], ["SKOSQuoteLib is unavailable."], {"ready": False}
        if not sink.quote_ready:
            return [], ["Oversea quote catalog is unavailable before OnConnect 3001/code 0."], {"ready": False}
        if sink.catalog_complete and sink.product_rows and not force_refresh:
            return list(sink.product_rows), list(sink.catalog_errors), {
                "ready": True,
                "cached": True,
                "row_count": len(sink.product_rows),
                "complete": True,
            }
        sink.product_rows = []
        sink.catalog_errors = []
        sink.catalog_complete = False
        try:
            raw = self._os_quote.SKOSQuoteLib_GetOverseaProductDetail(1)
            code = _quote_request_return_code(raw)
        except Exception as exc:
            return [], [f"SKOSQuoteLib_GetOverseaProductDetail failed: {exc}"], {"ready": True, "complete": False}
        details = {
            "ready": True,
            "cached": False,
            "request_code": code,
            "request_raw_type": type(raw).__name__,
            "complete": False,
        }
        if code != 0:
            message = _capital_com_message(self._center, code) or str(code)
            return [], [f"SKOSQuoteLib_GetOverseaProductDetail returned {code}: {message}"], details
        deadline = time.monotonic() + max(0.1, float(timeout_seconds or 0.1))
        while time.monotonic() < deadline:
            _pump_com_events(self._comtypes_client, 0.05)
            if sink.catalog_complete:
                break
            if sink.catalog_errors:
                break
        details["complete"] = sink.catalog_complete
        details["row_count"] = len(sink.product_rows)
        errors = list(sink.catalog_errors)
        if not sink.catalog_complete:
            errors.append("Oversea product catalog did not receive the ## completion marker.")
        if not sink.product_rows:
            errors.append("Oversea product catalog returned no product rows.")
        write_capital_file_log(
            self.base_dir,
            "os_quote_catalog",
            level="INFO" if sink.product_rows and sink.catalog_complete else "ERROR",
            details=details,
            errors=errors,
        )
        return list(sink.product_rows), errors, details

    def latest_quote(self, product: str) -> CapitalQuoteSnapshot | None:
        with self._quote_lock:
            snapshot = self._quote_snapshots.get(str(product or "").strip())
            return CapitalQuoteSnapshot.from_dict(snapshot.to_dict()) if snapshot is not None else None

    def diagnose_quote_products(
        self,
        products: list[CapitalProductConfig | dict[str, Any]],
        *,
        probe_timeout_seconds: float = CAPITAL_QUOTE_PROBE_TIMEOUT_SECONDS,
        max_candidates_per_product: int = 30,
        use_reference_domestic_flow: bool = True,
    ) -> CapitalQuoteDiscoveryResult:
        started = time.monotonic()
        probed_at = iso_now()
        product_configs = [
            item if isinstance(item, CapitalProductConfig) else CapitalProductConfig.from_dict(item)
            for item in products
        ]
        product_configs = [product for product in product_configs if product.product.strip()]
        if not product_configs:
            return CapitalQuoteDiscoveryResult(False, message="No products to diagnose.", probed_at=probed_at)
        pythoncom_status = capital_pythoncom_status()
        if not self.is_connected or self._center is None:
            rows = [
                CapitalQuoteProbeResult(
                    product=product.product,
                    current_quote_symbol=product.quote_symbol or product.capital_symbol,
                    candidate_quote_symbol=product.quote_symbol or product.capital_symbol,
                    market_type=product.market_type,
                    exchange_no=product.exchange_no,
                    settle_ym=product.settle_ym,
                    status="failed",
                    message="Capital session is not connected.",
                )
                for product in product_configs
            ]
            return CapitalQuoteDiscoveryResult(
                False,
                message="Capital session is not connected.",
                probed_at=probed_at,
                rows=rows,
                details={"pythoncom": pythoncom_status},
            )

        rows: list[CapitalQuoteProbeResult] = []
        errors: list[str] = []
        candidates: list[CapitalQuoteCandidate] = []
        connection_details: dict[str, Any] = {}
        catalog_details_by_library: dict[str, Any] = {}
        reference_domestic_flow: dict[str, Any] = {
            "enabled": bool(use_reference_domestic_flow),
            "fallback_used": False,
            "fallback_reason": "",
            "attempted_products": [],
            "success_products": [],
        }
        reference_oversea_flow: dict[str, Any] = {
            "enabled": True,
            "attempted_products": [],
            "success_products": [],
            "attempted_symbols": [],
            "success_symbols": [],
        }
        market_groups = (
            (
                "SKQuoteLib",
                [item for item in product_configs if item.market_type == MARKET_DOMESTIC_FUTURE],
            ),
            (
                "SKOSQuoteLib",
                [item for item in product_configs if item.market_type != MARKET_DOMESTIC_FUTURE],
            ),
        )
        for quote_library, group in market_groups:
            if not group:
                continue
            if quote_library == "SKOSQuoteLib":
                connect_result = self.connect_os_quote_monitor(
                    wait_ready=True,
                    ready_timeout_seconds=CAPITAL_QUOTE_READY_TIMEOUT_SECONDS,
                    force_retry=True,
                )
            else:
                connect_result = self.connect_quote_monitor(
                    wait_ready=True,
                    ready_timeout_seconds=CAPITAL_QUOTE_READY_TIMEOUT_SECONDS,
                    force_retry=True,
                    prefer_reference_enter_monitor=bool(use_reference_domestic_flow),
                )
            connection_details[quote_library] = connect_result
            ready_wait = connect_result.get("ready_wait") if isinstance(connect_result.get("ready_wait"), dict) else {}
            domestic_reference_probe_allowed = bool(
                quote_library == "SKQuoteLib"
                and use_reference_domestic_flow
                and not connect_result.get("ok")
                and connect_result.get("failure_stage") == "stocks_ready_timeout"
                and _int_value(connect_result.get("enter_code"), -1) == 0
                and not ready_wait.get("terminal_event")
            )
            if not connect_result.get("ok") and not domestic_reference_probe_allowed:
                failure_message = str(connect_result.get("message", "")).strip() or f"{quote_library} is not ready."
                errors.append(f"{quote_library}: {failure_message}")
                for product in group:
                    rows.append(
                        CapitalQuoteProbeResult(
                            product=product.product,
                            current_quote_symbol=product.quote_symbol or product.capital_symbol,
                            candidate_quote_symbol=product.quote_symbol or product.capital_symbol,
                            market_type=product.market_type,
                            exchange_no=product.exchange_no,
                            settle_ym=product.settle_ym,
                            quote_exchange_no=product.quote_exchange_no,
                            quote_library=quote_library,
                            status="failed",
                            message=failure_message,
                        )
                    )
                continue
            if quote_library == "SKOSQuoteLib":
                example_candidates = build_capital_os_example_quote_candidates(group)
                catalog_rows, catalog_errors, catalog_details = self.query_os_quote_catalog_rows(force_refresh=True)
                catalog_details = {
                    **catalog_details,
                    "example_style_candidates": len(example_candidates),
                    "example_style_request": "SKOSQuoteLib_RequestTicks(0, 'EXCHANGE,SYMBOL0000')",
                }
                group_candidates = example_candidates + build_capital_os_quote_candidates(group, catalog_rows)
            elif domestic_reference_probe_allowed:
                reference_domestic_flow["fallback_used"] = True
                reference_domestic_flow["fallback_reason"] = str(connect_result.get("message", "")).strip()
                catalog_rows = []
                catalog_errors = []
                catalog_details = {
                    "ready": False,
                    "reference_direct_probe": True,
                    "reason": "Stocks Ready 3003 was not received; using stock-trader-main RequestTicks(0) diagnostic flow.",
                }
                group_candidates = build_capital_reference_domestic_quote_candidates(group, catalog_rows)
            else:
                catalog_rows, catalog_errors, catalog_details = self.query_quote_catalog_rows()
                group_candidates = (
                    build_capital_reference_domestic_quote_candidates(group, catalog_rows)
                    if use_reference_domestic_flow
                    else build_capital_quote_candidates(group, catalog_rows)
                )
            catalog_details_by_library[quote_library] = catalog_details
            errors.extend(f"{quote_library}: {message}" for message in catalog_errors)
            candidates.extend(group_candidates)
            candidates_by_product: dict[str, list[CapitalQuoteCandidate]] = {}
            for candidate in group_candidates:
                candidates_by_product.setdefault(candidate.product, []).append(candidate)
            for product in group:
                product_candidates = candidates_by_product.get(product.product, [])[: max(1, int(max_candidates_per_product or 1))]
                if not product_candidates:
                    rows.append(
                        CapitalQuoteProbeResult(
                            product=product.product,
                            current_quote_symbol=product.quote_symbol or product.capital_symbol,
                            candidate_quote_symbol=product.quote_symbol or product.capital_symbol,
                            market_type=product.market_type,
                            exchange_no=product.exchange_no,
                            settle_ym=product.settle_ym,
                            quote_exchange_no=product.quote_exchange_no,
                            quote_library=quote_library,
                            status="failed",
                            message="No matching quote candidate was found in the Capital product catalog.",
                        )
                    )
                    errors.append(f"{product.product}: no matching {quote_library} catalog candidate.")
                    continue
                product_success = False
                for candidate in product_candidates:
                    if quote_library == "SKOSQuoteLib":
                        if candidate.source == "example_style_0000":
                            if product.product not in reference_oversea_flow["attempted_products"]:
                                reference_oversea_flow["attempted_products"].append(product.product)
                            symbol_key = f"{candidate.quote_exchange_no},{candidate.candidate_quote_symbol}"
                            if symbol_key not in reference_oversea_flow["attempted_symbols"]:
                                reference_oversea_flow["attempted_symbols"].append(symbol_key)
                        row = self._probe_os_quote_candidate(candidate, timeout_seconds=probe_timeout_seconds)
                    else:
                        if use_reference_domestic_flow and product.product not in reference_domestic_flow["attempted_products"]:
                            reference_domestic_flow["attempted_products"].append(product.product)
                        row = self._probe_quote_candidate(
                            candidate,
                            timeout_seconds=probe_timeout_seconds,
                            use_reference_flow=bool(use_reference_domestic_flow),
                        )
                    rows.append(row)
                    if row.success:
                        product_success = True
                        if (
                            quote_library == "SKQuoteLib"
                            and use_reference_domestic_flow
                            and product.product not in reference_domestic_flow["success_products"]
                            and any(attempt.get("reference") == "stock-trader-main" for attempt in row.attempts)
                        ):
                            reference_domestic_flow["success_products"].append(product.product)
                        if quote_library == "SKOSQuoteLib" and candidate.source == "example_style_0000":
                            if product.product not in reference_oversea_flow["success_products"]:
                                reference_oversea_flow["success_products"].append(product.product)
                            symbol_key = f"{candidate.quote_exchange_no},{candidate.candidate_quote_symbol}"
                            if symbol_key not in reference_oversea_flow["success_symbols"]:
                                reference_oversea_flow["success_symbols"].append(symbol_key)
                        break
                if not product_success:
                    errors.append(f"{product.product}: no candidate produced a valid Capital quote.")

        success_products = {row.product for row in rows if row.success}
        ok = all(product.product in success_products for product in product_configs)
        message = f"Quote diagnosis completed: {len(success_products)}/{len(product_configs)} product(s) succeeded."
        connection_summary = _quote_diagnostic_connection_summary(connection_details)
        result = CapitalQuoteDiscoveryResult(
            ok=ok,
            message=message,
            probed_at=probed_at,
            rows=rows,
            candidates=candidates,
            errors=errors,
            details={
                **(
                    _quote_diagnostic_connection_details(next(iter(connection_details.values())))
                    if len(connection_details) == 1
                    else {}
                ),
                "connections": connection_details,
                "connection_summary": connection_summary,
                "catalogs": catalog_details_by_library,
                "reference_domestic_flow": reference_domestic_flow,
                "reference_oversea_flow": reference_oversea_flow,
                "pythoncom": pythoncom_status,
                "elapsed_ms": _elapsed_ms(started),
            },
        )
        write_capital_file_log(
            self.base_dir,
            "quote_diagnosis_result",
            level="INFO" if ok else "WARNING",
            ok=ok,
            message=message,
            success_products=sorted(success_products),
            error_count=len(errors),
            connections=connection_summary,
            reference_domestic_flow=reference_domestic_flow,
            reference_oversea_flow=reference_oversea_flow,
            pythoncom=pythoncom_status,
            elapsed_ms=_elapsed_ms(started),
        )
        return result

    def _probe_os_quote_candidate(
        self,
        candidate: CapitalQuoteCandidate,
        *,
        timeout_seconds: float,
    ) -> CapitalQuoteProbeResult:
        if self._os_quote is None or self._comtypes_client is None:
            return CapitalQuoteProbeResult.from_dict(
                {
                    **candidate.to_dict(),
                    "quote_library": "SKOSQuoteLib",
                    "status": "failed",
                    "message": "SKOSQuoteLib is not connected.",
                }
            )
        mapping_key = f"{candidate.quote_exchange_no.upper()},{candidate.candidate_quote_symbol.upper()}"
        with self._quote_lock:
            self._quote_symbol_to_product[mapping_key] = candidate.product
            self._quote_symbol_to_product[candidate.candidate_quote_symbol.upper()] = candidate.product
            self._quote_snapshots.pop(candidate.product, None)
        _raw, code, attempts = _request_os_quote_candidate(self._os_quote, candidate)
        if candidate.source == "example_style_0000":
            write_capital_file_log(
                self.base_dir,
                "os_quote_example_probe_attempt",
                level="INFO" if code == 0 else "WARNING",
                product=candidate.product,
                quote_symbol=f"{candidate.quote_exchange_no},{candidate.candidate_quote_symbol}",
                return_code=code,
                attempts=attempts,
                source=candidate.source,
            )
        method = _first_success_quote_method(attempts) or (attempts[-1].get("method", "") if attempts else "")
        common = {
            **candidate.to_dict(),
            "quote_library": "SKOSQuoteLib",
            "method": method,
            "return_code": "" if code is None else str(code),
            "attempts": attempts,
        }
        if code != 0:
            return CapitalQuoteProbeResult.from_dict(
                {
                    **common,
                    "status": "failed",
                    "message": f"subscribe failed: {code}; attempts: {_quote_attempt_summary(attempts)}",
                }
            )
        deadline = time.monotonic() + max(0.1, float(timeout_seconds or 0.1))
        snapshot: CapitalQuoteSnapshot | None = None
        while time.monotonic() < deadline:
            _pump_com_events(self._comtypes_client, 0.1)
            snapshot = self.latest_quote(candidate.product)
            if snapshot is not None and snapshot.price is not None and snapshot.price > 0:
                break
        if snapshot is None or snapshot.price is None or snapshot.price <= 0:
            return CapitalQuoteProbeResult.from_dict(
                {
                    **common,
                    "status": "no_quote",
                    "message": f"subscribe OK but no valid price within {timeout_seconds:g}s.",
                }
            )
        return CapitalQuoteProbeResult.from_dict(
            {
                **common,
                "quote_received": True,
                "price": snapshot.price,
                "age_seconds": _quote_snapshot_age_seconds(snapshot),
                "status": "success",
                "message": (
                    f"example-style RequestTicks(0) received Capital oversea quote. {snapshot.message or ''}".strip()
                    if candidate.source == "example_style_0000"
                    else snapshot.message or "Capital oversea quote received."
                ),
            }
        )

    def query_quote_catalog_rows(self) -> tuple[list[dict[str, str]], list[str], dict[str, Any]]:
        if self._quote is None or self._quote_sink is None or self._comtypes_client is None:
            return [], ["Quote monitor is not connected."], {}
        if not self._quote_sink.quote_ready:
            return [], [f"Quote catalog is unavailable before stock-ready event {CAPITAL_QUOTE_READY_CODE}."], {"ready": False}
        errors: list[str] = []
        details: dict[str, Any] = {"stock_list_attempts": {}, "oversea_attempts": []}
        start_stock_count = len(self._quote_sink.stock_list_rows)
        start_oversea_count = len(self._quote_sink.oversea_product_rows)
        for market_no in CAPITAL_QUOTE_STOCK_MARKET_NOS:
            raw, code, attempts = _request_quote_stock_list_compatible(self._quote, market_no)
            details["stock_list_attempts"][str(market_no)] = attempts
            if code != 0:
                errors.append(f"RequestStockList market {market_no} failed: {code}; attempts: {_quote_attempt_summary(attempts)}")
            _pump_com_events(self._comtypes_client, 0.3)
        oversea_attempts = _request_oversea_quote_catalog_compatible(self._quote)
        details["oversea_attempts"] = oversea_attempts
        _pump_com_events(self._comtypes_client, 0.5)
        rows = self._quote_sink.stock_list_rows[start_stock_count:] + self._quote_sink.oversea_product_rows[start_oversea_count:]
        details["stock_list_rows"] = len(self._quote_sink.stock_list_rows) - start_stock_count
        details["oversea_rows"] = len(self._quote_sink.oversea_product_rows) - start_oversea_count
        return rows, errors, details

    def _probe_quote_candidate(
        self,
        candidate: CapitalQuoteCandidate,
        *,
        timeout_seconds: float,
        use_reference_flow: bool = False,
    ) -> CapitalQuoteProbeResult:
        if self._quote is None or self._comtypes_client is None:
            return CapitalQuoteProbeResult.from_dict(
                {
                    **candidate.to_dict(),
                    "status": "failed",
                    "message": "Quote monitor is not connected.",
                }
            )
        product = candidate.product
        symbol = candidate.candidate_quote_symbol
        with self._quote_lock:
            self._quote_symbol_to_product[symbol.upper()] = product
            self._quote_snapshots.pop(product, None)
        if use_reference_flow:
            raw, code, attempts = _request_quote_candidate_reference_compatible(self._quote, candidate)
            write_capital_file_log(
                self.base_dir,
                "quote_reference_probe_attempt",
                level="INFO" if code == 0 else "WARNING",
                product=product,
                quote_symbol=symbol,
                return_code=code,
                attempts=attempts,
                source=candidate.source,
            )
        else:
            raw, code, attempts = _request_quote_candidate_compatible(self._quote, candidate)
        method = _first_success_quote_method(attempts) or (attempts[-1].get("method", "") if attempts else "")
        return_code = "" if code is None else str(code)
        if code != 0:
            message = f"subscribe failed: {code}; attempts: {_quote_attempt_summary(attempts)}"
            return CapitalQuoteProbeResult(
                product=product,
                current_quote_symbol=candidate.current_quote_symbol,
                candidate_quote_symbol=symbol,
                market_type=candidate.market_type,
                market_no=candidate.market_no,
                exchange_no=candidate.exchange_no,
                settle_ym=candidate.settle_ym,
                quote_library="SKQuoteLib",
                method=method,
                return_code=return_code,
                quote_received=False,
                status="failed",
                message=message,
                source=candidate.source,
                attempts=attempts,
                raw=candidate.raw,
            )

        snapshot = self._wait_for_quote_snapshot(candidate, timeout_seconds=timeout_seconds)
        if snapshot is None or snapshot.price is None or snapshot.price <= 0:
            message = f"subscribe OK but no valid price within {timeout_seconds:g}s; attempts: {_quote_attempt_summary(attempts)}"
            return CapitalQuoteProbeResult(
                product=product,
                current_quote_symbol=candidate.current_quote_symbol,
                candidate_quote_symbol=symbol,
                market_type=candidate.market_type,
                market_no=candidate.market_no,
                exchange_no=candidate.exchange_no,
                settle_ym=candidate.settle_ym,
                quote_library="SKQuoteLib",
                method=method,
                return_code=return_code,
                quote_received=False,
                status="no_quote",
                message=message,
                source=candidate.source,
                attempts=attempts,
                raw=candidate.raw,
            )
        age_seconds = _quote_snapshot_age_seconds(snapshot)
        status = "success_snapshot" if snapshot.source == "capital_quote_snapshot" else "success"
        message = snapshot.message or "Capital quote received."
        if use_reference_flow:
            message = f"stock-trader-main reference-style direct probe received Capital quote. {message}".strip()
        return CapitalQuoteProbeResult(
            product=product,
            current_quote_symbol=candidate.current_quote_symbol,
            candidate_quote_symbol=symbol,
            market_type=candidate.market_type,
            market_no=candidate.market_no,
            exchange_no=candidate.exchange_no,
            settle_ym=candidate.settle_ym,
            quote_library="SKQuoteLib",
            method=method,
            return_code=return_code,
            quote_received=True,
            price=snapshot.price,
            age_seconds=age_seconds,
            status=status,
            message=message,
            source=candidate.source,
            attempts=attempts,
            raw=candidate.raw,
        )

    def _wait_for_quote_snapshot(self, candidate: CapitalQuoteCandidate, *, timeout_seconds: float) -> CapitalQuoteSnapshot | None:
        deadline = time.monotonic() + max(0.1, float(timeout_seconds or 0.1))
        while time.monotonic() < deadline:
            _pump_com_events(self._comtypes_client, 0.1)
            snapshot = self.latest_quote(candidate.product)
            if snapshot is not None and snapshot.price is not None and snapshot.price > 0:
                return snapshot
            snapshot = self._read_quote_snapshot_by_market_and_symbol(candidate)
            if snapshot is not None and snapshot.price is not None and snapshot.price > 0:
                with self._quote_lock:
                    self._quote_snapshots[candidate.product] = snapshot
                return snapshot
        return None

    def _read_quote_snapshot_by_market_and_symbol(self, candidate: CapitalQuoteCandidate) -> CapitalQuoteSnapshot | None:
        if self._quote is None or self._sk is None:
            return None
        stock_factory = getattr(self._sk, "SKSTOCKLONG", None)
        if not callable(stock_factory):
            return None
        methods = [
            getattr(self._quote, "SKQuoteLib_GetStockByMarketAndNo", None),
            getattr(self._quote, "GetStockByMarketAndNo", None),
        ]
        market_nos = [_int_value(candidate.market_no, -1)] if candidate.market_no else list(CAPITAL_QUOTE_STOCK_MARKET_NOS)
        for method in methods:
            if not callable(method):
                continue
            for market_no in market_nos:
                if market_no < 0:
                    continue
                stock = stock_factory()
                for market_arg in (market_no, ctypes.c_short(market_no)):
                    try:
                        raw = method(market_arg, candidate.candidate_quote_symbol, stock)
                    except Exception:
                        continue
                    if isinstance(raw, (tuple, list)) and raw:
                        if _quote_request_return_code(raw) != 0:
                            continue
                        possible_stock = next((item for item in raw if hasattr(item, "bstrStockNo") or hasattr(item, "nClose")), None)
                        if possible_stock is not None:
                            stock = possible_stock
                    elif _quote_request_return_code(raw) != 0:
                        continue
                    snapshot = _quote_snapshot_from_stock(
                        candidate.product,
                        candidate.candidate_quote_symbol,
                        stock,
                        source="capital_quote_snapshot",
                        message=f"snapshot market={market_no}",
                    )
                    if snapshot is not None:
                        return snapshot
        return None

    def query_positions_and_active_orders(
        self,
        accounts: list[CapitalAccount] | None = None,
        *,
        order_report_interval_seconds: float = 5.0,
    ) -> CapitalAccountSnapshotResult:
        started = time.monotonic()
        queried_at = iso_now()
        if not self.is_connected or self._order is None or self._center is None:
            return CapitalAccountSnapshotResult(False, message="Capital session is not connected.", queried_at=queried_at)

        target_accounts = [
            account
            for account in (accounts if accounts is not None else self.accounts)
            if account.account_type in {"TF", "OF"} and account.full_account
        ]
        if not target_accounts:
            return CapitalAccountSnapshotResult(True, message="No TF/OF account to query.", queried_at=queried_at)

        self._order_sink = _CapitalOrderEventSink(self.login_id)
        if self._comtypes_client is not None:
            self._order_event_handler = self._comtypes_client.GetEvents(self._order, self._order_sink)

        positions: list[CapitalPositionRow] = []
        active_orders: list[CapitalActiveOrderRow] = []
        errors: list[str] = []

        for account in target_accounts:
            try:
                account_positions, account_errors = self._query_account_positions(account)
                positions.extend(account_positions)
                errors.extend(account_errors)
            except Exception as exc:
                errors.append(f"{account.account_type} {_snapshot_account_label(account)} position query failed: {exc}")

        reply_state = self.connect_reply_monitor(wait_complete=True)
        reply_segments: list[str] = []
        reply_completed = False
        reply_connected = False
        reply_disconnected_at = ""
        reply_events: list[dict[str, Any]] = []
        if self._reply_sink is not None:
            reply_segments, reply_completed, reply_connected, reply_disconnected_at, reply_events = self._reply_sink.snapshot()
        reply_ready = bool(reply_completed and reply_connected)
        reply_stale = bool(reply_disconnected_at and not reply_completed)
        reply_stats: dict[str, Any] = {
            "raw_count": len(reply_segments),
            "parsed_count": 0,
            "ignored_count": 0,
            "failed_count": 0,
            "state_count": 0,
            "active_count": 0,
            "deduped_count": 0,
        }
        active_order_source = "reply"

        if reply_ready or (reply_stale and reply_segments):
            active_orders, reply_stats = parse_capital_reply_active_orders(target_accounts, reply_segments)
            active_order_source = "reply_stale" if reply_stale else "reply"
        else:
            active_order_source = "tf_get_order_report_fallback"
            interval = max(0.0, float(order_report_interval_seconds or 0.0))
            for account in (item for item in target_accounts if item.account_type == "TF"):
                try:
                    raw_report = self._get_tf_order_report(account, interval)
                    order_rows, order_errors = parse_capital_active_order_report(account, raw_report)
                    active_orders.extend(order_rows)
                    errors.extend(order_errors)
                except Exception as exc:
                    errors.append(f"TF {_snapshot_account_label(account)} active order fallback failed: {exc}")

        position_raw_count = 0
        position_candidate_count = 0
        if self._order_sink is not None:
            for market_type, segments in (
                (MARKET_DOMESTIC_FUTURE, self._order_sink.open_interest_segments),
                (MARKET_OVERSEA_FUTURE, self._order_sink.oversea_open_interest_segments),
            ):
                for segment in segments:
                    for fields, raw in _capital_csv_rows(segment):
                        position_raw_count += 1
                        if _is_capital_end_marker(fields, raw) or _is_capital_empty_report(fields) or _is_capital_error_report(fields):
                            continue
                        if _capital_report_code(fields) == "@@":
                            continue
                        minimum_fields = 7 if market_type == MARKET_DOMESTIC_FUTURE else 12
                        if len(fields) >= minimum_fields:
                            position_candidate_count += 1
        position_stats = {
            "raw_count": position_raw_count,
            "parsed_count": len(positions),
            "ignored_count": max(0, position_raw_count - position_candidate_count),
            "deduped_count": max(0, position_candidate_count - len(positions)),
        }

        ok = not errors
        message = (
            f"Snapshot loaded: {len(positions)} position row(s), {len(active_orders)} active order row(s)."
            if ok
            else f"Snapshot loaded with {len(errors)} error(s)."
        )
        result = CapitalAccountSnapshotResult(
            ok,
            message=message,
            positions=positions,
            active_orders=active_orders,
            errors=errors,
            queried_at=queried_at,
            details={
                "account_count": len(target_accounts),
                "position_source": {"TF": "GetOpenInterestGW(format=1)", "OF": "GetOverseaFutureOpenInterestGW(format=1)"},
                "position_raw_count": position_raw_count,
                "position_parsed_count": len(positions),
                "position_stats": position_stats,
                "active_order_source": active_order_source,
                "reply_ready": reply_ready,
                "reply_connected": reply_connected,
                "reply_stale": reply_stale,
                "reply_connect_code": reply_state.get("code"),
                "reply_disconnected_at": reply_disconnected_at,
                "reply_event_count": len(reply_events),
                "reply_stats": reply_stats,
                "elapsed_ms": _elapsed_ms(started),
            },
        )
        write_capital_file_log(
            self.base_dir,
            "account_snapshot_result",
            level="INFO" if ok else "WARNING",
            ok=ok,
            message=message,
            account_count=len(target_accounts),
            position_count=len(positions),
            active_order_count=len(active_orders),
            position_source={"TF": "GetOpenInterestGW(format=1)", "OF": "GetOverseaFutureOpenInterestGW(format=1)"},
            position_stats=position_stats,
            active_order_source=active_order_source,
            reply_ready=reply_ready,
            reply_connected=reply_connected,
            reply_stale=reply_stale,
            reply_connect_code=reply_state.get("code"),
            reply_stats=reply_stats,
            errors=errors,
            elapsed_ms=_elapsed_ms(started),
        )
        return result

    def _get_tf_order_report(self, account: CapitalAccount, interval_seconds: float) -> Any:
        """Official GetOrderReport format 2 fallback; this API is domestic-only and 5-second throttled."""
        with self._order_report_lock:
            interval = max(0.0, float(interval_seconds or 0.0))
            if self._last_order_report_at is not None and interval > 0:
                wait_seconds = interval - (time.monotonic() - self._last_order_report_at)
                if wait_seconds > 0:
                    time.sleep(wait_seconds)
            try:
                raw = self._order.GetOrderReport(self.login_id, account.full_account, 2)
                write_capital_file_log(
                    self.base_dir,
                    "active_order_fallback_call",
                    account_type="TF",
                    account=account.full_account,
                    api_method="GetOrderReport",
                    format=2,
                    return_type=type(raw).__name__,
                )
                return raw
            finally:
                self._last_order_report_at = time.monotonic()

    def _query_account_positions(self, account: CapitalAccount) -> tuple[list[CapitalPositionRow], list[str]]:
        sink = self._order_sink
        if sink is None:
            return [], [f"{account.account_type} {_snapshot_account_label(account)} position query failed: event sink not ready."]

        if account.account_type == "TF":
            start_index = len(sink.open_interest_segments)
            start_status_index = len(sink.open_interest_statuses)
            code = int(self._order.GetOpenInterestGW(self.login_id, account.full_account, 1))
            message = _capital_com_message(self._center, code)
            write_capital_file_log(
                self.base_dir,
                "position_query_call",
                level="INFO" if code == 0 else "WARNING",
                account_type=account.account_type,
                account=account.full_account,
                api_method="GetOpenInterestGW",
                format=1,
                code=code,
                message=message,
            )
            if code != 0:
                return [], [f"{account.account_type} {_snapshot_account_label(account)} position query returned {code}: {message or code}"]
            self._wait_for_order_query(
                lambda: sink.open_interest_segments[start_index:],
                lambda: sink.open_interest_statuses[start_status_index:],
            )
            segments = sink.open_interest_segments[start_index:]
            statuses = sink.open_interest_statuses[start_status_index:]
            rows, errors = parse_capital_position_segments(account, segments, market_type=MARKET_DOMESTIC_FUTURE)
            errors.extend(_position_status_errors(account, statuses, "position query"))
            if not segments and not statuses:
                errors.append(f"{account.account_type} {_snapshot_account_label(account)} position query timed out.")
            return rows, errors

        start_index = len(sink.oversea_open_interest_segments)
        start_status_index = len(sink.oversea_open_interest_statuses)
        code = int(self._order.GetOverseaFutureOpenInterestGW(self.login_id, account.full_account, 1))
        message = _capital_com_message(self._center, code)
        write_capital_file_log(
            self.base_dir,
            "position_query_call",
            level="INFO" if code == 0 else "WARNING",
            account_type=account.account_type,
            account=account.full_account,
            api_method="GetOverseaFutureOpenInterestGW",
            format=1,
            code=code,
            message=message,
        )
        if code != 0:
            return [], [f"{account.account_type} {_snapshot_account_label(account)} position query returned {code}: {message or code}"]
        self._wait_for_order_query(
            lambda: sink.oversea_open_interest_segments[start_index:],
            lambda: sink.oversea_open_interest_statuses[start_status_index:],
        )
        segments = sink.oversea_open_interest_segments[start_index:]
        statuses = sink.oversea_open_interest_statuses[start_status_index:]
        rows, errors = parse_capital_position_segments(account, segments, market_type=MARKET_OVERSEA_FUTURE)
        errors.extend(_position_status_errors(account, statuses, "position query"))
        if not segments and not statuses:
            errors.append(f"{account.account_type} {_snapshot_account_label(account)} position query timed out.")
        return rows, errors

    def _wait_for_order_query(self, segments_getter: Any, statuses_getter: Any) -> None:
        deadline = time.monotonic() + max(0.05, self.timeout_seconds)
        quiet_deadline: float | None = None
        last_count = 0
        while time.monotonic() < deadline:
            _pump_com_events(self._comtypes_client, 0.05)
            segments = list(segments_getter())
            statuses = list(statuses_getter())
            count = len(segments) + len(statuses)
            if count != last_count:
                last_count = count
                quiet_deadline = time.monotonic() + 0.25
            if any(_is_capital_end_marker(fields, raw) or _is_capital_empty_report(fields) for segment in segments for fields, raw in _capital_csv_rows(segment)):
                return
            if any(_int_value(status.get("status"), -1) != 0 for status in statuses if isinstance(status, dict)):
                return
            if quiet_deadline is not None and time.monotonic() >= quiet_deadline:
                return

    def send_future_order(self, request: CapitalOrderRequest | dict[str, Any]) -> CapitalOrderResult:
        request = request if isinstance(request, CapitalOrderRequest) else CapitalOrderRequest.from_dict(request)
        errors = validate_capital_order_request(request)
        if not self.is_connected:
            errors.append("Capital session is not connected.")
        elif not self.cert_read_ok:
            cert_message = self.cert_result.message if self.cert_result is not None else "not read"
            errors.append(f"Capital certificate is not verified. Click Read Cert first. ({cert_message})")
        if errors:
            result = CapitalOrderResult(False, message="; ".join(errors), request=request)
            write_capital_file_log(self.base_dir, "order_validation_failed", level="ERROR", request=request.to_dict(), errors=errors)
            append_capital_order_flow_event(
                self.base_dir,
                source="order_api",
                stage="ORDER_API_VALIDATION_FAILED",
                request=request,
                status="error",
                message=result.message,
                details={"errors": errors},
            )
            if self.base_dir is not None:
                append_live_order(Path(self.base_dir), result)
            return result

        started = time.monotonic()
        try:
            if request.market_type == MARKET_DOMESTIC_FUTURE:
                result = self._send_domestic_future_order(request)
            else:
                connect_result: dict[str, Any] = {}
                if self._os_commodity_load_code != 0:
                    connect_result = self.connect_os_quote_monitor(
                        wait_ready=True,
                        ready_timeout_seconds=max(CAPITAL_QUOTE_READY_TIMEOUT_SECONDS, self.timeout_seconds),
                    )
                if self._os_commodity_load_code != 0 and not connect_result.get("ok"):
                    result = CapitalOrderResult(
                        False,
                        code=connect_result.get("code"),
                        message=(
                            "Oversea order stopped because SKOSQuoteLib was not ready and the Capital "
                            f"oversea commodity file could not be loaded: {connect_result.get('message', '')}"
                        ),
                        request=request,
                        details={"os_quote": connect_result, "commodity_load_code": self._os_commodity_load_code},
                    )
                else:
                    commodity_state = self._load_os_commodity(force=self._os_commodity_load_code != 0)
                    if not commodity_state.get("ok"):
                        result = CapitalOrderResult(
                            False,
                            code=commodity_state.get("code"),
                            message=(
                                "Oversea order stopped because SKOrderLib_LoadOSCommodity failed; "
                                "sending now could return Capital error 1035. "
                                f"{commodity_state.get('message', '')}"
                            ),
                            request=request,
                            details={"os_quote": connect_result, "commodity_load": commodity_state},
                        )
                    else:
                        result = self._send_oversea_future_order(request)
            write_capital_file_log(
                self.base_dir,
                "order_result",
                level="INFO" if result.ok else "ERROR",
                request=request.to_dict(),
                code=result.code,
                message=result.message,
                order_message=result.order_message,
                elapsed_ms=_elapsed_ms(started),
            )
            append_capital_order_flow_event(
                self.base_dir,
                source="order_api",
                stage="ORDER_API_RESULT",
                request=request,
                status="ok" if result.ok else "error",
                elapsed_ms=_elapsed_ms(started),
                return_code=result.code,
                message=f"{result.message} {result.order_message}".strip(),
                details=result.details,
            )
            if self.base_dir is not None:
                append_live_order(Path(self.base_dir), result)
            return result
        except Exception as exc:
            result = CapitalOrderResult(False, message=f"Capital order failed: {exc}", request=request, details={"error": str(exc)})
            write_capital_file_log(self.base_dir, "order_exception", level="ERROR", request=request.to_dict(), error=str(exc), elapsed_ms=_elapsed_ms(started))
            append_capital_order_flow_event(
                self.base_dir,
                source="order_api",
                stage="ORDER_API_EXCEPTION",
                request=request,
                status="error",
                elapsed_ms=_elapsed_ms(started),
                message=str(exc),
            )
            if self.base_dir is not None:
                append_live_order(Path(self.base_dir), result)
            return result

    def close(self) -> None:
        if self._quote is not None:
            self._leave_quote_monitor()
        if self._os_quote is not None:
            self._leave_os_quote_monitor()
        if self._reply is not None and self.login_id:
            for method_name in ("SKReplyLib_CloseByID", "SKReplyLib_SolaceCloseByID"):
                close_reply = getattr(self._reply, method_name, None)
                if not callable(close_reply):
                    continue
                try:
                    close_reply(self.login_id)
                except Exception:
                    pass
                break
        self._disconnect_event_handler(self._quote_event_handler)
        self._disconnect_event_handler(self._os_quote_event_handler)
        self._disconnect_event_handler(self._order_event_handler)
        self._disconnect_event_handler(self._reply_event_handler)
        self._quote_event_handler = None
        self._os_quote_event_handler = None
        self._order_event_handler = None
        self._reply_event_handler = None
        self._quote_sink = None
        self._os_quote_sink = None
        self._order_sink = None
        self._reply_sink = None
        self._quote = None
        self._os_quote = None
        self._order = None
        self._reply = None
        self._center = None
        self._sk = None
        if self._old_cwd is not None:
            try:
                os.chdir(self._old_cwd)
            except Exception:
                pass
            self._old_cwd = None
        if self._dll_dir_handle is not None:
            try:
                self._dll_dir_handle.close()
            except Exception:
                pass
            self._dll_dir_handle = None
        if self._coinited:
            if self._com_init_library == "pythoncom" and self._pythoncom is not None:
                co_uninitialize = getattr(self._pythoncom, "CoUninitialize", None)
            elif self._comtypes is not None:
                co_uninitialize = getattr(self._comtypes, "CoUninitialize", None)
            else:
                co_uninitialize = None
            if callable(co_uninitialize):
                try:
                    co_uninitialize()
                except Exception:
                    pass
        self._coinited = False
        self._com_init_library = ""
        self._pythoncom = None
        self._comtypes = None
        self._comtypes_client = None
        self.login_id = ""
        self.accounts = []
        self.cert_read_ok = False
        self.cert_result = None
        self._reply_connect_code = None
        self._reply_connect_requested = False
        self._last_order_report_at = None
        self._quote_connected = False
        self._quote_enter_code = None
        self._quote_enter_method = ""
        self._quote_enter_attempts = []
        self._quote_last_failure_at = None
        self._quote_last_failure_result = {}
        self._os_quote_initialized = False
        self._os_quote_initialize_code = None
        self._os_quote_connected = False
        self._os_quote_enter_code = None
        self._os_quote_last_failure_at = None
        self._os_quote_last_failure_result = {}
        self._os_commodity_load_code = None
        self._com_thread_id = None
        with self._quote_lock:
            self._quote_snapshots.clear()
            self._last_pumped_quote_snapshot_tokens.clear()
            self._quote_symbol_to_product.clear()
            self._resolved_quote_candidates.clear()
            self._domestic_h1_bars.clear()
            self._domestic_seen_tick_keys.clear()
            self._domestic_seen_tick_order.clear()

    def _open_com_objects(self, login_id: str) -> None:
        import comtypes
        import comtypes.client

        assets = _capital_api_assets(self.capital_api_root)
        dll_path = assets.get("dll_path")
        if dll_path is None:
            raise FileNotFoundError("SKCOM.dll not found for COM login.")
        dll_path = Path(dll_path)
        self._comtypes = comtypes
        self._comtypes_client = comtypes.client
        self._old_cwd = os.getcwd()
        pythoncom_mod, com_init_details = _initialize_capital_com_thread(comtypes)
        self._pythoncom = pythoncom_mod
        self._coinited = bool(com_init_details.get("initialized"))
        self._com_init_library = str(com_init_details.get("library") or "")
        if hasattr(os, "add_dll_directory"):
            self._dll_dir_handle = os.add_dll_directory(str(dll_path.parent))
        os.chdir(str(dll_path.parent))
        comtypes.client.GetModule(str(dll_path))
        import comtypes.gen.SKCOMLib as sk  # type: ignore

        self._sk = sk
        self._com_thread_id = threading.get_ident()
        self._center = comtypes.client.CreateObject(sk.SKCenterLib, interface=sk.ISKCenterLib)
        self._quote = comtypes.client.CreateObject(sk.SKQuoteLib, interface=sk.ISKQuoteLib)
        os_quote_class = getattr(sk, "SKOSQuoteLib", None)
        os_quote_interface = getattr(sk, "ISKOSQuoteLib", None)
        if os_quote_class is not None and os_quote_interface is not None:
            self._os_quote = comtypes.client.CreateObject(os_quote_class, interface=os_quote_interface)
        self._reply = comtypes.client.CreateObject(sk.SKReplyLib, interface=sk.ISKReplyLib)
        self._order = comtypes.client.CreateObject(sk.SKOrderLib, interface=sk.ISKOrderLib)
        self._quote_sink = _CapitalQuoteEventSink(
            self._sk,
            self._quote,
            self._quote_snapshots,
            self._quote_symbol_to_product,
            self._quote_lock,
            self._domestic_h1_bars,
            self._domestic_seen_tick_keys,
            self._domestic_seen_tick_order,
        )
        self._quote_event_handler = comtypes.client.GetEvents(self._quote, self._quote_sink)
        if self._os_quote is not None:
            self._os_quote_sink = _CapitalOSQuoteEventSink(
                self._sk,
                self._os_quote,
                self._quote_snapshots,
                self._quote_symbol_to_product,
                self._quote_lock,
                self._domestic_h1_bars,
                self._domestic_seen_tick_keys,
                self._domestic_seen_tick_order,
            )
            self._os_quote_event_handler = comtypes.client.GetEvents(self._os_quote, self._os_quote_sink)
        self._reply_sink = _CapitalReplyEventSink()
        self._reply_event_handler = comtypes.client.GetEvents(self._reply, self._reply_sink)
        self.login_id = str(login_id).strip()
        self.details = {
            "mode": "session",
            "dll_path": str(dll_path),
            "authority_flag": self.authority_flag,
            "quote_event_registered": True,
            "os_quote_event_registered": self._os_quote_event_handler is not None,
            "replylib_event_registered": True,
            "com_init": com_init_details,
            "pythoncom": capital_pythoncom_status(),
        }
        write_capital_file_log(
            self.base_dir,
            "session_com_init",
            level="INFO" if com_init_details.get("initialized") else "WARNING",
            login_id=login_id,
            com_thread_id=self._com_thread_id,
            **com_init_details,
        )
        write_capital_file_log(
            self.base_dir,
            "session_quotelib_registered",
            login_id=login_id,
            dll_path=str(dll_path),
            before_login=True,
            com_thread_id=self._com_thread_id,
            com_init=com_init_details,
        )
        if self._os_quote is not None:
            write_capital_file_log(
                self.base_dir,
                "session_os_quotelib_registered",
                login_id=login_id,
                dll_path=str(dll_path),
                before_login=True,
                com_thread_id=self._com_thread_id,
            )
        write_capital_file_log(self.base_dir, "session_replylib_registered", login_id=login_id, dll_path=str(dll_path))

    def _send_domestic_future_order(self, request: CapitalOrderRequest) -> CapitalOrderResult:
        proxy_code = int(self._order.SKOrderLib_InitialProxyByID(request.login_id))
        proxy_message = _capital_com_message(self._center, proxy_code)
        if proxy_code != 0:
            return CapitalOrderResult(
                False,
                code=proxy_code,
                message=f"SKOrderLib_InitialProxyByID failed: {proxy_message or proxy_code}",
                request=request,
                details={"initial_proxy_code": proxy_code, "initial_proxy_message": proxy_message},
            )
        order = self._sk.FUTUREPROXYORDER()
        order.bstrFullAccount = request.full_account
        order.bstrStockNo = request.capital_symbol
        order.bstrSettleYM = request.settle_ym
        order.nPriceFlag = _price_flag_domestic(request.price_type)
        order.nTradeType = _trade_type_domestic(request.trade_type)
        order.nBuySell = _buy_sell_code(request.side)
        order.nDayTrade = 1 if request.day_trade else 0
        order.bstrOrderType = str(_new_close_code(request.new_close))
        order.bstrPrice = request.price if request.price_type == PRICE_TYPE_LMT else ""
        order.nQty = int(request.qty)
        order.nReserved = 1 if request.reserved else 0
        raw = self._order.SendFutureProxyOrderCLR(request.login_id, order)
        message, code = _split_com_order_result(raw)
        return_message = _capital_com_message(self._center, code)
        return CapitalOrderResult(
            code == 0,
            code=code,
            message=return_message or str(code),
            order_message=message,
            request=request,
            details={"initial_proxy_code": proxy_code, "initial_proxy_message": proxy_message, "raw_result": str(raw)},
        )

    def _send_oversea_future_order(self, request: CapitalOrderRequest) -> CapitalOrderResult:
        order = self._sk.OVERSEAFUTUREORDER()
        order.bstrFullAccount = request.full_account
        order.bstrExchangeNo = request.exchange_no
        order.bstrStockNo = request.capital_symbol
        order.bstrYearMonth = request.settle_ym
        order.bstrYearMonth2 = ""
        order.bstrOrder = request.price if request.price_type == PRICE_TYPE_LMT else ""
        order.bstrOrderNumerator = ""
        order.bstrTrigger = ""
        order.bstrTriggerNumerator = ""
        order.sNewClose = _new_close_code(request.new_close)
        order.sTradeType = _trade_type_oversea(request.trade_type)
        order.sBuySell = _buy_sell_code(request.side)
        order.sDayTrade = 1 if request.day_trade else 0
        order.sSpecialTradeType = _price_flag_oversea(request.price_type)
        order.nQty = int(request.qty)
        raw = self._order.SendOverseaFutureOrder(request.login_id, False, order)
        message, code = _split_com_order_result(raw)
        return_message = _capital_com_message(self._center, code)
        return CapitalOrderResult(
            code == 0,
            code=code,
            message=return_message or str(code),
            order_message=message,
            request=request,
            details={"raw_result": str(raw)},
        )


def validate_capital_order_request(request: CapitalOrderRequest) -> list[str]:
    errors: list[str] = []
    request.market_type = str(request.market_type or "").strip().lower()
    request.price_type = str(request.price_type or "").strip().upper()
    request.trade_type = str(request.trade_type or "").strip().upper()
    request.side = str(request.side or "").strip().lower()
    request.new_close = str(request.new_close or "").strip().lower()
    request.account_type = str(request.account_type or "").strip().upper()
    if request.market_type not in {MARKET_DOMESTIC_FUTURE, MARKET_OVERSEA_FUTURE}:
        errors.append("Unsupported market type.")
    if not request.login_id:
        errors.append("Login ID is required.")
    if not request.full_account:
        errors.append("Account is required.")
    if not request.product:
        errors.append("Product is required.")
    if not request.capital_symbol:
        errors.append("Capital symbol is required.")
    if int(request.qty) <= 0:
        errors.append("Qty must be greater than 0.")
    if request.side not in {"buy", "sell"}:
        errors.append("Side must be buy or sell.")
    if request.price_type not in {PRICE_TYPE_MKT, PRICE_TYPE_LMT}:
        errors.append("Price type must be MKT or LMT.")
    if request.trade_type not in {"ROD", "IOC", "FOK"}:
        errors.append("Trade type must be ROD, IOC, or FOK.")
    if request.new_close not in {"new", "close", "auto"}:
        errors.append("New/Close must be new, close, or auto.")
    if request.price_type == PRICE_TYPE_LMT:
        if not str(request.price).strip():
            errors.append("Limit price is required for LMT orders.")
        elif _float_value(request.price, 0.0) <= 0:
            errors.append("Limit price must be greater than 0.")
    if request.market_type == MARKET_DOMESTIC_FUTURE:
        if request.account_type != "TF":
            errors.append("Domestic futures require a TF account.")
        if not request.settle_ym:
            errors.append("YearMonth is required for domestic futures.")
    if request.market_type == MARKET_OVERSEA_FUTURE:
        if request.account_type != "OF":
            errors.append("Oversea futures require an OF account.")
        if not request.exchange_no:
            errors.append("Exchange No is required for oversea futures.")
        if not request.settle_ym:
            errors.append("YearMonth is required for oversea futures.")
    return errors


def validate_virtual_order_request(request: CapitalOrderRequest) -> list[str]:
    errors: list[str] = []
    request.market_type = str(request.market_type or "").strip().lower()
    request.price_type = str(request.price_type or "").strip().upper()
    request.trade_type = str(request.trade_type or "").strip().upper()
    request.side = str(request.side or "").strip().lower()
    request.new_close = str(request.new_close or "").strip().lower()
    if request.market_type not in {MARKET_DOMESTIC_FUTURE, MARKET_OVERSEA_FUTURE}:
        errors.append("Unsupported market type.")
    if not request.product:
        errors.append("Product is required.")
    if not request.capital_symbol:
        errors.append("Capital symbol is required.")
    if int(request.qty) <= 0:
        errors.append("Qty must be greater than 0.")
    if request.side not in {"buy", "sell"}:
        errors.append("Side must be buy or sell.")
    if request.price_type not in {PRICE_TYPE_MKT, PRICE_TYPE_LMT}:
        errors.append("Price type must be MKT or LMT.")
    if request.trade_type not in {"ROD", "IOC", "FOK"}:
        errors.append("Trade type must be ROD, IOC, or FOK.")
    if request.new_close not in {"new", "close", "auto"}:
        errors.append("New/Close must be new, close, or auto.")
    if request.price_type == PRICE_TYPE_LMT:
        if not str(request.price).strip():
            errors.append("Limit price is required for LMT orders.")
        elif _float_value(request.price, 0.0) <= 0:
            errors.append("Limit price must be greater than 0.")
    if request.market_type == MARKET_DOMESTIC_FUTURE and not request.settle_ym:
        errors.append("YearMonth is required for domestic futures.")
    if request.market_type == MARKET_OVERSEA_FUTURE:
        if not request.exchange_no:
            errors.append("Exchange No is required for oversea futures.")
        if not request.settle_ym:
            errors.append("YearMonth is required for oversea futures.")
    return errors


def _buy_sell_code(side: str) -> int:
    return 0 if str(side).strip().lower() == "buy" else 1


def _new_close_code(new_close: str) -> int:
    value = str(new_close).strip().lower()
    if value == "new":
        return 0
    if value == "close":
        return 1
    return 2


def _trade_type_domestic(trade_type: str) -> int:
    return {"ROD": 0, "IOC": 1, "FOK": 2}.get(str(trade_type).strip().upper(), 0)


def _trade_type_oversea(trade_type: str) -> int:
    return {"ROD": 0, "FOK": 1, "IOC": 2}.get(str(trade_type).strip().upper(), 0)


def _price_flag_domestic(price_type: str) -> int:
    return 0 if str(price_type).strip().upper() == PRICE_TYPE_MKT else 1


def _price_flag_oversea(price_type: str) -> int:
    return 1 if str(price_type).strip().upper() == PRICE_TYPE_MKT else 0


def _split_com_order_result(raw: Any) -> tuple[str, int]:
    if isinstance(raw, tuple):
        if len(raw) >= 2:
            first, second = raw[0], raw[1]
            try:
                return str(first or ""), int(second)
            except Exception:
                try:
                    return str(second or ""), int(first)
                except Exception:
                    return str(raw), -1
        if len(raw) == 1:
            try:
                return "", int(raw[0])
            except Exception:
                return str(raw[0] or ""), -1
    try:
        return "", int(raw)
    except Exception:
        return str(raw or ""), -1


def _com_text_value(raw: Any) -> str:
    if isinstance(raw, tuple):
        for item in raw:
            text = _com_text_value(item)
            if text:
                return text
        return ""
    raw = _com_scalar_value(raw)
    if isinstance(raw, bytes):
        for encoding in ("utf-8-sig", "mbcs", "cp950"):
            try:
                return raw.decode(encoding).strip()
            except Exception:
                continue
        return raw.decode(errors="ignore").strip()
    return str(raw or "").strip()


def _capital_csv_rows(raw: Any) -> list[tuple[list[str], str]]:
    text = _com_text_value(raw).replace("\ufeff", "").strip()
    if not text:
        return []
    rows: list[tuple[list[str], str]] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        raw_line = line.strip()
        if not raw_line:
            continue
        try:
            fields = next(csv.reader([raw_line]))
        except Exception:
            fields = raw_line.split(",")
        rows.append(([str(field).strip() for field in fields], raw_line))
    return rows


def _capital_report_code(fields: list[str]) -> str:
    return str(fields[0] if fields else "").strip().upper()


def _is_capital_end_marker(fields: list[str], raw: str = "") -> bool:
    code = _capital_report_code(fields)
    return code.startswith("##") or str(raw or "").strip().startswith("##")


def _is_capital_empty_report(fields: list[str]) -> bool:
    code = _capital_report_code(fields)
    if code == "M003":
        return True
    return code == "001" and any("查無" in str(field) or "NO DATA" in str(field).upper() for field in fields[1:])


def _is_capital_error_report(fields: list[str]) -> bool:
    code = _capital_report_code(fields)
    if code == "M999":
        return True
    if code.startswith("M") and code not in {"M000", "M003"}:
        return True
    if code == "@@" and len(fields) > 1:
        return _int_value(fields[1], -1) != 0
    return False


def _capital_report_message(fields: list[str], raw: str = "") -> str:
    if len(fields) >= 3 and _capital_report_code(fields) == "@@":
        return f"{fields[1]} {fields[2]}".strip()
    if len(fields) >= 2:
        return " ".join(str(field).strip() for field in fields if str(field).strip())
    return str(raw or "").strip()


def _mask_snapshot_raw(raw: Any, account: CapitalAccount | None = None) -> str:
    text = _com_text_value(raw)
    if account is None:
        return text
    replacements = [
        str(account.full_account or "").strip(),
        str(account.account or "").strip(),
    ]
    for value in replacements:
        if len(value) >= 4:
            text = text.replace(value, mask_capital_identifier(value))
    return text


def _snapshot_account_label(account: CapitalAccount) -> str:
    return mask_capital_identifier(account.full_account)


def _account_market_type(account: CapitalAccount) -> str:
    return MARKET_DOMESTIC_FUTURE if account.account_type == "TF" else MARKET_OVERSEA_FUTURE


def _display_buy_sell(value: Any) -> str:
    text = str(value or "").strip()
    upper = text.upper()
    if upper in {"B", "BUY", "0"} or text in {"買", "買進"}:
        return "Buy"
    if upper in {"S", "SELL", "1"} or text in {"賣", "賣出"}:
        return "Sell"
    return text


def _split_product_yearmonth(value: Any) -> tuple[str, str]:
    text = str(value or "").strip()
    if not text:
        return "", ""
    parts = [part for part in re.split(r"\s+", text) if part]
    if len(parts) >= 2 and re.fullmatch(r"\d{6}", parts[1]):
        return parts[0], parts[1]
    match = re.fullmatch(r"(.+?)(20\d{4}|\d{6})", text)
    if match:
        return match.group(1).strip(), match.group(2)
    return text, ""


def _looks_like_product_field(value: Any) -> bool:
    text = str(value or "").strip()
    upper = text.upper()
    if not text or len(text) > 36:
        return False
    if upper in {"TF", "OF", "TS", "OS", "TM", "ROD", "IOC", "FOK", "MKT", "LMT", "BUY", "SELL", "B", "S"}:
        return False
    if re.fullmatch(r"\d{6}", text):
        return False
    return bool(re.search(r"[A-Za-z]", text))


def _first_matching_field(fields: list[str], predicate: Any, start: int = 0) -> str:
    for field in fields[max(0, start):]:
        if predicate(field):
            return str(field).strip()
    return ""


def _first_numeric_field(fields: list[str], start: int = 0, *, prefer_decimal: bool = False) -> str:
    fallback = ""
    for field in fields[max(0, start):]:
        text = str(field or "").strip()
        if not text or not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text):
            continue
        if prefer_decimal and "." in text:
            return text
        if not fallback:
            fallback = text
        if not prefer_decimal:
            return text
    return fallback


def _parse_domestic_position_fields(account: CapitalAccount, fields: list[str], raw: str) -> CapitalPositionRow | None:
    if _is_capital_end_marker(fields, raw) or _is_capital_empty_report(fields) or _is_capital_error_report(fields):
        return None
    if len(fields) < 7:
        return None
    product, settle_ym = _split_product_yearmonth(fields[2])
    return CapitalPositionRow(
        account_type=account.account_type,
        account=_snapshot_account_label(account),
        market_type=MARKET_DOMESTIC_FUTURE,
        market=fields[0],
        product=product,
        settle_ym=settle_ym,
        side=_display_buy_sell(fields[3]),
        qty=fields[4] if len(fields) > 4 else "",
        day_trade_qty=fields[5] if len(fields) > 5 else "",
        price=fields[6] if len(fields) > 6 else "",
        market_price="",
        pnl="",
        raw=_mask_snapshot_raw(raw, account),
    )


def _parse_oversea_position_fields(account: CapitalAccount, fields: list[str], raw: str) -> CapitalPositionRow | None:
    if _is_capital_end_marker(fields, raw) or _is_capital_empty_report(fields) or _is_capital_error_report(fields):
        return None
    if _capital_report_code(fields) == "@@":
        return None
    if len(fields) < 12:
        return None
    combined_product, combined_ym = _split_product_yearmonth(fields[3])
    product = str(fields[4] or combined_product).strip()
    settle_ym = str(fields[5] or combined_ym).strip()
    return CapitalPositionRow(
        account_type=account.account_type,
        account=_snapshot_account_label(account),
        market_type=MARKET_OVERSEA_FUTURE,
        market=fields[1],
        product=product,
        settle_ym=settle_ym,
        side=_display_buy_sell(fields[7]),
        qty=fields[8],
        day_trade_qty=fields[18] if len(fields) > 18 else "",
        price=fields[9] if len(fields) > 9 else "",
        market_price=fields[10] if len(fields) > 10 else "",
        pnl=fields[11] if len(fields) > 11 else "",
        status="",
        raw=_mask_snapshot_raw(raw, account),
    )


def parse_capital_position_segments(
    account: CapitalAccount,
    segments: list[str],
    *,
    market_type: str,
) -> tuple[list[CapitalPositionRow], list[str]]:
    rows: list[CapitalPositionRow] = []
    errors: list[str] = []
    parser = _parse_domestic_position_fields if market_type == MARKET_DOMESTIC_FUTURE else _parse_oversea_position_fields
    for segment in segments:
        for fields, raw in _capital_csv_rows(segment):
            if _is_capital_end_marker(fields, raw) or _is_capital_empty_report(fields):
                continue
            if _is_capital_error_report(fields):
                errors.append(f"{account.account_type} {_snapshot_account_label(account)} position query: {_capital_report_message(fields, raw)}")
                continue
            row = parser(account, fields, raw)
            if row is not None:
                rows.append(row)
    return _dedupe_position_rows(rows), errors


def _dedupe_position_rows(rows: list[CapitalPositionRow]) -> list[CapitalPositionRow]:
    values: dict[tuple[str, str, str, str, str, str], CapitalPositionRow] = {}
    for row in rows:
        key = (
            row.account_type.upper(),
            row.account,
            row.market.upper(),
            row.product.upper(),
            row.settle_ym,
            row.side.upper(),
        )
        existing = values.get(key)
        if existing is None:
            values[key] = row
            continue
        for field_name in ("market", "qty", "day_trade_qty", "price", "market_price", "pnl", "status", "raw"):
            if not getattr(existing, field_name, "") and getattr(row, field_name, ""):
                setattr(existing, field_name, getattr(row, field_name))
    return list(values.values())


def parse_capital_position_json_segments(account: CapitalAccount, segments: list[str]) -> tuple[list[CapitalPositionRow], list[str]]:
    rows: list[CapitalPositionRow] = []
    errors: list[str] = []

    def first_json_text(value: dict[str, Any], *keys: str) -> str:
        for key in keys:
            if key not in value:
                continue
            raw_value = value.get(key)
            if raw_value is None:
                continue
            text = str(raw_value).strip()
            if text:
                return text
        return ""

    def walk(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                walk(item)
            return
        if not isinstance(value, dict):
            return
        nested = value.get("data", value.get("Data", value.get("rows", value.get("Rows"))))
        if nested is not None and nested is not value:
            walk(nested)
            return
        raw = json.dumps(value, ensure_ascii=False, default=str)
        market = str(value.get("market", value.get("Market", value.get("市場別", "TM")))).strip()
        product_raw = str(
            value.get("product", value.get("symbol", value.get("StockNo", value.get("商品", ""))))
        ).strip()
        product, settle_ym = _split_product_yearmonth(product_raw)
        qty = str(value.get("qty", value.get("Qty", value.get("未平倉部位", value.get("position", ""))))).strip()
        if not product and not qty:
            return
        rows.append(
            CapitalPositionRow(
                account_type=account.account_type,
                account=_snapshot_account_label(account),
                market_type=MARKET_DOMESTIC_FUTURE,
                market=market,
                product=product,
                settle_ym=settle_ym,
                side=_display_buy_sell(value.get("side", value.get("BuySell", value.get("買賣別", "")))),
                qty=qty,
                day_trade_qty=str(value.get("day_trade_qty", value.get("當沖未平倉部位", ""))).strip(),
                price=str(value.get("price", value.get("平均成本", value.get("avg_price", "")))).strip(),
                market_price=first_json_text(
                    value,
                    "market_price",
                    "MarketPrice",
                    "last_price",
                    "LastPrice",
                    "reference_price",
                    "ReferencePrice",
                    "current_price",
                    "CurrentPrice",
                ),
                pnl=first_json_text(
                    value,
                    "pnl",
                    "PnL",
                    "unrealized_pnl",
                    "UnrealizedPnL",
                    "profit_loss",
                    "ProfitLoss",
                    "floating_pnl",
                    "FloatingPnL",
                ),
                raw=_mask_snapshot_raw(raw, account),
            )
        )

    for segment in segments:
        try:
            payload = json.loads(segment)
        except Exception as exc:
            errors.append(f"{account.account_type} {_snapshot_account_label(account)} position JSON parse failed: {exc}")
            continue
        walk(payload)
    return rows, errors


def _position_status_errors(account: CapitalAccount, statuses: list[dict[str, Any]], action: str) -> list[str]:
    errors: list[str] = []
    for status in statuses:
        code = _int_value(status.get("status"), -1) if isinstance(status, dict) else -1
        message = str(status.get("message", "") if isinstance(status, dict) else "").strip()
        upper_message = message.upper()
        if code == 1 and ("查無" in message or "NO DATA" in upper_message):
            continue
        if code != 0:
            errors.append(f"{account.account_type} {_snapshot_account_label(account)} {action} status {code}: {message or code}")
    return errors


def _parse_active_order_fields(account: CapitalAccount, fields: list[str], raw: str) -> CapitalActiveOrderRow | None:
    if _is_capital_empty_report(fields) or _is_capital_end_marker(fields, raw) or _is_capital_error_report(fields):
        return None
    account_tokens = {
        str(account.full_account or "").strip(),
        str(account.account or "").strip(),
        str(account.branch or "").strip(),
    }
    account_tokens = {token for token in account_tokens if token}
    product_field = _first_matching_field(
        fields,
        lambda field: str(field or "").strip() not in account_tokens and _looks_like_product_field(field),
    )
    product, settle_ym = _split_product_yearmonth(product_field)
    product_index = fields.index(product_field) if product_field in fields else 0
    side = _first_matching_field(fields, lambda field: bool(_display_buy_sell(field)) and _display_buy_sell(field) != str(field).strip(), product_index)
    qty = _first_numeric_field(fields, product_index + 1)
    price = _first_numeric_field(fields, product_index + 1, prefer_decimal=True)
    seq_no = _first_matching_field(
        fields,
        lambda field: str(field or "").strip() not in account_tokens and bool(re.fullmatch(r"\d{10,20}", str(field).strip())),
    )
    order_no = _first_matching_field(
        fields,
        lambda field: (
            str(field or "").strip() not in account_tokens
            and str(field or "").strip() != product_field
            and bool(re.fullmatch(r"[A-Za-z0-9-]{4,16}", str(field).strip()))
            and field != seq_no
        ),
    )
    status = _first_matching_field(
        fields,
        lambda field: any(token in str(field) for token in ("有效", "可消", "預約", "成功", "失敗", "部分", "成交", "取消")),
    )
    if not status and fields:
        status = fields[-1]
    return CapitalActiveOrderRow(
        account_type=account.account_type,
        account=_snapshot_account_label(account),
        market_type=_account_market_type(account),
        market=fields[0] if fields else account.account_type,
        product=product,
        settle_ym=settle_ym,
        side=_display_buy_sell(side),
        qty=qty,
        price=price,
        status=status,
        order_no=order_no,
        seq_no=seq_no,
        raw=_mask_snapshot_raw(raw, account),
    )


def parse_capital_active_order_report(account: CapitalAccount, raw_report: Any) -> tuple[list[CapitalActiveOrderRow], list[str]]:
    rows: list[CapitalActiveOrderRow] = []
    errors: list[str] = []
    for fields, raw in _capital_csv_rows(raw_report):
        if _is_capital_empty_report(fields) or _is_capital_end_marker(fields, raw):
            continue
        if _is_capital_error_report(fields):
            errors.append(f"{account.account_type} {_snapshot_account_label(account)} active order query: {_capital_report_message(fields, raw)}")
            continue
        row = _parse_active_order_fields(account, fields, raw)
        if row is not None:
            rows.append(row)
    return rows, errors


def _reply_field(fields: list[str], index: int) -> str:
    return str(fields[index] if 0 <= index < len(fields) else "").strip()


def _reply_qty_value(value: Any) -> float:
    text = str(value or "").strip().replace(",", "")
    if not text:
        return 0.0
    try:
        return max(0.0, float(text))
    except (TypeError, ValueError):
        return 0.0


def _reply_qty_text(value: float) -> str:
    numeric = max(0.0, float(value or 0.0))
    if numeric.is_integer():
        return str(int(numeric))
    return (f"{numeric:.8f}").rstrip("0").rstrip(".")


def _reply_account_for_fields(accounts: list[CapitalAccount], fields: list[str]) -> CapitalAccount | None:
    market_type = _reply_field(fields, 1).upper()
    expected_type = "TF" if market_type == "TF" else "OF" if market_type == "OF" else ""
    if not expected_type:
        return None
    broker = _reply_field(fields, 4)
    cust_no = _reply_field(fields, 5)
    candidates = [account for account in accounts if account.account_type == expected_type]
    combined = f"{broker}{cust_no}".upper()
    for account in candidates:
        identifiers = {
            str(account.full_account or "").strip().upper(),
            f"{account.branch}{account.account}".strip().upper(),
        }
        if combined and combined in identifiers:
            return account
    for account in candidates:
        if cust_no and cust_no.upper() in {
            str(account.account or "").strip().upper(),
            str(account.full_account or "").strip().upper(),
        }:
            return account
    return candidates[0] if len(candidates) == 1 and not combined else None


def parse_capital_reply_active_orders(
    accounts: list[CapitalAccount],
    segments: list[str],
) -> tuple[list[CapitalActiveOrderRow], dict[str, Any]]:
    """Rebuild live TF/OF orders from the documented ReplyLib OnNewData stream."""
    states: dict[str, dict[str, Any]] = {}
    aliases: dict[str, str] = {}
    raw_count = 0
    parsed_count = 0
    ignored_count = 0
    failed_count = 0

    for segment in segments:
        for fields, raw in _capital_csv_rows(segment):
            raw_count += 1
            if len(fields) < 4:
                ignored_count += 1
                continue
            market_type = _reply_field(fields, 1).upper()
            event_type = _reply_field(fields, 2).upper()
            order_error = _reply_field(fields, 3).upper()
            if market_type not in {"TF", "OF"} or event_type not in {"N", "C", "U", "P", "D", "B", "S"}:
                ignored_count += 1
                continue
            account = _reply_account_for_fields(accounts, fields)
            if account is None:
                ignored_count += 1
                continue

            seq_no = _reply_field(fields, 47)
            key_no = _reply_field(fields, 0)
            order_no = _reply_field(fields, 10)
            identity_product = _reply_field(fields, 32) or _reply_field(fields, 8)
            identity_yearmonth = _reply_field(fields, 33)
            identity_side = _reply_field(fields, 6).upper()
            strong_alias_keys = [
                f"seq:{seq_no}" if seq_no else "",
                f"key:{key_no}" if key_no else "",
                f"order:{account.full_account}:{order_no}" if order_no else "",
            ]
            strong_alias_keys = [key for key in strong_alias_keys if key]
            fallback_alias = (
                f"contract:{account.full_account}:{market_type}:{identity_product}:{identity_yearmonth}:{identity_side}"
                if identity_product
                else ""
            )
            lookup_aliases = strong_alias_keys or ([fallback_alias] if fallback_alias else [])
            alias_keys = strong_alias_keys + ([fallback_alias] if fallback_alias else [])
            state_key = next((aliases[key] for key in lookup_aliases if key in aliases), "")
            if not state_key:
                state_key = alias_keys[0] if alias_keys else f"event:{raw_count}"

            state = states.get(state_key)
            if state is None:
                product = _reply_field(fields, 32) or _reply_field(fields, 8)
                settle_ym = _reply_field(fields, 33)
                if not settle_ym:
                    product, settle_ym = _split_product_yearmonth(product)
                qty = _reply_qty_value(_reply_field(fields, 20))
                before_qty = _reply_qty_value(_reply_field(fields, 21))
                after_qty = _reply_qty_value(_reply_field(fields, 22))
                initial_qty = max(qty, before_qty, after_qty)
                state = {
                    "account": account,
                    "market_type": market_type,
                    "market": _reply_field(fields, 7) or market_type,
                    "product": product,
                    "settle_ym": settle_ym,
                    "side": _display_buy_sell(_reply_field(fields, 6)),
                    "qty": initial_qty,
                    "filled": 0.0,
                    "remaining": after_qty if _reply_field(fields, 22) else initial_qty,
                    "price": _reply_field(fields, 11),
                    "order_no": order_no,
                    "seq_no": seq_no,
                    "active": True,
                    "raw": raw,
                }
                states[state_key] = state

            for alias in alias_keys:
                aliases[alias] = state_key

            parsed_count += 1
            if order_error in {"Y", "T"}:
                failed_count += 1
                if event_type in {"N", "S"}:
                    state["active"] = False
                state["raw"] = raw
                continue

            product = _reply_field(fields, 32) or _reply_field(fields, 8)
            settle_ym = _reply_field(fields, 33)
            if product:
                if not settle_ym:
                    product, inferred_ym = _split_product_yearmonth(product)
                    settle_ym = inferred_ym or str(state.get("settle_ym", ""))
                state["product"] = product
            if settle_ym:
                state["settle_ym"] = settle_ym
            if _reply_field(fields, 6):
                state["side"] = _display_buy_sell(_reply_field(fields, 6))
            if _reply_field(fields, 7):
                state["market"] = _reply_field(fields, 7)
            if order_no:
                state["order_no"] = order_no
            if seq_no:
                state["seq_no"] = seq_no

            qty = _reply_qty_value(_reply_field(fields, 20))
            before_qty = _reply_qty_value(_reply_field(fields, 21))
            after_qty = _reply_qty_value(_reply_field(fields, 22))
            has_after_qty = bool(_reply_field(fields, 22))
            price = _reply_field(fields, 11)

            if event_type == "N":
                state["qty"] = max(qty, before_qty, after_qty)
                state["remaining"] = after_qty if has_after_qty else state["qty"]
                state["filled"] = 0.0
                state["active"] = state["remaining"] > 0
                if price:
                    state["price"] = price
            elif event_type == "D":
                state["filled"] = float(state.get("filled", 0.0)) + qty
                state["remaining"] = after_qty if has_after_qty else max(0.0, float(state.get("remaining", 0.0)) - qty)
                state["qty"] = max(float(state.get("qty", 0.0)), float(state["filled"]) + float(state["remaining"]))
                state["active"] = state["remaining"] > 0
            elif event_type in {"U", "B"}:
                state["remaining"] = after_qty if has_after_qty else max(0.0, float(state.get("remaining", 0.0)) - qty)
                state["qty"] = float(state.get("filled", 0.0)) + float(state["remaining"])
                state["active"] = state["remaining"] > 0
                if event_type == "B" and price:
                    state["price"] = price
            elif event_type == "P":
                if price:
                    state["price"] = price
            elif event_type in {"C", "S"}:
                state["remaining"] = 0.0
                state["active"] = False
            state["raw"] = raw

    rows: list[CapitalActiveOrderRow] = []
    for state in states.values():
        remaining = float(state.get("remaining", 0.0))
        if not state.get("active") or remaining <= 0:
            continue
        account = state["account"]
        rows.append(
            CapitalActiveOrderRow(
                account_type=account.account_type,
                account=_snapshot_account_label(account),
                market_type=_account_market_type(account),
                market=str(state.get("market", "")),
                product=str(state.get("product", "")),
                settle_ym=str(state.get("settle_ym", "")),
                side=str(state.get("side", "")),
                qty=_reply_qty_text(float(state.get("qty", 0.0))),
                filled_qty=_reply_qty_text(float(state.get("filled", 0.0))),
                remaining_qty=_reply_qty_text(remaining),
                price=str(state.get("price", "")),
                status="有效",
                order_no=str(state.get("order_no", "")),
                seq_no=str(state.get("seq_no", "")),
                raw=_mask_snapshot_raw(state.get("raw", ""), account),
            )
        )
    rows.sort(key=lambda row: (row.account_type, row.account, row.product, row.settle_ym, row.seq_no, row.order_no))
    return rows, {
        "raw_count": raw_count,
        "parsed_count": parsed_count,
        "ignored_count": ignored_count,
        "failed_count": failed_count,
        "state_count": len(states),
        "active_count": len(rows),
        "deduped_count": max(0, parsed_count - len(states)),
    }


def login_capital_accounts(
    capital_api_root: str | Path,
    login_id: str,
    password: str,
    authority_flag: int = CAPITAL_AUTHORITY_FORMAL,
    timeout_seconds: float = CAPITAL_ACCOUNT_TIMEOUT_SECONDS,
    base_dir: Path | None = None,
    is_ap_aph: bool = False,
    cust_cert_id: str = "",
) -> CapitalLoginResult:
    started = time.monotonic()
    login_id = str(login_id).strip()
    password = str(password)
    write_capital_file_log(
        base_dir,
        "login_start",
        login_id=login_id,
        authority_flag=authority_flag,
        is_ap_aph=is_ap_aph,
        cust_cert_id=cust_cert_id,
        capital_api_root=str(Path(str(capital_api_root)).expanduser()),
    )
    if not login_id:
        write_capital_file_log(base_dir, "login_validation_failed", level="ERROR", reason="missing_login_id")
        return CapitalLoginResult(False, message="Login ID is required.")
    if not password:
        write_capital_file_log(base_dir, "login_validation_failed", level="ERROR", login_id=login_id, reason="missing_password")
        return CapitalLoginResult(False, message="Password is required.")
    cust_cert_id = str(cust_cert_id or "").strip()
    if is_ap_aph and not cust_cert_id:
        write_capital_file_log(base_dir, "login_validation_failed", level="ERROR", login_id=login_id, reason="missing_cust_cert_id")
        return CapitalLoginResult(False, message="CustCertID is required for AP/APH login.")

    readiness = check_capital_api_readiness(capital_api_root)
    write_capital_file_log(
        base_dir,
        "login_readiness",
        login_id=login_id,
        ok=readiness.ok,
        messages=readiness.messages,
        details=readiness.details,
    )
    if not readiness.ok:
        write_capital_file_log(
            base_dir,
            "login_failed",
            level="ERROR",
            login_id=login_id,
            reason="readiness_not_ok",
            elapsed_ms=_elapsed_ms(started),
        )
        return CapitalLoginResult(
            False,
            message="Capital API is not ready: " + "; ".join(readiness.messages),
            details={"readiness": readiness.details},
        )

    com_result: CapitalLoginResult | None = None
    try:
        com_result = _login_capital_accounts_via_com(
            capital_api_root,
            login_id,
            password,
            authority_flag=authority_flag,
            timeout_seconds=timeout_seconds,
            base_dir=base_dir,
            is_ap_aph=is_ap_aph,
            cust_cert_id=cust_cert_id,
        )
        com_result.details.setdefault("com_available", readiness.details.get("com_available"))
        com_result.details.setdefault("wrapper_available", readiness.details.get("wrapper_available"))
        write_capital_file_log(
            base_dir,
            "login_com_result",
            level="INFO" if com_result.ok else "WARNING",
            login_id=login_id,
            ok=com_result.ok,
            code=com_result.code,
            message=com_result.message,
            account_count=len(com_result.accounts),
            details=com_result.details,
            elapsed_ms=_elapsed_ms(started),
        )
        if com_result.ok or com_result.code not in {0, None}:
            return com_result
    except Exception as exc:
        com_result = CapitalLoginResult(
            False,
            message=_capital_com_exception_message(exc),
            details={
                "mode": "com",
                **_capital_com_exception_details(exc),
                "com_available": readiness.details.get("com_available"),
                "wrapper_available": readiness.details.get("wrapper_available"),
            },
        )
        write_capital_file_log(
            base_dir,
            "login_com_exception",
            level="WARNING",
            login_id=login_id,
            error=str(exc),
            elapsed_ms=_elapsed_ms(started),
        )

    if not readiness.details.get("wrapper_available"):
        write_capital_file_log(
            base_dir,
            "login_failed",
            level="ERROR",
            login_id=login_id,
            reason="wrapper_unavailable",
            com_error=com_result.message if com_result else "",
            elapsed_ms=_elapsed_ms(started),
        )
        if com_result is not None:
            return com_result

    try:
        wrapper_result = _login_capital_accounts_via_wrapper(
            capital_api_root,
            login_id,
            password,
            authority_flag=authority_flag,
            is_ap_aph=is_ap_aph,
            cust_cert_id=cust_cert_id,
        )
        wrapper_result.details["com_fallback_reason"] = com_result.message if com_result else ""
        wrapper_result.details.setdefault("com_available", readiness.details.get("com_available"))
        wrapper_result.details.setdefault("wrapper_available", readiness.details.get("wrapper_available"))
        if com_result and com_result.raw_account_data and not wrapper_result.raw_account_data:
            wrapper_result.raw_account_data = com_result.raw_account_data
        write_capital_file_log(
            base_dir,
            "login_wrapper_result",
            level="INFO" if wrapper_result.ok else "ERROR",
            login_id=login_id,
            ok=wrapper_result.ok,
            code=wrapper_result.code,
            message=wrapper_result.message,
            account_count=len(wrapper_result.accounts),
            accounts=_masked_accounts(wrapper_result.accounts),
            details=wrapper_result.details,
            elapsed_ms=_elapsed_ms(started),
        )
        return wrapper_result
    except Exception as exc:
        write_capital_file_log(
            base_dir,
            "login_failed",
            level="ERROR",
            login_id=login_id,
            com_error=com_result.message if com_result else "",
            wrapper_error=str(exc),
            elapsed_ms=_elapsed_ms(started),
        )
        return CapitalLoginResult(
            False,
            message=f"Capital login failed. {com_result.message if com_result else ''} Wrapper fallback failed: {exc}",
            details={
                "mode": "failed",
                "com_error": com_result.message if com_result else "",
                "wrapper_error": str(exc),
            },
        )


def _login_capital_accounts_via_com(
    capital_api_root: str | Path,
    login_id: str,
    password: str,
    authority_flag: int,
    timeout_seconds: float,
    base_dir: Path | None,
    is_ap_aph: bool,
    cust_cert_id: str,
) -> CapitalLoginResult:
    import comtypes
    import comtypes.client

    assets = _capital_api_assets(capital_api_root)
    dll_path = assets.get("dll_path")
    if dll_path is None:
        raise FileNotFoundError("SKCOM.dll not found for COM login.")
    dll_path = Path(dll_path)
    details: dict[str, Any] = {
        "mode": "com",
        "dll_path": str(dll_path),
        "authority_flag": int(authority_flag),
        "is_ap_aph": bool(is_ap_aph),
        "cust_cert_id": cust_cert_id,
    }
    dll_dir_handle = None
    old_cwd = os.getcwd()
    coinited = False
    center = None
    reply = None
    order = None
    reply_event_handler = None
    event_handler = None
    try:
        if hasattr(comtypes, "CoInitialize"):
            comtypes.CoInitialize()
            coinited = True
        if hasattr(os, "add_dll_directory"):
            dll_dir_handle = os.add_dll_directory(str(dll_path.parent))
        os.chdir(str(dll_path.parent))
        comtypes.client.GetModule(str(dll_path))
        import comtypes.gen.SKCOMLib as sk  # type: ignore

        center = comtypes.client.CreateObject(sk.SKCenterLib, interface=sk.ISKCenterLib)
        reply = comtypes.client.CreateObject(sk.SKReplyLib, interface=sk.ISKReplyLib)
        order = comtypes.client.CreateObject(sk.SKOrderLib, interface=sk.ISKOrderLib)
        reply_sink = _CapitalReplyEventSink()
        sink = _CapitalOrderEventSink(login_id)
        reply_event_handler = comtypes.client.GetEvents(reply, reply_sink)
        event_handler = comtypes.client.GetEvents(order, sink)
        details["replylib_event_registered"] = True
        write_capital_file_log(
            base_dir,
            "login_com_replylib_registered",
            login_id=login_id,
            dll_path=str(dll_path),
        )

        if base_dir is not None:
            log_dir = Path(base_dir) / CAPITAL_DATA_DIR_NAME / "SKCOMLog"
            log_dir.mkdir(parents=True, exist_ok=True)
            try:
                details["set_log_path_code"] = int(center.SKCenterLib_SetLogPath(str(log_dir)))
            except Exception as exc:
                details["set_log_path_error"] = str(exc)

        set_authority_code = center.SKCenterLib_SetAuthority(int(authority_flag))
        details["set_authority_code"] = int(set_authority_code)
        if is_ap_aph:
            generate_key_code = int(center.SKCenterLib_GenerateKeyCert(login_id, cust_cert_id))
            generate_key_message = _capital_com_message(center, generate_key_code)
            details["generate_key_cert_code"] = generate_key_code
            details["generate_key_cert_message"] = generate_key_message
            write_capital_file_log(
                base_dir,
                "login_com_generate_key_cert",
                level="INFO" if generate_key_code == 0 else "ERROR",
                login_id=login_id,
                is_ap_aph=is_ap_aph,
                cust_cert_id=cust_cert_id,
                code=generate_key_code,
                message=generate_key_message,
            )
            if generate_key_code != 0:
                return CapitalLoginResult(
                    False,
                    code=generate_key_code,
                    message=f"SKCenterLib_GenerateKeyCert failed: {generate_key_message or generate_key_code}",
                    details=details,
                )
        login_method = "SKCenterLib_Login"
        quote_login = getattr(center, "SKCenterLib_LoginSetQuote", None)
        if callable(quote_login):
            try:
                quote_login_code = int(quote_login(login_id, password, "Y"))
                details["login_set_quote_code"] = quote_login_code
                details["login_set_quote_message"] = _capital_com_message(center, quote_login_code)
                if quote_login_code == 0:
                    login_code = quote_login_code
                    login_method = "SKCenterLib_LoginSetQuote"
                else:
                    details["login_set_quote_fallback"] = True
                    login_code = int(center.SKCenterLib_Login(login_id, password))
            except Exception as exc:
                details["login_set_quote_error"] = str(exc)
                details["login_set_quote_fallback"] = True
                login_code = int(center.SKCenterLib_Login(login_id, password))
        else:
            details["login_set_quote_available"] = False
            login_code = center.SKCenterLib_Login(login_id, password)
            login_code = int(login_code)
        details["login_code"] = login_code
        details["login_method"] = login_method
        login_message = _capital_com_message(center, login_code)
        details["reply_message_count"] = len(reply_sink.messages)
        if reply_sink.messages:
            details["reply_messages"] = reply_sink.messages[-5:]
        if login_code != 0:
            return CapitalLoginResult(
                False,
                code=login_code,
                message=f"{login_method} failed: {login_message or login_code}",
                details=details,
            )

        init_code = int(order.SKOrderLib_Initialize())
        details["initialize_code"] = init_code
        details["initialize_message"] = _capital_com_message(center, init_code)
        account_code = int(order.GetUserAccount())
        details["get_user_account_code"] = account_code
        details["get_user_account_message"] = _capital_com_message(center, account_code)
        if account_code != 0:
            return CapitalLoginResult(
                False,
                code=account_code,
                message=f"GetUserAccount failed: {details['get_user_account_message'] or account_code}",
                details=details,
            )

        deadline = time.monotonic() + max(0.5, float(timeout_seconds))
        quiet_deadline: float | None = None
        last_segment_count = 0
        while time.monotonic() < deadline:
            _pump_com_events(comtypes.client, 0.05)
            if len(sink.raw_segments) != last_segment_count:
                last_segment_count = len(sink.raw_segments)
                quiet_deadline = time.monotonic() + 0.5
            if quiet_deadline is not None and time.monotonic() >= quiet_deadline:
                break

        raw_account_data = "#".join(sink.raw_segments)
        accounts = sink.accounts or parse_capital_account_payload(login_id, raw_account_data)
        details["account_event_count"] = len(sink.raw_segments)
        details["raw_account_data_length"] = len(raw_account_data)
        details["reply_message_count"] = len(reply_sink.messages)
        if reply_sink.messages:
            details["reply_messages"] = reply_sink.messages[-5:]
        if accounts:
            return CapitalLoginResult(
                True,
                code=login_code,
                message=f"Capital login OK; {len(accounts)} account(s) loaded.",
                accounts=accounts,
                raw_account_data=raw_account_data,
                details=details,
            )
        return CapitalLoginResult(
            False,
            code=login_code,
            message=f"Capital login OK but no account event within {timeout_seconds:g} seconds.",
            raw_account_data=raw_account_data,
            details=details,
        )
    finally:
        event_handler = None
        reply_event_handler = None
        order = None
        reply = None
        center = None
        os.chdir(old_cwd)
        if dll_dir_handle is not None:
            dll_dir_handle.close()
        if coinited and hasattr(comtypes, "CoUninitialize"):
            comtypes.CoUninitialize()


def _login_capital_accounts_via_wrapper(
    capital_api_root: str | Path,
    login_id: str,
    password: str,
    authority_flag: int,
    is_ap_aph: bool = False,
    cust_cert_id: str = "",
) -> CapitalLoginResult:
    module = _load_capital_wrapper_module(capital_api_root)
    sk = getattr(module, "SK")
    reply_messages: list[dict[str, str]] = []

    def on_reply_message(reply_login_id: str, message: str) -> None:
        reply_messages.append(
            {
                "login_id": mask_capital_identifier(reply_login_id),
                "message": str(message or "").strip(),
            }
        )

    sk.OnReplyMessage(on_reply_message)
    if is_ap_aph:
        login_result = sk.Login(login_id, password, int(authority_flag), cust_cert_id)
    else:
        login_result = sk.Login(login_id, password, int(authority_flag))
    code = int(getattr(login_result, "Code", -1))
    raw_account_data = str(getattr(login_result, "RawAccountData", "") or "")
    accounts = parse_capital_account_payload(login_id, raw_account_data)
    if not accounts:
        accounts = _accounts_from_wrapper_login_result(login_result, login_id)
    message = _capital_wrapper_message(sk, code)
    ok = code == 0 and bool(accounts)
    if ok:
        result_message = f"Capital login OK via wrapper; {len(accounts)} account(s) loaded."
    elif code == 0:
        result_message = "Capital login OK via wrapper but no accounts returned."
    else:
        result_message = f"Wrapper login failed: {message or code}"
    return CapitalLoginResult(
        ok,
        code=code,
        message=result_message,
        accounts=accounts,
        raw_account_data=raw_account_data,
        details={
            "mode": "wrapper",
            "authority_flag": int(authority_flag),
            "is_ap_aph": bool(is_ap_aph),
            "cust_cert_id": cust_cert_id,
            "generate_key_cert_code": None,
            "generate_key_cert_message": "Wrapper fallback passes CustCertID into Login; COM path performs SKCenterLib_GenerateKeyCert.",
            "replylib_event_registered": True,
            "reply_message_count": len(reply_messages),
            "reply_messages": reply_messages[-5:],
            "return_message": message,
            "raw_account_data_length": len(raw_account_data),
        },
    )


def _load_capital_wrapper_module(capital_api_root: str | Path) -> Any:
    assets = _capital_api_assets(capital_api_root)
    wrapper_path = Path(assets["wrapper_path"] or "")
    libs_dll = Path(assets["libs_dll"] or "")
    if not wrapper_path.exists():
        raise FileNotFoundError(f"SKDLLPython.py not found: {wrapper_path}")
    if not libs_dll.exists():
        raise FileNotFoundError(f"Wrapper SKCOM.dll not found: {libs_dll}")

    old_path = list(sys.path)
    dll_dir_handle = None
    try:
        if hasattr(os, "add_dll_directory"):
            dll_dir_handle = os.add_dll_directory(str(libs_dll.parent))
        sys.path.insert(0, str(wrapper_path.parent))
        module_name = f"_capital_sk_login_{uuid.uuid4().hex}"
        spec = importlib.util.spec_from_file_location(module_name, wrapper_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot create import spec for {wrapper_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path = old_path
        if dll_dir_handle is not None:
            dll_dir_handle.close()


def _accounts_from_wrapper_login_result(login_result: Any, login_id: str) -> list[CapitalAccount]:
    accounts: list[CapitalAccount] = []
    seen: set[tuple[str, str, str, str]] = set()
    for attr in ("TSAccounts", "OSAccounts", "TFAccounts", "OFAccounts"):
        for item in getattr(login_result, attr, []) or []:
            account = CapitalAccount(
                login_id=str(getattr(item, "LoginID", login_id)),
                account_type=str(getattr(item, "Type", "")),
                branch=str(getattr(item, "Branch", "")),
                account=str(getattr(item, "Account", "")),
                full_account=str(getattr(item, "FullAccount", "")),
            )
            key = (account.login_id, account.account_type, account.branch, account.account)
            if not account.account_type or not account.branch or not account.account or key in seen:
                continue
            seen.add(key)
            accounts.append(account)
    return accounts


def _capital_com_message(center: Any, code: int) -> str:
    message = ""
    try:
        message = str(center.SKCenterLib_GetReturnCodeMessage(int(code)) or "")
    except Exception:
        message = ""
    return capital_return_code_message(code, message)


def _com_scalar_value(value: Any) -> Any:
    seen = 0
    while hasattr(value, "value") and seen < 5:
        try:
            next_value = value.value
        except Exception:
            break
        if next_value is value:
            break
        value = next_value
        seen += 1
    return value


def _quote_request_return_code(raw: Any) -> int:
    if isinstance(raw, (tuple, list)):
        if not raw:
            return -1
        raw = raw[-1]
    raw = _com_scalar_value(raw)
    try:
        return int(raw)
    except (TypeError, ValueError, OverflowError):
        return -1


def _quote_attempt(
    method: str,
    raw: Any = None,
    code: int | None = None,
    error: str = "",
    **details: Any,
) -> dict[str, Any]:
    attempt = {"method": method}
    attempt.update(details)
    if error:
        attempt["ok"] = False
        attempt["error"] = str(error)
        return attempt
    attempt["ok"] = True
    attempt["code"] = code
    attempt["raw_type"] = type(raw).__name__
    attempt["raw_repr"] = repr(raw)[:240]
    return attempt


def _quote_attempt_summary(attempts: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for attempt in attempts:
        method = str(attempt.get("method", "")).strip() or "unknown"
        if "code" in attempt:
            parts.append(f"{method}=code {attempt.get('code')}")
        elif attempt.get("error"):
            parts.append(f"{method}=error {attempt.get('error')}")
        else:
            parts.append(method)
    return "; ".join(parts)


def _quote_diagnostic_connection_details(connect_result: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "initialize_code",
        "enter_code",
        "enter_method",
        "enter_attempts",
        "ready",
        "ready_wait",
        "connection_events",
        "is_connected_state",
        "event_handler_registered",
        "last_messages",
        "retry_count",
        "failure_stage",
        "cooldown_active",
        "cooldown_remaining_seconds",
    )
    return {key: connect_result.get(key) for key in keys}


def _quote_diagnostic_connection_summary(connection_details: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for quote_library, details in connection_details.items():
        if not isinstance(details, dict):
            continue
        ready_wait = details.get("ready_wait") if isinstance(details.get("ready_wait"), dict) else {}
        pump = ready_wait.get("pump") if isinstance(ready_wait.get("pump"), dict) else {}
        events = list(details.get("connection_events") or [])
        summary[str(quote_library)] = {
            "failure_stage": details.get("failure_stage"),
            "initialize_code": details.get("initialize_code"),
            "enter_code": details.get("enter_code"),
            "enter_method": details.get("enter_method"),
            "ready": bool(details.get("ready")),
            "is_connected_state": details.get("is_connected_state"),
            "event_count": len(events),
            "last_event": events[-1] if events else None,
            "pump_iterations": pump.get("pump_iterations", ready_wait.get("pump_iterations", 0)),
            "pythoncom_available": pump.get("pythoncom_available", ready_wait.get("pythoncom_available", False)),
        }
    return summary


def _quote_subscription_failure_reason(code: int | None, catalog_errors: list[str] | None = None) -> str:
    errors = " ".join(str(item or "") for item in (catalog_errors or [])).lower()
    if any(token in errors for token in ("authority", "permission", "not authorized", "權限")):
        return "Capital real-time quote permission is unavailable"
    if code == 1095:
        return "Capital quote data is not ready yet (1095); wait for stock-ready event 3003"
    if code == 3031:
        return "Capital quote permission or the required API agreement is unavailable (3031)"
    if code == -1:
        return "No subscribable Capital contract was found for the configured quote symbol"
    if code is None:
        return "Capital quote API is unavailable"
    return f"Capital rejected the quote subscription (code {code})"


def _quote_with_market_no_specs(quote: Any, quote_symbol: str) -> list[tuple[str, Any]]:
    request = getattr(quote, "SKQuoteLib_RequestStocksWithMarketNo", None)
    if not callable(request):
        return []
    # The V2.13.58 COM docs reserve this API for odd-lot and customized markets.
    specs: list[tuple[str, Any]] = []
    for market_no in (9, 10):
        specs.append(
            (
                f"with_market_no_{market_no}",
                lambda market_no=market_no: request(1, market_no, quote_symbol),
            )
        )
    return specs


def _request_quote_stocks_compatible(quote: Any, quote_symbol: str) -> tuple[Any | None, int | None, list[dict[str, Any]]]:
    attempts: list[dict[str, Any]] = []
    last_raw: Any | None = None
    last_code: int | None = None
    call_specs = [("request_stocks", lambda: quote.SKQuoteLib_RequestStocks(1, quote_symbol))]
    for method, call in call_specs:
        try:
            raw = call()
            code = _quote_request_return_code(raw)
        except Exception as exc:
            attempts.append(_quote_attempt(method, error=str(exc)))
            continue
        attempts.append(_quote_attempt(method, raw=raw, code=code))
        last_raw = raw
        last_code = code
        # Once the documented signature succeeds, preserve its real return code.
        return raw, code, attempts
    return last_raw, last_code, attempts


def _request_quote_ticks_compatible(quote: Any, quote_symbol: str) -> tuple[Any | None, int | None, list[dict[str, Any]]]:
    request = getattr(quote, "SKQuoteLib_RequestTicks", None)
    if not callable(request):
        return None, None, []
    try:
        raw = request(1, quote_symbol)
        code = _quote_request_return_code(raw)
        return raw, code, [_quote_attempt("request_ticks", raw=raw, code=code)]
    except Exception as exc:
        return None, None, [_quote_attempt("request_ticks", error=str(exc))]


def _request_quote_candidate_reference_compatible(
    quote: Any,
    candidate: CapitalQuoteCandidate,
) -> tuple[Any | None, int | None, list[dict[str, Any]]]:
    symbol = str(candidate.candidate_quote_symbol or "").strip()
    attempts: list[dict[str, Any]] = []
    last_raw: Any | None = None
    last_code: int | None = None
    request = getattr(quote, "SKQuoteLib_RequestTicks", None)
    if callable(request):
        for page_no in (0, 1):
            try:
                raw = request(page_no, symbol)
                code = _quote_request_return_code(raw)
            except Exception as exc:
                attempts.append(
                    _quote_attempt(
                        "reference_request_ticks",
                        error=str(exc),
                        page_no=page_no,
                        reference="stock-trader-main",
                    )
                )
                continue
            attempts.append(
                _quote_attempt(
                    "reference_request_ticks",
                    raw=raw,
                    code=code,
                    page_no=page_no,
                    reference="stock-trader-main",
                )
            )
            last_raw = raw
            last_code = code
            if code == 0:
                return raw, code, attempts
    else:
        attempts.append(
            _quote_attempt(
                "reference_request_ticks_unavailable",
                error="SKQuoteLib_RequestTicks is not available.",
                reference="stock-trader-main",
            )
        )
    raw, code, stock_attempts = _request_quote_stocks_compatible(quote, symbol)
    attempts.extend(stock_attempts)
    return (raw, code, attempts) if stock_attempts else (last_raw, last_code, attempts)


def _request_quote_candidate_reference_ticks_zero(
    quote: Any,
    candidate: CapitalQuoteCandidate,
) -> tuple[Any | None, int | None, list[dict[str, Any]]]:
    symbol = str(candidate.candidate_quote_symbol or "").strip()
    request = getattr(quote, "SKQuoteLib_RequestTicks", None)
    if not callable(request):
        return (
            None,
            None,
            [
                _quote_attempt(
                    "reference_request_ticks",
                    error="SKQuoteLib_RequestTicks is not available.",
                    page_no=0,
                    reference="stock-trader-main",
                )
            ],
        )
    try:
        raw = request(0, symbol)
        code = _quote_request_return_code(raw)
        return (
            raw,
            code,
            [
                _quote_attempt(
                    "reference_request_ticks",
                    raw=raw,
                    code=code,
                    page_no=0,
                    reference="stock-trader-main",
                )
            ],
        )
    except Exception as exc:
        return (
            None,
            None,
            [
                _quote_attempt(
                    "reference_request_ticks",
                    error=str(exc),
                    page_no=0,
                    reference="stock-trader-main",
                )
            ],
        )


def _request_quote_stock_list_compatible(quote: Any, market_no: int) -> tuple[Any | None, int | None, list[dict[str, Any]]]:
    request = getattr(quote, "SKQuoteLib_RequestStockList", None) or getattr(quote, "RequestStockList", None)
    attempts: list[dict[str, Any]] = []
    if not callable(request):
        attempts.append(_quote_attempt("request_stock_list_unavailable", error="RequestStockList is not available"))
        return None, None, attempts
    call_specs = [("stock_list_market_no", lambda: request(market_no))]
    last_raw: Any | None = None
    last_code: int | None = None
    for method, call in call_specs:
        try:
            raw = call()
            code = _quote_request_return_code(raw)
        except Exception as exc:
            attempts.append(_quote_attempt(method, error=str(exc)))
            continue
        attempts.append(_quote_attempt(method, raw=raw, code=code))
        last_raw = raw
        last_code = code
        if code == 0:
            return raw, code, attempts
    return last_raw, last_code, attempts


def _request_oversea_quote_catalog_compatible(quote: Any) -> list[dict[str, Any]]:
    attempts: list[dict[str, Any]] = []
    method_names = (
        "SKQuoteLib_GetOverseaFutures",
        "GetOverseaFutures",
        "SKQuoteLib_RequestOverseaFutures",
        "RequestOverseaFutures",
        "SKQuoteLib_GetOverseaProducts",
        "GetOverseaProducts",
    )
    for method_name in method_names:
        method = getattr(quote, method_name, None)
        if not callable(method):
            continue
        for label, call in (
            (method_name, lambda method=method: method()),
            (f"{method_name}_empty", lambda method=method: method("")),
        ):
            try:
                raw = call()
                code = _quote_request_return_code(raw)
            except Exception as exc:
                attempts.append(_quote_attempt(label, error=str(exc)))
                continue
            attempts.append(_quote_attempt(label, raw=raw, code=code))
            if code == 0:
                return attempts
    if not attempts:
        attempts.append(_quote_attempt("oversea_catalog_unavailable", error="No compatible oversea catalog method is available"))
    return attempts


def _request_quote_candidate_compatible(quote: Any, candidate: CapitalQuoteCandidate) -> tuple[Any | None, int | None, list[dict[str, Any]]]:
    symbol = candidate.candidate_quote_symbol
    attempts: list[dict[str, Any]] = []
    last_raw: Any | None = None
    last_code: int | None = None

    def run_specs(specs: list[tuple[str, Any]]) -> tuple[Any | None, int | None, bool]:
        nonlocal last_raw, last_code, attempts
        for method, call in specs:
            try:
                raw = call()
                code = _quote_request_return_code(raw)
            except Exception as exc:
                attempts.append(_quote_attempt(method, error=str(exc)))
                continue
            attempts.append(_quote_attempt(method, raw=raw, code=code))
            last_raw = raw
            last_code = code
            if code == 0:
                return raw, code, True
        return last_raw, last_code, False

    market_no = _int_value(candidate.market_no, -1)
    request_with_market = getattr(quote, "SKQuoteLib_RequestStocksWithMarketNo", None)
    if market_no in {9, 10} and callable(request_with_market):
        raw, code, ok = run_specs(
            [
                (f"with_market_no_{market_no}", lambda: request_with_market(1, market_no, symbol)),
            ]
        )
        return raw, code, attempts
    elif market_no in {9, 10}:
        attempts.append(_quote_attempt(f"with_market_no_{market_no}_unavailable", error="RequestStocksWithMarketNo is not available"))

    if market_no not in {9, 10}:
        raw, code, tick_attempts = _request_quote_ticks_compatible(quote, symbol)
        attempts.extend(tick_attempts)
        if code != 0:
            raw, code, legacy_attempts = _request_quote_stocks_compatible(quote, symbol)
            attempts.extend(legacy_attempts)
        return raw, code, attempts
    return last_raw, last_code, attempts


def _request_os_quote_candidate(
    quote: Any,
    candidate: CapitalQuoteCandidate,
) -> tuple[Any | None, int | None, list[dict[str, Any]]]:
    exchange_no = str(candidate.quote_exchange_no or "").strip()
    symbol = str(candidate.candidate_quote_symbol or "").strip()
    if not exchange_no or not symbol:
        return None, None, [
            _quote_attempt(
                "SKOSQuoteLib_RequestTicks",
                error="Oversea quote exchange and symbol are required.",
            )
        ]
    request_value = f"{exchange_no},{symbol}"
    attempts: list[dict[str, Any]] = []
    last_raw: Any | None = None
    last_code: int | None = None
    tick_method = getattr(quote, "SKOSQuoteLib_RequestTicks", None)
    if callable(tick_method):
        for page_no in (0, 1):
            try:
                raw = tick_method(page_no, request_value)
                code = _quote_request_return_code(raw)
                attempts.append(
                    _quote_attempt(
                        "SKOSQuoteLib_RequestTicks",
                        raw=raw,
                        code=code,
                        request=request_value,
                        page_no=page_no,
                    )
                )
                last_raw = raw
                last_code = code
                if code == 0:
                    return raw, code, attempts
            except Exception as exc:
                attempts.append(
                    _quote_attempt(
                        "SKOSQuoteLib_RequestTicks",
                        error=str(exc),
                        request=request_value,
                        page_no=page_no,
                    )
                )

    stock_method = getattr(quote, "SKOSQuoteLib_RequestStocks", None)
    if callable(stock_method):
        stock_specs = [
            ("SKOSQuoteLib_RequestStocks", lambda: stock_method(request_value), None),
            ("SKOSQuoteLib_RequestStocks", lambda: stock_method(0, request_value), 0),
            ("SKOSQuoteLib_RequestStocks", lambda: stock_method(1, request_value), 1),
        ]
        for method, call, page_no in stock_specs:
            try:
                raw = call()
                code = _quote_request_return_code(raw)
                details = {"request": request_value}
                if page_no is not None:
                    details["page_no"] = page_no
                attempts.append(_quote_attempt(method, raw=raw, code=code, **details))
                last_raw = raw
                last_code = code
                if code == 0:
                    return raw, code, attempts
            except Exception as exc:
                details = {"request": request_value}
                if page_no is not None:
                    details["page_no"] = page_no
                attempts.append(_quote_attempt(method, error=str(exc), **details))
        return last_raw, last_code, attempts
    attempts.append(_quote_attempt("SKOSQuoteLib_RequestStocks_unavailable", error="Method is unavailable.", request=request_value))
    return last_raw, last_code, attempts


def _first_success_quote_method(attempts: list[dict[str, Any]]) -> str:
    for attempt in attempts:
        if attempt.get("code") == 0:
            return str(attempt.get("method", "")).strip()
    return ""


def _quote_snapshot_from_stock(
    product: str,
    fallback_symbol: str,
    stock: Any,
    *,
    source: str,
    message: str,
) -> CapitalQuoteSnapshot | None:
    symbol = str(getattr(stock, "bstrStockNo", "") or fallback_symbol or "").strip()
    decimal = _int_value(getattr(stock, "sDecimal", 0), 0)
    price = _scaled_quote_value(getattr(stock, "nClose", None), decimal)
    if price is None or price <= 0:
        return None
    return CapitalQuoteSnapshot(
        product=product,
        quote_symbol=symbol,
        price=price,
        high=_scaled_quote_value(getattr(stock, "nHigh", None), decimal),
        low=_scaled_quote_value(getattr(stock, "nLow", None), decimal),
        close=price,
        received_at=iso_now(),
        source=source,
        message=message,
    )


def _quote_snapshot_age_seconds(snapshot: CapitalQuoteSnapshot) -> float | None:
    received = parse_timestamp(snapshot.received_at)
    if pd.isna(received):
        return None
    now_ts = normalize_capital_timestamp(datetime.now())
    if pd.isna(now_ts):
        return None
    return max(0.0, float((pd.Timestamp(now_ts) - pd.Timestamp(received)).total_seconds()))


def parse_capital_quote_catalog_rows(market_no: Any, raw: Any, source: str = "stock_list") -> list[dict[str, str]]:
    raw_text = str(raw or "").strip()
    if not raw_text:
        return []
    market_text = str(_com_scalar_value(market_no) or "").strip()
    records = [item.strip() for item in re.split(r"[\r\n#;]+", raw_text) if item.strip()]
    rows: list[dict[str, str]] = []
    for record in records:
        fields = [field.strip() for field in re.split(r"[\t,|]+", record) if field.strip()]
        stock_no = _guess_quote_catalog_stock_no(fields, record)
        if not stock_no and fields:
            stock_no = fields[0]
        exchange_no = _guess_quote_catalog_exchange(fields, record)
        settle_ym = _guess_quote_catalog_settle_ym(fields, record)
        name = fields[1] if len(fields) > 1 and fields[1] != stock_no else ""
        rows.append(
            {
                "market_no": market_text,
                "stock_no": stock_no,
                "name": name,
                "exchange_no": exchange_no,
                "settle_ym": settle_ym,
                "source": source,
                "raw": record,
            }
        )
    return rows


def parse_capital_os_product_detail(raw: Any) -> dict[str, str] | None:
    """Parse one SKOSQuoteLib OnOverseaProductsDetail row.

    Capital API 2.13.58 returns these seven fields in order: quote exchange,
    exchange name, quote symbol, product name, order exchange, order symbol,
    and last trade date.
    """
    raw_text = _com_text_value(raw).replace("\ufeff", "").strip()
    if not raw_text or raw_text == "##" or raw_text.startswith("@@"):
        return None
    try:
        fields = [str(value or "").strip() for value in next(csv.reader([raw_text]))]
    except Exception:
        fields = [value.strip() for value in raw_text.split(",")]
    if len(fields) < 7:
        return None
    quote_exchange_no, exchange_name, quote_symbol, name, order_exchange_no, order_symbol, last_trade_date = fields[:7]
    if not quote_exchange_no or not quote_symbol:
        return None
    order_root, settle_ym = split_capital_os_order_symbol(order_symbol)
    return {
        "market_no": "",
        "stock_no": quote_symbol,
        "name": name,
        "exchange_name": exchange_name,
        "exchange_no": order_exchange_no or quote_exchange_no,
        "settle_ym": settle_ym,
        "quote_exchange_no": quote_exchange_no,
        "quote_symbol": quote_symbol,
        "order_exchange_no": order_exchange_no,
        "order_symbol": order_symbol,
        "order_root": order_root,
        "last_trade_date": last_trade_date,
        "source": "os_product_detail",
        "raw": raw_text,
    }


def split_capital_os_order_symbol(value: Any) -> tuple[str, str]:
    text = str(value or "").strip()
    if not text:
        return "", ""
    match = re.fullmatch(r"(.+?)[_\-/ ](20\d{4})", text)
    if match:
        return match.group(1).strip(), match.group(2)
    match = re.fullmatch(r"(.+?)(20\d{4})", text)
    if match:
        return match.group(1).rstrip("_-/ "), match.group(2)
    return text, ""


def _join_order_symbol(root: Any, settle_ym: Any) -> str:
    root_text = str(root or "").strip()
    ym_text = str(settle_ym or "").strip()
    if root_text and re.fullmatch(r"20\d{4}", ym_text):
        return f"{root_text}_{ym_text}"
    return root_text


def _resolved_quote_cache_key(product: Any, settle_ym: Any = "") -> str:
    return f"OS:{str(product or '').strip().upper()}:{str(settle_ym or '').strip()}"


def _canonical_os_quote_exchange(value: Any) -> str:
    exchange = re.sub(r"[^A-Z0-9]", "", str(value or "").strip().upper())
    aliases = {
        "CBT": "CBOT",
        "ECBOT": "CBOT",
        "CMX": "COMEX",
        "NYM": "NYMEX",
    }
    return aliases.get(exchange, exchange)


def _normalized_os_exchange(value: Any) -> str:
    exchange = re.sub(r"[^A-Z0-9]", "", str(value or "").strip().upper())
    aliases = {
        "CBOT": "CBT",
        "ECBOT": "CBT",
        "COMEX": "CMX",
        "NYMEX": "NYM",
    }
    return aliases.get(exchange, exchange)


def _os_symbol_root(value: Any) -> str:
    text = str(value or "").strip().upper()
    if not text:
        return ""
    root, settle_ym = split_capital_os_order_symbol(text)
    if settle_ym:
        return re.sub(r"[^A-Z0-9]", "", root.upper())
    text = re.sub(r"0000$", "", text)
    text = re.sub(r"20\d{4}$", "", text).rstrip("_-/ ")
    return re.sub(r"[^A-Z0-9]", "", text)


def _os_continuous_quote_root(value: Any) -> str:
    text = _os_symbol_root(value)
    if not text:
        return ""
    month_pattern = rf"^(.+?)[{CAPITAL_OS_FUTURES_MONTH_CODES}]\d{{1,2}}$"
    match = re.fullmatch(month_pattern, text)
    if match:
        return match.group(1)
    return text


def _os_example_quote_roots(product: CapitalProductConfig) -> list[str]:
    values: list[str] = []

    def add(value: Any) -> None:
        root = _os_continuous_quote_root(value)
        if root and root not in values:
            values.append(root)

    add(product.quote_symbol)
    add(product.capital_symbol)
    for root in CAPITAL_OS_EXAMPLE_QUOTE_ROOTS_BY_PRODUCT.get(str(product.product or "").strip().upper(), ()):
        add(root)
    return values


def _os_example_quote_exchanges(product: CapitalProductConfig, root: str) -> list[str]:
    values: list[str] = []

    def add(value: Any) -> None:
        exchange = _canonical_os_quote_exchange(value)
        if exchange and exchange not in values:
            values.append(exchange)

    add(product.quote_exchange_no)
    add(product.exchange_no)
    for exchange in capital_exchange_options(product.product, product.market_type):
        add(exchange)
    add(CAPITAL_OS_EXAMPLE_QUOTE_EXCHANGE_BY_ROOT.get(str(root or "").strip().upper(), ""))
    return values


def build_capital_os_example_quote_candidates(
    products: list[CapitalProductConfig],
) -> list[CapitalQuoteCandidate]:
    candidates: list[CapitalQuoteCandidate] = []
    seen: set[tuple[str, str, str]] = set()
    for product in products:
        if product.market_type != MARKET_OVERSEA_FUTURE:
            continue
        current_quote = product.quote_symbol or product.capital_symbol
        order_root = _os_continuous_quote_root(product.capital_symbol) or _os_continuous_quote_root(current_quote)
        for root in _os_example_quote_roots(product):
            symbol = root if root.endswith("0000") else f"{root}0000"
            for quote_exchange in _os_example_quote_exchanges(product, root):
                key = (product.product.upper(), quote_exchange.upper(), symbol.upper())
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(
                    CapitalQuoteCandidate(
                        product=product.product,
                        current_quote_symbol=current_quote,
                        candidate_quote_symbol=symbol,
                        market_type=MARKET_OVERSEA_FUTURE,
                        exchange_no=product.exchange_no,
                        settle_ym=product.settle_ym,
                        quote_exchange_no=quote_exchange,
                        order_exchange_no=product.exchange_no or quote_exchange,
                        order_symbol=_join_order_symbol(order_root or root, product.settle_ym),
                        source="example_style_0000",
                        raw="SKOSQuoteLib_RequestTicks(0, 'EXCHANGE,SYMBOL0000')",
                    )
                )
    return candidates


def _os_last_trade_sort_value(value: Any) -> tuple[bool, pd.Timestamp]:
    text = str(value or "").strip()
    parsed = pd.NaT
    if text:
        digits = re.sub(r"\D", "", text)
        for candidate, fmt in (
            (digits[:8], "%Y%m%d"),
            (digits[:6], "%Y%m"),
            (text, None),
        ):
            if not candidate:
                continue
            try:
                parsed = pd.to_datetime(candidate, format=fmt, errors="coerce")
            except Exception:
                parsed = pd.NaT
            if not pd.isna(parsed):
                break
    if pd.isna(parsed):
        return False, pd.Timestamp.max
    today = pd.Timestamp(datetime.now().date())
    return bool(pd.Timestamp(parsed).normalize() >= today), pd.Timestamp(parsed)


def build_capital_os_quote_candidates(
    products: list[CapitalProductConfig],
    catalog_rows: list[dict[str, str]] | None = None,
) -> list[CapitalQuoteCandidate]:
    catalog_rows = catalog_rows or []
    candidates: list[CapitalQuoteCandidate] = []
    seen: set[tuple[str, str, str]] = set()
    for product_index, product in enumerate(products):
        configured_roots = {
            _os_symbol_root(product.capital_symbol),
            _os_symbol_root(product.quote_symbol),
        }
        configured_roots.discard("")
        configured_quote = str(product.quote_symbol or "").strip().upper()
        configured_quote_exchange = _normalized_os_exchange(product.quote_exchange_no)
        configured_order_exchange = _normalized_os_exchange(product.exchange_no)
        configured_ym = str(product.settle_ym or "").strip()
        ranked: list[tuple[tuple[Any, ...], dict[str, str]]] = []
        for row_index, row in enumerate(catalog_rows):
            quote_symbol = str(row.get("quote_symbol", row.get("stock_no", ""))).strip()
            quote_exchange = str(row.get("quote_exchange_no", "")).strip()
            order_exchange = str(row.get("order_exchange_no", row.get("exchange_no", ""))).strip()
            order_symbol = str(row.get("order_symbol", "")).strip()
            row_root, order_ym = split_capital_os_order_symbol(order_symbol)
            settle_ym = str(row.get("settle_ym", order_ym)).strip()
            row_roots = {_os_symbol_root(quote_symbol), _os_symbol_root(row_root), _os_symbol_root(order_symbol)}
            row_roots.discard("")
            if configured_roots and not configured_roots.intersection(row_roots):
                continue
            normalized_quote_exchange = _normalized_os_exchange(quote_exchange)
            normalized_order_exchange = _normalized_os_exchange(order_exchange)
            if configured_quote_exchange and normalized_quote_exchange != configured_quote_exchange:
                continue
            if configured_order_exchange and normalized_order_exchange and normalized_order_exchange != configured_order_exchange:
                continue
            if configured_ym and settle_ym and configured_ym != settle_ym:
                continue
            unexpired, last_trade = _os_last_trade_sort_value(row.get("last_trade_date", ""))
            rank = (
                0 if configured_ym and settle_ym == configured_ym else 1,
                0 if unexpired else 1,
                0 if configured_quote and quote_symbol.upper() == configured_quote else 1,
                last_trade,
                row_index,
            )
            ranked.append((rank, row))
        for _, row in sorted(ranked, key=lambda item: item[0]):
            quote_symbol = str(row.get("quote_symbol", row.get("stock_no", ""))).strip()
            quote_exchange = str(row.get("quote_exchange_no", "")).strip()
            if not quote_symbol or not quote_exchange:
                continue
            key = (product.product.upper(), quote_exchange.upper(), quote_symbol.upper())
            if key in seen:
                continue
            seen.add(key)
            order_symbol = str(row.get("order_symbol", "")).strip()
            _, order_ym = split_capital_os_order_symbol(order_symbol)
            candidates.append(
                CapitalQuoteCandidate(
                    product=product.product,
                    current_quote_symbol=product.quote_symbol or product.capital_symbol,
                    candidate_quote_symbol=quote_symbol,
                    market_type=MARKET_OVERSEA_FUTURE,
                    exchange_no=str(row.get("order_exchange_no", row.get("exchange_no", ""))).strip(),
                    settle_ym=str(row.get("settle_ym", order_ym)).strip(),
                    quote_exchange_no=quote_exchange,
                    order_exchange_no=str(row.get("order_exchange_no", row.get("exchange_no", ""))).strip(),
                    order_symbol=order_symbol,
                    last_trade_date=str(row.get("last_trade_date", "")).strip(),
                    source=str(row.get("source", "os_product_detail")).strip(),
                    raw=str(row.get("raw", "")).strip(),
                )
            )
    return candidates


def _guess_quote_catalog_stock_no(fields: list[str], raw: str) -> str:
    for field in fields:
        value = field.strip()
        if not value:
            continue
        if re.fullmatch(r"[A-Za-z0-9._/-]{1,24}", value):
            return value
    match = re.search(r"\b[A-Za-z0-9][A-Za-z0-9._/-]{0,23}\b", raw)
    return match.group(0) if match else ""


def _guess_quote_catalog_exchange(fields: list[str], raw: str) -> str:
    known = {"CME", "CBOT", "NYMEX", "COMEX", "ICE", "SGX", "OSE", "HKEX", "EUREX"}
    for field in fields:
        upper = field.strip().upper()
        if upper in known:
            return upper
    match = re.search(r"\b(CME|CBOT|NYMEX|COMEX|ICE|SGX|OSE|HKEX|EUREX)\b", raw, flags=re.IGNORECASE)
    return match.group(1).upper() if match else ""


def _guess_quote_catalog_settle_ym(fields: list[str], raw: str) -> str:
    for field in fields:
        match = re.search(r"\b(20\d{4})\b", field)
        if match:
            return match.group(1)
    match = re.search(r"\b(20\d{4})\b", raw)
    return match.group(1) if match else ""


def build_capital_quote_candidates(
    products: list[CapitalProductConfig],
    catalog_rows: list[dict[str, str]] | None = None,
) -> list[CapitalQuoteCandidate]:
    catalog_rows = catalog_rows or []
    candidates: list[CapitalQuoteCandidate] = []
    seen: set[tuple[str, str, str]] = set()

    def add(product: CapitalProductConfig, symbol: str, market_no: str = "", source: str = "", raw: str = "") -> None:
        symbol = str(symbol or "").strip()
        if not symbol:
            return
        key = (product.product, symbol.upper(), str(market_no or ""))
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            CapitalQuoteCandidate(
                product=product.product,
                current_quote_symbol=product.quote_symbol or product.capital_symbol,
                candidate_quote_symbol=symbol,
                market_type=product.market_type,
                market_no=str(market_no or "").strip(),
                exchange_no=product.exchange_no,
                settle_ym=product.settle_ym,
                source=source,
                raw=raw,
            )
        )

    for product in products:
        variants = capital_quote_symbol_variants(product)
        base_tokens = {item.upper() for item in variants}
        root = str(product.capital_symbol or product.quote_symbol or "").strip().upper()
        for row in catalog_rows:
            stock_no = str(row.get("stock_no", "")).strip()
            if not stock_no:
                continue
            stock_upper = stock_no.upper()
            if not _catalog_row_matches_product(row, product, base_tokens, root):
                continue
            if (
                product.market_type == MARKET_DOMESTIC_FUTURE
                and re.fullmatch(r"20\d{4}", str(product.settle_ym or "").strip())
                and not _catalog_row_matches_settle_ym(row, root, product.settle_ym)
            ):
                continue
            add(
                product,
                stock_no,
                row.get("market_no", ""),
                row.get("source", "catalog"),
                row.get("raw", ""),
            )
        if product.market_type == MARKET_DOMESTIC_FUTURE:
            for symbol in variants:
                add(product, symbol, "2", "configured_domestic_market")
                add(product, symbol, "9", "configured_domestic_market")
        for symbol in variants:
            add(product, symbol, "", "configured")
    return candidates


def build_capital_reference_domestic_quote_candidates(
    products: list[CapitalProductConfig],
    catalog_rows: list[dict[str, str]] | None = None,
) -> list[CapitalQuoteCandidate]:
    candidates = build_capital_quote_candidates(products, catalog_rows)
    seen = {(item.product, item.candidate_quote_symbol.upper(), item.market_no) for item in candidates}

    def add(product: CapitalProductConfig, symbol: str, market_no: str, source: str) -> None:
        symbol = str(symbol or "").strip()
        if not symbol:
            return
        key = (product.product, symbol.upper(), str(market_no or ""))
        if key in seen:
            return
        seen.add(key)
        raw = (
            "stock-trader-main reference domestic quote candidate"
            if source == "stock_trader_reference"
            else "best-effort domestic reference quote candidate"
        )
        candidates.append(
            CapitalQuoteCandidate(
                product=product.product,
                current_quote_symbol=product.quote_symbol or product.capital_symbol,
                candidate_quote_symbol=symbol,
                market_type=product.market_type,
                market_no=str(market_no or "").strip(),
                exchange_no=product.exchange_no,
                settle_ym=product.settle_ym,
                source=source,
                raw=raw,
            )
        )

    for product in products:
        if product.market_type != MARKET_DOMESTIC_FUTURE:
            continue
        for symbol in capital_quote_symbol_variants(product):
            add(product, symbol, "2", "configured_reference_domestic")
            add(product, symbol, "", "configured_reference_domestic")
        tokens = {
            str(product.product or "").strip().upper(),
            str(product.capital_symbol or "").strip().upper(),
            str(product.quote_symbol or "").strip().upper(),
        }
        if tokens & {"TXF", "TX"}:
            add(product, "TX00", "2", "stock_trader_reference")
            add(product, "TX00", "", "stock_trader_reference")
        if tokens & {"MXF", "MTX"}:
            add(product, "MTX00", "2", "stock_trader_reference")
            add(product, "MTX00", "", "stock_trader_reference")
        if tokens & {"TMF"}:
            add(product, "TMF00", "2", "best_effort_domestic_reference")
            add(product, "TMF00", "", "best_effort_domestic_reference")
    return candidates


def capital_quote_symbol_variants(product: CapitalProductConfig) -> list[str]:
    values: list[str] = []

    def add(value: Any) -> None:
        text = str(value or "").strip()
        if text and text.upper() not in {item.upper() for item in values}:
            values.append(text)

    root = str(product.capital_symbol or product.quote_symbol or "").strip().upper()
    ym = str(product.settle_ym or "").strip()
    if root and re.fullmatch(r"20\d{4}", ym):
        year = int(ym[:4])
        month = int(ym[4:6])
        month_code = _futures_month_code(month)
        add(f"{root}{ym}")
        add(f"{root}{ym[2:]}")
        if month_code:
            add(f"{root}{month_code}{str(year)[-1:]}")
            add(f"{root}{month_code}{str(year)[-2:]}")
            add(f"{root}{month_code}{year}")
    add(product.quote_symbol)
    add(product.capital_symbol)
    return values


def _futures_month_code(month: int) -> str:
    codes = {
        1: "F",
        2: "G",
        3: "H",
        4: "J",
        5: "K",
        6: "M",
        7: "N",
        8: "Q",
        9: "U",
        10: "V",
        11: "X",
        12: "Z",
    }
    return codes.get(int(month), "")


def _catalog_row_matches_product(
    row: dict[str, str],
    product: CapitalProductConfig,
    variants: set[str],
    root: str,
) -> bool:
    stock_no = str(row.get("stock_no", "")).strip().upper()
    raw = str(row.get("raw", "")).upper()
    if not stock_no:
        return False
    exchange_no = str(row.get("exchange_no", "")).strip().upper()
    product_exchange = str(product.exchange_no or "").strip().upper()
    if product_exchange and exchange_no and exchange_no != product_exchange:
        return False
    if stock_no in variants:
        return True
    if root and (stock_no.startswith(root) or root in stock_no or root in raw):
        return True
    quote = str(product.quote_symbol or "").strip().upper()
    if quote and (stock_no.startswith(quote) or quote in raw):
        return True
    return False


def _catalog_row_matches_settle_ym(row: dict[str, str], root: str, settle_ym: str) -> bool:
    ym = str(settle_ym or "").strip()
    if not re.fullmatch(r"20\d{4}", ym):
        return True
    row_ym = str(row.get("settle_ym", "") or "").strip()
    if row_ym:
        return row_ym == ym
    stock = str(row.get("stock_no", "") or "").strip().upper()
    raw = str(row.get("raw", "") or "").strip().upper()
    if ym in stock or ym in raw or ym[2:] in stock:
        return True
    month_code = _futures_month_code(int(ym[4:6]))
    if not month_code:
        return False
    suffixes = {f"{month_code}{ym[-1]}", f"{month_code}{ym[-2:]}", f"{month_code}{ym}"}
    normalized_root = str(root or "").strip().upper()
    return any(f"{normalized_root}{suffix}" in stock for suffix in suffixes)


def _capital_wrapper_message(sk: Any, code: int) -> str:
    message = ""
    try:
        message = str(sk.GetMessage(int(code)) or "")
    except Exception:
        message = ""
    return capital_return_code_message(code, message)


def capital_return_code_message(code: int, api_message: str = "") -> str:
    try:
        code_int = int(code)
    except Exception:
        code_int = -1
    api_message = str(api_message or "").strip()
    hint = CAPITAL_RETURN_CODE_HINTS.get(code_int, "")
    if api_message and hint:
        return f"{api_message} ({hint})"
    return api_message or hint


PYWIN32_INSTALL_HINT = "Install pywin32 for this interpreter: py -3.12 -m pip install pywin32"


def _import_pythoncom_module() -> tuple[Any | None, str]:
    pythoncom_mod = sys.modules.get("pythoncom")
    if pythoncom_mod is not None:
        return pythoncom_mod, ""
    try:
        return __import__("pythoncom"), ""
    except Exception as exc:
        return None, str(exc)


def capital_pythoncom_status() -> dict[str, Any]:
    pythoncom_mod, import_error = _import_pythoncom_module()
    pump = getattr(pythoncom_mod, "PumpWaitingMessages", None) if pythoncom_mod is not None else None
    coinitialize = getattr(pythoncom_mod, "CoInitialize", None) if pythoncom_mod is not None else None
    return {
        "available": pythoncom_mod is not None,
        "pump_available": callable(pump),
        "coinitialize_available": callable(coinitialize),
        "module_file": str(getattr(pythoncom_mod, "__file__", "") or "") if pythoncom_mod is not None else "",
        "import_error": import_error,
        "install_hint": "" if pythoncom_mod is not None else PYWIN32_INSTALL_HINT,
    }


def _initialize_capital_com_thread(comtypes_mod: Any) -> tuple[Any | None, dict[str, Any]]:
    pythoncom_mod, import_error = _import_pythoncom_module()
    details = {
        "initialized": False,
        "library": "",
        "pythoncom_available": pythoncom_mod is not None,
        "pythoncom_pump_available": callable(getattr(pythoncom_mod, "PumpWaitingMessages", None)) if pythoncom_mod is not None else False,
        "pythoncom_coinitialize_available": callable(getattr(pythoncom_mod, "CoInitialize", None)) if pythoncom_mod is not None else False,
        "pythoncom_module_file": str(getattr(pythoncom_mod, "__file__", "") or "") if pythoncom_mod is not None else "",
        "pythoncom_import_error": import_error,
        "pythoncom_initialize_error": "",
        "comtypes_initialize_error": "",
        "install_hint": "" if pythoncom_mod is not None else PYWIN32_INSTALL_HINT,
    }
    coinitialize = getattr(pythoncom_mod, "CoInitialize", None) if pythoncom_mod is not None else None
    if callable(coinitialize):
        try:
            coinitialize()
            details["initialized"] = True
            details["library"] = "pythoncom"
            return pythoncom_mod, details
        except Exception as exc:
            details["pythoncom_initialize_error"] = str(exc)
    comtypes_initialize = getattr(comtypes_mod, "CoInitialize", None)
    if callable(comtypes_initialize):
        try:
            comtypes_initialize()
            details["initialized"] = True
            details["library"] = "comtypes"
        except Exception as exc:
            details["comtypes_initialize_error"] = str(exc)
    return pythoncom_mod, details


def _new_com_pump_stats() -> dict[str, Any]:
    return {
        "elapsed_ms": 0,
        "pump_iterations": 0,
        "comtypes_pump_count": 0,
        "pythoncom_pump_count": 0,
        "pythoncom_available": False,
        "pythoncom_import_error": "",
        "pump_errors": [],
    }


def _merge_com_pump_stats(target: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    target["elapsed_ms"] = int(target.get("elapsed_ms") or 0) + int(update.get("elapsed_ms") or 0)
    target["pump_iterations"] = int(target.get("pump_iterations") or 0) + int(update.get("pump_iterations") or 0)
    target["comtypes_pump_count"] = int(target.get("comtypes_pump_count") or 0) + int(update.get("comtypes_pump_count") or 0)
    target["pythoncom_pump_count"] = int(target.get("pythoncom_pump_count") or 0) + int(update.get("pythoncom_pump_count") or 0)
    target["pythoncom_available"] = bool(target.get("pythoncom_available")) or bool(update.get("pythoncom_available"))
    if update.get("pythoncom_import_error"):
        target["pythoncom_import_error"] = str(update.get("pythoncom_import_error") or "")
    errors = list(target.get("pump_errors") or [])
    errors.extend(str(item) for item in update.get("pump_errors") or [])
    target["pump_errors"] = errors[-10:]
    return target


def _pump_com_events_with_stats(comtypes_client: Any, seconds: float) -> dict[str, Any]:
    stats = _new_com_pump_stats()
    stats["pump_iterations"] = 1
    started = time.monotonic()
    wait_seconds = max(0.0, float(seconds or 0.0))
    pumped = False

    pythoncom_mod, import_error = _import_pythoncom_module()
    stats["pythoncom_import_error"] = import_error
    pythoncom_pump = getattr(pythoncom_mod, "PumpWaitingMessages", None) if pythoncom_mod is not None else None
    stats["pythoncom_available"] = callable(pythoncom_pump)
    if callable(pythoncom_pump):
        try:
            pythoncom_pump()
            stats["pythoncom_pump_count"] = 1
            pumped = True
        except Exception as exc:
            stats["pump_errors"].append(f"pythoncom.PumpWaitingMessages: {exc}")

    comtypes_pumped = False
    pump = getattr(comtypes_client, "PumpEvents", None)
    if callable(pump):
        try:
            pump(wait_seconds)
            stats["comtypes_pump_count"] = 1
            comtypes_pumped = True
            pumped = True
        except TypeError:
            try:
                pump()
                stats["comtypes_pump_count"] = 1
                comtypes_pumped = True
                pumped = True
            except Exception as exc:
                stats["pump_errors"].append(f"comtypes.PumpEvents: {exc}")
        except Exception as exc:
            stats["pump_errors"].append(f"comtypes.PumpEvents: {exc}")

    if (not pumped or (stats["pythoncom_pump_count"] and not comtypes_pumped)) and wait_seconds > 0:
        time.sleep(wait_seconds)
    stats["elapsed_ms"] = _elapsed_ms(started)
    return stats


def _pump_com_events(comtypes_client: Any, seconds: float) -> None:
    _pump_com_events_with_stats(comtypes_client, seconds)


def _elapsed_ms(started: float) -> int:
    return int(round((time.monotonic() - started) * 1000))


def _masked_accounts(accounts: list[CapitalAccount]) -> list[str]:
    return [
        f"{account.account_type} {mask_capital_identifier(account.full_account)}"
        for account in accounts
    ]


def _sanitize_capital_log_value(value: Any, key: str = "") -> Any:
    key_lower = str(key).lower()
    if key_lower in {"password", "pwd", "secret"} or "password" in key_lower or "secret" in key_lower:
        return "***"
    if "cert" in key_lower or "token" in key_lower:
        return "***"
    if key_lower in {"raw", "raw_account_data", "rawaccountdata"}:
        return f"<redacted length={len(str(value or ''))}>"
    if key_lower.endswith("_length"):
        return value
    if key_lower in {"login_id", "loginid", "userid", "user_id"}:
        return mask_capital_identifier(value)
    if key_lower in {"account", "full_account", "fullaccount"}:
        return mask_capital_identifier(value)

    if isinstance(value, CapitalAccount):
        return {
            "login_id": mask_capital_identifier(value.login_id),
            "account_type": value.account_type,
            "branch": mask_capital_identifier(value.branch),
            "account": mask_capital_identifier(value.account),
            "full_account": mask_capital_identifier(value.full_account),
        }
    if isinstance(value, dict):
        return {str(item_key): _sanitize_capital_log_value(item_value, str(item_key)) for item_key, item_value in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_capital_log_value(item, key) for item in value]
    return value


def completed_h1_bars(df: pd.DataFrame, now: Any = None) -> pd.DataFrame:
    out = _clean_h1_bars(df)
    if "Complete" in out.columns:
        complete = out["Complete"].map(_truthy_h1_complete_value)
        now_ts = normalize_capital_timestamp(now if now is not None else datetime.now())
        if not pd.isna(now_ts):
            # A live row starts as incomplete. Re-evaluate it from the H1
            # boundary so a stale cached flag cannot hide a closed bar.
            time_complete = out["Date"] + pd.Timedelta(hours=1) <= pd.Timestamp(now_ts)
            complete = complete | time_complete
        return out.loc[complete].reset_index(drop=True)
    if len(out) <= 1:
        return out.iloc[0:0].copy()
    return out.iloc[:-1].reset_index(drop=True)


def smart_order_activation_last_checked_bar(active_from: Any = None) -> str:
    """Return the H1 start before a smart order's activation bucket."""
    start_ts = normalize_capital_timestamp(active_from if active_from is not None else datetime.now())
    if pd.isna(start_ts):
        return ""
    latest_completed_start = pd.Timestamp(start_ts).floor("h") - pd.Timedelta(hours=1)
    return format_timestamp(latest_completed_start)


def smart_entry_activation_last_checked_bar(now: Any = None) -> str:
    """Return the H1 start time that was most recently complete when armed."""
    return smart_order_activation_last_checked_bar(now)


def _truthy_h1_complete_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "complete", "completed"}


def _clean_h1_bars(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    out = df.copy()
    if "Date" not in out.columns:
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    required_columns = ["Date", "Open", "High", "Low", "Close"]
    if any(column not in out.columns for column in required_columns):
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    out = normalize_capital_h1_dates(out)
    for column in ("Open", "High", "Low", "Close", "Volume"):
        if column in out.columns:
            out[column] = pd.to_numeric(out[column], errors="coerce")
    if "Volume" not in out.columns:
        out["Volume"] = 0
    out = out.dropna(subset=["Date", "Open", "High", "Low", "Close"])
    out = out.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)
    return out


def latest_completed_bar_time(df: pd.DataFrame) -> str:
    snapshot = latest_completed_bar_snapshot(df)
    if not snapshot:
        return ""
    return str(snapshot.get("h1_time", ""))


def latest_completed_bar_snapshot(df: pd.DataFrame) -> dict[str, Any]:
    bars = completed_h1_bars(df)
    if bars.empty:
        return {}
    row = bars.iloc[-1]
    return {
        "h1_time": format_timestamp(row["Date"]),
        "open": float(row["Open"]),
        "high": float(row["High"]),
        "low": float(row["Low"]),
        "close": float(row["Close"]),
    }


def watch_gap_values(watch: CapitalWatch, close_value: Any) -> dict[str, float | None]:
    close_num = _optional_float(close_value)
    if close_num is None:
        return {"entry_gap": None, "tp_gap": None, "sl_gap": None}
    if normalize_side(watch.side) == SIDE_LONG:
        return {
            "entry_gap": watch.entry_price - close_num,
            "tp_gap": watch.tp_price - close_num,
            "sl_gap": close_num - watch.sl_price,
        }
    return {
        "entry_gap": close_num - watch.entry_price,
        "tp_gap": close_num - watch.tp_price,
        "sl_gap": watch.sl_price - close_num,
    }


def latest_h1_rows_for_watches(
    watches: list[CapitalWatch],
    latest_bars_by_product: dict[str, dict[str, Any]],
    product_errors: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    errors = product_errors or {}
    rows: list[dict[str, Any]] = []
    for watch in watches:
        bar = latest_bars_by_product.get(watch.product, {})
        error = errors.get(watch.product, "")
        if not bar:
            rows.append(
                {
                    "watch_id": watch.id,
                    "product": watch.product,
                    "side": display_side(watch.side),
                    "h1_time": "",
                    "open": None,
                    "high": None,
                    "low": None,
                    "close": None,
                    "entry_gap": None,
                    "tp_gap": None,
                    "sl_gap": None,
                    "status": error or "No completed H1K",
                }
            )
            continue

        gaps = watch_gap_values(watch, bar.get("close"))
        rows.append(
            {
                "watch_id": watch.id,
                "product": watch.product,
                "side": display_side(watch.side),
                "h1_time": str(bar.get("h1_time", "")),
                "open": bar.get("open"),
                "high": bar.get("high"),
                "low": bar.get("low"),
                "close": bar.get("close"),
                "entry_gap": gaps["entry_gap"],
                "tp_gap": gaps["tp_gap"],
                "sl_gap": gaps["sl_gap"],
                "status": watch.status,
            }
        )
    return rows


def h1_chart_rows(df: pd.DataFrame, limit: int = 120, include_partial_last: bool = True) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    bars = _clean_h1_bars(df) if include_partial_last else completed_h1_bars(df)
    if bars.empty:
        return []
    rows: list[dict[str, Any]] = []
    for _, row in bars.tail(limit).iterrows():
        rows.append(
            {
                "Date": pd.Timestamp(row["Date"]),
                "Open": float(row["Open"]),
                "High": float(row["High"]),
                "Low": float(row["Low"]),
                "Close": float(row["Close"]),
                "Volume": float(row["Volume"]) if "Volume" in row.index and pd.notna(row["Volume"]) else 0.0,
            }
        )
    return rows


def smart_order_active_window_state(
    smart_order: CapitalSmartOrderBase,
    now: Any = None,
) -> str:
    now_ts = normalize_capital_timestamp(now if now is not None else datetime.now())
    active_from = normalize_capital_timestamp(smart_order.active_from)
    active_until = normalize_capital_timestamp(smart_order.active_until or smart_order.stop_at)
    if not pd.isna(active_from) and not pd.isna(now_ts) and pd.Timestamp(now_ts) < pd.Timestamp(active_from):
        return SMART_TIME_WINDOW_BEFORE
    if not pd.isna(active_until) and not pd.isna(now_ts) and pd.Timestamp(now_ts) >= pd.Timestamp(active_until):
        return SMART_TIME_WINDOW_EXPIRED
    return SMART_TIME_WINDOW_ACTIVE


def expire_capital_smart_order(
    smart_order: CapitalSmartOrderBase,
    now: Any = None,
) -> None:
    smart_order.enabled = False
    smart_order.status = SMART_STATUS_EXPIRED
    smart_order.trigger_reason = SMART_TRIGGER_TIME_EXPIRED
    smart_order.trigger_time = format_timestamp(now if now is not None else datetime.now()) or iso_now()
    smart_order.updated_at = iso_now()


def _smart_order_completed_bar_in_active_window(
    smart_order: CapitalSmartOrderBase,
    bar_start: Any,
) -> bool:
    bar_start_ts = normalize_capital_timestamp(bar_start)
    if pd.isna(bar_start_ts):
        return False
    bar_close_ts = pd.Timestamp(bar_start_ts) + pd.Timedelta(hours=1)
    active_from = normalize_capital_timestamp(smart_order.active_from)
    active_until = normalize_capital_timestamp(smart_order.active_until or smart_order.stop_at)
    if not pd.isna(active_from) and bar_close_ts < pd.Timestamp(active_from):
        return False
    if not pd.isna(active_until) and bar_close_ts >= pd.Timestamp(active_until):
        return False
    return True


def _valid_smart_order_active_window(smart_order: CapitalSmartOrderBase) -> bool:
    active_from = normalize_capital_timestamp(smart_order.active_from)
    active_until = normalize_capital_timestamp(smart_order.active_until or smart_order.stop_at)
    if smart_order.active_from and pd.isna(active_from):
        return False
    if (smart_order.active_until or smart_order.stop_at) and pd.isna(active_until):
        return False
    return bool(pd.isna(active_from) or pd.isna(active_until) or active_from < active_until)


def evaluate_capital_smart_exit(
    smart_exit: CapitalSmartExit,
    h1_df: pd.DataFrame,
    *,
    now: Any = None,
) -> CapitalSmartExitEvent | None:
    if not smart_exit.enabled or smart_exit.status != SMART_STATUS_ARMED:
        return None

    now_ts = normalize_capital_timestamp(now if now is not None else datetime.now())
    now_text = format_timestamp(now_ts) if not pd.isna(now_ts) else iso_now()
    auto_close_ts = (
        normalize_capital_timestamp(smart_exit.auto_close_at)
        if smart_exit.time_close_enabled
        else pd.NaT
    )
    auto_close_due = (
        not pd.isna(auto_close_ts)
        and not pd.isna(now_ts)
        and pd.Timestamp(now_ts) >= pd.Timestamp(auto_close_ts)
    )

    if not _valid_smart_exit_config(smart_exit):
        smart_exit.status = SMART_STATUS_ERROR
        smart_exit.updated_at = iso_now()
        return None
    window_state = smart_order_active_window_state(smart_exit, now_ts)
    if window_state == SMART_TIME_WINDOW_BEFORE:
        return None
    if window_state == SMART_TIME_WINDOW_EXPIRED:
        expire_capital_smart_order(smart_exit, now_ts)
        return None

    bars = _clean_h1_bars(h1_df)
    latest_bar_time = now_text
    latest_close = None
    if not bars.empty:
        latest_row = bars.iloc[-1]
        latest_bar_time = format_timestamp(latest_row.get("Date")) or now_text
        latest_close = _optional_float(latest_row.get("Close"))

    def trigger_event(reason: str, bar_time: str, price: float | None) -> CapitalSmartExitEvent:
        smart_exit.enabled = False
        smart_exit.status = SMART_STATUS_TRIGGERED
        smart_exit.last_checked_bar = bar_time
        smart_exit.trigger_time = iso_now()
        smart_exit.trigger_reason = reason
        smart_exit.trigger_price = float(price) if price is not None else None
        smart_exit.updated_at = iso_now()
        return CapitalSmartExitEvent.from_smart_exit(
            smart_exit,
            trigger_reason=reason,
            trigger_bar_time=bar_time,
            trigger_price=float(price) if price is not None else None,
        )

    if bars.empty:
        if auto_close_due:
            return trigger_event(SMART_TRIGGER_TIME_CLOSE, now_text, None)
        return None

    completed_bars = completed_h1_bars(h1_df, now=now_ts)
    last_checked_ts = parse_timestamp(smart_exit.last_checked_bar)
    if pd.isna(last_checked_ts):
        activation_baseline = normalize_capital_timestamp(
            smart_order_activation_last_checked_bar(smart_exit.active_from)
        )
        if not pd.isna(activation_baseline):
            smart_exit.last_checked_bar = format_timestamp(activation_baseline)
            smart_exit.updated_at = iso_now()
            last_checked_ts = pd.Timestamp(activation_baseline)
        else:
            # No H1 has completed yet. TP may still use the forming bar, while
            # SL remains protected by the explicit completion check below.
            last_checked_ts = pd.Timestamp(bars.iloc[0]["Date"]) - pd.Timedelta(microseconds=1)

    candidate_bars = bars.loc[bars["Date"] > last_checked_ts].copy()

    completed_dates = {
        pd.Timestamp(value)
        for value in normalize_capital_h1_dates(completed_bars)["Date"].dropna().tolist()
    }
    latest_completed_after: pd.Timestamp | None = None
    position_side = normalize_side(smart_exit.position_side)

    for _, bar in candidate_bars.iterrows():
        bar_time_ts = pd.Timestamp(bar["Date"])
        bar_time = format_timestamp(bar_time_ts)
        high_value = float(bar["High"])
        low_value = float(bar["Low"])
        close_value = float(bar["Close"])
        is_completed = bar_time_ts in completed_dates
        if is_completed:
            latest_completed_after = bar_time_ts
            if not _smart_order_completed_bar_in_active_window(smart_exit, bar_time_ts):
                continue

        trigger_reason = ""
        trigger_price: float | None = None
        if position_side == SIDE_LONG:
            if smart_exit.tp_enabled and high_value >= smart_exit.tp_price:
                trigger_reason = "TP"
                trigger_price = float(smart_exit.tp_price)
            elif smart_exit.sl_enabled and is_completed and close_value < smart_exit.sl_price:
                trigger_reason = "SL"
                trigger_price = close_value
        else:
            if smart_exit.tp_enabled and low_value <= smart_exit.tp_price:
                trigger_reason = "TP"
                trigger_price = float(smart_exit.tp_price)
            elif smart_exit.sl_enabled and is_completed and close_value > smart_exit.sl_price:
                trigger_reason = "SL"
                trigger_price = close_value

        if trigger_reason and trigger_price is not None:
            return trigger_event(trigger_reason, bar_time, float(trigger_price))

    if latest_completed_after is not None:
        smart_exit.last_checked_bar = format_timestamp(latest_completed_after)
        smart_exit.updated_at = iso_now()
    if auto_close_due:
        return trigger_event(SMART_TRIGGER_TIME_CLOSE, latest_bar_time, latest_close)
    return None


def build_smart_exit_close_order(smart_exit: CapitalSmartExit) -> CapitalOrderRequest:
    position_side = normalize_side(smart_exit.position_side)
    exit_side = "sell" if position_side == SIDE_LONG else "buy"
    return CapitalOrderRequest(
        login_id=smart_exit.login_id,
        account_type=smart_exit.account_type,
        full_account=smart_exit.full_account,
        product=smart_exit.product,
        market_type=smart_exit.market_type,
        capital_symbol=smart_exit.capital_symbol,
        exchange_no=smart_exit.exchange_no,
        settle_ym=smart_exit.settle_ym,
        side=exit_side,
        qty=int(smart_exit.qty),
        price_type=PRICE_TYPE_MKT,
        price="",
        trade_type=smart_exit.trade_type or "ROD",
        day_trade=bool(smart_exit.day_trade),
        new_close="close",
        reserved=bool(smart_exit.reserved),
    )


def evaluate_capital_smart_entry(
    smart_entry: CapitalSmartEntry,
    h1_df: pd.DataFrame,
    *,
    now: Any = None,
) -> CapitalSmartEntryEvent | None:
    if not smart_entry.enabled or smart_entry.status != SMART_STATUS_ARMED:
        return None

    if not _valid_smart_entry_config(smart_entry):
        smart_entry.status = SMART_STATUS_ERROR
        smart_entry.updated_at = iso_now()
        return None
    window_state = smart_order_active_window_state(smart_entry, now)
    if window_state == SMART_TIME_WINDOW_BEFORE:
        return None
    if window_state == SMART_TIME_WINDOW_EXPIRED:
        expire_capital_smart_order(smart_entry, now)
        return None

    completed_bars = completed_h1_bars(h1_df, now=now)
    if completed_bars.empty:
        return None

    last_checked_ts = parse_timestamp(smart_entry.last_checked_bar)
    if pd.isna(last_checked_ts):
        smart_entry.last_checked_bar = format_timestamp(completed_bars.iloc[-1]["Date"])
        smart_entry.updated_at = iso_now()
        return None

    candidate_bars = completed_bars.loc[completed_bars["Date"] > last_checked_ts].copy()
    if candidate_bars.empty:
        return None

    latest_checked: pd.Timestamp | None = None

    def trigger_event(reason: str, bar_time: str, price: float, entry_side: str) -> CapitalSmartEntryEvent:
        side = normalize_side(entry_side)
        smart_entry.enabled = False
        smart_entry.status = SMART_STATUS_TRIGGERED
        smart_entry.position_side = side
        smart_entry.entry_side = side
        smart_entry.last_checked_bar = bar_time
        smart_entry.trigger_time = iso_now()
        smart_entry.trigger_reason = reason
        smart_entry.trigger_price = float(price)
        smart_entry.updated_at = iso_now()
        return CapitalSmartEntryEvent.from_smart_entry(
            smart_entry,
            trigger_reason=reason,
            trigger_bar_time=bar_time,
            trigger_price=float(price),
            entry_side=side,
        )

    for _, bar in candidate_bars.iterrows():
        bar_time_ts = pd.Timestamp(bar["Date"])
        latest_checked = bar_time_ts
        if not _smart_order_completed_bar_in_active_window(smart_entry, bar_time_ts):
            continue
        bar_time = format_timestamp(bar_time_ts)
        close_value = float(bar["Close"])
        if smart_entry.breakout_enabled and close_value >= float(smart_entry.breakout_price):
            return trigger_event(SMART_ENTRY_TRIGGER_BREAKOUT, bar_time, close_value, SIDE_LONG)
        if smart_entry.breakdown_enabled and close_value <= float(smart_entry.breakdown_price):
            return trigger_event(SMART_ENTRY_TRIGGER_BREAKDOWN, bar_time, close_value, SIDE_SHORT)

    if latest_checked is not None:
        smart_entry.last_checked_bar = format_timestamp(latest_checked)
        smart_entry.updated_at = iso_now()
    return None


def build_smart_entry_evaluation_audit(
    smart_entry: CapitalSmartEntry,
    h1_df: pd.DataFrame,
    event: CapitalSmartEntryEvent | None = None,
    *,
    now: Any = None,
    last_checked_before: str = "",
    signal_product: str = "",
) -> CapitalSmartEvaluationAudit:
    now_text = format_timestamp(now if now is not None else datetime.now()) or iso_now()
    bars = _clean_h1_bars(h1_df)
    completed = completed_h1_bars(h1_df, now=now_text)
    last_before = str(last_checked_before or smart_entry.last_checked_bar or "").strip()
    last_before_ts = parse_timestamp(last_before)
    candidates = (
        completed
        if pd.isna(last_before_ts)
        else completed.loc[completed["Date"] > last_before_ts]
    )
    latest_bar = format_timestamp(bars.iloc[-1]["Date"]) if not bars.empty else ""
    latest_completed = format_timestamp(completed.iloc[-1]["Date"]) if not completed.empty else ""
    window_state = smart_order_active_window_state(smart_entry, now_text)
    decision = ""
    detail = ""
    decision_bar = latest_completed or latest_bar
    decision_price: float | None = None
    if event is not None:
        decision = event.trigger_reason or "TRIGGER_DETECTED"
        detail = (
            f"完成K Close={format_number(event.trigger_price)} 觸發 "
            f"{'突破做多' if event.trigger_reason == SMART_ENTRY_TRIGGER_BREAKOUT else '跌破做空'}"
        )
        decision_bar = event.trigger_bar_time
        decision_price = event.trigger_price
    elif window_state == SMART_TIME_WINDOW_BEFORE:
        decision = "WAITING_ACTIVE"
        detail = f"尚未到有效開始 {smart_entry.active_from}"
    elif window_state == SMART_TIME_WINDOW_EXPIRED or smart_entry.status == SMART_STATUS_EXPIRED:
        decision = "EXPIRED"
        detail = f"已到有效結束 {smart_entry.active_until or smart_entry.stop_at}"
    elif bars.empty:
        decision = "NO_DATA"
        detail = "沒有可判斷的 H1K"
    elif candidates.empty:
        latest_is_completed = latest_bar == latest_completed
        decision = "NO_NEW_COMPLETED_BAR" if latest_is_completed else "WAITING_CLOSE"
        detail = (
            f"最新完成K={latest_completed or '無'}；形成中K={latest_bar or '無'}"
        )
    else:
        row = candidates.iloc[-1]
        decision_bar = format_timestamp(row["Date"])
        decision_price = float(row["Close"])
        decision = "NO_TRIGGER"
        conditions: list[str] = []
        if smart_entry.breakout_enabled:
            conditions.append(
                f"Close {format_number(decision_price)} "
                f"{'≥' if decision_price >= smart_entry.breakout_price else '<'} "
                f"突破價 {format_number(smart_entry.breakout_price)}"
            )
        if smart_entry.breakdown_enabled:
            conditions.append(
                f"Close {format_number(decision_price)} "
                f"{'≤' if decision_price <= smart_entry.breakdown_price else '>'} "
                f"跌破價 {format_number(smart_entry.breakdown_price)}"
            )
        detail = "；".join(conditions) or "沒有啟用進場條件"
    return CapitalSmartEvaluationAudit(
        order_kind="entry",
        order_id=smart_entry.id,
        order_product=smart_entry.product,
        signal_product=str(signal_product or smart_entry.product).strip(),
        evaluation_now=now_text,
        last_checked_before=last_before,
        last_checked_after=smart_entry.last_checked_bar,
        latest_bar_time=latest_bar,
        latest_completed_bar=latest_completed,
        decision_bar_time=decision_bar,
        decision_price=decision_price,
        decision=decision,
        detail=detail,
        rule_status=smart_entry.status,
        triggered=event is not None,
    )


def build_smart_exit_evaluation_audit(
    smart_exit: CapitalSmartExit,
    h1_df: pd.DataFrame,
    event: CapitalSmartExitEvent | None = None,
    *,
    now: Any = None,
    last_checked_before: str = "",
    signal_product: str = "",
) -> CapitalSmartEvaluationAudit:
    now_text = format_timestamp(now if now is not None else datetime.now()) or iso_now()
    bars = _clean_h1_bars(h1_df)
    completed = completed_h1_bars(h1_df, now=now_text)
    latest_bar = format_timestamp(bars.iloc[-1]["Date"]) if not bars.empty else ""
    latest_completed = format_timestamp(completed.iloc[-1]["Date"]) if not completed.empty else ""
    window_state = smart_order_active_window_state(smart_exit, now_text)
    decision = ""
    detail = ""
    decision_bar = latest_bar or latest_completed
    decision_price: float | None = None
    if event is not None:
        decision = event.trigger_reason or "TRIGGER_DETECTED"
        decision_bar = event.trigger_bar_time
        decision_price = event.trigger_price
        detail = (
            f"{event.trigger_reason} 觸發價={format_number(event.trigger_price)}；"
            f"方向={display_side(event.position_side)}"
        )
    elif window_state == SMART_TIME_WINDOW_BEFORE:
        decision = "WAITING_ACTIVE"
        detail = f"尚未到有效開始 {smart_exit.active_from}"
    elif window_state == SMART_TIME_WINDOW_EXPIRED or smart_exit.status == SMART_STATUS_EXPIRED:
        decision = "EXPIRED"
        detail = f"已到有效結束 {smart_exit.active_until or smart_exit.stop_at}"
    elif bars.empty:
        decision = "NO_DATA"
        detail = "沒有可判斷的 H1K"
    else:
        row = bars.iloc[-1]
        bar_time = format_timestamp(row["Date"])
        is_completed = bar_time == latest_completed
        high_value = float(row["High"])
        low_value = float(row["Low"])
        close_value = float(row["Close"])
        decision_bar = bar_time
        decision_price = close_value
        position_side = normalize_side(smart_exit.position_side)
        details: list[str] = []
        if smart_exit.tp_enabled:
            if position_side == SIDE_LONG:
                details.append(
                    f"形成中High {format_number(high_value)} < TP {format_number(smart_exit.tp_price)}"
                )
            else:
                details.append(
                    f"形成中Low {format_number(low_value)} > TP {format_number(smart_exit.tp_price)}"
                )
        if smart_exit.sl_enabled:
            if is_completed:
                if position_side == SIDE_LONG:
                    relation = "<" if close_value < smart_exit.sl_price else ">="
                else:
                    relation = ">" if close_value > smart_exit.sl_price else "<="
                details.append(
                    f"H1 Close {format_number(close_value)} {relation} SL {format_number(smart_exit.sl_price)}"
                )
            else:
                details.append("等待 H1 收 K 後判斷 SL")
        decision = "NO_TRIGGER" if is_completed else "WAITING_H1_CLOSE"
        detail = "；".join(details) or "沒有啟用 TP/SL"
    return CapitalSmartEvaluationAudit(
        order_kind="exit",
        order_id=smart_exit.id,
        order_product=smart_exit.product,
        signal_product=str(signal_product or smart_exit.product).strip(),
        evaluation_now=now_text,
        last_checked_before=str(last_checked_before or "").strip(),
        last_checked_after=smart_exit.last_checked_bar,
        latest_bar_time=latest_bar,
        latest_completed_bar=latest_completed,
        decision_bar_time=decision_bar,
        decision_price=decision_price,
        decision=decision,
        detail=detail,
        rule_status=smart_exit.status,
        triggered=event is not None,
    )


def build_smart_entry_order(smart_entry: CapitalSmartEntry) -> CapitalOrderRequest:
    entry_side = normalize_side(smart_entry.entry_side or smart_entry.position_side)
    order_side = "buy" if entry_side == SIDE_LONG else "sell"
    return CapitalOrderRequest(
        login_id=smart_entry.login_id,
        account_type=smart_entry.account_type,
        full_account=smart_entry.full_account,
        product=smart_entry.product,
        market_type=smart_entry.market_type,
        capital_symbol=smart_entry.capital_symbol,
        exchange_no=smart_entry.exchange_no,
        settle_ym=smart_entry.settle_ym,
        side=order_side,
        qty=int(smart_entry.qty),
        price_type=PRICE_TYPE_MKT,
        price="",
        trade_type=smart_entry.trade_type or "ROD",
        day_trade=bool(smart_entry.day_trade),
        new_close="new",
        reserved=bool(smart_entry.reserved),
    )


def evaluate_product_watches(
    watches: list[CapitalWatch],
    product: str,
    h1_df: pd.DataFrame,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    bars = completed_h1_bars(h1_df)
    events: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    for watch in watches:
        if watch.product != product or not watch.enabled or watch.status == STATUS_CLOSED:
            continue
        watch_events, watch_trades = evaluate_watch(watch, bars)
        events.extend(watch_events)
        trades.extend(watch_trades)
    return events, trades


def evaluate_watch(
    watch: CapitalWatch,
    completed_bars: pd.DataFrame,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    if completed_bars.empty:
        return events, trades

    if not _valid_watch_prices(watch):
        watch.status = STATUS_ERROR
        watch.updated_at = iso_now()
        events.append({"type": "error", "watch_id": watch.id, "message": "Invalid watch prices."})
        return events, trades

    last_checked_ts = parse_timestamp(watch.last_checked_bar)
    if pd.isna(last_checked_ts):
        watch.last_checked_bar = format_timestamp(completed_bars.iloc[-1]["Date"])
        watch.updated_at = iso_now()
        events.append(
            {
                "type": "armed",
                "watch_id": watch.id,
                "message": f"{watch.product} {watch.side} armed from {watch.last_checked_bar}",
            }
        )
        return events, trades

    bars = completed_bars.loc[completed_bars["Date"] > last_checked_ts].copy()
    if bars.empty:
        return events, trades

    for _, bar in bars.iterrows():
        bar_time = format_timestamp(bar["Date"])
        open_value = float(bar["Open"])
        high_value = float(bar["High"])
        low_value = float(bar["Low"])
        close_value = float(bar["Close"])
        watch.last_checked_bar = bar_time

        if watch.status in {STATUS_DISABLED, STATUS_ERROR}:
            continue

        if watch.status == STATUS_OPEN:
            exit_reason = ""
            exit_price: float | None = None
            if watch.side == SIDE_LONG:
                if high_value >= watch.tp_price:
                    exit_reason = "TP"
                    exit_price = watch.tp_price
                elif close_value < watch.sl_price:
                    exit_reason = "SL"
                    exit_price = close_value
            else:
                if low_value <= watch.tp_price:
                    exit_reason = "TP"
                    exit_price = watch.tp_price
                elif close_value > watch.sl_price:
                    exit_reason = "SL"
                    exit_price = close_value
            if exit_reason and exit_price is not None:
                watch.status = STATUS_CLOSED
                watch.enabled = False
                watch.exit_time = bar_time
                watch.exit_price = float(exit_price)
                watch.exit_reason = exit_reason
                watch.updated_at = iso_now()
                trade = paper_trade_row(watch)
                trades.append(trade)
                events.append(
                    {
                        "type": "exit",
                        "watch_id": watch.id,
                        "message": (
                            f"{watch.product} {watch.side} exit {exit_reason} "
                            f"at {format_number(exit_price)} on {bar_time}"
                        ),
                    }
                )
                break
            continue

        if watch.status != STATUS_WATCHING:
            continue

        entry_triggered = (
            watch.side == SIDE_LONG and close_value > watch.entry_price
        ) or (
            watch.side == SIDE_SHORT and close_value < watch.entry_price
        )
        if entry_triggered:
            watch.status = STATUS_OPEN
            watch.entry_time = bar_time
            watch.filled_entry_price = close_value
            watch.updated_at = iso_now()
            events.append(
                {
                    "type": "entry",
                    "watch_id": watch.id,
                    "message": (
                        f"{watch.product} {watch.side} entry at {format_number(close_value)} "
                        f"on {bar_time} (O/H/L/C {format_number(open_value)}/"
                        f"{format_number(high_value)}/{format_number(low_value)}/{format_number(close_value)})"
                    ),
                }
            )
            continue

        watch.updated_at = iso_now()

    return events, trades


def paper_trade_row(watch: CapitalWatch) -> dict[str, Any]:
    entry_price = _optional_float(watch.filled_entry_price) or 0.0
    exit_price = _optional_float(watch.exit_price) or 0.0
    pnl_points = exit_price - entry_price if watch.side == SIDE_LONG else entry_price - exit_price
    return {
        "watch_id": watch.id,
        "product": watch.product,
        "side": watch.side,
        "qty": int(watch.qty),
        "entry_time": watch.entry_time,
        "entry_price": entry_price,
        "exit_time": watch.exit_time,
        "exit_price": exit_price,
        "exit_reason": watch.exit_reason,
        "pnl_points": pnl_points,
    }


def new_watch_id() -> str:
    return f"W{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"


def new_smart_exit_id() -> str:
    return f"S{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"


def iso_now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_side(value: str) -> str:
    side = str(value).strip().lower()
    if side in {"short", "s", "sell", "空", "空單"}:
        return SIDE_SHORT
    return SIDE_LONG


def display_side(value: str) -> str:
    return "Short" if normalize_side(value) == SIDE_SHORT else "Long"


def parse_timestamp(value: Any) -> pd.Timestamp:
    return normalize_capital_timestamp(value)


def normalize_capital_timestamp(value: Any) -> pd.Timestamp:
    if value is None or value == "":
        return pd.NaT
    try:
        ts = pd.to_datetime(value, errors="coerce")
    except Exception:
        return pd.NaT
    if pd.isna(ts):
        return pd.NaT
    if isinstance(ts, pd.Series):
        return pd.NaT
    timestamp = pd.Timestamp(ts)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_localize(None)
    return pd.Timestamp(timestamp).tz_localize(None) if pd.Timestamp(timestamp).tzinfo else pd.Timestamp(timestamp)


def normalize_capital_h1_dates(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    out = df.copy()
    if "Date" not in out.columns:
        return out
    out["Date"] = [normalize_capital_timestamp(value) for value in out["Date"]]
    return out


def seconds_until_next_h1_close(latest_bar_time: Any, now: Any = None) -> float:
    now_ts = normalize_capital_timestamp(now if now is not None else datetime.now())
    if pd.isna(now_ts):
        return 3600.0
    latest_ts = normalize_capital_timestamp(latest_bar_time)
    if pd.isna(latest_ts):
        next_close = (pd.Timestamp(now_ts).floor("h") + pd.Timedelta(hours=1))
    else:
        next_close = pd.Timestamp(latest_ts) + pd.Timedelta(hours=1)
        while next_close <= pd.Timestamp(now_ts):
            next_close += pd.Timedelta(hours=1)
    return max(0.0, float((next_close - pd.Timestamp(now_ts)).total_seconds()))


def apply_quote_snapshot_to_h1(
    h1_df: pd.DataFrame,
    snapshot: CapitalQuoteSnapshot | dict[str, Any] | None,
    *,
    max_age_seconds: float = 5.0,
    now: Any = None,
) -> tuple[pd.DataFrame, bool]:
    quote = snapshot if isinstance(snapshot, CapitalQuoteSnapshot) else CapitalQuoteSnapshot.from_dict(snapshot)
    bars = _clean_h1_bars(h1_df)
    for column in ("Open", "High", "Low", "Close"):
        if column in bars.columns:
            bars[column] = pd.to_numeric(bars[column], errors="coerce").astype("float64")
    if bars.empty or not quote.is_fresh(max_age_seconds=max_age_seconds, now=now):
        return bars, False
    price = float(quote.price)
    row_index = bars.index[-1]
    current_high = _optional_float(bars.at[row_index, "High"]) or price
    current_low = _optional_float(bars.at[row_index, "Low"]) or price
    quote_high = quote.high if quote.high is not None and quote.high > 0 else price
    quote_low = quote.low if quote.low is not None and quote.low > 0 else price
    bars.at[row_index, "High"] = max(float(current_high), float(quote_high), price)
    bars.at[row_index, "Low"] = min(float(current_low), float(quote_low), price)
    bars.at[row_index, "Close"] = quote.close if quote.close is not None and quote.close > 0 else price
    return bars, True


def _quote_h1_bucket(snapshot: CapitalQuoteSnapshot, market_type: str) -> pd.Timestamp | None:
    market = str(market_type or "").strip().lower()
    bucket = (
        capital_domestic_h1_bucket(snapshot.received_at)
        if market == MARKET_DOMESTIC_FUTURE
        else capital_oversea_h1_bucket(snapshot.received_at)
    )
    if bucket is None:
        return None
    normalized = normalize_capital_timestamp(bucket)
    if pd.isna(normalized):
        return None
    return pd.Timestamp(normalized)


def merge_h1_with_live_tail(
    h1_df: pd.DataFrame,
    *,
    live_rows: list[dict[str, Any]] | pd.DataFrame | None = None,
    snapshot: CapitalQuoteSnapshot | dict[str, Any] | None = None,
    market_type: str = MARKET_OVERSEA_FUTURE,
    max_age_seconds: float = 5.0,
    now: Any = None,
) -> tuple[pd.DataFrame, bool]:
    bars = _clean_h1_bars(h1_df)
    used_live = False
    last_csv_date = None
    if not bars.empty:
        last_csv_date = pd.Timestamp(bars["Date"].max())

    if live_rows is not None:
        live_df = live_rows if isinstance(live_rows, pd.DataFrame) else pd.DataFrame(live_rows)
        live_df = _clean_h1_bars(live_df)
        if not live_df.empty:
            if last_csv_date is not None:
                live_df = live_df.loc[live_df["Date"] >= last_csv_date]
            if not live_df.empty:
                bars = pd.concat([bars, live_df], ignore_index=True, sort=False)
                bars = _clean_h1_bars(bars)
                used_live = True

    quote = snapshot if isinstance(snapshot, CapitalQuoteSnapshot) else CapitalQuoteSnapshot.from_dict(snapshot)
    if quote.is_fresh(max_age_seconds=max_age_seconds, now=now):
        bucket = _quote_h1_bucket(quote, market_type)
        if bucket is not None:
            latest_date = pd.Timestamp(bars["Date"].max()) if not bars.empty else None
            if latest_date is None or bucket >= latest_date:
                price = float(quote.price)
                quote_close = quote.close if quote.close is not None and quote.close > 0 else price
                quote_high = quote.high if quote.high is not None and quote.high > 0 else price
                quote_low = quote.low if quote.low is not None and quote.low > 0 else price
                if latest_date is not None and bucket == latest_date:
                    matches = bars.index[bars["Date"] == latest_date].tolist()
                    if matches:
                        row_index = matches[-1]
                        current_high = _optional_float(bars.at[row_index, "High"]) or price
                        current_low = _optional_float(bars.at[row_index, "Low"]) or price
                        bars.at[row_index, "High"] = max(float(current_high), float(quote_high), price)
                        bars.at[row_index, "Low"] = min(float(current_low), float(quote_low), price)
                        bars.at[row_index, "Close"] = float(quote_close)
                        if "Complete" in bars.columns:
                            bars.at[row_index, "Complete"] = False
                        used_live = True
                else:
                    new_row = {
                        "Date": bucket,
                        "Open": price,
                        "High": max(float(quote_high), price),
                        "Low": min(float(quote_low), price),
                        "Close": float(quote_close),
                        "Volume": 0.0,
                        "Complete": False,
                        "Source": quote.source,
                    }
                    bars = pd.concat([bars, pd.DataFrame([new_row])], ignore_index=True, sort=False)
                    bars = _clean_h1_bars(bars)
                    used_live = True

    return _clean_h1_bars(bars), used_live


def apply_smart_exit_quote_source_to_h1(
    h1_df: pd.DataFrame,
    quote_source: Any,
    snapshot: CapitalQuoteSnapshot | dict[str, Any] | None,
    *,
    max_age_seconds: float = 5.0,
    now: Any = None,
) -> tuple[pd.DataFrame, bool, str]:
    source = normalize_smart_exit_quote_source(quote_source)
    if source != SMART_QUOTE_SOURCE_CAPITAL:
        return _clean_h1_bars(h1_df), False, SMART_QUOTE_SOURCE_YAHOO
    bars, used = apply_quote_snapshot_to_h1(
        h1_df,
        snapshot,
        max_age_seconds=max_age_seconds,
        now=now,
    )
    return bars, used, SMART_QUOTE_SOURCE_CAPITAL if used else SMART_QUOTE_SOURCE_YAHOO


def format_timestamp(value: Any) -> str:
    ts = parse_timestamp(value)
    if pd.isna(ts):
        return ""
    return pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def format_number(value: Any) -> str:
    num = _optional_float(value)
    if num is None:
        return ""
    return f"{num:g}"


def _valid_watch_prices(watch: CapitalWatch) -> bool:
    return watch.entry_price > 0 and watch.tp_price > 0 and watch.sl_price > 0 and watch.qty > 0


def smart_exit_requires_market_data(smart_exit: CapitalSmartExit) -> bool:
    return bool(smart_exit.tp_enabled or smart_exit.sl_enabled)


def smart_entry_requires_market_data(smart_entry: CapitalSmartEntry) -> bool:
    return bool(smart_entry.breakout_enabled or smart_entry.breakdown_enabled)


def _valid_smart_exit_config(smart_exit: CapitalSmartExit) -> bool:
    if not _valid_smart_order_active_window(smart_exit):
        return False
    if smart_exit.qty <= 0:
        return False
    if not (smart_exit.tp_enabled or smart_exit.sl_enabled or smart_exit.time_close_enabled):
        return False
    if smart_exit.tp_enabled and (not math.isfinite(smart_exit.tp_price) or smart_exit.tp_price <= 0):
        return False
    if smart_exit.sl_enabled and (not math.isfinite(smart_exit.sl_price) or smart_exit.sl_price <= 0):
        return False
    if smart_exit.time_close_enabled and not normalize_smart_exit_datetime(smart_exit.auto_close_at):
        return False
    if smart_exit.time_close_enabled:
        auto_close_at = normalize_capital_timestamp(smart_exit.auto_close_at)
        active_from = normalize_capital_timestamp(smart_exit.active_from)
        active_until = normalize_capital_timestamp(smart_exit.active_until or smart_exit.stop_at)
        if not pd.isna(active_from) and auto_close_at < active_from:
            return False
        if not pd.isna(active_until) and auto_close_at >= active_until:
            return False
    return True


def _valid_smart_entry_config(smart_entry: CapitalSmartEntry) -> bool:
    if not _valid_smart_order_active_window(smart_entry):
        return False
    if smart_entry.qty <= 0:
        return False
    if not (smart_entry.breakout_enabled or smart_entry.breakdown_enabled):
        return False
    if smart_entry.breakout_enabled and (
        not math.isfinite(float(smart_entry.breakout_price)) or float(smart_entry.breakout_price) <= 0
    ):
        return False
    if smart_entry.breakdown_enabled and (
        not math.isfinite(float(smart_entry.breakdown_price)) or float(smart_entry.breakdown_price) <= 0
    ):
        return False
    return True


def _float_value(value: Any, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return num if pd.notna(num) else default


def _optional_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if pd.notna(num) else None


def _optional_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        num = int(value)
    except (TypeError, ValueError):
        return None
    return num if pd.notna(num) else None


def _int_value(value: Any, default: int) -> int:
    try:
        value = _com_scalar_value(value)
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_smart_exit_interval(value: Any) -> int:
    try:
        seconds = int(float(_com_scalar_value(value)))
    except (TypeError, ValueError):
        seconds = DEFAULT_SMART_EXIT_INTERVAL_SECONDS
    return seconds if seconds in SMART_EXIT_INTERVAL_SECONDS else DEFAULT_SMART_EXIT_INTERVAL_SECONDS


def normalize_smart_exit_quote_source(value: Any) -> str:
    text = str(_com_scalar_value(value) or "").strip().lower()
    aliases = {
        "capital": SMART_QUOTE_SOURCE_CAPITAL,
        "capital quote": SMART_QUOTE_SOURCE_CAPITAL,
        "capital_quote": SMART_QUOTE_SOURCE_CAPITAL,
        "skcom": SMART_QUOTE_SOURCE_CAPITAL,
        "群益": SMART_QUOTE_SOURCE_CAPITAL,
        "群益報價": SMART_QUOTE_SOURCE_CAPITAL,
        "yahoo": SMART_QUOTE_SOURCE_YAHOO,
        "yahoo/h1": SMART_QUOTE_SOURCE_YAHOO,
        "h1": SMART_QUOTE_SOURCE_YAHOO,
        "csv": SMART_QUOTE_SOURCE_YAHOO,
        "futu": SMART_QUOTE_SOURCE_FUTU,
        "futubull": SMART_QUOTE_SOURCE_FUTU,
        "futu/h1": SMART_QUOTE_SOURCE_FUTU,
        "富途": SMART_QUOTE_SOURCE_FUTU,
        "富途牛牛": SMART_QUOTE_SOURCE_FUTU,
        "富途牛牛/h1": SMART_QUOTE_SOURCE_FUTU,
    }
    return aliases.get(text, SMART_QUOTE_SOURCE_CAPITAL)


def normalize_smart_exit_datetime(value: Any) -> str:
    scalar = _com_scalar_value(value)
    if scalar is None or scalar == "":
        return ""
    if isinstance(scalar, str):
        text = scalar.strip()
        if not text or ":" not in text:
            return ""
    ts = normalize_capital_timestamp(scalar)
    if pd.isna(ts):
        return ""
    return pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _scaled_quote_value(value: Any, decimal: Any = 0) -> float | None:
    num = _optional_float(value)
    if num is None:
        return None
    places = max(0, _int_value(decimal, 0))
    if places:
        return num / float(10 ** places)
    return num


def _bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on", "enabled"}


__all__ = [
    "BrokerAdapter",
    "CAPITAL_ACCOUNT_TIMEOUT_SECONDS",
    "CAPITAL_AUTHORITY_FORMAL",
    "CAPITAL_EXCHANGE_OPTIONS_BY_PRODUCT",
    "CAPITAL_MICRO_PRODUCT_BY_SIGNAL_PRODUCT",
    "CAPITAL_MICRO_ROOT_BY_SIGNAL_ROOT",
    "CAPITAL_PRODUCT_DISPLAY_NAMES",
    "CAPITAL_SIGNAL_PRODUCT_BY_PRODUCT",
    "CAPITAL_SIGNAL_ROOT_BY_ROOT",
    "CAPITAL_OS_QUOTE_READY_CODE",
    "CAPITAL_QUOTE_PERMISSION_CODE",
    "CAPITAL_QUOTE_READY_CODE",
    "CAPITAL_QUOTE_READY_TIMEOUT_SECONDS",
    "CAPITAL_QUOTE_RETRY_COOLDOWN_SECONDS",
    "CAPITAL_RETURN_CODE_HINTS",
    "CapitalAccount",
    "CapitalAccountSnapshotResult",
    "CapitalActiveOrderRow",
    "CapitalCertResult",
    "CapitalLoginResult",
    "CapitalOrderRequest",
    "CapitalOrderResult",
    "CapitalPositionRow",
    "CapitalProductConfig",
    "CapitalQuoteCandidate",
    "CapitalQuoteDiscoveryResult",
    "CapitalQuoteProbeResult",
    "CapitalQuoteSnapshot",
    "CapitalSmartEntry",
    "CapitalSmartEntryEvent",
    "CapitalSmartEvaluationAudit",
    "CapitalSmartOrderBase",
    "CapitalSmartExit",
    "CapitalSmartExitEvent",
    "CapitalSkcomBroker",
    "CapitalSkcomSession",
    "CapitalWatch",
    "build_capital_os_quote_candidates",
    "capital_domestic_h1_bucket",
    "capital_product_display_name",
    "capital_signal_product_name",
    "capital_signal_root",
    "DEFAULT_CAPITAL_API_ROOT",
    "DEFAULT_CAPITAL_FUTURES_PRODUCTS",
    "DEFAULT_CAPITAL_EXCHANGE",
    "DEFAULT_CAPITAL_H1_PRODUCT",
    "DEFAULT_CAPITAL_MARKET_TYPE",
    "DEFAULT_CAPITAL_PRODUCT_NAME",
    "DEFAULT_CAPITAL_SYMBOL",
    "DEFAULT_FUTU_OPEND_HOST",
    "DEFAULT_FUTU_OPEND_PORT",
    "DEFAULT_SMART_EXIT_INTERVAL_SECONDS",
    "DISABLED_CAPITAL_PRODUCT_KEYS",
    "CAPITAL_FLOW_EVENT_COLUMNS",
    "CAPITAL_FLOW_EVENTS_FILENAME",
    "LIVE_ORDER_COLUMNS",
    "MARKET_DOMESTIC_FUTURE",
    "MARKET_OVERSEA_FUTURE",
    "PAPER_TRADE_COLUMNS",
    "PRICE_TYPE_LMT",
    "PRICE_TYPE_MKT",
    "PaperBroker",
    "LATEST_H1_COLUMNS",
    "ReadinessReport",
    "SMART_EXIT_EVENT_COLUMNS",
    "SMART_ENTRY_EVENT_COLUMNS",
    "SMART_ORDER_AUDIT_EVENT_COLUMNS",
    "SMART_ORDER_H1_AUDIT_COLUMNS",
    "SMART_ORDER_H1K_COLUMNS",
    "SMART_ENTRY_EVENTS_FILENAME",
    "SMART_ENTRY_TRIGGER_BREAKDOWN",
    "SMART_ENTRY_TRIGGER_BREAKOUT",
    "SMART_STATUS_ARMED",
    "SMART_STATUS_CLOSED",
    "SMART_STATUS_ERROR",
    "SMART_STATUS_EXPIRED",
    "SMART_STATUS_IDLE",
    "SMART_STATUS_TRIGGERED",
    "SMART_EXIT_INTERVAL_SECONDS",
    "SMART_QUOTE_SOURCE_CAPITAL",
    "SMART_QUOTE_SOURCE_FUTU",
    "SMART_QUOTE_SOURCE_YAHOO",
    "SMART_QUOTE_FUTURE_TOLERANCE_SECONDS",
    "SMART_QUOTE_SOURCES",
    "parse_capital_os_product_detail",
    "split_capital_os_order_symbol",
    "SMART_TRIGGER_TIME_CLOSE",
    "SMART_TRIGGER_TIME_EXPIRED",
    "SMART_TIME_WINDOW_ACTIVE",
    "SMART_TIME_WINDOW_BEFORE",
    "SMART_TIME_WINDOW_EXPIRED",
    "STATUS_CLOSED",
    "STATUS_DISABLED",
    "STATUS_ERROR",
    "STATUS_OPEN",
    "STATUS_WATCHING",
    "SIDE_LONG",
    "SIDE_SHORT",
    "WatchConfig",
    "VIRTUAL_ORDER_COLUMNS",
    "VIRTUAL_SMART_EXIT_EVENT_COLUMNS",
    "append_live_order",
    "append_capital_flow_event",
    "append_capital_order_flow_event",
    "append_paper_trades",
    "append_smart_entry_events",
    "append_smart_exit_events",
    "append_smart_order_audit_event",
    "append_smart_order_h1_audit",
    "append_virtual_order",
    "append_virtual_smart_exit_event",
    "apply_quote_snapshot_to_h1",
    "apply_smart_exit_quote_source_to_h1",
    "build_capital_os_example_quote_candidates",
    "build_capital_quote_candidates",
    "build_capital_reference_domestic_quote_candidates",
    "build_smart_entry_order",
    "build_smart_entry_evaluation_audit",
    "build_smart_exit_evaluation_audit",
    "build_smart_exit_close_order",
    "capital_h1k_dir",
    "capital_h1k_path",
    "capital_flow_events_path",
    "capital_log_dir",
    "capital_log_path",
    "capital_exchange_options",
    "capital_order_dir",
    "capital_return_code_message",
    "capital_skcom_tester_path",
    "capital_yearmonth_options",
    "check_capital_api_readiness",
    "completed_h1_bars",
    "default_capital_products",
    "display_side",
    "evaluate_capital_smart_entry",
    "evaluate_capital_smart_exit",
    "expire_capital_smart_order",
    "evaluate_product_watches",
    "evaluate_watch",
    "format_number",
    "format_timestamp",
    "h1_chart_rows",
    "is_disabled_capital_product",
    "latest_completed_bar_time",
    "latest_completed_bar_snapshot",
    "latest_h1_rows_for_watches",
    "load_capital_h1k",
    "load_capital_flow_events",
    "load_live_orders",
    "load_paper_trades",
    "load_smart_order_audit_events",
    "load_smart_order_h1_audit",
    "load_watch_config",
    "login_capital_accounts",
    "live_orders_path",
    "mask_capital_identifier",
    "merge_h1_with_live_tail",
    "merge_default_capital_products",
    "new_smart_exit_id",
    "new_watch_id",
    "normalize_capital_h1_dates",
    "normalize_capital_timestamp",
    "normalize_smart_audit_kind",
    "normalize_smart_exit_interval",
    "normalize_smart_exit_quote_source",
    "normalize_smart_exit_datetime",
    "smart_order_active_window_state",
    "paper_trades_path",
    "parse_capital_account_payload",
    "parse_capital_active_order_report",
    "parse_capital_reply_active_orders",
    "parse_capital_quote_catalog_rows",
    "parse_capital_position_segments",
    "safe_capital_product_filename",
    "save_capital_h1k",
    "save_watch_config",
    "seconds_until_next_h1_close",
    "smart_entry_activation_last_checked_bar",
    "smart_entry_events_path",
    "smart_entry_requires_market_data",
    "smart_order_activation_last_checked_bar",
    "smart_order_audit_dir",
    "smart_order_audit_metadata_path",
    "smart_order_audit_root",
    "smart_order_event_audit_path",
    "smart_order_h1_audit_path",
    "smart_order_h1_audit_rows",
    "smart_order_quote_wait_audit_row",
    "smart_exit_requires_market_data",
    "smart_exit_events_path",
    "validate_capital_order_request",
    "validate_virtual_order_request",
    "initialize_smart_order_audit",
    "initialize_smart_order_h1k",
    "list_smart_order_audits",
    "load_smart_order_h1k",
    "save_smart_order_h1k",
    "smart_order_h1k_dir",
    "smart_order_h1k_path",
    "smart_order_h1k_root",
    "update_smart_order_h1k_from_quote",
    "virtual_orders_path",
    "virtual_smart_exit_events_path",
    "watch_config_path",
    "watch_gap_values",
    "write_capital_file_log",
]
