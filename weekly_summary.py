#!/usr/bin/env python3
"""
Weekly Vitals Summary
---------------------
Reads vitals.csv from the current week and prints a ranked summary of
the most expensive processes by avg CPU%, avg RAM, and total CPU time.
Writes the report to weekly_summary.txt.

Cron entry — runs Friday at 5:30 PM (add to `crontab -e`):
  30 17 * * 5 /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 /Users/kevinlan/Projects/vitals-monitor/weekly_summary.py >> /tmp/vitals-cron.log 2>&1
"""

import csv
import os
from collections import defaultdict
from datetime import datetime, timedelta


# ── Config ────────────────────────────────────────────────────────────────────

SCRIPT_DIR   = os.path.dirname(os.path.abspath(__file__))
CSV_PATH     = os.path.join(SCRIPT_DIR, "outputs", "vitals.csv")
REPORT_PATH  = os.path.join(SCRIPT_DIR, "outputs", "weekly_summary.txt")
TOP_N        = 15   # processes to show per category


# ── Helpers ───────────────────────────────────────────────────────────────────

def get_week_bounds() -> tuple[datetime, datetime]:
    """Return Monday 00:00 and Friday 23:59 of the current week."""
    today  = datetime.now()
    monday = today - timedelta(days=today.weekday())
    friday = monday + timedelta(days=4)
    start  = monday.replace(hour=0,  minute=0,  second=0,  microsecond=0)
    end    = friday.replace(hour=23, minute=59, second=59, microsecond=0)
    return start, end

def safe_float(val: str) -> float:
    try:
        return float(val)
    except (ValueError, TypeError):
        return 0.0

def fmt_secs(secs: float) -> str:
    """Format seconds into a human-readable string."""
    if secs >= 3600:
        return f"{secs/3600:.1f}h"
    if secs >= 60:
        return f"{secs/60:.1f}m"
    return f"{secs:.0f}s"

def output(lines: list, msg: str = "") -> None:
    print(msg)
    lines.append(msg)


# ── Load & filter CSV ─────────────────────────────────────────────────────────

