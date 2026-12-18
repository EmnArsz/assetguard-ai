"""Generate reproducible synthetic datasets for AssetGuard AI (Delta Processing Complex).

Outputs:
    - data/raw/master_erp_assets.xlsx (350 industrial assets)
    - data/raw/capex_opex_workbooks.xlsx (4 dirty CAPEX/OPEX tabs)
    - data/docs/*.pdf (10 multi-page technical datasheets and TDR excerpts)
"""

from __future__ import annotations

import random
from pathlib import Path

import pandas as pd
from fpdf import FPDF, XPos, YPos

SEED = 42
BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"
DOCS_DIR = BASE_DIR / "data" / "docs"

AREAS = ["Gathering", "Compression", "Power Generation"]

EQUIPMENT_CATALOG = {
    "Centrifugal Pump": {
        "prefix": "P",
        "brands": ["Sulzer", "Flowserve", "KSB", "Goulds"],
        "models": ["CPT-200", "Mark 3 ANSI", "MegaCPK-150", "3196-MTX"],
        "capacities": ["120 m3/h @ 85 m", "250 m3/h @ 110 m", "400 m3/h @ 140 m", "80 m3/h @ 60 m"],
    },
    "Reciprocating Compressor": {
        "prefix": "K",
        "brands": ["Ariel", "Dresser-Rand", "Burckhardt", "Howden"],
        "models": ["JGK/4", "HOS-6", "Laby-GI", "WRV-255"],
        "capacities": ["12 MMSCFD @ 950 psig", "18 MMSCFD @ 1100 psig", "8 MMSCFD @ 600 psig"],
    },
    "Three-Phase Separator": {
        "prefix": "V",
        "brands": ["Frames", "SLB Process", "Exterran", "NATCO"],
        "models": ["SEP-3P-1200", "V-HOR-2400", "PRO-SEP-800"],
        "capacities": ["15,000 BPD / 20 MMSCFD", "25,000 BPD / 35 MMSCFD", "10,000 BPD / 12 MMSCFD"],
    },
    "Power Transformer": {
        "prefix": "TR",
        "brands": ["ABB", "Siemens Energy", "WEG", "GE Vernova"],
        "models": ["ONAN/ONAF 66/13.8kV", "GEAFOL-15MVA", "T-PWR-25MVA"],
        "capacities": ["15 MVA / 66-13.8 kV", "25 MVA / 66-13.8 kV", "5 MVA / 13.8-0.48 kV"],
    },
    "Gas Generator": {
        "prefix": "G",
        "brands": ["Caterpillar", "Wartsila", "JENBACHER", "Solar Turbines"],
        "models": ["G3520H", "W20V34SG", "J624-GS", "Taurus 60"],
        "capacities": ["2.5 MW / 13.8 kV", "9.5 MW / 13.8 kV", "5.2 MW / 13.8 kV"],
    },
}

STATUS_WEIGHTS = [
    ("ACTIVE", 0.72),
    ("UNDER_REVIEW", 0.12),
    ("DECOMMISSIONED", 0.09),
    ("SCRAP", 0.07),
]


def _weighted_choice(rng: random.Random, options: list[tuple[str, float]]) -> str:
    labels, weights = zip(*options, strict=True)
    return rng.choices(labels, weights=weights, k=1)[0]


