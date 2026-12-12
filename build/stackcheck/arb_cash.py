"""Undiscounted project balance through 2032 (Track 2.3), on frozen handoff/v0.3 under the S3 certification contract.

The inequality, per mode M (floor, planning = solve.py "conservative", upside), for a pair of concrete states that
differ only in their LL84 energy use (`before` = the building with the project, as filed; `after` = the same
building's energy once the project is installed):

    STK-TOT-001(M, before) + 3 x [LL97-PEN-003(M, before) - LL97-PEN-003(M, after)]  >=  outlay

LL97-PEN-003 is the 2030-2034 excess-emissions penalty (statutory maximum, $268/tCO2e). outlay has two readings:
    project  private.project.total_project_cost_usd (the task's literal inequality)
    full     that plus private.study.study_cost_usd (a FlexTech study is a distinct project whose fee the owner
             also pays; FlexTech's cost-share is counted in STK-TOT-001, so leaving its fee out would count half
             a transaction). Every witness is required to hold under `full`; both are reported.

Search. Z3 runs over the encoder's own terms (z3enc.Encoder, the symbolic twin of solve.py): every leaf is pinned to
a template value except a declared free set of money leaves, which become integer cents. The after-state's penalty
is the same encoder term with the after-state's energy pinned. CP-SAT (opt.search) proposes multifamily bundles.
Nothing Z3 or CP-SAT computes is reported: `certify_pair` runs both states through cliff_arb.certify_state (solve.py
in three modes + intake.py), compares the encoder's predicted dollars for every payout rule, the stack total and
both penalties, and records any gap over $0.01 as a mismatch. Mismatches are failures; nothing here adjusts them.

SCENARIO INPUTS (none of these is a program figure; every witness lists the ones it uses): floor area and ESPM use,
baseline energy use, measure savings (kWh, therms, MMBtu), peak kW saved, the kWh-per-peak-kW ratio (equivalent
full-load hours), boiler efficiency and heat-pump seasonal COP for electrification, FlexTech study cost and annual
energy spend, every project and measure cost. Program figures come only from handoff/v0.3 through solve.py.

Readings to keep in view when quoting a result:
  - The avoided penalty is a statutory maximum ("not more than"), undiscounted, and accrues in 2030-2032, not on day
    1. `incentives_alone` in each certificate says whether the incentive stack by itself covers the outlay.
  - Dated future events (a project not yet built) are what the engine sees; a "live" witness's floor counts planned
    dates as facts, as the golden vectors do.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_FLOOR
from pathlib import Path

import z3

from .cliff_arb import TOL, V03, StateCert, certify_state, solver
from .z3enc import Encoder

D0 = Decimal(0)
PEN = "LL97-PEN-003"            # 2030-2034 limits
EMI = "LL97-EMI-002"            # 2030-2034 coefficients
YEARS = 3
TPC = "private.project.total_project_cost_usd"
STUDY = "private.study.study_cost_usd"
ENERGY = ("elec_grid_kwh", "natural_gas_kbtu", "fuel_oil_2_kbtu", "fuel_oil_4_kbtu", "district_steam_kbtu")
MODES = (("floor", "FLOOR"), ("planning", "CONSERVATIVE"), ("upside", "UPSIDE"))
MODE_KEY = dict(MODES)
READINGS = ("project", "full")
KBTU_PER_KWH = Decimal("3.412")  # unit conversion (1 kWh = 3,412 Btu), not a program figure
SYN_BBL = {"QN": "4999990001", "BX": "2999990001"}
SYN_NOTE = ("SYNTHETIC: tax block 99999 is not a DOF block in this borough (PLUTO 64uk-42ks, $where=block=99999, "
            "fetched 2026-12-09, returns only 1999990009 in Manhattan)")
INCENTIVE_RULES = ("CE-PAYE-001", "CE-PAYG-001", "CE-PAY-001", "CE-NWS-001", "FT-PAY-001",
                   "MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")


def golden(vid: str, handoff: Path | str = V03) -> dict:
    vs = json.loads((Path(handoff) / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
    return copy.deepcopy(next(v for v in vs if v["id"] == vid)["building_state"])


def _d(x) -> Decimal:
    return Decimal(str(x))


def _s(x: Decimal) -> str:
    return format(x, "f")


def cents_str(x: Decimal) -> str:
    return _s(x.quantize(Decimal("0.01")))


# ---------------------------------------------------------------------------
# dotted paths into a state dict ("private.project.measures[0].cost_usd")
# ---------------------------------------------------------------------------

def _parts(path: str):
    out = []
    for part in path.split("."):
        name, _, idx = part.partition("[")
        out.append(name)
        if idx:
            out.append(int(idx[:-1]))
    return out


def get_path(state: dict, path: str):
    cur = state
    for p in _parts(path):
        if isinstance(p, int):
            if not isinstance(cur, list) or p >= len(cur):
                return None
            cur = cur[p]
        else:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(p)
    return cur


def set_path(state: dict, path: str, value) -> None:
    ps = _parts(path)
    cur = state
    for p in ps[:-1]:
        cur = cur[p]
    cur[ps[-1]] = value


# ---------------------------------------------------------------------------
# scenarios (every field is a SCENARIO INPUT unless it names a handoff rate id)
# ---------------------------------------------------------------------------

@dataclass
class CIMeasure:
    rate_id: str                      # handoff/v0.3 coned_rates.yaml key
    quantity: Decimal                 # SCENARIO: annual savings in the rate's unit
    peak_kw_saved: Decimal = D0       # SCENARIO: summer coincident peak kW (NWS bonus)
    cost_usd: Decimal | None = None   # SCENARIO (or left free for Z3)
    replaces: str = "operational"


@dataclass
class CIScenario:
    """C&I office in the ConEd Jamaica network (NWS bonus) with an optional FlexTech study."""
    label: str
    measures: list
    gfa_sf: Decimal = Decimal("100000")            # SCENARIO
    espm_type: str = "Office"                      # SCENARIO (an ll97_factors.yaml row)
    elec_kwh: Decimal = Decimal("2200000")         # SCENARIO baseline
    gas_kbtu: Decimal = Decimal("4000000")         # SCENARIO baseline
    peak_kw: Decimal = Decimal("500")              # SCENARIO: account rolling-12 average peak
    gas_class: str = "SC-2"                        # SCENARIO: gas service class ("SC-14" leaves gas measures out)
    study_cost_usd: Decimal | None = None          # SCENARIO: FlexTech study fee (None = no study)
    annual_energy_expenditure_usd: Decimal | None = None  # SCENARIO (FlexTech 20% cap base)
    total_project_cost_usd: Decimal | None = None  # SCENARIO (or left free for Z3)
    timeline: str = "completed_2026"               # completed_2026 | live_2027 | ntp_missing
    as_of: str = "2026-12-09"

    def inputs(self) -> dict:
        return {"building": f"{self.espm_type}, {self.gfa_sf} sf ESPM GFA, one building, CBL pathway CP0",
                "baseline_energy": {"elec_grid_kwh": _s(self.elec_kwh), "natural_gas_kbtu": _s(self.gas_kbtu)},
                "rolling12_avg_peak_kw": _s(self.peak_kw), "gas_service_class": self.gas_class,
                "measures": [{"rate_id": m.rate_id, "annual_savings": _s(m.quantity), "peak_kw_saved": _s(m.peak_kw_saved),
                              "replaces": m.replaces} for m in self.measures],
                "flextech_study_cost_usd": None if self.study_cost_usd is None else _s(self.study_cost_usd),
                "annual_energy_expenditure_usd": None if self.annual_energy_expenditure_usd is None
                else _s(self.annual_energy_expenditure_usd),
                "after_state": "elec minus electric kWh saved; gas minus 100 kBtu per therm saved",
                "timeline": self.timeline, "as_of": self.as_of}


CI_EVENTS = {
    "completed_2026": {
        "flextech_application_complete": "2025-11-03", "flextech_po_issued": "2025-12-01",
        "flextech_study_work_start": "2025-12-15", "flextech_study_complete": "2026-01-20",
        "coned_application_submitted": "2026-02-02", "coned_piol_issued": "2026-02-20", "coned_piol_signed": "2026-03-01",
        "coned_pre_inspection_complete": "2026-03-05", "coned_nws_agreement_signed": "2026-03-06",
        "coned_ntp_issued": "2026-03-10", "coned_nws_pre_mv_complete": "2026-03-10", "equipment_install_start": "2026-03-16",
        "equipment_install_complete": "2026-09-15", "coned_completion_submitted": "2026-09-30"},
    # applied before 2026-12-31 (still possible on 2026-12-09), installed and ready by the NWS line 2027-05-01
    "live_2027": {
        "flextech_application_complete": "2026-12-11", "flextech_po_issued": "2026-12-28",
        "flextech_study_work_start": "2027-01-04",
        "coned_application_submitted": "2026-12-15", "coned_piol_issued": "2027-01-08", "coned_piol_signed": "2027-01-12",
        "coned_pre_inspection_complete": "2027-01-19", "coned_nws_agreement_signed": "2027-01-20",
        "coned_ntp_issued": "2027-01-25", "coned_nws_pre_mv_complete": "2027-01-25", "equipment_install_start": "2027-02-01",
        "equipment_install_complete": "2027-04-01", "coned_completion_submitted": "2027-04-15"},
}
CI_EVENTS["ntp_missing"] = {k: v for k, v in CI_EVENTS["completed_2026"].items() if k != "coned_ntp_issued"}


def ci_states(sc: CIScenario, handoff: Path | str = V03) -> tuple[dict, dict]:
    """(before, after) for a C&I scenario. Built on golden F17's key set; every value below is synthetic."""
    s = golden("F17-cap-nws-project-cost", handoff)
    s["as_of"] = sc.as_of
    pub = s["public"]
    pub.update(bbl=SYN_BBL["QN"], address=SYN_NOTE, borough="QN", zipcode=None)
    g = _s(sc.gfa_sf)
    pub["pluto"].update(bldgclass="O4", landuse="5", gsf_total=g, res_area="0", com_area=g, office_area=g,
                        retail_area="0", num_buildings=1, units_res=0, year_built=1970, latitude=None, longitude=None,
                        provenance={"doc_id": "synthetic"})
    pub["cbl"] = {"on_ll97_cbl": True, "compliance_pathways": [0], "bins": [], "dof_gsf": g, "dof_building_count": 1,
                  "provenance": {"doc_id": "synthetic"}}
    pub["ll84"] = {"report_year": 2025, "calendar_year": 2024, "selection_status": "SINGLE",
                   "primary_property_type": sc.espm_type, "property_uses": [{"espm_type": sc.espm_type, "gfa_sf": g}],
                   "property_gfa_sf": g, "elec_grid_kwh": _s(sc.elec_kwh), "natural_gas_kbtu": _s(sc.gas_kbtu),
                   "fuel_oil_2_kbtu": "0", "fuel_oil_4_kbtu": "0", "district_steam_kbtu": "0",
                   "annual_max_demand_kw": None, "provenance": {"doc_id": "synthetic"}}
    pub["zones"].update(coned_jamaica_network=True, mn_south_of_96th_centerline=False, mn_south_of_59th_centerline=False)
    pr = s["private"]
    pr["coned_account"] = {"account_class": "commercial", "directly_metered": True, "rolling12_avg_peak_kw": _s(sc.peak_kw),
                           "gas_service_class": sc.gas_class, "sbc_paid": True}
    study = sc.study_cost_usd is not None
    pr["building"].update(sector_for_flextech="commercial" if study else None,
                          annual_energy_expenditure_usd=None if sc.annual_energy_expenditure_usd is None
                          else _s(sc.annual_energy_expenditure_usd))
    pr["study"] = {"planned": True if study else None, "study_cost_usd": _s(sc.study_cost_usd) if study else None,
                   "service_type": "ll97_decarbonization_plan" if study else None,
                   "first_time_flextech_participant": None, "entity_flextech_2yr_total_usd": None}
    pr["project"]["total_project_cost_usd"] = None if sc.total_project_cost_usd is None else cents_str(sc.total_project_cost_usd)
    pr["project"]["measures"] = [
        {"measure_id": f"m{i + 1}", "rate_id": m.rate_id, "quantity": _s(m.quantity),
         "cost_usd": None if m.cost_usd is None else cents_str(m.cost_usd), "peak_kw_saved": _s(m.peak_kw_saved),
         "replaces": m.replaces} for i, m in enumerate(sc.measures)]
    pr["prior_incentives"] = {"applied_or_received_same_project": []}
    ev = dict(CI_EVENTS[sc.timeline])
    if not study:
        ev = {k: v for k, v in ev.items() if not k.startswith("flextech")}
    pr["events"] = ev
    after = copy.deepcopy(s)
    rates = solver(handoff).rates
    kwh = sum((m.quantity for m in sc.measures if rates[m.rate_id]["unit"] == "kWh"), D0)
    therm = sum((m.quantity for m in sc.measures if rates[m.rate_id]["unit"] == "therm"), D0)
    after["public"]["ll84"].update(elec_grid_kwh=_s(sc.elec_kwh - kwh), natural_gas_kbtu=_s(sc.gas_kbtu - 100 * therm))
    return s, after


