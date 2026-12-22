"""Render the GitHub overview offline from a MITNC.fyi public snapshot."""

import argparse
import json
import re
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

from mitnc import index
from store import valid
from verify import ROOT as LICENSE_FILE

START = datetime.fromisoformat("2026-12-19T13:24:35Z")
HOUR = timedelta(hours=1)
BEGIN, END = "<!-- snapshot:start -->", "<!-- snapshot:end -->"


def adoption(row, end):
    event = row["events"][-1]
    date = datetime.fromisoformat(event["date"])
    # Match the dashboard's treatment of impossible commit timestamps.
    if not START <= date <= end:
        date = datetime.fromisoformat(event["seen"])
    if date > end:
        raise ValueError("Discovery after snapshot")
    return date


def summarize(data):
    end = datetime.fromisoformat(data["updated"])
    records = index(data)
    rows = []
    bins = [0] * 24
    for row in records.values():
        if row["license"] != "MITNC":
            continue
        if (row["fork"] or row.get("stale") or row["id"] == 1503277210
                or row["name"].lower() == "the-shop/mitnc" or not valid(row["name"])
                or row["stars"] < 0 or row["events"][-1]["target"] != "MITNC"):
            raise ValueError("Unexpected record in public snapshot")
        date = adoption(row, end)
        age = (end - date) // HOUR
        if age < 24:
            bins[23 - age] += 1
        rows.append(dict(row, adopted=date))

    if not rows:
        raise ValueError("No current matches")
    return dict(
        end=end, bins=bins, count=len(rows),
        owners=len({r["owner"] for r in rows}),
        stars=sum(r["stars"] for r in rows),
        migrated=sum(r["events"][-1]["type"] == "Migrated" for r in rows),
        left=len(records) - len(rows),
        top=sorted(rows, key=lambda r: (-r["stars"], r["id"]))[:8],
        recent=sorted(rows, key=lambda r: (-r["adopted"].timestamp(), r["id"]))[:5],
    )


def counter(count):
    chars = f"{count:,}"
    width = 74 * len(chars) - 46 * chars.count(",")
    parts = [f'<g transform="translate(40 140) scale({min(1, 412 / width):.4f} 1)">']
    x = 0
    for char in chars:
        if char == ",":
            parts.append(f'<text x="{x - 1}" y="75" font-size="68" fill="#ffcb47">,</text>')
            x += 28
            continue
        parts.append(f'''<g transform="translate({x} 0)">
  <rect width="67" height="92" rx="8" fill="url(#tile)" stroke="#47505d"/>
  <text x="33.5" y="73" text-anchor="middle" font-size="76" fill="#ffcf51">{char}</text>
  <path d="M0 46H67" stroke="#0d121a" stroke-width="3"/>
</g>''')
        x += 74
    return "\n".join(parts) + "\n</g>"


def histogram(bins):
    peak = max(bins) or 1
    bars = []
    for i, value in enumerate(bins):
        if value:
            height = 76 * value / peak
            fill = "#ffcc51" if value == peak else "#66daca"
            bars.append(f'<rect x="{530+i*18}" y="{220-height:.2f}" width="12" '
                        f'height="{height:.2f}" rx="2" fill="{fill}"/>')
    return "\n".join(bars)