def generate_master_erp(rng: random.Random, total_assets: int = 350) -> pd.DataFrame:
    """Create the synthetic Master ERP asset table."""
    records: list[dict[str, str | None]] = []
    eq_types = list(EQUIPMENT_CATALOG.keys())
    counters = {spec["prefix"]: 100 for spec in EQUIPMENT_CATALOG.values()}

    for idx in range(total_assets):
        eq_type = eq_types[idx % len(eq_types)]
        spec = EQUIPMENT_CATALOG[eq_type]
        prefix = spec["prefix"]
        counters[prefix] += 1
        suffix = rng.choice(["A", "B", ""])
        tag = f"{prefix}-{counters[prefix]}{suffix}"

        if eq_type in ("Power Transformer", "Gas Generator"):
            area = "Power Generation"
        elif eq_type == "Reciprocating Compressor":
            area = "Compression"
        else:
            area = rng.choice(["Gathering", "Compression"])

        brand = rng.choice(spec["brands"])
        # Leave ~5% missing model/capacity in master to test strict no-hallucination rule
        model = None if rng.random() < 0.05 else rng.choice(spec["models"])
        capacity = None if rng.random() < 0.06 else rng.choice(spec["capacities"])
        status = _weighted_choice(rng, STATUS_WEIGHTS)

        records.append(
            {
                "TAG": tag,
                "Area": area,
                "Equipment_Type": eq_type,
                "Brand": brand,
                "Model": model,
                "Capacity": capacity,
                "Status": status,
                "Criticality": rng.choice(["High", "Medium", "Low"]),
                "Install_Year": str(rng.randint(2008, 2023)),
            }
        )

    return pd.DataFrame(records)


def _corrupt_tag(rng: random.Random, tag: str) -> str:
    """Introduce realistic formatting noise into TAG strings."""
    mode = rng.choice(["clean", "clean", "no_hyphen", "spaces", "lower", "underscore"])
    if mode == "no_hyphen":
        return tag.replace("-", "")
    if mode == "spaces":
        return f"  {tag.replace('-', ' ')} "
    if mode == "lower":
        return tag.lower()
    if mode == "underscore":
        return tag.replace("-", "_")
    return tag


def generate_dirty_capex_opex(
    rng: random.Random, master_df: pd.DataFrame
) -> dict[str, pd.DataFrame]:
    """Create 4 dirty CAPEX/OPEX tabs with formatting errors, blanks, duplicates, and ghost TAGs."""
    tab_specs = {
        "Gathering_CAPEX": master_df[master_df["Area"] == "Gathering"],
        "Compression_CAPEX": master_df[master_df["Area"] == "Compression"],
        "PowerGen_OPEX": master_df[master_df["Area"] == "Power Generation"],
        "General_Overhaul": master_df.sample(n=60, random_state=SEED),
    }

    workbooks: dict[str, pd.DataFrame] = {}
    ghost_counter = 900

    for tab_name, subset in tab_specs.items():
        sample_size = min(45, len(subset))
        sampled = subset.sample(n=sample_size, random_state=rng.randint(1, 9999))
        rows: list[dict[str, str | float | None]] = []

        for _, row in sampled.iterrows():
            rows.append(
                {
                    "Work_Package": f"WP-{rng.randint(10, 45)}",
                    "TAG": _corrupt_tag(rng, str(row["TAG"])),
                    "Equipment_Description": str(row["Equipment_Type"]),
                    "Brand": None if rng.random() < 0.70 else row["Brand"],
                    "Model": None if rng.random() < 0.80 else row["Model"],
                    "Capacity": None if rng.random() < 0.85 else row["Capacity"],
                    "Budget_Type": "OPEX" if "OPEX" in tab_name else "CAPEX",
                    "Estimated_USD": round(rng.uniform(12000, 185000), 2),
                    "Field_Notes": rng.choice(
                        [
                            "Verify nameplate on site",
                            "Pending vibration baseline",
                            "Requires seal replacement",
                            "Open & Inspect before startup",
                            None,
                        ]
                    ),
                }
            )

        # Add ~15% ghost TAGs not present in Master ERP
        num_ghosts = max(5, int(len(rows) * 0.15))
        for _ in range(num_ghosts):
            ghost_counter += 1
            prefix = rng.choice(["P", "K", "V", "TR", "G"])
            rows.append(
                {
                    "Work_Package": f"WP-{rng.randint(50, 65)}",
                    "TAG": f"{prefix}-{ghost_counter}X",
                    "Equipment_Description": "Unverified Legacy Asset",
                    "Brand": None,
                    "Model": None,
                    "Capacity": None,
                    "Budget_Type": "CAPEX",
                    "Estimated_USD": round(rng.uniform(8000, 65000), 2),
                    "Field_Notes": "Not matched in last physical count",
                }
            )

        # Inject 3 deliberate duplicate rows per tab (with altered TAG formatting)
        for dup_idx in range(min(3, len(rows))):
            dup_row = dict(rows[dup_idx])
            dup_row["TAG"] = f" {str(dup_row['TAG']).strip().lower()} "
            dup_row["Field_Notes"] = "Duplicate entry from contractor sheet"
            rows.append(dup_row)

        rng.shuffle(rows)
        workbooks[tab_name] = pd.DataFrame(rows)

    return workbooks


