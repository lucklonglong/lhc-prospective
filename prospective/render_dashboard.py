"""Render the phone-friendly static dashboard from the append-only CSV ledger."""

from __future__ import annotations

import csv
import html
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DOCS = REPO / "docs"
TZ = ZoneInfo("Asia/Shanghai")

MODEL_NAMES = {
    "C6_cold85": ("冷特码六肖 · 主候选", "主候选 H6"),
    "B0": ("固定六组 · 对照", "基准"),
    "T7_H2": ("下半年尾数公式", "尾数"),
    "T7_new7input": ("七位输入尾数公式", "尾数"),
    "ZFull26": ("2026全年生肖公式", "生肖"),
    "ZH2": ("下半年生肖公式", "生肖"),
    "ZRecent": ("近3个月生肖公式", "生肖"),
    "BZ_G1": ("固定第1组 · 对照", "基准"),
}
ORDER = ["C6_cold85", "B0", "T7_H2", "T7_new7input", "ZFull26", "ZH2", "ZRecent", "BZ_G1"]
GROUPS = [
    ("六肖猜特码", "special_zodiac_six", "猜特码生肖；所选6组至少包含1个命中组"),
    ("下一期7码内出现某尾数", "any7_tail", "预测一个尾数；6个平码或特码出现该尾即命中"),
    ("下一期7码内出现某生肖组", "any7_zodiac", "预测一个生肖组；7码中任一号码属于该组即命中"),
]
GROUP_ORDER = ["C6_cold85", "B0", "T7_H2", "T7_new7input", "ZRecent", "ZFull26", "ZH2", "BZ_G1"]


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def fmt_forecast(row: dict) -> str:
    value = row["forecast"].strip()
    if row["target_type"] == "special_zodiac_six":
        return "第 " + "、".join(value.split(",")) + " 组"
    if row["target_type"] == "any7_tail":
        return value + " 尾"
    return "第 " + value + " 组"


def render() -> Path:
    rows = list(csv.DictReader((ROOT / "forecast_log.csv").open("r", encoding="utf-8-sig", newline="")))
    status = json.loads((ROOT / "status.json").read_text(encoding="utf-8"))
    history = json.loads((ROOT / "macau_history.json").read_text(encoding="utf-8"))
    last = history[-1]
    pending = [r for r in rows if r["result"] == "pending"]
    target = pending[0] if pending else None
    target_issue = target["target_issue"] if target else status.get("next_target_issue", "—")
    target_date = target["target_date"] if target else status.get("next_target_date", "—")
    settled = [r for r in rows if r["result"] in ("hit", "miss")]

    by_model: dict[str, list[dict]] = defaultdict(list)
    for row in settled:
        by_model[row["model_id"]].append(row)
    summary_rows = []
    for model_id in ORDER:
        records = by_model.get(model_id, [])
        if not records:
            continue
        hits = sum(r["result"] == "hit" for r in records)
        baseline = sum(float(r["baseline_probability"]) for r in records) / len(records)
        summary_rows.append(
            "<tr>"
            f"<td>{esc(MODEL_NAMES[model_id][0])}</td>"
            f"<td class='num'>{len(records)}</td>"
            f"<td class='num'>{hits}</td>"
            f"<td class='num'><strong>{hits / len(records):.1%}</strong></td>"
            f"<td class='num'>{baseline:.1%}</td>"
            "</tr>"
        )
    if not summary_rows:
        history_html = "<p class='empty'>仍为 0 条已结算记录。开奖后才会填入命中/不中。</p>"
    else:
        history_html = (
            "<div class='table-wrap'><table><thead><tr><th>模型</th><th>已结算</th>"
            "<th>命中</th><th>命中率</th><th>该行基准</th></tr></thead><tbody>"
            + "".join(summary_rows)
            + "</tbody></table></div>"
            "<p class='note'>样本很少时波动极大；这里只是原始累计，不是有效性结论。最终判断以预先固定的样本量和检验为准。</p>"
        )

    cards = []
    for title, target_type, desc in GROUPS:
        members = [r for r in pending if r["target_type"] == target_type]
        if not members:
            continue
        members.sort(key=lambda r: GROUP_ORDER.index(r["model_id"]) if r["model_id"] in GROUP_ORDER else 99)
        inner = []
        for row in members:
            primary = " primary" if row["role"] == "primary_candidate" else ""
            inner.append(
                f"<div class='pick{primary}'>"
                f"<div class='pick-name'>{esc(MODEL_NAMES[row['model_id']][0])}</div>"
                f"<div class='pick-value'>{esc(fmt_forecast(row))}</div>"
                f"<div class='pick-meta'>本期基准 {float(row['baseline_probability']):.2%} · 待结算</div>"
                "</div>"
            )
        cards.append(
            f"<section class='panel'><div class='section-head'><h2>{esc(title)}</h2>"
            f"<span>{len(members)} 条登记</span></div><p class='desc'>{esc(desc)}</p>"
            "<div class='picks'>" + "".join(inner) + "</div></section>"
        )

    latest_numbers = " ".join(f"{n:02d}" for n in last["regular"] + [last["special"]])
    actual_settled = [r for r in settled if r["target_issue"] == target_issue] if target else []
    new_badge = "已更新" if target and any(r["result"] != "pending" for r in rows if r["target_issue"] == target_issue) else "待开奖"
    error_banner = ""
    if status.get("status") != "ok":
        error_banner = f"<div class='error'>自动化上次运行失败：{esc(status.get('error', '未知错误'))}。未使用猜测数据。</div>"
    row_count = len(rows)
    generated = datetime.now(TZ).isoformat(timespec="seconds")
    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta http-equiv="refresh" content="60">
