#!/usr/bin/env python3
"""Render a monochrome GitHub activity panel from publicly visible data."""
import argparse
import calendar
import datetime as dt
import html
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PALETTE = ["#292929", "#454543", "#70706b", "#a5a29b", "#e4e2dc"]

class ContributionParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cells = {}
        self.tooltips = {}
        self.active = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "td" and "data-date" in a and "data-level" in a and "id" in a:
            date = dt.date.fromisoformat(a["data-date"])
            level = int(a["data-level"])
            if not 0 <= level <= 4 or date in self.cells:
                raise ValueError("Unexpected calendar data")
            self.cells[date] = (a["id"], level)
        elif tag == "tool-tip" and a.get("for"):
            self.active = a["for"]
            self.tooltips[self.active] = []

    def handle_data(self, data):
        if self.active is not None:
            self.tooltips[self.active].append(data)

    def handle_endtag(self, tag):
        if tag == "tool-tip":
            self.active = None

    def days(self):
        if not 350 <= len(self.cells) <= 380:
            raise ValueError("Expected a complete annual contribution calendar")
        result = []
        for date, (identifier, level) in sorted(self.cells.items()):
            tip = "".join(self.tooltips.get(identifier, [])).strip()
            if tip.startswith("No contributions"):
                count = 0
            else:
                match = re.match(r"^([\d,]+)\s+contributions?\b", tip)
                if not match:
                    raise ValueError(f"Contribution count missing on {date}")
                count = int(match.group(1).replace(",", ""))
            if (count == 0) != (level == 0):
                raise ValueError(f"Contribution level mismatch on {date}")
            result.append((date, count, level))
        if any(b[0] - a[0] != dt.timedelta(days=1) for a, b in zip(result, result[1:])):
            raise ValueError("Calendar contains missing days")
        # A GitHub calendar can begin on a Sunday just outside the annual range.
        # Keep the source's exact date span and report it in the image.
        return result

def fetch(url, api=False):
    headers = {"User-Agent": "public-github-profile-activity", "Accept-Language": "en-US"}
    if api:
        headers["Accept"] = "application/vnd.github+json"
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(url, headers=headers), timeout=40) as response:
        return response.read().decode("utf-8")

def load_data(username, snapshot=None):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", username):
        raise ValueError("Invalid GitHub username")
    if snapshot:
        profile = json.loads((snapshot / "user.json").read_text())
        prs = json.loads((snapshot / "prs.json").read_text())
        calendar_html = (snapshot / "calendar.html").read_text()
    else:
        profile = json.loads(fetch(f"https://api.github.com/users/{username}", api=True))
        query = urlencode({"q": f"author:{username} is:pr is:public", "per_page": 1})
        prs = json.loads(fetch("https://api.github.com/search/issues?" + query, api=True))
        calendar_html = fetch(f"https://github.com/users/{username}/contributions")
    if profile.get("login", "").lower() != username.lower():
        raise ValueError("Unexpected public profile")
    if prs.get("incomplete_results") is not False:
        raise ValueError("Public pull request search incomplete")
    repo_count = profile.get("public_repos")
    pr_count = prs.get("total_count")
    if not isinstance(repo_count, int) or not isinstance(pr_count, int) or min(repo_count, pr_count) < 0:
        raise ValueError("Unexpected public profile statistics")
    parser = ContributionParser()
    parser.feed(calendar_html)
    return repo_count, pr_count, parser.days()

def render(repo_count, pr_count, days):
    total = sum(count for _, count, _ in days)
    first, last = days[0][0], days[-1][0]
    start = first - dt.timedelta(days=(first.weekday() + 1) % 7)
    weeks = (last - start).days // 7 + 1
    width = 900
    step = 14
    origin_x = (width - weeks * step) / 2
    origin_y = 127
    esc = html.escape
    date_span = f"{first:%d %b %Y} – {last:%d %b %Y}"
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="900" height="258" viewBox="0 0 900 258" role="img" aria-labelledby="title desc">',
        f'<title id="title">Public GitHub activity: {repo_count} public repositories, {total} publicly visible contributions, {pr_count} public pull requests</title>',
        f'<desc id="desc">Actual public GitHub profile calendar, {esc(date_span)}. Darker squares indicate less activity, lighter squares more activity.</desc>',
        '<rect x=".5" y=".5" width="899" height="257" rx="8" fill="#191919" stroke="#494946"/>',
        '<g font-family="ui-monospace, SFMono-Regular, Consolas, Liberation Mono, monospace">',
    ]
    for x, value, label in [(18, repo_count, "PUBLIC REPOSITORIES"), (308, total, "PUBLIC CONTRIBUTIONS"), (598, pr_count, "PUBLIC PULL REQUESTS")]:
        parts += [
            f'<rect x="{x}" y="16" width="284" height="74" rx="4" fill="#202020" stroke="#494946"/>',
            f'<text x="{x+15}" y="38" fill="#b1aea8" font-size="13">{label}</text>',
            f'<text x="{x+15}" y="72" fill="#e4e2dc" font-size="28" font-weight="600">{value:,}</text>',
        ]
    month_markers = {}
    for date, count, level in days:
        offset = (date - start).days
        week, weekday = divmod(offset, 7)
        if date == first or date.day == 1:
            month_markers[week] = calendar.month_abbr[date.month]
        x, y = origin_x + week * step, origin_y + weekday * step
        parts.append(f'<rect x="{x:g}" y="{y:g}" width="11" height="11" rx="2" fill="{PALETTE[level]}"><title>{date.isoformat()}: {count} contribution{"s" if count != 1 else ""}</title></rect>')
    prev_week = -100
    for week, label in sorted(month_markers.items()):
        if week - prev_week >= 2:
            parts.append(f'<text x="{origin_x+week*step:g}" y="119" fill="#b1aea8" font-size="11">{label}</text>')
            prev_week = week
    for offset, label in [(1,"Mon"),(3,"Wed"),(5,"Fri")]:
        parts.append(f'<text x="{origin_x-9:g}" y="{origin_y+offset*step+9}" fill="#b1aea8" text-anchor="end" font-size="11">{label}</text>')
    parts.append(f'<text x="18" y="245" fill="#b1aea8" font-size="12">PUBLIC ACTIVITY ONLY · {esc(date_span)}</text>')
    parts.append('<text x="739" y="245" fill="#b1aea8" font-size="11">Less</text>')
    for i, color in enumerate(PALETTE):
        parts.append(f'<rect x="{773+i*13}" y="235" width="10" height="10" rx="2" fill="{color}"/>')
    parts.append('<text x="844" y="245" fill="#b1aea8" font-size="11">More</text>')
    parts.append('</g></svg>')
    return "\n".join(parts) + "\n"

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--username", default="Khelvinad")
    p.add_argument("--output", type=Path, default=Path("assets/activity.svg"))
    p.add_argument("--snapshot", type=Path)
    args = p.parse_args()
    data = load_data(args.username, args.snapshot)
    result = render(*data)
    # Never replace a verified graph with zeros or an error message on fetch failure.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(".tmp")
    temp.write_text(result, encoding="utf-8")
    temp.replace(args.output)
    print(f"Updated {args.output}: {data[0]} public repositories, "
          f"{sum(c for _, c, _ in data[2])} contributions, {data[1]} public PRs.")

if __name__ == "__main__":
    main()

