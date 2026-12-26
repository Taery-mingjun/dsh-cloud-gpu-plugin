# -*- coding: utf-8 -*-
"""Read-only generic director skill catalogue loaded from per-user private data."""
from __future__ import annotations

import json
import os

from core import paths


class DirectorSkillsError(ValueError):
    pass


def _catalogue():
    path = os.path.join(str(paths.resolve_data_dir()), "director_skills.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError as exc:
        raise DirectorSkillsError("NOT_CONFIGURED: private director skill data is not available") from exc
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise DirectorSkillsError("UNAVAILABLE: private director skill data is unreadable") from exc
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise DirectorSkillsError("INVALID_DATA: unsupported director skill catalogue schema")
    stages = value.get("stages")
    groups = value.get("tool_groups")
    if not isinstance(stages, list) or len(stages) != 9 or not isinstance(groups, list):
        raise DirectorSkillsError("INVALID_DATA: director skill catalogue structure is invalid")
    return value


def list_skills(stage_id=None, query=None):
    catalogue = _catalogue()
    needle = str(query or "").strip().casefold()
    selected = []
    for stage in catalogue["stages"]:
        if stage_id and str(stage.get("id")) != str(stage_id):
            continue
        skills = []
        for skill in stage.get("skills", []):
            haystack = " ".join(str(skill.get(k, "")) for k in ("code", "name", "when", "effect")).casefold()
            if needle and needle not in haystack:
                continue
            skills.append(dict(skill))
        if skills or not needle:
            item = {k: stage.get(k) for k in ("id", "name", "purpose", "artifact", "gate")}
            item["skills"] = skills
            selected.append(item)
    return {
        "schema_version": catalogue["schema_version"],
        "stages": selected,
        "tool_groups": [dict(group) for group in catalogue["tool_groups"]] if not stage_id else [],
        "total_skills": sum(len(stage["skills"]) for stage in selected),
    }


def get_skill(code):
    key = str(code or "").strip().upper()
    if not key:
        raise DirectorSkillsError("skill code is required")
    catalogue = _catalogue()
    for stage in catalogue["stages"]:
        for skill in stage.get("skills", []):
            if str(skill.get("code", "")).upper() == key:
                return {"stage_id": stage["id"], "stage_name": stage["name"], "skill": dict(skill)}
    for group in catalogue["tool_groups"]:
        for skill in group.get("skills", []):
            if str(skill.get("code", "")).upper() == key:
                return {"group_id": group["id"], "group_name": group["name"], "skill": dict(skill)}
    raise DirectorSkillsError("unknown skill code: %s" % key)


def dispatch(cmd, args=None):
    args = args or {}
    if cmd == "production.skills.list":
        try:
            return {"ok": True, "data": list_skills(args.get("stage_id"), args.get("query")), "error": ""}
        except DirectorSkillsError as exc:
            message = str(exc)
            status = message.split(":", 1)[0] if ":" in message else "UNAVAILABLE"
            return {"ok": False, "status": status, "data": {}, "error": message}
    if cmd == "production.skills.get":
        try:
            return {"ok": True, "data": get_skill(args.get("code")), "error": ""}
        except DirectorSkillsError as exc:
            message = str(exc)
            status = message.split(":", 1)[0] if ":" in message else "REJECTED"
            return {"ok": False, "status": status, "data": {}, "error": message}
    return {"ok": False, "status": "UNKNOWN_OPERATION", "data": {}, "error": "unknown director skill operation"}
