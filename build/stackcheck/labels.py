"""Plain-English labels for BuildingState paths, for the contractor dossier and the ingest review table.

Display only: the audit dossier and every JSON output keep the raw dotted paths. A path with no entry here falls back
to its schema/event description, then to a humanised form of the path, so a new leaf never renders blank.
"""
from __future__ import annotations

import re

EVENTS = {  # private.events.<name> -> (step label, short ask)
    "flextech_application_complete": ("FlexTech application complete", "Date NYSERDA received the complete FlexTech application (form, scope, schedule, budget)"),
    "flextech_po_issued": ("FlexTech purchase order issued", "Date NYSERDA issued the FlexTech purchase order"),
    "flextech_study_work_start": ("FlexTech study work starts", "Date the study consultant starts work"),
    "flextech_study_complete": ("FlexTech study report approved", "Date the final study report was approved"),
    "coned_application_submitted": ("ConEd C&I application submitted", "Date the complete ConEd C&I application was submitted"),
    "coned_piol_issued": ("ConEd offer letter (PIOL) issued", "Date ConEd issued the Preliminary Incentive Offer Letter"),
    "coned_piol_signed": ("ConEd offer letter (PIOL) signed and returned", "Date the signed offer letter went back to ConEd (30 days from issue)"),
    "coned_pre_inspection_complete": ("ConEd pre-inspection complete", "Date ConEd inspected existing conditions"),
    "coned_ntp_issued": ("ConEd Notice to Proceed", "Date ConEd issued the Notice to Proceed"),
    "coned_nws_agreement_signed": ("NWS bonus agreement signed", "Date the Jamaica NWS bonus agreement was signed"),
    "mf_ntp_issued": ("ConEd multifamily Notice to Proceed", "Date ConEd issued the multifamily Notice to Proceed (installation clock starts)"),
    "coned_nws_pre_mv_complete": ("NWS pre-install measurement done", "Date NWS pre-installation measurement was completed or waived"),
    "equipment_install_start": ("Equipment installation starts", "Date installation of incentivised equipment begins"),
    "equipment_install_complete": ("Equipment installation complete", "Date every incentivised measure is installed and running"),
    "coned_completion_submitted": ("ConEd completion paperwork submitted", "Date completion paperwork goes to ConEd (post-inspection)"),
    "icap_preliminary_filed": ("ICAP preliminary application filed (DOF)", "Date the ICAP preliminary application was filed with DOF"),
    "dob_first_permit_issued": ("First DOB permit issued", "Date the first DOB permit for this work was issued"),
    "construction_start": ("Construction starts", "Date construction begins (work with no DOB permit)"),
    "icap_no_permit_letter_filed": ("ICAP no-permit letter filed", "Date the engineer's no-permit letter was filed with DOF"),
    "icap_final_filed": ("ICAP final application filed", "Date the ICAP final application was filed"),
    "icap_min_expenditure_met": ("ICAP minimum spend reached", "Date the ICAP minimum expenditure was reached"),
    "ll97_report_filed": ("LL97 emissions report filed", "Date the annual LL97 report was filed"),
    "ll97_report_due": ("LL97 emissions report due", "LL97 report due date"),
}

