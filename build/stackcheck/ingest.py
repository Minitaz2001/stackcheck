"""P6 live intake, private half: a utility bill and a contractor quote -> CANDIDATE private.* fields, for a human to review.

    stackcheck ingest lot.json --bill bill.pdf --quote quote.pdf -o draft_lot.json

What it may write, and nothing else (ALLOWED):
    private.coned_account.account_class, .rolling12_avg_peak_kw, .gas_service_class
    private.project.measures[] (measure_id, rate_id, quantity, cost_usd, replaces)
    private.project.total_project_cost_usd

It never computes an incentive (this module does not import the solver). Every field it writes carries a page and a
verbatim quote, and is kept only if (1) the quote occurs on that page of the document (whitespace collapsed) and (2) the
evidence for the value occurs in the quote: the number itself, the 12 monthly readings a mean was taken over, the
service-class code a class was mapped from. A candidate that fails either check is dropped and listed, not guessed.

Output: the draft state, and a sidecar `<draft>.extract.json` with each field's value, confidence, page and quote, the
dropped candidates, unmapped quote lines, schema + intake findings, and `review.status = "pending"`. `solve --audience
contractor` refuses a pending draft (or watermarks it with --draft) until `stackcheck review STATE --approve`.

Extractors: `rules` (default; deterministic regex, offline) and `llm` (an OpenAI-compatible endpoint, default the local
Qwen on :8096). Both go through the same verification; the model is a proposer, never a source.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ALLOWED = ("private.coned_account.account_class", "private.coned_account.rolling12_avg_peak_kw",
           "private.coned_account.gas_service_class", "private.project.total_project_cost_usd")
MEASURE_FIELDS = ("measure_id", "rate_id", "quantity", "cost_usd", "replaces")
SIDECAR_SCHEMA = "stackcheck.extract/0.1"

RATE_UNIT = {  # handoff/v0.1/rules/coned_rates.yaml, unit column (read-only copy; test_ingest checks it matches)
    "envelope_electric": "kWh", "envelope_steam": "Mlbs", "envelope_gas": "therm", "envelope_oil": "gal",
    "bas_electric": "kWh", "bas_steam": "Mlbs", "bas_gas": "therm", "hvac_fuel_switch": "MMBtu",
    "custom_electric": "kWh", "custom_gas": "therm", "boiler_oar": "therm", "vfd_prescriptive": "kWh",
    "vfd_custom": "kWh", "elevator_modernization": "kWh", "air_compressor": "HP", "elec_space_heat_full": "MMBtu",
    "elec_space_heat_phased": "MMBtu", "elec_dhw": "MMBtu", "waste_heat_electric": "kWh", "pipe_insul_le2in": "LF",
    "refrig_case_replace": "kWh", "anti_sweat_control": "door",
}
UNIT_RE = r"(kWh|therms?|MMBtu|Mlbs|gal(?:lons?)?|HP|LF|doors?)"
UNIT_NORM = {"therms": "therm", "gallon": "gal", "gallons": "gal", "doors": "door"}
FUEL_OF_UNIT = {"kWh": "electric", "therm": "gas", "Mlbs": "steam", "gal": "oil"}

# keyword -> rate_id (or a fuel-suffixed family). First match wins; order is specific -> general.
RATE_KEYWORDS = [
    (r"outside[- ]air reset|\bOAR\b", "boiler_oar"),
    (r"variable[- ]frequency drive|\bVFDs?\b", "vfd"),
    (r"elevator moderni[sz]", "elevator_modernization"),
    (r"air compressor", "air_compressor"),
    (r"pipe insulation", "pipe_insul_le2in"),
    (r"anti[- ]?sweat", "anti_sweat_control"),
    (r"refrigerated case", "refrig_case_replace"),
    (r"waste heat recovery", "waste_heat_electric"),
    (r"(domestic hot water|\bDHW\b).*heat pump|heat pump.*(domestic hot water|\bDHW\b)", "elec_dhw"),
    (r"space heat\w*.*phased|phased.*space heat", "elec_space_heat_phased"),
    (r"space heat\w*.*(electrif|heat pump)", "elec_space_heat_full"),
    (r"fuel[- ]switch", "hvac_fuel_switch"),
    (r"building automation|\bBAS\b|\bBMS\b", "bas_"),
    (r"envelope|window replacement|air[- ]sealing|roof insulation|wall insulation", "envelope_"),
    (r"\bcustom\b", "custom_"),
]
REPLACES = [  # order matters: "non-functional" must hit failed before "functional" could hit operational
    ("failed", r"\bfailed\b|non-?functional|not working|inoperable|\bbroken\b"),
    ("operational", r"fully operational|\boperational\b|in working order"),
    ("nothing", r"add-on|no equipment replaced|replaces no equipment|new installation"),
]
SC_ACCOUNT = {  # ConEd electric service classes -> schema account_class, with the confidence the mapping deserves
    "1": ("residential", 0.8, "SC 1 is residential"),
    "2": ("commercial", 0.6, "SC 2 (general small) covers commercial and industrial; confirm"),
    "8": ("multifamily", 0.7, "SC 8 is multiple dwellings"),
    "9": ("commercial", 0.6, "SC 9 (general large) covers commercial and industrial; confirm"),
    "12": ("multifamily", 0.7, "SC 12 is multiple-dwelling space heating"),
}
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"


@dataclass
class Candidate:
    path: str
    value: object
    confidence: float
    doc: str
    page: int  # 1-based
    quote: str
    evidence: list | None = None  # strings that must occur in the quote; None = the value itself; [] = quote only
    note: str = ""


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def pdf_pages(path) -> list[str]:
    import pypdf
    return [p.extract_text() or "" for p in pypdf.PdfReader(str(path)).pages]


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _dec(s: str) -> str | None:
    try:
        d = Decimal(s.replace(",", "").replace("$", ""))
    except InvalidOperation:
        return None
    return "0" if d == 0 else format(d.normalize(), "f")


def _contains(quote: str, token: str) -> bool:
    q, t = norm(quote).lower(), norm(str(token)).lower()
    if re.fullmatch(r"\$?[\d,]+(?:\.\d+)?", t):
        value = Decimal(t.replace("$", "").replace(",", ""))
        return any(Decimal(n.replace(",", "")) == value
                   for n in re.findall(r"(?<![\w.\-])\d[\d,]*(?:\.\d+)?(?![\w.])", q))
    return t in q


def verify(c: Candidate, docs: dict[str, list[str]]) -> str | None:
    """None if the candidate stands; else the reason it is dropped."""
    pages = docs.get(c.doc)
    if not pages or not (1 <= c.page <= len(pages)):
        return f"no page {c.page} in {c.doc}"
    if not c.quote or norm(c.quote) not in norm(pages[c.page - 1]):
        return f"quote not found verbatim on {c.doc} p{c.page}"
    for tok in (c.evidence if c.evidence is not None else [c.value]):
        if not _contains(c.quote, tok):
            return f"evidence {tok!r} not in the quote"
    return None


# ---------------------------------------------------------------------------
# rules extractor
# ---------------------------------------------------------------------------

def _lines(pages):
    for i, text in enumerate(pages, 1):
        for ln in text.splitlines():
            if ln.strip():
                yield i, ln.strip()


def extract_bill(pages: list[str], doc: str = "bill") -> tuple[list[Candidate], list[dict]]:
    out, dropped = [], []
    for page, ln in _lines(pages):
        m = re.search(r"electric\s+service\s+class(?:ification)?\s*(?:no\.?)?\s*[:\-]?\s*SC[\s-]*(\d+)", ln, re.I)
        if m and m.group(1) in SC_ACCOUNT:
            cls, conf, note = SC_ACCOUNT[m.group(1)]
            out.append(Candidate("private.coned_account.account_class", cls, conf, doc, page, ln,
                                 evidence=[m.group(0)], note=note))
        elif m:
            dropped.append({"path": "private.coned_account.account_class", "doc": doc, "page": page, "quote": ln,
                            "reason": f"SC {m.group(1)} has no account_class mapping"})
        m = re.search(r"account\s+(?:type|class)\s*[:\-]\s*(commercial|industrial|residential|multifamily)", ln, re.I)
        if m:
            out.append(Candidate("private.coned_account.account_class", m.group(1).lower(), 0.9, doc, page, ln,
                                 evidence=[m.group(0)]))
        m = re.search(r"gas\s+service\s+class(?:ification)?\s*(?:no\.?)?\s*[:\-]?\s*(?:SC[\s-]*)?(\d+|negotiated)", ln, re.I)
        if m:
            v = "negotiated" if m.group(1).lower() == "negotiated" else f"SC-{int(m.group(1))}"
            out.append(Candidate("private.coned_account.gas_service_class", v, 0.85, doc, page, ln, evidence=[m.group(0)]))
    # rolling 12-month average peak: one demand reading per bill month, exactly 12 of them on one page
    for page, text in enumerate(pages, 1):
        rows = [(ln.strip(), re.search(rf"^({MONTH}\s*\d{{0,4}})\s.*?([\d,]+(?:\.\d+)?)\s*kW(?!h)", ln.strip(), re.I))
                for ln in text.splitlines()]
        rows = [(ln, m) for ln, m in rows if m]
        if not rows:
            continue
        if len(rows) != 12:
            dropped.append({"path": "private.coned_account.rolling12_avg_peak_kw", "doc": doc, "page": page,
                            "quote": rows[0][0], "reason": f"found {len(rows)} monthly kW readings; the field needs exactly 12"})
            continue
        months = []
        for _, m in rows:
            period = re.fullmatch(r"([a-z]+)\.?\s*(\d{4})", m.group(1), re.I)
            if period:
                abbr = period.group(1)[:3].lower()
                month = "jan feb mar apr may jun jul aug sep oct nov dec".split().index(abbr)
                months.append(int(period.group(2)) * 12 + month)
        if len(set(months)) != 12 or max(months) - min(months) != 11:
            dropped.append({"path": "private.coned_account.rolling12_avg_peak_kw", "doc": doc, "page": page,
                            "quote": rows[0][0], "reason": "need 12 distinct consecutive billing months with years"})
            continue
        vals = [m.group(2) for _, m in rows]
        mean = sum(Decimal(v.replace(",", "")) for v in vals) / 12
        out.append(Candidate("private.coned_account.rolling12_avg_peak_kw", format(mean.normalize(), "f"), 0.85, doc, page,
                             " ".join(ln for ln, _ in rows), evidence=[f"{v} kW" for v in vals],
                             note=f"mean of 12 billed-demand readings ({rows[0][1].group(1)} – {rows[-1][1].group(1)})"))
    return out, dropped


def _rate_for(desc: str, unit: str | None) -> tuple[str | None, str]:
    for pat, rid in RATE_KEYWORDS:
        if re.search(pat, desc, re.I):
            if rid == "vfd":
                return ("vfd_custom" if re.search(r"\bcustom\b", desc, re.I) else "vfd_prescriptive"), ""
            if rid.endswith("_"):
                fuel = FUEL_OF_UNIT.get(unit or "")
                cand = rid + (fuel or "")
                if fuel and cand in RATE_UNIT:
                    return cand, ""
                return None, f"matched {rid}* but no savings unit picks the fuel"
            return rid, ""
    return None, "no rate keyword"


def _items(pages):
    """Quote line items: a line starting with an item number, through the line carrying its price."""
    cur = None
    for page, ln in _lines(pages):
        start = re.match(r"^(\d{1,2})[.)]?\s+(?=\D)", ln)
        if start and not re.match(r"^\d{1,2}\s+(?:of|days?)\b", ln):
            if cur:
                yield cur
            cur = {"no": start.group(1), "page": page, "lines": [ln]}
        elif cur and cur["page"] == page and not re.search(r"\$", " ".join(cur["lines"])):
            cur["lines"].append(ln)
        if cur and re.search(r"\$\s*[\d,]+(?:\.\d\d)?\s*$", ln):
            yield cur
            cur = None
    if cur:
        yield cur


def extract_quote(pages: list[str], doc: str = "quote") -> tuple[list[Candidate], list[dict], list[dict]]:
    out, dropped, unmapped = [], [], []
    k = 0
    for it in _items(pages):
        text = " ".join(it["lines"])
        prices = re.findall(r"\$\s*([\d,]+(?:\.\d\d)?)", text)
        if not prices:
            continue
        um = re.search(rf"([\d,]+(?:\.\d+)?)\s*{UNIT_RE}(?![a-z])", text)
        unit = UNIT_NORM.get(um.group(2).lower(), um.group(2)) if um else None
        if unit and unit.lower() == "hp":
            unit = "HP"
        rid, why = _rate_for(text, unit)
        if rid is None:
            unmapped.append({"doc": doc, "page": it["page"], "quote": text, "reason": why})
            continue
        base = f"private.project.measures[{k}]"
        q = text
        out.append(Candidate(f"{base}.measure_id", f"Q{it['no']}", 1.0, doc, it["page"], q, evidence=[it["no"]],
                             note="quote item number"))
        out.append(Candidate(f"{base}.rate_id", rid, 0.7, doc, it["page"], q,
                             evidence=[re.search(next(p for p, r in RATE_KEYWORDS if re.search(p, text, re.I)), text, re.I).group(0)],
                             note=f"keyword map -> {rid} ({RATE_UNIT[rid]})"))
        cost = _dec(prices[-1])
        out.append(Candidate(f"{base}.cost_usd", cost, 0.9, doc, it["page"], q, evidence=[prices[-1]]))
        if um and unit == RATE_UNIT[rid]:
            out.append(Candidate(f"{base}.quantity", _dec(um.group(1)), 0.8, doc, it["page"], q,
                                 evidence=[um.group(0)], note=f"in the rate's unit ({unit})"))
        else:
            dropped.append({"path": f"{base}.quantity", "doc": doc, "page": it["page"], "quote": q,
                            "reason": f"no quantity in {RATE_UNIT[rid]}" + (f" (found {unit})" if unit else "")})
        for val, pat in REPLACES:
            m = re.search(pat, text, re.I)
            if m:
                out.append(Candidate(f"{base}.replaces", val, 0.7, doc, it["page"], q, evidence=[m.group(0)]))
                break
        k += 1
    for page, ln in _lines(pages):
        m = re.search(r"(total project cost|project total|contract total|total price|grand total)\s*[:\-]?\s*"
                      r"\$\s*([\d,]+(?:\.\d\d)?)", ln, re.I)
        if m:
            out.append(Candidate("private.project.total_project_cost_usd", _dec(m.group(2)), 0.9, doc, page, ln,
                                 evidence=[m.group(0)]))
    return out, dropped, unmapped


# ---------------------------------------------------------------------------
# llm extractor (proposer only; every proposal goes through verify())
# ---------------------------------------------------------------------------

LLM_URL = "http://127.0.0.1:8096/v1"
LLM_MODEL = "qwen4-35b-a3b-ud-iq3_xxs"
LLM_LAUNCHER = r"C:\Strata\start-qwen4-35b-ud-iq3_xxs.bat"

_PROMPT = """You extract fields from a {kind}. Pages are numbered. Return ONLY a JSON list of objects
{{"path": ..., "value": ..., "page": N, "quote": "exact text copied from that page"}}.
Allowed paths: {paths}. For quote line items use private.project.measures[i].<field> with fields
measure_id, rate_id (one of: {rates}), quantity (in the rate's unit), cost_usd, replaces (operational|failed|nothing).
Copy quotes character for character. Omit anything you are not sure of. Never compute incentives.

{pages}"""


def _llm_up(url: str) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/models", timeout=3):
            return True
    except Exception:
        return False


class llm_session:
    """Use a running endpoint; or, with spawn=True, own the server's whole lifecycle (AGENTS.md VRAM hygiene):
    start it, wait for it, and tear the process tree down in __exit__ however the pass ends."""

    def __init__(self, url: str = LLM_URL, spawn: bool = False, launcher: str = LLM_LAUNCHER, wait_s: int = 600):
        self.url, self.spawn, self.launcher, self.wait_s, self.proc = url, spawn, launcher, wait_s, None

    def __enter__(self):
        import subprocess
        import time
        if _llm_up(self.url):
            return self
        if not self.spawn:
            raise RuntimeError(f"no LLM endpoint at {self.url}; start one or pass --spawn-llm")
        self.proc = subprocess.Popen(["cmd", "/c", self.launcher], creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            t = time.time()
            while not _llm_up(self.url):
                if self.proc.poll() is not None or time.time() - t > self.wait_s:
                    raise RuntimeError("the local LLM did not come up")
                time.sleep(3)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc):
        if self.proc is not None:
            import subprocess
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            self.proc = None
        return False

    def ask(self, prompt: str) -> str:
        import urllib.request
        body = json.dumps({"model": LLM_MODEL, "temperature": 0, "max_tokens": 4000,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(self.url.rstrip("/") + "/chat/completions", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"]


def extract_llm(pages: list[str], kind: str, ask) -> list[Candidate]:
    doc = "bill" if kind == "bill" else "quote"
    paths = [p for p in ALLOWED if (doc == "bill") == ("coned_account" in p)]
    text = "\n\n".join(f"--- page {i} ---\n{t}" for i, t in enumerate(pages, 1))
    reply = ask(_PROMPT.format(kind="utility bill" if doc == "bill" else "contractor quote", paths=", ".join(paths),
                               rates=", ".join(RATE_UNIT), pages=text))
    m = re.search(r"\[.*\]", reply, re.S)
    items = json.loads(m.group(0)) if m else []
    out = []
    for x in items:
        if not isinstance(x, dict) or not {"path", "value", "page", "quote"} <= set(x):
            continue
        path, val = str(x["path"]), x["value"]
        ev = [val]
        if path.endswith((".rate_id", ".replaces", ".account_class", ".measure_id")):
            ev = []  # a judgement or a label, not a transcription: only the quote is checked, and confidence says so
        out.append(Candidate(path, val if not isinstance(val, (int, float)) else _dec(str(val)), 0.5, doc,
                             int(x["page"]), str(x["quote"]), evidence=ev, note="proposed by local LLM"))
    return out


# ---------------------------------------------------------------------------
# assemble
# ---------------------------------------------------------------------------

def _allowed(path: str) -> bool:
    if path in ALLOWED:
        return True
    m = re.fullmatch(r"private\.project\.measures\[(\d+)\]\.(\w+)", path)
    return bool(m) and m.group(2) in MEASURE_FIELDS


def _get(state, path):
    cur = state
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            i = int(part[1:-1])
            if not isinstance(cur, list) or i >= len(cur):
                return None
            cur = cur[i]
        else:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(part)
    return cur


def _set(state, path, value):
    parts = re.findall(r"[^.\[\]]+|\[\d+\]", path)
    cur = state
    for a, b in zip(parts, parts[1:]):
        if a.startswith("["):
            i = int(a[1:-1])
            while len(cur) <= i:
                cur.append({})
            cur = cur[i]
        else:
            if cur.get(a) is None:
                cur[a] = [] if b.startswith("[") else {}
            cur = cur[a]
    if parts[-1].startswith("["):
        raise ValueError(path)
    cur[parts[-1]] = value


def ingest(state: dict, bill_pages: list[str] | None = None, quote_pages: list[str] | None = None,
           extractor: str = "rules", ask=None) -> tuple[dict, dict]:
    """-> (draft state, sidecar dict without the check/documents blocks, which the caller fills)."""
    docs = {k: v for k, v in (("bill", bill_pages), ("quote", quote_pages)) if v is not None}
    cands, dropped, unmapped = [], [], []
    if extractor == "rules":
        if bill_pages is not None:
            c, d = extract_bill(bill_pages)
            cands += c; dropped += d
        if quote_pages is not None:
            c, d, u = extract_quote(quote_pages)
            cands += c; dropped += d; unmapped += u
    elif extractor == "llm":
        if ask is None:
            raise ValueError("extractor=llm needs ask()")
        for kind, pages in (("bill", bill_pages), ("quote", quote_pages)):
            if pages is not None:
                cands += extract_llm(pages, kind, ask)
    else:
        raise ValueError(extractor)

    kept: dict[str, Candidate] = {}
    for c in cands:
        if not _allowed(c.path):
            dropped.append({**_brief(c), "reason": "not a field ingest may write"})
            continue
        why = verify(c, docs)
        if why:
            dropped.append({**_brief(c), "reason": why})
            continue
        prev = kept.get(c.path)
        if prev and prev.value != c.value:
            # two documents (or lines) disagree: keep neither, show both
            dropped.append({**_brief(prev), "reason": f"conflicts with {c.value!r} on {c.doc} p{c.page}"})
            dropped.append({**_brief(c), "reason": f"conflicts with {prev.value!r} on {prev.doc} p{prev.page}"})
            kept[c.path] = None
            continue
        if prev is None and c.path in kept:
            continue
        if not prev or c.confidence > prev.confidence:
            kept[c.path] = c
    kept = {p: c for p, c in kept.items() if c is not None}

    # a measure needs measure_id and rate_id (schema `required`); drop the half-ones rather than invent ids
    idx = sorted({int(m.group(1)) for p in kept for m in [re.match(r"private\.project\.measures\[(\d+)\]", p)] if m})
    renum = {}
    for i in idx:
        if f"private.project.measures[{i}].rate_id" in kept and f"private.project.measures[{i}].measure_id" in kept:
            renum[i] = len(renum)
        else:
            for p in [p for p in kept if p.startswith(f"private.project.measures[{i}].")]:
                dropped.append({**_brief(kept.pop(p)), "reason": "its measure has no verified rate_id/measure_id"})

    draft = copy.deepcopy(state)
    fields = []
    if renum:
        old = _get(draft, "private.project.measures") or []
        if old:
            fields.append({"path": "private.project.measures", "value": f"{len(renum)} measures from the quote",
                           "previous": f"{len(old)} measures (replaced)", "confidence": None, "doc": "quote",
                           "page": None, "quote": "", "note": "the quote's line items replace the measures list"})
        draft["private"]["project"]["measures"] = [{} for _ in renum]
    for p, c in sorted(kept.items(), key=lambda kv: _order(kv[0])):
        m = re.match(r"private\.project\.measures\[(\d+)\](.*)", p)
        path = f"private.project.measures[{renum[int(m.group(1))]}]{m.group(2)}" if m else p
        prev = _get(state, path)
        _set(draft, path, c.value)
        fields.append({"path": path, "value": c.value, "previous": prev, "confidence": c.confidence, "doc": c.doc,
                       "page": c.page, "quote": c.quote, "evidence": [str(e) for e in (c.evidence if c.evidence is not None else [c.value])], "note": c.note})
    side = {"schema": SIDECAR_SCHEMA, "extractor": extractor,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "fields": fields, "dropped": dropped, "unmapped": unmapped, "review": {"status": "pending"}}
    return draft, side


def _brief(c: Candidate) -> dict:
    return {"path": c.path, "value": c.value, "doc": c.doc, "page": c.page, "quote": c.quote}


def _order(path):
    m = re.match(r"private\.project\.measures\[(\d+)\]\.(\w+)", path)
    if m:
        return (1, int(m.group(1)), MEASURE_FIELDS.index(m.group(2)))
    return (0, ALLOWED.index(path) if path in ALLOWED else 99, 0)


def sidecar_path(state_path) -> Path:
    p = Path(state_path)
    return p.with_name(p.stem + ".extract.json")


def review_table(side: dict, clip_n: int = 70) -> str:
    def clip(s, n, around=None):
        s = norm(s)
        if len(s) <= n:
            return s
        i = s.lower().find(norm(around).lower()) if around else -1
        if i > n // 3:  # centre the window on the evidence, cut on word boundaries
            a = s.rfind(" ", 0, max(0, i - n // 3)) + 1
            body = s[a:a + n].rsplit(" ", 1)[0] if a + n < len(s) else s[a:]
            return "…" + body + ("…" if a + n < len(s) else "")
        return s[:n].rsplit(" ", 1)[0] + "…"
    rows = [("field", "value", "conf", "source")]
    for f in side["fields"]:
        ev = (f.get("evidence") or [None])[0]
        src = f"{f['doc']} p{f['page']} “{clip(f['quote'], clip_n, ev)}”" if f.get("page") else f.get("note", "")
        conf = "" if f["confidence"] is None else f"{f['confidence']:.2f}"
        rows.append((f["path"].replace("private.", ""), str(f["value"]), conf, src))
    w = [max(len(r[i]) for r in rows) for i in range(3)]
    out = ["  ".join(r[i].ljust(w[i]) for i in range(3)) + "  " + r[3] for r in rows]
    out.insert(1, "  ".join("-" * w[i] for i in range(3)) + "  " + "-" * 6)
    notes = [f"  {f['path'].replace('private.', '')}: {f['note']}" for f in side["fields"]
             if f.get("note") and f.get("confidence") is not None and f["confidence"] < 0.8]
    if notes:
        out += ["", "low-confidence notes:"] + notes
    if side["dropped"]:
        out += ["", "not written (failed verification or ambiguous):"]
        out += [f"  {d['path'].replace('private.', '')}: {d['reason']}  [{d.get('doc')} p{d.get('page')}]" for d in side["dropped"]]
    if side["unmapped"]:
        out += ["", "quote lines not mapped to a rate (counted in the total, not as measures):"]
        out += [f"  {u['doc']} p{u['page']} “{clip(u['quote'], clip_n)}” ({u['reason']})" for u in side["unmapped"]]
    chk = side.get("check") or {}
    if chk.get("schema_errors") or chk.get("intake"):
        out += ["", "check:"] + [f"  schema  {e}" for e in chk.get("schema_errors", [])] + \
               [f"  intake  {f['code']}: {f['message']}" for f in chk.get("intake", [])]
    else:
        out += ["", "check: schema valid, no intake findings"]
    return "\n".join(out)
