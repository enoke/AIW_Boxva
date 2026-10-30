from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import date
from html import escape
import json
from pathlib import Path
import re
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SOURCE_PATH = ROOT / "kline_gui.py"
DOCS_DIR = ROOT / "docs"

EXPECTED_METRICS = {
    "callables": 1111,
    "KlineGui_methods": 1039,
    "bind": 70,
    "mpl_connect": 28,
    "submit": 39,
    "after": 101,
}

LOCAL_MODULE_ALIASES = {
    "dts": "Box.Day_trade_strategy",
    "ku": "kline_data_updater",
    "kv": "kline_viewer",
    "mmd": "margin_maintenance_data",
    "rec": "recent_entry_correlation",
    "res": "recent_entry_scan",
    "so": "strategy_overlay",
    "em": "entry_modes",
    "cpp": "cloud_portable_packager",
    "ctm": "capital_trading_monitor",
}

GROUP_ORDER = [
    "App Shell",
    "Chart",
    "融資",
    "Strategy Help",
    "當日交易",
    "BOX",
    "OPT",
    "Recent Entries",
    "Correlation",
    "Trades",
    "群益",
    "Portable",
    "共用與 Provider",
]

GROUP_DESCRIPTIONS = {
    "App Shell": "主視窗、Notebook、共用生命週期與關閉流程。",
    "Chart": "主 Chart TAB 的 CSV、BOX、策略 overlay、繪圖與互動。",
    "融資": "市場融資維持率、個股融資資料與圖表。",
    "Strategy Help": "策略說明、參數摘要與說明畫面。",
    "當日交易": "H1K 載入、事件分析、交易明細與相關設定。",
    "BOX": "BOX 區間診斷、繪圖互動與箱體策略回測。",
    "OPT": "最佳化工作、結果瀏覽與 OPT MAX。",
    "Recent Entries": "近期進場掃描與結果呈現。",
    "Correlation": "策略相關性、重疊交易與同商品分析。",
    "Trades": "交易彙整、篩選與匯出。",
    "群益": "SKCOM 登入、報價、下單、智慧單與相關圖表。",
    "Portable": "可攜式封裝、上傳與背景工作。",
    "共用與 Provider": "模組層 helper、報價 provider 與跨功能工具。",
}

PURPOSE_OVERRIDES = {
    "KlineGui._build_notebook_widgets": "建立主 Notebook、13 個主 TAB，並呼叫各功能頁 builder。",
    "KlineGui._build_chart_tab": "建立主 Chart TAB 的查詢控制、策略控制、Matplotlib 畫布與互動事件。",
    "KlineGui.update_chart": "讀取 Chart 查詢條件與本機 CSV，準備繪圖資料、BOX 與策略 overlay。",
    "KlineGui.redraw": "依目前 Chart state 重建 K 棒、BOX、均線、策略、成交量與座標軸。",
    "KlineGui.start_update_all_k": "將全部 K 線更新工作提交到背景 executor。",
    "KlineGui.poll_kline_update": "由 Tk after 輪詢 K 線更新進度與完成結果。",
    "KlineGui.schedule_strategy_load": "依策略、商品與參數建立 cache key，安排缺少的策略 overlay 背景工作。",
    "KlineGui.poll_strategy_load": "輪詢策略 overlay future，忽略過期 request 並更新畫面。",
    "KlineGui._build_box_interval_tab": "建立獨立 BOX 區間測試的資料、時段、圖表、回測與結果控制。",
    "KlineGui.run_box_interval_diagnostic": "使用 BOX TAB 自己的 H1K 與參數計算區間診斷。",
    "KlineGui.run_box_interval_backtest": "以已完成 BOX 的支撐壓力執行下一交易時段回測。",
    "KlineGui._build_capital_tab": "建立群益功能 Notebook 與登入、診斷、下單、智慧單等子頁。",
    "KlineGui.on_close": "取消排程、停止背景工作、關閉外部 session 並銷毀 GUI。",
    "main": "建立並啟動 KlineGui Tk 主事件迴圈。",
}

MUTATING_METHODS = {
    "add",
    "append",
    "clear",
    "configure",
    "config",
    "delete",
    "destroy",
    "extend",
    "grid",
    "grid_remove",
    "insert",
    "pack",
    "place",
    "pop",
    "put",
    "remove",
    "set",
    "state",
    "update",
    "write",
}

RESOURCE_RE = re.compile(
    r"(?:\.csv|\.json|\.txt|\.dbn|\.dll|data_S|future_data|capital/|capital\\|BoxInterval_para|DayTrade_para)",
    re.IGNORECASE,
)


@dataclass
class ParameterInfo:
    name: str
    kind: str
    annotation: str
    default: str
    purpose: str


@dataclass
class Edge:
    target: str
    expression: str
    line: int
    kind: str
    detail: str = ""


@dataclass
class CallableInfo:
    id: str
    name: str
    owner: str
    group: str
    subgroup: str
    line: int
    end_line: int
    signature: str
    return_annotation: str
    purpose: str
    definition_status: str = "active"
    parameters: list[ParameterInfo] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)
    mutates: list[str] = field(default_factory=list)
    calls: list[Edge] = field(default_factory=list)
    called_by: list[Edge] = field(default_factory=list)
    callbacks: list[Edge] = field(default_factory=list)
    callback_sources: list[Edge] = field(default_factory=list)
    external_calls: list[str] = field(default_factory=list)
    object_calls: list[str] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)
    dynamic_call_count: int = 0


