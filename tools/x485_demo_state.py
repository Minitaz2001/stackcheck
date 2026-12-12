"""Build x485 demo states: a v0.3 golden state plus private.residential and 485-x events (helper for vectors/tests)."""
import copy, json
from pathlib import Path
H = Path(__file__).resolve().parents[1] / "handoff" / "x485-v0.3"

def base(vid="R-1012750050"):
    vec = json.loads((H / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
    return copy.deepcopy(next(v for v in vec if v["id"] == vid)["building_state"])

def residential(**kw):
    r = {"x485_project": True, "all_rental": True, "dwelling_units": 99, "largest_building_units": 99, "zone_485x": "none",
         "elects_option_c": False, "affordable_units": 20, "uap_units": 0, "weighted_ami": "0.80", "income_bands": 3,
         "max_income_band": "1.00", "regulated_units": 20, "planned_gsf": "85000", "zoned_units_standard": None,
         "zoned_units_uap": None}
    r.update(kw)
    return r

def state(as_of="2026-12-10", events=None, vid="R-1012750050", **kw):
    bs = base(vid)
    bs["as_of"] = as_of
    bs["private"]["residential"] = residential(**kw)
    ev = bs["private"].setdefault("events", {}) or {}
    ev.update(events or {})
    bs["private"]["events"] = ev
    return bs
