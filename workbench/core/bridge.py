# -*- coding: utf-8 -*-
"""Thin compatibility bridge for engine.* commands.

Execution is delegated to an optional, explicitly registered EngineProvider.
The base workbench contains no private upstream URL, token scraping, or hidden
legacy-service dependency. Missing providers return UNKNOWN, never fake READY.
"""
READ_TIMEOUT = 30.0
WRITE_TIMEOUT = 120.0

_GET_OPS = frozenset(("list", "get"))
_WRITE_OPS = frozenset(("flow", "regen", "variants", "adjust", "submit"))
_VALID_OPS = _GET_OPS | _WRITE_OPS


def call(op, args=None, timeout=None):
    """Call a registered EngineProvider using the stable engine.* operation set."""
    if op not in _VALID_OPS:
        return {"ok": False, "status": "UNKNOWN", "data": {}, "error": "unsupported engine op: %s" % op}
    if timeout is None:
        timeout = WRITE_TIMEOUT if op in _WRITE_OPS else READ_TIMEOUT
    from core import engine_provider
    return engine_provider.call(op, args, timeout=timeout)