def compact(text: str, limit: int = 220) -> str:
    value = " ".join(text.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def unparse(node: ast.AST | None, default: str = "") -> str:
    if node is None:
        return default
    try:
        return compact(ast.unparse(node))
    except Exception:
        return default


def source_segment(source: str, node: ast.AST, limit: int = 220) -> str:
    # ast.get_source_segment repeatedly splits the 31k-line source and makes a
    # whole-file scan needlessly expensive. ast.unparse preserves the call and
    # argument relationship needed by the documentation.
    del source
    return compact(unparse(node), limit)


def dotted_name(node: ast.AST) -> str:
    parts: list[str] = []
    cursor: ast.AST | None = node
    while isinstance(cursor, ast.Attribute):
        parts.append(cursor.attr)
        cursor = cursor.value
    if isinstance(cursor, ast.Name):
        parts.append(cursor.id)
        return ".".join(reversed(parts))
    return ""


def self_root_attribute(node: ast.AST) -> str:
    cursor: ast.AST | None = node
    last = ""
    while isinstance(cursor, ast.Attribute):
        last = cursor.attr
        cursor = cursor.value
    return last if isinstance(cursor, ast.Name) and cursor.id == "self" else ""


def function_nodes(tree: ast.Module) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    result: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result.append(("", node))
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    result.append((node.name, child))
    return result


def positional_defaults(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.AST]:
    positional = [*node.args.posonlyargs, *node.args.args]
    offset = len(positional) - len(node.args.defaults)
    return {positional[offset + i].arg: value for i, value in enumerate(node.args.defaults)}


def parameter_purpose(name: str, annotation: str) -> str:
    clean = name.lstrip("_").lower()
    exact = {
        "self": "目前 class instance，提供共享狀態與其他方法。",
        "cls": "目前 class，本方法以 class 層級操作。",
        "parent": "承載此 UI 區塊的 Tkinter 父容器。",
        "event": "Tkinter 或 Matplotlib 傳入的事件物件。",
        "request_id": "背景工作的世代編號，用來忽略過期結果。",
        "future": "背景 executor 回傳的 Future。",
        "running": "控制功能是否處於執行中的布林狀態。",
        "callback": "工作完成或事件發生後呼叫的 callback。",
        "product": "GUI 商品名稱或商品設定鍵。",
        "symbol": "資料源、報價或交易使用的商品代碼。",
        "strategy": "策略名稱或策略識別值。",
        "config": "功能設定物件或設定字典。",
        "cfg": "功能設定字典。",
        "path": "要讀取或寫入的檔案路徑。",
        "row": "目前處理的資料列或 Treeview row。",
        "index": "資料列、箱體或選項索引。",
        "idx": "資料列或繪圖位置索引。",
        "value": "要解析、格式化、比較或轉交的輸入值。",
        "ax": "Matplotlib 繪圖座標軸。",
        "dates": "繪圖資料對應的日期時間序列。",
        "left": "目前視窗或資料範圍的左界。",
        "right": "目前視窗或資料範圍的右界。",
    }
    if clean in exact:
        return exact[clean]
    if clean.startswith("start"):
        return "查詢、交易時段或可視範圍的開始值。"
    if clean.startswith("end"):
        return "查詢、交易時段或可視範圍的結束值。"
    if clean.endswith("_df") or clean in {"df", "h1", "trades", "ranges", "events"}:
        return "供計算、篩選或繪圖使用的 pandas 資料。"
    if "date" in clean or "time" in clean:
        return "日期、時間或時段邊界值。"
    if "price" in clean or "level" in clean:
        return "價格或圖表水平價位。"
    if "account" in clean:
        return "群益帳號或帳號識別資料。"
    if "order" in clean:
        return "下單請求、委託資料或其識別值。"
    if "entry" in clean:
        return "進場規則、進場資料或進場設定。"
    if "exit" in clean:
        return "出場規則、出場資料或出場設定。"
    if "width" in clean or "height" in clean or "size" in clean:
        return "UI 或圖表元素使用的尺寸。"
    if clean.startswith(("show", "use", "enable", "force", "prefer", "allow")):
        return "控制此行為是否啟用的旗標。"
    if "type" in annotation.lower():
        return f"型別為 `{annotation}` 的函式輸入。"
    return f"傳入 `{name}`，供函式內部運算或轉交下游呼叫。"


def parameters_for(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ParameterInfo]:
    defaults = positional_defaults(node)
    result: list[ParameterInfo] = []
    positional = [(arg, "positional-only") for arg in node.args.posonlyargs]
    positional += [(arg, "positional") for arg in node.args.args]
    for arg, kind in positional:
        annotation = unparse(arg.annotation, "未標註")
        result.append(
            ParameterInfo(
                arg.arg,
                kind,
                annotation,
                unparse(defaults.get(arg.arg), "必填"),
                parameter_purpose(arg.arg, annotation),
            )
        )
    if node.args.vararg:
        arg = node.args.vararg
        annotation = unparse(arg.annotation, "未標註")
        result.append(ParameterInfo(arg.arg, "*args", annotation, "可省略", parameter_purpose(arg.arg, annotation)))
    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        annotation = unparse(arg.annotation, "未標註")
        result.append(
            ParameterInfo(
                arg.arg,
                "keyword-only",
                annotation,
                unparse(default, "必填"),
                parameter_purpose(arg.arg, annotation),
            )
        )
    if node.args.kwarg:
        arg = node.args.kwarg
        annotation = unparse(arg.annotation, "未標註")
        result.append(ParameterInfo(arg.arg, "**kwargs", annotation, "可省略", parameter_purpose(arg.arg, annotation)))
    return result


def infer_purpose(info_id: str, owner: str, name: str, docstring: str, group: str) -> str:
    if info_id in PURPOSE_OVERRIDES:
        return PURPOSE_OVERRIDES[info_id]
    if docstring:
        return compact(docstring.splitlines()[0], 260)
    if name == "__init__":
        return f"初始化 `{owner}` 的狀態、依賴與必要資源。"
    action_map = [
        ("_build_", "建立"),
        ("build_", "建立"),
        ("_load_", "載入"),
        ("load_", "載入"),
        ("read_", "讀取"),
        ("write_", "寫入"),
        ("save_", "儲存"),
        ("export_", "匯出"),
        ("start_", "啟動"),
        ("stop_", "停止"),
        ("schedule_", "安排"),
        ("poll_", "輪詢"),
        ("run_", "執行"),
        ("redraw_", "重畫"),
        ("redraw", "重畫"),
        ("refresh_", "刷新"),
        ("update_", "更新"),
        ("on_", "處理事件"),
        ("handle_", "處理"),
        ("format_", "格式化"),
        ("_format_", "格式化"),
        ("parse_", "解析"),
        ("normalize_", "正規化"),
        ("validate_", "驗證"),
        ("ensure_", "確認並準備"),
        ("_ensure_", "確認並準備"),
        ("sync_", "同步"),
        ("_sync_", "同步"),
        ("apply_", "套用"),
        ("collect_", "收集"),
        ("calculate_", "計算"),
        ("compute_", "計算"),
        ("filter_", "篩選"),
        ("resolve_", "解析"),
        ("current_", "取得目前"),
        ("get_", "取得"),
        ("set_", "設定"),
        ("clear_", "清除"),
        ("reset_", "重設"),
        ("hide_", "隱藏"),
        ("show_", "顯示"),
        ("open_", "開啟"),
        ("close_", "關閉"),
        ("is_", "判斷"),
        ("has_", "判斷是否具有"),
    ]
    clean = name.lstrip("_")
    for prefix, action in action_map:
        if name.startswith(prefix) or clean.startswith(prefix.lstrip("_")):
            subject = clean[len(prefix.lstrip("_")) :].replace("_", " ").strip() or clean.replace("_", " ")
            return f"{action} `{subject}`，服務於「{group}」子系統。"
    return f"處理 `{name}` 對應的「{group}」子系統內部工作。"


def chart_reachable(methods: dict[str, ast.AST]) -> set[str]:
    roots = {
        "_build_chart_tab",
        "update_chart",
        "_load_boxes",
        "schedule_strategy_load",
        "poll_strategy_load",
        "redraw",
        "_set_x_limits",
        "on_view_slider",
        "on_mouse_move",
        "on_scroll",
        "reset_view",
        "start_update_all_k",
        "poll_kline_update",
    }
    calls: dict[str, set[str]] = defaultdict(set)
    for name, node in methods.items():
        for child in ast.walk(node):
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and isinstance(child.func.value, ast.Name)
                and child.func.value.id == "self"
            ):
                calls[name].add(child.func.attr)
    seen: set[str] = set()
    queue = deque(roots)
    while queue:
        name = queue.popleft()
        if name in seen or name not in methods:
            continue
        seen.add(name)
        queue.extend(calls[name] - seen)
    return seen