@dataclass
class MFScenario:
    """Regulated-affordable (or rent-roll) multifamily building; AMEEP-E electrifies space heat and DHW off oil."""
    label: str
    du: int
    track: str = "ameepe"                          # ameepe: regulated, oil | ameep: rent roll, gas
    measures: list = field(default_factory=list)   # [{"rate_id", "quantity", "cost_usd"}] (mf_* records)
    ameep_pathway: str | None = None
    ameepe_pathway: str | None = "non_comprehensive"
    sf_per_du: Decimal = Decimal("1000")           # SCENARIO
    oil_kbtu_per_sf: Decimal = Decimal("90")       # SCENARIO baseline (#2 oil)
    elec_kwh_per_sf: Decimal = Decimal("6")        # SCENARIO baseline
    boiler_eff: Decimal = Decimal("0.80")          # SCENARIO
    hp_cop: Decimal = Decimal("2.5")               # SCENARIO seasonal COP
    envelope_mmbtu_saved: Decimal = D0             # SCENARIO: heating fuel saved by envelope measures
    total_project_cost_usd: Decimal | None = None  # SCENARIO (or left free for Z3)
    timeline: str = "completed_2026"               # completed_2026 | live_2027 | install_start_missing
    as_of: str = "2026-12-09"

    @property
    def gfa(self) -> Decimal:
        return self.sf_per_du * self.du

    def inputs(self) -> dict:
        return {"building": f"Multifamily Housing, {self.du} DU x {self.sf_per_du} sf/DU = {self.gfa} sf, one building",
                "track": {"ameepe": "regulated affordable (proxy documented), #2 oil heat",
                          "ameep": "rent-roll affordable (50% of units at or below 80% AMI), gas heat"}[self.track],
                "baseline_energy": {"fuel_oil_2_kbtu_per_sf": _s(self.oil_kbtu_per_sf), "elec_kwh_per_sf": _s(self.elec_kwh_per_sf)},
                "electrification": {"boiler_efficiency": _s(self.boiler_eff), "heat_pump_seasonal_cop": _s(self.hp_cop),
                                    "envelope_mmbtu_saved": _s(self.envelope_mmbtu_saved)},
                "measures": self.measures, "ameep_pathway": self.ameep_pathway, "ameepe_pathway": self.ameepe_pathway,
                "after_state": ("oil to 0; electricity plus (oil kBtu - envelope savings) x boiler efficiency / COP / 3.412"
                                if self.track == "ameepe" else "gas minus envelope savings"),
                "ll97_coverage": "on the CBL (CP0) only when the floor area exceeds 25,000 sf",
                "timeline": self.timeline, "as_of": self.as_of}