def load_week_rows(csv_path: str, start: datetime, end: datetime) -> list[dict]:
    if not os.path.exists(csv_path):
        print(f"ERROR: {csv_path} not found.")
        return []
    rows = []
    with open(csv_path, newline="") as f:
        for row in csv.DictReader(f):
            try:
                ts = datetime.strptime(row["timestamp"], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if start <= ts <= end:
                rows.append(row)
    return rows


# ── Aggregate ─────────────────────────────────────────────────────────────────

def aggregate(rows: list[dict]) -> tuple[dict, dict, dict]:
    """
    Returns three dicts keyed by process name:
      cpu_pct:      {name: [samples]}   — for averaging snapshot CPU%
      ram_mb:       {name: [samples]}   — for averaging RAM
      cpu_time:     {name: total_secs}  — summed delta CPU seconds across week
    """
    cpu_pct_map  = defaultdict(list)
    ram_mb_map   = defaultdict(list)
    cpu_time_map = defaultdict(float)

    # Discover how many ranked slots exist in the CSV
    if not rows:
        return cpu_pct_map, ram_mb_map, cpu_time_map

    headers = list(rows[0].keys())
    cpu_ranks     = sorted({int(h.split("_rank")[1].split("_")[0])
                             for h in headers if h.startswith("cpu_rank") and h.endswith("_name")})
    ram_ranks     = sorted({int(h.split("_rank")[1].split("_")[0])
                             for h in headers if h.startswith("ram_rank") and h.endswith("_name")})
    cputime_ranks = sorted({int(h.split("_rank")[1].split("_")[0])
                             for h in headers if h.startswith("cputime_rank") and h.endswith("_name")})

    for row in rows:
        for i in cpu_ranks:
            name = row.get(f"cpu_rank{i}_name", "").strip()
            val  = safe_float(row.get(f"cpu_rank{i}_pct", ""))
            if name:
                cpu_pct_map[name].append(val)

        for i in ram_ranks:
            name = row.get(f"ram_rank{i}_name", "").strip()
            val  = safe_float(row.get(f"ram_rank{i}_mb", ""))
            if name:
                ram_mb_map[name].append(val)

        for i in cputime_ranks:
            name = row.get(f"cputime_rank{i}_name", "").strip()
            val  = safe_float(row.get(f"cputime_rank{i}_secs", ""))
            if name:
                cpu_time_map[name] += val

    return cpu_pct_map, ram_mb_map, cpu_time_map


# ── Report ────────────────────────────────────────────────────────────────────

def build_report(rows: list[dict], start: datetime, end: datetime) -> str:
    lines = []
    week_str = f"{start.strftime('%b %d')} – {end.strftime('%b %d, %Y')}"

    output(lines, "=" * 62)
    output(lines, f"  WEEKLY VITALS SUMMARY   {week_str}")
    output(lines, "=" * 62)
    output(lines, f"  Samples collected : {len(rows)}")

    if not rows:
        output(lines, "  No data found for this week.")
        return "\n".join(lines)

    # System-level averages
    avg_cpu = round(sum(safe_float(r["cpu_total_pct"]) for r in rows) / len(rows), 1)
    avg_ram = round(sum(safe_float(r["ram_used_pct"])  for r in rows) / len(rows), 1)
    peak_cpu = max(safe_float(r["cpu_total_pct"]) for r in rows)
    peak_ram = max(safe_float(r["ram_used_pct"])  for r in rows)

    output(lines)
    output(lines, "  SYSTEM AVERAGES")
    output(lines, f"  {'Avg CPU':<25} {avg_cpu}%   (peak {peak_cpu}%)")
    output(lines, f"  {'Avg RAM used':<25} {avg_ram}%   (peak {peak_ram}%)")

    cpu_pct_map, ram_mb_map, cpu_time_map = aggregate(rows)

    # ── Top by avg snapshot CPU% ──
    output(lines)
    output(lines, "  TOP PROCESSES BY AVERAGE CPU%")
    output(lines, f"  {'Process':<40} {'Avg CPU%':>10}  {'Appearances':>12}")
    output(lines, "  " + "-" * 58)
    ranked = sorted(
        [(n, round(sum(v)/len(v), 1), len(v)) for n, v in cpu_pct_map.items()],
        key=lambda x: x[1], reverse=True
    )[:TOP_N]
    for name, avg, count in ranked:
        output(lines, f"  {name:<40} {avg:>9}%  {count:>11}x")

    # ── Top by avg RAM ──
    output(lines)
    output(lines, "  TOP PROCESSES BY AVERAGE RAM")
    output(lines, f"  {'Process':<40} {'Avg RAM':>10}  {'Appearances':>12}")
    output(lines, "  " + "-" * 58)
    ranked = sorted(
        [(n, round(sum(v)/len(v), 1), len(v)) for n, v in ram_mb_map.items()],
        key=lambda x: x[1], reverse=True
    )[:TOP_N]
    for name, avg, count in ranked:
        output(lines, f"  {name:<40} {avg:>8} MB  {count:>11}x")

    # ── Top by total CPU time ──
    output(lines)
    output(lines, "  TOP PROCESSES BY TOTAL CPU TIME THIS WEEK")
    output(lines, "  (cumulative seconds of actual CPU work between samples)")
    output(lines, f"  {'Process':<40} {'CPU Time':>10}")
    output(lines, "  " + "-" * 58)
    ranked = sorted(cpu_time_map.items(), key=lambda x: x[1], reverse=True)[:TOP_N]
    for name, secs in ranked:
        output(lines, f"  {name:<40} {fmt_secs(secs):>10}")

    # ── Reduction tips ──
    output(lines)
    output(lines, "  REDUCTION TIPS")
    output(lines, "  " + "-" * 58)

    top_cpu_name  = ranked[0][0] if ranked else None
    top_ram_entry = sorted([(n, round(sum(v)/len(v),1)) for n, v in ram_mb_map.items()],
                           key=lambda x: x[1], reverse=True)
    top_ram_name  = top_ram_entry[0][0] if top_ram_entry else None

    tips = [
        f"  · '{top_cpu_name}' consumed the most CPU time this week — consider"
        f" quitting it when idle or checking for runaway background tasks."
        if top_cpu_name else None,
        f"  · '{top_ram_name}' had the highest average RAM — if it runs in the"
        f" background, close it when not in use."
        if top_ram_name and top_ram_name != top_cpu_name else None,
        "  · Processes appearing in the top 5 every sample are always-on"
        " hogs — check if they have 'low power' or background-refresh settings.",
        "  · Consider Activity Monitor > Energy tab for battery impact details.",
    ]
    for tip in tips:
        if tip:
            output(lines, tip)

    output(lines)
    output(lines, "=" * 62)
    output(lines, f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    output(lines, "=" * 62)

    return "\n".join(lines)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    start, end = get_week_bounds()
    rows       = load_week_rows(CSV_PATH, start, end)
    report     = build_report(rows, start, end)

    with open(REPORT_PATH, "w") as f:
        f.write(report + "\n")

    print(f"\nReport saved to {REPORT_PATH}")


if __name__ == "__main__":
    main()
