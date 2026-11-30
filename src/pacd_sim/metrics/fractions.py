"""Fractions retain their named unit and the observed denominator."""

from typing import TypedDict


class Fraction(TypedDict):
    numerator: int
    denominator: int
    unit: str
    value: float | None


def fraction(numerator: int, denominator: int, unit: str) -> Fraction:
    return Fraction(
        numerator=numerator,
        denominator=denominator,
        unit=unit,
        value=numerator / denominator if denominator else None,
    )
