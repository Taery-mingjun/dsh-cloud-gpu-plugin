# -*- coding: utf-8 -*-
"""Server-side action permission registry (explicit, default-deny).

Every dispatchable command must be registered here with exactly one primary
level: read_only / write / spend / irreversible / human_review.
Unregistered commands return "deny" and Agent callers are refused by
core.handlers.dispatch -- there is no implicit "write" fallback.

Agent (MCP/CLI) callers may run read_only and write commands only.
spend / irreversible / human_review commands must originate from the
authenticated WebUI session (server-side determination, see core.api.h_op).
Conditional commands: review_gate and engine.flow are registered as write
for their query/preparation form and escalate to human_review when the
arguments carry an actual decision (see command_permission).
addon.call is registered as write only as a gateway: the inner op is
re-checked through dispatch and can never inherit WebUI privilege.
"""

PERMISSION_LEVELS = ("read_only", "write", "spend", "irreversible", "human_review", "deny")

# Explicit registry: handlers.CMDS union mcp_server.TOOL_TO_CMD values.
# tests/test_mcp_permissions.py asserts this set stays exactly in sync;
# adding a command without registering it here fails that test.
COMMAND_PERMISSIONS = {
    "wizard.status": "read_only",
    "wizard.next": "write",
    "wizard.reset": "irreversible",
    "step.list": "read_only",
    "step.show": "read_only",
    "adapter.list": "read_only",
    "health": "read_only",
    "version": "read_only",
    "flywheel.consume": "write",
    "flywheel.rates": "read_only",
    "cookie.status": "read_only",
    "cookie.probe": "read_only",
    "sched.status": "read_only",
    "sched.tick": "irreversible",
    "doctor.diagnose": "read_only",
    "experience.submit": "write",
    "experience.list": "read_only",
    "methodology.list": "read_only",
    "methodology.get": "read_only",
    "capability.package.list": "read_only",
    "capability.package.get": "read_only",
    "capability.package.import": "human_review",
    "matrix.submit": "write",
    "matrix.list": "read_only",
    "feedback.consent": "human_review",
    "feedback.status": "read_only",
    "feedback.preview": "read_only",
    "feedback.stage": "write",
    "product.entry": "read_only",
    "agent.manifest": "read_only",
    "engine.list": "read_only",
    "engine.get": "read_only",
    "engine.flow": "write",
    "engine.regen": "spend",
    "engine.variants": "spend",
    "engine.adjust": "spend",
    "engine.submit": "spend",
    "model.matrix_query": "read_only",
    "model.select": "write",
    "provider.list": "read_only",
    "provider.health": "read_only",
    "register": "human_review",
    "collect_points": "human_review",
    "open_card": "spend",
    "deploy": "spend",
    "stop_card": "spend",
    "generate_image": "spend",
    "generate_video": "spend",
    "adjust": "spend",
    "review.precheck": "read_only",
    "review_gate": "write",
    "canvas.nodes": "read_only",
    "canvas.edit": "write",
    "addon.call": "write",
    "repro.capture": "write",
    "repro.replay": "write",
    "repro.variants": "write",
    "repro.slots.extract": "read_only",
    "repro.slots.apply": "write",
    "repro.slots.help": "read_only",
    "repro.sidecar.build": "write",
    "repro.sidecar.validate": "read_only",
    "repro.sidecar.save": "write",
    "repro.sidecar.load": "read_only",
    "production.project.create": "write",
    "production.project.get": "read_only",
    "production.workflow.get": "read_only",
    "production.workflow.submit": "write",
    "production.workflow.advance": "write",
    "production.workflow.skip": "write",
    "production.workflow.goto": "write",
    "production.shots.add": "write",
    "production.shots.list": "read_only",
    "production.shot.update": "write",
    "production.shot.execute": "spend",
    "production.shot.review": "human_review",
    "production.shot.retry": "spend",
    "production.shot.promote": "human_review",
    "production.shot.video": "spend",
    "production.continuity.check": "read_only",
    "production.stitch.plan": "read_only",
    "production.stitch.execute": "spend",
    "gallery.list": "read_only",
    "gallery.get": "read_only",
    "gallery.refresh": "write",
    "gallery.stats": "read_only",
    "gallery.favorite": "human_review",
    "gallery.edit": "write",
    "gallery.favorite_group.create": "write",
    "gallery.favorite_group.list": "read_only",
    "gallery.favorite_group.delete": "irreversible",
    "gallery.favorite_group.asset": "write",
    "gallery.tag": "human_review",
    "gallery.meta": "write",
    "gallery.dedup.report": "read_only",
    "gallery.trash": "human_review",
    "gallery.trash.list": "read_only",
    "gallery.restore": "human_review",
    "gallery.materialize": "human_review",
    "discover": "read_only",
    "flywheel": "read_only",
    "production.skills.list": "read_only",
    "production.skills.get": "read_only",
    # ---- 作品集树 7 op（ADR-003：软删/恢复须人工确认） ----
    "portfolio.tree.get": "read_only",
    "portfolio.node.create": "write",
    "portfolio.node.rename": "write",
    "portfolio.node.move": "write",
    "portfolio.node.reorder": "write",
    "portfolio.node.soft_delete": "human_review",
    "portfolio.node.restore": "human_review",
    # ---- DIY 布局 3 op（ADR-004） ----
    "settings.layout.get": "read_only",
    "settings.layout.set": "write",
    "settings.layout.reset": "write",
    "remote.target.list": "read_only",
    "remote.target.register": "human_review",
    "remote.command.execute": "human_review",
    "remote.sftp.transfer": "human_review",
    "remote.credential.status": "read_only",
    "remote.credential.store": "human_review",
    "remote.credential.delete": "human_review",
}

