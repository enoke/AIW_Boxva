# Portable transfer workflow

This project can be transferred in two layers:

- Active package: small working copy for GUI, charting, parameters, `Recent_setting` recent-entry settings, and current optimizer summaries.
- Archives: optional history packages for old raw backtest CSV files.

The active package intentionally does not include heavy raw result folders such as full `BOX_OPT/runs` details.

## Commands

Run commands from `AIW_Boxva_20260601/AIW_Boxva`.

```powershell
python .\cloud_portable_packager.py dry-run
```

Shows what would be included in the active package.

```powershell
python .\cloud_portable_packager.py active-full
```

Creates:

- `portable_dist/portable_active/`
- `portable_dist/packages/active_full_YYYYMMDD.zip`
- `portable_dist/state/active_latest_manifest.json`

Use this zip for the first transfer to a new local machine.

```powershell
python .\cloud_portable_packager.py active-patch
```

Creates `portable_dist/packages/active_patch_YYYYMMDD_HHMM.zip` with files changed since the last active manifest.
Use this for routine updates after a full package has already been applied.

```powershell
python .\cloud_portable_packager.py archive-runs --dry-run --limit 1
```

Shows the newest historical run CSV files that would be archived.

```powershell
python .\cloud_portable_packager.py archive-path --path BOX_OPT/runs/20260531_002756
```

Archives one historical run into `portable_dist/archives/*.zip`. By default this archives CSV files only.
Use `--all-files` if you also want charts and logs in that history archive.

## Recommended routine

1. Run `dry-run` and confirm the active package size.
2. Run `active-full` for the first cloud upload.
3. On other machines, download and unzip the active package.
4. For later updates, run `active-patch` and upload only the patch zip.
5. Archive historical runs only once, then upload the archive zip files when needed.

## Notes

- The tool writes only under `portable_dist`.
- It does not delete original backtest data.
- Each package includes `manifest.json` with file paths, sizes, modification times, and SHA-256 hashes.
- Sensitive broker files such as `.pfx` and `.rar` are excluded from active packages by default.
