"""Conversão cambial para CHF."""

from __future__ import annotations


def to_chf(amount: float, currency: str, fx: dict[str, float]) -> float:
    if currency not in fx:
        raise ValueError(f"Sem taxa de câmbio para {currency}")
    return amount * fx[currency]
