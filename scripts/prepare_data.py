"""Unified CMS NCCI data normalizer & 1M-line DE-SynPUF-schema claim stream generator.

Responsibilities:
1. Scan ./docs/ (and ./data/raw/ if present) case-insensitively for *.txt, *.TXT, *.csv.
   Skip .zip and .xlsx archives; reject HTML license/error pages.
2. Map PTP version tokens to quarters:
     v321r0 -> 2026Q2, v322r0 -> 2026Q3, v323r0 -> 2026Q4,
     v330r0 -> 2027Q1, v331r0 -> 2027Q2 (plus dynamic offset fallback).
3. Parse PTP files by scanning first 30 lines for true "Column 1"/"Column 2" header
   past AMA copyright preambles, auto-detecting tab vs comma delimiter.
   Converts '*' / blank deletion dates to Int32 sentinel 99991231.
   Preserves 5-char uppercase CPT/HCPCS strings (keeping leading zeros like "00100").
4. Parse real MUE CSV/TXT files if present; otherwise synthesize realistic NCCI-aligned
   MUE tables (practitioner, hospital, dme; MAI 1, 2, 3) seeded from real CPT codes
   harvested from ./docs/ plus standard DME HCPCS codes (E0601, A4253, E0470, K0001, L1832, ...).
5. Adapt real DE-SynPUF CSVs (*Carrier_Claims*, *Outpatient_Claims*) if present;
   otherwise generate a 1,000,000-line DE-SynPUF-schema Parquet stream
   (data/processed/claims/claims_1000k.parquet, seed=42) using real active PTP pairs
   from ./docs/ distributed across 2026Q4 (first 45% + mixed backdated claims in last 55%)
   and 2027Q1 (post-reload window).
6. Write data/processed/ncci/manifest.json and data/processed/desynpuf_adaptation_manifest.json.
"""

from __future__ import annotations

import json
import random
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import polars as pl

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts.schemas import (
    DELETION_SENTINEL,
    NCCI_BYPASS_MODIFIERS,
    PREFIX_TO_SETTING,
    VERSION_TO_QUARTER,
)

DOCS_DIR = ROOT / "docs"
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_ROOT = ROOT / "data" / "processed"
NCCI_OUT_ROOT = PROCESSED_ROOT / "ncci"
CLAIMS_OUT_ROOT = PROCESSED_ROOT / "claims"

TARGET_LINES = 1_000_000
RANDOM_SEED = 42

PTP_PATTERN = re.compile(
    r"^(ccipra|ccioph)-(v\d+r\d+)-f(\d+)\.(txt|csv)$",
    re.IGNORECASE,
)

STANDARD_DME_CODES: list[tuple[str, int, int, str]] = [
    ("E0601", 1, 2, "CPAP device - Date of Service Edit: Policy (MAI 2)"),
    ("A4253", 3, 2, "Blood glucose test strips - Date of Service Edit: Policy (MAI 2)"),
    ("E0470", 1, 2, "Respiratory assist device bi-level - Policy (MAI 2)"),
    ("K0001", 1, 2, "Standard wheelchair - Policy (MAI 2)"),
    ("L1832", 2, 1, "Knee orthosis rigid frame - Anatomic/Line Edit (MAI 1)"),
    ("E0143", 1, 2, "Walker folding wheeled - Policy (MAI 2)"),
    ("A7030", 1, 3, "Full face mask CPAP - Clinical (MAI 3)"),
    ("A7034", 1, 3, "Nasal interface CPAP - Clinical (MAI 3)"),
    ("E0260", 1, 2, "Hospital bed semi-electric - Policy (MAI 2)"),
    ("E0784", 1, 2, "External ambulatory infusion pump - Policy (MAI 2)"),
    ("K0823", 1, 2, "Power wheelchair group 2 - Policy (MAI 2)"),
    ("L0637", 1, 1, "Lumbar-sacral orthosis - Anatomic/Line Edit (MAI 1)"),
    ("A4259", 2, 3, "Lancets per box of 100 - Clinical (MAI 3)"),
    ("A4604", 1, 3, "Tubing with integrated heating element - Clinical (MAI 3)"),
    ("E1390", 1, 2, "Oxygen concentrator - Policy (MAI 2)"),
]

EXPECTED_CHUNKS = {
    ("practitioner", "v323r0"): [1, 2, 3, 4],
    ("hospital", "v323r0"): [1, 2, 3, 4],
    ("practitioner", "v330r0"): [1, 2, 3, 4],
    ("hospital", "v330r0"): [1, 2, 3, 4],
}

NON_BYPASS_MODIFIERS = ["22", "26", "TC"]
PREFERRED_BYPASS = ["59", "XE", "XS", "XP", "XU", "25", "LT", "RT"]

