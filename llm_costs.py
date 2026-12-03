#!/usr/bin/env python3
"""LLM-Kosten-Viewer für OpenRouter (deckt alles ab, was über OpenRouter läuft: Hermes Agent, mail-sort, …).

Befehle:
  python3 llm_costs.py sync          # Daten von OpenRouter holen und in costs.db speichern (Historie > 30 Tage)
  python3 llm_costs.py show          # Übersicht im Terminal
  python3 llm_costs.py html          # Dashboard als costs.html erzeugen
  python3 llm_costs.py all           # sync + show + html

Benötigt einen OpenRouter *Management Key* (OPENROUTER_MANAGEMENT_KEY in .env), keinen normalen API-Key.
Tipp: Pro App einen eigenen OpenRouter-Key mit sprechendem Namen anlegen (z.B. "hermes", "mail-sort"),
dann zeigt der Viewer die Kosten pro App.
Nur Python-Standardbibliothek (>= 3.9).
"""
import argparse
import html
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

API = "https://openrouter.ai/api/v1"
HERE = os.path.dirname(os.path.abspath(__file__))
UNKNOWN_KEY = "(ohne Zuordnung)"


# ---------- .env ------------------------------------------------------------
def load_dotenv(path):
    if not os.path.exists(path):
        return
    if os.name == "posix" and os.stat(path).st_mode & 0o077:
        print(f"Warnung: {path} ist für andere lesbar. Tipp: chmod 600 {path}", file=sys.stderr)
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip().removeprefix("export ").strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            if v and k not in os.environ:
                os.environ[k] = v


# ---------- OpenRouter ------------------------------------------------------
def api_get(path, params=None):
    key = os.environ.get("OPENROUTER_MANAGEMENT_KEY")
    if not key:
        sys.exit("OPENROUTER_MANAGEMENT_KEY fehlt (in .env eintragen). "
                 "Erstellen: openrouter.ai → Settings → Management Keys.")
    base = os.environ.get("OPENROUTER_API_BASE", API).rstrip("/")
    url = base + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}",
                                               "User-Agent": "llm-costs/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as ex:
            if ex.code in (401, 403):
                sys.exit(f"OpenRouter {ex.code}: Ist das ein *Management* Key? ({path})")
            if ex.code == 429 or ex.code >= 500:
                time.sleep(2 * (attempt + 1))
                continue
            sys.exit(f"OpenRouter-Fehler {ex.code} bei {path}: {ex.read().decode(errors='replace')[:200]}")
        except urllib.error.URLError as ex:
            if attempt == 2:
                sys.exit(f"OpenRouter nicht erreichbar: {ex.reason}")
            time.sleep(2)
    sys.exit(f"OpenRouter antwortet nicht ({path}).")


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def day_of(s):
    return str(s or "")[:10]  # "2026-11-30 00:00:00" oder "2026-11-30"


