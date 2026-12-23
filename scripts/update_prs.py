"""Update public external PR table in README.md and regenerate local stats SVGs."""

from __future__ import annotations

import collections
import datetime
import html
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GH_PROFILE_USER", "ting47307-cmyk").strip()
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
ASSETS_DIR = ROOT / "assets"
START_MARKER = "<!-- recent_prs starts -->"
END_MARKER = "<!-- recent_prs ends -->"
UTC8 = datetime.timezone(datetime.timedelta(hours=8))


def _request_json(url: str, method: str = "GET", payload: dict | None = None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-updater",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_prs(qualifier: str, limit: int = 6) -> tuple[int, list[dict]]:
    query = f"is:pr is:public author:{USERNAME} -user:{USERNAME} {qualifier}"
    url = "https://api.github.com/search/issues?" + urllib.parse.urlencode(
        {"q": query, "sort": "updated", "order": "desc", "per_page": str(limit)}
    )
    data = _request_json(url)
    assert isinstance(data, dict)
    total = int(data.get("total_count") or 0)
    items = data.get("items") or []
    result = []
    for item in items:
        repo_url = str(item.get("repository_url") or "")
        repo = "/".join(repo_url.rstrip("/").split("/")[-2:])
        if not repo or repo.lower().startswith(f"{USERNAME.lower()}/"):
            continue
        result.append(
            {
                "repo": repo,
                "number": item["number"],
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("html_url") or "").strip(),
            }
        )
    return total, result


def _fetch_public_stats() -> dict:
    user = _request_json(f"https://api.github.com/users/{USERNAME}")
    assert isinstance(user, dict)
    repos = _request_json(f"https://api.github.com/users/{USERNAME}/repos?per_page=100&type=owner")
    assert isinstance(repos, list)
    own_public = [r for r in repos if not r.get("fork") and not r.get("private")]
    stars = sum(int(r.get("stargazers_count") or 0) for r in own_public)

    events = _request_json(f"https://api.github.com/users/{USERNAME}/events/public?per_page=100")
    assert isinstance(events, list)
    hours = collections.Counter()
    for ev in events:
        ts = str(ev.get("created_at") or "")
        if not ts:
            continue
        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC8)
        hours[dt.hour] += 1

    contributions = None
    if TOKEN:
        try:
            gql = _request_json(
                "https://api.github.com/graphql",
                method="POST",
                payload={
                    "query": (
                        f'{{ user(login: "{USERNAME}") {{ '
                        "contributionsCollection { contributionCalendar { totalContributions } } "
                        "} }"
                    )
                },
            )
            if isinstance(gql, dict):
                contributions = (
                    gql.get("data", {})
                    .get("user", {})
                    .get("contributionsCollection", {})
                    .get("contributionCalendar", {})
                    .get("totalContributions")
                )
        except Exception:
            contributions = None

    return {
        "followers": int(user.get("followers") or 0),
        "public_own_repos": len(own_public),
        "stars": stars,
        "contributions": int(contributions) if contributions is not None else len(events),
        "contributions_label": "Contributions (1y)" if contributions is not None else "Public Events",
        "hours": [hours.get(h, 0) for h in range(24)],
        "events_count": len(events),
    }


