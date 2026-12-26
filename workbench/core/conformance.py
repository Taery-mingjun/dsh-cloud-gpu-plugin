# -*- coding: utf-8 -*-
"""Machine-readable Agent/workflow conformance protocol exposed by the local Workbench."""
import copy

_SPEC = {
    "protocol_version": "1.0",
    "asset_contract_version": "1.0",
    "package_contract_version": "0.1",
    "required_discovery": [
        "GET /api/agent_spec",
        "GET /api/agent_conformance/spec",
        "GET /api/projects",
        "GET /api/backup/status",
        "GET /api/data-updates/status",
        "GET /api/portfolio/tree",
        "GET /api/gallery/assets",
        "GET /api/gallery/asset?asset_id=<asset-id>",
        "GET /api/experience",
        "GET /api/experience/search?q=<query>",
        "GET /api/capability-packages",
        "GET /api/flywheel/rates",
        "GET /api/workflows",
        "GET /api/recipes",
        "GET /api/public-defaults/workflows",
        "GET /api/public-defaults/workflow?recipe_id=<recipe-id>",
        "GET /api/methodology",
        "GET /api/matrix",
    ],
    "workflow_alignment_statuses": ["ALIGNED", "PARTIAL", "MISSING", "INCOMPATIBLE", "UNKNOWN"],
    "gap_categories": [
        "CAPABILITY_MISSING", "DATA_MISSING", "CONTRACT_MISMATCH",
        "PERMISSION_MISSING", "ENVIRONMENT_MISSING", "EVIDENCE_MISSING",
        "HUMAN_DECISION_REQUIRED",
    ],
    "evidence_statuses": ["PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"],
    "quality_tiers": ["Q1", "Q2", "Q3", "Q4", "Q5"],
    "compute_precision_is_separate_from_quality_tier": True,
    "preflight_required": [
        "task_goal_and_acceptance",
        "existing_workflow_id_and_version",
        "workflow_mapping_and_gaps",
        "asset_relation_completeness",
        "prompt_and_work_asset_metadata",
        "gpu_task_quality_and_precision_compatibility",
        "tool_and_permission_scope",
        "asset_return_and_backup_plan",
        "current_backup_status_and_verification",
        "human_decisions_required",
    ],
    "postflight_required": [
        "actual_asset_ids_and_versions",
        "actual_model_workflow_script_and_parameters",
        "execution_receipts_and_output_hashes",
        "quality_and_human_review_results",
        "failures_rework_and_differences",
        "new_private_gap_and_experience_candidates",
    ],
    "hard_rules": [
        "Do not replace or silently rewrite the user's existing workflow.",
        "Do not alter upstream locked artifacts without explicit approval.",
        "Do not infer permissions from read access.",
        "Do not start paid GPU work or external actions without authorization.",
        "Do not execute scripts embedded in creative asset packages.",
        "Do not claim PASS without retrievable evidence.",
        "Do not upload private assets or prompts without explicit sharing consent.",
        "Return UNKNOWN when tools, data, compatibility, or evidence are unavailable.",
    ],
}


def get_spec():
    """Return a defensive copy of the public conformance protocol."""
    return copy.deepcopy(_SPEC)
