# -*- coding: utf-8 -*-
"""Public recommendation matrix provider with atomic version-aware hot reload.

Only curated recommendation templates are shipped. Raw benchmark measurements and
internal GPU ranking inputs must remain on the maintainer/server side.
"""
import copy
import hashlib
import json
import threading
from pathlib import Path

from core import paths

_LOCK = threading.RLock()
_PROVIDER = None


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def template_hash(template):
    return hashlib.sha256(_canonical(template)).hexdigest()


class LocalFileMatrixProvider:
    provider_id = "local-public-matrix"

    def __init__(self, bundled_path=None):
        self.bundled_path = Path(bundled_path or (paths.PRODUCT_ROOT / "data" / "public-matrix.json"))
        self._lock = threading.RLock()
        self._signature = None
        self._entries = []
        self._version = "builtin"
        self._error = ""

    def _source(self):
        from core import data_updates
        path = data_updates.resolve_data_file("matrix/catalog.json", self.bundled_path)
        return Path(path) if path else self.bundled_path

    def _reload(self):
        path = self._source()
        try:
            from core import data_updates
            version = data_updates.active_data_version()
            payload = path.read_bytes()
            signature = (str(path), hashlib.sha256(payload).hexdigest(), version)
            with self._lock:
                if signature == self._signature:
                    return
            document = json.loads(payload.decode("utf-8"))
            if (not isinstance(document, dict) or document.get("schema_version") != "1.0"
                    or not isinstance(document.get("entries"), list)):
                raise ValueError("matrix catalog schema is invalid")
            entries = []
            seen = set()
            allowed_row = {"gpu_id", "precision_tier", "verified", "template_hash", "template",
                           "display_name", "quality_tier", "evidence_grade", "task_types"}
            required_template = {"verified", "model", "lora", "steps", "cfg", "sampler",
                                 "scheduler", "size", "perf", "gpu_requirement", "chains",
                                 "required_chains", "symlink_map", "overlay_rule", "runtime"}
            for row in document["entries"]:
                if (not isinstance(row, dict) or row.get("verified") is not True
                        or set(row) - allowed_row):
                    raise ValueError("matrix row is not verified or contains non-public fields")
                gpu_id, precision = row.get("gpu_id"), row.get("precision_tier")
                template = row.get("template")
                if (not isinstance(template, dict) or set(template) != required_template
                        or template.get("verified") is not True):
                    raise ValueError("matrix template contains missing or non-public fields")
                from core import data_updates
                data_updates._reject_private_matrix_fields(template)
                if row.get("evidence_grade", "PUBLIC_RECOMMENDATION") not in (
                        "PUBLIC_RECOMMENDATION", "PUBLIC_SPECIFICATION"):
                    raise ValueError("matrix evidence grade is not public")
                if (not isinstance(template.get("perf"), str)
                        or not isinstance(template.get("gpu_requirement"), str)
                        or not isinstance(template.get("chains"), dict)
                        or not isinstance(template.get("required_chains"), list)
                        or not isinstance(template.get("symlink_map"), dict)
                        or not isinstance(template.get("overlay_rule"), dict)
                        or not isinstance(template.get("runtime"), dict)):
                    raise ValueError("matrix template has invalid operational fields")
                if not isinstance(gpu_id, str) or not gpu_id or not isinstance(precision, str) or not precision:
                    raise ValueError("matrix row key is invalid")
                quality_tier = row.get("quality_tier", "UNKNOWN")
                if quality_tier not in ("Q1", "Q2", "Q3", "Q4", "Q5", "UNKNOWN"):
                    raise ValueError("matrix quality tier is invalid")
                task_types = row.get("task_types", [])
                if (not isinstance(task_types, list)
                        or any(item not in ("image", "video", "audio", "3d", "other") for item in task_types)):
                    raise ValueError("matrix task_types is invalid")
                if not isinstance(template, dict) or row.get("template_hash") != template_hash(template):
                    raise ValueError("matrix template hash mismatch")
                key = (gpu_id, precision)
                if key in seen:
                    raise ValueError("duplicate GPU/precision matrix row")
                seen.add(key)
                entries.append(copy.deepcopy(row))
            with self._lock:
                self._entries = entries
                self._version = version
                self._signature = signature
                self._error = ""
        except FileNotFoundError:
            with self._lock:
                # Missing initial catalog means no recommendation. A previously loaded
                # good snapshot is retained if an update removes or replaces its file.
                if self._signature is None:
                    self._entries = []
                    self._version = "builtin"
                self._error = "matrix catalog unavailable"
        except Exception as exc:
            with self._lock:
                # A malformed or partially-written file must never replace good memory.
                self._error = "matrix catalog reload rejected (%s)" % type(exc).__name__

    def _snapshot(self):
        self._reload()
        with self._lock:
            return copy.deepcopy(self._entries), self._version, self._error

    def describe(self):
        entries, version, error = self._snapshot()
        return {
            "schema_version": "1.0",
            "provider_id": self.provider_id if entries else "unconfigured",
            "status": "READY" if entries else "UNKNOWN",
            "matrix_version": version,
            "precision_tiers": sorted({row["precision_tier"] for row in entries}),
            "gpu_catalog": sorted({row["gpu_id"] for row in entries}),
            "template_count": len(entries),
            "error": error,
            # Deliberately no template map or row details in describe().
            "templates": {},
        }

    def query(self, gpu_id=None, precision_tier=None, task_type=None, quality_tier=None):
        entries, version, error = self._snapshot()
        rows = [row for row in entries
                if (not gpu_id or row["gpu_id"] == gpu_id)
                and (not precision_tier or row["precision_tier"] == precision_tier)
                and (not task_type or task_type in row.get("task_types", []))
                and (not quality_tier or row.get("quality_tier") == quality_tier)]
        return {
            "ok": bool(rows), "status": "READY" if rows else "UNKNOWN",
            "provider_id": self.provider_id if rows else "unconfigured", "matrix_version": version,
            "items": [{
                "gpu_id": row["gpu_id"],
                "precision_tier": row["precision_tier"],
                "display_name": row.get("display_name", row["gpu_id"]),
                "quality_tier": row.get("quality_tier", "UNKNOWN"),
                "task_types": sorted(row.get("task_types", [])),
            } for row in rows],
            "error": "" if rows else (error or "no public recommendation for this GPU/precision pair"),
        }

    def select(self, gpu_id, precision_tier):
        entries, version, error = self._snapshot()
        rows = [row for row in entries
                if row["gpu_id"] == gpu_id and row["precision_tier"] == precision_tier]
        if len(rows) != 1:
            return {"ok": False, "status": "UNKNOWN", "provider_id": "unconfigured",
                    "matrix_version": version, "error": error or "no unique verified recommendation"}
        row = rows[0]
        return {
            "ok": True, "status": "READY", "provider_id": self.provider_id,
            "matrix_version": version, "template": copy.deepcopy(row["template"]),
            "template_hash": row["template_hash"], "verified": True,
            "evidence_grade": row.get("evidence_grade", "PUBLIC_RECOMMENDATION"),
        }


