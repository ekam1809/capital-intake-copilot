"""The headline demo request: replace compressor Unit 2 at Station 7."""

from __future__ import annotations

from datetime import date

from app.domain.models import AttachedDocument, CostEstimate, DocumentType, ProjectType, RequestCreate

DESCRIPTION = (
    "Replace compressor Unit 2 at Station 7 (Drumheller Compressor Station) with a new 15 MW high-efficiency "
    "gas turbine compressor package on a new foundation. The need is driven by recurring high vibration, "
    "foundation settlement and an aging 1988 unit that tripped in 2023, plus a night-time noise exceedance at "
    "the nearest residence. Work includes demolition of the existing unit, new foundation and skid, install of "
    "the new package and station piping tie-ins at the mainline, during a planned 28 day outage window in Q3 "
    "2027. The project will restore reliable compression, reduce noise below the permissible level and "
    "improve fuel efficiency."
)


def station7_request(complete: bool = True) -> RequestCreate:
    """Complete version passes readiness; incomplete version is missing documents and detail."""
    docs = [AttachedDocument(doc_type=DocumentType.SCOPE_OF_WORK, title="Unit 2 replacement scope of work")]
    if complete:
        docs += [
            AttachedDocument(doc_type=DocumentType.COST_ESTIMATE, title="Class 3 basis of estimate"),
            AttachedDocument(doc_type=DocumentType.RISK_ASSESSMENT, title="Project risk register"),
            AttachedDocument(
                doc_type=DocumentType.REGULATORY_ASSESSMENT, title="Regulatory filing screening"
            ),
            AttachedDocument(doc_type=DocumentType.ENVIRONMENTAL_SCREENING, title="ENV-STN07-2024 screening"),
            AttachedDocument(doc_type=DocumentType.SCHEDULE, title="Level 2 schedule with outage window"),
        ]
    return RequestCreate(
        title="Replace compressor Unit 2 at Station 7",
        description=DESCRIPTION if complete else "Replace compressor unit at Station 7. It is old.",
        project_type=ProjectType.COMPRESSOR_REPLACEMENT,
        facility="Station 7",
        location="Drumheller, Alberta",
        operator="Prairie Gas Transmission Ltd.",
        business_unit="Gas Transmission Operations",
        estimate=CostEstimate(
            amount_cad=24_500_000 if complete else 24_000_000,
            estimate_class=3 if complete else 4,
            contingency_pct=12.0,
            basis="Vendor budget quote plus 2022-2023 unit replacement actuals",
        ),
        target_in_service=date(2027, 9, 30),
        attributes={
            "high_consequence_area": True,
            "maop_kpa": 9930,
            "hot_work": True,
            "asset_age_years": 38,
            "recent_incident": True,
            "outage_required": True,
            "long_lead_items": True,
            "regulatory_filing_required": True,
            "indigenous_engagement_required": True,
            "size_factor": 1.5,
        },
        documents=docs,
    )
