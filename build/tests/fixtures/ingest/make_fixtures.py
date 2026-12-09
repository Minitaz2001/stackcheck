"""Regenerate the SYNTHETIC bill and quote PDFs used by tests/test_ingest.py (needs headless Chrome/Edge).
Both documents are fiction: a made-up utility and a made-up contractor, every page stamped SYNTHETIC TEST FIXTURE.
They imitate no real company's branding or layout; they only carry the kinds of lines a real bill or quote has."""
from pathlib import Path
from stackcheck.cli import html_to_pdf

HERE = Path(__file__).parent
CSS = """<style>@page{size:Letter;margin:.6in}body{font:12px/1.45 Arial,sans-serif;color:#222}
.stamp{border:2px solid #b00;color:#b00;font-weight:bold;padding:4px 8px;margin-bottom:10px;text-align:center}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ccc;padding:3px 6px;text-align:left}
.pb{break-before:page}h1{font-size:18px}h2{font-size:14px;margin-top:16px}</style>"""
STAMP = '<div class="stamp">SYNTHETIC TEST FIXTURE: fictional utility, not a real bill. Do not rely on any figure.</div>'

MONTHS = [("Dec 2025", 212), ("Jan 2026", 205), ("Feb 2026", 198), ("Mar 2026", 201), ("Apr 2026", 215), ("May 2026", 238),
          ("Jun 2026", 264), ("Jul 2026", 281), ("Aug 2026", 277), ("Sep 2026", 252), ("Oct 2026", 226), ("Nov 2026", 211)]

bill = f"""<html><head>{CSS}</head><body>{STAMP}
<h1>Example Metro Power &amp; Gas (fictional) — Account Statement</h1>
<p>Account number: 00-0000-0000-0 (synthetic) · Statement date: November 30, 2026<br>
Service address: 295 MADISON AVENUE, NEW YORK, NY 10017</p>
<h2>Electric service</h2>
<p>Electric Service Classification: SC 9 - General Large<br>Meter: direct metered, demand billed</p>
<h2>Gas service</h2>
<p>Gas Service Classification: SC 2 - General Firm Service<br>Therms this period: 8,410</p>
<div class="pb">{STAMP}</div>
<h2>Electric demand history (last 12 bills)</h2>
<table><tr><th>Bill month</th><th>Billed demand</th><th>Usage</th></tr>
{''.join(f'<tr><td>{m}</td><td>{kw} kW</td><td>{kw * 410:,} kWh</td></tr>' for m, kw in MONTHS)}
</table></body></html>"""

ITEMS = [
    ("1", "Boiler outside air reset controls on two existing boilers (add-on control, no equipment replaced)",
     "est. savings 6,200 therms/yr", "$14,800"),
    ("2", "Variable frequency drives on 2 supply fans, replacing fully operational constant-speed starters",
     "est. savings 182,000 kWh/yr", "$46,500"),
    ("3", "Pipe insulation, bare pipe up to 2in, mechanical room (add-on, no equipment replaced)",
     "1,150 LF", "$17,250"),
    ("4", "Domestic hot water heat pump, replaces failed gas-fired water heater (non-functional since August)",
     "est. 410 MMBtu/yr displaced", "$88,000"),
    ("5", "General conditions, mobilization and permits", "", "$12,000"),
]
quote = f"""<html><head>{CSS.replace('fictional utility', 'x')}</head><body>
<div class="stamp">SYNTHETIC TEST FIXTURE: fictional contractor, not a real quote. Do not rely on any figure.</div>
<h1>Northwind Mechanical (fictional) — Proposal Q-0000</h1>
<p>Prepared for: 295 MADISON AVENUE · Date: December 1, 2026 · Valid 60 days</p>
<h2>Scope and pricing</h2>
<table><tr><th>Item</th><th>Description</th><th>Quantity / savings</th><th>Price</th></tr>
{''.join(f'<tr><td>{n}</td><td>{d}</td><td>{q}</td><td>{p}</td></tr>' for n, d, q, p in ITEMS)}
</table>
<p><b>Total project cost: $178,550</b></p>
<p>Exclusions: asbestos abatement, electrical service upgrades beyond the scope above.</p></body></html>"""

if __name__ == "__main__":
    html_to_pdf(bill, str(HERE / "synthetic_bill.pdf"))
    html_to_pdf(quote, str(HERE / "synthetic_quote.pdf"))