class TechDocPDF(FPDF):
    """Minimal technical document PDF template with headers and page numbers."""

    def __init__(self, doc_code: str, doc_title: str) -> None:
        super().__init__()
        self.doc_code = doc_code
        self.doc_title = doc_title
        self.set_auto_page_break(auto=True, margin=18)

    def header(self) -> None:
        self.set_font("Helvetica", "B", 10)
        self.cell(0, 6, f"DELTA PROCESSING COMPLEX | {self.doc_code}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font("Helvetica", "", 9)
        self.cell(0, 5, self.doc_title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(3)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(4)

    def footer(self) -> None:
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.cell(0, 10, f"{self.doc_code} - Page {self.page_no()}", align="C")


def _write_sections(pdf: TechDocPDF, pages: list[list[tuple[str, str]]]) -> None:
    for page_sections in pages:
        pdf.add_page()
        for heading, body in page_sections:
            pdf.set_font("Helvetica", "B", 11)
            pdf.multi_cell(0, 6, heading)
            pdf.ln(1)
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 5.5, body)
            pdf.ln(4)


def generate_technical_pdfs(master_df: pd.DataFrame) -> list[Path]:
    """Generate 10 multi-page synthetic PDFs referencing actual synthetic TAGs."""
    # Pick deterministic real TAGs from master_df so RAG queries link to the ERP
    pumps = master_df[master_df["Equipment_Type"] == "Centrifugal Pump"]["TAG"].head(4).tolist()
    comps = (
        master_df[master_df["Equipment_Type"] == "Reciprocating Compressor"]["TAG"].head(3).tolist()
    )
    seps = master_df[master_df["Equipment_Type"] == "Three-Phase Separator"]["TAG"].head(3).tolist()
    trans = master_df[master_df["Equipment_Type"] == "Power Transformer"]["TAG"].head(3).tolist()
    gens = master_df[master_df["Equipment_Type"] == "Gas Generator"]["TAG"].head(3).tolist()

    documents = [
        (
            "DPC-TDR-001_Rotating_Equipment_Reactivation.pdf",
            "DPC-TDR-001 Rev.2",
            "Terms of Reference: Rotating Equipment De-Mothballing",
            [
                [
                    (
                        "1. Scope of Work",
                        (f"This specification governs the mechanical de-mothballing, open-and-inspect "
                        f"diagnostics, and baseline commissioning of centrifugal pumps ({', '.join(pumps)}) "
                        f"and reciprocating compressors ({', '.join(comps)}) at Delta Processing Complex."),
                    ),
                    (
                        "2. Mandatory Pre-Startup Checks",
                        ("All rotating equipment idle for more than 12 months must undergo shaft runout "
                        "verification (maximum allowable TIR: 0.05 mm), bearing clearance measurement, "
                        "and complete flushing of lube oil reservoirs with ISO VG 46 synthetic oil."),
                    ),
                ],
                [
                    (
                        "3. Vibration Acceptance Criteria",
                        ("During the 4-hour mechanical run test at rated speed, overall vibration "
                        "velocity shall not exceed 2.8 mm/s RMS per ISO 10816-3 Zone A for newly "
                        "overhauled pumps. Any bearing housing temperature above 82 deg C triggers "
                        "immediate test suspension and root-cause inspection."),
                    ),
                    (
                        "4. Documentation Deliverables",
                        ("Contractor must submit signed alignment protocols (laser alignment tolerance "
                        "within 0.04 mm parallel offset), mechanical seal pressure test certificates, "
                        "and updated red-line asset datasheets prior to handover."),
                    ),
                ],
            ],
        ),
        (
            "DPC-TDR-002_Electrical_66kV_Substation_Testing.pdf",
            "DPC-TDR-002 Rev.1",
            "Electrical Reactivation Protocol: 66 kV / 13.8 kV Systems",
            [
                [
                    (
                        "1. Applicable Assets",
                        (f"Applies to main step-down transformers ({', '.join(trans)}) and associated "
                        "66 kV SF6 circuit breakers in the Power Generation substation."),
                    ),
                    (
                        "2. Insulation Resistance and Oil Diagnostics",
                        ("Minimum acceptable Polarization Index (PI) for 66 kV windings is 2.0 at "
                        "20 deg C reference. Dielectric breakdown voltage of insulating oil per "
                        "ASTM D1816 (2 mm gap) must exceed 50 kV before energization."),
                    ),
                ],
                [
                    (
                        "3. Dissolved Gas Analysis (DGA) Limits",
                        ("Before re-energizing any transformer stored over 18 months, laboratory DGA "
                        "must confirm acetylene (C2H2) below 1 ppm and total dissolved combustible "
                        "gas (TDCG) below 720 ppm. Values above threshold require internal core inspection."),
                    ),
                    (
                        "4. Protection Relay Verification",
                        ("Differential (87T) and overcurrent (50/51) relays shall be secondary-injected "
                        "and trip-tested through the lockout relay (86T) with witness sign-off."),
                    ),
                ],
            ],
        ),
        (
            "DPC-DS-003_Centrifugal_Pumps_Datasheet.pdf",
            "DPC-DS-003 Rev.0",
            f"Equipment Datasheet: Transfer Pumps {pumps[0]} and {pumps[1]}",
            [
                [
                    (
                        "1. Operating Conditions",
                        (f"TAGs Covered: {pumps[0]} (Duty) and {pumps[1]} (Standby). "
                        "Service: Stabilized Crude Transfer. Rated Flow: 250 m3/h. "
                        "Differential Head: 110 m. Operating Temperature: 45 deg C. "
                        "Design Pressure: 19.5 barg. Specific Gravity: 0.86."),
                    ),
                    (
                        "2. Mechanical Construction",
                        ("API 610 OH2 horizontal overhung pump, carbon steel casing with 12% Cr "
                        "impeller. Mechanical Seal: API Plan 53B pressurized dual seal with "
                        "bladder accumulator charged to 2.0 bar above maximum suction pressure."),
                    ),
                ],
                [
                    (
                        "3. Driver and Coupling",
                        ("Electric motor: 132 kW, 480 V, 3-phase, 60 Hz, 1800 RPM, Class I Div 2. "
                        "Flexible metallic disc coupling with non-sparking guard. "
                        "Minimum continuous stable flow (MCSF): 75 m3/h."),
                    ),
                ],
            ],
        ),
        (
            "DPC-DS-004_Reciprocating_Compressor_Datasheet.pdf",
            "DPC-DS-004 Rev.3",
            f"Equipment Datasheet: Gas Lift Compressor {comps[0]}",
            [
                [
                    (
                        "1. Process Performance",
                        (f"Primary TAG: {comps[0]} (Compression Area). Service: Associated Gas "
                        "Compression, 3-stage reciprocating unit. Suction Pressure: 65 psig. "
                        "Discharge Pressure: 1100 psig. Rated Capacity: 18 MMSCFD."),
                    ),
                    (
                        "2. Safety Shutdown Setpoints",
                        ("High discharge temperature shutdown: 148 deg C on all stages. "
                        "Low lube oil pressure trip: 2.1 barg. High scrubber level trip (LSHH) "
                        "acts within 1.5 seconds via ESD solenoid valve."),
                    ),
                ],
                [
                    (
                        "3. Major Overhaul Intervals",
                        ("Compressor valves inspection every 4,000 running hours. Piston rings and "
                        "rider bands replacement every 16,000 running hours. Crankshaft web "
                        "deflection check mandatory every 8,000 hours (limit: 0.03 mm)."),
                    ),
                ],
            ],
        ),
        (
            "DPC-DS-005_Three_Phase_Separator_Datasheet.pdf",
            "DPC-DS-005 Rev.1",
            f"Vessel Datasheet: Production Separator {seps[0]}",
            [
                [
                    (
                        "1. Vessel Geometry and Rating",
                        (f"TAG: {seps[0]} (Gathering Area). Orientation: Horizontal 3-phase separator. "
                        "Dimensions: 2400 mm ID x 9000 mm T/T. Design Pressure: 28 barg. "
                        "Design Temperature: 95 deg C. Corrosion Allowance: 3.2 mm."),
                    ),
                    (
                        "2. Pressure Relief and Internals",
                        ("Equipped with dual 4x6 inch PSVs set at 28.0 barg (100% capacity each). "
                        "Internals include Schoepentoeter inlet vane, coalescing plate pack, "
                        "and stainless steel 316L mesh mist extractor."),
                    ),
                ],
                [
                    (
                        "3. NDT Inspection Requirements",
                        ("Internal visual inspection and ultrasonic thickness (UT) grid mapping "
                        "required every 5 years per API 510. Minimum retired shell thickness "
                        "is 18.4 mm; any localized pitting below 20.0 mm requires fitness-for-service review."),
                    ),
                ],
            ],
        ),
        (
            "DPC-DS-006_Gas_Generator_Datasheet.pdf",
            "DPC-DS-006 Rev.2",
            f"Power Generation Datasheet: Gas Engine Generators {gens[0]} and {gens[1]}",
            [
                [
                    (
                        "1. Electrical Output",
                        (f"TAGs: {gens[0]} and {gens[1]}. Continuous Rating (ISO): 9.5 MW each "
                        "at 13.8 kV, 60 Hz, 0.8 power factor. Fuel Gas Requirement: Methane Number "
                        "minimum 70, H2S content strictly below 50 ppmv."),
                    ),
                    (
                        "2. Cooling and Starting System",
                        ("Closed-loop jacket water cooling with dry air radiators sized for 40 deg C "
                        "ambient temperature. Compressed air starting system at 30 barg with dual "
                        "receivers capable of 6 consecutive start attempts."),
                    ),
                ],
                [
                    (
                        "3. Emissions and Maintenance",
                        ("NOx emissions guaranteed below 500 mg/Nm3 at 5% O2 dry. Spark plug "
                        "replacement every 2,000 hours; cylinder head overhaul at 24,000 hours."),
                    ),
                ],
            ],
        ),
        (
            "DPC-STD-007_Instrumentation_Calibration_Spec.pdf",
            "DPC-STD-007 Rev.1",
            "Instrumentation Calibration and Loop Checking Standard",
            [
                [
                    (
                        "1. Calibration Accuracy",
                        ("All safety-instrumented transmitters (SIS/ESD) shall be calibrated using "
                        "NIST-traceable deadweight testers or multifunction calibrators with a "
                        "4:1 test accuracy ratio. Maximum allowable as-left error is +/- 0.25% of span."),
                    ),
                    (
                        "2. Five-Point Verification",
                        ("Pressure, level, and temperature transmitters require 5-point calibration "
                        "(0%, 25%, 50%, 75%, 100% ascending and descending) to verify hysteresis."),
                    ),
                ],
                [
                    (
                        "3. Control Valve Stroke Testing",
                        ("Fail-safe emergency shutdown valves must achieve full closure in less than "
                        "1.0 second per inch of nominal pipe diameter. Partial stroke testing (PST) "
                        "is configured at 15% travel every 90 days."),
                    ),
                ],
            ],
        ),
        (
            "DPC-STD-008_Asset_Inventory_Governance.pdf",
            "DPC-STD-008 Rev.4",
            "ERP Asset Master Governance and CAPEX/OPEX Audit Policy",
            [
                [
                    (
                        "1. Zero-Invention Audit Rule",
                        ("During CAPEX/OPEX reconciliation, engineering teams must never estimate or "
                        "fabricate missing Brand, Model, or Capacity attributes. Any TAG absent from "
                        "the Master ERP must be flagged as NOT_FOUND_IN_MASTER for field verification."),
                    ),
                    (
                        "2. Status Exclusion Policy",
                        ("Assets marked SCRAP or DECOMMISSIONED in the Master ERP are automatically "
                        "excluded from active reactivation budgets. Assets marked UNDER_REVIEW remain "
                        "in a separate quarantine queue until physical walkdown sign-off."),
                    ),
                ],
                [
                    (
                        "3. TAG Standardization Format",
                        ("Canonical TAG format is PREFIX-NUMBER[SUFFIX] in uppercase with a single "
                        "hyphen (for example: P-101A, TR-104). Spaces, underscores, and lowercase "
                        "variants must be normalized prior to cross-sheet deduplication."),
                    ),
                ],
            ],
        ),
        (
            "DPC-PRO-009_Piping_Hydrotest_Procedure.pdf",
            "DPC-PRO-009 Rev.0",
            "Hydrostatic Pressure Testing Procedure for Process Piping",
            [
                [
                    (
                        "1. Test Pressure and Medium",
                        ("Per ASME B31.3, hydrostatic test pressure shall be 1.5 times the design "
                        "pressure, corrected for temperature ratio. Test medium is filtered potable "
                        "water with chloride content below 50 ppm for austenitic stainless steel lines."),
                    ),
                    (
                        "2. Holding Time and Inspection",
                        ("Minimum pressure hold time is 60 minutes after thermal stabilization. "
                        "Two calibrated pressure gauges (range 1.5x to 2x test pressure) must be "
                        "installed at the highest and lowest points of the test pack."),
                    ),
                ],
                [
                    (
                        "3. Drying and Preservation",
                        ("Immediately after draining, lines shall be blown dry with oil-free air "
                        "to a dew point of -10 deg C and blanketed with dry nitrogen at 0.3 barg "
                        "if commissioning is delayed more than 14 days."),
                    ),
                ],
            ],
        ),
        (
            "DPC-PRO-010_Long_Term_Preservation_Guidelines.pdf",
            "DPC-PRO-010 Rev.2",
            "Equipment Mothballing and Long-Term Preservation Manual",
            [
                [
                    (
                        "1. Rotating Equipment Preservation",
                        ("Pump and compressor shafts must be manually rotated 1.25 turns every 14 days "
                        "to prevent false brinelling of rolling-element bearings. Exposed machined "
                        "surfaces require VCI rust-preventive coating refreshed every 6 months."),
                    ),
                    (
                        "2. Electrical Motor Space Heaters",
                        ("Anti-condensation space heaters on motors above 37 kW must remain energized "
                        "continuously during preservation to keep winding temperature at least "
                        "5 deg C above ambient dew point."),
                    ),
                ],
                [
                    (
                        "3. Desiccant and Nitrogen Monitoring",
                        ("Silica gel breathers on transformers and gearboxes must be inspected monthly "
                        "and replaced once 50% of beads change color. Nitrogen-blanketed vessels "
                        "require bi-weekly pressure log verification (minimum 0.2 barg)."),
                    ),
                ],
            ],
        ),
    ]

    created_paths: list[Path] = []
    for filename, code, title, pages in documents:
        pdf = TechDocPDF(doc_code=code, doc_title=title)
        _write_sections(pdf, pages)
        out_path = DOCS_DIR / filename
        pdf.output(str(out_path))
        created_paths.append(out_path)

    return created_paths


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    rng = random.Random(SEED)

    master_df = generate_master_erp(rng, total_assets=350)
    master_path = RAW_DIR / "master_erp_assets.xlsx"
    master_df.to_excel(master_path, index=False, sheet_name="Master_ERP")

    capex_tabs = generate_dirty_capex_opex(rng, master_df)
    capex_path = RAW_DIR / "capex_opex_workbooks.xlsx"
    with pd.ExcelWriter(capex_path, engine="openpyxl") as writer:
        for tab_name, df in capex_tabs.items():
            df.to_excel(writer, index=False, sheet_name=tab_name)

    pdf_paths = generate_technical_pdfs(master_df)

    print("Synthetic dataset generated successfully:")
    print(f"  - Master ERP: {master_path} ({len(master_df)} assets)")
    print(f"  - CAPEX/OPEX: {capex_path} ({len(capex_tabs)} tabs)")
    print(f"  - Tech PDFs : {DOCS_DIR} ({len(pdf_paths)} files)")


if __name__ == "__main__":
    main()
