"""Daily, idempotent settlement and next-draw registration for the prospective log.

The script:
  1. fetches Macau results from the same public API used for the research;
  2. validates any new draw and appends it to an automation-owned history;
  3. settles pending rows in forecast_log.csv from actual results;
  4. appends next-draw forecasts for the fixed, pre-registered models;
  5. writes status/error records.

It never edits a previously registered forecast or changes a model definition.
No bets are placed by this script.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
LOG = ROOT / "forecast_log.csv"
HISTORY = ROOT / "macau_history.json"
STATUS = ROOT / "status.json"
RUN_LOG = ROOT / "automation_log.jsonl"
TZ = ZoneInfo("Asia/Shanghai")
API = "https://api22.4c9api2.com/api/v1/liuhe/history"
FIELDS = [
    "registered_at", "target_issue", "target_date", "model_id", "target_type",
    "forecast", "baseline_probability", "historical_exploratory_rate", "role",
    "result", "settled_at", "actual_numbers", "actual_special",
]
MODEL_ORDER = [
    "B0", "C6_cold85", "T7_H2", "T7_new7input",
    "ZFull26", "ZH2", "ZRecent", "BZ_G1",
]
HIST_META = {
    "B0": ("benchmark", "0.510204"),
    "C6_cold85": ("primary_candidate", "0.5406"),
    "T7_H2": ("exploratory", "0.7006_in_H2"),
    "T7_new7input": ("exploratory", "0.5846_all"),
    "ZFull26": ("exploratory", "0.5754_in_2026"),
    "ZH2": ("exploratory", "0.6215_in_H2"),
    "ZRecent": ("exploratory", "0.6471_in_last3m"),
    "BZ_G1": ("benchmark", "0.5663_all"),
}
C49_7 = math.comb(49, 7)


def api_page(year: int, page: int) -> dict:
    query = urllib.parse.urlencode(
        {"year": year, "lotteryType": 2, "sort": "desc", "page": page,
         "_": int(time.time() * 1000)}
    )
    req = urllib.request.Request(
        f"{API}?{query}",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
            "Accept": "application/json", "Accept-Language": "zh-CN,zh;q=0.9",
            "Cache-Control": "no-cache",
        },
    )
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=25, context=ctx) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("status") != 20000 or not isinstance(payload.get("data"), dict):
        raise RuntimeError(f"unexpected API response: {str(payload)[:200]}")
    return payload["data"]


def fetch_recent(years: list[int], known: set[tuple[int, int]]) -> list[dict]:
    found: dict[tuple[int, int], dict] = {}
    for year in years:
        page = 1
        while page <= 80:
            envelope = api_page(year, page)
            batch = envelope.get("data", [])
            if not batch:
                break
            if any((int(r["year"]), int(r["issue"])) in known for r in batch):
                for r in batch:
                    key = (int(r["year"]), int(r["issue"]))
                    if key not in known and int(r["year"]) == year:
                        found[key] = r
                break
            for r in batch:
                key = (int(r["year"]), int(r["issue"]))
                if int(r["year"]) == year:
                    found[key] = r
            if not envelope.get("next_page_url"):
                break
            page += 1
            time.sleep(0.08)
    return [found[k] for k in sorted(found)]


def normalize(record: dict) -> dict:
    nums = [int(x) for x in str(record["number"]).split()]
    if len(nums) != 7 or len(set(nums)) != 7 or any(n < 1 or n > 49 for n in nums):
        raise ValueError(f"bad numbers: {record.get('number')}")
    special = int(record["te_attr"]["number"])
    if special != nums[6]:
        raise ValueError("te_attr does not match seventh number")
    if int(record["total_attr"]["total"]) != sum(nums):
        raise ValueError("total_attr does not match sum")
    dt = date.fromisoformat(record["lotteryTime"])
    year, issue = int(record["year"]), int(record["issue"])
    if year != dt.year or issue != dt.timetuple().tm_yday:
        raise ValueError(f"year/issue does not match calendar date: {year}/{issue}/{dt}")
    return {"year": year, "issue": issue, "date": str(dt), "regular": nums[:6], "special": special}


def load_history(initialize: bool) -> list[dict]:
    if HISTORY.exists():
        value = json.loads(HISTORY.read_text(encoding="utf-8"))
    elif initialize:
        # One-time bootstrap from the already validated research data.
        csv_path = ROOT.parent / "data" / "lottery_draws_clean.csv"
        value = []
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["lottery"] != "澳门六合彩":
                    continue
                value.append({
                    "year": int(row["year"]), "issue": int(row["issue"]),
                    "date": row["date"],
                    "regular": [int(row[f"regular_{i}"]) for i in range(1, 7)],
                    "special": int(row["special"]),
                })
        value.sort(key=lambda r: (r["year"], r["date"], r["issue"]))
        HISTORY.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        raise FileNotFoundError(f"missing {HISTORY}; run once with --initialize")
    return value


def append_new(history: list[dict], raw_records: list[dict]) -> list[dict]:
    seen = {(r["year"], r["issue"]) for r in history}
    new = [r for r in raw_records if (int(r["year"]), int(r["issue"])) not in seen]
    if not new:
        return []
    prev = history[-1]
    prev_date = date.fromisoformat(prev["date"])
    appended = []
    for raw in sorted(new, key=lambda r: (int(r["year"]), int(r["issue"]), r["lotteryTime"])):
        rec = normalize(raw)
        expected_date = prev_date + timedelta(days=1)
        if date.fromisoformat(rec["date"]) != expected_date:
            raise ValueError(
                f"non-contiguous new draw: after {prev_date} got {rec['date']}; stop for manual review"
            )
        if rec["issue"] != expected_date.timetuple().tm_yday:
            raise ValueError("new issue does not match day-of-year")
        prev_date = expected_date
        prev = rec
        appended.append(rec)
    history.extend(appended)
    return appended


def group_of(number: int) -> int:
    return (number - 1) % 12 + 1


def p_any7_for_tail(digit: int) -> float:
    m = 4 if digit == 0 else 5
    return 1 - math.comb(49 - m, 7) / C49_7


def p_any7_for_group(group: int) -> float:
    m = 5 if group == 1 else 4
    return 1 - math.comb(49 - m, 7) / C49_7


def result_for(row: dict, actual: dict) -> str:
    numbers = actual["regular"] + [actual["special"]]
    forecast = str(row["forecast"]).strip()
    target = row["target_type"]
    if target == "special_zodiac_six":
        chosen = {int(x) for x in forecast.split(",")}
        return "hit" if group_of(actual["special"]) in chosen else "miss"
    if target == "any7_tail":
        return "hit" if int(forecast) in {n % 10 for n in numbers} else "miss"
    if target == "any7_zodiac":
        return "hit" if int(forecast) in {group_of(n) for n in numbers} else "miss"
    raise ValueError(f"unknown target_type: {target}")


def next_models(history: list[dict], target_date: date) -> list[dict]:
    last = history[-1]
    x = last["regular"] + [last["special"]]
    target_issue = target_date.timetuple().tm_yday
    result: list[dict] = []

    def add(model_id: str, target_type: str, forecast: object, baseline: float) -> None:
        role, exploratory = HIST_META[model_id]
        result.append({
            "target_issue": str(target_issue), "target_date": str(target_date),
            "model_id": model_id, "target_type": target_type,
            "forecast": forecast, "baseline_probability": f"{baseline:.6f}",
            "historical_exploratory_rate": exploratory, "role": role,
            "result": "pending", "settled_at": "", "actual_numbers": "", "actual_special": "",
        })

    add("B0", "special_zodiac_six", "1,2,3,4,5,6", 25 / 49)
    # C6: fixed group 1 + the five least frequent other groups in the prior 85 specials.
    counts = {g: 0 for g in range(1, 13)}
    for row in history[-85:]:
        counts[group_of(row["special"])] += 1
    rest = {g: counts[g] for g in range(2, 13)}
    cutoff = sorted(rest.values())[4]
    lower = [g for g in range(2, 13) if rest[g] < cutoff]
    tied = [g for g in range(2, 13) if rest[g] == cutoff]
    need = 5 - len(lower)
    rng = random.Random(f"C6|{target_date.isoformat()}|{target_issue}")
    chosen_other = lower + rng.sample(tied, need)
    c6_groups = sorted([1] + chosen_other)
    add("C6_cold85", "special_zodiac_six", ",".join(map(str, c6_groups)), 25 / 49)

    # Tail formulas. x indices are zero-based: x3=x[2], x5=x[4], x6=x[5], x7=x[6].
    t_h2 = (x[0] + x[1] + x[2] + x[4] + x[5] + 8) % 10
    t_new = (x[3] + x[6] + 5) % 10
    add("T7_H2", "any7_tail", str(t_h2), p_any7_for_tail(t_h2))
    add("T7_new7input", "any7_tail", str(t_new), p_any7_for_tail(t_new))

    z_full = ((x[2] * x[4] + 9) % 12) + 1
    z_h2 = ((x[3] * x[4]) % 12) + 1
    z_recent = ((x[5] + 4) % 12) + 1
    add("ZFull26", "any7_zodiac", str(z_full), p_any7_for_group(z_full))
    add("ZH2", "any7_zodiac", str(z_h2), p_any7_for_group(z_h2))
    add("ZRecent", "any7_zodiac", str(z_recent), p_any7_for_group(z_recent))
    add("BZ_G1", "any7_zodiac", "1", p_any7_for_group(1))
    return result


def process_log(history: list[dict], now_iso: str) -> dict:
    rows = list(csv.DictReader(LOG.open("r", encoding="utf-8-sig", newline="")))
    for row in rows:
        for f in FIELDS:
            row.setdefault(f, "")
        if not row["result"]:
            row["result"] = "pending"
    by_key = {(r["year"], r["issue"]): r for r in history}
    settled = []
    for row in rows:
        if row["result"] != "pending":
            continue
        target_year = date.fromisoformat(row["target_date"]).year
        actual = by_key.get((target_year, int(row["target_issue"])))
        if actual is None:
            continue
        row["result"] = result_for(row, actual)
        row["settled_at"] = now_iso
        row["actual_special"] = str(actual["special"])
        row["actual_numbers"] = " ".join(f"{n:02d}" for n in actual["regular"] + [actual["special"]])
        settled.append((row["target_issue"], row["model_id"], row["result"]))

    last = history[-1]
    last_date = date.fromisoformat(last["date"])
    next_date = last_date + timedelta(days=1)
    next_key = (next_date.year, next_date.timetuple().tm_yday)
    existing = {(date.fromisoformat(r["target_date"]).year, int(r["target_issue"]))
                for r in rows}
    added = []
    if next_key not in existing:
        forecasts = next_models(history, next_date)
        for row in forecasts:
            row["registered_at"] = now_iso
        rows.extend(forecasts)
        added = [(r["target_issue"], r["model_id"], r["forecast"]) for r in forecasts]

    tmp = LOG.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, LOG)
    return {"settled": settled, "added": added, "rows": len(rows)}


def append_event(event: dict) -> None:
    with RUN_LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--initialize", action="store_true")
    parser.add_argument("--no-network", action="store_true", help="test only: process existing history")
    args = parser.parse_args()
    now = datetime.now(TZ)
    now_iso = now.isoformat(timespec="seconds")
    try:
        history = load_history(args.initialize)
        newest = history[-1]
        appended: list[dict] = []
        if not args.no_network:
            known = {(r["year"], r["issue"]) for r in history}
            raw = fetch_recent(sorted({now.year, now.year - 1}), known)
            appended = append_new(history, raw)
            if appended:
                tmp = HISTORY.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, HISTORY)
        processed = process_log(history, now_iso)
        latest = history[-1]
        status = {
            "last_run": now_iso, "status": "ok",
            "new_draws": [{"year": r["year"], "issue": r["issue"], "date": r["date"],
                           "numbers": r["regular"] + [r["special"]]} for r in appended],
            "latest_issue": latest["issue"], "latest_date": latest["date"],
            "settled": processed["settled"], "added": processed["added"],
            "log_rows": processed["rows"],
            "next_target_issue": str((date.fromisoformat(latest["date"]) + timedelta(days=1)).timetuple().tm_yday),
            "next_target_date": str(date.fromisoformat(latest["date"]) + timedelta(days=1)),
        }
        STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
        append_event(status)
        from render_dashboard import render as render_dashboard
        render_dashboard()
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        error = {"last_run": now_iso, "status": "error", "error": f"{type(exc).__name__}: {exc}"}
        STATUS.write_text(json.dumps(error, ensure_ascii=False, indent=2), encoding="utf-8")
        append_event(error)
        try:
            from render_dashboard import render as render_dashboard
            render_dashboard()
        except Exception:
            pass
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
