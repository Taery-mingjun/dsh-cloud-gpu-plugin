# -*- coding: utf-8 -*-
"""云GPU开发工作台 · CLI/MCP 共用的唯一逻辑入口 dispatch（worker E）。

CCG 五要素:
  C 条件 = cmd ∈ 8 个契约命令，参数走 args dict；wizard/adapters/config/data 可用
  C 目标 = CLI 与 MCP 不造平行实现（WIZARD-CONTRACT §4 / 统合律）
  G 动作 = dispatch(cmd, args) 分派到 wizard / adapters / config / data
  G 判据 = 统一 {"ok":bool,"data":...,"error":""} · 纯函数式不碰 stdin/stdout/HTTP
  B 边界 = IO 传输留给 worker F；adapter 未就绪时兜底空表+error 不崩

导入兼容两种 sys.path 布局：ROOT 在 path（from core import wizard）或 core/ 在 path
（import wizard）。worker F 的 CLI/MCP 两种都能用。
"""
import json
import os

from core.permissions import (
    COMMAND_PERMISSIONS,
    agent_allowed,
    command_permission,
    human_confirmation_error,
    requires_human_confirmation,
)

try:
    from core import wizard as W
except Exception:  # core/ 直接入 sys.path 时
    import wizard as W

DATA_DIR = W.DATA_DIR

CMDS = (
    "wizard.status", "wizard.next", "wizard.reset",
    "step.list", "step.show", "adapter.list", "health", "version",
    # ---- 四套常驻机制（MECHANISMS-CONTRACT §4/§5，lead 统合接线） ----
    "flywheel.consume", "flywheel.rates",
    "cookie.status", "cookie.probe",
    "sched.status", "sched.tick",
    "doctor.diagnose",
    "experience.submit", "experience.list", "methodology.list", "methodology.get",
    "capability.package.list", "capability.package.get", "capability.package.import",
    "matrix.submit", "matrix.list",
    "feedback.consent", "feedback.status", "feedback.preview", "feedback.stage",
    # ---- 产品化零配置启动面板（PRODUCT-CONTRACT §3/§5，lead 集成接线） ----
    "product.entry",
    # ---- harness 无关 agent 能力声明层（AGENT-EXECUTION-CONTRACT §2，单一真源） ----
    "agent.manifest",
    # ---- 执行层桥接 7 op（AGENT-EXECUTION-CONTRACT §2.4，通过可选 EngineProvider） ----
    "engine.list", "engine.get", "engine.flow", "engine.regen",
    "engine.variants", "engine.adjust", "engine.submit",
    # ---- 功能层 16 op（全链路真实现，core/studio.py） ----
    "model.matrix_query", "model.select",
    "provider.list", "provider.health",
    "register", "collect_points", "open_card", "deploy", "stop_card",
    "generate_image", "generate_video", "adjust",
    "review.precheck", "review_gate",
    "canvas.nodes", "canvas.edit", "addon.call",
    "repro.capture", "repro.replay", "repro.variants", "repro.slots.extract",
    "repro.slots.apply", "repro.slots.help", "repro.sidecar.build", "repro.sidecar.validate",
    "repro.sidecar.save", "repro.sidecar.load",
    "production.project.create", "production.project.get", "production.workflow.get",
    "production.workflow.submit", "production.workflow.advance", "production.workflow.skip",
    "production.workflow.goto", "production.shots.add", "production.shots.list",
    "production.shot.update", "production.shot.execute", "production.shot.review",
    "production.shot.retry", "production.shot.promote", "production.shot.video",
    "production.continuity.check", "production.stitch.plan", "production.stitch.execute",
    "gallery.list", "gallery.get", "gallery.refresh", "gallery.stats", "gallery.favorite", "gallery.edit",
    "gallery.favorite_group.create", "gallery.favorite_group.list", "gallery.favorite_group.delete",
    "gallery.favorite_group.asset",
    "gallery.tag", "gallery.meta", "gallery.dedup.report", "gallery.trash",
    "gallery.trash.list", "gallery.restore", "gallery.materialize",
    # ---- 作品集树 7 op（ADR-003，data/portfolio_tree.json） ----
    "portfolio.tree.get", "portfolio.node.create", "portfolio.node.rename",
    "portfolio.node.move", "portfolio.node.reorder",
    "portfolio.node.soft_delete", "portfolio.node.restore",
    # ---- DIY 布局 3 op（ADR-004，data/workspace_layout.json） ----
    "settings.layout.get", "settings.layout.set", "settings.layout.reset",
    "remote.target.list", "remote.target.register", "remote.command.execute", "remote.sftp.transfer",
    "remote.credential.status", "remote.credential.store", "remote.credential.delete",
)