# ---------- Speicher --------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS activity (
  day TEXT, key_hash TEXT, key_label TEXT, model TEXT, provider TEXT,
  requests INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER,
  reasoning_tokens INTEGER, cached_tokens INTEGER, cost_usd REAL,
  PRIMARY KEY (day, key_hash, model, provider)
);
CREATE TABLE IF NOT EXISTS credits (
  ts TEXT PRIMARY KEY, total_credits REAL, total_usage REAL
);
CREATE TABLE IF NOT EXISTS keys (
  key_hash TEXT PRIMARY KEY, label TEXT, disabled INTEGER, limit_usd REAL,
  usage_total REAL, usage_daily REAL, usage_weekly REAL, usage_monthly REAL, updated TEXT
);
"""


def db_open(path):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def activity_rows(params):
    data = api_get("/activity", params).get("data") or []
    return [r for r in data if isinstance(r, dict)]


def aggregate(rows, key_hash, label):
    agg = defaultdict(lambda: [0, 0, 0, 0, 0, 0.0])
    for r in rows:
        k = (day_of(r.get("date")), key_hash, label, r.get("model") or r.get("model_permaslug") or "?",
             r.get("provider_name") or "")
        a = agg[k]
        a[0] += int(num(r.get("requests")))
        a[1] += int(num(r.get("prompt_tokens")))
        a[2] += int(num(r.get("completion_tokens")))
        a[3] += int(num(r.get("reasoning_tokens")))
        a[4] += int(num(r.get("cached_tokens")))
        a[5] += num(r.get("usage"))
    return [(*k, *v) for k, v in agg.items()]


def cmd_sync(con):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    c = api_get("/credits").get("data") or {}
    con.execute("INSERT OR REPLACE INTO credits VALUES (?,?,?)",
                (now, num(c.get("total_credits")), num(c.get("total_usage"))))

    keys = api_get("/keys", {"include_disabled": "true"}).get("data") or []
    for k in keys:
        con.execute("INSERT OR REPLACE INTO keys VALUES (?,?,?,?,?,?,?,?,?)", (
            k.get("hash"), k.get("name") or k.get("label") or k.get("hash", "")[:8],
            int(bool(k.get("disabled"))), k.get("limit"), num(k.get("usage")),
            num(k.get("usage_daily")), num(k.get("usage_weekly")), num(k.get("usage_monthly")), now))

    # Pro Key die letzten 30 Tage, danach der Account gesamt -> Differenz = gelöschte/fremde Keys
    per_key, total = [], activity_rows(None)
    for k in keys:
        if not k.get("hash"):
            continue
        label = k.get("name") or k.get("label") or k["hash"][:8]
        per_key += aggregate(activity_rows({"api_key_hash": k["hash"]}), k["hash"], label)
    tot = {(r[0], r[3], r[4]): r for r in aggregate(total, "", "")}
    assigned = defaultdict(lambda: [0, 0, 0, 0, 0, 0.0])
    for r in per_key:
        a = assigned[(r[0], r[3], r[4])]
        for i in range(6):
            a[i] += r[5 + i]
    rest = []
    for k, t in tot.items():
        a = assigned.get(k, [0, 0, 0, 0, 0, 0.0])
        diff = [t[5 + i] - a[i] for i in range(6)]
        if diff[5] > 1e-9 or diff[0] > 0:
            rest.append((k[0], "", UNKNOWN_KEY, k[1], k[2], *[max(0, d) for d in diff]))
    rows = per_key + rest
    days = {r[0] for r in rows}
    if days:  # Fenster komplett ersetzen (OpenRouter-Werte können sich nachträglich ändern)
        con.execute(f"DELETE FROM activity WHERE day IN ({','.join('?' * len(days))})", list(days))
    con.executemany("INSERT OR REPLACE INTO activity VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    print(f"Sync ok: {len(keys)} Keys, {len(rows)} Tageszeilen ({min(days, default='-')} … {max(days, default='-')}).",
          file=sys.stderr)


# ---------- Auswertung ------------------------------------------------------
def fx():
    rate = num(os.environ.get("CHF_PER_USD"))
    return (rate, "CHF") if rate else (1.0, "USD")


def money(v):
    rate, cur = fx()
    return f"{v * rate:,.2f} {cur}".replace(",", "'")


def summary(con, days):
    since = (date.today() - timedelta(days=days)).isoformat()
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    credit = q("SELECT total_credits, total_usage, ts FROM credits ORDER BY ts DESC LIMIT 1")
    return {
        "days": days,
        "credit": credit[0] if credit else None,
        "by_key": q("""SELECT key_label, SUM(cost_usd), SUM(requests), SUM(prompt_tokens+completion_tokens)
                       FROM activity WHERE day>=? GROUP BY key_label ORDER BY 2 DESC""", since),
        "by_model": q("""SELECT model, SUM(cost_usd), SUM(requests), SUM(prompt_tokens), SUM(completion_tokens),
                         SUM(cached_tokens) FROM activity WHERE day>=? GROUP BY model ORDER BY 2 DESC""", since),
        "by_day": q("""SELECT day, key_label, SUM(cost_usd) FROM activity WHERE day>=?
                       GROUP BY day, key_label ORDER BY day""", since),
        "by_month": q("""SELECT substr(day,1,7), SUM(cost_usd), SUM(requests) FROM activity
                         GROUP BY 1 ORDER BY 1 DESC LIMIT 12"""),
        "keys": q("""SELECT label, usage_daily, usage_weekly, usage_monthly, usage_total, limit_usd, disabled
                     FROM keys ORDER BY usage_monthly DESC"""),
        "first_day": (q("SELECT MIN(day) FROM activity")[0][0] or "-"),
    }


def cmd_show(con, days):
    s = summary(con, days)
    if s["credit"]:
        tc, tu, ts = s["credit"]
        print(f"Guthaben: {money(tc - tu)} übrig  (gekauft {money(tc)}, verbraucht {money(tu)}, Stand {ts[:16]})")
    print("\nPro Key (heute / Woche / Monat laut OpenRouter, inkl. heute):")
    for label, d, w, m, tot, lim, dis in s["keys"]:
        flag = "  [deaktiviert]" if dis else ""
        lim_s = f"  Limit {money(lim)}" if lim else ""
        print(f"  {label[:22]:22} {money(d):>12} {money(w):>12} {money(m):>12}{lim_s}{flag}")
    total = sum(r[1] or 0 for r in s["by_key"])
    print(f"\nLetzte {days} Tage (abgeschlossene Tage): {money(total)}")
    for label, cost, req, tok in s["by_key"]:
        share = (cost / total * 100) if total else 0
        print(f"  {label[:22]:22} {money(cost):>12}  {share:5.1f}%  {req or 0:>7} Requests  {int(tok or 0):>11,} Tokens"
              .replace(",", "'"))
    print("\nTop-Modelle:")
    for model, cost, req, pt, ct, cached in s["by_model"][:10]:
        hit = (cached / pt * 100) if pt else 0
        print(f"  {model[:40]:40} {money(cost):>12}  {req or 0:>6} Req  Cache {hit:4.0f}%")
    print("\nMonate (aus lokaler Historie):")
    for month, cost, req in s["by_month"]:
        print(f"  {month}  {money(cost):>12}  {req or 0:>7} Requests")
    print(f"\nHistorie seit {s['first_day']}. Hinweis: OpenRouter liefert Tagesdaten nur für die letzten 30 "
          "abgeschlossenen Tage, deshalb regelmässig `sync` laufen lassen.")


PALETTE = ["#4f7cff", "#f2994a", "#27ae60", "#bb6bd9", "#eb5757", "#2d9cdb", "#f2c94c", "#828282"]


def cmd_html(con, days, out):
    s = summary(con, days)
    rate, cur = fx()
    labels = [r[0] for r in s["by_key"]]
    named = [lab for lab in labels if lab != UNKNOWN_KEY]
    color = {lab: PALETTE[i % (len(PALETTE) - 1)] for i, lab in enumerate(named)}
    color[UNKNOWN_KEY] = PALETTE[-1]  # grau
    per_day = defaultdict(dict)
    for d, lab, c in s["by_day"]:
        per_day[d][lab] = (c or 0) * rate
    start = date.today() - timedelta(days=days)
    day_list = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    maxv = max([sum(v.values()) for v in per_day.values()] + [0.0001])
    W, H, pad = 760, 220, 30
    bw = (W - pad) / max(len(day_list), 1)
    bars = []
    for i, d in enumerate(day_list):
        y = H - 20
        for lab in labels:
            v = per_day.get(d, {}).get(lab, 0)
            if v <= 0:
                continue
            h = v / maxv * (H - 40)
            y -= h
            bars.append(f'<rect x="{pad + i * bw + 1:.1f}" y="{y:.1f}" width="{max(bw - 2, 1):.1f}" height="{h:.1f}" '
                        f'fill="{color[lab]}"><title>{d} · {html.escape(lab)}: {v:.4f} {cur}</title></rect>')
        if i % max(1, len(day_list) // 6) == 0:
            bars.append(f'<text x="{pad + i * bw:.1f}" y="{H - 4}" class="ax">{d[5:]}</text>')
    bars.append(f'<text x="0" y="14" class="ax">{maxv:.2f}</text><text x="0" y="{H - 22}" class="ax">0</text>')
    legend = "".join(f'<span><i style="background:{color[l]}"></i>{html.escape(l)}</span>' for l in labels)
    total = sum(r[1] or 0 for r in s["by_key"])

    def row(cells):
        return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"

    credit_html = ""
    if s["credit"]:
        tc, tu, ts = s["credit"]
        credit_html = (f'<div class="kpi"><b>{money(tc - tu)}</b><span>Guthaben übrig</span></div>'
                       f'<div class="kpi"><b>{money(tu)}</b><span>verbraucht total</span></div>')
    keys_rows = "".join(row([html.escape(l), money(d), money(w), money(m), money(lim) if lim else "–",
                             "deaktiviert" if dis else ""]) for l, d, w, m, t, lim, dis in s["keys"])
    model_rows = "".join(row([html.escape(m), money(c), r or 0, f"{(ca / pt * 100) if pt else 0:.0f}%"])
                         for m, c, r, pt, ct, ca in s["by_model"][:15])
    month_rows = "".join(row([m, money(c), r or 0]) for m, c, r in s["by_month"])
    page = f"""<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>LLM-Kosten</title>