def _render_stats_svg(
    theme: str,
    merged_total: int,
    open_total: int,
    stats: dict,
) -> str:
    if theme == "dark":
        bg = "#0d1117"
        border = "#262c36"
        divider = "#21262d"
        fg = "#f0f6fc"
        muted = "#8b949e"
        bar_base = "#21262d"
        c_cyan = "#00c4ff"
        c_mag = "#ff2e93"
        c_yel = "#ffd60a"
        c_grn = "#3fb950"
    else:
        bg = "#f7f5ef"
        border = "#d8d3c8"
        divider = "#e2ddd2"
        fg = "#18181b"
        muted = "#635f56"
        bar_base = "#e6e1d5"
        c_cyan = "#00a8e8"
        c_mag = "#e6007e"
        c_yel = "#d4a000"
        c_grn = "#1a7f37"

    hours: list[int] = stats["hours"]
    max_h = max(hours) if hours and max(hours) > 0 else 1
    peak_hour = max(range(24), key=lambda h: hours[h]) if any(hours) else 21
    peak_val = hours[peak_hour] if hours else 0

    chart_x = 392
    chart_y = 54
    chart_w = 446
    chart_h = 74
    slot = chart_w / 24
    bar_w = slot - 4.5

    bars = []
    for h, val in enumerate(hours):
        x = chart_x + h * slot + 2.25
        height = max(3.0, (val / max_h) * chart_h) if val > 0 else 3.0
        y = chart_y + chart_h - height
        if val == 0:
            fill = bar_base
            op = "0.7"
        elif h == peak_hour:
            fill = c_mag
            op = "1"
        elif val >= max_h * 0.45:
            fill = c_cyan
            op = "0.92"
        else:
            fill = c_cyan
            op = "0.48"
        bars.append(
            f'    <rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{height:.1f}" '
            f'rx="2.5" fill="{fill}" opacity="{op}"><title>{h:02d}:00 — {val} events</title></rect>'
        )

    labels = []
    for h in (0, 6, 12, 18, 23):
        lx = chart_x + h * slot + slot / 2
        labels.append(
            f'    <text x="{lx:.1f}" y="{chart_y + chart_h + 18}" text-anchor="middle" '
            f'class="mono" font-size="10" fill="{muted}">{h:02d}</text>'
        )

    updated = datetime.datetime.now(UTC8).strftime("%Y-%m-%d")
    contrib_label = html.escape(stats["contributions_label"])
    peak_text = f"peak {peak_hour:02d}:00 ({peak_val})" if peak_val > 0 else "no recent events"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 180" width="880" height="180" role="img" aria-label="Public GitHub activity stats for {html.escape(USERNAME)}">
  <defs>
    <style>
      .mono {{ font-family: ui-monospace, SFMono-Regular, "JetBrains Mono", Menlo, Monaco, Consolas, monospace; }}
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif; }}
    </style>
  </defs>

  <rect x="0" y="0" width="880" height="180" rx="14" fill="{bg}"/>
  <rect x="0.75" y="0.75" width="878.5" height="178.5" rx="13.5" fill="none" stroke="{border}" stroke-width="1.5"/>

  <!-- Left panel: 2x2 real stats -->
  <text x="36" y="34" class="mono" font-size="11" letter-spacing="1.2" fill="{muted}">PUBLIC SNAPSHOT</text>
  <line x1="36" y1="44" x2="340" y2="44" stroke="{divider}" stroke-width="1"/>

  <g transform="translate(36, 80)">
    <text x="0" y="0" class="sans" font-size="28" font-weight="700" fill="{c_cyan}">{stats['contributions']}</text>
    <text x="0" y="18" class="mono" font-size="10.5" fill="{muted}">{contrib_label}</text>
  </g>
  <g transform="translate(198, 80)">
    <text x="0" y="0" class="sans" font-size="28" font-weight="700" fill="{c_grn}">{merged_total}</text>
    <text x="0" y="18" class="mono" font-size="10.5" fill="{muted}">Merged OSS PRs</text>
  </g>
  <g transform="translate(36, 138)">
    <text x="0" y="0" class="sans" font-size="28" font-weight="700" fill="{c_yel}">{open_total}</text>
    <text x="0" y="18" class="mono" font-size="10.5" fill="{muted}">Open OSS PRs</text>
  </g>
  <g transform="translate(198, 138)">
    <text x="0" y="0" class="sans" font-size="28" font-weight="700" fill="{fg}">{stats['stars']}</text>
    <text x="0" y="18" class="mono" font-size="10.5" fill="{muted}">{"Star" if stats["stars"] == 1 else "Stars"} ({stats['public_own_repos']} own {"repo" if stats["public_own_repos"] == 1 else "repos"})</text>
  </g>

  <!-- Vertical separator -->
  <line x1="364" y1="24" x2="364" y2="156" stroke="{divider}" stroke-width="1"/>

  <!-- Right panel: Active hours UTC+8 -->
  <text x="392" y="34" class="mono" font-size="11" letter-spacing="1.2" fill="{muted}">ACTIVE HOURS (UTC+8)</text>
  <text x="838" y="34" text-anchor="end" class="mono" font-size="10.5" fill="{c_mag}">{html.escape(peak_text)}</text>
  <line x1="392" y1="44" x2="838" y2="44" stroke="{divider}" stroke-width="1"/>

  <g>
{chr(10).join(bars)}
  </g>
  <g>
{chr(10).join(labels)}
  </g>
  <text x="838" y="166" text-anchor="end" class="mono" font-size="9.5" fill="{muted}">updated {updated} · public data only</text>
</svg>
"""


def _render_list(items: list[dict], empty_text: str) -> str:
    if not items:
        return f"      <p><sub>{html.escape(empty_text)}</sub></p>"
    lines = ["      <ul>"]
    for pr in items:
        repo_label = html.escape(f"{pr['repo']}#{pr['number']}")
        title_label = html.escape(pr["title"])
        href = html.escape(pr["url"], quote=True)
        lines.append(
            f'        <li><a href="{href}"><b>{repo_label}</b></a><br/><sub>{title_label}</sub></li>'
        )
    lines.append("      </ul>")
    return "\n".join(lines)


def build_table(merged: list[dict], opened: list[dict]) -> str:
    merged_html = _render_list(merged, "No merged external PRs yet.")
    open_html = _render_list(opened, "No open external PRs right now.")
    return (
        f"{START_MARKER}\n"
        "<table>\n"
        "  <tr>\n"
        '    <th align="left">Merged</th>\n'
        '    <th align="left">Open</th>\n'
        "  </tr>\n"
        "  <tr>\n"
        '    <td valign="top">\n'
        f"{merged_html}\n"
        "    </td>\n"
        '    <td valign="top">\n'
        f"{open_html}\n"
        "    </td>\n"
        "  </tr>\n"
        "</table>\n"
        f"{END_MARKER}"
    )


def main() -> None:
    merged_total, merged = _fetch_prs("is:merged", limit=6)
    open_total, opened = _fetch_prs("is:open", limit=6)
    stats = _fetch_public_stats()

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("dark", "light"):
        svg_path = ASSETS_DIR / f"stats-{theme}.svg"
        svg_path.write_text(
            _render_stats_svg(theme, merged_total, open_total, stats),
            encoding="utf-8",
        )

    content = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        re.DOTALL,
    )
    if not pattern.search(content):
        raise SystemExit(f"Markers not found in {README_PATH}")
    updated = pattern.sub(lambda _: build_table(merged, opened), content, count=1)
    updated = re.sub(
        r"(img\.shields\.io/badge/OSS_PRs-)\d+(_merged-)",
        rf"\g<1>{merged_total}\g<2>",
        updated,
        count=1,
    )
    if updated != content:
        README_PATH.write_text(updated, encoding="utf-8")
        print(f"Updated README.md ({merged_total} merged, {open_total} open)")
    else:
        print(f"README unchanged ({merged_total} merged, {open_total} open)")


if __name__ == "__main__":
    main()
