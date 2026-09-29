"""Turn telemetry alerts into maintenance/outage project requests."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from app.data.world import facility_by_station
from app.domain.models import AttachedDocument, CostEstimate, DocumentType, ProjectType, RequestCreate
from app.telemetry.anomaly import Alert

# Indicative (Class 4) budgets for an investigation + corrective maintenance outage.
OUTAGE_BUDGET_CAD = {
    "vibration_mm_s": 850_000.0,
    "temperature_c": 420_000.0,
    "discharge_pressure_kpa": 300_000.0,
}
RESPONSIBLE_ENGINEER = "u.engineer"


def load_telemetry(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def alert_to_request(alert: Alert, today: date | None = None) -> RequestCreate:
    """Build a pre-populated maintenance/outage request from an alert."""
    fac = facility_by_station(alert.station)
    today = today or date.today()
    channel = (
        alert.primary_channel.replace("_mm_s", "").replace("_c", "").replace("_kpa", "").replace("_", " ")
    )
    title = f"Maintenance outage: Station {alert.station} Unit {alert.unit} {channel} anomaly"
    description = (
        f"Telemetry anomaly detection flagged a sustained {channel} anomaly on Unit {alert.unit} at Station "
        f"{alert.station} ({fac.name}) for {alert.hours} consecutive hours, peaking at {alert.peak_value:.2f} "
        f"against a baseline of {alert.baseline_mean:.2f}. This condition indicates possible mechanical "
        f"failure. Scope: schedule a planned outage window within two weeks to inspect the unit, repair or "
        f"replace damaged components, and restore reliable operation; reduce the risk of an unplanned trip."
    )
    return RequestCreate(
        title=title,
        description=description,
        project_type=ProjectType.MAINTENANCE_OUTAGE,
        facility=f"Station {alert.station}",
        location=f"{fac.location}, {fac.province}",
        operator=fac.operator,
        business_unit="Gas Transmission Operations",
        estimate=CostEstimate(
            amount_cad=OUTAGE_BUDGET_CAD.get(alert.primary_channel, 400_000.0),
            estimate_class=4,
            contingency_pct=20.0,
            basis="Indicative outage budget from maintenance planning standard rates",
        ),
        target_in_service=today + timedelta(days=30),
        attributes={
            "outage_required": True,
            "asset_age_years": today.year - fac.commissioned,
            "maop_kpa": fac.maop_kpa,
            "high_consequence_area": fac.hca,
            "recent_incident": True,
            "telemetry_alert": alert.summary,
        },
        documents=[
            AttachedDocument(
                doc_type=DocumentType.TELEMETRY_REPORT,
                title=f"Anomaly report {alert.start}",
                summary=alert.summary,
            ),
            AttachedDocument(doc_type=DocumentType.SCOPE_OF_WORK, title="Standard outage inspection scope"),
            AttachedDocument(doc_type=DocumentType.COST_ESTIMATE, title="Standard outage rate sheet"),
            AttachedDocument(doc_type=DocumentType.SCHEDULE, title="Proposed outage window"),
        ],
    )