Q4_DATES = (
    [20261001 + d for d in range(31)]
    + [20261101 + d for d in range(30)]
    + [20261201 + d for d in range(31)]
)
Q1_DATES = (
    [20270101 + d for d in range(31)]
    + [20270201 + d for d in range(28)]
    + [20270301 + d for d in range(31)]
)


def resolve_version_to_quarter(version: str) -> str:
    """Map CMS version tag (e.g. 'v323r0') to quarter string (e.g. '2026Q4')."""
    v = version.lower()
    if v in VERSION_TO_QUARTER:
        return VERSION_TO_QUARTER[v]

    m = re.match(r"^v(\d{2})(\d)r\d+$", v)
    if m:
        major = int(m.group(1))
        minor = int(m.group(2))
        anchor_idx = 2026 * 4 + 3  # v323r0 -> 2026Q4
        delta_q = (major - 32) * 4 + (minor - 3)
        q_idx = anchor_idx + delta_q
        return f"{q_idx // 4}Q{(q_idx % 4) + 1}"

    return f"UNKNOWN({v})"


def _is_html_file(path: Path) -> bool:
    """Detect and reject HTML license/error pages masquerading as .txt/.csv."""
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:512].lstrip().lower()
    except OSError:
        return True
    return head.startswith(("<!doctype html", "<html", "<head"))


def find_ptp_header_and_sep(path: Path, max_scan: int = 30) -> tuple[int, str]:
    """Scan first max_scan lines for true 'Column 1'/'Column 2' header & delimiter."""
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for idx in range(max_scan):
            line = fh.readline()
            if not line:
                break
            lower = line.lower()
            if "column 1" in lower and "column 2" in lower:
                sep = "\t" if line.count("\t") >= line.count(",") else ","
                return idx, sep
    raise ValueError(f"Could not find 'Column 1'/'Column 2' header in first {max_scan} lines of {path}")


def parse_ptp_file(path: Path, quarter: str, setting: str, version: str) -> pl.DataFrame:
    """Parse a single CMS PTP .txt/.TXT/.csv file into a typed Polars DataFrame."""
    header_idx, sep = find_ptp_header_and_sep(path)
    raw = pl.read_csv(
        path,
        separator=sep,
        has_header=False,
        skip_rows=header_idx + 1,
        infer_schema_length=0,
        quote_char=None if sep == "\t" else '"',
        truncate_ragged_lines=True,
        ignore_errors=True,
        encoding="utf8-lossy",
    )

    cols = raw.columns
    if len(cols) < 6:
        raise ValueError(f"Unexpected column count ({len(cols)}) in {path}")

    rationale_expr = (
        pl.col(cols[6]).fill_null("").str.strip_chars()
        if len(cols) >= 7
        else pl.lit("")
    )

    df = raw.select(
        pl.col(cols[0]).fill_null("").str.strip_chars().str.to_uppercase().alias("col1_code"),
        pl.col(cols[1]).fill_null("").str.strip_chars().str.to_uppercase().alias("col2_code"),
        pl.col(cols[3]).fill_null("").str.strip_chars().alias("_eff_raw"),
        pl.col(cols[4]).fill_null("").str.strip_chars().alias("_del_raw"),
        pl.col(cols[5]).fill_null("").str.strip_chars().alias("_mod_raw"),
        rationale_expr.alias("rationale"),
    )

    df = df.filter(
        (pl.col("col1_code").str.len_chars() > 0)
        & (pl.col("col2_code").str.len_chars() > 0)
        & (pl.col("_eff_raw").str.contains(r"^\d{8}$"))
        & (pl.col("_mod_raw").str.contains(r"^[019]$"))
    )

    return df.with_columns(
        pl.when(pl.col("col1_code").str.contains(r"^\d+$") & (pl.col("col1_code").str.len_chars() < 5))
        .then(pl.col("col1_code").str.zfill(5))
        .otherwise(pl.col("col1_code"))
        .alias("col1_code"),
        pl.when(pl.col("col2_code").str.contains(r"^\d+$") & (pl.col("col2_code").str.len_chars() < 5))
        .then(pl.col("col2_code").str.zfill(5))
        .otherwise(pl.col("col2_code"))
        .alias("col2_code"),
        pl.col("_eff_raw").cast(pl.Int32).alias("effective_date"),
        pl.when(pl.col("_del_raw").str.contains(r"^\d{8}$"))
        .then(pl.col("_del_raw").cast(pl.Int32))
        .otherwise(pl.lit(DELETION_SENTINEL, dtype=pl.Int32))
        .alias("deletion_date"),
        pl.col("_mod_raw").cast(pl.Int8).alias("modifier_indicator"),
        pl.lit(quarter).alias("quarter"),
        pl.lit(setting).alias("claim_setting"),
        pl.lit(version).alias("cms_table_version"),
    ).select(
        "col1_code",
        "col2_code",
        "effective_date",
        "deletion_date",
        "modifier_indicator",
        "rationale",
        "quarter",
        "claim_setting",
        "cms_table_version",
    )