def register_provider(provider):
    """Register an adapter implementing describe(), query(), and select()."""
    required = ("describe", "query", "select")
    missing = [name for name in required if not callable(getattr(provider, name, None))]
    if missing:
        return {"ok": False, "error": "matrix provider missing methods", "missing": missing}
    with _LOCK:
        global _PROVIDER
        _PROVIDER = provider
    return {"ok": True, "provider_id": str(getattr(provider, "provider_id", provider.__class__.__name__))}


def clear_provider():
    """Unregister the active provider; intended for tests and controlled reloads."""
    with _LOCK:
        global _PROVIDER
        _PROVIDER = None


def _provider():
    with _LOCK:
        return _PROVIDER


def _unknown(message="matrix provider not configured"):
    return {"ok": False, "status": "UNKNOWN", "provider_id": "unconfigured",
            "error": message, "items": []}


def snapshot():
    provider = _provider()
    if provider is None:
        return {"schema_version": "1.0", "provider_id": "unconfigured",
                "status": "UNKNOWN", "precision_tiers": [], "gpu_catalog": [],
                "templates": {}}
    try:
        result = provider.describe()
    except Exception as exc:
        return {"schema_version": "1.0",
                "provider_id": str(getattr(provider, "provider_id", "external")),
                "status": "UNKNOWN", "precision_tiers": [], "gpu_catalog": [],
                "templates": {}, "error": "matrix provider describe failed (%s)" % type(exc).__name__}
    if not isinstance(result, dict):
        return _unknown("matrix provider returned invalid metadata")
    safe = copy.deepcopy(result)
    safe["templates"] = {}
    safe.setdefault("schema_version", "1.0")
    safe.setdefault("provider_id", str(getattr(provider, "provider_id", "external")))
    safe.setdefault("status", "READY")
    safe.setdefault("precision_tiers", [])
    safe.setdefault("gpu_catalog", [])
    return safe


