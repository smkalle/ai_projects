"""Render the demo's HTML reports, gated by the semantic graph's trust rule.

A report is rendered only when every table it reads is trusted (owner, glossary term, passing
tests, for the table and everything upstream). Otherwise a "blocked" page says which checks
failed. That decision is recorded in `meta.report_runs`, and the manifest publishes it as the
report's own test, so the catalog shows why a report is missing.

Pages are self-contained (inline CSS, SVG and a little JS), work in light and dark mode, and
every chart has a table view.
"""

from __future__ import annotations

import html
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from ..semantic_graph import SemanticGraph
from .catalog import table_fqn
from .models import REPORTS, Report
from .sources import online_retail, openfoodfacts

E = html.escape

CSS = """
.viz-root{color-scheme:light;--surface-1:#fff;--page:#f9f9f9;--text-primary:#191919;
--text-secondary:#666;--series-1:#257de0;--grid:#e7e7e7;--axis:#c2c2c2;--ring:rgba(11,11,11,.10);
--critical:#dc3c3d;--good:#0aac23}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--series-1:#338ced;
--grid:#303030;--axis:#474747;--ring:rgba(255,255,255,.10)}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#191919;--page:#0b0b0b;
--text-primary:#efefef;--text-secondary:#9c9c9c;--series-1:#338ced;--grid:#303030;--axis:#474747;
--ring:rgba(255,255,255,.10)}
*{box-sizing:border-box}body{margin:0}
.viz-root{background:var(--page);color:var(--text-primary);min-height:100vh;
font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;padding:32px 20px}
main{max-width:980px;margin:0 auto}h1{font-size:28px;margin:0 0 4px}h2{font-size:18px;margin:0 0 4px}
.sub{color:var(--text-secondary);margin:0 0 24px}
.card{background:var(--surface-1);border:1px solid var(--ring);border-radius:12px;padding:20px;margin:0 0 20px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:0 0 20px}
.tile{background:var(--surface-1);border:1px solid var(--ring);border-radius:12px;padding:16px}
.tile .v{font-size:28px;font-weight:650;font-variant-numeric:tabular-nums}.tile .k{color:var(--text-secondary);font-size:13px}
svg{display:block;width:100%;height:auto;overflow:visible}
svg text{fill:var(--text-secondary);font-size:12px}svg .lbl{fill:var(--text-primary)}
.note{color:var(--text-secondary);font-size:13px;margin:8px 0 0}
details{margin-top:12px}summary{cursor:pointer;color:var(--text-secondary);font-size:13px}
table{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums;margin-top:8px}
th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--grid)}td.n,th.n{text-align:right}
.tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);
border:1px solid var(--ring);border-radius:8px;padding:6px 10px;font-size:13px;box-shadow:0 4px 16px rgba(0,0,0,.12);
display:none;z-index:9}.tip b{font-variant-numeric:tabular-nums}
.blocked{border-left:4px solid var(--critical)}.status{font-weight:650}
.foot{color:var(--text-secondary);font-size:12px;margin-top:28px}
[data-tip]{cursor:default}[data-tip]:focus{outline:2px solid var(--series-1);outline-offset:1px}
"""

JS = """
(()=>{const tip=document.createElement('div');tip.className='tip';document.querySelector('.viz-root').append(tip);
function show(el,x,y){const [v,l]=el.dataset.tip.split('|');tip.replaceChildren();const b=document.createElement('b');
b.textContent=v;tip.append(b,document.createTextNode(' '+(l||'')));tip.style.display='block';
tip.style.left=Math.min(x+14,innerWidth-tip.offsetWidth-8)+'px';tip.style.top=(y+14)+'px';}
for(const el of document.querySelectorAll('[data-tip]')){
 el.addEventListener('pointermove',e=>{show(el,e.clientX,e.clientY);const x=el.dataset.x;
  if(x){const c=el.closest('svg').querySelector('.xhair');c.setAttribute('x1',x);c.setAttribute('x2',x);c.style.display='';}});
 el.addEventListener('pointerleave',()=>{tip.style.display='none';const c=el.closest('svg').querySelector('.xhair');if(c)c.style.display='none';});
 el.addEventListener('focus',()=>{const r=el.getBoundingClientRect();show(el,r.right,r.top);});
 el.addEventListener('blur',()=>{tip.style.display='none';});}})();
"""


def _money(v: float) -> str:
    return f"£{v:,.0f}"


def _compact(v: float) -> str:
    for div, unit in ((1e6, "M"), (1e3, "k")):
        if abs(v) >= div:
            return f"£{v / div:.1f}".removesuffix(".0") + unit
    return f"£{v:,.0f}"


