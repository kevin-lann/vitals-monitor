#!/usr/bin/env python3
"""
Mac Vitals Monitor
------------------
Collects CPU%, RAM, and cumulative CPU time per process. Appends to vitals.csv and vitals.log.txt.

Cron entry (run `crontab -e`):
  30 9,12,15,17 * * 1-5 /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 /Users/kevinlan/Projects/vitals-monitor/monitor.py >> /tmp/vitals-cron.log 2>&1
"""

import csv
import json
import os
import sys
from datetime import datetime

try:
    import psutil
except ImportError:
    print(f"ERROR: psutil not installed for {sys.executable}. Run: {sys.executable} -m pip install psutil")
    sys.exit(1)


# ── Config ────────────────────────────────────────────────────────────────────

SCRIPT_DIR    = os.path.dirname(os.path.abspath(__file__))
CSV_PATH      = os.path.join(SCRIPT_DIR, "outputs", "vitals.csv")
LOG_PATH      = os.path.join(SCRIPT_DIR, "outputs", "vitals.log.txt")
CPU_TIME_PATH = os.path.join(SCRIPT_DIR, "outputs", "cpu_time_baseline.json")  # persists across runs
TOP_N         = 5
CPU_INTERVAL  = 1.0


# ── CSV schema ────────────────────────────────────────────────────────────────

BASE_FIELDS = [
    "timestamp",
    "cpu_total_pct",
    "ram_used_gb",
    "ram_total_gb",
    "ram_used_pct",
    "swap_used_gb",
    "swap_total_gb",
]

def build_csv_fields() -> list:
    fields = BASE_FIELDS[:]
    for i in range(1, TOP_N + 1):
        fields += [f"cpu_rank{i}_name", f"cpu_rank{i}_pct"]
    for i in range(1, TOP_N + 1):
        fields += [f"ram_rank{i}_name", f"ram_rank{i}_mb"]
    # Cumulative CPU time columns (top N by cpu_time_delta since last run)
    for i in range(1, TOP_N + 1):
        fields += [f"cputime_rank{i}_name", f"cputime_rank{i}_secs"]
    return fields

CSV_FIELDS = build_csv_fields()


# ── Helpers ───────────────────────────────────────────────────────────────────

def bytes_to_gb(b: int) -> float:
    return round(b / (1024 ** 3), 2)

def bytes_to_mb(b: int) -> float:
    return round(b / (1024 ** 2), 1)

def log(msg: str = "") -> None:
    """Print to stdout and append to vitals.log.txt."""
    print(msg)
    with open(LOG_PATH, "a") as f:
        f.write(msg + "\n")


# ── Cumulative CPU time ───────────────────────────────────────────────────────

def load_baseline() -> dict:
    """Load the last-run cpu_times snapshot keyed by process name."""
    if not os.path.exists(CPU_TIME_PATH):
        return {}
    try:
        with open(CPU_TIME_PATH) as f:
            return json.load(f)
    except Exception:
        return {}

def save_baseline(snapshot: dict) -> None:
    with open(CPU_TIME_PATH, "w") as f:
        json.dump(snapshot, f)

def collect_cpu_time_delta(baseline: dict) -> tuple[list[dict], dict]:
    """
    For each running process, read total CPU seconds (user + system).
    Compute delta vs baseline snapshot saved from the last run.
    Returns top N by delta, and the new snapshot to persist.
    """
    current = {}
    try:
        for p in psutil.process_iter(["pid", "name", "cpu_times"]):
            try:
                info   = p.info
                times  = info["cpu_times"]
                if not times:
                    continue
                name   = info["name"] or "unknown"
                total  = round(times.user + times.system, 2)
                # Key by "name:pid" so two instances of the same app are tracked separately
                key    = f"{name}:{info['pid']}"
                current[key] = {"name": name, "total": total}
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, PermissionError, OSError):
                continue
    except (PermissionError, OSError):
        return [], baseline

    # Compute delta: cpu seconds consumed between this run and last run
    deltas = []
    for key, val in current.items():
        prev_total = baseline.get(key, {}).get("total", val["total"])  # default = 0 delta if new
        delta = round(val["total"] - prev_total, 2)
        if delta > 0:
            deltas.append({"name": val["name"], "cpu_time_delta_secs": delta})

    # Aggregate by name (multiple PIDs of same app, e.g. Chrome helpers)
    aggregated = {}
    for d in deltas:
        n = d["name"]
        aggregated[n] = round(aggregated.get(n, 0) + d["cpu_time_delta_secs"], 2)

    top = sorted(
        [{"name": n, "cpu_time_delta_secs": s} for n, s in aggregated.items()],
        key=lambda x: x["cpu_time_delta_secs"],
        reverse=True
    )[:TOP_N]

    return top, current


