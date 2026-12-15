"""Gera os gráficos do README do perfil (SVG claro/escuro) e um stats.json.

Só usa a biblioteca padrão. Lê o token de METRICS_TOKEN ou GITHUB_TOKEN.
Com um token pessoal (escopo repo, somente leitura) os números incluem
repositórios privados; nenhum nome de repositório privado vai para a saída.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html import escape
from pathlib import Path

LOGIN = os.environ.get("METRICS_LOGIN", "Felipe-Silva7")
OUT = Path(os.environ.get("METRICS_OUT", "dist"))
TOKEN = os.environ.get("METRICS_TOKEN") or os.environ.get("GITHUB_TOKEN")
# Com METRICS_TOKEN (token pessoal) os dados incluem repositórios privados.
PRIVATE = bool(os.environ.get("METRICS_TOKEN"))
SCOPE = "incluindo repositórios privados (sem nomes)" if PRIVATE else "somente repositórios públicos"

MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
WEEKDAYS = ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"]

THEMES = {
    "light": {
        "bg": "#f6f5f1", "text": "#1b1b19", "muted": "#5a5954", "line": "#d9d6cc",
        "bar": "#b9b5a9", "accent": "#9c3b1b",
    },
    "dark": {
        "bg": "#161615", "text": "#ebe9e3", "muted": "#a5a39b", "line": "#2e2d2a",
        "bar": "#55534d", "accent": "#e9926c",
    },
}

SANS = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'Cascadia Mono', Consolas, monospace"

QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      restrictedContributionsCount
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount weekday } }
      }
    }
    pullRequests(first: 100, orderBy: {field: CREATED_AT, direction: DESC}) {
      totalCount
      nodes { createdAt mergedAt state additions deletions }
    }
    merged: pullRequests(states: MERGED) { totalCount }
    repositories(ownerAffiliations: OWNER, isFork: false, first: 100) {
      nodes {
        isPrivate
        languages(first: 10) { edges { size node { name color } } }
      }
    }
  }
}
"""