def parse_real_mue_file(path: Path, default_quarter: str = "2026Q4") -> pl.DataFrame:
    """Parse a real CMS MUE CSV/TXT file if present."""
    lower = path.name.lower()
    if "dme" in lower:
        setting = "dme"
    elif "oph" in lower or "hospital" in lower or "outpatient" in lower:
        setting = "hospital"
    else:
        setting = "practitioner"

    sep = "\t" if path.suffix.lower() == ".txt" else ","
    header_idx = 0
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for idx in range(30):
            line = fh.readline()
            if not line:
                break
            ll = line.lower()
            if ("hcpcs" in ll or "cpt" in ll) and "mue" in ll:
                header_idx = idx
                sep = "\t" if line.count("\t") >= line.count(",") else ","
                break

    raw = pl.read_csv(
        path,
        separator=sep,
        skip_rows=header_idx,
        infer_schema_length=0,
        ignore_errors=True,
        encoding="utf8-lossy",
    )
    rename_map: dict[str, str] = {}
    for col in raw.columns:
        cl = col.lower()
        if "hcpcs" in cl or "cpt" in cl:
            rename_map[col] = "hcpcs_code"
        elif "value" in cl or "limit" in cl:
            rename_map[col] = "mue_value"
        elif "adjudication" in cl or "mai" in cl:
            rename_map[col] = "mai_raw"
        elif "rationale" in cl:
            rename_map[col] = "rationale"
    df = raw.rename(rename_map)

    return df.select(
        pl.col("hcpcs_code").fill_null("").str.strip_chars().str.to_uppercase().alias("hcpcs_code"),
        pl.col("mue_value").fill_null("0").str.extract(r"(\d+)", 1).cast(pl.Int32).alias("mue_value"),
        pl.col("mai_raw").fill_null("1").str.extract(r"([123])", 1).cast(pl.Int8).alias("mai"),
        pl.col("rationale").fill_null("CMS MUE Rationale").alias("rationale"),
        pl.lit(default_quarter).alias("quarter"),
        pl.lit(setting).alias("claim_setting"),
        pl.lit(path.stem.lower()).alias("cms_table_version"),
        pl.lit(20200101, dtype=pl.Int32).alias("effective_date"),
        pl.lit(DELETION_SENTINEL, dtype=pl.Int32).alias("deletion_date"),
    ).filter(pl.col("hcpcs_code").str.len_chars() > 0)


