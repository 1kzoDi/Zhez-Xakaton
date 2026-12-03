"""Kazakhstan GRNZ (СТ РК 986-2012 / 986-2022 & 1993 legacy) normalizer and validator.

Authoritative standard reference:
- СТ РК 986 (2012 / 2022 editions): Road vehicles. State registration license plates.
- Valid modern 2-digit region codes: 01 through 20
  (01 Astana, 02 Almaty, 03..17 regions/Shymkent, 18 Abai, 19 Zhetysu, 20 Ulytau/Zhezkazgan).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Valid modern 2-digit Kazakhstan region codes (СТ РК 986 + 2022 administrative reform)
VALID_KZ_REGIONS: frozenset[str] = frozenset(f"{i:02d}" for i in range(1, 21))

# Cyrillic homoglyphs occasionally returned by OCR engines -> Latin equivalents
CYRILLIC_TO_LATIN: dict[str, str] = {
    "А": "A",
    "В": "B",
    "Е": "E",
    "К": "K",
    "М": "M",
    "Н": "H",
    "О": "O",
    "Р": "P",
    "С": "C",
    "Т": "T",
    "У": "Y",
    "Х": "X",
}

# Region letters used in legacy 1993-2012 Kazakhstan plates
LEGACY_REGION_LETTERS: frozenset[str] = frozenset(
    "ABCEFHIKLMNOPRSTUVXZ"
)


@dataclass(frozen=True, slots=True)
class NormalizedPlate:
    """Result of normalizing and validating a Kazakhstan GRNZ string."""

    normalized: str | None
    plate_format: str | None
    is_valid_kz: bool
    cleaned_compact: str


def clean_plate_text(raw_text: str) -> str:
    """Uppercase, transliterate Cyrillic homoglyphs, strip non-alphanumerics, and drop leading KZ badge."""
    if not raw_text:
        return ""
    upper = raw_text.upper().strip()
    mapped = "".join(CYRILLIC_TO_LATIN.get(ch, ch) for ch in upper)
    # Keep only ASCII letters and digits
    compact = re.sub(r"[^A-Z0-9]", "", mapped)
    # Strip leading 'KZ' country badge if followed by a full plate candidate (length >= 6)
    if compact.startswith("KZ") and len(compact) >= 8:
        compact = compact[2:]
    return compact


# Ordered format definitions: (format_name, regex, formatter, requires_valid_region_group)
_KZ_PATTERNS: list[tuple[str, re.Pattern[str], str, int | None]] = [
    # 1. Modern 2012+ Individuals (Тип 1 / 1А): 3 digits + 3 letters + 2-digit region (e.g. 123 ABC 20)
    (
        "kz_individual_2012",
        re.compile(r"^(\d{3})([A-Z]{3})(\d{2})$"),
        "{0} {1} {2}",
        3,
    ),
    # 2. Modern 2012+ Police / МВД (Тип 1С / 2С): 3 digits + KP + 2-digit region (e.g. 123 KP 01)
    (
        "kz_police_2012",
        re.compile(r"^(\d{2,3})(KP)(\d{2})$"),
        "{0} {1} {2}",
        3,
    ),
    # 3. Modern 2012+ Legal Entities (Тип 1 / 2): 3 digits + 2 letters + 2-digit region (e.g. 123 AB 01)
    (
        "kz_legal_entity_2012",
        re.compile(r"^(\d{3})([A-Z]{2})(\d{2})$"),
        "{0} {1} {2}",
        3,
    ),
    # 4. Modern 2012+ Trailers (Тип 5 / 5А): 4 digits + 2 letters + 2-digit region (e.g. 1234 AB 09)
    (
        "kz_trailer_2012",
        re.compile(r"^(\d{4})([A-Z]{2})(\d{2})$"),
        "{0} {1} {2}",
        3,
    ),
    # 5. Modern 2012+ Motorcycles (Тип 3): 2 digits + 2 letters + 2-digit region (e.g. 12 AB 02)
    (
        "kz_motorcycle_2012",
        re.compile(r"^(\d{2})([A-Z]{2})(\d{2})$"),
        "{0} {1} {2}",
        3,
    ),
    # 6. Diplomatic Red (D / T): D 123 456 or T 123 456
    (
        "kz_diplomatic_dt",
        re.compile(r"^([DT])(\d{3})(\d{3})$"),
        "{0} {1} {2}",
        None,
    ),
    # 7. Diplomatic Head of Mission (CMD): CMD 01 or CMD 001
    (
        "kz_diplomatic_cmd",
        re.compile(r"^(CMD)(\d{2,3})$"),
        "{0} {1}",
        None,
    ),
    # 8. Foreign Missions / Investors Yellow (H / F / M / HC)
    (
        "kz_foreign_yellow",
        re.compile(r"^(HC|[HFM])(\d{4,6})$"),
        "{0} {1}",
        None,
    ),
    # 9. Transit (Тип 7): 01 1234 T or T 1234 01
    (
        "kz_transit_prefix_region",
        re.compile(r"^(\d{2})(\d{4})(T)$"),
        "{0} {1} {2}",
        1,
    ),
    (
        "kz_transit_prefix_t",
        re.compile(r"^(T)(\d{4})(\d{2})$"),
        "{0} {1} {2}",
        3,
    ),
    # 10. Legacy 1993-2012 Individuals: A 123 BCD
    (
        "kz_legacy_1993_individual",
        re.compile(r"^([A-Z])(\d{3})([A-Z]{3})$"),
        "{0} {1} {2}",
        None,
    ),
    # 11. Legacy 1993-2012 Legal Entities: A 123 BC
    (
        "kz_legacy_1993_legal",
        re.compile(r"^([A-Z])(\d{3})([A-Z]{2})$"),
        "{0} {1} {2}",
        None,
    ),
]


def normalize_kz_plate(raw_text: str) -> NormalizedPlate:
    """Normalize case/spaces and match against known Kazakhstan GRNZ formats.

    Does NOT guess or mutate ambiguous characters (e.g. O<->0, I<->1) to avoid
    fabricating license plate numbers from low-quality OCR.
    """
    compact = clean_plate_text(raw_text)
    if not compact:
        return NormalizedPlate(normalized=None, plate_format=None, is_valid_kz=False, cleaned_compact="")

    # Disambiguate spaced transit format `T NNNN RR` vs diplomatic `T NNN NNN`
    upper_raw = "".join(CYRILLIC_TO_LATIN.get(ch, ch) for ch in raw_text.upper().strip())
    transit_t_match = re.match(r"^(?:KZ[\s-]+)?T[\s-]+(\d{4})[\s-]+(\d{2})$", upper_raw)
    if transit_t_match and transit_t_match.group(2) in VALID_KZ_REGIONS:
        return NormalizedPlate(
            normalized=f"T {transit_t_match.group(1)} {transit_t_match.group(2)}",
            plate_format="kz_transit_prefix_t",
            is_valid_kz=True,
            cleaned_compact=compact,
        )

    for fmt_name, pattern, template, region_group in _KZ_PATTERNS:
        match = pattern.match(compact)
        if not match:
            continue
        if region_group is not None:
            region_code = match.group(region_group)
            if region_code not in VALID_KZ_REGIONS:
                continue
        if fmt_name.startswith("kz_legacy_1993") and match.group(1) not in LEGACY_REGION_LETTERS:
            continue
        formatted = template.format(*match.groups())
        return NormalizedPlate(
            normalized=formatted,
            plate_format=fmt_name,
            is_valid_kz=True,
            cleaned_compact=compact,
        )

    return NormalizedPlate(
        normalized=None,
        plate_format=None,
        is_valid_kz=False,
        cleaned_compact=compact,
    )
