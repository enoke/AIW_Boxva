from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
ENTRYPOINT = BASE_DIR / "kline_gui.py"
APP_NAME = "KlineGui"
DIST_DIR = BASE_DIR / "dist"
APP_DIST_DIR = DIST_DIR / APP_NAME
BUILD_DIR = BASE_DIR / "build"

DEPENDENCIES = (
    ("PyInstaller", "pyinstaller"),
    ("pandas", "pandas"),
    ("numpy", "numpy"),
    ("matplotlib", "matplotlib"),
    ("mplfinance", "mplfinance"),
    ("yfinance", "yfinance"),
    ("openpyxl", "openpyxl"),
    ("dateutil", "python-dateutil"),
    ("requests", "requests"),
    ("PIL", "pillow"),
    ("shioaji", "shioaji"),
    ("comtypes", "comtypes"),
    ("talib", "TA-Lib"),
)

RUNTIME_DIRS = (
    "Box",
    "MVA",
    "VA",
    "SMA",
    "VAS",
    "BOX_OPT",
    "BoxDay_para",
    "BoxReverse_para",
    "BoxVA_para",
    "MVA_para",
    "VA_para",
    "SMA_para",
    "DayTrade_para",
    "stock_data",
    "future_data",
    "Recent_setting",
    "All_summary",
)

OPTIONAL_DATA_DIRS = ("data_S",)

EXCLUDED_DIR_NAMES = {
    "__pycache__",
    ".git",
    ".idea",
    ".vscode",
    "portable_dist",
}

EXCLUDED_FILE_NAMES = {
    "shiaoji.txt",
}

EXCLUDED_SUFFIXES = {
    ".log",
    ".pyc",
    ".pyo",
    ".pfx",
    ".rar",
    ".spec",
    ".whl",
    ".zip",
}

ROOT_RUNTIME_FILES = (
    "requirements_kline_gui.txt",
    "PORTABLE_TRANSFER.md",
    "STRATEGIES.md",
    "steps.json",
    "stock_id_OLD.txt",
    "Strategy_Sum.xlsx",
)

HIDDEN_IMPORTS = (
    "BackTest_GPT_20260223",
    "capital_trading_monitor",
    "cloud_portable_packager",
    "comtypes",
    "comtypes.client",
    "comtypes.gen",
    "entry_modes",
    "h4_rsi_backtest",
    "kline_data_updater",
    "kline_viewer",
    "recent_entry_correlation",
    "recent_entry_scan",
    "strategy_overlay",
    "Box.Box_generator",
    "Box.Day_trade_strategy",
    "Box.BoxDay_strategy",
    "Box.BoxVA_strategy_boxloop",
    "Box.Box_reverse_strategy",
    "Box.VA_detector",
    "MVA.MVA_strategy",
    "SMA.SMA_strategy",
    "VA.VA_strategy",
    "VA.VA_strategy_breakout",
    "VA.breakouter",
    "VAS.VAS_strategy",
    "BOX_OPT.box_pct_optimizer",
    "BOX_OPT.flow_to_image",
    "BOX_OPT.migrate_box_day_entry_mode",
    "BOX_OPT.optimize_all_txt_box_pct",
    "matplotlib.backends.backend_tkagg",
    "mplfinance",
    "openpyxl",
    "shioaji",
    "talib",
    "yfinance",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build AIW_Boxva/kline_gui.py into dist/KlineGui/KlineGui.exe."
    )
    parser.add_argument(
        "--include-data-s",
        action="store_true",
        help="Copy the large data_S folder into dist/KlineGui after building.",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Build a console executable for debugging. The default is a windowed GUI executable.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only check PyInstaller and runtime package availability.",
    )
    return parser.parse_args()


def module_available(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def check_environment() -> int:
    missing = [(module, package) for module, package in DEPENDENCIES if not module_available(module)]
    if ENTRYPOINT.exists():
        print(f"Entrypoint: {ENTRYPOINT}")
    else:
        print(f"Missing entrypoint: {ENTRYPOINT}", file=sys.stderr)
        return 2

    if not missing:
        print("Environment check passed.")
        return 0

    print("Missing required Python packages:", file=sys.stderr)
    for module, package in missing:
        print(f"  - import '{module}' (pip package: {package})", file=sys.stderr)
    print("", file=sys.stderr)
    print("Install the normal GUI requirements first, then rerun this script:", file=sys.stderr)
    print("  python -m pip install -r requirements_kline_gui.txt", file=sys.stderr)
    print("  python -m pip install pyinstaller requests pillow TA-Lib", file=sys.stderr)
    return 1


def pyinstaller_command(console: bool) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name",
        APP_NAME,
        "--contents-directory",
        ".",
        "--paths",
        str(BASE_DIR),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BASE_DIR),
        "--console" if console else "--windowed",
        "--collect-data",
        "matplotlib",
    ]
    for module_name in HIDDEN_IMPORTS:
        command.extend(["--hidden-import", module_name])
    command.append(str(ENTRYPOINT.name))
    return command


def run_pyinstaller(console: bool) -> None:
    command = pyinstaller_command(console)
    print("Running PyInstaller:")
    print("  " + " ".join(command))
    subprocess.run(command, cwd=BASE_DIR, check=True)


def should_skip(path: Path) -> bool:
    if path.name in EXCLUDED_DIR_NAMES or path.name in EXCLUDED_FILE_NAMES:
        return True
    if path.suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    try:
        rel_parts = path.relative_to(BASE_DIR).parts
    except ValueError:
        rel_parts = ()
    if len(rel_parts) >= 2 and rel_parts[0] == "BOX_OPT" and rel_parts[1] == "runs":
        return True
    return False


def copytree_ignore(_folder: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        path = Path(_folder) / name
        if should_skip(path):
            ignored.add(name)
    return ignored


def remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def copy_directory(source: Path, target: Path) -> None:
    if not source.exists():
        print(f"Skip missing folder: {source.name}")
        remove_path(target)
        return
    remove_path(target)
    shutil.copytree(source, target, ignore=copytree_ignore)
    print(f"Copied folder: {source.name}")


def copy_file(source: Path, target: Path) -> None:
    if not source.exists() or should_skip(source):
        remove_path(target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    print(f"Copied file: {source.name}")


def sync_runtime_data(include_data_s: bool) -> None:
    if not APP_DIST_DIR.exists():
        raise FileNotFoundError(f"PyInstaller output not found: {APP_DIST_DIR}")

    print(f"Syncing runtime data into: {APP_DIST_DIR}")
    for folder_name in RUNTIME_DIRS:
        copy_directory(BASE_DIR / folder_name, APP_DIST_DIR / folder_name)

    for folder_name in OPTIONAL_DATA_DIRS:
        target = APP_DIST_DIR / folder_name
        if include_data_s:
            copy_directory(BASE_DIR / folder_name, target)
        else:
            remove_path(target)
            print(f"Excluded folder: {folder_name}")

    for file_name in ROOT_RUNTIME_FILES:
        copy_file(BASE_DIR / file_name, APP_DIST_DIR / file_name)


def main() -> int:
    args = parse_args()
    check_code = check_environment()
    if args.check:
        return check_code
    if check_code != 0:
        return check_code

    run_pyinstaller(console=args.console)
    sync_runtime_data(include_data_s=args.include_data_s)
    exe_path = APP_DIST_DIR / f"{APP_NAME}.exe"
    print("")
    print(f"Done: {exe_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
