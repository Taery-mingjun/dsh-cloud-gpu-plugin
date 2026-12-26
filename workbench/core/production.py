# -*- coding: utf-8 -*-
"""Unified director workflow, shot lifecycle, continuity checks and stitch planning.

Only generic schemas and validation rules live here. User-authored scripts, prompts,
identity references and production assets remain runtime data under data/production.json.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone

SCHEMA_VERSION = 1
MAX_VERSIONS = 20
MAX_RETRIES = 3
STAGES = (
    ("01", "概念锚定", False),
    ("02", "角色圣经", False),
    ("03", "世界观", True),
    ("04", "分场大纲", False),
    ("05", "剧本", False),
    ("06", "剧本压力测试", True),
    ("07", "图像资产", False),
    ("08", "表演", False),
    ("09", "镜头", False),
)
_EDITABLE_SHOT_FIELDS = {
    "prompt", "negative_prompt", "identity", "continuity_in", "continuity_out",
    "duration_seconds", "scene_id", "notes", "reference_asset_ids",
}


class ProductionError(ValueError):
    """A safe, user-correctable production contract error."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _empty_state():
    return {"schema_version": SCHEMA_VERSION, "projects": {}, "idempotency": {}, "audit": []}


def _state_path():
    from core import store
    return os.path.join(store.DATA_DIR, "production.json")


def _load_state():
    path = _state_path()
    if not os.path.exists(path):
        return _empty_state()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise ProductionError("production state is unreadable; refusing to overwrite it") from exc
    if not isinstance(state, dict) or state.get("schema_version") != SCHEMA_VERSION:
        raise ProductionError("unsupported or invalid production state schema")
    if not isinstance(state.get("projects"), dict):
        raise ProductionError("production projects store is invalid")
    state.setdefault("idempotency", {})
    state.setdefault("audit", [])
    return state


def _audit(state, event, project_id, details=None):
    state.setdefault("audit", []).append({
        "event_id": uuid.uuid4().hex,
        "event": event,
        "project_id": project_id,
        "at": _now(),
        "details": details or {},
    })
    state["audit"] = state["audit"][-2000:]


def _mutate(fn):
    from core import atomic
    result = {}

    def mutator(state):
        if not isinstance(state, dict) or state.get("schema_version") != SCHEMA_VERSION:
            raise ProductionError("unsupported or invalid production state schema")
        result.update(fn(state))

    atomic.atomic_write_json_locked(_state_path(), _load_state, mutator)
    return result


def _project(state, project_id):
    project_id = str(project_id or "").strip()
    if not project_id:
        raise ProductionError("project_id is required")
    project = state.get("projects", {}).get(project_id)
    if not isinstance(project, dict):
        raise ProductionError("project not found: %s" % project_id)
    return project


def _new_workflow():
    return {
        "current": "01",
        "completed": False,
        "stages": [
            {"id": stage_id, "name": name, "optional": optional, "status": "pending",
             "locked": False, "artifact": None, "evidence": {},
             "gate": {"status": "UNKNOWN", "missing": []}, "versions": []}
            for stage_id, name, optional in STAGES
        ],
    }


def _stage(workflow, stage_id):
    for item in workflow.get("stages", []):
        if item.get("id") == str(stage_id):
            return item
    raise ProductionError("unknown workflow stage: %s" % stage_id)


