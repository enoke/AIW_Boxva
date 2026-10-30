from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, TypeVar


BASE_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT_NAME = "AIW_Boxva"
DIST_DIR_NAME = "portable_dist"
COPY_CHUNK_SIZE = 1024 * 1024
_CANCEL_EVENT: threading.Event | None = None
T = TypeVar("T")


class PortableCancelled(Exception):
    pass


def set_cancel_event(event: threading.Event | None) -> None:
    global _CANCEL_EVENT
    _CANCEL_EVENT = event


def check_cancelled() -> None:
    if _CANCEL_EVENT is not None and _CANCEL_EVENT.is_set():
        raise PortableCancelled("Portable job cancelled.")


def auto_worker_count(task_count: int) -> int:
    if task_count <= 1:
        return 1
    cpu_count = os.cpu_count() or 1
    return max(1, min(4, cpu_count, task_count))


def run_parallel_tasks(tasks: list[Callable[[], T]], worker_count: int) -> list[T]:
    if not tasks:
        return []
    if worker_count <= 1 or len(tasks) <= 1:
        return [task() for task in tasks]

    results: list[T | None] = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="portable-packager") as executor:
        future_map = {executor.submit(task): index for index, task in enumerate(tasks)}
        try:
            for future in as_completed(future_map):
                check_cancelled()
                results[future_map[future]] = future.result()
        except Exception:
            if _CANCEL_EVENT is not None:
                _CANCEL_EVENT.set()
            for future in future_map:
                future.cancel()
            raise
    return [result for result in results if result is not None]

PARAM_DIRS = {
    "BoxDay_para",
    "BoxReverse_para",
    "BoxVA_para",
    "MVA_para",
    "VA_para",
    "SMA_para",
}

ACTIVE_DATA_DIRS = {
    "data_S",
    "stock_data",
    "Recent_setting",
    "future_data",
    "All_summary",
}

SOURCE_DIRS = {
    "Box",
    "BOX_OPT",
    "MVA",
    "VA",
    "SMA",
    "RSI",
    "NVA",
    "VAS",
    "WDVA",
    "Old_BackTest",
}

ROOT_FILE_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".json",
    ".xlsx",
    ".whl",
    ".csv",
}

SOURCE_FILE_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".json",
}

EXCLUDED_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    "__pycache__",
    DIST_DIR_NAME,
}

EXCLUDED_FILE_EXTENSIONS = {
    ".pyc",
    ".pyo",
    ".log",
    ".pfx",
    ".rar",
    ".pptx",
}

RAW_DETAIL_FILE_NAMES = {
    "all_symbols_trades.csv",
    "boxes_out.csv",
    "boxes_out_w.csv",
    "daily_with_boxes.csv",
    "trades_out.csv",
    "trades_out_box_day.csv",
}

SUMMARY_FILE_NAMES = {
    "box_pct_scan_summary_all_products.csv",
    "optimizer_all_strategies_summary.csv",
    "recent_entry_settings.json",
    "box_strategy_products.txt",
}

SUMMARY_NAME_TOKENS = (
    "summary",
    "optimizer_all",
    "box_pct_scan",
    "pivot",
    "yearly",
)


@dataclass(frozen=True)
class FileItem:
    path: Path
    rel: str
    size: int
    mtime_ns: int


@dataclass(frozen=True)
class RestoreEntry:
    member_name: str
    target: Path
    rel_target: str


@dataclass
class RestoreZipPlan:
    zip_path: Path
    order: int
    valid: int = 0
    skipped_existing: int = 0
    skipped_duplicate: int = 0
    skipped_unsafe: int = 0
    planned: list[RestoreEntry] | None = None

    def __post_init__(self) -> None:
        if self.planned is None:
            self.planned = []


@dataclass
class RestoreZipResult:
    valid: int = 0
    written: int = 0
    skipped_existing: int = 0
    skipped_duplicate: int = 0
    skipped_unsafe: int = 0
    messages: list[str] | None = None

    def __post_init__(self) -> None:
        if self.messages is None:
            self.messages = []


def posix_rel(path: Path, base_dir: Path = BASE_DIR) -> str:
    return path.relative_to(base_dir).as_posix()