MF_EVENTS = {
    # 80 days NTP -> install complete: inside the 3-month prescriptive EE clock (MF-CLK-001), the 24-month comprehensive
    # clock (MF-CLK-002), the 12-month electrification clock (MF-CLK-003), and before 2026-10-30 (MF-TIME-001)
    "completed_2026": {"mf_ntp_issued": "2026-06-01", "equipment_install_start": "2026-06-15",
                       "equipment_install_complete": "2026-08-20"},
    "live_2027": {"mf_ntp_issued": "2027-01-15", "equipment_install_start": "2027-02-01",
                  "equipment_install_complete": "2027-10-01"},
    "install_start_missing": {"mf_ntp_issued": "2026-06-01", "equipment_install_complete": "2026-08-20"},
}


def mf_states(sc: MFScenario, handoff: Path | str = V03) -> tuple[dict, dict]:
    """(before, after) for a multifamily scenario. Built on golden MF-P01's key set with its BBL, address and
    coordinates replaced; every value below is synthetic."""
    s = golden("MF-P01", handoff)
    s["as_of"] = sc.as_of
    pub = s["public"]
    pub.update(bbl=SYN_BBL["BX"], address=SYN_NOTE, borough="BX", zipcode=None)
    g = _s(sc.gfa)
    covered = sc.gfa > 25000
    pub["pluto"].update(bldgclass="D1", landuse="3", gsf_total=g, res_area=g, com_area="0", office_area="0",
                        retail_area="0", num_buildings=1, units_res=sc.du, assessed_total_usd="5000000",
                        exempt_total_usd="0", year_built=1960, latitude=None, longitude=None,
                        provenance={"doc_id": "synthetic"})
    pub["cbl"] = {"on_ll97_cbl": covered, "compliance_pathways": [0] if covered else [], "bins": [],
                  "dof_gsf": g, "dof_building_count": 1, "provenance": {"doc_id": "synthetic"}}
    oil = sc.oil_kbtu_per_sf * sc.gfa if sc.track == "ameepe" else D0
    gas = D0 if sc.track == "ameepe" else sc.oil_kbtu_per_sf * sc.gfa   # ameep track: the same intensity, burnt as gas
    elec = sc.elec_kwh_per_sf * sc.gfa
    pub["ll84"] = {"report_year": 2025, "calendar_year": 2024, "selection_status": "SINGLE",
                   "primary_property_type": "Multifamily Housing",
                   "property_uses": [{"espm_type": "Multifamily Housing", "gfa_sf": g}], "property_gfa_sf": g,
                   "elec_grid_kwh": _s(elec), "natural_gas_kbtu": _s(gas), "fuel_oil_2_kbtu": _s(oil),
                   "fuel_oil_4_kbtu": "0", "district_steam_kbtu": "0", "annual_max_demand_kw": None,
                   "provenance": {"doc_id": "synthetic"}}
    pub["zones"].update(coned_jamaica_network=False, mn_south_of_96th_centerline=False, mn_south_of_59th_centerline=False)
    mf = s["private"]["multifamily"]
    reg = sc.track == "ameepe"
    mf.update(min_units_per_building=None, affordable_proxy_documented=reg, hdfc_coop=False,
              rent_roll_share_units_le_80ami=None if reg else "0.50", heating_fuel="oil" if reg else "gas",
              applying_program="AMEEP", dwelling_units_in_project=sc.du, ameep_pathway=sc.ameep_pathway,
              ee_approach="prescriptive", steam_distribution=False,
              electrification_scope="both" if reg else None, be_approach="prescriptive",
              ameepe_pathway=sc.ameepe_pathway if reg else None, attic_insulation_present=True,
              attic_insulation_installed=False, attic_insulation_sqft=None, fossil_measures_included=False,
              common_area_only=False, received_redi_or_ira_funding=False,
              measures=[{"rate_id": m["rate_id"], "quantity": m.get("quantity"), "cost_usd": m.get("cost_usd")}
                        for m in sc.measures])
    s["private"]["events"] = dict(MF_EVENTS[sc.timeline])
    s["private"]["project"]["total_project_cost_usd"] = (None if sc.total_project_cost_usd is None
                                                         else cents_str(sc.total_project_cost_usd))
    after = copy.deepcopy(s)
    saved_kbtu = sc.envelope_mmbtu_saved * 1000
    if reg:
        heat = max(oil - saved_kbtu, D0)
        add_kwh = (heat * sc.boiler_eff / sc.hp_cop / KBTU_PER_KWH).quantize(Decimal("0.1"))
        after["public"]["ll84"].update(fuel_oil_2_kbtu="0", elec_grid_kwh=_s(elec + add_kwh))
    else:
        after["public"]["ll84"].update(natural_gas_kbtu=_s(max(gas - saved_kbtu, D0)))
    return s, after


