# Vitals Monitor

Lightweight macOS system monitor that logs CPU/RAM/swap snapshots and top processes to CSV, then generates a weekly summary report.

## What It Does

`monitor.py`:
- Captures system-level CPU, RAM, and swap usage.
- Records top processes by instant CPU%, RAM (MB), and CPU time consumed since the previous run.
- Appends each sample to `outputs/vitals.csv`.
- Writes human-readable logs to `outputs/vitals.log.txt`.

`weekly_summary.py`:
- Reads the current week's rows from `outputs/vitals.csv` (Monday-Friday).
- Produces rankings for average CPU%, average RAM, and total CPU time this week.
- Writes a report to `outputs/weekly_summary.txt`.

## Requirements

- macOS
- Python 3.10+ (tested with Python 3.13)
- `psutil`

Install dependency:

```bash
python3 -m pip install psutil
```

## Setup

From the project root:

```bash
mkdir -p outputs
python3 monitor.py
```

The first run creates `outputs/vitals.csv` (header + first sample) and initializes `outputs/cpu_time_baseline.json`.

## Usage

Collect one sample:

```bash
python3 monitor.py
```

Generate weekly summary:

```bash
python3 weekly_summary.py
```

## Output Files

- `outputs/vitals.csv`: structured sample data for analysis/reporting
- `outputs/vitals.log.txt`: append-only run logs
- `outputs/cpu_time_baseline.json`: previous snapshot used to compute CPU-time deltas
- `outputs/weekly_summary.txt`: weekly ranked report

## Cron (Optional)

Open crontab:

```bash
crontab -e
```

Example entries (replace `/ABSOLUTE/PATH/TO/vitals-monitor`):

```cron
# Collect samples at 9:30, 12:30, 15:30, 17:30 on weekdays
30 9,12,15,17 * * 1-5 /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 /Users/kevinlan/Projects/vitals-monitor/monitor.py >> /tmp/vitals-cron.log 2>&1

# Generate summary every Friday at 17:30
30 17 * * 5 /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 /Users/kevinlan/Projects/vitals-monitor/weekly_summary.py >> /tmp/vitals-cron.log 2>&1
```

## CSV Schema (High Level)

Each row includes:

- Timestamp and system vitals: `timestamp`, `cpu_total_pct`, `ram_used_gb`, `ram_total_gb`, `ram_used_pct`, `swap_used_gb`, `swap_total_gb`
- Top process slots (`N=5` by default):
- `cpu_rank{i}_name`, `cpu_rank{i}_pct`
- `ram_rank{i}_name`, `ram_rank{i}_mb`
- `cputime_rank{i}_name`, `cputime_rank{i}_secs`

## Notes & Troubleshooting

- If you see `ERROR: psutil not installed`, run the install command with the exact Python executable shown in the error.
- On some macOS setups, process-level stats may be restricted by permissions. In that case, system-level values still log, while process ranking sections can be empty.
- Swap stats can be unavailable on some environments; the script falls back to `0.0` values instead of crashing.
