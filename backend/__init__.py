"""Sample backend package (legacy, refactor target).

Public interfaces that must stay stable across the refactor:

- config: load_config(path=None) -> dict, get(cfg, key, default=None)
- auth: hash_password, verify_password, authenticate, current_user
"""

from . import auth, config

__all__ = ["auth", "config"]