def _nonempty(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return bool(value)
    return value is not None


def _positive_finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value > 0
    except (OverflowError, ValueError):
        return False


def _gate(stage_id, artifact, evidence, human_verified_by_server=False):
    missing = []
    if not isinstance(artifact, dict):
        return {"status": "FAIL", "missing": ["artifact must be an object"]}
    if not isinstance(evidence, dict):
        evidence = {}
    def need(key, label=None):
        if not _nonempty(artifact.get(key)):
            missing.append(label or key)
    if stage_id == "01":
        for key in ("genre", "audience", "tone", "references", "constraints"):
            need(key)
    elif stage_id == "02":
        characters = artifact.get("characters")
        if not isinstance(characters, list) or not characters:
            missing.append("characters")
        else:
            for index, item in enumerate(characters):
                if not isinstance(item, dict) or any(not _nonempty(item.get(k)) for k in ("name", "appearance", "acting_profile")):
                    missing.append("characters[%d].name/appearance/acting_profile" % index)
    elif stage_id == "03":
        need("locations")
        need("rules")
    elif stage_id == "04":
        scenes = artifact.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            missing.append("scenes")
        else:
            for index, item in enumerate(scenes):
                if not isinstance(item, dict) or not _nonempty(item.get("dramatic_task")):
                    missing.append("scenes[%d].dramatic_task" % index)
                if not isinstance(item, dict) or not _positive_finite_number(item.get("duration_seconds")):
                    missing.append("scenes[%d].duration_seconds" % index)
    elif stage_id == "05":
        need("script")
        duration = artifact.get("duration_seconds")
        target = artifact.get("target_duration_seconds")
        if not _positive_finite_number(duration):
            missing.append("duration_seconds")
        if not _positive_finite_number(target):
            missing.append("target_duration_seconds")
        elif _positive_finite_number(duration) and abs(duration - target) / target > 0.10:
            missing.append("duration_error_over_10_percent")
    elif stage_id == "06":
        need("report")
    elif stage_id == "07":
        need("character_cards")
        need("scene_grids")
        if human_verified_by_server is not True:
            missing.append("authenticated human identity verification required")
    elif stage_id == "08":
        need("performance_cards")
        need("voice_locks")
    elif stage_id == "09":
        need("episode_id")
        if not _nonempty(artifact.get("shots")):
            missing.append("server shot list")
        if evidence.get("continuity_status") != "PASS":
            missing.append("server continuity check PASS")
    return {"status": "PASS" if not missing else "FAIL", "missing": missing}


def create_project(project_id, name):
    project_id = str(project_id or "").strip()
    name = str(name or "").strip()
    if not project_id or len(project_id) > 128:
        raise ProductionError("project_id must be 1..128 characters")
    if not name:
        raise ProductionError("project name is required")
    def change(state):
        if project_id in state["projects"]:
            raise ProductionError("project already exists")
        now = _now()
        state["projects"][project_id] = {
            "id": project_id, "name": name, "created_at": now, "updated_at": now,
            "workflow": _new_workflow(), "episodes": {},
        }
        _audit(state, "project.created", project_id)
        return {"project": copy.deepcopy(state["projects"][project_id])}
    return _mutate(change)


def get_project(project_id):
    state = _load_state()
    return copy.deepcopy(_project(state, project_id))


def get_workflow(project_id):
    project = get_project(project_id)
    return project["workflow"]


def submit_stage(project_id, stage_id, artifact, evidence=None, _trusted_human=False):
    evidence = evidence or {}
    if not isinstance(evidence, dict):
        raise ProductionError("evidence must be an object")
    def change(state):
        project = _project(state, project_id)
        workflow = project["workflow"]
        stage = _stage(workflow, stage_id)
        if workflow.get("current") != str(stage_id):
            raise ProductionError("only the current stage can be submitted")
        if stage.get("locked"):
            raise ProductionError("stage is locked")
        effective_artifact = copy.deepcopy(artifact)
        effective_evidence = copy.deepcopy(evidence)
        # Never trust a caller-supplied human_verified flag. This value is
        # overwritten from the server-authenticated caller context.
        if str(stage_id) == "07":
            effective_evidence["human_verified"] = (_trusted_human is True)
        if str(stage_id) == "09" and isinstance(effective_artifact, dict):
            episode_id = effective_artifact.get("episode_id")
            episode = project.get("episodes", {}).get(str(episode_id))
            effective_artifact["shots"] = copy.deepcopy((episode or {}).get("shots") or [])
            effective_evidence["continuity_status"] = _continuity_check_project(project, episode_id)["status"]
        gate = _gate(str(stage_id), effective_artifact, effective_evidence,
                     human_verified_by_server=(_trusted_human is True))
        version = {"version": len(stage["versions"]) + 1, "artifact": copy.deepcopy(effective_artifact),
                   "evidence": copy.deepcopy(effective_evidence), "gate": gate, "submitted_at": _now()}
        stage["versions"] = (stage.get("versions") or [])[-(MAX_VERSIONS - 1):] + [version]
        stage["artifact"] = copy.deepcopy(effective_artifact)
        stage["evidence"] = copy.deepcopy(effective_evidence)
        stage["gate"] = gate
        stage["status"] = "ready" if gate["status"] == "PASS" else "blocked"
        project["updated_at"] = _now()
        _audit(state, "workflow.stage.submitted", project_id,
               {"stage": str(stage_id), "gate": gate["status"], "version": version["version"]})
        return {"stage": copy.deepcopy(stage), "gate": gate}
    return _mutate(change)


def _advance_workflow(workflow):
    stage = _stage(workflow, workflow["current"])
    if stage.get("locked"):
        raise ProductionError("current stage is already locked")
    if stage.get("gate", {}).get("status") != "PASS":
        raise ProductionError("stage gate is not PASS")
    stage["status"] = "done"
    stage["locked"] = True
    index = next(i for i, item in enumerate(workflow["stages"]) if item["id"] == stage["id"])
    if index + 1 >= len(workflow["stages"]):
        workflow["current"] = None
        workflow["completed"] = True
        return {"completed": True, "next_stage": None}
    workflow["current"] = workflow["stages"][index + 1]["id"]
    return {"completed": False, "next_stage": workflow["current"]}


def advance_stage(project_id):
    def change(state):
        project = _project(state, project_id)
        workflow = project["workflow"]
        current_id = workflow.get("current")
        if current_id == "09":
            # Continuity is mutable evidence. Recompute it at the moment of
            # advancement so a previously passing/stale check cannot unlock
            # the final stage after shots have changed.
            stage = _stage(workflow, current_id)
            artifact = copy.deepcopy(stage.get("artifact") or {})
            episode_id = artifact.get("episode_id") if isinstance(artifact, dict) else None
            episode = project.get("episodes", {}).get(str(episode_id))
            artifact["shots"] = copy.deepcopy((episode or {}).get("shots") or [])
            evidence = copy.deepcopy(stage.get("evidence") or {})
            continuity = _continuity_check_project(project, episode_id)
            evidence["continuity_status"] = continuity["status"]
            evidence["continuity_checked_at"] = _now()
            gate = _gate("09", artifact, evidence)
            stage["artifact"] = artifact
            stage["evidence"] = evidence
            stage["gate"] = gate
            stage["status"] = "ready" if gate["status"] == "PASS" else "blocked"
            if gate["status"] != "PASS":
                project["updated_at"] = _now()
                blocked = {"completed": False, "next_stage": current_id, "blocked": True,
                           "reason": "continuity evidence is no longer PASS; resubmit stage 09"}
                _audit(state, "workflow.stage.advance_blocked", project_id,
                       {"stage": current_id, "continuity_status": continuity["status"]})
                return {"workflow": copy.deepcopy(workflow), **blocked}
        result = _advance_workflow(workflow)
        project["updated_at"] = _now()
        _audit(state, "workflow.stage.advanced", project_id, result)
        return {"workflow": copy.deepcopy(project["workflow"]), **result}
    return _mutate(change)


def skip_stage(project_id, stage_id, reason):
    reason = str(reason or "").strip()
    if not reason:
        raise ProductionError("skip reason is required")
    def change(state):
        project = _project(state, project_id)
        workflow = project["workflow"]
        stage = _stage(workflow, stage_id)
        if workflow.get("current") != str(stage_id) or stage.get("locked"):
            raise ProductionError("only the unlocked current stage can be skipped")
        if not stage.get("optional"):
            raise ProductionError("this stage is mandatory")
        stage["status"] = "skipped"
        stage["locked"] = True
        stage["gate"] = {"status": "SKIPPED", "missing": [], "reason": reason}
        result = _advance_skipped(workflow, stage)
        project["updated_at"] = _now()
        _audit(state, "workflow.stage.skipped", project_id,
               {"stage": str(stage_id), "reason": reason})
        return {"workflow": copy.deepcopy(workflow), **result}
    return _mutate(change)


def _advance_skipped(workflow, stage):
    index = next(i for i, item in enumerate(workflow["stages"]) if item["id"] == stage["id"])
    if index + 1 >= len(workflow["stages"]):
        workflow["current"] = None
        workflow["completed"] = True
        return {"completed": True, "next_stage": None}
    workflow["current"] = workflow["stages"][index + 1]["id"]
    return {"completed": False, "next_stage": workflow["current"]}


def goto_stage(project_id, stage_id):
    def change(state):
        project = _project(state, project_id)
        workflow = project["workflow"]
        target = _stage(workflow, stage_id)
        current_id = workflow.get("current")
        if current_id is not None:
            current_index = next(i for i, item in enumerate(workflow["stages"]) if item["id"] == current_id)
            target_index = next(i for i, item in enumerate(workflow["stages"]) if item["id"] == target["id"])
            if target_index > current_index and any(not item.get("locked") for item in workflow["stages"][:target_index]):
                raise ProductionError("cannot jump over an uncompleted stage gate")
        workflow["current"] = target["id"]
        workflow["completed"] = False if not all(x.get("locked") for x in workflow["stages"]) else workflow.get("completed", False)
        project["updated_at"] = _now()
        _audit(state, "workflow.stage.goto", project_id, {"stage": target["id"]})
        return {"workflow": copy.deepcopy(workflow), "stage": copy.deepcopy(target)}
    return _mutate(change)


def add_shots(project_id, episode_id, shots, request_id=None):
    episode_id = str(episode_id or "").strip()
    if not episode_id or len(episode_id) > 128:
        raise ProductionError("episode_id must be 1..128 characters")
    if not isinstance(shots, list) or not shots:
        raise ProductionError("shots must be a non-empty array")
    prepared = []
    seen = set()
    for item in shots:
        if not isinstance(item, dict):
            raise ProductionError("each shot must be an object")
        sequence = item.get("sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ProductionError("shot sequence must be a positive integer")
        if sequence in seen:
            raise ProductionError("duplicate shot sequence: %s" % sequence)
        seen.add(sequence)
        prompt = str(item.get("prompt") or "").strip()
        if not prompt:
            raise ProductionError("shot prompt is required")
        duration = item.get("duration_seconds", 3.0)
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
            raise ProductionError("duration_seconds must be positive")
        for key in ("identity", "continuity_in", "continuity_out"):
            if item.get(key) is not None and not isinstance(item.get(key), dict):
                raise ProductionError("%s must be an object" % key)
        if item.get("reference_asset_ids") is not None and not isinstance(item.get("reference_asset_ids"), list):
            raise ProductionError("reference_asset_ids must be an array")
        shot_id = str(item.get("shot_id") or ("%s-%03d" % (episode_id, sequence)))
        prepared.append({
            "shot_id": shot_id, "episode_id": episode_id, "sequence": sequence,
            "prompt": prompt, "negative_prompt": str(item.get("negative_prompt") or ""),
            "identity": copy.deepcopy(item.get("identity") or {}),
            "continuity_in": copy.deepcopy(item.get("continuity_in") or {}),
            "continuity_out": copy.deepcopy(item.get("continuity_out") or {}),
            "duration_seconds": float(duration), "scene_id": str(item.get("scene_id") or ""),
            "reference_asset_ids": copy.deepcopy(item.get("reference_asset_ids") or []),
            "status": "pending", "candidates": [], "selected_asset_id": None,
            "retry_count": 0, "execution_id": None, "video_status": "not_started",
            "video_execution_id": None, "video_asset_id": None, "video_prompt_id": None,
            "created_at": _now(), "updated_at": _now(),
            "history": [],
        })
    def change(state):
        idem_key = "shots.add:%s:%s:%s" % (project_id, episode_id, request_id) if request_id else None
        if idem_key and idem_key in state.get("idempotency", {}):
            return copy.deepcopy(state["idempotency"][idem_key])
        project = _project(state, project_id)
        episode = project["episodes"].setdefault(episode_id, {"id": episode_id, "shots": []})
        existing = {item["shot_id"] for item in episode["shots"]}
        seqs = {item["sequence"] for item in episode["shots"]}
        if any(item["shot_id"] in existing or item["sequence"] in seqs for item in prepared):
            raise ProductionError("shot_id or sequence already exists in episode")
        episode["shots"].extend(copy.deepcopy(prepared))
        episode["shots"].sort(key=lambda item: item["sequence"])
        project["updated_at"] = _now()
        result = {"episode_id": episode_id, "shots": copy.deepcopy(prepared), "count": len(prepared)}
        if idem_key:
            idem = state.setdefault("idempotency", {})
            idem[idem_key] = copy.deepcopy(result)
            for old_key in list(idem)[:-500]:
                idem.pop(old_key, None)
        _audit(state, "shots.added", project_id, {"episode_id": episode_id, "count": len(prepared)})
        return result
    return _mutate(change)


def list_shots(project_id, episode_id):
    state = _load_state()
    project = _project(state, project_id)
    episode = project.get("episodes", {}).get(str(episode_id))
    if not isinstance(episode, dict):
        return {"episode_id": str(episode_id), "shots": []}
    return copy.deepcopy(episode)


def _shot(state, project_id, episode_id, shot_id):
    project = _project(state, project_id)
    episode = project.get("episodes", {}).get(str(episode_id))
    if not isinstance(episode, dict):
        raise ProductionError("episode not found")
    for item in episode["shots"]:
        if item.get("shot_id") == str(shot_id):
            return project, episode, item
    raise ProductionError("shot not found: %s" % shot_id)


def update_shot(project_id, episode_id, shot_id, updates):
    if not isinstance(updates, dict) or not updates:
        raise ProductionError("updates must be a non-empty object")
    unknown = set(updates) - _EDITABLE_SHOT_FIELDS
    if unknown:
        raise ProductionError("unsupported shot fields: %s" % ", ".join(sorted(unknown)))
    for key, value in updates.items():
        if key in ("identity", "continuity_in", "continuity_out") and not isinstance(value, dict):
            raise ProductionError("%s must be an object" % key)
        if key == "reference_asset_ids" and not isinstance(value, list):
            raise ProductionError("reference_asset_ids must be an array")
        if key == "duration_seconds" and (isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0):
            raise ProductionError("duration_seconds must be positive")
        if key in ("prompt", "negative_prompt", "scene_id", "notes") and not isinstance(value, str):
            raise ProductionError("%s must be text" % key)
    def change(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot["status"] not in ("pending", "rejected", "failed"):
            raise ProductionError("shot can only be edited before execution or after rejection/failure")
        for key, value in updates.items():
            shot[key] = copy.deepcopy(value)
        shot["updated_at"] = _now()
        _audit(state, "shot.updated", project_id, {"episode_id": episode_id, "shot_id": shot_id,
                                                   "fields": sorted(updates)})
        return {"shot": copy.deepcopy(shot)}
    return _mutate(change)


def _record_generated(project_id, episode_id, shot_id, execution_id, candidate_id, evidence):
    def change(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot.get("execution_id") != execution_id or shot.get("status") != "generating":
            raise ProductionError("shot execution lease changed; result not attached")
        shot["candidates"].append({"asset_id": candidate_id, "evidence": copy.deepcopy(evidence or {}),
                                   "created_at": _now()})
        shot["status"] = "review"
        shot["updated_at"] = _now()
        _audit(state, "shot.generated", project_id, {"episode_id": episode_id, "shot_id": shot_id,
                                                     "asset_id": candidate_id})
        return {"shot": copy.deepcopy(shot)}
    return _mutate(change)


def execute_shot(project_id, episode_id, shot_id, options=None):
    options = options or {}
    if not isinstance(options, dict):
        raise ProductionError("options must be an object")
    execution_id = uuid.uuid4().hex
    def reserve(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot["status"] not in ("pending", "retrying"):
            raise ProductionError("shot is not executable from status %s" % shot["status"])
        shot["status"] = "generating"
        shot["execution_id"] = execution_id
        shot["updated_at"] = _now()
        _audit(state, "shot.execution.started", project_id,
               {"episode_id": episode_id, "shot_id": shot_id, "execution_id": execution_id})
        return {"shot": copy.deepcopy(shot)}
    reserved = _mutate(reserve)["shot"]
    from core import handlers
    args = {
        "prompt": reserved["prompt"],
        "negative_prompt": reserved["negative_prompt"],
        "model": options.get("model"),
        "width": options.get("width", 1024),
        "height": options.get("height", 1024),
        "steps": options.get("steps", 4),
        "cfg": options.get("cfg", 1.0),
        "seed": options.get("seed", 0),
        "prefix": options.get("prefix") or "shots/%s/%s" % (episode_id, shot_id),
        "idem": execution_id,
    }
    try:
        result = handlers.dispatch("generate_image", args)
    except Exception as exc:
        # Dispatch may fail after the provider accepted the job. Treat as UNKNOWN,
        # never as a safe retry, so a timeout cannot create duplicate generations.
        result = {"ok": False, "data": {"status": "UNKNOWN"},
                  "error": "generation dispatch raised %s; reconcile provider history before retry" % type(exc).__name__}
    if not result.get("ok"):
        data = result.get("data") or {}
        status = "unknown" if data.get("status") == "UNKNOWN" else "failed"
        def fail(state):
            project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
            if shot.get("execution_id") == execution_id:
                shot["status"] = status
                shot["last_error"] = str(result.get("error") or "generation failed")[:300]
                shot["updated_at"] = _now()
                _audit(state, "shot.execution.failed", project_id,
                       {"episode_id": episode_id, "shot_id": shot_id, "status": status})
            return {"shot": copy.deepcopy(shot)}
        fail_result = _mutate(fail)
        return {"ok": False, "data": fail_result, "error": str(result.get("error") or "generation failed")}
    item = (result.get("data") or {}).get("item") or {}
    candidate_id = item.get("id")
    if not candidate_id:
        def reconcile(state):
            project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
            if shot.get("execution_id") == execution_id:
                shot["status"] = "unknown"
                shot["last_error"] = "generation returned no asset id; reconcile provider history before retry"
                shot["updated_at"] = _now()
            return {"shot": copy.deepcopy(shot)}
        return {"ok": False, "data": _mutate(reconcile),
                "error": "generation returned no asset id; manual reconciliation required"}
    saved = _record_generated(project_id, episode_id, shot_id, execution_id, str(candidate_id),
                              result.get("data") or {})
    return {"ok": True, "data": saved, "error": ""}


def review_shot(project_id, episode_id, shot_id, decision, candidate_id=None):
    if decision not in ("approved", "rejected"):
        raise ProductionError("decision must be approved or rejected")
    def change(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot["status"] != "review":
            raise ProductionError("shot is not waiting for review")
        if decision == "approved":
            available = {item.get("asset_id") for item in shot.get("candidates", [])}
            if not candidate_id or candidate_id not in available:
                raise ProductionError("approved candidate_id must match a generated candidate")
            shot["selected_asset_id"] = candidate_id
        else:
            shot["selected_asset_id"] = None
        shot["status"] = decision
        shot["updated_at"] = _now()
        shot.setdefault("history", []).append({"event": decision, "candidate_id": candidate_id, "at": _now()})
        _audit(state, "shot.reviewed", project_id,
               {"episode_id": episode_id, "shot_id": shot_id, "decision": decision})
        return {"shot": copy.deepcopy(shot)}
    return _mutate(change)


def retry_shot(project_id, episode_id, shot_id):
    def change(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot["status"] not in ("rejected", "failed"):
            raise ProductionError("only rejected or failed shots can be retried; UNKNOWN requires reconciliation")
        if shot.get("retry_count", 0) >= MAX_RETRIES:
            raise ProductionError("retry limit reached")
        shot["retry_count"] += 1
        shot["status"] = "retrying"
        shot["updated_at"] = _now()
        _audit(state, "shot.retry.queued", project_id,
               {"episode_id": episode_id, "shot_id": shot_id, "retry_count": shot["retry_count"]})
        return {"shot": copy.deepcopy(shot)}
    return _mutate(change)


def promote_shot(project_id, episode_id, shot_id):
    def change(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot["status"] != "approved" or not shot.get("selected_asset_id"):
            raise ProductionError("only an approved shot with a selected asset can be promoted")
        shot["status"] = "asset"
        shot["updated_at"] = _now()
        _audit(state, "shot.promoted", project_id,
               {"episode_id": episode_id, "shot_id": shot_id, "asset_id": shot["selected_asset_id"]})
        return {"shot": copy.deepcopy(shot)}
    return _mutate(change)


def _continuity_check_project(project, episode_id):
    episode = project.get("episodes", {}).get(str(episode_id))
    shots = sorted((episode or {}).get("shots") or [], key=lambda item: item["sequence"])
    if not shots:
        return {"status": "UNKNOWN", "reason": "no_shots", "mismatches": [], "missing": []}
    missing, mismatches = [], []
    for previous, current in zip(shots, shots[1:]):
        if current["sequence"] != previous["sequence"] + 1:
            missing.append({"from": previous["shot_id"], "to": current["shot_id"], "fields": ["sequence gap"]})
        out_state = previous.get("continuity_out") or {}
        in_state = current.get("continuity_in") or {}
        if not out_state or not in_state:
            missing.append({"from": previous["shot_id"], "to": current["shot_id"], "fields": ["continuity map"]})
            continue
        for key in sorted(set(out_state) | set(in_state)):
            if key not in out_state or key not in in_state:
                missing.append({"from": previous["shot_id"], "to": current["shot_id"], "fields": [key]})
            elif out_state[key] != in_state[key]:
                mismatches.append({"from": previous["shot_id"], "to": current["shot_id"],
                                   "field": key, "out": out_state[key], "in": in_state[key]})
    status = "FAIL" if mismatches else ("UNKNOWN" if missing else "PASS")
    return {"status": status, "reason": "continuity_mismatch" if mismatches else ("evidence_missing" if missing else "matched"),
            "mismatches": mismatches, "missing": missing,
            "shot_order": [item["shot_id"] for item in shots]}



def execute_shot_video(project_id, episode_id, shot_id, options=None):
    options = options or {}
    if not isinstance(options, dict):
        raise ProductionError("options must be an object")
    execution_id = uuid.uuid4().hex
    def reserve(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot.get("status") not in ("approved", "asset") or not shot.get("selected_asset_id"):
            raise ProductionError("video generation requires an approved image asset")
        if shot.get("video_status") not in ("not_started", "failed"):
            raise ProductionError("shot video is not retryable from status %s" % shot.get("video_status"))
        shot["video_status"] = "generating"
        shot["video_execution_id"] = execution_id
        shot["updated_at"] = _now()
        _audit(state, "shot.video.started", project_id,
               {"episode_id": episode_id, "shot_id": shot_id, "execution_id": execution_id})
        return {"shot": copy.deepcopy(shot)}
    reserved = _mutate(reserve)["shot"]
    from core import handlers
    args = {
        "item_id": reserved["selected_asset_id"],
        "prompt": reserved["prompt"],
        "negative": reserved["negative_prompt"],
        "workflow": options.get("workflow", "i2v"),
        "width": options.get("width", 832),
        "height": options.get("height", 480),
        "frames": options.get("frames", 33),
        "fps": options.get("fps", 16),
        "seed": options.get("seed", 0),
        "prefix": options.get("prefix") or "shots/%s/%s-video" % (episode_id, shot_id),
        "idem": execution_id,
    }
    for key in ("model", "steps", "cfg"):
        if options.get(key) is not None:
            args[key] = options[key]
    try:
        result = handlers.dispatch("generate_video", args)
    except Exception as exc:
        # The remote job may have started before the local transport failed.
        result = {"ok": False, "data": {"status": "UNKNOWN"},
                  "error": "video dispatch raised %s; reconcile provider history before retry" % type(exc).__name__}
    if not result.get("ok"):
        data = result.get("data") or {}
        status = "unknown" if data.get("status") == "UNKNOWN" else "failed"
        def fail(state):
            project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
            if shot.get("video_execution_id") == execution_id:
                shot["video_status"] = status
                shot["video_error"] = str(result.get("error") or "video generation failed")[:300]
                shot["updated_at"] = _now()
                _audit(state, "shot.video.failed", project_id,
                       {"episode_id": episode_id, "shot_id": shot_id, "status": status})
            return {"shot": copy.deepcopy(shot)}
        return {"ok": False, "data": _mutate(fail), "error": str(result.get("error") or "video generation failed")}
    item = (result.get("data") or {}).get("item") or {}
    video_id = item.get("id")
    if not video_id:
        def reconcile(state):
            project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
            if shot.get("video_execution_id") == execution_id:
                shot["video_status"] = "unknown"
                shot["video_error"] = "video generation returned no asset id; reconcile provider history"
                shot["updated_at"] = _now()
            return {"shot": copy.deepcopy(shot)}
        return {"ok": False, "data": _mutate(reconcile),
                "error": "video generation returned no asset id; manual reconciliation required"}
    def finish(state):
        project, _episode, shot = _shot(state, project_id, episode_id, shot_id)
        if shot.get("video_execution_id") != execution_id:
            raise ProductionError("video execution lease changed; result not attached")
        shot["video_status"] = "ready"
        shot["video_asset_id"] = str(video_id)
        shot["video_prompt_id"] = (result.get("data") or {}).get("prompt_id")
        shot["video_duration"] = (result.get("data") or {}).get("duration")
        shot["updated_at"] = _now()
        _audit(state, "shot.video.ready", project_id,
               {"episode_id": episode_id, "shot_id": shot_id, "video_asset_id": str(video_id)})
        return {"shot": copy.deepcopy(shot)}
    return {"ok": True, "data": _mutate(finish), "error": ""}



def continuity_check(project_id, episode_id):
    state = _load_state()
    project = _project(state, project_id)
    return _continuity_check_project(project, episode_id)


def stitch_plan(project_id, episode_id):
    episode = list_shots(project_id, episode_id)
    shots = sorted(episode["shots"], key=lambda item: item["sequence"])
    if not shots:
        return {"status": "UNKNOWN", "reason": "no_shots", "segments": []}
    missing = [item["shot_id"] for item in shots
               if item.get("status") not in ("approved", "asset") or not item.get("selected_asset_id")
               or item.get("video_status") != "ready" or not item.get("video_asset_id")]
    if missing:
        return {"status": "UNKNOWN", "reason": "shots_missing_approved_video", "missing": missing, "segments": []}
    cursor = 0.0
    segments = []
    for item in shots:
        duration = float(item["video_duration"]) if isinstance(item.get("video_duration"), (int, float)) and item["video_duration"] > 0 else float(item["duration_seconds"])
        segments.append({"shot_id": item["shot_id"], "image_asset_id": item["selected_asset_id"],
                         "video_asset_id": item["video_asset_id"], "sequence": item["sequence"],
                         "start_seconds": cursor, "duration_seconds": duration,
                         "end_seconds": cursor + duration})
        cursor += duration
    continuity = continuity_check(project_id, episode_id)
    return {"status": continuity["status"], "segments": segments, "duration_seconds": cursor,
            "continuity": continuity}


def execute_stitch(project_id, episode_id, fps=24):
    if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
        raise ProductionError("fps must be an integer from 1 to 60")
    plan = stitch_plan(project_id, episode_id)
    if plan["status"] != "PASS":
        return {"ok": False, "data": {"status": plan["status"], "plan": plan},
                "error": "stitch requires approved videos and PASS continuity"}
    from core import store, studio
    state = studio._state()
    paths, source_ids = [], []
    for segment in plan["segments"]:
        item = studio._find_item(state, segment["video_asset_id"])
        path = item.get("path") if item else None
        if not path or not os.path.isfile(path):
            return {"ok": False, "data": {"status": "UNKNOWN", "missing_asset_id": segment["video_asset_id"],
                                          "plan": plan}, "error": "source video file is missing"}
        paths.append(os.path.realpath(path))
        source_ids.append(segment["video_asset_id"])
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"ok": False, "data": {"status": "UNKNOWN", "plan": plan},
                "error": "ffmpeg is not installed; no video was rendered"}
    render_key = hashlib.sha256((str(project_id) + "\\0" + str(episode_id) + "\\0" +
                                 "|".join(source_ids) + "|fps=" + str(fps)).encode("utf-8")).hexdigest()[:24]
    data_root = os.path.realpath(store.DATA_DIR)
    output_dir = os.path.realpath(os.path.join(data_root, "production", "renders"))
    if os.path.commonpath((data_root, output_dir)) != data_root:
        raise ProductionError("render output path escapes product data directory")
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, "render_%s.mp4" % render_key)
    existing = next((item for item in state.get("items", [])
                     if item.get("path") == output_path and os.path.isfile(output_path)), None)
    if existing:
        return {"ok": True, "data": {"item": existing, "path": output_path,
                                     "render_key": render_key, "reused": True}, "error": ""}
    fd, list_path = tempfile.mkstemp(prefix=".concat_", suffix=".txt", dir=output_dir)
    os.close(fd)
    temp_output = os.path.join(output_dir, ".render_%s_%s.tmp.mp4" % (render_key, uuid.uuid4().hex[:8]))
    try:
        with open(list_path, "w", encoding="utf-8") as handle:
            for path in paths:
                safe_path = path.replace("\\", "/").replace("'", "'\\''")
                handle.write("file '%s'\n" % safe_path)
        proc = subprocess.run(
            [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", list_path,
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps),
             "-c:a", "aac", "-movflags", "+faststart", temp_output],
            capture_output=True, text=True, timeout=1800)
        if proc.returncode != 0:
            return {"ok": False, "data": {"status": "FAIL", "render_key": render_key,
                                          "stderr": (proc.stderr or "")[-1000:]},
                    "error": "ffmpeg concat failed"}
        if not os.path.isfile(temp_output) or os.path.getsize(temp_output) <= 0:
            return {"ok": False, "data": {"status": "UNKNOWN", "render_key": render_key},
                    "error": "ffmpeg returned success but output file is missing or empty"}
        os.replace(temp_output, output_path)
    except subprocess.TimeoutExpired:
        return {"ok": False, "data": {"status": "UNKNOWN", "render_key": render_key},
                "error": "ffmpeg timed out; inspect render output before retry"}
    finally:
        for path in (list_path, temp_output):
            try:
                os.unlink(path)
            except OSError:
                pass
    item = studio.add_item_transactional("video", output_path, {
        "format": "mp4", "duration": plan["duration_seconds"], "fps": fps,
        "project_id": project_id, "episode_id": episode_id, "render_key": render_key,
        "source_video_ids": source_ids,
    })
    return {"ok": True, "data": {"item": item, "path": output_path,
                                 "render_key": render_key, "plan": plan}, "error": ""}


def dispatch(cmd, args, _caller="agent"):
    if cmd == "production.project.create":
        return {"ok": True, "data": create_project(args.get("project_id"), args.get("name")), "error": ""}
    if cmd == "production.project.get":
        return {"ok": True, "data": {"project": get_project(args.get("project_id"))}, "error": ""}
    if cmd == "production.workflow.get":
        return {"ok": True, "data": {"workflow": get_workflow(args.get("project_id"))}, "error": ""}
    if cmd == "production.workflow.submit":
        result = submit_stage(args.get("project_id"), args.get("stage_id"),
                              args.get("artifact"), args.get("evidence"),
                              _trusted_human=(_caller == "webui"))
        return {"ok": True, "data": result, "error": ""}
    if cmd == "production.workflow.advance":
        result = advance_stage(args.get("project_id"))
        if result.get("blocked") is True:
            return {"ok": False, "data": result, "error": result.get("reason", "continuity gate blocked")}
        return {"ok": True, "data": result, "error": ""}
    if cmd == "production.workflow.skip":
        return {"ok": True, "data": skip_stage(args.get("project_id"), args.get("stage_id"),
                                                args.get("reason")), "error": ""}
    if cmd == "production.workflow.goto":
        return {"ok": True, "data": goto_stage(args.get("project_id"), args.get("stage_id")), "error": ""}
    if cmd == "production.shots.add":
        result = add_shots(args.get("project_id"), args.get("episode_id"),
                           args.get("shots"), args.get("request_id"))
        return {"ok": True, "data": result, "error": ""}
    if cmd == "production.shots.list":
        return {"ok": True, "data": list_shots(args.get("project_id"), args.get("episode_id")), "error": ""}
    if cmd == "production.shot.update":
        return {"ok": True, "data": update_shot(args.get("project_id"), args.get("episode_id"),
                                                 args.get("shot_id"), args.get("updates")), "error": ""}
    if cmd == "production.shot.execute":
        return execute_shot(args.get("project_id"), args.get("episode_id"),
                            args.get("shot_id"), args.get("options"))
    if cmd == "production.shot.video":
        return execute_shot_video(args.get("project_id"), args.get("episode_id"),
                                  args.get("shot_id"), args.get("options"))
    if cmd == "production.shot.review":
        return {"ok": True, "data": review_shot(args.get("project_id"), args.get("episode_id"),
                                                 args.get("shot_id"), args.get("decision"),
                                                 args.get("candidate_id")), "error": ""}
    if cmd == "production.shot.retry":
        return {"ok": True, "data": retry_shot(args.get("project_id"), args.get("episode_id"),
                                                args.get("shot_id")), "error": ""}
    if cmd == "production.shot.promote":
        return {"ok": True, "data": promote_shot(args.get("project_id"), args.get("episode_id"),
                                                  args.get("shot_id")), "error": ""}
    if cmd == "production.continuity.check":
        return {"ok": True, "data": continuity_check(args.get("project_id"), args.get("episode_id")), "error": ""}
    if cmd == "production.stitch.plan":
        return {"ok": True, "data": stitch_plan(args.get("project_id"), args.get("episode_id")), "error": ""}
    if cmd == "production.stitch.execute":
        return execute_stitch(args.get("project_id"), args.get("episode_id"), args.get("fps", 24))
    return {"ok": False, "data": {}, "error": "unknown production operation: %s" % cmd}
