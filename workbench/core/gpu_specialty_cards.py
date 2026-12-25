# -*- coding: utf-8 -*-
"""Strictly scoped, per-account GPU specialty cards.

Callers must pass a principal created by the authenticated account/session layer;
request-body owner IDs are never accepted as authority.
"""
import copy
import json
import os
import re
import secrets
from datetime import datetime, timezone

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_ALLOWED_TOP = {"platform", "gpu", "pricing", "precision", "efficiency", "evidence_status"}
_ALLOWED_PLATFORM = {"platform_id", "instance_sku"}
_ALLOWED_GPU = {"vendor", "model", "vram_gb", "driver", "runtime"}
_ALLOWED_PRICING = {"currency", "amount", "unit", "period", "observed_at"}
_ALLOWED_PRECISION = {"tier", "other_label"}
_ALLOWED_EFFICIENCY = {"benchmark_id", "runs", "cold_start_seconds", "steady_seconds", "throughput_per_minute", "peak_vram_gb", "quality_gate"}


def _principal_user_id(principal):
    if not isinstance(principal, dict) or principal.get("authenticated") is not True:
        raise PermissionError("authenticated account required")
    user_id = principal.get("user_id")
    if not isinstance(user_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", user_id):
        raise PermissionError("trusted account identity missing")
    return user_id


def _now():
    return datetime.now(timezone.utc).isoformat()


def _validate_measurement(payload):
    if not isinstance(payload, dict) or set(payload) != _ALLOWED_TOP:
        raise ValueError("measurement contains missing or non-allowlisted fields")
    groups = (("platform", _ALLOWED_PLATFORM, {"platform_id", "instance_sku"}),
              ("gpu", _ALLOWED_GPU, {"vendor", "model", "vram_gb", "driver", "runtime"}),
              ("pricing", _ALLOWED_PRICING, {"currency", "amount", "unit", "period"}),
              ("precision", _ALLOWED_PRECISION, {"tier"}),
              ("efficiency", _ALLOWED_EFFICIENCY, {"benchmark_id", "runs", "cold_start_seconds", "steady_seconds", "throughput_per_minute", "peak_vram_gb", "quality_gate"}))
    for key, allowed, required in groups:
        if not isinstance(payload.get(key), dict) or not set(payload[key]).issubset(allowed) or not required.issubset(payload[key]):
            raise ValueError("measurement.%s contains missing or non-allowlisted fields" % key)
    p, g, price, precision, eff = (payload[k] for k in ("platform", "gpu", "pricing", "precision", "efficiency"))
    if p.get("platform_id") != "amd_cn" or g.get("vendor") != "AMD":
        raise ValueError("current built-in template only accepts AMD CN platform measurements")
    unmeasured = payload.get("evidence_status") == "UNMEASURED"
    if not unmeasured and (not isinstance(g.get("model"), str) or not g["model"].strip()):
        raise ValueError("GPU model is required for measured entries")
    if not unmeasured and (not isinstance(g.get("vram_gb"), (int, float)) or g["vram_gb"] <= 0):
        raise ValueError("GPU VRAM must be positive for measured entries")
    if not re.fullmatch(r"[A-Z]{3}", str(price.get("currency", ""))):
        raise ValueError("pricing currency must be an uppercase ISO code")
    if not unmeasured and (not isinstance(price.get("amount"), (int, float)) or price["amount"] < 0):
        raise ValueError("pricing amount must be non-negative for measured entries")
    if price.get("unit") not in ("instance", "hour", "minute", "day"):
        raise ValueError("unsupported pricing unit")
    if precision.get("tier") not in ("FP32", "FP16", "BF16", "FP8", "INT8", "INT4", "OTHER"):
        raise ValueError("unsupported precision tier")
    if not isinstance(eff.get("benchmark_id"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,100}", eff["benchmark_id"]):
        raise ValueError("standard benchmark_id required; workflow contents are forbidden")
    if not isinstance(eff.get("runs"), int) or eff["runs"] < 0:
        raise ValueError("efficiency.runs must be a non-negative integer")
    if not isinstance(eff.get("steady_seconds"), (int, float)) or eff["steady_seconds"] < 0:
        raise ValueError("steady_seconds must be non-negative")
    if eff.get("quality_gate") not in ("pass", "fail", "inconclusive"):
        raise ValueError("quality_gate invalid")
    if payload.get("evidence_status") not in ("UNMEASURED", "UNVERIFIED", "VERIFIED"):
        raise ValueError("evidence_status invalid")
    if payload["evidence_status"] == "UNMEASURED" and (
        eff["runs"] != 0 or eff["steady_seconds"] != 0 or
        eff.get("cold_start_seconds") is not None or
        eff.get("throughput_per_minute") is not None or
        eff.get("peak_vram_gb") is not None or
        eff["quality_gate"] != "inconclusive"
    ):
        raise ValueError("UNMEASURED entries cannot contain measured efficiency values")
    if payload["evidence_status"] != "UNMEASURED" and eff["runs"] < 1:
        raise ValueError("measured entries require at least one run")
    return copy.deepcopy(payload)


def _default_root():
    from core import store
    return os.path.join(store.DATA_DIR, "gpu-specialty-cards")


def _account_dir(user_id, root=None):
    base = os.path.abspath(root or _default_root())
    path = os.path.abspath(os.path.join(base, user_id))
    if os.path.commonpath([base, path]) != base:
        raise ValueError("invalid account storage path")
    return path


def save_design_asset(principal, content, kind, root=None):
    """Save a display-only PNG/JPEG/WebP asset inside the authenticated account namespace."""
    user_id = _principal_user_id(principal)
    if kind not in ("cover", "logo") or not isinstance(content, bytes):
        raise ValueError("asset kind/content invalid")
    if len(content) < 12 or len(content) > 5 * 1024 * 1024:
        raise ValueError("design asset must be between 12 bytes and 5 MiB")
    signatures = (
        (b"\x89PNG\r\n\x1a\n", ".png"),
        (b"\xff\xd8\xff", ".jpg"),
    )
    extension = None
    for signature, suffix in signatures:
        if content.startswith(signature):
            extension = suffix
            break
    if extension is None and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        extension = ".webp"
    if extension is None:
        raise ValueError("only PNG, JPEG, and WebP image assets are allowed")
    asset_id = kind.upper() + "-" + secrets.token_hex(12)
    directory = os.path.join(_account_dir(user_id, root), "design-assets")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    target = os.path.join(directory, asset_id + extension)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(target, flags, 0o600)
    try:
        offset = 0
        while offset < len(content):
            offset += os.write(fd, content[offset:])
        os.fsync(fd)
    finally:
        os.close(fd)
    return {"ok": True, "asset_id": asset_id, "kind": kind, "uploaded": False}


def _asset_exists(user_id, asset_id, expected_kind, root=None):
    if not isinstance(asset_id, str) or not re.fullmatch(expected_kind.upper() + r"-[a-f0-9]{24}", asset_id):
        return False
    directory = os.path.join(_account_dir(user_id, root), "design-assets")
    return any(os.path.isfile(os.path.join(directory, asset_id + ext)) for ext in (".png", ".jpg", ".webp"))


def create_card(principal, title, measurement, design=None, root=None):
    user_id = _principal_user_id(principal)
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 48:
        raise ValueError("card title must be 1..48 characters")
    data = _validate_measurement(measurement)
    design = design or {}
    allowed_design = {"theme", "background", "foreground", "cover_asset_id", "logo_mode", "logo_asset_id", "layout"}
    if not isinstance(design, dict) or not set(design).issubset(allowed_design):
        raise ValueError("card design contains non-allowlisted fields")
    user_id = _principal_user_id(principal)
    foreground = design.get("foreground", "#FFFFFF")
    if not isinstance(foreground, str) or not _HEX.fullmatch(foreground):
        raise ValueError("foreground must be a hex color")
    if design.get("theme", "midnight") not in ("midnight", "light", "custom"):
        raise ValueError("unsupported card theme")
    if design.get("logo_mode", "product_brand") not in ("product_brand", "user_logo", "none"):
        raise ValueError("unsupported logo mode")
    if design.get("layout", "classic") not in ("classic", "minimal", "technical"):
        raise ValueError("unsupported card layout")
    background = design.get("background", "#101827")
    if not isinstance(background, str) or len(background) > 128 or not (_HEX.fullmatch(background) or background in ("linear-gradient(135deg,#101827,#243b55)", "linear-gradient(135deg,#f8fafc,#cbd5e1)")):
        raise ValueError("background must be a safe color or predefined gradient")
    for field, kind in (("cover_asset_id", "cover"), ("logo_asset_id", "logo")):
        asset_id = design.get(field)
        if asset_id and not _asset_exists(user_id, asset_id, kind, root):
            raise ValueError("design asset does not belong to this account")
    if design.get("logo_mode", "product_brand") == "user_logo" and not design.get("logo_asset_id"):
        raise ValueError("user_logo mode requires an uploaded account logo")
    if design.get("logo_mode", "product_brand") != "user_logo" and design.get("logo_asset_id"):
        raise ValueError("custom logo asset requires user_logo mode")
    card_id = "GPC-" + secrets.token_urlsafe(18).replace("-", "A").replace("_", "B")
    now = _now()
    card = {"schema_version": "1.0", "card_id": card_id, "owner_user_id": user_id,
            "title": title.strip(), "card_number": " ".join(secrets.token_hex(2).upper() for _ in range(3)),
            "measurement": data,
            "design": {"theme": design.get("theme", "midnight"), "background": design.get("background", "#101827"),
                       "foreground": foreground, "cover_asset_id": design.get("cover_asset_id"),
                       "logo_mode": design.get("logo_mode", "product_brand"),
                       "logo_asset_id": design.get("logo_asset_id"), "layout": design.get("layout", "classic")},
            "created_at": now, "updated_at": now,
            "status": "UNMEASURED" if data["evidence_status"] == "UNMEASURED" else "UNVERIFIED"}
    directory = _account_dir(user_id, root)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    from core import atomic
    atomic.atomic_write_json(os.path.join(directory, card_id + ".json"), card)
    return {"ok": True, "card": card}


def list_cards(principal, root=None):
    user_id = _principal_user_id(principal)
    directory = _account_dir(user_id, root)
    rows = []
    if os.path.isdir(directory):
        for name in sorted(os.listdir(directory)):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(directory, name), "r", encoding="utf-8") as handle:
                    card = json.load(handle)
                if card.get("owner_user_id") == user_id:
                    rows.append(card)
            except (OSError, ValueError):
                continue
    return {"count": len(rows), "cards": rows}


def get_card(principal, card_id, root=None):
    user_id = _principal_user_id(principal)
    if not isinstance(card_id, str) or not re.fullmatch(r"GPC-[A-Za-z0-9_-]{16,48}", card_id):
        return None
    path = os.path.join(_account_dir(user_id, root), card_id + ".json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            card = json.load(handle)
    except (OSError, ValueError):
        return None
    return card if card.get("owner_user_id") == user_id else None


def update_design(principal, card_id, design, root=None):
    card = get_card(principal, card_id, root)
    if card is None:
        return {"ok": False, "status": "NOT_FOUND"}
    allowed = {"theme", "background", "foreground", "cover_asset_id", "logo_mode", "logo_asset_id", "layout"}
    if not isinstance(design, dict) or not set(design).issubset(allowed):
        return {"ok": False, "status": "REJECTED", "error": "non-allowlisted design field"}
    user_id = _principal_user_id(principal)
    for field, kind in (("cover_asset_id", "cover"), ("logo_asset_id", "logo")):
        asset_id = design.get(field)
        if asset_id and not _asset_exists(user_id, asset_id, kind, root):
            return {"ok": False, "status": "REJECTED", "error": "design asset does not belong to this account"}
    if "foreground" in design and (not isinstance(design["foreground"], str) or not _HEX.fullmatch(design["foreground"])):
        return {"ok": False, "status": "REJECTED", "error": "invalid foreground color"}
    if "theme" in design and design["theme"] not in ("midnight", "light", "custom"):
        return {"ok": False, "status": "REJECTED", "error": "invalid card theme"}
    if "logo_mode" in design and design["logo_mode"] not in ("product_brand", "user_logo", "none"):
        return {"ok": False, "status": "REJECTED", "error": "invalid logo mode"}
    if "layout" in design and design["layout"] not in ("classic", "minimal", "technical"):
        return {"ok": False, "status": "REJECTED", "error": "invalid card layout"}
    if "background" in design:
        value = design["background"]
        if not isinstance(value, str) or len(value) > 128 or not (_HEX.fullmatch(value) or value in ("linear-gradient(135deg,#101827,#243b55)", "linear-gradient(135deg,#f8fafc,#cbd5e1)")):
            return {"ok": False, "status": "REJECTED", "error": "unsafe background value"}
    merged_design = dict(card["design"])
    merged_design.update(design)
    if merged_design.get("logo_mode") == "user_logo" and not merged_design.get("logo_asset_id"):
        return {"ok": False, "status": "REJECTED", "error": "user_logo mode requires an uploaded account logo"}
    if merged_design.get("logo_mode") != "user_logo" and merged_design.get("logo_asset_id"):
        return {"ok": False, "status": "REJECTED", "error": "custom logo asset requires user_logo mode"}
    card["design"].update(design)
    card["updated_at"] = _now()
    from core import atomic
    atomic.atomic_write_json(os.path.join(_account_dir(user_id, root), card_id + ".json"), card)
    return {"ok": True, "card": card}