def synthesize_mue_table(
    codes: list[str],
    quarter: str,
    setting: str,
    version: str,
    seed_offset: int = 0,
) -> pl.DataFrame:
    """Synthesize a deterministic NCCI-aligned MUE table seeded from real CPT + DME codes."""
    unique_codes = sorted({c for c in codes if len(c) == 5})
    leading_zero = [c for c in unique_codes if c.startswith("0")]
    others = [c for c in unique_codes if not c.startswith("0")]

    selected = leading_zero[:2500]
    remaining = max(0, 15000 - len(selected))
    if others:
        step = max(1, len(others) // max(1, remaining))
        selected.extend(others[::step][:remaining])

    must_have = [
        "00100", "99213", "99214", "99203", "99204",
        "36415", "80053", "85025", "71046", "93000",
    ]
    dme_map = {code: (limit, mai, rat) for code, limit, mai, rat in STANDARD_DME_CODES}
    sel_set = set(selected)
    for c in must_have:
        if c not in sel_set:
            selected.append(c)
            sel_set.add(c)
    if setting == "dme":
        for c in dme_map:
            if c not in sel_set:
                selected.append(c)
                sel_set.add(c)
    selected.sort()

    mai_vals: list[int] = []
    mue_vals: list[int] = []
    rationales: list[str] = []
    for i, code in enumerate(selected):
        if setting == "dme" and code in dme_map:
            limit, mai, rat = dme_map[code]
            mue_vals.append(limit)
            mai_vals.append(mai)
            rationales.append(rat)
            continue

        h = (i * 31 + seed_offset * 17 + ord(code[0]) + ord(code[-1])) % 100
        if code in {"99213", "99214", "99203", "99204", "00100", "93000"}:
            mai = 2
            limit = 1 if code in {"00100", "99213", "99214", "99203", "99204"} else 2
        elif code in {"36415", "80053", "85025"}:
            mai = 3
            limit = 2 if setting == "practitioner" else 3
        elif code == "71046":
            mai = 1
            limit = 2
        elif h < 35:
            mai = 1
            limit = 1 + (h % 4)
        elif h < 70:
            mai = 2
            limit = 1 + (h % 3)
        else:
            mai = 3
            limit = 2 + (h % 5)

        if setting == "dme":
            limit = max(1, limit + (1 if h % 3 == 0 else 0))

        mai_vals.append(mai)
        mue_vals.append(limit)
        if mai == 1:
            rationales.append("Anatomic/Claim Line Edit (MAI 1 - Line Edit)")
        elif mai == 2:
            rationales.append("Absolute Date of Service Edit: Policy (MAI 2)")
        else:
            rationales.append("Date of Service Edit: Clinical (MAI 3)")

    eff_date = 20261001 if quarter == "2026Q4" else (20270101 if quarter == "2027Q1" else 20200101)
    n = len(selected)
    return pl.DataFrame(
        {
            "hcpcs_code": pl.Series(selected, dtype=pl.String),
            "mue_value": pl.Series(mue_vals, dtype=pl.Int32),
            "mai": pl.Series(mai_vals, dtype=pl.Int8),
            "rationale": pl.Series(rationales, dtype=pl.String),
            "quarter": pl.Series([quarter] * n, dtype=pl.String),
            "claim_setting": pl.Series([setting] * n, dtype=pl.String),
            "cms_table_version": pl.Series([version] * n, dtype=pl.String),
            "effective_date": pl.Series([eff_date] * n, dtype=pl.Int32),
            "deletion_date": pl.Series([DELETION_SENTINEL] * n, dtype=pl.Int32),
        }
    )


def adapt_real_desynpuf(files: list[Path]) -> pl.DataFrame:
    """Adapt real CMS DE-SynPUF Carrier/Outpatient claim CSVs into canonical schema."""
    frames: list[pl.DataFrame] = []
    for f in files:
        setting = "hospital" if "outpatient" in f.name.lower() else "practitioner"
        raw = pl.read_csv(f, infer_schema_length=0, ignore_errors=True)
        hcpcs_cols = [c for c in raw.columns if c.upper().startswith("HCPCS_CD_")]
        date_col = "CLM_FROM_DT" if "CLM_FROM_DT" in raw.columns else raw.columns[2]
        bene_col = "DESYNPUF_ID" if "DESYNPUF_ID" in raw.columns else raw.columns[0]
        clm_col = "CLM_ID" if "CLM_ID" in raw.columns else raw.columns[1]
        prov_col = "PRVDR_NUM" if "PRVDR_NUM" in raw.columns else bene_col

        for line_idx, hcol in enumerate(hcpcs_cols[:13], start=1):
            sub = raw.select(
                pl.col(clm_col).fill_null("").alias("claim_id"),
                pl.lit(line_idx, dtype=pl.Int32).alias("line_num"),
                pl.col(bene_col).fill_null("").alias("beneficiary_id"),
                pl.col(prov_col).fill_null("PRV000001").alias("provider_id"),
                pl.lit(setting).alias("claim_setting"),
                pl.col(date_col)
                .fill_null("20261015")
                .str.replace_all("-", "")
                .cast(pl.Int32, strict=False)
                .fill_null(20261015)
                .alias("dos"),
                pl.col(hcol).fill_null("").str.strip_chars().str.to_uppercase().alias("hcpcs_code"),
                pl.lit("").alias("modifiers"),
                pl.lit(1, dtype=pl.Int32).alias("units"),
                pl.lit("REAL_DESYNPUF").alias("scenario_tag"),
            ).filter(pl.col("hcpcs_code").str.len_chars() > 0)
            frames.append(sub)

    out = pl.concat(frames, how="vertical")
    return out.with_columns(
        pl.when(pl.col("dos") >= 20270101)
        .then(pl.lit("2027Q1"))
        .otherwise(pl.lit("2026Q4"))
        .alias("quarter")
    )


def _load_seed_pairs(quarter: str, setting: str, limit_per_ccmi: int = 150) -> dict[int, list[tuple[str, str]]]:
    path = NCCI_OUT_ROOT / "ptp" / f"quarter={quarter}" / f"setting={setting}" / "part.parquet"
    result: dict[int, list[tuple[str, str]]] = {0: [], 1: [], 9: []}
    if not path.exists():
        return result
    eff_cutoff = 20261001 if quarter == "2026Q4" else 20270101
    df = pl.read_parquet(
        path,
        columns=["col1_code", "col2_code", "effective_date", "deletion_date", "modifier_indicator"],
    )
    active = df.filter(
        (pl.col("effective_date") <= eff_cutoff) & (pl.col("deletion_date") >= eff_cutoff)
    )
    for ccmi in (0, 1, 9):
        sub = active.filter(pl.col("modifier_indicator") == ccmi).head(limit_per_ccmi)
        if sub.height > 0:
            result[ccmi] = list(zip(sub["col1_code"].to_list(), sub["col2_code"].to_list()))
    return result


def _load_seed_mue(quarter: str, setting: str, limit_per_mai: int = 150) -> dict[int, list[tuple[str, int]]]:
    path = NCCI_OUT_ROOT / "mue" / f"quarter={quarter}" / f"setting={setting}" / "part.parquet"
    result: dict[int, list[tuple[str, int]]] = {1: [], 2: [], 3: []}
    if not path.exists():
        return result
    df = pl.read_parquet(path, columns=["hcpcs_code", "mue_value", "mai"])
    for mai in (1, 2, 3):
        sub = df.filter(pl.col("mai") == mai).head(limit_per_mai)
        if sub.height > 0:
            result[mai] = list(zip(sub["hcpcs_code"].to_list(), sub["mue_value"].to_list()))
    return result


def generate_synthetic_stream(target_lines: int = TARGET_LINES, seed: int = RANDOM_SEED) -> pl.DataFrame:
    """Generate a 1,000,000-line DE-SynPUF-schema stream seeded from real CMS PTP pairs & MUEs."""
    rng = random.Random(seed)
    ptp_seeds: dict[tuple[str, str], dict[int, list[tuple[str, str]]]] = {}
    mue_seeds: dict[tuple[str, str], dict[int, list[tuple[str, int]]]] = {}
    clean_pool: list[str] = []

    for qtr in ("2026Q4", "2027Q1"):
        for setting in ("practitioner", "hospital", "dme"):
            if setting != "dme":
                p = _load_seed_pairs(qtr, setting, limit_per_ccmi=150)
                ptp_seeds[(qtr, setting)] = p
                for pairs in p.values():
                    for c1, _c2 in pairs[:40]:
                        clean_pool.append(c1)
            m = _load_seed_mue(qtr, setting, limit_per_mai=150)
            mue_seeds[(qtr, setting)] = m
            for items in m.values():
                for code, _lim in items[:30]:
                    clean_pool.append(code)

    clean_codes = sorted(set(clean_pool)) or ["99213", "99214", "99203", "99204", "00100"]

    claim_ids: list[str] = []
    line_nums: list[int] = []
    bene_ids: list[str] = []
    prov_ids: list[str] = []
    settings: list[str] = []
    doses: list[int] = []
    quarters: list[str] = []
    codes: list[str] = []
    mods: list[str] = []
    units_list: list[int] = []
    tags: list[str] = []

    add_clm = claim_ids.append
    add_ln = line_nums.append
    add_bene = bene_ids.append
    add_prov = prov_ids.append
    add_set = settings.append
    add_dos = doses.append
    add_qtr = quarters.append
    add_code = codes.append
    add_mod = mods.append
    add_unit = units_list.append
    add_tag = tags.append

    benes = [f"BENE{i:06d}" for i in range(50_000)]
    provs = [f"PRV{i:05d}" for i in range(2_000)]
    claim_seq = 1
    n_lines = 0

    def emit(
        clm: str, ln: int, bene: str, prov: str, setting: str,
        dos: int, qtr: str, code: str, mod: str, unit: int, tag: str,
    ) -> None:
        nonlocal n_lines
        add_clm(clm)
        add_ln(ln)
        add_bene(bene)
        add_prov(prov)
        add_set(setting)
        add_dos(dos)
        add_qtr(qtr)
        add_code(code)
        add_mod(mod)
        add_unit(unit)
        add_tag(tag)
        n_lines += 1

    first_phase_cutoff = int(target_lines * 0.45)

    while n_lines < target_lines:
        # First 45%: 100% 2026Q4 (active quarter before hot reload at 400k).
        # Last 55%: mix of 2027Q1 (post-reload window) + backdated 2026Q4 claims.
        if n_lines < first_phase_cutoff:
            qtr = "2026Q4"
        else:
            qtr = "2027Q1" if rng.random() < 0.65 else "2026Q4"

        dos = rng.choice(Q4_DATES if qtr == "2026Q4" else Q1_DATES)
        sr = rng.random()
        if sr < 0.62:
            setting = "practitioner"
        elif sr < 0.92:
            setting = "hospital"
        else:
            setting = "dme"

        bene = benes[rng.randrange(50_000)]
        prov = provs[rng.randrange(2_000)]
        clm = f"CLM{claim_seq:08d}"
        claim_seq += 1

        bucket = rng.randrange(100)
        remaining = target_lines - n_lines
        if setting == "dme" and 55 <= bucket <= 88:
            bucket = 89 + (bucket % 11)

        if bucket < 55 or remaining < 2:
            code = clean_codes[rng.randrange(len(clean_codes))]
            emit(clm, 1, bene, prov, setting, dos, qtr, code, "", 1, "CLEAN")
        elif bucket < 63:
            pairs = ptp_seeds[(qtr, setting)][0]
            if pairs:
                c1, c2 = pairs[rng.randrange(len(pairs))]
                m2 = rng.choice(PREFERRED_BYPASS) if rng.random() < 0.3 else ""
                emit(clm, 1, bene, prov, setting, dos, qtr, c1, "", 1, "PTP_CCMI0_COL1")
                emit(clm, 2, bene, prov, setting, dos, qtr, c2, m2, 1, "PTP_CCMI0")
            else:
                emit(clm, 1, bene, prov, setting, dos, qtr, clean_codes[0], "", 1, "CLEAN")
        elif bucket < 71:
            pairs = ptp_seeds[(qtr, setting)][1]
            if pairs:
                c1, c2 = pairs[rng.randrange(len(pairs))]
                emit(clm, 1, bene, prov, setting, dos, qtr, c1, "", 1, "PTP_CCMI1_COL1")
                emit(clm, 2, bene, prov, setting, dos, qtr, c2, "", 1, "PTP_CCMI1_NO_MOD")
            else:
                emit(clm, 1, bene, prov, setting, dos, qtr, clean_codes[0], "", 1, "CLEAN")
        elif bucket < 79:
            pairs = ptp_seeds[(qtr, setting)][1]
            if pairs:
                c1, c2 = pairs[rng.randrange(len(pairs))]
                m2 = rng.choice(PREFERRED_BYPASS)
                emit(clm, 1, bene, prov, setting, dos, qtr, c1, "", 1, "PTP_CCMI1_COL1")
                emit(clm, 2, bene, prov, setting, dos, qtr, c2, m2, 1, "PTP_CCMI1_BYPASS")
            else:
                emit(clm, 1, bene, prov, setting, dos, qtr, clean_codes[0], "", 1, "CLEAN")
        elif bucket < 85:
            pairs = ptp_seeds[(qtr, setting)][1]
            if pairs:
                c1, c2 = pairs[rng.randrange(len(pairs))]
                m2 = rng.choice(NON_BYPASS_MODIFIERS)
                emit(clm, 1, bene, prov, setting, dos, qtr, c1, "", 1, "PTP_CCMI1_COL1")
                emit(clm, 2, bene, prov, setting, dos, qtr, c2, m2, 1, "PTP_CCMI1_NON_BYPASS")
            else:
                emit(clm, 1, bene, prov, setting, dos, qtr, clean_codes[0], "", 1, "CLEAN")
        elif bucket < 89:
            pairs = ptp_seeds[(qtr, setting)][9]
            if pairs:
                c1, c2 = pairs[rng.randrange(len(pairs))]
                emit(clm, 1, bene, prov, setting, dos, qtr, c1, "", 1, "PTP_CCMI9_COL1")
                emit(clm, 2, bene, prov, setting, dos, qtr, c2, "", 1, "PTP_CCMI9")
            else:
                emit(clm, 1, bene, prov, setting, dos, qtr, clean_codes[0], "", 1, "CLEAN")
        elif bucket < 93:
            items = mue_seeds[(qtr, setting)][1]
            code, lim = items[rng.randrange(len(items))]
            emit(clm, 1, bene, prov, setting, dos, qtr, code, "", lim + 1, "MUE_MAI1")
        elif bucket < 97:
            items = mue_seeds[(qtr, setting)][2]
            code, lim = items[rng.randrange(len(items))]
            clm2 = f"CLM{claim_seq:08d}"
            claim_seq += 1
            emit(clm, 1, bene, prov, setting, dos, qtr, code, "", max(1, lim), "MUE_MAI2_XCLAIM")
            emit(clm2, 1, bene, prov, setting, dos, qtr, code, "", 1, "MUE_MAI2_XCLAIM")
        else:
            items = mue_seeds[(qtr, setting)][3]
            code, lim = items[rng.randrange(len(items))]
            clm2 = f"CLM{claim_seq:08d}"
            claim_seq += 1
            emit(clm, 1, bene, prov, setting, dos, qtr, code, "", max(1, lim), "MUE_MAI3_XCLAIM")
            emit(clm2, 1, bene, prov, setting, dos, qtr, code, "", 2, "MUE_MAI3_XCLAIM")

    return pl.DataFrame(
        {
            "claim_id": pl.Series(claim_ids, dtype=pl.String),
            "line_num": pl.Series(line_nums, dtype=pl.Int32),
            "beneficiary_id": pl.Series(bene_ids, dtype=pl.String),
            "provider_id": pl.Series(prov_ids, dtype=pl.String),
            "claim_setting": pl.Series(settings, dtype=pl.String),
            "dos": pl.Series(doses, dtype=pl.Int32),
            "quarter": pl.Series(quarters, dtype=pl.String),
            "hcpcs_code": pl.Series(codes, dtype=pl.String),
            "modifiers": pl.Series(mods, dtype=pl.String),
            "units": pl.Series(units_list, dtype=pl.Int32),
            "scenario_tag": pl.Series(tags, dtype=pl.String),
        }
    )


def main() -> int:
    t0 = time.perf_counter()
    search_dirs = [d for d in (DOCS_DIR, RAW_DIR) if d.exists()]

    grouped_ptp: dict[tuple[str, str, str], list[Path]] = defaultdict(list)
    real_mue_files: list[Path] = []
    real_desynpuf_files: list[Path] = []
    skipped_html: list[str] = []
    skipped_archives = 0
    discovered_versions: dict[str, str] = {}
    present_chunks: set[tuple[str, str, int]] = set()

    for base in search_dirs:
        for path in sorted(base.iterdir()):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            if ext in {".zip", ".xlsx"}:
                skipped_archives += 1
                continue
            if ext not in {".txt", ".csv"}:
                continue
            if _is_html_file(path):
                skipped_html.append(path.name)
                continue

            low = path.name.lower()
            if "mue" in low:
                real_mue_files.append(path)
                continue
            if ("carrier_claims" in low or "outpatient_claims" in low) and ext == ".csv":
                real_desynpuf_files.append(path)
                continue

            m = PTP_PATTERN.match(path.name)
            if m:
                prefix, version, chunk_s, _ext = m.groups()
                setting = PREFIX_TO_SETTING[prefix.lower()]
                ver_l = version.lower()
                quarter = resolve_version_to_quarter(ver_l)
                discovered_versions[ver_l] = quarter
                present_chunks.add((setting, ver_l, int(chunk_s)))
                grouped_ptp[(quarter, setting, ver_l)].append(path)

    if not grouped_ptp:
        print("ERROR: No valid CMS PTP .txt/.TXT/.csv files found in docs/ or data/raw/", file=sys.stderr)
        return 1

    missing_ptp = [
        f"{'ccipra' if s == 'practitioner' else 'ccioph'}-{v}-f{c}.txt"
        for (s, v), chunks in sorted(EXPECTED_CHUNKS.items())
        for c in chunks
        if (s, v, c) not in present_chunks
    ]

    print("=" * 72)
    print("CMS NCCI DATA INVENTORY")
    print("=" * 72)
    print(f"Discovered versions: {dict(sorted(discovered_versions.items()))}")
    print(f"Skipped archives (.zip/.xlsx): {skipped_archives} | Skipped HTML: {len(skipped_html)}")
    print(f"Missing expected PTP chunks ({len(missing_ptp)}): {', '.join(missing_ptp) or 'none'}")
    print(f"Real MUE files: {len(real_mue_files)} | Real DE-SynPUF CSVs: {len(real_desynpuf_files)}")
    print("=" * 72)

    ptp_out_root = NCCI_OUT_ROOT / "ptp"
    mue_out_root = NCCI_OUT_ROOT / "mue"
    ptp_out_root.mkdir(parents=True, exist_ok=True)
    mue_out_root.mkdir(parents=True, exist_ok=True)
    CLAIMS_OUT_ROOT.mkdir(parents=True, exist_ok=True)

    ncci_manifest: dict[str, Any] = {
        "discovered_versions": dict(sorted(discovered_versions.items())),
        "missing_ptp_files": missing_ptp,
        "skipped_html": skipped_html,
        "ptp_partitions": [],
        "mue_partitions": [],
        "mue_source": "real" if real_mue_files else "synthetic_ncci_aligned",
        "quarters": sorted({q for q, _, _ in grouped_ptp}),
    }

    codes_by_quarter: dict[str, set[str]] = defaultdict(set)
    all_codes: set[str] = set()

    for (quarter, setting, version), files in sorted(grouped_ptp.items()):
        dfs: list[pl.DataFrame] = []
        for f in sorted(files):
            df = parse_ptp_file(f, quarter, setting, version)
            print(f"  PTP {f.name} -> {quarter}/{setting} ({df.height:,} rows)")
            dfs.append(df)

        combined = pl.concat(dfs, how="vertical")
        c1 = set(combined["col1_code"].unique().to_list())
        c2 = set(combined["col2_code"].unique().to_list())
        codes_by_quarter[quarter].update(c1 | c2)
        all_codes.update(c1 | c2)

        part_dir = ptp_out_root / f"quarter={quarter}" / f"setting={setting}"
        part_dir.mkdir(parents=True, exist_ok=True)
        out_path = part_dir / "part.parquet"
        combined.write_parquet(out_path, compression="zstd")
        open_active = combined.filter(pl.col("deletion_date") == DELETION_SENTINEL).height
        ncci_manifest["ptp_partitions"].append(
            {
                "quarter": quarter,
                "setting": setting,
                "cms_table_version": version,
                "source_files": [f.name for f in sorted(files)],
                "path": str(out_path.relative_to(ROOT)).replace("\\", "/"),
                "row_count": combined.height,
                "open_active_rows": open_active,
            }
        )

    # MUE tables
    if real_mue_files:
        for f in real_mue_files:
            df = parse_real_mue_file(f)
            qtr = str(df["quarter"][0])
            setting = str(df["claim_setting"][0])
            part_dir = mue_out_root / f"quarter={qtr}" / f"setting={setting}"
            part_dir.mkdir(parents=True, exist_ok=True)
            out_path = part_dir / "part.parquet"
            df.write_parquet(out_path, compression="zstd")
            ncci_manifest["mue_partitions"].append(
                {
                    "quarter": qtr,
                    "setting": setting,
                    "source": "real",
                    "path": str(out_path.relative_to(ROOT)).replace("\\", "/"),
                    "row_count": df.height,
                }
            )
    else:
        for q_idx, quarter in enumerate(sorted(codes_by_quarter)):
            seed_codes = sorted(codes_by_quarter[quarter] or all_codes)
            for s_idx, setting in enumerate(("practitioner", "hospital", "dme")):
                version = f"mue-syn-{quarter.lower()}-{setting[:3]}"
                df = synthesize_mue_table(
                    seed_codes, quarter=quarter, setting=setting,
                    version=version, seed_offset=q_idx * 10 + s_idx,
                )
                part_dir = mue_out_root / f"quarter={quarter}" / f"setting={setting}"
                part_dir.mkdir(parents=True, exist_ok=True)
                out_path = part_dir / "part.parquet"
                df.write_parquet(out_path, compression="zstd")
                mai_counts = {str(r["mai"]): r["len"] for r in df.group_by("mai").len().sort("mai").to_dicts()}
                ncci_manifest["mue_partitions"].append(
                    {
                        "quarter": quarter,
                        "setting": setting,
                        "source": "synthetic_ncci_aligned",
                        "cms_table_version": version,
                        "path": str(out_path.relative_to(ROOT)).replace("\\", "/"),
                        "row_count": df.height,
                        "mai_breakdown": mai_counts,
                    }
                )
                print(f"  MUE synthetic {quarter}/{setting} ({df.height:,} rows, MAI={mai_counts})")

    ncci_manifest["unique_codes_loaded"] = len(all_codes)
    (NCCI_OUT_ROOT / "manifest.json").write_text(json.dumps(ncci_manifest, indent=2), encoding="utf-8")

    # Claims stream (1M lines)
    t_clm = time.perf_counter()
    if real_desynpuf_files:
        source_mode = "real_desynpuf"
        claims_df = adapt_real_desynpuf(real_desynpuf_files)
    else:
        source_mode = "synthetic_desynpuf_schema"
        print(f"\nGenerating {TARGET_LINES:,}-line synthetic DE-SynPUF-schema stream (seed={RANDOM_SEED})...")
        claims_df = generate_synthetic_stream(TARGET_LINES, seed=RANDOM_SEED)

    claims_path = CLAIMS_OUT_ROOT / "claims_1000k.parquet"
    claims_df.write_parquet(claims_path, compression="zstd")

    q_counts = {r["quarter"]: r["len"] for r in claims_df.group_by("quarter").len().sort("quarter").to_dicts()}
    s_counts = {r["claim_setting"]: r["len"] for r in claims_df.group_by("claim_setting").len().sort("claim_setting").to_dicts()}
    t_counts = {r["scenario_tag"]: r["len"] for r in claims_df.group_by("scenario_tag").len().sort("scenario_tag").to_dicts()}

    desynpuf_manifest: dict[str, Any] = {
        "source_mode": source_mode,
        "seed": RANDOM_SEED if source_mode != "real_desynpuf" else None,
        "path": str(claims_path.relative_to(ROOT)).replace("\\", "/"),
        "row_count": claims_df.height,
        "unique_claims": claims_df["claim_id"].n_unique(),
        "unique_beneficiaries": claims_df["beneficiary_id"].n_unique(),
        "unique_hcpcs_codes": claims_df["hcpcs_code"].n_unique(),
        "quarter_breakdown": q_counts,
        "setting_breakdown": s_counts,
        "scenario_breakdown": t_counts,
        "schema": {k: str(v) for k, v in claims_df.schema.items()},
        "elapsed_s": round(time.perf_counter() - t_clm, 2),
        "total_prepare_elapsed_s": round(time.perf_counter() - t0, 2),
    }
    manifest_out = PROCESSED_ROOT / "desynpuf_adaptation_manifest.json"
    manifest_out.write_text(json.dumps(desynpuf_manifest, indent=2), encoding="utf-8")

    print(f"Wrote {claims_path} ({claims_df.height:,} lines) in {desynpuf_manifest['elapsed_s']}s")
    print(f"  Quarters: {q_counts}")
    print(f"  Settings: {s_counts}")
    print(f"  Manifest: {manifest_out}")
    print(f"Total prepare_data.py elapsed: {desynpuf_manifest['total_prepare_elapsed_s']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
