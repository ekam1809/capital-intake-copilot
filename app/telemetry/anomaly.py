"""Compressor telemetry anomaly detection.

Two detectors per unit:

* **Rolling robust z-score** per channel: ``(x - median) / (1.4826 * MAD)`` over a
  trailing window that is *lagged* (default 24 h) so a slow degradation ramp does not
  become its own baseline.
* **IsolationForest** on the standardized multivariate reading (vibration, temperature,
  pressure), fitted on the early "known-good" part of the series.

A reading is anomalous when any channel has ``|z| >= z_threshold``, or when
IsolationForest flags it and some channel has ``|z| >= z_support``. An *alert* is raised
when ``min_consecutive`` anomalous hours occur in a row.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

CHANNELS = ("vibration_mm_s", "temperature_c", "discharge_pressure_kpa")


@dataclass(frozen=True)
class DetectorConfig:
    window: int = 72
    lag: int = 24
    z_threshold: float = 3.5
    z_support: float = 2.0
    contamination: float = 0.02
    train_fraction: float = 0.6
    min_consecutive: int = 3
    random_state: int = 7


@dataclass
class Alert:
    station: int
    unit: int
    start: str
    end: str
    hours: int
    primary_channel: str
    peak_value: float
    peak_z: float
    baseline_mean: float
    readings: list[dict[str, float]] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return (
            f"Station {self.station} Unit {self.unit}: {self.primary_channel} anomaly for {self.hours} h "
            f"({self.start} to {self.end}); peak {self.peak_value:.2f} vs baseline {self.baseline_mean:.2f} "
            f"(z={self.peak_z:.1f})"
        )


def score_unit(df: pd.DataFrame, cfg: DetectorConfig = DetectorConfig()) -> pd.DataFrame:
    """Return ``df`` with z-score columns, IsolationForest flag and a combined ``anomaly`` flag."""
    out = df.sort_values("timestamp").reset_index(drop=True).copy()
    for ch in CHANNELS:
        baseline = out[ch].shift(cfg.lag).rolling(cfg.window, min_periods=max(12, cfg.window // 3))
        median = baseline.median()
        mad = baseline.apply(lambda w: np.median(np.abs(w - np.median(w))), raw=True)
        scale = (1.4826 * mad).replace(0, np.nan)
        out[f"z_{ch}"] = ((out[ch] - median) / scale).fillna(0.0)
    n_train = max(int(len(out) * cfg.train_fraction), 24)
    raw = out[list(CHANNELS)].to_numpy()
    mu, sd = raw[:n_train].mean(axis=0), raw[:n_train].std(axis=0) + 1e-9
    features = (raw - mu) / sd
    forest = IsolationForest(contamination=cfg.contamination, random_state=cfg.random_state, n_estimators=200)
    forest.fit(features[:n_train])
    out["iforest_anomaly"] = forest.predict(features) == -1
    zmax = out[[f"z_{c}" for c in CHANNELS]].abs().max(axis=1)
    out["z_max"] = zmax
    out["anomaly"] = (zmax >= cfg.z_threshold) | (out["iforest_anomaly"] & (zmax >= cfg.z_support))
    return out


def _alerts_for_unit(scored: pd.DataFrame, station: int, unit: int, cfg: DetectorConfig) -> list[Alert]:
    alerts: list[Alert] = []
    flags = scored["anomaly"].to_numpy()
    i = 0
    while i < len(flags):
        if not flags[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(flags) and flags[j + 1]:
            j += 1
        if j - i + 1 >= cfg.min_consecutive:
            seg = scored.iloc[i : j + 1]
            zcols = [f"z_{c}" for c in CHANNELS]
            primary = max(CHANNELS, key=lambda c: seg[f"z_{c}"].abs().max())
            peak_idx = seg[f"z_{primary}"].abs().idxmax()
            baseline_mean = float(scored[primary].iloc[max(0, i - cfg.window) : i].mean())
            alerts.append(
                Alert(
                    station=station,
                    unit=unit,
                    start=str(seg["timestamp"].iloc[0]),
                    end=str(seg["timestamp"].iloc[-1]),
                    hours=j - i + 1,
                    primary_channel=primary,
                    peak_value=float(scored.loc[peak_idx, primary]),
                    peak_z=float(scored.loc[peak_idx, f"z_{primary}"]),
                    baseline_mean=baseline_mean,
                    readings=seg[["timestamp", *CHANNELS, *zcols]].tail(3).to_dict("records"),
                )
            )
        i = j + 1
    return alerts


def detect(df: pd.DataFrame, cfg: DetectorConfig = DetectorConfig()) -> tuple[pd.DataFrame, list[Alert]]:
    """Score every (station, unit) series and return (scored frame, alerts)."""
    scored_parts: list[pd.DataFrame] = []
    alerts: list[Alert] = []
    for (station, unit), group in df.groupby(["station", "unit"], sort=True):
        scored = score_unit(group, cfg)
        scored_parts.append(scored)
        alerts.extend(_alerts_for_unit(scored, int(station), int(unit), cfg))
    return pd.concat(scored_parts, ignore_index=True), alerts


def detection_metrics(scored: pd.DataFrame) -> dict[str, float]:
    """Point-wise precision/recall/F1 against ``label_anomaly`` (synthetic ground truth)."""
    if "label_anomaly" not in scored:
        return {}
    y = scored["label_anomaly"].astype(bool).to_numpy()
    p = scored["anomaly"].astype(bool).to_numpy()
    tp = int((y & p).sum())
    fp = int((~y & p).sum())
    fn = int((y & ~p).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
    }