# Derived views (kept for existing callers/tests; registry above is the source).
READ_ONLY_COMMANDS = frozenset(c for c, p in COMMAND_PERMISSIONS.items() if p == "read_only")
WRITE_COMMANDS = frozenset(c for c, p in COMMAND_PERMISSIONS.items() if p == "write")
SPEND_COMMANDS = frozenset(c for c, p in COMMAND_PERMISSIONS.items() if p == "spend")
IRREVERSIBLE_COMMANDS = frozenset(c for c, p in COMMAND_PERMISSIONS.items() if p == "irreversible")
HUMAN_REVIEW_COMMANDS = frozenset(c for c, p in COMMAND_PERMISSIONS.items() if p == "human_review")
# Backwards-compatible alias (pre-rename name).
HUMAN_DECISION_COMMANDS = HUMAN_REVIEW_COMMANDS

_AGENT_ALLOWED = frozenset({"read_only", "write"})


def command_permission(cmd, args=None):
    """Primary permission level for cmd, or "deny" if unregistered."""
    args = args if isinstance(args, dict) else {}
    if cmd == "review_gate" and args.get("decision") in ("approved", "rejected"):
        return "human_review"
    if cmd == "engine.flow" and args.get("to") in ("approved", "rejected", "asset"):
        return "human_review"
    return COMMAND_PERMISSIONS.get(cmd, "deny")


def agent_allowed(cmd, args=None):
    """True iff an Agent (MCP/CLI/addon) caller may execute this invocation."""
    return command_permission(cmd, args) in _AGENT_ALLOWED


def requires_human_confirmation(cmd, args=None):
    """True iff this invocation needs the authenticated WebUI session.

    Covers spend, irreversible and human_review (including conditional
    decisions). Unregistered commands also return True so legacy callers
    fail closed; dispatch reports them distinctly as permission="deny".
    """
    return command_permission(cmd, args) not in _AGENT_ALLOWED


def human_confirmation_error(cmd, args=None):
    permission = command_permission(cmd, args)
    # Preserve the established API vocabulary while the internal registry uses
    # the more precise human_review level. This is a presentation alias only:
    # authorization decisions continue to use command_permission().
    public_permission = "human_decision" if permission == "human_review" else permission
    return {
        "need_human": permission != "deny",
        "permission": public_permission,
        "cmd": cmd,
        "instruction": (
            "未登记命令已默认拒绝；请先在 core/permissions.py 显式登记权限等级。"
            if permission == "deny" else
            "请在工作台界面确认该操作；Agent 只能提供建议，不能代替用户决定。"
        ),
    }
