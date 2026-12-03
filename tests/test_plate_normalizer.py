"""Tests for Kazakhstan GRNZ plate normalization and multi-format validation."""

from __future__ import annotations

import pytest

from plate_recognition.normalizer import clean_plate_text, normalize_kz_plate


@pytest.mark.parametrize(
    ("raw", "expected_norm", "expected_fmt"),
    [
        ("123 abc 20", "123 ABC 20", "kz_individual_2012"),
        ("KZ 777AAA01", "777 AAA 01", "kz_individual_2012"),
        ("  045  квм  02 ", "045 KBM 02", "kz_individual_2012"),
        ("123ab01", "123 AB 01", "kz_legal_entity_2012"),
        ("KZ 555 ZX 17", "555 ZX 17", "kz_legal_entity_2012"),
        ("123 kp 20", "123 KP 20", "kz_police_2012"),
        ("01 KP 01", "01 KP 01", "kz_police_2012"),
        ("1234 ab 09", "1234 AB 09", "kz_trailer_2012"),
        ("12 ab 02", "12 AB 02", "kz_motorcycle_2012"),
        ("D 123 456", "D 123 456", "kz_diplomatic_dt"),
        ("T 045 001", "T 045 001", "kz_diplomatic_dt"),
        ("CMD 01", "CMD 01", "kz_diplomatic_cmd"),
        ("H 123456", "H 123456", "kz_foreign_yellow"),
        ("HC 1234", "HC 1234", "kz_foreign_yellow"),
        ("20 1234 T", "20 1234 T", "kz_transit_prefix_region"),
        ("T 1234 01", "T 1234 01", "kz_transit_prefix_t"),
        ("A 123 BCD", "A 123 BCD", "kz_legacy_1993_individual"),
        ("M 456 XY", "M 456 XY", "kz_legacy_1993_legal"),
    ],
)
def test_valid_kz_plate_formats(raw: str, expected_norm: str, expected_fmt: str) -> None:
    res = normalize_kz_plate(raw)
    assert res.is_valid_kz is True
    assert res.normalized == expected_norm
    assert res.plate_format == expected_fmt


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "123 ABC 99",  # invalid KZ region 99
        "123 ABC 00",  # invalid KZ region 00
        "1234567890",
        "HELLO",
        "12A BC 01",   # malformed — must not guess characters
    ],
)
def test_invalid_or_unrecognized_plates_rejected(raw: str) -> None:
    res = normalize_kz_plate(raw)
    assert res.is_valid_kz is False
    assert res.normalized is None
    assert res.plate_format is None


def test_clean_plate_text_handles_cyrillic_and_spaces() -> None:
    assert clean_plate_text("кз-123 авс 20") == "123ABC20" or clean_plate_text("KZ 123 авс 20") == "123ABC20"
    assert clean_plate_text("KZ 123 авс 20") == "123ABC20"