def now_stamp(with_time: bool = True) -> str:
    fmt = "%Y%m%d_%H%M" if with_time else "%Y%m%d"
    return datetime.now().strftime(fmt)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(COPY_CHUNK_SIZE), b""):
            check_cancelled()
            digest.update(chunk)
    return digest.hexdigest()


def latest_optimizer_run(base_dir: Path = BASE_DIR) -> Path | None:
    runs_root = base_dir / "BOX_OPT" / "runs"
    if not runs_root.exists():
        return None
    run_dirs = [path for path in runs_root.iterdir() if path.is_dir()]
    if not run_dirs:
        return None
    return max(run_dirs, key=lambda path: (path.stat().st_mtime, path.name))


def is_under_excluded_dir(rel_parts: tuple[str, ...]) -> bool:
    return any(part in EXCLUDED_DIRS for part in rel_parts)


def is_summary_file(path: Path) -> bool:
    name = path.name.lower()
    if name in SUMMARY_FILE_NAMES:
        return True
    if path.suffix.lower() != ".csv":
        return False
    return any(token in name for token in SUMMARY_NAME_TOKENS)


def include_latest_run_summary(rel_parts: tuple[str, ...], path: Path, latest_run: Path | None) -> bool:
    if len(rel_parts) < 3 or rel_parts[0] != "BOX_OPT" or rel_parts[1] != "runs":
        return False
    if latest_run is None or rel_parts[2] != latest_run.name:
        return False
    if path.name.lower() == "optimizer_all_strategies_summary.csv":
        return True
    if path.name.lower() == "box_pct_scan_summary_all_products.csv":
        return True
    return False


def include_active_file(path: Path, latest_run: Path | None, base_dir: Path = BASE_DIR) -> bool:
    rel_parts = path.relative_to(base_dir).parts
    if not rel_parts or is_under_excluded_dir(rel_parts):
        return False
    if path.suffix.lower() in EXCLUDED_FILE_EXTENSIONS:
        return False
    if path.name.lower() in RAW_DETAIL_FILE_NAMES:
        return False

    top = rel_parts[0]
    suffix = path.suffix.lower()

    if len(rel_parts) == 1:
        return suffix in ROOT_FILE_EXTENSIONS

    if top in PARAM_DIRS:
        return True

    if top in ACTIVE_DATA_DIRS:
        return True

    if include_latest_run_summary(rel_parts, path, latest_run):
        return True

    if top == "BOX_OPT":
        if len(rel_parts) == 2 and (suffix in SOURCE_FILE_EXTENSIONS or is_summary_file(path)):
            return True
        if len(rel_parts) == 3 and rel_parts[1] == "OPTMAX" and suffix == ".csv":
            return path.name.lower().startswith("opt_max_results_")
        if len(rel_parts) > 2 and rel_parts[1] == "FLOW" and suffix in {".json", ".txt", ".md"}:
            return True
        if rel_parts[1] in {"BOX", "BOX_day", "BOX_reverse", "VA", "SMA"} and is_summary_file(path):
            return True
        return False

    if top in SOURCE_DIRS:
        return suffix in SOURCE_FILE_EXTENSIONS

    return False


def iter_files(root: Path) -> Iterable[Path]:
    for current, dirs, files in os.walk(root):
        check_cancelled()
        dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
        current_path = Path(current)
        for filename in files:
            check_cancelled()
            yield current_path / filename


def active_file_items(base_dir: Path = BASE_DIR) -> list[FileItem]:
    latest_run = latest_optimizer_run(base_dir)
    items: list[FileItem] = []
    for path in iter_files(base_dir):
        check_cancelled()
        if not path.is_file():
            continue
        if not include_active_file(path, latest_run, base_dir):
            continue
        stat = path.stat()
        items.append(FileItem(path=path, rel=posix_rel(path, base_dir), size=stat.st_size, mtime_ns=stat.st_mtime_ns))
    return sorted(items, key=lambda item: item.rel.lower())