def _ok(data):
    return {"ok": True, "data": data, "error": ""}


def _err(msg, data=None):
    return {"ok": False, "data": {} if data is None else data, "error": str(msg)}


def _adapter_list():
    """调 core/adapters.py 的 ADAPTERS；worker G 未落地时兜底空表 + error，不崩。"""
    try:
        try:
            from core import adapters as A
        except Exception:
            import adapters as A
        reg = getattr(A, "ADAPTERS", None)
        if reg is None and hasattr(A, "list_adapters"):
            items = A.list_adapters()
        elif isinstance(reg, dict):
            items = list(reg.values())
        elif isinstance(reg, (list, tuple)):
            items = list(reg)
        else:
            items = []
        return _ok(items)
    except Exception as e:
        return _err("adapter 层未就绪（%s）" % type(e).__name__, [])


def _health():
    """探 data 目录可读 + 种子 json 可解析；运行态文件缺失=首启未生成，不判红，
    但存在却损坏仍判红（诚实区分未生成与已损坏）。"""
    readable = os.path.isdir(DATA_DIR) and os.access(DATA_DIR, os.R_OK)
    seed_files = ("experience.json",)
    optional_seed_files = ("recipes.json", "workflows.json")
    runtime_files = ("config.json", "wizard_state.json")
    parse = {}
    runtime_missing = []
    optional_missing = []
    for name in seed_files + optional_seed_files + runtime_files:
        path = os.path.join(DATA_DIR, name)
        if name in optional_seed_files and not os.path.isfile(path):
            parse[name] = True
            optional_missing.append(name)
            continue
        if name in runtime_files and not os.path.isfile(path):
            parse[name] = True
            runtime_missing.append(name)
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                json.load(fh)
            parse[name] = True
        except (OSError, ValueError, UnicodeDecodeError):
            parse[name] = False
    payload = {"data_dir_readable": readable, "json_parse": parse,
               "runtime_missing": runtime_missing, "optional_seed_missing": optional_missing}
    if readable and all(parse.values()):
        return _ok(payload)
    return _err("health 检查未过", payload)


def _store():
    """返回 core.store 模块作 duck-typed store（flywheel/doctor 的 _pick 支持 hasattr）。"""
    try:
        from core import store as S
    except Exception:
        import store as S
    return S


_SCHED_SINGLETON = None


def _sched():
    """模块级 Scheduler 单例（不依赖 worker 提供 default_scheduler 接口）。

    L3 修复：旧版创建的 Scheduler 从未注册任何任务，sched.status 恒返回空 {} =
    "定时器空壳"。首次创建时注册一个纯内存心跳任务（回调只累加计数，
    不碰磁盘/网络/凭据），让定时机制有真实、可判红判绿的消费者。
    """
    global _SCHED_SINGLETON
    if _SCHED_SINGLETON is None:
        try:
            from core import scheduler as SC
        except Exception:
            import scheduler as SC
        inst = SC.Scheduler()
        # 纯内存心跳：注册一个每分钟到点的任务，回调无副作用。
        try:
            def _heartbeat():
                return True
            if not inst.register("forge.heartbeat", 60.0, _heartbeat, enabled=True):
                pass  # 已存在同名任务时保持幂等
        except Exception:
            pass  # 注册失败不阻断单例返回，status 仍能读出真实状态
        _SCHED_SINGLETON = inst
    return _SCHED_SINGLETON


