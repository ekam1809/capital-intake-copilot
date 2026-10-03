from __future__ import annotations

import csv
import json
from datetime import date

import pandas as pd
import pytest

from app.config import CONFIG_DIR, DATA_DIR
from app.data import synthetic
from app.data.cer_loader import convert_csv, load_mapping, row_to_markdown
from app.data.seed import SimClock, seed_portfolio
from app.data.world import facility_by_station
from app.reporting.portfolio import compute_metrics, export_csv, render_text
from app.retrieval.base import load_corpus
from app.telemetry.anomaly import DetectorConfig, detect, detection_metrics, score_unit
from app.telemetry.trigger import alert_to_request


# ------------------------------------------------------------------ synthetic data
def test_generator_is_deterministic_and_matches_committed_data(tmp_path):
    counts = synthetic.write_all(tmp_path)
    assert counts["documents"] == len(list((DATA_DIR / "corpus").glob("*.md")))
    for path in (tmp_path / "corpus").glob("*.md"):
        assert path.read_text() == (DATA_DIR / "corpus" / path.name).read_text(), path.name
    assert (tmp_path / "synthetic" / "telemetry.csv").read_text() == (
        DATA_DIR / "synthetic" / "telemetry.csv"
    ).read_text()
    projects = json.loads((tmp_path / "synthetic" / "projects.json").read_text())
    assert len(projects) == 20 and {p["_outcome"] for p in projects} >= {"approved", "incomplete"}


def test_world_lookup_and_main(tmp_path, capsys):
    assert facility_by_station(7).name == "Drumheller Compressor Station"
    with pytest.raises(KeyError):
        facility_by_station(99)
    synthetic.main(["--out", str(tmp_path)])
    assert '"documents"' in capsys.readouterr().out


# ------------------------------------------------------------------ CER loader
CER_HEADER = [
    "Incident Number",
    "Incident Types",
    "Reported Date",
    "Company",
    "Pipeline Name",
    "Nearest Populated Centre",
    "What Happened",
    "Why It Happened",
    "Substance",
    "Province",
]


def test_cer_loader(tmp_path):
    src = tmp_path / "incidents.csv"
    with src.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CER_HEADER)
        w.writerow(
            [
                "INC2099-001",
                "Fire",
                "2099-01-02",
                "Example Pipelines Ltd.",
                "Example Mainline",
                "Hanna",
                "A small fire at a valve site",
                "Equipment failure",
                "Natural Gas",
                "Alberta",
            ]
        )
        w.writerow(["", "Release", "", "", "", "", "missing id row", "", "", ""])
        w.writerow(["INC2099-002", "Release", "", "", "", "", "", "", "", ""])  # no body → skipped
    out = tmp_path / "cer"
    report = convert_csv(src, CONFIG_DIR / "cer_mapping.yaml", "incidents", out)
    assert (report.rows, report.written, report.skipped) == (3, 1, 2)
    assert report.missing_columns == []
    docs = load_corpus(out)
    assert docs[0].doc_id == "CER-INC-INC2099-001"
    assert "What happened" in docs[0].text and docs[0].metadata["operator"] == "Example Pipelines Ltd."
    assert docs[0].metadata["synthetic"] is False


def test_cer_loader_errors(tmp_path):
    with pytest.raises(KeyError):
        load_mapping(CONFIG_DIR / "cer_mapping.yaml", "nope")
    bad = tmp_path / "bad.csv"
    bad.write_text("Other Column\nx\n")
    with pytest.raises(ValueError, match="id column"):
        convert_csv(bad, CONFIG_DIR / "cer_mapping.yaml", "incidents", tmp_path / "o")
    mapping = load_mapping(CONFIG_DIR / "cer_mapping.yaml", "conditions")
    doc = row_to_markdown(
        {"Condition Number": "12", "Condition": "File a plan", "Instrument Number": "XG-1"}, mapping
    )
    assert doc and doc[0] == "CER-CND-12" and '"CER condition 12 (XG-1)"' in doc[1]


def test_cer_loader_limit(tmp_path):
    src = tmp_path / "c.csv"
    with src.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Condition Number", "Condition"])
        for i in range(5):
            w.writerow([str(i), f"Condition text {i}"])
    rep = convert_csv(src, CONFIG_DIR / "cer_mapping.yaml", "conditions", tmp_path / "o", limit=2)
    assert rep.written == 2 and "Condition Status" in rep.missing_columns


# ------------------------------------------------------------------ telemetry
def test_anomaly_detection_finds_injected_faults():
    df = pd.read_csv(DATA_DIR / "synthetic" / "telemetry.csv")
    scored, alerts = detect(df)
    found = {(a.station, a.unit, a.primary_channel) for a in alerts}
    assert found == {(7, 2, "vibration_mm_s"), (12, 1, "temperature_c")}
    m = detection_metrics(scored)
    assert m["recall"] > 0.7 and m["true_positives"] > 0
    assert "Station 7 Unit 2" in alerts[0].summary
    assert detection_metrics(scored.drop(columns=["label_anomaly"])) == {}


def test_detector_quiet_on_normal_series():
    rows = synthetic.generate_telemetry(days=10)
    df = pd.DataFrame(rows)
    normal = df[(df.station == 3)]
    scored = score_unit(normal, DetectorConfig())
    assert "anomaly" in scored
    _, alerts = detect(normal)
    assert alerts == []


def test_alert_to_request_passes_readiness(rules):
    from app.telemetry.anomaly import Alert

    alert = Alert(12, 1, "a", "b", 4, "temperature_c", 65.2, 4.3, 52.3)
    payload = alert_to_request(alert, today=date(2026, 11, 9))
    req = payload.to_request("u.engineer", source="telemetry")
    assert req.estimate and req.estimate.amount_cad == 420_000
    assert rules.evaluate(req).passed
    assert "temperature" in req.title


# ------------------------------------------------------------------ portfolio
def test_seed_and_portfolio_metrics(svc, tmp_path):
    outcomes = seed_portfolio(svc, DATA_DIR / "synthetic" / "projects.json")
    assert sum(outcomes.values()) == 20
    assert outcomes.get("approved", 0) >= 8
    requests = svc.list_requests()
    metrics = compute_metrics(requests, svc.tk.doa)
    assert metrics.total_requests == 20
    assert metrics.cycle_time_hours["median"] and metrics.cycle_time_hours["median"] > 24
    assert 0 < metrics.exception_rate < 1
    assert sum(v["count"] for v in metrics.approvals_by_doa_level.values()) == outcomes["approved"]
    assert sum(metrics.spend_by_risk_band.values()) > 0
    text = render_text(metrics)
    assert "Pipeline by stage" in text
    paths = export_csv(requests, metrics, tmp_path, svc.tk.doa)
    names = {p.name for p in paths}
    assert {"fact_requests.csv", "fact_transitions.csv", "fact_decisions.csv", "metric_summary.csv"} <= names
    with (tmp_path / "fact_requests.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 20 and rows[0]["required_doa_level"]
    assert svc.verify_audit().ok


def test_empty_portfolio(svc, tmp_path):
    metrics = compute_metrics([], svc.tk.doa)
    assert metrics.exception_rate == 0.0 and metrics.cycle_time_hours["median"] is None
    export_csv([], metrics, tmp_path, svc.tk.doa)
    assert (tmp_path / "fact_requests.csv").exists()
    assert metrics.as_dict()["total_requests"] == 0


def test_sim_clock():
    from datetime import UTC, datetime

    c = SimClock(datetime(2026, 1, 1, tzinfo=UTC))
    c.advance(hours=5)
    assert c().hour == 5
