"""Chave de idempotência de cada perna: sha256(proposal_id, proposal_hash, leg_index)."""

from __future__ import annotations

import hashlib


def leg_key(proposal_id: str, proposal_hash: str, leg_index: int) -> str:
    return hashlib.sha256(f"{proposal_id}|{proposal_hash}|{leg_index}".encode()).hexdigest()[:32]