<style>
:root{{--bg:#fff;--fg:#1d1d1f;--mut:#6e6e73;--line:#e5e5ea;--card:#f7f7f9}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111113;--fg:#f2f2f7;--mut:#98989f;--line:#2c2c30;--card:#1c1c1f}}}}
body{{margin:0;font:15px/1.45 -apple-system,system-ui,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:820px;margin:auto;padding:24px 16px}} h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 8px}}
.mut,.ax{{color:var(--mut);fill:var(--mut);font-size:11px}} .kpis{{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}}
.kpi{{background:var(--card);border-radius:12px;padding:12px 16px;min-width:140px}} .kpi b{{display:block;font-size:20px}}
.kpi span{{color:var(--mut);font-size:12px}} svg{{width:100%;height:auto}}
.legend span{{margin-right:14px;font-size:13px;white-space:nowrap}} .legend i{{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}}
table{{width:100%;border-collapse:collapse;font-size:14px}} td{{padding:6px 4px;border-bottom:1px solid var(--line)}}
td:not(:first-child){{text-align:right;font-variant-numeric:tabular-nums}}
</style></head><body><main>
<h1>LLM-Kosten</h1><div class="mut">OpenRouter · erstellt {datetime.now().strftime('%d.%m.%Y %H:%M')} · Historie seit {s['first_day']}</div>
<div class="kpis">{credit_html}<div class="kpi"><b>{money(total)}</b><span>letzte {days} Tage</span></div></div>
<h2>Kosten pro Tag</h2><div class="legend">{legend}</div>
<svg viewBox="0 0 {W} {H}" role="img" aria-label="Kosten pro Tag nach Key">{''.join(bars)}</svg>
<h2>Pro Key</h2><table><tr class="mut"><td>Key</td><td>heute</td><td>Woche</td><td>Monat</td><td>Limit</td><td></td></tr>{keys_rows}</table>
<h2>Modelle (letzte {days} Tage)</h2><table><tr class="mut"><td>Modell</td><td>Kosten</td><td>Requests</td><td>Cache-Treffer</td></tr>{model_rows}</table>
<h2>Monate</h2><table>{month_rows}</table>
<p class="mut">Werte laut OpenRouter (= die echte Rechnung). Tagesdaten enthalten nur abgeschlossene UTC-Tage.</p>
</main></body></html>"""
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Dashboard: {out}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="LLM-Kosten (OpenRouter)")
    ap.add_argument("cmd", choices=["sync", "show", "html", "all"])
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--db", default=os.path.join(HERE, "costs.db"))
    ap.add_argument("-o", "--out", default=os.path.join(HERE, "costs.html"))
    ap.add_argument("--env", default=os.path.join(HERE, ".env"))
    args = ap.parse_args()
    load_dotenv(args.env)
    con = db_open(args.db)
    if args.cmd in ("sync", "all"):
        cmd_sync(con)
    if args.cmd in ("show", "all"):
        cmd_show(con, args.days)
    if args.cmd in ("html", "all"):
        cmd_html(con, args.days, args.out)


if __name__ == "__main__":
    main()