def _table(headers: list[str], rows: list[list], numeric: set[int]) -> str:
    head = "".join(f'<th class="{"n" if i in numeric else ""}">{E(h)}</th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td class="{"n" if i in numeric else ""}">{E(str(c))}</td>'
                                     for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<details><summary>Table view</summary><table><tr>{head}</tr>{body}</table></details>"


def _fit(name: str, width: int) -> str:
    """Shorten a label to fit `width` px (about 7.5 px a character at 12 px)."""
    room = int(width / 7.5) - 2
    return name if len(name) <= room else name[: room - 1].rstrip() + "…"


def _bars(items: list[tuple[str, float]], fmt: Callable[[float], str], label_w: int = 190) -> str:
    """Horizontal bars, one series: label left, value right of the bar, rounded data end."""
    w, row, bar = 900, 30, 14
    plot = w - label_w - 90
    top = max((v for _, v in items), default=0) or 1
    parts = [f'<svg viewBox="0 0 {w} {row * len(items) + 8}" role="img">']
    parts.append(f'<line x1="{label_w}" x2="{label_w}" y1="0" y2="{row * len(items)}" stroke="var(--axis)"/>')
    for i, (name, v) in enumerate(items):
        y = i * row + (row - bar) / 2
        bw = max(0.0, plot * v / top)
        r = min(4, bw)
        path = (f"M{label_w},{y} h{bw - r:.1f} a{r},{r} 0 0 1 {r},{r} v{bar - 2 * r} "
                f"a{r},{r} 0 0 1 {-r},{r} h{-(bw - r):.1f} z") if bw > 0 else ""
        tip = E(f"{fmt(v)}|{name}")
        parts.append(f'<g data-tip="{tip}" tabindex="0"><rect x="0" y="{i * row}" width="{w}" height="{row}" '
                     f'fill="transparent"/><path d="{path}" fill="var(--series-1)"/>'
                     f'<text x="{label_w - 8}" y="{y + bar - 3}" text-anchor="end" class="lbl">{E(_fit(name, label_w))}</text>'
                     f'<text x="{label_w + bw + 6:.1f}" y="{y + bar - 3}">{E(fmt(v))}</text></g>')
    parts.append("</svg>")
    return "".join(parts)


def _line(points: list[tuple[str, float]], fmt: Callable[[float], str]) -> str:
    """One-series line with gridlines, a crosshair and a per-month hit target."""
    w, h, left, bottom, top_pad = 900, 300, 64, 28, 12
    plot_w, plot_h = w - left - 16, h - bottom - top_pad
    hi = max(v for _, v in points) * 1.1 or 1
    step = 10 ** (len(str(int(hi))) - 1)
    ticks = [t for t in range(0, int(hi) + 1, max(step // 2 if hi / step < 4 else step, 1))]
    x = lambda i: left + plot_w * i / max(len(points) - 1, 1)  # noqa: E731
    y = lambda v: top_pad + plot_h * (1 - v / hi)  # noqa: E731
    parts = [f'<svg viewBox="0 0 {w} {h}" role="img">']
    for t in ticks:
        parts.append(f'<line x1="{left}" x2="{w - 16}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="var(--grid)"/>'
                     f'<text x="{left - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{E(_compact(t))}</text>')
    parts.append(f'<line x1="{left}" x2="{w - 16}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="var(--axis)"/>')
    for i, (label, _) in enumerate(points):
        if label[5:7] == "01":  # one tick per year, at January
            parts.append(f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{y(0):.1f}" y2="{y(0) + 4:.1f}" stroke="var(--axis)"/>'
                         f'<text x="{x(i):.1f}" y="{h - 8}" text-anchor="middle">Jan {E(label[:4])}</text>')
    d = " ".join(f"{'M' if i == 0 else 'L'}{x(i):.1f},{y(v):.1f}" for i, (_, v) in enumerate(points))
    parts.append(f'<line class="xhair" y1="{top_pad}" y2="{y(0):.1f}" stroke="var(--axis)" style="display:none"/>')
    parts.append(f'<path d="{d}" fill="none" stroke="var(--series-1)" stroke-width="2" '
                 f'stroke-linejoin="round" stroke-linecap="round"/>')
    i, v = len(points) - 1, points[-1][1]
    parts.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="4" fill="var(--series-1)" '
                 f'stroke="var(--surface-1)" stroke-width="2"/>')
    half = plot_w / max(len(points) - 1, 1) / 2
    for i, (label, v) in enumerate(points):
        parts.append(f'<rect data-tip="{E(fmt(v))}|{E(label[:7])}" data-x="{x(i):.1f}" tabindex="0" '
                     f'x="{x(i) - half:.1f}" y="{top_pad}" width="{2 * half:.1f}" height="{plot_h}" fill="transparent"/>')
    parts.append("</svg>")
    return "".join(parts)


def _page(title: str, subtitle: str, body: str, sources: str) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><style>{CSS}</style></head>
<body><div class="viz-root"><main>
<h1>{E(title)}</h1><p class="sub">{E(subtitle)}</p>
{body}
<p class="foot">Generated {now} by the Agentic Data Platform tutorial. {sources}</p>
</main></div><script>{JS}</script></body></html>
"""


SALES_SOURCE = f"Data: {E(online_retail.CITATION)} Licence {online_retail.LICENSE}."
CATALOG_SOURCE = f"Data: {E(openfoodfacts.CITATION)}."


def _sales_overview(con: duckdb.DuckDBPyConnection) -> str:
    monthly = con.execute("SELECT strftime(month, '%Y-%m-%d'), sum(net_revenue) FROM mart.monthly_revenue "
                          "GROUP BY 1 ORDER BY 1").fetchall()
    last_month = monthly[-1][0][:7]
    tot = con.execute("SELECT sum(net_revenue), sum(gross_revenue), sum(cancelled_revenue) "
                      "FROM mart.monthly_revenue").fetchone()
    orders = con.execute("SELECT count(*) FILTER (WHERE NOT is_cancellation) FROM core.orders").fetchone()[0]
    customers = con.execute("SELECT count(*) FROM mart.customer_rfm").fetchone()[0]
    markets = con.execute("SELECT country, sum(net_revenue) v FROM mart.monthly_revenue GROUP BY 1 "
                          "ORDER BY v DESC LIMIT 10").fetchall()
    segments = con.execute("SELECT segment, count(*), round(sum(monetary)) FROM mart.customer_rfm "
                           "GROUP BY 1 ORDER BY 2 DESC").fetchall()
    tiles = "".join(f'<div class="tile"><div class="v">{E(v)}</div><div class="k">{E(k)}</div></div>' for k, v in [
        ("Net revenue", _compact(tot[0])), ("Orders", f"{orders:,}"), ("Customers with an order", f"{customers:,}"),
        ("Revenue cancelled", f"{tot[2] / tot[1]:.1%}")])
    return f"""<div class="tiles">{tiles}</div>
<section class="card"><h2>Net revenue by month</h2><p class="sub">Product lines only, GBP, all markets.</p>
{_line([(m, v) for m, v in monthly], _money)}
<p class="note">{E(last_month)} is a partial month: the data ends on 9 December 2011.</p>
{_table(["Month", "Net revenue"], [[m[:7], _money(v)] for m, v in monthly], {1})}</section>
<section class="card"><h2>Top 10 markets</h2><p class="sub">Net revenue over the whole period.</p>
{_bars(markets, _compact)}
{_table(["Country", "Net revenue"], [[c, _money(v)] for c, v in markets], {1})}</section>
<section class="card"><h2>Customer segments</h2><p class="sub">Registered customers by RFM segment.</p>
{_bars([(s, n) for s, n, _ in segments], lambda v: f"{v:,.0f} customers")}
{_table(["Segment", "Customers", "Product revenue"], [[s, f"{n:,}", _money(m)] for s, n, m in segments], {1, 2})}
</section>"""


def _product_performance(con: duckdb.DuckDBPyConnection) -> str:
    top = con.execute("SELECT description, net_revenue, units_sold, cancellation_rate FROM mart.product_performance "
                      "WHERE description IS NOT NULL ORDER BY net_revenue DESC LIMIT 15").fetchall()
    cancelled = con.execute("SELECT description, units_sold, units_cancelled, cancellation_rate "
                            "FROM mart.product_performance WHERE units_sold >= 500 AND description IS NOT NULL "
                            "ORDER BY cancellation_rate DESC LIMIT 10").fetchall()
    return f"""<section class="card"><h2>Top 15 products by net revenue</h2><p class="sub">GBP after cancellations.</p>
{_bars([(d, v) for d, v, _, _ in top], _compact, 260)}
{_table(["Product", "Net revenue", "Units sold", "Cancelled"],
        [[d, _money(v), f"{u:,}", f"{c or 0:.1%}"] for d, v, u, c in top], {1, 2, 3})}</section>
<section class="card"><h2>Most cancelled</h2><p class="sub">Products with at least 500 units sold.</p>
{_bars([(d, c or 0) for d, _, _, c in cancelled], lambda v: f"{v:.1%}", 260)}
{_table(["Product", "Units sold", "Units cancelled", "Rate"],
        [[d, f"{u:,}", f"{x:,}", f"{c or 0:.1%}"] for d, u, x, c in cancelled], {1, 2, 3})}</section>"""


def _catalog_overview(con: duckdb.DuckDBPyConnection) -> str:
    rows = con.execute("SELECT * FROM mart.catalog_category_summary ORDER BY share_nutri_score_ab DESC").fetchall()
    products = sum(r[1] for r in rows)
    tiles = "".join(f'<div class="tile"><div class="v">{E(v)}</div><div class="k">{E(k)}</div></div>' for k, v in [
        ("Products", f"{products:,}"), ("Categories", str(len(rows))),
        ("Brands", f"{con.execute('SELECT count(DISTINCT brand) FROM stg.catalog_products').fetchone()[0]:,}")])
    label = lambda c: c.replace("-", " ").capitalize()  # noqa: E731
    return f"""<div class="tiles">{tiles}</div>
<section class="card"><h2>Share of products with Nutri-Score A or B</h2>
<p class="sub">Among products with a grade, by category.</p>
{_bars([(label(r[0]), r[3] or 0) for r in rows], lambda v: f"{v:.0%}")}
{_table(["Category", "Products", "Brands", "Nutri-Score A/B", "No grade", "Avg NOVA", "Organic"],
        [[label(r[0]), r[1], r[2], f"{r[3] or 0:.0%}", r[4], r[5], f"{r[6] or 0:.0%}"] for r in rows],
        {1, 2, 3, 4, 5, 6})}</section>"""


RENDERERS = {"sales_overview": (_sales_overview, SALES_SOURCE),
             "product_performance": (_product_performance, SALES_SOURCE),
             "catalog_overview": (_catalog_overview, CATALOG_SOURCE)}


def _blocked(r: Report, problems: dict[str, list[str]]) -> str:
    items = "".join(f"<li><code>{E(t)}</code>: {E('; '.join(why))}</li>" for t, why in problems.items())
    return f"""<section class="card blocked"><p class="status">✕ Blocked: not rendered</p>
<p>This report reads tables that fail the platform's trust rule (owner, glossary term and passing
quality tests, for the table and everything upstream of it):</p><ul>{items}</ul>
<p class="note">Fix the failing tests, rebuild, and render again. To look at the numbers anyway, run
<code>adp-ecommerce report --allow-untrusted</code>; the page will say it is untrusted.</p></section>"""


REPORT_RUNS = """CREATE TABLE IF NOT EXISTS meta.report_runs (report VARCHAR, status VARCHAR,
    inputs_trusted BOOLEAN, problems VARCHAR, path VARCHAR, rendered_at TIMESTAMP)"""


def render_all(con: duckdb.DuckDBPyConnection, graph: SemanticGraph, out_dir: Path,
               allow_untrusted: bool = False, log=print) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    con.execute(REPORT_RUNS)
    con.execute("DELETE FROM meta.report_runs")
    runs = []
    for r in REPORTS:
        problems: dict[str, list[str]] = {}
        for t in r.reads:
            tr = graph.trust(table_fqn(t))
            if not tr.trusted:
                why = list(tr.reasons) + [f"upstream {u.rsplit('.', 2)[-2]}.{u.rsplit('.', 1)[-1]} fails"
                                          for u in tr.untrusted_upstream]
                problems[t] = why
        trusted = not problems
        render, source = RENDERERS[r.name]
        if trusted or allow_untrusted:
            body = render(con)
            if not trusted:
                items = "".join(f"<li><code>{E(t)}</code>: {E('; '.join(w))}</li>" for t, w in problems.items())
                body = ('<section class="card blocked"><p class="status">⚠ Untrusted inputs: rendered on request</p>'
                        f"<ul>{items}</ul></section>" + body)
            status = "rendered"
        else:
            body, status = _blocked(r, problems), "blocked"
        path = out_dir / f"{r.name}.html"
        path.write_text(_page(r.title, r.description, body, source))
        con.execute("INSERT INTO meta.report_runs VALUES (?, ?, ?, ?, ?, now())",
                    [r.name, status, trusted, json.dumps(problems), str(path)])
        runs.append({"report": r.name, "status": status, "inputs_trusted": trusted, "problems": problems,
                     "path": str(path)})
        log(f"  {status:8s} {r.name:22s} {path}" + ("" if trusted else f"  (untrusted: {', '.join(problems)})"))
    _index(out_dir, runs)
    return runs


def _index(out_dir: Path, runs: list[dict]) -> None:
    by_name = {r.name: r for r in REPORTS}
    rows = "".join(
        f'<section class="card{"" if x["status"] == "rendered" else " blocked"}"><h2><a href="{E(x["report"])}.html">'
        f'{E(by_name[x["report"]].title)}</a></h2><p class="sub">{E(by_name[x["report"]].description)}</p>'
        f'<p class="status">{"✓ Rendered, inputs trusted" if x["inputs_trusted"] else ("⚠ Rendered with untrusted inputs" if x["status"] == "rendered" else "✕ Blocked: inputs untrusted")}</p></section>'
        for x in runs)
    (out_dir / "index.html").write_text(_page("Open ecommerce reports", "Rendered only from trusted tables.", rows, ""))