FIELDS = {
    "as_of": "Evaluation date",
    "private.coned_account.account_class": "ConEd account class (commercial, industrial, ...)",
    "private.coned_account.directly_metered": "Is the space directly metered by ConEd?",
    "private.coned_account.rolling12_avg_peak_kw": "Average monthly peak demand, last 12 bills (kW)",
    "private.coned_account.gas_service_class": "ConEd gas service classification (from the gas bill)",
    "private.coned_account.sbc_paid": "Does the account pay the System Benefits Charge?",
    "private.project.total_project_cost_usd": "Total project cost (all measures, installed)",
    "private.project.requires_dob_permit": "Does the work need a DOB permit?",
    "private.project.planned_capex_usd": "Planned capital spend (ICAP)",
    "private.project.measures": "Measures in the bid",
    "private.building.is_multifamily_per_coned": "Does ConEd treat the building as multifamily?",
    "private.building.commercial_share_of_mixed_use": "Commercial share of a mixed-use building",
    "private.building.in_operation_more_than_1yr": "Has the building operated for more than a year?",
    "private.building.customer_controls_hvac": "Does the applicant control the HVAC equipment?",
    "private.building.existing_equipment_fully_operational": "Is the equipment being replaced fully operational?",
    "private.building.gut_renovation": "Is this a gut renovation?",
    "private.building.new_construction": "Is this new construction?",
    "private.building.rentable_sf_total": "Rentable square feet, total",
    "private.building.rentable_sf_residential": "Rentable square feet, residential",
    "private.building.taxable_assessed_value_usd": "Taxable assessed value",
    "private.building.sector_for_flextech": "FlexTech sector (commercial, industrial, multifamily, hospital, ...)",
    "private.building.annual_energy_expenditure_usd": "Annual energy spend (all fuels)",
    "private.study.study_cost_usd": "FlexTech study cost (consultant proposal)",
    "private.study.service_type": "FlexTech study type",
    "private.study.first_time_flextech_participant": "First time in FlexTech?",
    "private.study.entity_flextech_2yr_total_usd": "FlexTech funding the owner received in the last two years",
    "private.prior_incentives.applied_or_received_same_project": "Other incentives applied for on this same project",
    "public.zones.coned_jamaica_network": "Is the building in ConEd's Jamaica network area (NWS bonus)?",
    "public.zones.nys_disadvantaged_community": "Is the lot in a NYS Disadvantaged Community?",
    "public.zones.mn_south_of_59th_centerline": "Manhattan, south of the 59th St centerline?",
    "public.zones.mn_south_of_96th_centerline": "Manhattan, south of the 96th St centerline?",
    "public.zones.icap_special_commercial_abatement_area": "In the ICAP special commercial abatement area?",
    # multifamily (v0.3)
    "private.multifamily.min_units_per_building": "Dwelling units in the smallest participating building",
    "private.multifamily.affordable_proxy_documented": "Is the building regulated affordable (agreement, tax credit, Section 8 or similar)?",
    "private.multifamily.hdfc_coop": "Is the building an HDFC co-op?",
    "private.multifamily.rent_roll_share_units_le_80ami": "Share of units renting at or below 80% of area median income (from the rent roll)",
    "private.multifamily.heating_fuel": "Main space-heating fuel today (gas, oil, steam, electric)",
    "private.multifamily.applying_program": "Which multifamily program the job is filed under (MFEEP or AMEEP)",
    "private.multifamily.dwelling_units_in_project": "Number of apartments in the project",
    "private.multifamily.measures": "The multifamily measures in the scope",
    "private.multifamily.ameep_pathway": "AMEEP route: individual measures, or the comprehensive points route?",
    "private.multifamily.ee_approach": "Efficiency job type: prescriptive or custom?",
    "private.multifamily.steam_distribution": "Does the building have steam heat distribution?",
    "private.multifamily.electrification_scope": "What gets electrified: space heat, hot water, or both?",
    "private.multifamily.be_approach": "Electrification job type: prescriptive or custom?",
    "private.multifamily.ameepe_pathway": "AMEEP-E route: electrification only, or electrification plus 50 efficiency points?",
    "private.multifamily.attic_insulation_present": "Does the attic or roof already have insulation?",
    "private.multifamily.attic_insulation_installed": "Is attic insulation part of this job?",
    "private.multifamily.attic_insulation_sqft": "Attic insulation area (sq ft)",
    "private.multifamily.fossil_measures_included": "Does the scope include any gas or oil equipment?",
    "private.multifamily.common_area_only": "Does the job serve common areas only (no apartments)?",
    "private.multifamily.received_redi_or_ira_funding": "Has the project received REDI or IRA funding?",
}

MF_MEASURE = {"rate_id": "measure type", "quantity": "quantity (in the rate's unit)", "cost_usd": "installed cost"}
_MF_ITEM = re.compile(r"^private\.multifamily\.measures\[(\d+)\]\.(\w+)$")

MEASURE = {
    "rate_id": "measure type",
    "cost_usd": "installed cost",
    "quantity": "annual savings quantity (in the rate's unit)",
    "peak_kw_saved": "summer peak kW saved",
    "replaces": "what it replaces (operational / failed / nothing)",
    "scope_share": "share of the measure serving commercial space",
    "measure_id": "measure id",
}

_ITEM = re.compile(r"^private\.project\.measures\[(\d+)\]\.(\w+)$")


def step(event: str) -> str:
    return EVENTS.get(event, (event.replace("_", " ").capitalize(), ""))[0]


def label(path: str, describe=None) -> str:
    """Human label for a dotted path; `describe` (Catalogue.describe) is the fallback for unmapped leaves."""
    if path.startswith("private.events."):
        ev = path.split(".", 2)[2]
        if ev in EVENTS:
            return EVENTS[ev][1]
    if path in FIELDS:
        return FIELDS[path]
    m = _MF_ITEM.match(path)
    if m:
        return f"Multifamily measure {int(m.group(1)) + 1}: {MF_MEASURE.get(m.group(2), m.group(2).replace('_', ' '))}"
    m = _ITEM.match(path)
    if m:
        return f"Measure {int(m.group(1)) + 1}: {MEASURE.get(m.group(2), m.group(2).replace('_', ' '))}"
    d = describe(path) if describe else ""
    if d:
        return d[:1].upper() + d[1:]
    leaf = re.sub(r"\[(\d+)\]", lambda g: f" {int(g.group(1)) + 1}", path.split(".", 1)[-1])
    return leaf.replace(".", ": ").replace("_", " ").capitalize()