def query(gpu_id=None, precision_tier=None, task_type=None, quality_tier=None):
    provider = _provider()
    if provider is None:
        return _unknown()
    try:
        kwargs = {"gpu_id": gpu_id, "precision_tier": precision_tier}
        if task_type:
            kwargs["task_type"] = task_type
        if quality_tier:
            kwargs["quality_tier"] = quality_tier
        result = provider.query(**kwargs)
    except Exception as exc:
        return _unknown("matrix provider query failed (%s)" % type(exc).__name__)
    if not isinstance(result, dict):
        return _unknown("matrix provider returned invalid query result")
    safe = copy.deepcopy(result)
    safe.setdefault("provider_id", str(getattr(provider, "provider_id", "external")))
    safe.setdefault("status", "READY" if safe.get("ok") else "UNKNOWN")
    rows = safe.get("items", safe.get("data", []))
    if isinstance(rows, list):
        public_fields = ("gpu_id", "precision_tier", "display_name", "quality_tier", "task_types", "evidence_grade")
        safe["items"] = [
            {key: row[key] for key in public_fields if key in row}
            for row in rows if isinstance(row, dict)
        ]
    else:
        safe["items"] = []
    safe.pop("data", None)
    return safe


def select(gpu_id, precision_tier):
    if not gpu_id or not precision_tier:
        return _unknown("gpu_id and precision_tier are required")
    provider = _provider()
    if provider is None:
        return _unknown()
    try:
        result = provider.select(gpu_id=gpu_id, precision_tier=precision_tier)
    except Exception as exc:
        return _unknown("matrix provider select failed (%s)" % type(exc).__name__)
    if not isinstance(result, dict):
        return _unknown("matrix provider returned invalid selection")
    result = copy.deepcopy(result)
    result.setdefault("provider_id", str(getattr(provider, "provider_id", "external")))
    template = result.get("template")
    if result.get("ok") is not True or not isinstance(template, dict):
        result["ok"] = False
        result.setdefault("status", "UNKNOWN")
        result.setdefault("error", "no verified matrix entry for this GPU/precision pair")
        return result
    if template.get("verified") is not True:
        result["ok"] = False
        result["status"] = "UNKNOWN"
        result["error"] = "matrix entry is not verified"
        return result
    expected = result.get("template_hash")
    if expected and expected != template_hash(template):
        return _unknown("matrix template hash mismatch")
    result.setdefault("status", "READY")
    return result


def get_template(gpu_id, precision_tier):
    result = select(gpu_id, precision_tier)
    return copy.deepcopy(result.get("template")) if result.get("ok") else None


# A default local provider makes the base client useful without any private plugin.
register_provider(LocalFileMatrixProvider())