# ---------------------------------------------------------------------------
# Z3 over the encoder's terms
# ---------------------------------------------------------------------------

def _dec(e) -> Decimal:
    e = z3.simplify(e)
    if z3.is_rational_value(e):
        return Decimal(e.numerator_as_long()) / Decimal(e.denominator_as_long())
    if z3.is_int_value(e):
        return Decimal(e.as_long())
    raise ValueError(f"not a constant: {str(e)[:200]}")


class Synth:
    """One Encoder over a handoff; problems pin a (before, after) pair and free a set of money leaves."""

    def __init__(self, handoff: Path | str = V03):
        self.handoff = Path(handoff)
        self.enc = Encoder(self.handoff)
        self.runs = self.enc.model()
        self.domain = self.enc.valid_state("domain")
        self.intake = self.enc.intake_valid()
        self.payout_rules = [r for r, rt in self.runs["FLOOR"].rules.items() if rt.has_payout]
        self.titles = {r: self.enc.solver.rules[r].get("title", "") for r in self.payout_rules}

    def problem(self, before: dict, after: dict, free=()) -> "Problem":
        return Problem(self, before, after, tuple(free))

    def predict(self, before: dict, after: dict) -> tuple[dict, dict]:
        """The encoder's figures for a concrete pair: {mode: {"total", rule_id...}} and {mode: {PEN}}."""
        return self.problem(before, after).predicted({})