<title>六合彩前瞻验证 · 第{esc(target_issue)}期</title>
<style>
:root {{ --ink:#172033; --muted:#647084; --line:#dfe5ec; --paper:#f4f6f8; --card:#fff; --teal:#0d766e; --soft:#e9f5f2; --amber:#b96a00; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; color:var(--ink); background:var(--paper); font:16px/1.5 "Microsoft YaHei","PingFang SC",system-ui,sans-serif; }}
.wrap {{ max-width:780px; margin:0 auto; padding:22px 16px 46px; }}
header {{ padding:12px 2px 20px; }}
.eyebrow {{ color:var(--teal); font-weight:700; letter-spacing:.08em; font-size:12px; }}
h1 {{ margin:5px 0 5px; font-size:29px; letter-spacing:-.03em; }}
.meta {{ margin:0; color:var(--muted); font-size:13px; }}
.next {{ margin:16px 0; padding:20px; border-radius:18px; color:white; background:linear-gradient(135deg,#073d3a,#0e857a); box-shadow:0 8px 22px #0d766e24; }}
.next small {{ opacity:.75; display:block; font-size:12px; letter-spacing:.08em; }}
.next strong {{ display:block; font-size:30px; margin:2px 0 7px; }}
.next .date {{ opacity:.88; }}
.latest {{ padding:16px 18px; background:#fff; border:1px solid var(--line); border-radius:15px; }}
.latest-title {{ display:flex; justify-content:space-between; gap:10px; color:var(--muted); font-size:13px; }}
.balls {{ display:flex; flex-wrap:wrap; gap:7px; margin-top:11px; }}
.ball {{ display:inline-flex; align-items:center; justify-content:center; width:38px; height:38px; border-radius:50%; background:#f0f3f7; font-weight:700; }}
.ball.special {{ background:#fff0d8; color:#9a5400; outline:2px solid #f2c57d; }}
.ball-label {{ color:var(--muted); font-size:12px; align-self:center; margin-left:2px; }}
.panel {{ background:var(--card); border:1px solid var(--line); border-radius:17px; padding:17px 16px 13px; margin-top:15px; }}
.section-head {{ display:flex; align-items:baseline; justify-content:space-between; gap:10px; }}
h2 {{ font-size:19px; margin:0; }}
.section-head span {{ color:var(--muted); font-size:12px; white-space:nowrap; }}
.desc {{ color:var(--muted); font-size:12.5px; margin:4px 0 10px; }}
.picks {{ display:grid; gap:8px; }}
.pick {{ border-radius:11px; padding:10px 12px; background:#f7f9fb; border-left:4px solid #c4cedb; }}
.pick.primary {{ background:var(--soft); border-left-color:var(--teal); }}
.pick-name {{ color:var(--muted); font-size:12.5px; }}
.pick-value {{ font-size:20px; font-weight:700; margin:1px 0; }}
.pick-meta {{ color:var(--muted); font-size:11.5px; }}
.history {{ margin-top:15px; }}
.table-wrap {{ overflow-x:auto; }}
table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
th {{ text-align:left; color:var(--muted); font-weight:500; border-bottom:1px solid var(--line); padding:7px 6px; white-space:nowrap; }}
td {{ padding:9px 6px; border-bottom:1px solid #edf0f4; }}
td.num, th.num {{ text-align:right; white-space:nowrap; }}
.empty {{ background:#f7f9fb; border-radius:10px; padding:15px; color:var(--muted); text-align:center; margin:4px 0 0; }}
.note {{ color:var(--muted); font-size:11.5px; }}
.error {{ background:#fff1ef; border:1px solid #ffc8c0; color:#8e2417; padding:12px 14px; border-radius:12px; margin-top:12px; }}
.foot {{ color:#7b8797; font-size:11.5px; margin-top:22px; padding:0 2px; }}
.foot a {{ color:var(--teal); }}
.tag {{ display:inline-block; background:#eef2f6; border-radius:999px; padding:2px 8px; font-size:11px; color:var(--muted); }}
@media(min-width:630px) {{ .picks {{ grid-template-columns:1fr 1fr; }} .picks .pick.primary {{ grid-column:1/-1; }} }}
</style>
</head>
<body>
<div class="wrap">
{error_banner}
<header>
<div class="eyebrow">澳门六合彩 · 纸面追踪</div>
<h1>固定模型前瞻验证</h1>
<p class="meta">固定规则 · 开奖前登记 · 不自动下注 · 页面每60秒自动刷新</p>
</header>
<div class="next">
<small>下一次结算目标</small>
<strong>第 {esc(target_issue)} 期</strong>
<div class="date">{esc(target_date)} · {len(pending)} 条待结算登记</div>
</div>
<div class="latest">
<div class="latest-title"><strong>最近已收录开奖</strong><span>第{esc(last['issue'])}期 · {esc(last['date'])}</span></div>
<div class="balls">
{"".join(f"<span class='ball'>{n:02d}</span>" for n in last['regular'])}
<span class="ball special">{last['special']:02d}</span><span class="ball-label">特码</span>
</div>
</div>
{''.join(cards)}
<section class="panel history">
<div class="section-head"><h2>已结算累计</h2><span class="tag">只做记录，不宣布有效</span></div>
{history_html}
</section>
<p class="foot">这是研究记录，不是投注建议。历史或短期命中率不代表未来结果；六组特码理论覆盖仅25/49≈51.02%。<br>
最近自动运行：{esc(status.get('last_run','—'))} · 状态：{esc(status.get('status','—'))}<br>
生成时间：{esc(generated)} · <a href="https://github.com/lucklonglong/lhc-prospective">查看源代码与验证协议</a></p>
</div>
</body>
</html>
"""
    DOCS.mkdir(exist_ok=True)
    out = DOCS / "index.html"
    out.write_text(page, encoding="utf-8")
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")
    return out


if __name__ == "__main__":
    print(render())