def fetch() -> dict:
    if not TOKEN:
        sys.exit("Defina METRICS_TOKEN ou GITHUB_TOKEN.")
    body = json.dumps({"query": QUERY, "variables": {"login": LOGIN}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={"Authorization": f"bearer {TOKEN}", "User-Agent": "profile-metrics"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.load(resp)
    if payload.get("errors"):
        sys.exit(json.dumps(payload["errors"], indent=2))
    return payload["data"]["user"]


# ----------------------------------------------------------------------------
# Números
# ----------------------------------------------------------------------------

def summarize(user: dict) -> dict:
    cc = user["contributionsCollection"]
    days = [d for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    days.sort(key=lambda d: d["date"])

    # Últimos 12 meses fechados + mês atual
    by_month: dict[str, int] = defaultdict(int)
    by_weekday = [0] * 7
    for d in days:
        by_month[d["date"][:7]] += d["contributionCount"]
        by_weekday[d["weekday"]] += d["contributionCount"]
    month_keys = sorted(by_month)[-12:]

    active = [d for d in days if d["contributionCount"] > 0]
    longest = current = 0
    for d in days:
        current = current + 1 if d["contributionCount"] > 0 else 0
        longest = max(longest, current)

    prs = user["pullRequests"]
    sizes = [pr["additions"] + pr["deletions"] for pr in prs["nodes"]]
    pr_months = Counter(pr["createdAt"][:7] for pr in prs["nodes"])

    # Linguagens: cada repositório pesa 1, dividido pela proporção de bytes.
    # Assim dependências versionadas (ex.: venv) não distorcem o total.
    weights: dict[str, float] = defaultdict(float)
    colors: dict[str, str] = {}
    counted = 0
    for repo in user["repositories"]["nodes"]:
        edges = repo["languages"]["edges"]
        total = sum(e["size"] for e in edges)
        if not total:
            continue
        counted += 1
        for e in edges:
            name = e["node"]["name"]
            weights[name] += e["size"] / total
            colors[name] = e["node"]["color"] or "#888888"
    ranked = sorted(weights.items(), key=lambda kv: -kv[1])
    top = [kv for kv in ranked[:6] if kv[1] / max(counted, 1) >= 0.01]
    rest = sum(v for _, v in ranked) - sum(v for _, v in top)
    languages = [
        {"name": n, "share": v / counted, "color": colors[n]} for n, v in top
    ]
    if rest:
        languages.append({"name": "Outras", "share": rest / counted, "color": None})

    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "contributions": {
            "total": cc["contributionCalendar"]["totalContributions"],
            "private": cc["restrictedContributionsCount"],
            "activeDays": len(active),
            "longestStreak": longest,
            "months": [{"month": k, "count": by_month[k]} for k in month_keys],
            "weekdays": by_weekday,
        },
        "pullRequests": {
            "total": prs["totalCount"],
            "merged": user["merged"]["totalCount"],
            "sample": len(prs["nodes"]),
            "medianSize": int(statistics.median(sizes)) if sizes else None,
            "perMonth": [{"month": k, "count": pr_months.get(k, 0)} for k in month_keys],
        },
        "languages": {"repos": counted, "items": languages},
    }


# ----------------------------------------------------------------------------
# SVG
# ----------------------------------------------------------------------------

def fmt(n: float) -> str:
    return f"{n:,.0f}".replace(",", ".")


def frame(w: int, h: int, t: dict, title: str, subtitle: str, body: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="t d">
<title id="t">{escape(title)}</title><desc id="d">{escape(subtitle)}</desc>
<style>
  .s {{ font-family: {SANS}; }}
  .m {{ font-family: {MONO}; }}
  .grow {{ transform-box: fill-box; transform-origin: bottom; animation: g .7s cubic-bezier(.2,.7,.2,1) both; }}
  .growx {{ transform-box: fill-box; transform-origin: left; animation: gx .7s cubic-bezier(.2,.7,.2,1) both; }}
  @keyframes g {{ from {{ transform: scaleY(0); }} }}
  @keyframes gx {{ from {{ transform: scaleX(0); }} }}
  @media (prefers-reduced-motion: reduce) {{ .grow, .growx {{ animation: none; }} }}
</style>
<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="8" fill="{t['bg']}" stroke="{t['line']}"/>
<text x="24" y="38" class="s" font-size="16" font-weight="600" fill="{t['text']}">{escape(title)}</text>
<text x="24" y="58" class="s" font-size="12.5" fill="{t['muted']}">{escape(subtitle)}</text>
{body}
</svg>
"""


def stat(x: int, y: int, t: dict, value: str, label: str) -> str:
    return (
        f'<text x="{x}" y="{y}" class="s" font-size="24" font-weight="600" fill="{t["text"]}">{escape(value)}</text>'
        f'<text x="{x}" y="{y + 19}" class="s" font-size="12" fill="{t["muted"]}">{escape(label)}</text>'
    )


def activity_svg(s: dict, t: dict) -> str:
    c = s["contributions"]
    w, h = 840, 330
    parts = [
        stat(24, 104, t, fmt(c["total"]), "contribuições"),
        stat(184, 104, t, fmt(c["activeDays"]), "dias com atividade"),
        stat(364, 104, t, f'{c["longestStreak"]} dias', "maior sequência"),
        stat(544, 104, t, fmt(c["private"]), "em repositórios privados"),
        f'<line x1="24" x2="{w - 24}" y1="146" y2="146" stroke="{t["line"]}"/>',
    ]

    # Barras por mês
    months = c["months"]
    top = max((m["count"] for m in months), default=1) or 1
    x0, base, ch, bw, gap = 24, 296, 104, 30, 14
    peak = max(range(len(months)), key=lambda i: months[i]["count"]) if months else -1
    parts.append(f'<text x="{x0}" y="172" class="s" font-size="12" fill="{t["muted"]}">Por mês</text>')
    for i, m in enumerate(months):
        bh = max(2, round(m["count"] / top * ch))
        x = x0 + i * (bw + gap)
        color = t["accent"] if i == peak else t["bar"]
        y, mo = m["month"].split("-")
        parts.append(
            f'<rect class="grow" style="animation-delay:{i * 35}ms" x="{x}" y="{base - bh}" width="{bw}" height="{bh}" rx="2" fill="{color}"><title>{MONTHS[int(mo) - 1]}/{y}: {m["count"]}</title></rect>'
        )
        parts.append(
            f'<text x="{x + bw / 2}" y="{base + 16}" text-anchor="middle" class="m" font-size="10.5" fill="{t["muted"]}">{MONTHS[int(mo) - 1]}</text>'
        )
        if i == peak:
            parts.append(
                f'<text x="{x + bw / 2}" y="{base - bh - 6}" text-anchor="middle" class="m" font-size="11" fill="{t["accent"]}">{m["count"]}</text>'
            )

    # Dias da semana
    wd = c["weekdays"]
    wtop = max(wd) or 1
    wx, ww = 600, 216
    parts.append(f'<text x="{wx}" y="172" class="s" font-size="12" fill="{t["muted"]}">Por dia da semana</text>')
    best = wd.index(max(wd))
    for i, v in enumerate(wd):
        y = 186 + i * 16
        bl = max(2, round(v / wtop * (ww - 40)))
        color = t["accent"] if i == best else t["bar"]
        parts.append(f'<text x="{wx}" y="{y + 9}" class="m" font-size="10.5" fill="{t["muted"]}">{WEEKDAYS[i]}</text>')
        parts.append(
            f'<rect class="growx" style="animation-delay:{i * 40}ms" x="{wx + 34}" y="{y}" width="{bl}" height="10" rx="2" fill="{color}"><title>{WEEKDAYS[i]}: {v}</title></rect>'
        )

    return frame(w, h, t, "Atividade no GitHub", f"Últimos 12 meses, {SCOPE}.", "\n".join(parts))


def prs_svg(s: dict, t: dict) -> str:
    p = s["pullRequests"]
    w, h = 412, 330
    rate = p["merged"] / p["total"] if p["total"] else 0
    months = p["perMonth"]
    last12 = sum(m["count"] for m in months)
    parts = [
        stat(24, 104, t, f'{fmt(p["merged"])} de {fmt(p["total"])}', "com merge"),
        stat(224, 104, t, f"{rate:.0%}", "taxa de merge"),
        f'<line x1="24" x2="{w - 24}" y1="146" y2="146" stroke="{t["line"]}"/>',
        f'<text x="24" y="172" class="s" font-size="12" fill="{t["muted"]}">Abertos por mês</text>',
    ]
    top = max((m["count"] for m in months), default=1) or 1
    base, ch, bw, gap = 280, 84, 20, 11
    peak = max(range(len(months)), key=lambda i: months[i]["count"]) if months else -1
    for i, m in enumerate(months):
        bh = max(2, round(m["count"] / top * ch)) if m["count"] else 2
        x = 24 + i * (bw + gap)
        y, mo = m["month"].split("-")
        color = t["accent"] if i == peak else t["bar"]
        parts.append(f'<rect class="grow" style="animation-delay:{i * 35}ms" x="{x}" y="{base - bh}" width="{bw}" height="{bh}" rx="2" fill="{color}"><title>{MONTHS[int(mo) - 1]}/{y}: {m["count"]}</title></rect>')
        parts.append(f'<text x="{x + bw / 2}" y="{base + 15}" text-anchor="middle" class="m" font-size="9.5" fill="{t["muted"]}">{MONTHS[int(mo) - 1][0]}</text>')
        if i == peak:
            parts.append(f'<text x="{x + bw / 2}" y="{base - bh - 6}" text-anchor="middle" class="m" font-size="11" fill="{t["accent"]}">{m["count"]}</text>')
    parts.append(
        f'<text x="24" y="316" class="s" font-size="12" fill="{t["muted"]}">{last12} PRs nos últimos 12 meses · mediana de {fmt(p["medianSize"] or 0)} linhas por PR</text>'
    )
    return frame(w, h, t, "Pull requests", f"Todos os meus PRs, {SCOPE}.", "\n".join(parts))


def languages_svg(s: dict, t: dict) -> str:
    L = s["languages"]
    w, h = 412, 330
    parts = []
    x, y, total_w = 24, 84, w - 48
    for i, item in enumerate(L["items"]):
        seg = item["share"] * total_w
        color = item["color"] or t["bar"]
        parts.append(f'<rect class="growx" style="animation-delay:{i * 50}ms" x="{x:.1f}" y="{y}" width="{max(seg - 2, 1):.1f}" height="12" fill="{color}"/>')
        x += seg
    for i, item in enumerate(L["items"]):
        row_y = 128 + i * 26
        color = item["color"] or t["bar"]
        parts.append(f'<rect x="24" y="{row_y - 9}" width="10" height="10" rx="2" fill="{color}"/>')
        parts.append(f'<text x="44" y="{row_y}" class="s" font-size="13" fill="{t["text"]}">{escape(item["name"])}</text>')
        pct = f'{item["share"] * 100:.1f}%'.replace(".", ",")
        parts.append(f'<text x="{w - 24}" y="{row_y}" text-anchor="end" class="m" font-size="12" fill="{t["muted"]}">{pct}</text>')
        parts.append(f'<line x1="24" x2="{w - 24}" y1="{row_y + 9}" y2="{row_y + 9}" stroke="{t["line"]}"/>')
    return frame(
        w, h, t, "Linguagens",
        f'Cada um dos {L["repos"]} repositórios pesa igual.',
        "\n".join(parts),
    )


def main() -> None:
    data = summarize(fetch())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "stats.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for theme, t in THEMES.items():
        (OUT / f"activity-{theme}.svg").write_text(activity_svg(data, t), encoding="utf-8")
        (OUT / f"pull-requests-{theme}.svg").write_text(prs_svg(data, t), encoding="utf-8")
        (OUT / f"languages-{theme}.svg").write_text(languages_svg(data, t), encoding="utf-8")
    print(json.dumps({k: data[k] for k in ("contributions", "pullRequests")}, ensure_ascii=False)[:600])


if __name__ == "__main__":
    main()