class Problem:
    def __init__(self, sy: Synth, before: dict, after: dict, free: tuple):
        self.sy, self.before, self.after, self.free = sy, before, after, free
        enc = sy.enc
        missing = [p for p in free if p not in enc.leaves]
        if missing:
            raise KeyError(f"not an encoder leaf: {missing}")
        self.cents = {p: z3.Int(f"cents:{p}") for p in free}
        fixed = []
        for p, c in self.cents.items():
            _, v, k, _ = enc.leaves[p]
            fixed += [(k, z3.BoolVal(True)), (v, z3.ToReal(c) / 100)]
        fids = {a.get_id() for a, _ in fixed}

        def pairs(state):
            return [(c, val) for c, val in enc.concretize(state).items() if c.get_id() not in fids] + fixed

        self._p = {"b": pairs(before), "a": pairs(after)}
        self._memo = {}

    def S(self, e, side="b"):
        # the memo holds e itself: a Z3 AST id is reused once its expression is garbage-collected, so a key on the id
        # of a temporary (the If terms built in pay()) would hand a later, different term this term's value
        key = (e.get_id(), side)
        hit = self._memo.get(key)
        if hit is None or not hit[0].eq(e):
            hit = (e, z3.simplify(z3.substitute(e, self._p[side])))
            self._memo[key] = hit
        return hit[1]

    # -- terms --------------------------------------------------------------

    def rule(self, mode, rid):
        return self.sy.runs[MODE_KEY[mode]].rules[rid]

    def pay(self, mode, rid, side="b"):
        rt = self.rule(mode, rid)
        return self.S(z3.If(rt.t, rt.payout.v, z3.RealVal(0)), side)

    def total(self, mode, side="b"):
        return self.S(self.sy.runs[MODE_KEY[mode]].total, side)

    def decided(self, mode, rid, side):
        rt = self.rule(mode, rid)
        return self.S(z3.Or(rt.t, rt.f), side)

    def money(self, path):
        if path in self.cents:
            return z3.ToReal(self.cents[path]) / 100
        v = get_path(self.before, path)
        return z3.RealVal(0) if v is None else z3.RealVal(str(v))

    def outlay(self, reading):
        return self.money(TPC) + (self.money(STUDY) if reading == "full" else 0)

    def avoided(self, mode):
        return YEARS * (self.pay(mode, PEN, "b") - self.pay(mode, PEN, "a"))

    def lhs(self, mode):
        return self.total(mode) + self.avoided(mode)

    def holds(self, mode, reading="full"):
        return self.lhs(mode) >= self.outlay(reading)

    def mf_costs(self):
        ms = get_path(self.before, "private.multifamily.measures") or []
        return [self.money(f"private.multifamily.measures[{i}].cost_usd") for i in range(len(ms))]

    def base(self):
        """Valid states: domain tier and every intake check on both states, the LL97 penalty decided (TRUE or FALSE)
        on both, and the multifamily measure costs inside the project cost (not an intake check; asserted here)."""
        cs = [self.S(c, side) for side in ("b", "a") for c in (*self.sy.domain, self.sy.intake)]
        cs += [self.decided(m, PEN, side) for m, _ in MODES for side in ("b", "a")]
        cs += [c >= 0 for c in self.cents.values()]
        mfc = self.mf_costs()
        if mfc:
            cs.append(z3.Sum(mfc) <= self.money(TPC))
        bad = [c for c in cs if z3.is_false(z3.simplify(c))]
        if bad:
            raise ValueError(f"template is not a valid state: {bad[0]}")
        return [c for c in cs if not z3.is_true(z3.simplify(c))]

    # -- solving ------------------------------------------------------------

    def optimize(self, extra=(), objectives=(), timeout_ms=120000):
        o = z3.Optimize()
        o.set("timeout", timeout_ms)
        o.add(*self.base(), *extra)
        for sense, expr in objectives:
            (o.maximize if sense == "max" else o.minimize)(expr)
        r = o.check()
        return r, (o.model() if r == z3.sat else None)

    def check(self, extra=(), timeout_ms=120000):
        s = z3.Solver()
        s.set("timeout", timeout_ms)
        s.add(*self.base(), *extra)
        return s.check()

    def values(self, model) -> dict:
        return {p: Decimal(model.eval(c, model_completion=True).as_long()) / 100 for p, c in self.cents.items()}

    def concrete(self, vals: dict) -> tuple[dict, dict]:
        b, a = copy.deepcopy(self.before), copy.deepcopy(self.after)
        for p, v in vals.items():
            set_path(b, p, cents_str(v))
            set_path(a, p, cents_str(v))
        return b, a

    def predicted(self, vals: dict) -> tuple[dict, dict]:
        """Encoder figures at a concrete assignment of the free leaves (exact rationals -> Decimal)."""
        sub = [(self.cents[p], z3.IntVal(int((v * 100).to_integral_value()))) for p, v in vals.items()]
        ev = lambda e: _dec(z3.substitute(e, sub)) if sub else _dec(e)
        pb, pa = {}, {}
        for mode, _ in MODES:
            pb[mode] = {"total": ev(self.total(mode))}
            for r in self.sy.payout_rules:
                pb[mode][r] = ev(self.pay(mode, r, "b"))
            pa[mode] = {PEN: ev(self.pay(mode, PEN, "a"))}
        return pb, pa


