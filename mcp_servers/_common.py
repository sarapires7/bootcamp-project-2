"""Common base of the MCP servers: context (simulated date, scenario), faults and structured errors."""

from __future__ import annotations

import functools
import os
from datetime import date

from sentinel import faults
from sentinel.data import DataError


def scenario() -> str:
    return os.environ.get("SENTINEL_SCENARIO", "base")


def today() -> date:
    return date.fromisoformat(os.environ["SENTINEL_DATE"])


def error(code: str, message: str, retryable: bool = False) -> dict:
    return {"error_code": code, "message": message, "retryable": retryable}


def guarded(fn):
    """Applies per-tool faults and turns exceptions into structured errors {error_code, message, retryable}."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        err = faults.tool_error(scenario(), fn.__name__)
        if err:
            return err
        try:
            return fn(*args, **kwargs)
        except DataError as exc:
            return exc.error
        except (ValueError, KeyError) as exc:
            return error("invalid_input", str(exc), False)

    return wrapper