def board(s, compact=False):
    if compact:
        width, height = 506, 636
        columns, footer_y = 2, 442
        rules = "M0 80H506 M0 418H506 M252 442V608"
        chart = "translate(-490 160)"
        subtitle = ""
        stamp = s["end"].strftime("%Y-%m-%d %H:%M UTC")
    else:
        width, height = 1000, 398
        columns, footer_y = 4, 300
        rules = "M0 80H1000 M0 275H1000 M490 107V248 M250 301V365 M485 301V365 M720 301V365"
        chart = "translate(0 0)"
        subtitle = '<text x="268" y="48" class="label">GitHub license tracker</text>'
        stamp = s["end"].strftime("Snapshot · %Y-%m-%d %H:%M UTC")
    metrics = [
        ("Owners", s["owners"], "#72dac9", "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M17 4q6 3 0 6 M18 15q4 1 4 6"),
        ("GitHub stars", s["stars"], "#ffcf51", "M12 2l3 6.5 7 1-5 5 1.2 7-6.2-3.4-6.2 3.4 1.2-7-5-5 7-1Z"),
        ("Migrations", s["migrated"], "#92b9ff", "M3 7h18l-5-5 M21 17H3l5 5"),
        ("Former adopters", s["left"], "#fc9b85", "M9 5l-6 6 6 6 M3 11h11q7 0 7 8"),
    ]
    footer = "\n".join(f'''<g transform="translate({40+i%columns*235} {footer_y+i//columns*100})">
  <path d="{path}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
  <text x="35" y="19" class="label">{label}</text>
  <text y="64" font-size="38">{value:,}</text>
</g>''' for i, (label, value, color, path) in enumerate(metrics))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">
<title>MITNC.fyi · {s["count"]:,} verified repositories</title>
<desc>Current adopters by hour, oldest first: {", ".join(map(str, s["bins"]))}.</desc>
<defs>
  <linearGradient id="base" x2="1" y2="1">
    <stop stop-color="#202939"/><stop offset="1" stop-color="#0d131e"/>
  </linearGradient>
  <linearGradient id="tile" x2="0" y2="1">
    <stop stop-color="#3c4655"/><stop offset="1" stop-color="#1b222f"/>
  </linearGradient>
