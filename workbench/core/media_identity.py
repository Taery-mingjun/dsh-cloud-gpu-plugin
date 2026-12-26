# -*- coding: utf-8 -*-
"""Stable media identity helpers shared by gallery, review and agent APIs."""
import hashlib
import re

_ASSET_RE = re.compile(
    r"^(?P<inst>[0-9A-Za-z-]+)_(?P<date>\d{8})_(?P<batch>[0-9A-Za-z]+)_(?P<seq>\d{3})_(?P<w>\d{2,5})x(?P<h>\d{2,5})$"
)


def project_media_identity(batch, media):
    """Stable opaque project-media ID; explicit provider ID wins."""
    if not isinstance(batch, dict) or not isinstance(media, dict):
        return ""
    explicit = media.get("media_id") or media.get("id") or media.get("file_id")
    if explicit is not None and str(explicit).strip():
        return str(explicit).strip()
    batch_id = str(batch.get("id") or "").strip()
    locator = str(media.get("url") or media.get("src") or media.get("path")
                   or media.get("preview_url") or "").strip()
    name = str(media.get("filename") or media.get("name") or "").strip()
    if not batch_id or not (locator or name):
        return ""
    raw = (batch_id + "\\0" + locator + "\\0" + name).encode("utf-8")
    return "pm-" + hashlib.sha256(raw).hexdigest()[:24]


def _slug(value, limit):
    return re.sub(r"[^0-9A-Za-z-]+", "-", str(value or "")).strip("-")[:limit]


def build_asset_id(instance_id, date8, prefix, sequence, width, height):
    """Build the reference workbench's deterministic image ID without filesystem IO."""
    inst = _slug(instance_id, 24) or "inst"
    date = str(date8 or "")
    if not re.fullmatch(r"\d{8}", date):
        raise ValueError("date8 must be YYYYMMDD")
    raw_prefix = str(prefix or "")
    if not raw_prefix:
        raise ValueError("prefix is required")
    batch = re.sub(r"[^0-9A-Za-z]+", "", raw_prefix).upper()
    suffix = hashlib.md5(raw_prefix.encode("utf-8")).hexdigest()[:8].upper()
    batch = (batch[:24] or "ROOT") + suffix
    values = (sequence, width, height)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in values):
        raise ValueError("sequence, width and height must be integers")
    if not 0 <= sequence <= 999 or not 1 <= width <= 99999 or not 1 <= height <= 99999:
        raise ValueError("sequence or dimensions out of range")
    return "%s_%s_%s_%03d_%dx%d" % (inst, date, batch, sequence, width, height)


def parse_asset_id(asset_id):
    match = _ASSET_RE.fullmatch(str(asset_id or "").strip())
    if not match:
        return None
    result = match.groupdict()
    result.update({"sequence": int(result.pop("seq")),
                   "width": int(result.pop("w")), "height": int(result.pop("h"))})
    return result



def sequence_from_filename(filename):
    """Extract the trailing numeric sequence used by the reference asset ID format."""
    stem = str(filename or "").rsplit("/", 1)[-1]
    stem = re.sub(r"\.[^.]+$", "", stem)
    match = re.search(r"_(\d{1,5})_$", stem) or re.search(r"_(\d{1,5})$", stem)
    return min(999, int(match.group(1))) if match else 1


def short_asset_id(asset_id, keep=18):
    value = str(asset_id or "")
    return value if len(value) <= keep else value[:keep] + "…"

def asset_id_from_media(media):
    """Return None unless all original-image identity fields are explicitly present."""
    if not isinstance(media, dict):
        return None
    required = ("instance_id", "date8", "prefix", "sequence", "width", "height")
    if any(key not in media for key in required):
        return None
    try:
        return build_asset_id(media["instance_id"], media["date8"], media["prefix"],
                              media["sequence"], media["width"], media["height"])
    except (TypeError, ValueError):
        return None