def classify_group(owner: str, name: str, line: int, chart_methods: set[str]) -> tuple[str, str]:
    lower = name.lower()
    if owner in {"CapitalTickQuoteProvider", "YahooH1QuoteProvider", "FutuOpenDQuoteSession", "FutuOpenDQuoteProvider"}:
        return "群益", "Provider 與外部報價"
    if owner == "StrategyParamEditor":
        return "Chart", "策略參數編輯器"
    if owner == "KlineGui" and name in chart_methods:
        return "Chart", "主 Chart"
    if "margin" in lower or 2809 <= line < 4223:
        return "融資", "融資資料與圖表"
    if "strategy_help" in lower or 4223 <= line < 4598:
        return "Strategy Help", "策略說明"
    if "box_interval" in lower:
        return "BOX", "BOX 區間測試"
    if "day_trade" in lower or 4598 <= line < 5155 or 7646 <= line < 10312:
        return "當日交易", "當日交易"
    if re.search(r"(^|_)opt($|_)", lower) or 10312 <= line < 11130:
        return "OPT", "最佳化"
    if "recent" in lower or 11130 <= line < 11323:
        return "Recent Entries", "近期進場"
    if "correlation" in lower or "overlap" in lower or 11323 <= line < 11674:
        return "Correlation", "相關性與重疊"
    if 11674 <= line < 11770 or lower.startswith(("trade_", "_trade_")):
        return "Trades", "交易彙整"
    if owner == "KlineGui" and (11770 <= line < 23376 or any(token in lower for token in ("capital", "smart_", "virtual_", "quote_", "futu_", "paper_"))):
        if "smart_exit" in lower:
            subgroup = "智慧出場"
        elif "smart_entry" in lower:
            subgroup = "智慧進場"
        elif "smart" in lower and "chart" in lower:
            subgroup = "智慧單圖表"
        elif "smart_quote" in lower or "quote_book" in lower:
            subgroup = "智慧報價清單"
        elif "diagnos" in lower:
            subgroup = "報價診斷"
        elif "virtual" in lower:
            subgroup = "虛擬單"
        elif "manual" in lower or "live_order" in lower:
            subgroup = "手動下單"
        elif "login" in lower or "cert" in lower:
            subgroup = "登入與憑證"
        else:
            subgroup = "群益共用"
        return "群益", subgroup
    if "portable" in lower or 23376 <= line < 23522:
        return "Portable", "Portable"
    if owner == "KlineGui" and line < 2657:
        return "App Shell", "視窗與 Notebook"
    if owner == "KlineGui" and line >= 31189:
        return "App Shell", "生命週期"
    return "共用與 Provider", "模組 helper"


