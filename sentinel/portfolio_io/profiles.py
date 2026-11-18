"""Perfis de alocação: `sentinel profile set` muda `active_profile` em policy.yaml."""

from __future__ import annotations

import re

from sentinel import data


def set_profile(name: str) -> str:
    policy = data.load_policy()
    if name not in policy.profiles:
        raise ValueError(f"Perfil desconhecido: {name}. Opções: {', '.join(policy.profiles)}")
    path = data.policy_path()
    text = path.read_text()
    text = re.sub(r"^active_profile:.*$", f"active_profile: {name}", text, count=1, flags=re.M)
    path.write_text(text)
    return name
