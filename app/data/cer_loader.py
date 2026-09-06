"""Loader for real Canada Energy Regulator (CER) open-data CSV exports.

The CER publishes datasets (e.g. pipeline incidents, conditions compliance) as CSV on
the Government of Canada open data portal. Download a file manually (see
``docs/user-guide.md`` → "Using real CER data"), then convert it into corpus documents:

    python -m app.cli load-cer --dataset incidents --csv path/to/file.csv --out data/cer

Mapping from CSV columns to document fields lives in ``config/cer_mapping.yaml``.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from string import Formatter
from typing import Any

import yaml


@dataclass
class LoadReport:
    dataset: str
    rows: int = 0
    written: int = 0
    skipped: int = 0
    missing_columns: list[str] = field(default_factory=list)


def load_mapping(path: Path, dataset: str) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        return raw["datasets"][dataset]
    except KeyError as exc:
        raise KeyError(f"dataset '{dataset}' not in {path}; available: {list(raw['datasets'])}") from exc


def _referenced_columns(mapping: dict[str, Any]) -> set[str]:
    cols = {mapping["id"]}
    for key in ("date", "operator", "facility", "location"):
        if mapping.get(key):
            cols.add(mapping[key])
    cols.update(mapping.get("sections", {}).values())
    cols.update(f for _, f, _, _ in Formatter().parse(mapping.get("title", "")) if f)
    return cols


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").upper()[:40] or "UNKNOWN"


def _yaml_str(v: str) -> str:
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def row_to_markdown(row: dict[str, str], mapping: dict[str, Any]) -> tuple[str, str] | None:
    """Convert one CSV row to ``(doc_id, markdown)``; ``None`` when the id is empty."""
    raw_id = (row.get(mapping["id"]) or "").strip()
    if not raw_id:
        return None
    doc_id = f"{mapping['prefix']}-{_slug(raw_id)}"

    class _Default(dict):  # leave unknown placeholders blank
        def __missing__(self, key: str) -> str:
            return ""

    title = mapping.get("title", "{" + mapping["id"] + "}").format_map(_Default(row)).strip()
    front = [
        "---",
        f"doc_id: {doc_id}",
        f"title: {_yaml_str(title)}",
        f"doc_type: {mapping.get('doc_type', 'cer')}",
        "source: Canada Energy Regulator open data",
        "synthetic: false",
    ]
    for key in ("date", "operator", "facility", "location"):
        col = mapping.get(key)
        if col and row.get(col, "").strip():
            front.append(f"{key}: {_yaml_str(row[col].strip())}")
    front.append("---")
    body = []
    for heading, col in mapping.get("sections", {}).items():
        value = (row.get(col) or "").strip()
        if value:
            text = value if value.endswith((".", "!", "?")) else value + "."
            body += [f"# {heading}", "", text, ""]
    if not body:
        return None
    return doc_id, "\n".join(front) + "\n\n" + "\n".join(body)


def convert_csv(
    csv_path: Path, mapping_path: Path, dataset: str, out_dir: Path, limit: int | None = None
) -> LoadReport:
    mapping = load_mapping(mapping_path, dataset)
    report = LoadReport(dataset=dataset)
    out_dir.mkdir(parents=True, exist_ok=True)
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = set(reader.fieldnames or [])
        report.missing_columns = sorted(_referenced_columns(mapping) - header)
        if mapping["id"] in report.missing_columns:
            raise ValueError(f"id column '{mapping['id']}' not in CSV header; edit {mapping_path}")
        for row in reader:
            report.rows += 1
            converted = row_to_markdown(row, mapping)
            if converted is None:
                report.skipped += 1
                continue
            doc_id, text = converted
            (out_dir / f"{doc_id}.md").write_text(text, encoding="utf-8")
            report.written += 1
            if limit and report.written >= limit:
                break
    return report