# ---------------------------------------------------------------------------
# certification (solve.py, three modes, both states)
# ---------------------------------------------------------------------------

@dataclass
class PairCert:
    before: StateCert
    after: StateCert
    tpc: Decimal
    study: Decimal
    pen: dict          # mode -> {"before", "after", "status_before", "status_after"}
    emissions: dict    # {"before", "after"} tCO2e/yr, 2030-2034 coefficients (solve.py outputs)
    lhs: dict          # mode -> Decimal
    consistency: list

    @property
    def mismatches(self):
        return [f"before {m}" for m in self.before.mismatches] + [f"after {m}" for m in self.after.mismatches]

    @property
    def ok(self):
        return (self.before.ok and self.after.ok and not self.consistency
                and all(p["status_before"] != "PENDING" and p["status_after"] != "PENDING" for p in self.pen.values()))

    def outlay(self, reading):
        return self.tpc + (self.study if reading == "full" else D0)

    def holds(self, mode, reading="full"):
        return self.lhs[mode] >= self.outlay(reading)

    def modes_holding(self, reading="full"):
        return [m for m, _ in MODES if self.holds(m, reading)]

    def incentives_alone(self, mode, reading="full"):
        return self.before.totals[mode] >= self.outlay(reading)


def certify_pair(before: dict, after: dict, sy: Synth | None = None, handoff: Path | str = V03) -> PairCert:
    """solve.py (three modes) and intake.py on both states; the encoder's figures as the prediction."""
    pb, pa = sy.predict(before, after) if sy is not None else (None, None)
    cb = certify_state(before, pb, handoff)
    ca = certify_state(after, pa, handoff)
    pen, lhs = {}, {}
    for mode, _ in MODES:
        sb, sa = cb.status[mode].get(PEN), ca.status[mode].get(PEN)
        vb, va = cb.payouts[mode].get(PEN, D0), ca.payouts[mode].get(PEN, D0)
        pen[mode] = {"before": vb, "after": va, "status_before": sb, "status_after": sa}
        lhs[mode] = cb.totals[mode] + YEARS * (vb - va)
    sv = solver(handoff)
    emi = {k: sv.solve(st)["outputs"].get(f"{EMI}.emissions_tco2e") for k, st in (("before", before), ("after", after))}
    cons = []
    for mode, _ in MODES:  # the two states differ only in energy use: no incentive may read it
        if cb.totals[mode] != ca.totals[mode]:
            cons.append(f"{mode}: stack total differs between before ({cb.totals[mode]}) and after ({ca.totals[mode]})")
    for k in set(_flat(before)) | set(_flat(after)):
        if get_path(before, k) != get_path(after, k) and not k.startswith("public.ll84."):
            cons.append(f"states differ outside public.ll84: {k}")
    tpc = _d(get_path(before, TPC) or 0)
    ms = get_path(before, "private.multifamily.measures") or []
    mfc = sum((_d(m["cost_usd"]) for m in ms if m.get("cost_usd") is not None), D0)
    if mfc > tpc:
        cons.append(f"multifamily measure costs {mfc} exceed total project cost {tpc}")
    study = _d(get_path(before, STUDY) or 0)
    return PairCert(cb, ca, tpc, study, pen, emi, lhs, cons)