def signature_for(owner: str, node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    name = f"{owner}.{node.name}" if owner else node.name
    returns = f" -> {unparse(node.returns)}" if node.returns else ""
    return f"{prefix} {name}({unparse(node.args)}){returns}"


class Analyzer:
    def __init__(self, source_path: Path):
        self.source_path = source_path
        self.source = source_path.read_text(encoding="utf-8-sig")
        self.tree = ast.parse(self.source)
        self.nodes = function_nodes(self.tree)
        definition_counts = Counter((owner, node.name) for owner, node in self.nodes)
        self.callable_nodes: dict[str, tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        self.effective_ids: dict[tuple[str, str], str] = {}
        for owner, node in self.nodes:
            base_id = f"{owner}.{node.name}" if owner else node.name
            info_id = f"{base_id}@L{node.lineno}" if definition_counts[(owner, node.name)] > 1 else base_id
            self.callable_nodes[info_id] = (owner, node)
            self.effective_ids[(owner, node.name)] = info_id
        self.definition_counts = definition_counts
        self.class_methods: dict[str, set[str]] = defaultdict(set)
        for info_id, (owner, node) in self.callable_nodes.items():
            if owner:
                self.class_methods[owner].add(node.name)
        self.module_functions = {node.name for owner, node in self.nodes if not owner}
        self.import_aliases = self._import_aliases()
        kline_methods = {
            node.name: node
            for owner, node in self.nodes
            if owner == "KlineGui"
        }
        self.chart_methods = chart_reachable(kline_methods)
        self.metrics = self._metrics()

    def _import_aliases(self) -> dict[str, str]:
        aliases: dict[str, str] = {}
        for node in self.tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    aliases[alias.asname or alias.name.split(".")[0]] = alias.name
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        return aliases

    def _metrics(self) -> dict[str, int]:
        metrics = {
            "callables": len(self.nodes),
            "KlineGui_methods": sum(1 for owner, _node in self.nodes if owner == "KlineGui"),
            "module_functions": len(self.module_functions),
            "shadowed_definitions": sum(count - 1 for count in self.definition_counts.values() if count > 1),
        }
        for method in ("bind", "mpl_connect", "submit", "after"):
            metrics[method] = sum(
                1
                for node in ast.walk(self.tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == method
            )
        attrs: set[str] = set()
        for owner, node in self.nodes:
            if owner != "KlineGui":
                continue
            for child in ast.walk(node):
                if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name) and child.value.id == "self":
                    attrs.add(child.attr)
        metrics["self_attributes"] = len(attrs)
        return metrics

    def resolve_reference(self, owner: str, node: ast.AST) -> str:
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in {"self", "cls"}:
                return self.effective_ids.get((owner, node.attr), "")
            dotted = dotted_name(node)
            if "." in dotted:
                dotted_owner, dotted_method = dotted.rsplit(".", 1)
                return self.effective_ids.get((dotted_owner, dotted_method), "")
            return self.effective_ids.get(("", dotted), "")
        if isinstance(node, ast.Name):
            if node.id in self.module_functions:
                return self.effective_ids.get(("", node.id), "")
            return self.effective_ids.get((owner, node.id), "")
        return ""

    def analyze(self) -> list[CallableInfo]:
        infos: dict[str, CallableInfo] = {}
        for info_id, (owner, node) in self.callable_nodes.items():
            group, subgroup = classify_group(owner, node.name, node.lineno, self.chart_methods)
            is_effective = self.effective_ids[(owner, node.name)] == info_id
            status = "active" if is_effective else "shadowed_by_later_definition"
            purpose = infer_purpose(
                info_id,
                owner or "module",
                node.name,
                ast.get_docstring(node) or "",
                group,
            )
            if not is_effective:
                purpose = f"此定義會被同名的後續定義覆蓋；原始用途為：{purpose}"
            infos[info_id] = CallableInfo(
                id=info_id,
                name=node.name,
                owner=owner or "module",
                group=group,
                subgroup=subgroup,
                line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                signature=signature_for(owner, node),
                return_annotation=unparse(node.returns, "未標註"),
                purpose=purpose,
                definition_status=status,
                parameters=parameters_for(node),
            )

        for info_id, (owner, node) in self.callable_nodes.items():
            info = infos[info_id]
            reads: set[str] = set()
            writes: set[str] = set()
            mutates: set[str] = set()
            external: set[str] = set()
            object_calls: set[str] = set()
            resources: set[str] = set()
            direct_edges: list[Edge] = []
            callback_edges: list[Edge] = []
            dynamic_count = 0

            for child in ast.walk(node):
                if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name) and child.value.id == "self":
                    if isinstance(child.ctx, ast.Store):
                        writes.add(child.attr)
                    elif isinstance(child.ctx, ast.Load):
                        reads.add(child.attr)
                elif isinstance(child, ast.Constant) and isinstance(child.value, str) and RESOURCE_RE.search(child.value):
                    resources.add(compact(child.value, 140))

                if not isinstance(child, ast.Call):
                    continue

                target = self.resolve_reference(owner, child.func)
                if target and target != info_id:
                    direct_edges.append(
                        Edge(target, source_segment(self.source, child), child.lineno, "direct")
                    )
                elif isinstance(child.func, ast.Attribute):
                    dotted = dotted_name(child.func)
                    root = dotted.split(".", 1)[0] if dotted else ""
                    if root in self.import_aliases:
                        external.add(source_segment(self.source, child))
                    elif dotted.startswith("self.") and dotted.count(".") >= 2:
                        object_calls.add(source_segment(self.source, child))
                    elif not dotted:
                        dynamic_count += 1
                elif isinstance(child.func, ast.Name):
                    if child.func.id in {"getattr", "setattr", "callable"}:
                        dynamic_count += 1

                if isinstance(child.func, ast.Attribute):
                    root_attr = self_root_attribute(child.func.value)
                    if root_attr and child.func.attr in MUTATING_METHODS:
                        mutates.add(root_attr)

                callback_edges.extend(self._callback_edges(owner, child))

            info.reads = sorted(reads - writes)
            info.writes = sorted(writes)
            info.mutates = sorted(mutates)
            info.external_calls = sorted(external)
            info.object_calls = sorted(object_calls)
            info.resources = sorted(resources)
            info.dynamic_call_count = dynamic_count
            info.calls = self._dedupe_edges(direct_edges)
            info.callbacks = self._dedupe_edges(callback_edges)

        for caller in infos.values():
            for edge in caller.calls:
                if edge.target in infos:
                    infos[edge.target].called_by.append(
                        Edge(caller.id, edge.expression, edge.line, edge.kind, edge.detail)
                    )
            for edge in caller.callbacks:
                if edge.target in infos:
                    infos[edge.target].callback_sources.append(
                        Edge(caller.id, edge.expression, edge.line, edge.kind, edge.detail)
                    )

        for info in infos.values():
            info.called_by = self._dedupe_edges(info.called_by)
            info.callback_sources = self._dedupe_edges(info.callback_sources)
        return sorted(infos.values(), key=lambda item: (GROUP_ORDER.index(item.group), item.line, item.id))

    def _callback_edges(self, owner: str, call: ast.Call) -> list[Edge]:
        edges: list[Edge] = []
        attr = call.func.attr if isinstance(call.func, ast.Attribute) else ""

        def add(ref: ast.AST, kind: str, detail: str = "") -> None:
            targets: list[str] = []
            target = self.resolve_reference(owner, ref)
            if target:
                targets.append(target)
            elif isinstance(ref, ast.Lambda):
                for nested in ast.walk(ref.body):
                    if isinstance(nested, ast.Call):
                        nested_target = self.resolve_reference(owner, nested.func)
                        if nested_target:
                            targets.append(nested_target)
            elif isinstance(ref, ast.Call) and ref.args:
                # Supports callback wrappers such as partial(self.method, ...).
                wrapped_target = self.resolve_reference(owner, ref.args[0])
                if wrapped_target:
                    targets.append(wrapped_target)
            for resolved_target in dict.fromkeys(targets):
                edges.append(
                    Edge(
                        resolved_target,
                        source_segment(self.source, call),
                        call.lineno,
                        kind,
                        compact(detail, 100),
                    )
                )

        if attr in {"bind", "mpl_connect", "trace_add", "protocol"} and len(call.args) >= 2:
            add(call.args[1], attr, unparse(call.args[0]))
        elif attr == "after" and len(call.args) >= 2:
            add(call.args[1], "after", unparse(call.args[0]))
        elif attr == "submit" and call.args:
            add(call.args[0], "executor", "")

        for keyword in call.keywords:
            if keyword.arg in {"command", "postcommand", "validatecommand"}:
                add(keyword.value, "tk-command", keyword.arg)
        return edges

    @staticmethod
    def _dedupe_edges(edges: list[Edge]) -> list[Edge]:
        seen: set[tuple[str, str, int, str, str]] = set()
        result: list[Edge] = []
        for edge in edges:
            key = (edge.target, edge.expression, edge.line, edge.kind, edge.detail)
            if key not in seen:
                seen.add(key)
                result.append(edge)
        return sorted(result, key=lambda edge: (edge.line, edge.target, edge.kind))


def md_code(value: str) -> str:
    return f"`{value.replace('`', 'ˋ')}`"


def md_list(values: list[str], empty: str = "無") -> str:
    if not values:
        return empty
    return "<br>".join(md_code(value) for value in values)


def edge_md(edges: list[Edge]) -> str:
    if not edges:
        return "無"
    return "<br>".join(
        f"{md_code(edge.target)} ← {md_code(edge.expression)} "
        f"([L{edge.line}](../kline_gui.py#L{edge.line}), {edge.kind}"
        f"{', ' + edge.detail if edge.detail else ''})"
        for edge in edges
    )


def state_index(infos: list[CallableInfo]) -> list[dict[str, Any]]:
    rows: dict[str, dict[str, set[str]]] = defaultdict(lambda: {"readers": set(), "writers": set(), "mutators": set()})
    for info in infos:
        if info.owner != "KlineGui":
            continue
        for name in info.reads:
            rows[name]["readers"].add(info.id)
        for name in info.writes:
            rows[name]["writers"].add(info.id)
        for name in info.mutates:
            rows[name]["mutators"].add(info.id)
    return [
        {
            "name": name,
            "readers": sorted(values["readers"]),
            "writers": sorted(values["writers"]),
            "mutators": sorted(values["mutators"]),
        }
        for name, values in sorted(rows.items())
    ]


def render_function_markdown(infos: list[CallableInfo], metrics: dict[str, int]) -> str:
    groups = Counter(info.group for info in infos)
    states = state_index(infos)
    lines = [
        "# `kline_gui.py` 完整函式與參數索引",
        "",
        f"> 產生日期：{date.today().isoformat()}。本文件由 "
        "[`tools/generate_kline_gui_architecture.py`](../tools/generate_kline_gui_architecture.py) "
        "依目前原始碼產生。",
        "",
        "返回：[總架構](kline_gui_architecture.md)｜[Chart 專用架構](kline_gui_chart_architecture.md)｜"
        "[互動函式瀏覽器](kline_gui_function_reference.html)",
        "",
        "## 閱讀方式",
        "",
        "- `直接呼叫`：函式執行時同步呼叫另一函式。",
        "- `callback`：Tk command/bind、Matplotlib event、`after()` 或 executor 之後才觸發。",
        "- `reads/writes/mutates`：分別代表讀取、重新指派及就地修改 `self.*` 狀態。",
        "- `動態呼叫` 無法由 AST 完整解析時會保留數量，不猜測不存在的關係。",
        "",
        "## 快照統計",
        "",
        "| 項目 | 數量 |",
        "|---|---:|",
        f"| 全部 callable | {metrics['callables']:,} |",
        f"| `KlineGui` 方法 | {metrics['KlineGui_methods']:,} |",
        f"| 模組函式 | {metrics['module_functions']:,} |",
        f"| 被後續同名定義覆蓋 | {metrics['shadowed_definitions']:,} |",
        f"| `self.*` 狀態 | {metrics['self_attributes']:,} |",
        f"| Tk `bind()` | {metrics['bind']:,} |",
        f"| Matplotlib `mpl_connect()` | {metrics['mpl_connect']:,} |",
        f"| executor `submit()` | {metrics['submit']:,} |",
        f"| Tk `after()` | {metrics['after']:,} |",
        "",
        "## 子系統索引",
        "",
        "| 子系統 | callable | 用途 |",
        "|---|---:|---|",
    ]
    for group in GROUP_ORDER:
        lines.append(f"| [{group}](#{re.sub(r'[^a-z0-9\u4e00-\u9fff]+', '-', group.lower()).strip('-')}) "
                     f"| {groups[group]:,} | {GROUP_DESCRIPTIONS[group]} |")

    for group in GROUP_ORDER:
        group_infos = [info for info in infos if info.group == group]
        if not group_infos:
            continue
        lines.extend(["", f"## {group}", "", GROUP_DESCRIPTIONS[group], ""])
        for info in group_infos:
            lines.extend(
                [
                    f"<details id=\"{escape(info.id.replace('.', '-'))}\">",
                    f"<summary><strong>{escape(info.id)}</strong> — {escape(info.purpose)}</summary>",
                    "",
                    f"- **來源**：[`kline_gui.py:{info.line}`](../kline_gui.py#L{info.line})",
                    f"- **子群組**：{info.subgroup}",
                    f"- **定義狀態**：{info.definition_status}",
                    f"- **Signature**：{md_code(info.signature)}",
                    f"- **回傳**：{md_code(info.return_annotation)}",
                    f"- **用途**：{info.purpose}",
                    "",
                    "| 參數 | 類型 | 標註 | 預設 | 用途 |",
                    "|---|---|---|---|---|",
                ]
            )
            if info.parameters:
                for param in info.parameters:
                    lines.append(
                        f"| {md_code(param.name)} | {param.kind} | {md_code(param.annotation)} | "
                        f"{md_code(param.default)} | {param.purpose} |"
                    )
            else:
                lines.append("| 無 | - | - | - | 此函式沒有參數。 |")
            lines.extend(
                [
                    "",
                    "| 關係 | 內容 |",
                    "|---|---|",
                    f"| 讀取狀態 | {md_list(info.reads)} |",
                    f"| 指派狀態 | {md_list(info.writes)} |",
                    f"| 就地修改 | {md_list(info.mutates)} |",
                    f"| 直接呼叫 | {edge_md(info.calls)} |",
                    f"| 被直接呼叫 | {edge_md(info.called_by)} |",
                    f"| 註冊 callback | {edge_md(info.callbacks)} |",
                    f"| callback 來源 | {edge_md(info.callback_sources)} |",
                    f"| 外部模組呼叫 | {md_list(info.external_calls)} |",
                    f"| 物件介面呼叫 | {md_list(info.object_calls)} |",
                    f"| 檔案／資源 | {md_list(info.resources)} |",
                    f"| 動態未解析呼叫 | {info.dynamic_call_count} |",
                    "",
                    "</details>",
                    "",
                ]
            )

    lines.extend(
        [
            "## `KlineGui` 共享狀態索引",
            "",
            "完整狀態可在 [互動函式瀏覽器](kline_gui_function_reference.html) 搜尋；下表保留所有 AST "
            "可辨識的直接 `self.*` 狀態。",
            "",
            "| 狀態 | readers | writers | mutators |",
            "|---|---:|---:|---:|",
        ]
    )
    for row in states:
        lines.append(
            f"| {md_code('self.' + row['name'])} | {len(row['readers'])} | "
            f"{len(row['writers'])} | {len(row['mutators'])} |"
        )
    return "\n".join(lines) + "\n"


def group_summary(infos: list[CallableInfo]) -> list[dict[str, Any]]:
    result = []
    for group in GROUP_ORDER:
        selected = [info for info in infos if info.group == group]
        if not selected:
            continue
        subgroups = Counter(info.subgroup for info in selected)
        result.append(
            {
                "name": group,
                "count": len(selected),
                "description": GROUP_DESCRIPTIONS[group],
                "subgroups": [{"name": name, "count": count} for name, count in subgroups.most_common()],
            }
        )
    return result


def render_architecture_markdown(infos: list[CallableInfo], metrics: dict[str, int]) -> str:
    groups = group_summary(infos)
    mindmap = "\n".join(
        f"    {item['name'].replace(' ', '_')}\n      callable_{item['count']}"
        for item in groups
    )
    group_rows = "\n".join(
        f"| [{item['name']}](kline_gui_function_reference.md#"
        f"{re.sub(r'[^a-z0-9\u4e00-\u9fff]+', '-', item['name'].lower()).strip('-')}) "
        f"| {item['count']:,} | {item['description']} |"
        for item in groups
    )
    return f"""# `kline_gui.py` 完整程式架構

> 快照：{date.today().isoformat()}。本文件描述目前程式，不代表尚未實作的未來架構。
> 內容由 [`tools/generate_kline_gui_architecture.py`](../tools/generate_kline_gui_architecture.py) 依 AST 產生。

詳細資料：[完整函式與參數索引](kline_gui_function_reference.md)｜\
[互動函式瀏覽器](kline_gui_function_reference.html)｜\
[主 Chart 專用架構](kline_gui_chart_architecture.md)

## 結論

`kline_gui.py` 的 UI 功能分區清楚，但 `KlineGui` 同時擁有畫面、共享狀態、檔案 I/O、\
背景 executor、Tk `after()`、圖表互動與群益 COM 生命週期。現在共有 **{metrics['callables']:,}** 個 callable，\
其中 `KlineGui` 方法 **{metrics['KlineGui_methods']:,}** 個、`self.*` 狀態 **{metrics['self_attributes']:,}** 個，\
不適合再直接把新功能堆入同一個 class。

## 系統分層

```mermaid
flowchart LR
    U[使用者 / Tk 事件] --> N[主 Notebook / 13 個 TAB]
    N --> K[KlineGui 方法]
    K --> S[共享 self state / Tk vars / DataFrames]
    K --> A[同步流程]
    K --> Q[after / callback / poll]
    K --> E[ThreadPoolExecutor]
    A --> D[Domain modules]
    E --> D
    Q --> R[Treeview / Matplotlib 重畫]
    D --> F[CSV / JSON / TXT]
    D --> X[Yahoo / Futu / Capital SKCOM / TWSE / TPEx]
    F --> R
    X --> R
```

## 功能心智圖

```mermaid
mindmap
  root((KlineGui))
{mindmap}
```

## 子系統責任

| 子系統 | callable | 主要責任 |
|---|---:|---|
{group_rows}

## 同步與非同步關係

| 關係 | 目前數量 | 說明 |
|---|---:|---|
| Tk `bind()` | {metrics['bind']:,} | Tk widget event callback |
| Matplotlib `mpl_connect()` | {metrics['mpl_connect']:,} | hover、scroll、click、leave 等圖表事件 |
| executor `submit()` | {metrics['submit']:,} | I/O、策略、最佳化、報價與封裝背景工作 |
| Tk `after()` | {metrics['after']:,} | future polling、週期刷新、排程與 stale-result 防護 |

```mermaid
sequenceDiagram
    participant U as User/Tk
    participant G as KlineGui
    participant E as Executor/COM worker
    participant D as Domain/API/CSV
    participant V as Treeview/Chart
    U->>G: command / bind / mpl event
    alt 同步工作
        G->>D: load / filter / calculate
        D-->>G: DataFrame / result
        G->>V: redraw / populate
    else 背景工作
        G->>E: submit(request_id, inputs)
        E->>D: API / file / strategy
        G->>G: after(... poll future)
        E-->>G: result
        G->>G: 驗證 request_id
        G->>V: 更新狀態與重畫
    end
```

## 關鍵資料流

- **Chart**：Tk 查詢變數 → `update_chart()` → `kline_viewer`／CSV → BOX 與 strategy overlay → `redraw()`。
- **BOX**：獨立商品／時段 → H1K → 區間診斷 → chart cache／hover／回測。
- **OPT**：參數組合 → executor workers → 結果 CSV／DataFrame → OPT Results／OPT MAX。
- **群益**：單一 Capital COM worker → 登入／報價／下單 → quote book → 智慧進出場圖表與規則。
- **融資**：TWSE／TPEx 或快取 → 市場／個股資料 → Matplotlib 雙軸與維持率估算。
- **Portable**：封裝設定 → 背景 packager → portable output 與進度狀態。

## 架構風險

1. `KlineGui` 集中擁有跨 TAB 狀態，命名碰撞與誤清除風險高。
2. {metrics['after']:,} 個 `after()` 與多組 future/request ID 分散管理，關閉與取消流程難驗證。
3. UI builder、資料服務、renderer、broker session 與 domain orchestration 沒有一致邊界。
4. 部分 CSV 載入與 DataFrame 整理仍在 Tk thread，資料量大時會阻塞畫面。
5. `_build_widgets()` 的 early return 後仍保留不可達舊 UI 程式，增加閱讀干擾。
6. 目前有 {metrics['shadowed_definitions']:,} 個同名舊方法會被後續定義覆蓋，函式瀏覽器已標示實際生效版本。

## 建議目標架構

```mermaid
flowchart TB
    APP[AppShell] --> V[Feature Views]
    APP --> TM[TaskManager / AfterScheduler]
    V --> C[Feature Controllers]
    C --> ST[Typed Feature State]
    C --> DS[Data / Config Services]
    C --> CR[ChartRenderer / Interaction]
    C --> TM
    DS --> DOMAIN[既有 Domain Modules]
    DS --> BROKER[MarketData / Capital Session]
```

優先順序：先建立 characterization tests 與集中排程管理，再拆 state、renderer、資料服務；\
群益最後拆分並維持單一 COM thread。

## 文件導航

- [完整函式與參數索引](kline_gui_function_reference.md)
- [互動函式瀏覽器](kline_gui_function_reference.html)
- [主 Chart 專用 Markdown](kline_gui_chart_architecture.md)
- [主 Chart 互動架構](kline_gui_chart_architecture.html)
"""


def base_css() -> str:
    return """
:root{--bg:#f3f5f7;--panel:#fff;--ink:#18212b;--muted:#66717d;--line:#d9e0e6;
--accent:#006f66;--accent2:#bc4b32;--code:#eef3f2}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font-family:"Segoe UI","Microsoft JhengHei",sans-serif;letter-spacing:0}
a{color:var(--accent)}code{font-family:Consolas,monospace;background:var(--code);padding:2px 5px;border-radius:3px}
.top{position:sticky;top:0;z-index:5;background:#172229;color:#fff;padding:14px 22px;display:flex;
align-items:center;justify-content:space-between;gap:16px}.top h1{font-size:20px;margin:0}.top nav{display:flex;gap:12px;flex-wrap:wrap}
.top a{color:#dff5f1;text-decoration:none}.wrap{max-width:1500px;margin:auto;padding:20px}
.metrics,.groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
.metric,.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:14px}
.metric b{display:block;font-size:25px;color:var(--accent)}.muted{color:var(--muted)}
.section{margin:22px 0}.section h2{font-size:20px;margin:0 0 10px}
.flow{display:grid;grid-template-columns:repeat(5,minmax(150px,1fr));gap:10px;align-items:stretch;overflow:auto}
.node{background:#fff;border-left:4px solid var(--accent);padding:12px;border-radius:4px;min-width:150px}
.arrow{display:none}.tag{display:inline-block;font-size:12px;background:#e2eeec;color:#24534e;padding:3px 7px;border-radius:3px;margin:2px}
table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}
th{color:var(--muted);font-size:12px;text-transform:uppercase}.callout{border-left:4px solid var(--accent2);background:#fff3ef;padding:12px}
@media(max-width:720px){.top{position:static;align-items:flex-start;flex-direction:column}.wrap{padding:12px}.flow{grid-template-columns:1fr}.top h1{font-size:18px}}
"""


def render_architecture_html(infos: list[CallableInfo], metrics: dict[str, int]) -> str:
    groups = group_summary(infos)
    group_cards = "".join(
        f"<article class='card'><h3>{escape(item['name'])}</h3><b>{item['count']:,} callable</b>"
        f"<p>{escape(item['description'])}</p>"
        + "".join(f"<span class='tag'>{escape(sub['name'])} {sub['count']}</span>" for sub in item["subgroups"])
        + "</article>"
        for item in groups
    )
    metric_cards = "".join(
        f"<div class='metric'><b>{value:,}</b><span>{escape(label)}</span></div>"
        for label, value in [
            ("全部 callable", metrics["callables"]),
            ("KlineGui 方法", metrics["KlineGui_methods"]),
            ("self.* 狀態", metrics["self_attributes"]),
            ("Tk bind", metrics["bind"]),
            ("mpl_connect", metrics["mpl_connect"]),
            ("executor submit", metrics["submit"]),
            ("Tk after", metrics["after"]),
            ("被覆蓋定義", metrics["shadowed_definitions"]),
        ]
    )
    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>kline_gui.py 完整程式架構</title><style>{base_css()}</style></head>
<body><header class="top"><h1>kline_gui.py 完整程式架構</h1><nav>
<a href="kline_gui_function_reference.html">函式瀏覽器</a>
<a href="kline_gui_chart_architecture.html">Chart 架構</a>
<a href="kline_gui_architecture.md">Markdown</a></nav></header>
<main class="wrap">
<section class="section"><h2>架構判讀</h2><div class="callout">
功能分區清楚，但 UI、共享狀態、背景工作、繪圖與外部 API 全集中於 KlineGui，不適合繼續直接擴張。
</div></section>
<section class="metrics">{metric_cards}</section>
<section class="section"><h2>主要執行鏈</h2><div class="flow">
<div class="node"><b>使用者／事件</b><p>Tk command、bind、Matplotlib event</p></div>
<div class="node"><b>KlineGui</b><p>controller、view 與 state owner</p></div>
<div class="node"><b>同步／非同步</b><p>直接呼叫、after poll、executor、COM worker</p></div>
<div class="node"><b>Domain／資料源</b><p>CSV、Yahoo、Futu、Capital、TWSE／TPEx</p></div>
<div class="node"><b>輸出</b><p>Matplotlib、Treeview、status、設定與結果檔</p></div>
</div></section>
<section class="section"><h2>子系統</h2><div class="groups">{group_cards}</div></section>
<section class="section panel"><h2>如何閱讀</h2>
<p>先從子系統理解責任，再到 <a href="kline_gui_function_reference.html">函式瀏覽器</a>
搜尋函式、參數或 <code>self.*</code> 狀態。每個條目可追蹤 caller、callee、callback 與實際參數表示式。</p>
</section>
<section class="section panel"><h2>建議拆分</h2>
<table><thead><tr><th>元件</th><th>責任</th></tr></thead><tbody>
<tr><td>AppShell</td><td>Notebook、全域生命週期與服務註冊</td></tr>
<tr><td>Feature View / Controller / State</td><td>每個 TAB 獨立畫面、行為與 typed state</td></tr>
<tr><td>TaskManager / AfterScheduler</td><td>背景工作、request generation、poll、取消與關閉</td></tr>
<tr><td>ChartRenderer / Interaction</td><td>批次 artist、座標軸、hover、zoom、slider 與 view state</td></tr>
<tr><td>Data / Config Services</td><td>CSV、設定檔、domain module 與外部 API 邊界</td></tr>
</tbody></table></section>
</main></body></html>"""


def info_to_json(info: CallableInfo) -> dict[str, Any]:
    return asdict(info)


def render_reference_html(infos: list[CallableInfo], metrics: dict[str, int]) -> str:
    payload = json.dumps(
        {
            "functions": [info_to_json(info) for info in infos],
            "states": state_index(infos),
            "groups": group_summary(infos),
            "metrics": metrics,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")
    css = base_css() + """
body{height:100vh;overflow:hidden}.app{display:grid;grid-template-columns:390px 1fr;height:calc(100vh - 58px)}
.sidebar{border-right:1px solid var(--line);background:#fff;display:flex;flex-direction:column;min-width:0}
.filters{padding:12px;border-bottom:1px solid var(--line);display:grid;gap:8px}
input,select,button{font:inherit;border:1px solid #b9c4cc;border-radius:4px;padding:8px;background:#fff;color:var(--ink)}
.mode{display:flex;gap:6px}.mode button{flex:1;cursor:pointer}.mode button.active{background:var(--accent);color:#fff;border-color:var(--accent)}
.list{overflow-y:auto;overflow-x:hidden;flex:1}.item{display:block;width:100%;text-align:left;border:0;border-bottom:1px solid #edf0f2;
border-radius:0;padding:10px 12px;cursor:pointer}.item:hover,.item.active{background:#e7f2f0}.item small{display:block;color:var(--muted);margin-top:4px}
.item b,.item small{overflow-wrap:anywhere}.detail{overflow-y:auto;overflow-x:hidden;padding:20px;min-width:0}
.detail-inner{max-width:1100px;min-width:0;margin:auto}.detail h2{font-size:24px;margin-top:0;overflow-wrap:anywhere}
.chips{display:flex;gap:5px;flex-wrap:wrap;margin:8px 0}.chip{font-size:12px;padding:3px 7px;background:#e6ecef;border-radius:3px}
.relation{margin:14px 0}.relation h3{font-size:15px;margin:0 0 6px}.relation ul{margin:0;padding-left:20px}
.detail table{table-layout:fixed}.detail td,.detail th,.detail code{overflow-wrap:anywhere;word-break:break-word}
.expr{display:block;margin-top:3px;color:#394a53;overflow-wrap:anywhere}.empty{color:var(--muted)}
.count{font-size:12px;color:var(--muted)}.source{float:right;font-size:14px}
.state-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.state-grid>div{background:#fff;border:1px solid var(--line);padding:10px}
@media(max-width:850px){body{height:auto;overflow-y:auto;overflow-x:hidden}.app{display:block;height:auto;max-width:100%}.sidebar{height:45vh;border-right:0;border-bottom:1px solid var(--line);max-width:100%}
.detail{height:auto;overflow:visible}.source{float:none;display:block;margin-bottom:10px}.state-grid{grid-template-columns:1fr}}
"""
    script = """
const DATA=JSON.parse(document.getElementById("payload").textContent);
const $=s=>document.querySelector(s);
let mode="functions", selected="";
const search=$("#search"), group=$("#group"), owner=$("#owner"), list=$("#list"), detail=$("#detail");
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}[c]));
const code=s=>`<code>${esc(s)}</code>`;
const edgeList=rows=>rows?.length?`<ul>${rows.map(e=>`<li><a href="#${encodeURIComponent(e.target)}" data-target="${esc(e.target)}">${code(e.target)}</a>
<span class="expr">${code(e.expression)} · L${e.line} · ${esc(e.kind)} ${esc(e.detail||"")}</span></li>`).join("")}</ul>`:`<span class="empty">無</span>`;
const values=rows=>rows?.length?rows.map(code).join(" "):`<span class="empty">無</span>`;
function populateFilters(){
 group.innerHTML='<option value="">全部子系統</option>'+DATA.groups.map(g=>`<option>${esc(g.name)}</option>`).join("");
 const owners=[...new Set(DATA.functions.map(f=>f.owner))].sort();
 owner.innerHTML='<option value="">全部 owner</option>'+owners.map(x=>`<option>${esc(x)}</option>`).join("");
}
function haystack(f){return JSON.stringify(f).toLowerCase()}
function filtered(){
 const q=search.value.trim().toLowerCase();
 if(mode==="states") return DATA.states.filter(x=>!q||haystack(x).includes(q));
 return DATA.functions.filter(f=>(!q||haystack(f).includes(q))&&(!group.value||f.group===group.value)&&(!owner.value||f.owner===owner.value));
}
function renderList(){
 const rows=filtered();$("#resultCount").textContent=`${rows.length.toLocaleString()} 筆`;
 list.innerHTML=rows.map(x=>mode==="functions"
 ?`<button class="item ${selected===x.id?"active":""}" data-id="${esc(x.id)}"><b>${esc(x.id)}</b><small>${esc(x.group)} · L${x.line} · ${esc(x.purpose)}</small></button>`
 :`<button class="item ${selected===x.name?"active":""}" data-id="${esc(x.name)}"><b>self.${esc(x.name)}</b><small>read ${x.readers.length} · write ${x.writers.length} · mutate ${x.mutators.length}</small></button>`).join("");
 if(rows.length&&!rows.some(x=>(mode==="functions"?x.id:x.name)===selected)){selected=mode==="functions"?rows[0].id:rows[0].name}
 renderDetail();
}
function relation(title,body){return `<section class="relation"><h3>${esc(title)}</h3>${body}</section>`}
function renderFunction(f){
 const params=f.parameters.length?`<table><thead><tr><th>參數</th><th>種類</th><th>標註／預設</th><th>用途</th></tr></thead><tbody>
 ${f.parameters.map(p=>`<tr><td>${code(p.name)}</td><td>${esc(p.kind)}</td><td>${code(p.annotation)}<br><span class="muted">${code(p.default)}</span></td><td>${esc(p.purpose)}</td></tr>`).join("")}</tbody></table>`:'<span class="empty">無參數</span>';
 return `<div class="detail-inner"><a class="source" href="../kline_gui.py#L${f.line}">原始碼 L${f.line}</a><h2>${code(f.id)}</h2>
 <div class="chips"><span class="chip">${esc(f.group)}</span><span class="chip">${esc(f.subgroup)}</span><span class="chip">${esc(f.owner)}</span><span class="chip">${esc(f.definition_status)}</span></div>
 <p>${esc(f.purpose)}</p><p>${code(f.signature)}</p><p><b>回傳：</b>${code(f.return_annotation)}</p>
 <section class="relation"><h3>參數</h3>${params}</section>
 <div class="state-grid"><div><b>讀取狀態</b><p>${values(f.reads)}</p></div><div><b>指派狀態</b><p>${values(f.writes)}</p></div><div><b>就地修改</b><p>${values(f.mutates)}</p></div></div>
 ${relation("直接呼叫",edgeList(f.calls))}${relation("被直接呼叫",edgeList(f.called_by))}
 ${relation("註冊 callback",edgeList(f.callbacks))}${relation("callback 來源",edgeList(f.callback_sources))}
 ${relation("外部模組呼叫",values(f.external_calls))}${relation("物件介面呼叫",values(f.object_calls))}
 ${relation("檔案／資源",values(f.resources))}${relation("動態未解析呼叫",String(f.dynamic_call_count))}</div>`;
}
function fnLinks(rows){return rows.length?`<ul>${rows.map(id=>`<li><a href="#${encodeURIComponent(id)}" data-target="${esc(id)}">${code(id)}</a></li>`).join("")}</ul>`:'<span class="empty">無</span>'}
function renderState(s){return `<div class="detail-inner"><h2>${code("self."+s.name)}</h2><p>此狀態由下列函式直接讀取、指派或就地修改。</p>
${relation("Readers",fnLinks(s.readers))}${relation("Writers",fnLinks(s.writers))}${relation("Mutators",fnLinks(s.mutators))}</div>`}
function renderDetail(){
 if(mode==="functions"){const f=DATA.functions.find(x=>x.id===selected);detail.innerHTML=f?renderFunction(f):'<p class="empty">沒有符合項目。</p>'}
 else{const s=DATA.states.find(x=>x.name===selected);detail.innerHTML=s?renderState(s):'<p class="empty">沒有符合項目。</p>'}
}
list.addEventListener("click",e=>{const b=e.target.closest("[data-id]");if(!b)return;selected=b.dataset.id;location.hash=encodeURIComponent(selected);renderList()});
detail.addEventListener("click",e=>{const a=e.target.closest("[data-target]");if(!a)return;e.preventDefault();mode="functions";setMode();selected=a.dataset.target;search.value="";group.value="";owner.value="";location.hash=encodeURIComponent(selected);renderList()});
function setMode(){document.querySelectorAll(".mode button").forEach(b=>b.classList.toggle("active",b.dataset.mode===mode));group.disabled=owner.disabled=mode==="states"}
document.querySelectorAll(".mode button").forEach(b=>b.onclick=()=>{mode=b.dataset.mode;selected="";setMode();renderList()});
[search,group,owner].forEach(x=>x.addEventListener(x.tagName==="INPUT"?"input":"change",renderList));
populateFilters();const hash=decodeURIComponent(location.hash.slice(1));if(DATA.functions.some(x=>x.id===hash))selected=hash;setMode();renderList();
"""
    return f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>kline_gui.py 函式瀏覽器</title>
<style>{css}</style></head><body>
<header class="top"><h1>kline_gui.py 函式與參數瀏覽器</h1><nav>
<a href="kline_gui_architecture.html">總架構</a><a href="kline_gui_chart_architecture.html">Chart</a>
<a href="kline_gui_function_reference.md">Markdown</a></nav></header>
<div class="app"><aside class="sidebar"><div class="filters">
<div class="mode"><button class="active" data-mode="functions">Functions</button><button data-mode="states">self state</button></div>
<input id="search" type="search" placeholder="搜尋函式、參數、狀態或外部模組">
<select id="group"></select><select id="owner"></select><span id="resultCount" class="count"></span>
</div><div id="list" class="list"></div></aside><main id="detail" class="detail"></main></div>
<script id="payload" type="application/json">{payload}</script><script>{script}</script></body></html>"""


def update_chart_links() -> None:
    md_path = DOCS_DIR / "kline_gui_chart_architecture.md"
    if md_path.exists():
        text = md_path.read_text(encoding="utf-8-sig")
        marker = "Complete function reference:"
        if marker not in text:
            lines = text.splitlines()
            insert_at = 1 if lines else 0
            lines.insert(
                insert_at,
                "\nComplete function reference: [Markdown](kline_gui_function_reference.md) | "
                "[Interactive browser](kline_gui_function_reference.html)\n",
            )
            md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    html_path = DOCS_DIR / "kline_gui_chart_architecture.html"
    if html_path.exists():
        text = html_path.read_text(encoding="utf-8-sig")
        href = "kline_gui_function_reference.html"
        if href not in text:
            anchor = '<a href="kline_gui_architecture.html"'
            pos = text.find(anchor)
            if pos >= 0:
                text = text[:pos] + f'<a href="{href}">Function Reference</a>' + text[pos:]
            else:
                text = text.replace(
                    "</body>",
                    f'<a style="position:fixed;right:12px;bottom:12px" href="{href}">Function Reference</a></body>',
                )
            html_path.write_text(text, encoding="utf-8")


def verify(infos: list[CallableInfo], metrics: dict[str, int], strict_snapshot: bool) -> list[str]:
    errors: list[str] = []
    ids = [info.id for info in infos]
    if len(ids) != len(set(ids)):
        errors.append("Callable IDs are not unique.")
    known = set(ids)
    for info in infos:
        for edge in [*info.calls, *info.called_by, *info.callbacks, *info.callback_sources]:
            if edge.target not in known:
                errors.append(f"Unknown edge target: {info.id} -> {edge.target}")
    if strict_snapshot:
        for key, expected in EXPECTED_METRICS.items():
            if metrics.get(key) != expected:
                errors.append(f"Metric {key}: expected {expected}, got {metrics.get(key)}")
    required = {
        "KlineGui.update_chart": {"KlineGui._load_boxes", "KlineGui.schedule_strategy_load"},
        "KlineGui.redraw": {"KlineGui._draw_candles", "KlineGui._draw_boxes"},
        "KlineGui.start_update_all_k": set(),
        "KlineGui.run_box_interval_backtest": set(),
        "KlineGui._build_capital_tab": set(),
    }
    by_id = {info.id: info for info in infos}
    for info_id, expected_targets in required.items():
        if info_id not in by_id:
            errors.append(f"Missing required callable: {info_id}")
            continue
        actual = {edge.target for edge in by_id[info_id].calls}
        missing = expected_targets - actual
        if missing:
            errors.append(f"{info_id} missing expected calls: {sorted(missing)}")
    return errors


def write_outputs(infos: list[CallableInfo], metrics: dict[str, int]) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    outputs = {
        DOCS_DIR / "kline_gui_architecture.md": render_architecture_markdown(infos, metrics),
        DOCS_DIR / "kline_gui_function_reference.md": render_function_markdown(infos, metrics),
        DOCS_DIR / "kline_gui_architecture.html": render_architecture_html(infos, metrics),
        DOCS_DIR / "kline_gui_function_reference.html": render_reference_html(infos, metrics),
    }
    for path, content in outputs.items():
        path.write_text(content, encoding="utf-8", newline="\n")
        print(f"Wrote {path.relative_to(ROOT)} ({path.stat().st_size:,} bytes)")
    update_chart_links()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate kline_gui.py architecture and callable reference docs.")
    parser.add_argument("--source", type=Path, default=SOURCE_PATH)
    parser.add_argument("--check", action="store_true", help="Analyze and verify without writing documentation.")
    parser.add_argument(
        "--strict-snapshot",
        action="store_true",
        help="Require the callable and event counts recorded for the 2026-07-25 snapshot.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    analyzer = Analyzer(args.source.resolve())
    infos = analyzer.analyze()
    errors = verify(infos, analyzer.metrics, args.strict_snapshot)
    print(json.dumps(analyzer.metrics, ensure_ascii=False, indent=2))
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    if not args.check:
        write_outputs(infos, analyzer.metrics)
    print("Architecture analysis verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
