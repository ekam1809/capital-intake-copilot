"""Fact tables for the synthetic (fictional) operator world.

All operators, facilities, people, projects, costs and regulatory records here are
fictional. Place names are real Canadian towns used only for geographic realism.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Operator:
    name: str
    short: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Facility:
    station: int
    name: str
    operator: str
    location: str
    province: str
    units: int
    unit_mw: float
    maop_kpa: int
    nps: int
    grade: str
    commissioned: int
    hca: bool = False


@dataclass(frozen=True)
class Closeout:
    doc_id: str
    title: str
    facility: str
    project_type: str
    year: int
    estimate_class: int
    estimate_cad: float
    actual_cad: float
    size_factor: float
    approver_level: str
    drivers: str
    lessons: str
    outage_days_planned: int | None = None
    outage_days_actual: int | None = None


OPERATORS = (
    Operator("Prairie Gas Transmission Ltd.", "PGT", ("PGT", "Prairie Gas Transmission", "Prairie Gas")),
    Operator("Northern Ridge Pipelines Inc.", "NRP", ("NRP", "Northern Ridge Pipelines", "Northern Ridge")),
    Operator("Bow Valley Midstream LP", "BVM", ("BVM", "Bow Valley Midstream")),
)

PGT, NRP, BVM = (o.name for o in OPERATORS)

FACILITIES = (
    Facility(3, "Brooks Compressor Station", PGT, "Brooks", "Alberta", 2, 15, 8450, 36, "X70", 1991),
    Facility(5, "Hanna Compressor Station", PGT, "Hanna", "Alberta", 3, 10, 8450, 36, "X65", 1984),
    Facility(
        7, "Drumheller Compressor Station", PGT, "Drumheller", "Alberta", 2, 12, 9930, 42, "X70", 1988, True
    ),
    Facility(9, "Edson Compressor Station", PGT, "Edson", "Alberta", 2, 20, 9930, 42, "X80", 2006),
    Facility(11, "Whitecourt Compressor Station", NRP, "Whitecourt", "Alberta", 2, 8, 6620, 30, "X60", 1979),
    Facility(
        12,
        "Grande Prairie Compressor Station",
        NRP,
        "Grande Prairie",
        "Alberta",
        3,
        12,
        8450,
        36,
        "X70",
        1997,
    ),
    Facility(
        14,
        "Fort St. John Compressor Station",
        NRP,
        "Fort St. John",
        "British Columbia",
        2,
        15,
        9930,
        36,
        "X70",
        2011,
    ),
    Facility(
        16, "Peace River Compressor Station", NRP, "Peace River", "Alberta", 1, 6, 6620, 24, "X52", 1975
    ),
)

PIPELINES = (
    {
        "name": "Medicine Hat Mainline Segment 2",
        "operator": PGT,
        "location": "Medicine Hat",
        "nps": 36,
        "grade": "X65",
        "wall_mm": 11.1,
        "length_km": 48,
    },
    {
        "name": "Slave Lake Lateral",
        "operator": BVM,
        "location": "Slave Lake",
        "nps": 24,
        "grade": "X60",
        "wall_mm": 9.5,
        "length_km": 63,
    },
    {
        "name": "Rocky Mountain House Meter Station",
        "operator": BVM,
        "location": "Rocky Mountain House",
        "nps": 16,
        "grade": "X52",
        "wall_mm": 7.9,
        "length_km": 0,
    },
)

CLOSEOUTS = (
    Closeout(
        "PRJ-CLS-0101",
        "Station 7 Unit 1 Compressor Replacement Closeout Report",
        "Station 7",
        "compressor_replacement",
        2020,
        3,
        18_400_000,
        21_200_000,
        1.2,
        "L4",
        "The overrun was driven by late delivery of the gas turbine package, which arrived eleven months after "
        "order against a nine month quote, and by a second crane mobilization.",
        "Order long-lead turbine packages before full funding using a limited notice to proceed, and book "
        "outage windows with at least ten days of float.",
        21,
        34,
    ),
    Closeout(
        "PRJ-CLS-0102",
        "Station 5 Unit 3 Compressor Overhaul Closeout Report",
        "Station 5",
        "compressor_overhaul",
        2021,
        2,
        3_100_000,
        2_900_000,
        1.0,
        "L3",
        "Savings came from reusing the existing gas generator core after borescope inspection showed it was "
        "serviceable.",
        "Borescope inspection before ordering parts avoids buying components that are not needed.",
        14,
        12,
    ),
    Closeout(
        "PRJ-CLS-0103",
        "Station 3 Unit 2 Compressor Replacement Closeout Report",
        "Station 3",
        "compressor_replacement",
        2022,
        3,
        22_500_000,
        23_600_000,
        1.5,
        "L4",
        "The modest overrun came from foundation rework after geotechnical testing found soft soils under the "
        "new compressor skid.",
        "Complete geotechnical investigation during front-end engineering, not during construction.",
        28,
        31,
    ),
    Closeout(
        "PRJ-CLS-0104",
        "Station 11 Unit 1 Compressor Overhaul Closeout Report",
        "Station 11",
        "compressor_overhaul",
        2020,
        2,
        2_400_000,
        2_750_000,
        0.8,
        "L3",
        "Teardown revealed bearing housing damage that was not visible in vibration data, adding machining "
        "and a replacement bearing housing.",
        "Carry a specific allowance for bearing housing repair on units older than forty years.",
        12,
        17,
    ),
    Closeout(
        "PRJ-CLS-0105",
        "Station 12 Unit 2 Compressor Overhaul Closeout Report",
        "Station 12",
        "compressor_overhaul",
        2023,
        2,
        3_600_000,
        3_450_000,
        1.2,
        "L3",
        "The project finished under budget because the aftercooler cleaning scope was combined with the "
        "overhaul outage.",
        "Bundle cooler maintenance with compressor outages to avoid a second shutdown.",
        14,
        13,
    ),
    Closeout(
        "PRJ-CLS-0106",
        "Medicine Hat Mainline Segment 2 Integrity Dig Program Closeout Report",
        "Medicine Hat Mainline Segment 2",
        "pipeline_integrity",
        2022,
        3,
        6_800_000,
        8_100_000,
        1.0,
        "L3",
        "In-line inspection results required three additional excavations beyond the fourteen planned digs, "
        "and stress corrosion cracking repairs used composite sleeves at two sites.",
        "Hold a dig contingency of at least twenty percent for integrity programs driven by in-line "
        "inspection.",
    ),
    Closeout(
        "PRJ-CLS-0107",
        "Slave Lake Lateral Sawridge Creek Crossing Replacement Closeout Report",
        "Slave Lake Lateral",
        "pipeline_replacement",
        2021,
        3,
        9_200_000,
        11_400_000,
        1.0,
        "L4",
        "A drilling fluid release (frac-out) during horizontal directional drilling stopped work for "
        "nineteen days and forced a redesigned drill profile.",
        "Require a geotechnical frac-out risk assessment and an approved contingency crossing method before "
        "mobilizing a drill rig.",
    ),
    Closeout(
        "PRJ-CLS-0108",
        "Rocky Mountain House Meter Station Upgrade Closeout Report",
        "Rocky Mountain House Meter Station",
        "meter_station",
        2022,
        3,
        4_100_000,
        3_900_000,
        1.0,
        "L3",
        "Ultrasonic meter runs were procured through an existing master service agreement at lower unit "
        "prices.",
        "Use enterprise supply agreements for standard measurement equipment.",
    ),
    Closeout(
        "PRJ-CLS-0109",
        "Station 9 Compression Expansion Closeout Report",
        "Station 9",
        "facility_expansion",
        2023,
        3,
        41_000_000,
        39_500_000,
        1.0,
        "L4",
        "Favourable steel pricing and a mild construction season offset higher electrical contractor rates.",
        "Lock in steel pricing at award and schedule civil work in the summer season.",
    ),
    Closeout(
        "PRJ-CLS-0110",
        "Station 16 Unit 1 Compressor Overhaul Closeout Report",
        "Station 16",
        "compressor_overhaul",
        2019,
        3,
        1_900_000,
        2_600_000,
        0.6,
        "L2",
        "Obsolete power turbine parts had to be reverse engineered and machined, which added both cost and "
        "six weeks of downtime.",
        "Units older than forty years should be evaluated for replacement instead of repeated overhaul.",
        21,
        63,
    ),
    Closeout(
        "PRJ-CLS-0111",
        "Station 5 Unit 1 Compressor Replacement Closeout Report",
        "Station 5",
        "compressor_replacement",
        2018,
        3,
        16_000_000,
        17_100_000,
        1.0,
        "L4",
        "Additional noise attenuation was installed after commissioning to meet the regulatory noise "
        "condition at the nearest residence.",
        "Model noise at the nearest receptor during design and include attenuation in the base scope.",
        24,
        26,
    ),
)


def facility_by_station(station: int) -> Facility:
    for f in FACILITIES:
        if f.station == station:
            return f
    raise KeyError(station)