def _flat(d, pre=""):
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _flat(v, f"{pre}{k}." if not isinstance(v, (dict, list)) or v == {} else f"{pre}{k}.")
    elif isinstance(d, list):
        yield pre.rstrip(".")
    else:
        yield pre.rstrip(".")


def explain(pc: PairCert, state: dict, mode: str = "floor", handoff: Path | str = V03) -> list:
    """Which rule pays what in `mode`, and the term that sets each amount (solve.py trace: formula or a named cap)."""
    sv = solver(handoff)
    out = []
    for rid in INCENTIVE_RULES:
        amt = pc.before.payouts[mode].get(rid)
        if amt is None or amt == 0 or rid in ("CE-PAYE-001", "CE-PAYG-001"):
            continue
        tr = sv.trace(state, rid, MODE_KEY[mode])
        binding = "formula"
        for cap in tr["caps"]:
            if isinstance(cap["value"], Decimal) and cap["value"] == amt:
                binding = f"cap: {cap['basis']}"
                break
        out.append({"rule": rid, "title": tr["title"], "payout": _s(amt), "set_by": binding})
    p = pc.pen[mode]
    out.append({"rule": PEN, "title": "avoided 2030-2034 excess-emissions penalty, 3 years (statutory maximum)",
                "payout": _s(YEARS * (p["before"] - p["after"])),
                "set_by": f"3 x ({_s(p['before'])} before - {_s(p['after'])} after)"})
    return out


def certificate(pc: PairCert) -> dict:
    """Everything in here is a solve.py / intake.py figure for the two concrete states."""
    keep = set(INCENTIVE_RULES) | {"STK-TOT-001", "CE-TIME-001", "CE-NWS-004", "MF-TIME-001", "MF-CLK-001", "MF-CLK-002",
                                   "MF-CLK-003", PEN}
    ineq = {}
    for mode, _ in MODES:
        ineq[mode] = {"lhs": _s(pc.lhs[mode])}
        for rd in READINGS:
            ineq[mode][rd] = {"outlay": _s(pc.outlay(rd)), "margin": _s(pc.lhs[mode] - pc.outlay(rd)),
                              "holds": pc.holds(mode, rd)}
    e = pc.emissions
    return {
        "totals": {m: _s(v) for m, v in pc.before.totals.items()},
        "payouts": {m: {r: _s(v) for r, v in p.items() if r in keep} for m, p in pc.before.payouts.items()},
        "status": {m: {r: s for r, s in st.items() if r in keep} for m, st in pc.before.status.items()},
        "ll97_penalty_2030_2034": {m: {"before": _s(p["before"]), "after": _s(p["after"]),
                                       "status_before": p["status_before"], "status_after": p["status_after"],
                                       "avoided_per_year": _s(p["before"] - p["after"]),
                                       "avoided_3yr": _s(YEARS * (p["before"] - p["after"]))} for m, p in pc.pen.items()},
        "emissions_2030_2034_tco2e_per_year": {"before": None if e["before"] is None else _s(e["before"]),
                                               "after": None if e["after"] is None else _s(e["after"]),
                                               "avoided": None if None in e.values() else _s(e["before"] - e["after"])},
        "after_state_totals": {m: _s(v) for m, v in pc.after.totals.items()},
        "inequality": ineq,
        "holds_in_modes": {rd: pc.modes_holding(rd) for rd in READINGS},
        "incentives_alone_cover_full_outlay": {m: pc.incentives_alone(m) for m, _ in MODES},
        "intake": {"state": pc.before.intake, "state_after": pc.after.intake},
        "mismatches": pc.mismatches,
        "consistency": pc.consistency,
        "certified": pc.ok,
    }


# ---------------------------------------------------------------------------
# search: frontier (largest outlay that still holds) and witnesses
# ---------------------------------------------------------------------------

@dataclass
class Frontier:
    tpc: Decimal                     # largest whole-cent total project cost that holds in `mode` (Z3 optimum)
    tight: bool                      # Z3: no cost allocation holds one cent higher
    lo: PairCert
    hi: PairCert
    lo_states: tuple
    hi_states: tuple
    mode: str
    reading: str

    @property
    def certified(self):
        return (self.lo.ok and self.hi.ok and self.tight and self.lo.holds(self.mode, self.reading)
                and not self.hi.holds(self.mode, self.reading))


def cost_leaves(state: dict) -> list:
    out = []
    for i, _ in enumerate(get_path(state, "private.project.measures") or []):
        out.append(f"private.project.measures[{i}].cost_usd")
    for i, m in enumerate(get_path(state, "private.multifamily.measures") or []):
        if "quantity" in m and m.get("quantity") is not None:  # only measures a payout reads the cost of
            out.append(f"private.multifamily.measures[{i}].cost_usd")
    return out