</defs>
<style>
  text {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif; font-weight: 700; fill: #f5f8fc; font-variant-numeric: tabular-nums }}
  text[fill] {{ fill: #ffcf51 }}
  .label {{ font-size: 20px; font-weight: 500; fill: #c0cbda }}
  .cap {{ font-size: 16px; letter-spacing: 2px; fill: #b7c4d7 }}
  .tick {{ font-size: 16px; font-weight: 500; fill: #b7c4d7 }}
</style>
<rect width="{width}" height="{height}" rx="20" fill="url(#base)"/>
<path d="{rules}" stroke="#394454"/>
<g transform="translate(40 20)">
  <rect width="40" height="40" rx="10" fill="#ffcf51"/>
  <path d="M18 16V7Q20 1 22 7V16L35 24V27L22 23V31L26 34V36L20 35L14 36V34L18 31V23L5 27V24Z" transform="rotate(38 20 20)" fill="#141b26"/>
</g>
<text x="93" y="50" font-size="30">MITNC.fyi</text>
{subtitle}
<text x="{width-40}" y="48" text-anchor="end" class="label">{stamp}</text>
<text x="40" y="119" class="cap">VERIFIED REPOSITORIES</text>
{counter(s["count"])}
<g transform="{chart}">
<text x="530" y="119" class="cap">ADOPTIONS / HOUR</text>
<text x="960" y="120" text-anchor="end" font-size="23">{sum(s["bins"]):,} in 24h</text>
<path d="M530 144H956 M530 182H956" stroke="#364350" stroke-dasharray="4 5"/>
<path d="M530 220H956" stroke="#51616f"/>
{histogram(s["bins"])}
<text x="530" y="245" class="tick">−24h</text>
<text x="743" y="245" class="tick" text-anchor="middle">−12h</text>
<text x="956" y="245" class="tick" text-anchor="end">Snapshot</text>
</g>
{footer}
</svg>
'''


def project(row):
    owner, name = row["name"].split("/")
    avatar = f'<img src="https://avatars.githubusercontent.com/u/{int(row["owner"])}?s=48" width="22" height="22" align="absmiddle" alt="">'
    return f'{avatar} &nbsp;[{owner}/**{name}**](https://github.com/{row["name"]})'


def cell(text):
    return escape(text).replace("|", "&#124;").replace("\n", " ").replace("\r", " ")


def markdown(s):
    top = s["top"]
    stars = sum(r["stars"] for r in top)
    lines = [
        # A standalone opening tag keeps the entire picture in one GFM HTML block.
        '<a href="https://mitnc.fyi/">',
        '<picture>',
        '  <source media="(max-width: 620px)" srcset="assets/board-compact.svg">',
        f'  <img src="assets/board.svg" width="100%" alt="MITNC.fyi GitHub license tracker. '
        f'{s["count"]:,} repositories, {s["owners"]:,} owners, '
        f'{s["stars"]:,} stars, {s["migrated"]:,} migrations, {s["left"]:,} former adopters. '
        f'{sum(s["bins"]):,} adoptions in 24 hours.">',
        '</picture>',
        '</a>',
        "",
        '<p align="center"><a href="https://mitnc.fyi/"><b>Explore all repositories ↗</b></a> &nbsp; · &nbsp; '
        '<a href="https://mitnc.fyi/zh/">中文看板</a> &nbsp; · &nbsp; '
        '<a href="https://mitnc.fyi/about/">Methodology</a> &nbsp; · &nbsp; '
        '<a href="https://mitnc.fyi/api/v1.json">JSON</a> &nbsp; · &nbsp; '
        '<a href="#developer-tools">Developer tools ↓</a></p>',
        "",
        f'**{s["count"]:,} public GitHub repositories** use [MITNC-1.0](collector/reference/MITNC-1.0.txt) '
        f'in the **{s["end"]:%Y-%m-%d %H:%M} UTC** snapshot.',
        "",
        "## Most starred",
        "",
    ]
    if s["stars"]:
        lines += [
            f'These {len(top)} projects account for **{stars:,} stars** ({stars/s["stars"]:.1%} of the total). '
            'Each license link opens the exact file we checked.',
            "",
        ]
    lines += [
        "| Repository | Stars | Language | Previous license | Verified file |",
        "| :--- | ---: | :--- | :--- | :--- |",
    ]
    for r in top:
        if not LICENSE_FILE.fullmatch(r["path"]) or not re.fullmatch("[a-f0-9]{40}", r["head"]):
            raise ValueError("Invalid file link")
        previous = r["events"][-1]["previous"]
        url = f'https://github.com/{r["name"]}/blob/{r["head"]}/{quote(r["path"])}'
        lines.append(f'| {project(r)} | **{r["stars"]:,}** | {cell(r["language"])} | '
                     f'{cell(previous)} | [{r["path"]} ↗]({url}) |')
    lines += [
        "",
        "## Recent adoptions",
        "",
        "| Repository | Language | Adopted (UTC) | Commit |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for r in s["recent"]:
        sha = r["events"][-1]["sha"]
        if not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("Invalid commit link")
        lines.append(f'| {project(r)} | {cell(r["language"])} | {r["adopted"]:%b %d, %H:%M} '
                     f'| [{sha[:7]}](https://github.com/{r["name"]}/commit/{sha}) |')
    lines += [
        "",
        "The chart and list use the latest adoption commit for each current match. "
        "When a commit predates MITNC-1.0 or falls after the snapshot, we use discovery time. "
        "Archived repositories count. Forks and former adopters are excluded from the current total.",
    ]
    return "\n".join(lines)


def update(data, root):
    readme = root / "README.md"
    text = readme.read_text(encoding="utf8")
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(END) < text.index(BEGIN):
        raise ValueError("Missing or ambiguous README markers")
    stats = summarize(data)
    block = markdown(stats)
    assets = root / "assets"
    assets.mkdir(exist_ok=True)
    for file, compact in [("board.svg", False), ("board-compact.svg", True)]:
        (assets / file).write_text(board(stats, compact), encoding="utf8", newline="\n")
    readme.write_text(text.split(BEGIN)[0] + BEGIN + "\n" + block + "\n" + END
                      + text.split(END)[1], encoding="utf8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    update(json.loads(args.snapshot.read_bytes()), Path(__file__).resolve().parent)
