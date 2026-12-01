from contextlib import closing
from functools import cache
from pathlib import Path
import re
import sqlite3
import csv

import phonenumbers as pn

from .rules import generic_phone_number, russian_area_code, nearby_operator_name
from .extractors import regex_extractor, greedy_extractor, russian_greedy_extractor
from .negative_extractors import NEGATIVE_EXTRACTORS
from .negative_extractors import EXTRACTOR_FUNCTIONS as NEGATIVE_EXTRACTOR_FUNCTIONS
from .corner_cases import NEW_EXTRACTORS, NEW_RULES
from .corner_cases import EXTRACTOR_FUNCTIONS as EXTRA_EXTRACTOR_FUNCTIONS
from .corner_cases import RULE_FUNCTIONS as EXTRA_RULE_FUNCTIONS


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "rules.sqlite3"
RU_GREED_EXTRACTORS = [("EXRU02", "russian_greedy_extractor", "EXRU02 - RU Greed", "+")]
RU_PLUS_FALLBACK = ("EXRU03", "ru_plus_fallback", "EXRU03 - Stray plus on RU national number", "+")


@cache
def initialize_database() -> None:
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS evaluation_rules (
                code TEXT NOT NULL PRIMARY KEY CHECK (length(code) = 5),
                rule_name TEXT NOT NULL,
                function_name TEXT NOT NULL
            )
        """)
        columns = connection.execute("PRAGMA table_info(evaluation_rules)").fetchall()
        if any(column[1] == "rank" for column in columns):
            connection.execute("ALTER TABLE evaluation_rules DROP COLUMN rank")
        connection.execute("""
            INSERT INTO evaluation_rules (code, rule_name, function_name)
            VALUES (?, ?, ?)
            ON CONFLICT(code) DO NOTHING
        """, ("GEN01", "Generic phone number", "generic_phone_number"))
        seed_area_codes = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'area_codes'"
        ).fetchone() is None
        connection.execute("""
            CREATE TABLE IF NOT EXISTS area_codes (
                areacode_name TEXT NOT NULL,
                number_from INTEGER NOT NULL CHECK (
                    typeof(number_from) = 'integer'
                    AND number_from BETWEEN 70000000000 AND 79999999999
                ),
                number_to INTEGER NOT NULL CHECK (
                    typeof(number_to) = 'integer'
                    AND number_to BETWEEN number_from AND 79999999999
                ),
                validity INTEGER NOT NULL CHECK (validity IN (0, 1)),
                technical_name TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (number_from, number_to)
            )
        """)
        with (BASE_DIR / "area_codes.csv").open(encoding="utf-8", newline="") as source:
            seed_rows = list(csv.DictReader(source))
        area_columns = {row[1] for row in connection.execute("PRAGMA table_info(area_codes)")}
        if "technical_name" not in area_columns:
            connection.execute("ALTER TABLE area_codes ADD COLUMN technical_name TEXT NOT NULL DEFAULT ''")
            labels = {(int(row["number_from"]), int(row["number_to"])):
                      (row["areacode_name"], row["technical_name"]) for row in seed_rows}
            for name, low, high in connection.execute(
                "SELECT areacode_name, number_from, number_to FROM area_codes"
            ).fetchall():
                short_name, technical_name = labels.get(
                    (low, high), (name, f"RU_RANGE_{low}_{high}")
                )
                connection.execute(
                    "UPDATE area_codes SET areacode_name=?, technical_name=? "
                    "WHERE number_from=? AND number_to=?",
                    (short_name, technical_name, low, high),
                )
        if seed_area_codes:
            connection.executemany(
                "INSERT INTO area_codes (areacode_name, number_from, number_to, validity, technical_name) "
                "VALUES (?, ?, ?, ?, ?)",
                [(row["areacode_name"], int(row["number_from"]),
                  int(row["number_to"]), int(row["validity"]), row["technical_name"])
                 for row in seed_rows],
            )
        connection.execute("""
            INSERT INTO evaluation_rules (code, rule_name, function_name)
            VALUES (?, ?, ?) ON CONFLICT(code) DO NOTHING
        """, ("RU001", "Russian area code", "russian_area_code"))
        # Versioned data update: do not restore deletions or reset validity on restart.
        if connection.execute("PRAGMA user_version").fetchone()[0] < 1:
            additions = [row for row in seed_rows if row["technical_name"] == "RU_REGION_484"
                         or row["technical_name"].startswith("RU_OPERATOR_MEGAFON_")]
            connection.executemany(
                "INSERT INTO area_codes (areacode_name, number_from, number_to, validity, technical_name) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(number_from, number_to) DO NOTHING",
                [(row["areacode_name"], int(row["number_from"]), int(row["number_to"]),
                  int(row["validity"]), row["technical_name"]) for row in additions],
            )
            connection.execute("PRAGMA user_version = 1")
        connection.execute("""
            INSERT INTO evaluation_rules (code, rule_name, function_name)
            VALUES (?, ?, ?) ON CONFLICT(code) DO NOTHING
        """, ("RU002", "Nearby operator name", "nearby_operator_name"))
        connection.execute("""
            CREATE TABLE IF NOT EXISTS extractors (
                tech_name TEXT NOT NULL PRIMARY KEY,
                function_name TEXT NOT NULL,
                long_name TEXT NOT NULL,
                sign TEXT NOT NULL DEFAULT '+' CHECK (sign IN ('+', '-')),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
            )
        """)
        extractor_columns = {row[1] for row in connection.execute("PRAGMA table_info(extractors)")}
        if "sign" not in extractor_columns:
            connection.execute("ALTER TABLE extractors ADD COLUMN sign TEXT NOT NULL DEFAULT '+' CHECK (sign IN ('+', '-'))")
        migrate_active = "active" not in extractor_columns
        if migrate_active:
            connection.execute("ALTER TABLE extractors ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))")
        connection.executemany(
            "INSERT INTO extractors (tech_name, function_name, long_name, active) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(tech_name) DO NOTHING",
            [("EX01", "regex_extractor", "EX01 - Regex", 1),
             ("EX02", "greedy_extractor", "EX02 - Greed", 0)],
        )

        connection.executemany(
            "INSERT INTO extractors (tech_name, function_name, long_name, sign) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(tech_name) DO NOTHING", NEW_EXTRACTORS + NEGATIVE_EXTRACTORS + RU_GREED_EXTRACTORS + [RU_PLUS_FALLBACK],
        )
        if migrate_active:
            connection.execute("UPDATE extractors SET active = CASE WHEN tech_name = 'EX02' THEN 0 ELSE 1 END")
        connection.executemany(
            "INSERT INTO evaluation_rules (code, rule_name, function_name) VALUES (?, ?, ?) "
            "ON CONFLICT(code) DO NOTHING", NEW_RULES,
        )


RULE_FUNCTIONS = {
    **EXTRA_RULE_FUNCTIONS,
    "generic_phone_number": generic_phone_number,
    "russian_area_code": russian_area_code,
    "nearby_operator_name": nearby_operator_name,
}


def _validated_number(number: str) -> str | None:
    try:
        phone = pn.parse(number, "RU")
    except pn.NumberParseException:
        return None
    if not pn.is_valid_number(phone):
        return None
    return pn.format_number(phone, pn.PhoneNumberFormat.E164)


def ru_plus_fallback(text: str) -> list[dict]:
    candidates = []
    offset = 0
    for line in text.splitlines(keepends=True):
        raw = line.strip()
        if re.fullmatch(r"\+9[0-9]{9}", raw) and _validated_number(raw) is None:
            start = offset + line.index(raw)
            candidates.append({"matched": raw, "number": raw[1:], "start": start, "end": start + len(raw)})
        offset += len(line)
    return candidates


EXTRACTOR_FUNCTIONS = {
    **NEGATIVE_EXTRACTOR_FUNCTIONS,
    **EXTRA_EXTRACTOR_FUNCTIONS,
    "regex_extractor": regex_extractor,
    "greedy_extractor": greedy_extractor,
    "russian_greedy_extractor": russian_greedy_extractor,
    "ru_plus_fallback": ru_plus_fallback,
}


def evaluate_text(text: str) -> dict:
    """Return unique valid E.164 numbers, extractor candidates and their rule scores."""
    initialize_database()
    results = []
    extracted = []
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        rules = connection.execute(
            "SELECT code, rule_name, function_name FROM evaluation_rules ORDER BY rowid"
        ).fetchall()
        extractors = connection.execute(
            "SELECT tech_name, function_name, long_name, sign FROM extractors WHERE active = 1 "
            "ORDER BY (tech_name = ?), rowid", (RU_PLUS_FALLBACK[0],)
        ).fetchall()
        excluded = [(span["start"], span["end"]) for _, function_name, _, sign in extractors
                    if sign == "-" for span in EXTRACTOR_FUNCTIONS[function_name](text)]
        for tech_name, function_name, long_name, sign in extractors:
            if sign == "-" or (tech_name == RU_PLUS_FALLBACK[0] and extracted):
                continue
            spans = EXTRACTOR_FUNCTIONS[function_name](text)
            candidates = [candidate for candidate in spans if not any(
                candidate["start"] < end and start < candidate["end"] for start, end in excluded)]
            for candidate in candidates:
                number = _validated_number(candidate["number"])
                if number is None:
                    continue
                # Score the original notation, even when the public number is canonical.
                metadata = {**candidate, "number": number, "extractor": tech_name, "extractor_name": long_name}
                extracted.append(metadata)
                for code, rule_name, rule_function in rules:
                    evaluation = RULE_FUNCTIONS[rule_function](candidate, text, connection, candidates)
                    results.append({**metadata, "code": code, "rule_name": rule_name, **evaluation})
    best = max(results, key=lambda row: row["rank"], default=None)
    numbers = list(dict.fromkeys(candidate["number"] for candidate in extracted))
    return {"normalized": best["number"] if best else "", "numbers": numbers, "candidates": extracted,
            "results": results, "extractor_count": len(extractors), "rule_count": len(rules)}