def max_tpc(sy: Synth, before, after, mode="floor", reading="full", extra_free=(), hi_bound=Decimal("100000000")):
    """Z3: the largest whole-cent total project cost for which some cost allocation holds in `mode`; second objective
    puts as much of it as possible into measure costs (so the project is mostly measures, not soft cost)."""
    free = [TPC, *cost_leaves(before), *extra_free]
    P = sy.problem(before, after, free)
    costs = [P.cents[p] for p in free if p != TPC and p in P.cents and p.endswith("cost_usd") and p != STUDY]
    r, m = P.optimize([P.holds(mode, reading), P.cents[TPC] <= int(hi_bound * 100)],
                      [("max", P.cents[TPC])] + ([("max", z3.Sum(costs))] if costs else []))
    if r != z3.sat:
        return None, P, None
    vals = P.values(m)
    if vals[TPC] * 100 >= hi_bound * 100:
        raise ValueError("outlay hit the search bound: unbounded in this scenario")
    return vals, P, m


def frontier(sy: Synth, before, after, mode="floor", reading="full", handoff: Path | str = V03) -> Frontier | None:
    vals, P, _ = max_tpc(sy, before, after, mode, reading)
    if vals is None:
        return None
    up = P.check([P.holds(mode, reading), P.cents[TPC] == int(vals[TPC] * 100) + 1])
    lo_b, lo_a = P.concrete(vals)
    hv = dict(vals)
    hv[TPC] = vals[TPC] + Decimal("0.01")
    hi_b, hi_a = P.concrete(hv)
    return Frontier(vals[TPC], up == z3.unsat, certify_pair(lo_b, lo_a, sy, handoff),
                    certify_pair(hi_b, hi_a, sy, handoff), (lo_b, lo_a), (hi_b, hi_a), mode, reading)


def witness(sy: Synth, before, after, mode="floor", fail_modes=(), reading="full", fraction=Decimal("0.9"),
            round_to=Decimal("1000"), tpc: Decimal | None = None, handoff: Path | str = V03):
    """A witness: total project cost = `tpc`, or `fraction` of the Z3 maximum rounded down to `round_to` (a search
    parameter, not a program figure); Z3 then picks the measure-cost allocation with the largest margin in `mode`
    (required to fail in each of `fail_modes`), and the pair is certified."""
    top, _, _ = max_tpc(sy, before, after, mode, reading)
    if top is None:
        return None
    if tpc is None:
        tpc = (top[TPC] * fraction / round_to).to_integral_value(rounding=ROUND_FLOOR) * round_to
    free = [TPC, *cost_leaves(before)]
    P = sy.problem(before, after, free)
    costs = [P.cents[p] for p in free if p != TPC]
    extra = [P.cents[TPC] == int(tpc * 100), P.holds(mode, reading)] + [z3.Not(P.holds(f, reading)) for f in fail_modes]
    r, m = P.optimize(extra, [("max", P.lhs(mode) - P.outlay(reading))] + ([("max", z3.Sum(costs))] if costs else []))
    if r != z3.sat:
        return None
    vals = P.values(m)
    b, a = P.concrete(vals)
    return {"tpc_max": top[TPC], "tpc": tpc, "states": (b, a), "cert": certify_pair(b, a, sy, handoff), "free": free}


def record(wid, family, note, scenario_inputs, w, why_mode="floor", handoff: Path | str = V03) -> dict:
    pc, (b, a) = w["cert"], w["states"]
    return {"synthetic": True, "id": wid, "family": family, "note": note,
            "scenario_inputs": {"label": "SCENARIO INPUTS, not program figures", **scenario_inputs},
            "search": {"method": "Z3 Optimize over stackcheck.z3enc terms (handoff/v0.3), money leaves as whole cents",
                       "free_leaves": w["free"], "largest_outlay_holding_in_target_mode": _s(w["tpc_max"]),
                       "target_mode": why_mode, "witness_total_project_cost_usd": _s(w["tpc"])},
            "state": b, "state_after": a, "certificate": certificate(pc),
            "why": {m: explain(pc, b, m, handoff) for m in pc.modes_holding("full")} or {why_mode: explain(pc, b, why_mode, handoff)}}


def frontier_record(fid, family, note, scenario_inputs, fr: Frontier, per: dict) -> dict:
    return {"synthetic": True, "id": fid, "family": family, "note": note,
            "scenario_inputs": {"label": "SCENARIO INPUTS, not program figures", **scenario_inputs},
            "mode": fr.mode, "reading": fr.reading, "largest_total_project_cost_usd": _s(fr.tpc),
            "z3_no_allocation_holds_one_cent_higher": fr.tight, "per": per, "certified_boundary": fr.certified,
            "holds_side": {"state": fr.lo_states[0], "state_after": fr.lo_states[1], "certificate": certificate(fr.lo)},
            "fails_side": {"state": fr.hi_states[0], "state_after": fr.hi_states[1], "certificate": certificate(fr.hi)}}