def _version():
    """读 config.version；读不到才兜底 0.0.1（不假绿篡改真值）。"""
    try:
        with open(os.path.join(DATA_DIR, "config.json"), "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        v = cfg.get("version", "0.0.1")
    except Exception:
        v = "0.0.1"
    return _ok({"version": v})


def _addon_host_dispatch(inner_cmd, inner_args=None, **_ignored):
    """Host callback handed to addons: always Agent-level, re-checked.

    Addons receive this bound closure instead of dispatch itself, so an
    addon can never pass caller="webui" (or _caller=...) to inherit WebUI
    privilege; spend / irreversible / human_review / unregistered inner
    commands are refused exactly as for MCP/CLI Agent callers.
    """
    return dispatch(inner_cmd, inner_args, _caller="agent")


def dispatch(cmd, args=None, _caller="agent", caller=None):
    """cmd ∈ CMDS；返回 {"ok":bool,"data":...,"error":""}。纯逻辑，不碰 IO 传输。

    _caller is an internal trusted parameter: only server-side code that has
    already authenticated the WebUI session (core.api.h_op via review_auth
    cookie) may pass _caller="webui". MCP/CLI always run as "agent".
    The legacy caller= keyword and any args["caller"] field are ignored --
    caller identity is never taken from client-supplied data.
    """
    if not isinstance(cmd, str) or not cmd.strip():
        return _err("cmd must be a non-empty string")
    cmd = cmd.strip()
    if args is None:
        args = {}
    elif not isinstance(args, dict):
        return _err("args must be an object")
    if "caller" in args or "_caller" in args:
        args = {k: v for k, v in args.items() if k not in ("caller", "_caller")}
    trusted_caller = "webui" if _caller == "webui" else "agent"
    if trusted_caller != "webui" and not agent_allowed(cmd, args):
        if command_permission(cmd, args) == "deny":
            return _err("unregistered command denied by default",
                        human_confirmation_error(cmd, args))
        return _err("human confirmation required", human_confirmation_error(cmd, args))
    try:
        if cmd == "wizard.status":
            st = W.load_state()
            return _ok({"current_step": st["current_step"],
                        "version": st["version"],
                        "steps": st["steps"]})

        if cmd == "wizard.next":
            n = args.get("n")
            if n is None:
                n = W.load_state()["current_step"]
            # 客户端不得提交 readback/evidence；只接受服务端独立验证结果。
            if "readback" in args or "evidence" in args:
                return _err("禁止客户端提交完成凭据；必须运行服务端步骤验证器。")
            r = W.advance(n)
            if r.get("ok"):
                return _ok({"step": r["step"], "status": r.get("status"),
                            "current_step": r["current_step"], "state": r["state"]})
            return _err(r.get("reason", "验证未通过"),
                        {"step": r.get("step"), "status": r.get("status", "UNKNOWN"),
                         "reason": r.get("reason")})

        if cmd == "wizard.reset":
            return _ok(W.reset())

        if cmd == "step.list":
            return _ok(W.list_steps())

        if cmd == "step.show":
            info = W.step_info(args.get("n"))
            return _ok(info) if info else _err("no such step: %s" % args.get("n"))

        if cmd == "adapter.list":
            return _adapter_list()

        if cmd == "health":
            return _health()

        if cmd == "version":
            return _version()

        # ---- 复利机制（复用 core/flywheel.py，唯一入口） ----
        if cmd == "flywheel.rates":
            try:
                from core import flywheel as F
                return _ok(F.compute_rates(None))
            except Exception as e:
                return _err("flywheel.rates 失败（%s）" % type(e).__name__)

        if cmd == "flywheel.consume":
            try:
                from core import flywheel as F
                event = args.get("event", args)
                ok, eid, rates = F.consume(None, event)
                return _ok({"event_id": eid, "rates": rates}) if ok else _err(
                    "consume 未达判据", {"rates": rates})
            except Exception as e:
                return _err("flywheel.consume 失败（%s）" % type(e).__name__)

        # ---- cookie 保活（对接 core/cookie.py，未就绪兜底不崩） ----
        if cmd == "cookie.status":
            try:
                from core import cookie as CK
                return _ok(CK.status(_store()))
            except Exception as e:
                return _err("cookie 模块未就绪（%s）" % type(e).__name__, {a: {"freshness": "UNKNOWN"} for a in ("A", "B", "C")})
        if cmd == "cookie.probe":
            try:
                from core import cookie as CK
                r = CK.probe(_store())
                return _ok(r) if r.get("ok") else _err("cookie probe 未过", r)
            except Exception as e:
                return _err("cookie 模块未就绪（%s）" % type(e).__name__)

        # ---- 定时机制（对接 core/scheduler.py） ----
        if cmd == "sched.status":
            try:
                return _ok(_sched().status())
            except Exception as e:
                return _err("scheduler 模块未就绪（%s）" % type(e).__name__, {})
        if cmd == "sched.tick":
            try:
                return _ok({"fired": _sched().tick(now=args.get("now"))})
            except Exception as e:
                return _err("scheduler 模块未就绪（%s）" % type(e).__name__)

        # ---- AI 自主排障（对接 core/doctor.py） ----
        if cmd == "doctor.diagnose":
            try:
                from core import doctor as D
                r = D.diagnose(args.get("symptom", ""), store=_store())
                return _ok(r) if r.get("ok") else _err(r.get("detail", "诊断未达判据"), r)
            except Exception as e:
                return _err("doctor 模块未就绪（%s）" % type(e).__name__)

        # ---- 用户矩阵贡献：本机私有暂存，不参与维护者排行榜 ----
        if cmd == "matrix.submit":
            try:
                from core import user_matrix as UM
                candidate = args.get("candidate")
                if not isinstance(candidate, dict):
                    return _err("candidate must be an object")
                return UM.submit(candidate)
            except Exception as e:
                return _err("matrix.submit failed (%s)" % type(e).__name__)
        if cmd == "matrix.list":
            try:
                from core import user_matrix as UM
                return _ok(UM.list_submissions())
            except Exception as e:
                return _err("matrix.list failed (%s)" % type(e).__name__)

        # ---- 用户反馈许可：分范围明确授权；默认关闭；只本地预览/暂存，不自动上传 ----
        if cmd == "feedback.consent":
            try:
                from core import feedback_consent as FC
                scope = args.get("scope")
                accepted = args.get("accepted")
                if not isinstance(accepted, bool):
                    return _err("accepted must be an explicit boolean")
                return FC.set_consent(scope, accepted)
            except Exception as e:
                return _err("feedback.consent failed (%s)" % type(e).__name__)
        if cmd == "feedback.status":
            try:
                from core import feedback_consent as FC
                return _ok(FC.status())
            except Exception as e:
                return _err("feedback.status failed (%s)" % type(e).__name__)
        if cmd == "feedback.preview":
            try:
                from core import feedback_consent as FC
                return FC.preview(args.get("scope"), args.get("payload"))
            except Exception as e:
                return _err("feedback.preview failed (%s)" % type(e).__name__)
        if cmd == "feedback.stage":
            try:
                from core import feedback_consent as FC
                return FC.stage(args.get("scope"), args.get("payload"))
            except Exception as e:
                return _err("feedback.stage failed (%s)" % type(e).__name__)

        # ---- 用户经验贡献：只进入本机 inbox，不自动写正式经验库 ----
        if cmd == "experience.submit":
            try:
                from core import experience_ingest as EI
                candidate = args.get("candidate")
                if not isinstance(candidate, dict):
                    return _err("candidate must be an object")
                return EI.submit(candidate)
            except Exception as e:
                return _err("experience.submit failed (%s)" % type(e).__name__)
        if cmd == "experience.list":
            try:
                from core import experience_ingest as EI
                return _ok(EI.list_submissions())
            except Exception as e:
                return _err("experience.list failed (%s)" % type(e).__name__)

        # ---- 产品预置通用方法论：只读产品知识，不混入用户私人经验 ----
        if cmd == "methodology.list":
            try:
                from core import methodology as M
                result = M.list_methods(args.get("category"))
                if not result.get("ok"):
                    return _err(result.get("error", "methodology data unavailable"), result)
                return _ok(result)
            except Exception as e:
                return _err("methodology.list failed (%s)" % type(e).__name__)
        if cmd == "methodology.get":
            try:
                from core import methodology as M
                result = M.get_method(args.get("method_id"))
                return result if result.get("ok") else _err(result.get("error", "method not found"), result)
            except Exception as e:
                return _err("methodology.get failed (%s)" % type(e).__name__)

        # ---- 已验证签名的通用创作能力包：GPU 私有测量包使用独立加密模块 ----
        if cmd == "capability.package.list":
            try:
                from core import creative_capability_packages as CP
                result = CP.list_packages()
                if not result.get("ok"):
                    return _err(result.get("error", "capability package list failed"))
                return _ok({key: value for key, value in result.items() if key != "ok"})
            except Exception as e:
                return _err("capability.package.list failed (%s)" % type(e).__name__)
        if cmd == "capability.package.get":
            try:
                from core import creative_capability_packages as CP
                package_id, version = args.get("package_id"), args.get("package_version")
                result = CP.get_package(package_id, version)
                if not result.get("ok"):
                    return _err(result.get("error", "capability package get failed"))
                return _ok({key: value for key, value in result.items() if key != "ok"})
            except Exception as e:
                return _err("capability.package.get failed (%s)" % type(e).__name__)
        if cmd == "capability.package.import":
            try:
                from core import creative_capability_packages as CP
                package = args.get("package")
                if not isinstance(package, dict):
                    return _err("package must be an object")
                return _ok(CP.import_trusted_package(package))
            except ValueError as e:
                return _err(str(e))
            except Exception as e:
                return _err("capability.package.import failed (%s)" % type(e).__name__)

        # ---- 产品化启动面板：给零技术客户的大白话入口（PRODUCT-CONTRACT §3） ----
        if cmd == "product.entry":
            try:
                from core import autoconfig as AC
                cfg = _store().load_config()
                # 本地启动页的 token 由 app.py 注入 HTML；API JSON 只返回非敏感配置。
                # 不把真实 token 放进 GET 响应，避免绕过页面信任边界直接读取凭据。
                desc = AC.describe(cfg)
                # 2026-12-25 裁决：九步平台流程属于内部工作流，仅经 Agent 接口
                # （manifest / MCP / /api/op）对用户自己的 AI 助手可见；小白首屏
                # 只呈现作品与资料管理入口，不暴露开卡/排队/部署/充值等平台步骤。
                steps = [
                    {"n": 1, "title": "查看我的作品"},
                    {"n": 2, "title": "整理项目与素材"},
                    {"n": 3, "title": "灯箱审阅与反馈"},
                    {"n": 4, "title": "把结果交给我的 AI 助手"},
                ]
                # 主观/不可逆操作必须本人确认（PRODUCT-CONTRACT §2/§3）
                human_steps = [
                    {"title": "合格 / 不合格", "desc": "作品好不好，由你亲自拍板"},
                    {"title": "删除作品", "desc": "不可逆操作，需要你确认"},
                ]
                advanced = {
                    "访问地址": desc.get("访问地址", ""),
                    "连接设置": cfg.get("wb_bind", ""),
                    "状态": desc.get("状态", ""),
                }
                return _ok({"url": desc.get("访问地址", ""),
                            "steps": steps,
                            "advanced": advanced,
                            "human_steps": human_steps})
            except Exception as e:
                return _err("product.entry 失败（%s）" % type(e).__name__)

        # ---- agent 能力声明层：纯转发 core/manifest.build_manifest（统合律，唯一逻辑入口） ----
        if cmd == "agent.manifest":
            try:
                try:
                    from core import manifest as M
                except Exception:
                    import manifest as M
                payload = M.build_manifest()
                try:
                    from core import addons as ADD
                    extensions = ADD.list_addons()
                    payload["installed_addons"] = extensions
                    known = {o.get("name") for o in payload.get("ops", [])}
                    for ext in extensions:
                        if ext.get("status") != "available":
                            continue
                        for op_name in ext.get("ops", []):
                            if op_name not in known:
                                payload.setdefault("ops", []).append({
                                    "name": op_name, "title": op_name,
                                    "preconditions": [], "params": {"type": "object", "properties": {}},
                                    "judge": "扩展返回 ok=true", "evidence": "扩展 dispatch 返回结构化结果",
                                    "need_human": False, "on_human_done": None, "next": [],
                                    "on_fail": "读取错误并按 request_id 幂等重试",
                                    "status": "implemented", "extension": ext["id"],
                                })
                                known.add(op_name)
                except Exception as addon_exc:
                    payload["installed_addons"] = [{"status": "error", "error": "插件加载失败（%s）" % type(addon_exc).__name__}]
                return _ok(payload)
            except Exception as e:
                return _err("agent.manifest 失败（%s）" % type(e).__name__)

        # ---- 执行层桥接：engine.<op> 唯一入口统合到 core.bridge.call（§2.4） ----
        # 纯转发，不在此重写业务逻辑；bridge 归一 {ok,data,error} 原样上抛，
        # 未配置或调用失败时返回 UNKNOWN，不假绿、不静默。
        if cmd.startswith("engine."):
            try:
                try:
                    from core import bridge as B
                except Exception:
                    import bridge as B
                op = cmd.split(".", 1)[1]
                return B.call(op, args)
            except Exception as e:
                return _err("engine.%s 桥接异常（%s）" % (cmd.split(".", 1)[-1], type(e).__name__))

        # ---- 完整复现能力：从 ComfyUI 原始节点图捕获、验证、重放与变体 ----
        if cmd.startswith("repro."):
            try:
                from core import reproduction as RP
                return RP.dispatch(cmd, args)
            except (TypeError, ValueError) as exc:
                return _err("reproduction input invalid: %s" % str(exc))
            except Exception as exc:
                return _err("reproduction operation failed (%s)" % type(exc).__name__)

        # ---- 作品集组织层（独立 JSON 树 + 引用既有实体，ADR-003） ----
        if cmd.startswith("portfolio."):
            try:
                from core import portfolio_tree as PT
                return PT.dispatch(cmd, args)
            except (TypeError, ValueError) as exc:
                return _err("portfolio input invalid: %s" % str(exc), {"code": "E_INVALID_INPUT"})
            except Exception as exc:
                return _err("portfolio operation failed (%s)" % type(exc).__name__)

        # ---- DIY 工作区布局（服务端真相源 + 乐观锁，ADR-004） ----
        if cmd.startswith("settings.layout."):
            try:
                from core import workspace_layouts as WL
                return WL.dispatch(cmd, args)
            except (TypeError, ValueError) as exc:
                return _err("layout input invalid: %s" % str(exc), {"code": "E_INVALID_INPUT"})
            except Exception as exc:
                return _err("layout operation failed (%s)" % type(exc).__name__)

        # ---- 本地媒体库索引（跨平台轮询缓存；数据根目录固定在 data/library） ----
        if cmd.startswith("gallery."):
            try:
                from core import gallery as G
                return G.dispatch(cmd, args)
            except (TypeError, ValueError) as exc:
                return _err("gallery input invalid: %s" % str(exc))
            except Exception as exc:
                return _err("gallery operation failed (%s)" % type(exc).__name__)

        # ---- 母版九阶段导演技能目录（只读通用方法库） ----
        if cmd.startswith("production.skills."):
            try:
                from core import director_skills as DS
                return DS.dispatch(cmd, args)
            except (TypeError, ValueError) as exc:
                return _err("director skill input invalid: %s" % str(exc))
            except Exception as exc:
                return _err("director skill catalogue failed (%s)" % type(exc).__name__)

        # ---- 导演工作流、镜头执行、连戏与拼接计划（单一 production.json 真源） ----
        if cmd.startswith("production."):
            try:
                from core import production as P
                return P.dispatch(cmd, args, _caller=trusted_caller)
            except (TypeError, ValueError) as exc:
                return _err("production input invalid: %s" % str(exc))
            except Exception as exc:
                return _err("production operation failed (%s)" % type(exc).__name__)

        # ---- 功能层 16 op（全链路真实现，core/studio.py；唯一逻辑入口仍在本 dispatch） ----
        try:
            from core import studio as ST
            if cmd in getattr(ST, "OPS", {}):
                return ST.dispatch(cmd, args)
        except Exception as e:
            return _err("studio 模块未就绪（%s）" % type(e).__name__)
        if cmd in ("model.matrix_query", "model.select", "provider.list", "provider.health",
                   "register", "collect_points", "open_card", "deploy", "stop_card",
                   "generate_image", "generate_video", "adjust", "review.precheck",
                   "review_gate", "canvas.nodes", "canvas.edit"):
            return _err("studio 模块未就绪（缺 core/studio.py 或导入失败）")

        if cmd == "addon.call":
            addon_op = args.get("op")
            addon_args = args.get("args", {})
            if not isinstance(addon_op, str) or not addon_op.strip():
                return _err("addon.call requires non-empty op")
            if not isinstance(addon_args, dict):
                return _err("addon.call args must be an object")
            addon_op = addon_op.strip()
            # Inner op is re-checked: registered core commands go through
            # dispatch with the same trusted caller (never via an addon
            # shadow); unregistered addon ops are Agent-denied by default
            # and only reachable from the authenticated WebUI session.
            if addon_op in COMMAND_PERMISSIONS:
                return dispatch(addon_op, addon_args, _caller=trusted_caller)
            # A locally installed addon operation is an explicitly declared
            # extension entry point. The addon may run for an Agent, but every
            # nested host operation is re-dispatched as Agent by
            # _addon_host_dispatch, so it cannot inherit WebUI privileges.
            try:
                from core import addons as ADD
                result = ADD.dispatch(addon_op, addon_args, _addon_host_dispatch)
                return result if result is not None else _err("addon op not installed: %s" % addon_op)
            except Exception as e:
                return _err("addon.call failed (%s)" % type(e).__name__)

        # ---- Elio-inspired SSH/SFTP connector; identity and mutations require WebUI approval ----
        if cmd.startswith("remote."):
            try:
                from core import remote as R
                if cmd == "remote.target.list":
                    return _ok(R.list_targets(include_connection_details=(trusted_caller == "webui")))
                if cmd == "remote.target.register":
                    return _ok(R.register_target(args.get("target"), human_approved=(trusted_caller == "webui")))
                if cmd == "remote.command.execute":
                    return _ok(R.execute_readonly(args.get("target_id"), args.get("command_id"),
                                                   agent_call=(trusted_caller != "webui"),
                                                   human_confirmed=(trusted_caller == "webui"),
                                                   timeout=args.get("timeout", 20)))
                if cmd == "remote.sftp.transfer":
                    return _ok(R.sftp_transfer(args.get("target_id"), args.get("direction"),
                                               args.get("remote_path"), args.get("local_path"),
                                               human_confirmed=(trusted_caller == "webui"),
                                               timeout=args.get("timeout", 120)))
                if cmd == "remote.credential.status":
                    from core import credential_vault as V
                    return _ok(V.status())
                if cmd == "remote.credential.store":
                    from core import credential_vault as V
                    return _ok(V.store(args.get("account_id"), args.get("project_id"),
                                       args.get("target_id"), args.get("secret"),
                                       human_confirmed=(trusted_caller == "webui")))
                if cmd == "remote.credential.delete":
                    from core import credential_vault as V
                    return _ok(V.delete(args.get("account_id"), args.get("project_id"),
                                        args.get("target_id"),
                                        human_confirmed=(trusted_caller == "webui")))
                return _err("unknown remote operation")
            except (TypeError, ValueError, PermissionError) as exc:
                return _err("remote operation rejected: %s" % str(exc))
            except Exception as exc:
                return _err("remote operation failed (%s)" % type(exc).__name__)

        # ---- 用户态扩展：同一 dispatch 入口，支持私有扩展热插拔 ----
        try:
            from core import addons as ADD
            addon_result = ADD.dispatch(cmd, args, _addon_host_dispatch)
            if addon_result is not None:
                return addon_result
        except Exception as e:
            return _err("addon host failed (%s)" % type(e).__name__)

        # ---- 兜底：manifest 声明但无专用分支的 op，返回结构化状态而非 unknown cmd ----
        # 缺陷修复（审查 2026-12-21）：agent 主循环串起的链路遇 declared op 不能断在
        # unknown cmd（会误判为"不存在"而非"已声明未接后端"）。统一从此查 manifest：
        #   - implemented 断链（discover/flywheel）在此给真实现；
        #   - declared 类返回 ok=True + data.implemented=False + need_human，让 agent
        #     按 need_human 走人工闸或跳过，而不是走 on_fail 幂等重试死循环。
        try:
            try:
                from core import manifest as M
            except Exception:
                import manifest as M
            declared = {o["name"]: o for o in M.build_manifest().get("ops", [])}
        except Exception:
            declared = {}
        if cmd in declared:
            op = declared[cmd]
            if cmd == "discover":
                return _ok({"schema_version": getattr(M, "SCHEMA_VERSION", "1.0"),
                            "ops": len(declared),
                            "capabilities": M.build_manifest().get("capabilities", []),
                            "implemented": True})
            if cmd == "flywheel":
                # 裸 flywheel op 复用已实现的 flywheel.rates（复利三率即收尾回写读数）
                return dispatch("flywheel.rates", args, _caller=trusted_caller)
            status = op.get("status", "declared")
            return _ok({"status": status, "op": cmd,
                        "need_human": bool(op.get("need_human", False)),
                        "judge": op.get("judge", ""),
                        "next": op.get("next", []),
                        "implemented": False,
                        "note": "declared: 该op已声明但未接真后端，agent读status后按need_human走人工闸或跳过"})

        return _err("unknown cmd: %s" % cmd)
    except Exception as e:
        return _err("dispatch failed (%s)" % type(e).__name__)