def file_record(item: FileItem, *, with_hash: bool) -> dict[str, object]:
    check_cancelled()
    record: dict[str, object] = {
        "path": item.rel,
        "size": item.size,
        "mtime_ns": item.mtime_ns,
    }
    if with_hash:
        record["sha256"] = sha256_file(item.path)
    return record


def build_manifest(
    *,
    package_type: str,
    package_name: str | None,
    files: list[FileItem],
    with_hash: bool,
    base_dir: Path = BASE_DIR,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    manifest: dict[str, object] = {
        "schema_version": 1,
        "package_type": package_type,
        "package_name": package_name,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "base_dir": str(base_dir),
        "package_root": PACKAGE_ROOT_NAME,
        "file_count": len(files),
        "total_size": sum(item.size for item in files),
        "files": [file_record(item, with_hash=with_hash) for item in files],
    }
    if extra:
        manifest.update(extra)
    return manifest


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.2f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{size} B"


def print_file_summary(files: list[FileItem], *, title: str) -> None:
    total = sum(item.size for item in files)
    print(f"{title}: {len(files)} files, {human_size(total)}")
    by_top: dict[str, tuple[int, int]] = {}
    for item in files:
        top = item.rel.split("/", 1)[0]
        count, size = by_top.get(top, (0, 0))
        by_top[top] = (count + 1, size + item.size)
    for top, (count, size) in sorted(by_top.items(), key=lambda kv: kv[1][1], reverse=True):
        print(f"  {top:<18} {count:>6} files  {human_size(size):>12}")


def dist_paths(base_dir: Path = BASE_DIR) -> dict[str, Path]:
    dist = base_dir / DIST_DIR_NAME
    return {
        "dist": dist,
        "active_stage": dist / "portable_active",
        "packages": dist / "packages",
        "archives": dist / "archives",
        "state": dist / "state",
    }


def ensure_safe_generated_path(path: Path, base_dir: Path = BASE_DIR) -> None:
    resolved = path.resolve()
    dist = (base_dir / DIST_DIR_NAME).resolve()
    if resolved != dist and dist not in resolved.parents:
        raise RuntimeError(f"Refusing to modify path outside {dist}: {resolved}")


def reset_active_stage(stage_root: Path, base_dir: Path = BASE_DIR) -> None:
    ensure_safe_generated_path(stage_root, base_dir)
    if stage_root.exists():
        shutil.rmtree(stage_root)
    (stage_root / PACKAGE_ROOT_NAME).mkdir(parents=True, exist_ok=True)


def copy_file_cancelable(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, target.open("wb") as dst:
        for chunk in iter(lambda: src.read(COPY_CHUNK_SIZE), b""):
            check_cancelled()
            dst.write(chunk)
    shutil.copystat(source, target)
    check_cancelled()


def copy_to_stage(files: list[FileItem], stage_root: Path) -> None:
    payload_root = stage_root / PACKAGE_ROOT_NAME
    for item in files:
        check_cancelled()
        target = payload_root / item.rel
        copy_file_cancelable(item.path, target)


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def create_zip(
    zip_path: Path,
    files: list[FileItem],
    manifest: dict[str, object],
    *,
    force: bool = False,
    base_dir: Path = BASE_DIR,
) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        if not force:
            raise FileExistsError(f"Package already exists: {zip_path}")
        ensure_safe_generated_path(zip_path, base_dir)
        zip_path.unlink()
    try:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            check_cancelled()
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            for item in files:
                check_cancelled()
                arcname = f"{PACKAGE_ROOT_NAME}/{item.rel}"
                stat = item.path.stat()
                info = zipfile.ZipInfo(arcname, datetime.fromtimestamp(stat.st_mtime).timetuple()[:6])
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.st_mode & 0xFFFF) << 16
                with item.path.open("rb") as src, zf.open(info, "w") as dst:
                    for chunk in iter(lambda: src.read(COPY_CHUNK_SIZE), b""):
                        check_cancelled()
                        dst.write(chunk)
                check_cancelled()
    except PortableCancelled:
        if zip_path.exists():
            try:
                zip_path.unlink()
            except OSError:
                pass
        raise


def active_full(args: argparse.Namespace) -> int:
    paths = dist_paths(args.base_dir)
    files = active_file_items(args.base_dir)
    print_file_summary(files, title="Active full package")

    if args.dry_run:
        return 0

    stamp = now_stamp(with_time=True)
    package_name = f"active_full_{stamp}.zip"
    zip_path = paths["packages"] / package_name
    manifest = build_manifest(
        package_type="active_full",
        package_name=package_name,
        files=files,
        with_hash=True,
        base_dir=args.base_dir,
    )

    try:
        reset_active_stage(paths["active_stage"], args.base_dir)
        check_cancelled()
        copy_to_stage(files, paths["active_stage"])
        check_cancelled()
        write_json(paths["active_stage"] / "manifest.json", manifest)

        create_zip(zip_path, files, manifest, force=args.force, base_dir=args.base_dir)
        check_cancelled()
        write_json(paths["state"] / "active_latest_manifest.json", manifest)
    except PortableCancelled:
        if zip_path.exists():
            try:
                zip_path.unlink()
            except OSError:
                pass
        try:
            reset_active_stage(paths["active_stage"], args.base_dir)
            shutil.rmtree(paths["active_stage"])
        except OSError:
            pass
        raise
    print(f"Wrote {zip_path}")
    print(f"Wrote {paths['active_stage']}")
    return 0


def load_previous_manifest(path: Path) -> dict[str, object] | None:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def previous_file_map(manifest: dict[str, object] | None) -> dict[str, dict[str, object]]:
    if not manifest:
        return {}
    files = manifest.get("files", [])
    if not isinstance(files, list):
        return {}
    out: dict[str, dict[str, object]] = {}
    for raw in files:
        if isinstance(raw, dict) and isinstance(raw.get("path"), str):
            out[str(raw["path"])] = raw
    return out


def active_patch(args: argparse.Namespace) -> int:
    paths = dist_paths(args.base_dir)
    state_manifest = paths["state"] / "active_latest_manifest.json"
    previous = load_previous_manifest(Path(args.since_manifest) if args.since_manifest else state_manifest)
    if previous is None:
        print("No previous active manifest found. Run active-full first, or pass --since-manifest.", file=sys.stderr)
        return 2

    previous_map = previous_file_map(previous)
    current_files = active_file_items(args.base_dir)
    changed: list[FileItem] = []
    current_manifest_records: list[dict[str, object]] = []

    for item in current_files:
        check_cancelled()
        current_hash = sha256_file(item.path)
        current_record = {
            "path": item.rel,
            "size": item.size,
            "mtime_ns": item.mtime_ns,
            "sha256": current_hash,
        }
        current_manifest_records.append(current_record)
        old = previous_map.get(item.rel)
        if old is None or old.get("size") != item.size or old.get("sha256") != current_hash:
            changed.append(item)

    removed = sorted(set(previous_map) - {item.rel for item in current_files})
    print_file_summary(changed, title="Active patch package")
    if removed:
        print(f"Removed since previous manifest: {len(removed)} files")

    if args.dry_run:
        return 0

    stamp = now_stamp(with_time=True)
    package_name = f"active_patch_{stamp}.zip"
    zip_path = paths["packages"] / package_name
    manifest = build_manifest(
        package_type="active_patch",
        package_name=package_name,
        files=changed,
        with_hash=True,
        base_dir=args.base_dir,
        extra={"removed_paths": removed},
    )
    try:
        create_zip(zip_path, changed, manifest, force=args.force, base_dir=args.base_dir)
        check_cancelled()

        latest_manifest = dict(manifest)
        latest_manifest["package_type"] = "active_state"
        latest_manifest["package_name"] = None
        latest_manifest["file_count"] = len(current_manifest_records)
        latest_manifest["total_size"] = sum(item.size for item in current_files)
        latest_manifest["files"] = current_manifest_records
        write_json(paths["state"] / "active_latest_manifest.json", latest_manifest)
    except PortableCancelled:
        if zip_path.exists():
            try:
                zip_path.unlink()
            except OSError:
                pass
        raise
    print(f"Wrote {zip_path}")
    return 0


def dry_run(args: argparse.Namespace) -> int:
    files = active_file_items(args.base_dir)
    print_file_summary(files, title="Dry-run active package")
    latest_run = latest_optimizer_run(args.base_dir)
    print(f"Latest optimizer run included as summaries only: {latest_run.name if latest_run else '(none)'}")
    print("Excluded heavy detail paths include BOX_OPT/runs raw files and strategy output folders.")
    return 0


def archive_file_items(path: Path, *, csv_only: bool, base_dir: Path) -> list[FileItem]:
    if not path.exists():
        raise FileNotFoundError(path)
    if path.is_file():
        paths = [path]
    else:
        paths = [file_path for file_path in iter_files(path) if file_path.is_file()]

    items: list[FileItem] = []
    for file_path in paths:
        if csv_only and file_path.suffix.lower() != ".csv":
            continue
        stat = file_path.stat()
        items.append(
            FileItem(
                path=file_path,
                rel=posix_rel(file_path, base_dir),
                size=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
            )
        )
    return sorted(items, key=lambda item: item.rel.lower())


def chunk_items(items: list[FileItem], max_bytes: int) -> list[list[FileItem]]:
    chunks: list[list[FileItem]] = []
    current: list[FileItem] = []
    current_size = 0
    for item in items:
        if current and current_size + item.size > max_bytes:
            chunks.append(current)
            current = []
            current_size = 0
        current.append(item)
        current_size += item.size
    if current:
        chunks.append(current)
    return chunks


def archive_slug(path: Path, base_dir: Path = BASE_DIR) -> str:
    rel = posix_rel(path, base_dir) if path.is_relative_to(base_dir) else path.name
    return (
        rel.replace("/", "_")
        .replace("\\", "_")
        .replace(":", "")
        .replace(" ", "_")
        .replace("%", "pct")
    )


def archive_path(args: argparse.Namespace) -> int:
    source = (args.base_dir / args.path).resolve() if not Path(args.path).is_absolute() else Path(args.path).resolve()
    if args.base_dir.resolve() not in source.parents and source != args.base_dir.resolve():
        print(f"Refusing to archive outside base dir: {source}", file=sys.stderr)
        return 2

    files = archive_file_items(source, csv_only=not args.all_files, base_dir=args.base_dir)
    print_file_summary(files, title=f"Archive source {posix_rel(source, args.base_dir)}")
    if args.dry_run:
        return 0

    paths = dist_paths(args.base_dir)
    chunks = chunk_items(files, int(args.max_zip_mb * 1024 * 1024))
    if not chunks:
        print("No matching files to archive.")
        return 0

    written: list[str] = []
    slug = archive_slug(source, args.base_dir)

    def archive_part(index: int, chunk: list[FileItem]) -> tuple[str | None, str]:
        check_cancelled()
        package_name = f"{slug}_part{index:03d}.zip"
        zip_path = paths["archives"] / package_name
        if zip_path.exists() and not args.force:
            return None, f"Skip existing archive: {zip_path}"
        if zip_path.exists() and args.force:
            ensure_safe_generated_path(zip_path, args.base_dir)
            zip_path.unlink()
        manifest = build_manifest(
            package_type="archive",
            package_name=package_name,
            files=chunk,
            with_hash=True,
            base_dir=args.base_dir,
            extra={
                "source_path": posix_rel(source, args.base_dir),
                "part": index,
                "parts": len(chunks),
                "csv_only": not args.all_files,
            },
        )
        create_zip(zip_path, chunk, manifest, base_dir=args.base_dir)
        check_cancelled()
        return zip_path.as_posix(), f"Wrote {zip_path}"

    tasks: list[Callable[[], tuple[str | None, str]]] = [
        (lambda index=index, chunk=chunk: archive_part(index, chunk)) for index, chunk in enumerate(chunks, start=1)
    ]
    writable_count = 0
    for index in range(1, len(chunks) + 1):
        zip_path = paths["archives"] / f"{slug}_part{index:03d}.zip"
        if args.force or not zip_path.exists():
            writable_count += 1

    worker_count = auto_worker_count(writable_count)
    if worker_count > 1:
        print(f"Parallel archive workers: {worker_count}")
    results = run_parallel_tasks(tasks, worker_count if writable_count > 1 else 1)

    for archive, message in results:
        print(message)
        if archive:
            written.append(archive)

    check_cancelled()
    index_path = paths["state"] / "archive_index.json"
    index_payload = load_previous_manifest(index_path) or {"archives": []}
    archives = index_payload.get("archives", [])
    if not isinstance(archives, list):
        archives = []
    archives.extend(
        {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "source_path": posix_rel(source, args.base_dir),
            "archive_path": archive,
        }
        for archive in written
    )
    index_payload["archives"] = archives
    write_json(index_path, index_payload)
    return 0


def safe_restore_target(member_name: str, base_dir: Path) -> Path | None:
    if "\\" in member_name:
        member_name = member_name.replace("\\", "/")
    if member_name == "manifest.json" or member_name.endswith("/"):
        return None
    prefix = f"{PACKAGE_ROOT_NAME}/"
    if not member_name.startswith(prefix):
        return None
    rel_name = member_name[len(prefix):]
    rel_path = Path(rel_name)
    if rel_path.is_absolute() or any(part in ("", ".", "..") for part in rel_path.parts):
        return None
    target = (base_dir / rel_path).resolve()
    base = base_dir.resolve()
    if target != base and base not in target.parents:
        return None
    return target


def scan_restore_zip(zip_path: Path, order: int, base_dir: Path) -> tuple[RestoreZipPlan | None, list[RestoreEntry], list[str], bool]:
    messages = [f"Restore archive: {zip_path}"]
    if not zip_path.exists():
        messages.append(f"  Missing zip: {zip_path}")
        return None, [], messages, True

    plan = RestoreZipPlan(zip_path=zip_path, order=order)
    entries: list[RestoreEntry] = []
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            try:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                messages.append(
                    "  Manifest: "
                    f"type={manifest.get('package_type', '(unknown)')} "
                    f"source={manifest.get('source_path', '(unknown)')} "
                    f"part={manifest.get('part', '-')}/{manifest.get('parts', '-')}"
                )
            except KeyError:
                messages.append("  Warning: manifest.json not found; restoring legal package-root files only.")
            except Exception as exc:
                messages.append(f"  Warning: could not read manifest.json: {exc}")

            for info in zf.infolist():
                check_cancelled()
                target = safe_restore_target(info.filename, base_dir)
                if target is None:
                    if info.filename != "manifest.json" and not info.is_dir():
                        plan.skipped_unsafe += 1
                    continue
                plan.valid += 1
                entries.append(RestoreEntry(info.filename, target, posix_rel(target, base_dir)))
    except zipfile.BadZipFile:
        messages.append(f"  Bad zip file: {zip_path}")
        return None, [], messages, True

    if plan.valid == 0:
        messages.append("  No valid package-root files found.")
        return plan, entries, messages, True
    return plan, entries, messages, False


def build_restore_plan(
    zip_paths: list[Path],
    *,
    base_dir: Path,
    overwrite: bool,
) -> tuple[list[RestoreZipPlan], list[str], int]:
    plans: list[RestoreZipPlan] = []
    messages: list[str] = []
    bad_zips = 0
    candidates: list[tuple[int, RestoreZipPlan, RestoreEntry]] = []

    for order, zip_path in enumerate(zip_paths):
        check_cancelled()
        plan, entries, zip_messages, is_bad = scan_restore_zip(zip_path, order, base_dir)
        messages.extend(zip_messages)
        if is_bad:
            bad_zips += 1
        if plan is None:
            continue
        plans.append(plan)
        candidates.extend((order, plan, entry) for entry in entries)

    selected: dict[str, tuple[RestoreZipPlan, RestoreEntry]] = {}
    if overwrite:
        for _order, plan, entry in candidates:
            selected[entry.target.as_posix().lower()] = (plan, entry)
        selected_ids = {(id(plan), entry.member_name, entry.target.as_posix().lower()) for plan, entry in selected.values()}
        for _order, plan, entry in candidates:
            key = entry.target.as_posix().lower()
            if (id(plan), entry.member_name, key) in selected_ids:
                plan.planned.append(entry)
            else:
                plan.skipped_duplicate += 1
    else:
        for _order, plan, entry in candidates:
            key = entry.target.as_posix().lower()
            if entry.target.exists():
                plan.skipped_existing += 1
            elif key in selected:
                plan.skipped_duplicate += 1
            else:
                selected[key] = (plan, entry)
                plan.planned.append(entry)

    return plans, messages, bad_zips


def restore_zip_plan(plan: RestoreZipPlan, *, dry_run: bool, overwrite: bool) -> RestoreZipResult:
    result = RestoreZipResult(
        valid=plan.valid,
        skipped_existing=plan.skipped_existing,
        skipped_duplicate=plan.skipped_duplicate,
        skipped_unsafe=plan.skipped_unsafe,
    )
    if not plan.planned:
        return result

    with zipfile.ZipFile(plan.zip_path, "r") as zf:
        for entry in plan.planned:
            check_cancelled()
            if entry.target.exists() and not overwrite:
                result.skipped_existing += 1
                if dry_run:
                    result.messages.append(f"  SKIP existing: {entry.rel_target}")
                continue
            if dry_run:
                action = "OVERWRITE" if entry.target.exists() and overwrite else "WRITE"
                result.messages.append(f"  {action}: {entry.rel_target}")
                result.written += 1
                continue
            entry.target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(entry.member_name, "r") as src, entry.target.open("wb") as dst:
                for chunk in iter(lambda: src.read(COPY_CHUNK_SIZE), b""):
                    check_cancelled()
                    dst.write(chunk)
            result.written += 1
            check_cancelled()
    return result


def restore_archive(args: argparse.Namespace) -> int:
    base_dir = args.base_dir.resolve()
    zip_paths = [Path(raw_zip).resolve() for raw_zip in args.zip]
    plans, scan_messages, bad_zips = build_restore_plan(zip_paths, base_dir=base_dir, overwrite=args.overwrite)
    for message in scan_messages:
        print(message)

    planned_count = sum(len(plan.planned or []) for plan in plans)
    worker_count = auto_worker_count(len([plan for plan in plans if plan.planned]))
    if not args.dry_run and len(zip_paths) > 1 and planned_count > 1 and worker_count > 1:
        print(f"Parallel restore workers: {worker_count}")
    else:
        worker_count = 1

    tasks: list[Callable[[], RestoreZipResult]] = [
        (lambda plan=plan: restore_zip_plan(plan, dry_run=args.dry_run, overwrite=args.overwrite)) for plan in plans
    ]
    try:
        results = run_parallel_tasks(tasks, worker_count)
    except PortableCancelled:
        print(
            "Restore stopped. Partial restore was not rolled back; "
            "already written files were left in place."
        )
        raise

    total_written = 0
    total_skipped_existing = 0
    total_skipped_duplicate = 0
    total_skipped_unsafe = 0
    total_valid = 0

    for plan, result in zip(plans, results):
        for message in result.messages or []:
            print(message)
        total_written += result.written
        total_skipped_existing += result.skipped_existing
        total_skipped_duplicate += result.skipped_duplicate
        total_skipped_unsafe += result.skipped_unsafe
        total_valid += result.valid
        print(
            "  Summary: "
            f"zip={plan.zip_path.name}, "
            f"valid={result.valid}, "
            f"{'would_write' if args.dry_run else 'written'}={result.written}, "
            f"skipped_existing={result.skipped_existing}, "
            f"skipped_duplicate={result.skipped_duplicate}, "
            f"skipped_unsafe={result.skipped_unsafe}"
        )

    print(
        "Restore summary: "
        f"valid={total_valid}, "
        f"{'would_write' if args.dry_run else 'written'}={total_written}, "
        f"skipped_existing={total_skipped_existing}, "
        f"skipped_duplicate={total_skipped_duplicate}, "
        f"skipped_unsafe={total_skipped_unsafe}, "
        f"bad_zips={bad_zips}"
    )
    return 2 if bad_zips else 0


def archive_runs(args: argparse.Namespace) -> int:
    root = (args.base_dir / args.root).resolve() if not Path(args.root).is_absolute() else Path(args.root).resolve()
    if not root.exists():
        print(f"Missing runs root: {root}", file=sys.stderr)
        return 2
    run_dirs = [path for path in root.iterdir() if path.is_dir()]
    run_dirs = sorted(run_dirs, key=lambda path: (path.stat().st_mtime, path.name), reverse=True)
    if args.limit:
        run_dirs = run_dirs[: args.limit]

    if not run_dirs:
        print("No run directories found.")
        return 0

    exit_code = 0
    for run_dir in run_dirs:
        sub_args = argparse.Namespace(
            base_dir=args.base_dir,
            path=posix_rel(run_dir, args.base_dir),
            max_zip_mb=args.max_zip_mb,
            all_files=args.all_files,
            dry_run=args.dry_run,
            force=args.force,
        )
        exit_code = max(exit_code, archive_path(sub_args))
    return exit_code


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build small active transfer packages and optional history archives for AIW_Boxva."
    )
    parser.add_argument("--base-dir", type=Path, default=BASE_DIR, help="AIW_Boxva base directory.")
    sub = parser.add_subparsers(dest="command", required=True)

    dry = sub.add_parser("dry-run", help="Show active package contents without writing files.")
    dry.set_defaults(func=dry_run)

    full = sub.add_parser("active-full", help="Create portable_active and active_full_YYYYMMDD_HHMM.zip.")
    full.add_argument("--dry-run", action="store_true", help="Only list files and sizes.")
    full.add_argument("--force", action="store_true", help="Overwrite an existing active_full zip with the same timestamp.")
    full.set_defaults(func=active_full)

    patch = sub.add_parser("active-patch", help="Create active_patch_YYYYMMDD_HHMM.zip from changed active files.")
    patch.add_argument("--since-manifest", help="Manifest to compare against. Defaults to portable_dist/state/active_latest_manifest.json.")
    patch.add_argument("--dry-run", action="store_true", help="Only list changed files and sizes.")
    patch.add_argument("--force", action="store_true", help="Overwrite an existing patch zip with the same timestamp.")
    patch.set_defaults(func=active_patch)

    archive_one = sub.add_parser("archive-path", help="Archive one history path into part zip files.")
    archive_one.add_argument("--path", required=True, help="Path relative to base-dir, for example BOX_OPT/runs/20260531_002756.")
    archive_one.add_argument("--max-zip-mb", type=float, default=512.0, help="Raw-size chunk limit per archive part.")
    archive_one.add_argument("--all-files", action="store_true", help="Archive all files. Default archives CSV files only.")
    archive_one.add_argument("--dry-run", action="store_true", help="Only list files and sizes.")
    archive_one.add_argument("--force", action="store_true", help="Overwrite existing archive zip parts.")
    archive_one.set_defaults(func=archive_path)

    archive_many = sub.add_parser("archive-runs", help="Archive immediate child run directories under a root.")
    archive_many.add_argument("--root", default="BOX_OPT/runs", help="Runs root relative to base-dir.")
    archive_many.add_argument("--limit", type=int, help="Only process the newest N run directories.")
    archive_many.add_argument("--max-zip-mb", type=float, default=512.0, help="Raw-size chunk limit per archive part.")
    archive_many.add_argument("--all-files", action="store_true", help="Archive all files. Default archives CSV files only.")
    archive_many.add_argument("--dry-run", action="store_true", help="Only list files and sizes.")
    archive_many.add_argument("--force", action="store_true", help="Overwrite existing archive zip parts.")
    archive_many.set_defaults(func=archive_runs)

    restore = sub.add_parser("restore-archive", help="Restore one or more archive zip files into base-dir.")
    restore.add_argument("--zip", action="append", required=True, help="Archive zip to restore. Repeat for part zips.")
    restore.add_argument("--dry-run", action="store_true", help="Only list restore actions without writing files.")
    restore.add_argument("--overwrite", action="store_true", help="Overwrite existing files. Default skips existing files.")
    restore.set_defaults(func=restore_archive)

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    args.base_dir = args.base_dir.resolve()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