# ── Snapshot CPU% and RAM ─────────────────────────────────────────────────────

def collect_process_stats() -> tuple:
    procs = []
    try:
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            try:
                info = p.info
                mem  = info["memory_info"]
                procs.append({
                    "name":    info["name"] or "unknown",
                    "pid":     info["pid"],
                    "cpu_pct": info["cpu_percent"] or 0.0,
                    "ram_mb":  bytes_to_mb(mem.rss) if mem else 0.0,
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, PermissionError, OSError):
                continue
    except (PermissionError, OSError):
        return [], []

    top_cpu = sorted(procs, key=lambda x: x["cpu_pct"], reverse=True)[:TOP_N]
    top_ram = sorted(procs, key=lambda x: x["ram_mb"],  reverse=True)[:TOP_N]
    return top_cpu, top_ram


# ── CSV helpers ───────────────────────────────────────────────────────────────

def ensure_csv_header(path: str) -> None:
    if not os.path.exists(path):
        with open(path, "w", newline="") as f:
            csv.DictWriter(f, fieldnames=CSV_FIELDS).writeheader()
        log(f"  Created new CSV: {path}")

def append_row(path: str, row: dict) -> None:
    with open(path, "a", newline="") as f:
        csv.DictWriter(f, fieldnames=CSV_FIELDS).writerow(row)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log(f"[{timestamp}] Collecting vitals...")

    # System CPU
    psutil.cpu_percent(interval=None)
    cpu_total = psutil.cpu_percent(interval=CPU_INTERVAL)

    # RAM
    vm           = psutil.virtual_memory()
    ram_used_gb  = bytes_to_gb(vm.used)
    ram_total_gb = bytes_to_gb(vm.total)
    ram_pct      = vm.percent

    # Swap
    try:
        sw            = psutil.swap_memory()
        swap_used_gb  = bytes_to_gb(sw.used)
        swap_total_gb = bytes_to_gb(sw.total)
    except OSError:
        swap_used_gb  = 0.0
        swap_total_gb = 0.0

    # Snapshot CPU% + RAM per process
    top_cpu, top_ram = collect_process_stats()

    # Cumulative CPU time delta since last run
    baseline = load_baseline()
    top_cputime, new_snapshot = collect_cpu_time_delta(baseline)
    save_baseline(new_snapshot)

    # Build CSV row
    row = {
        "timestamp":     timestamp,
        "cpu_total_pct": cpu_total,
        "ram_used_gb":   ram_used_gb,
        "ram_total_gb":  ram_total_gb,
        "ram_used_pct":  ram_pct,
        "swap_used_gb":  swap_used_gb,
        "swap_total_gb": swap_total_gb,
    }
    for i, p in enumerate(top_cpu, start=1):
        row[f"cpu_rank{i}_name"] = p["name"]
        row[f"cpu_rank{i}_pct"]  = p["cpu_pct"]
    for i, p in enumerate(top_ram, start=1):
        row[f"ram_rank{i}_name"] = p["name"]
        row[f"ram_rank{i}_mb"]   = p["ram_mb"]
    for i, p in enumerate(top_cputime, start=1):
        row[f"cputime_rank{i}_name"] = p["name"]
        row[f"cputime_rank{i}_secs"] = p["cpu_time_delta_secs"]

    ensure_csv_header(CSV_PATH)
    append_row(CSV_PATH, row)

    # Log output
    log(f"  CPU total : {cpu_total}%")
    log(f"  RAM       : {ram_used_gb} / {ram_total_gb} GB  ({ram_pct}%)")
    log(f"  Swap      : {swap_used_gb} / {swap_total_gb} GB")
    log(f"  Top by CPU%:")
    for i, p in enumerate(top_cpu, start=1):
        log(f"    {i}. {p['name']:<45} {p['cpu_pct']}%")
    log(f"  Top by RAM:")
    for i, p in enumerate(top_ram, start=1):
        log(f"    {i}. {p['name']:<45} {p['ram_mb']} MB")
    log(f"  Top by CPU time since last run:")
    for i, p in enumerate(top_cputime, start=1):
        log(f"    {i}. {p['name']:<45} {p['cpu_time_delta_secs']}s")
    log(f"  Appended to {CSV_PATH}")
    log("-" * 60)


if __name__ == "__main__":
    main()
