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
        "GET /api/agent_tools/manifest",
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
    "agent_entry_sequence": ["read_manifest", "inventory_assets", "map_capabilities", "report_gaps", "preflight_and_user_authorization", "write_back_evidence"],
    "hard_rules": [
        "Do not replace or silently rewrite the user's existing workflow.",
        "Do not alter upstream locked artifacts without explicit approval.",
        "Do not infer permissions from read access.",
        "Do not start paid GPU work or external actions without authorization.",
        "Do not execute scripts embedded in creative asset packages.",
        "Do not claim PASS without retrievable evidence.",
        "Do not upload private assets or prompts without explicit sharing consent.",
        "Return UNKNOWN when tools, data, compatibility, or evidence are unavailable.",
        "Only loopback GET allowlisted tools may be exposed to Agents; never proxy arbitrary /api/op.",
        "Never expose write tokens to browsers or unauthorized Agents.",
        "Executable plugins remain isolated pending review; asset scripts are data and never auto-executed.",
    ],
}


def get_spec():
    """Return a defensive copy of the public conformance protocol."""
    return copy.deepcopy(_SPEC)

# Host tool registry contract. Paths are fixed server routes; tools never accept a URL/path.
_READ_ONLY_TOOLS = [
    {"name":"cloud_gpu_workbench_overview","method":"GET","path":["/api/health","/api/home/status","/api/projects","/api/batches","/api/backup/status"],"parameters":{},"returns":"object: health/home/projects/batches/backup status; each section READY or UNKNOWN"},
    {"name":"cloud_gpu_workbench_manifest","method":"GET","path":["/api/agent_spec"],"parameters":{},"returns":"agent manifest object"},
    {"name":"cloud_gpu_workbench_list_projects","method":"GET","path":["/api/projects"],"parameters":{},"returns":"{items: Project[]}"},
    {"name":"cloud_gpu_workbench_list_batches","method":"GET","path":["/api/batches"],"parameters":{},"returns":"{items: Batch[]}"},
    {"name":"cloud_gpu_workbench_get_matrix","method":"GET","path":["/api/matrix"],"parameters":{},"returns":"matrix status; absent/unverified entries remain UNKNOWN"},
    {"name":"cloud_gpu_workbench_query_matrix","method":"GET","path":["/api/matrix/query"],"parameters":{"gpu_id":"string?","precision_tier":"string?","task_type":"string?","quality_tier":"Q1|Q2|Q3|Q4|Q5?"},"returns":"matching verified matrix entries or UNKNOWN"},
    {"name":"cloud_gpu_workbench_list_public_workflow_templates","method":"GET","path":["/api/public-defaults/workflows"],"parameters":{},"returns":"sanitized PRODUCT_DEFAULT templates"},
    {"name":"cloud_gpu_workbench_get_public_workflow_template","method":"GET","path":["/api/public-defaults/workflow"],"parameters":{"recipe_id":"string, 3..128"},"returns":"one sanitized template; data only"},
    {"name":"cloud_gpu_workbench_list_workflows","method":"GET","path":["/api/workflows"],"parameters":{},"returns":"local workflow list"},
    {"name":"cloud_gpu_workbench_get_leaderboard_status","method":"GET","path":["/api/leaderboard"],"parameters":{},"returns":"leaderboard status; unconfigured service is UNKNOWN/SERVER_NOT_CONFIGURED"},
    {"name":"cloud_gpu_workbench_get_agent_tools_manifest","method":"GET","path":["/api/agent_tools/manifest"],"parameters":{},"returns":"machine-readable Host read-only tool registry"},
    {"name":"cloud_gpu_workbench_get_conformance_spec","method":"GET","path":["/api/agent_conformance/spec"],"parameters":{},"returns":"this conformance protocol object"},
    {"name":"cloud_gpu_workbench_get_methodology","method":"GET","path":["/api/methodology"],"parameters":{},"returns":"product-owned public methodology"},
    {"name":"cloud_gpu_workbench_list_recipes","method":"GET","path":["/api/recipes"],"parameters":{},"returns":"local recipe list"},
    {"name":"cloud_gpu_workbench_get_workflow","method":"GET","path":["/api/workflow/{workflow_id}"],"parameters":{"workflow_id":"^[A-Za-z0-9._-]{1,128}$"},"returns":"one workflow object"},
    {"name":"cloud_gpu_workbench_get_backup_status","method":"GET","path":["/api/backup/status"],"parameters":{},"returns":"local backup status"},
    {"name":"cloud_gpu_workbench_get_data_update_status","method":"GET","path":["/api/data-updates/status"],"parameters":{},"returns":"signed public-data update status"},
    {"name":"cloud_gpu_workbench_get_portfolio_tree","method":"GET","path":["/api/portfolio/tree"],"parameters":{},"returns":"local portfolio hierarchy"},
    {"name":"cloud_gpu_workbench_list_gallery_assets","method":"GET","path":["/api/gallery/assets"],"parameters":{"kind":"image|video?","q":"string <=128?","limit":"integer 1..5000?"},"returns":"local asset metadata list"},
    {"name":"cloud_gpu_workbench_get_gallery_asset","method":"GET","path":["/api/gallery/asset"],"parameters":{"asset_id":"^lib-[0-9a-f]{24}$"},"returns":"{ok:true,item:asset metadata,sha256,size_bytes,media_type}"},
    {"name":"cloud_gpu_workbench_list_experience","method":"GET","path":["/api/experience"],"parameters":{},"returns":"current user-local experience list"},
    {"name":"cloud_gpu_workbench_search_experience","method":"GET","path":["/api/experience/search"],"parameters":{"query":"string 1..256"},"returns":"matching user-local experience records"},
    {"name":"cloud_gpu_workbench_get_flywheel_rates","method":"GET","path":["/api/flywheel/rates"],"parameters":{},"returns":"local flywheel contribution rates"},
    {"name":"cloud_gpu_workbench_list_capability_packages","method":"GET","path":["/api/capability-packages"],"parameters":{},"returns":"installed package metadata and verification status"},
    {"name":"cloud_gpu_workbench_get_capability_package","method":"GET","path":["/api/capability-package"],"parameters":{"package_id":"^[a-z0-9][a-z0-9._-]{2,127}$","version":"semantic version"},"returns":"one installed package metadata/document"},
]


def get_agent_tools_manifest():
    """Return a defensive copy of the DSH Host read-only tool contract."""
    return copy.deepcopy({
        "manifest_version": "1.0",
        "host": "DSH Cordis tools registry",
        "transport": {"method": "GET only", "base_url": "http://127.0.0.1:8199", "loopback_only": True,
                      "arbitrary_url": False, "arbitrary_api_op": False},
        "tools": _READ_ONLY_TOOLS,
        "error_envelope": {"ok": "boolean", "data": "object|null", "error": "string",
                           "code": "stable string", "request_id": "string", "protocol_version": 1},
        "important_codes": ["SERVER_NOT_CONFIGURED", "UNKNOWN", "UNAUTHORIZED", "FORBIDDEN",
                            "PAYLOAD_TOO_LARGE", "BAD_REQUEST", "SERVICE_UNAVAILABLE", "NOT_READY", "UPSTREAM_TIMEOUT"],
        "writes": {"available_through_read_tools": False, "requires_preflight": True,
                   "requires_explicit_user_authorization": True, "write_token_exposed_to_agent": False},
        "untrusted_content": {"executable_plugins": "isolated_pending_review",
                              "asset_scripts": "data_only_never_auto_execute"},
    })

