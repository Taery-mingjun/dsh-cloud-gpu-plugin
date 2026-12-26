# 历史参考说明（2026-12-24）

> 本文件列出的云 GPU Provider 仅作为历史/可选扩展参考，不代表当前核心产品需要支持这些平台。不得据此新增平台适配或生命周期操作。当前产品范围以 docs/PROJECT-CONSOLIDATION-20261224.md 为准。

---

# 平台生命周期契约 · Provider 参考（providers-reference）

> **本层未对真实平台发起过任何调用，全部 verified=False。** 本文与 `core/providers.py` 一致：所有 driver 只声明契约、能力与请求形状；默认 transport 为 `offline_transport`（恒返回 UNKNOWN），任何方法在无凭据/未实测时一律返回 `ok=False`、`data.status="UNKNOWN"`、`evidence={"verified": False, ...}`。凭据只从环境变量读取，不读 `data/.env` 等任何文件。

## 统一返回结构与接口

所有方法返回四键：`{"ok": bool, "data": {...}, "error": str, "evidence": {...}}`。

| 成员 | 类型 | 说明 |
|---|---|---|
| `platform` | str | 平台 id（amd / autodl / runpod / modelscope） |
| `display_name` | str | 展示名 |
| `billing_model` | str | hourly / payg / payg-second / per-second / free-quota / unknown 等 |
| `capabilities` | dict | `ssh_rpc, public_port, create, start, stop, release, snapshot, gpu_specs` |
| `docs_url` | str | 官方文档 URL |
| `verified` | bool | 恒为 False（本层未实测） |
| `list_instances(params=None)` | 方法 | 列实例 |
| `get_instance(instance_id)` | 方法 | 实例详情 |
| `get_ssh_endpoint(instance_id)` | 方法 | SSH 端点 |
| `create_instance(spec)` | 方法 | 创建 |
| `start_instance(instance_id)` | 方法 | 开机 |
| `stop_instance(instance_id)` | 方法 | 关机 |
| `release_instance(instance_id, confirm=False)` | 方法 | 释放（**必须 confirm=True**，缺省/假值直接 `ok=False` 且不发请求） |
| `snapshot_instance(instance_id, name=None)` | 方法 | 保存镜像/快照（RunPod 不支持） |
| `health()` | 方法 | 健康检查 |

统一入口：`list_platforms()` / `get_driver(platform, env=None, transport=None, http=None)`（未注册平台返回 `None`）/ `describe_platform(platform)` / `health(platform)`。

`transport` 协议：`callable(request) -> dict`，`request = {"method", "url", "headers", "body"}`；返回 `{"ok": bool, "status": str, "data": ..., "error": str, "verified": bool}`，只有 `ok=True` 且 `verified=True` 且 status 为确定成功态时才作为实测成功透传。默认 `offline_transport` **绝不发起真实网络请求**。

## 平台简表

| 平台 | 官方文档 URL | 鉴权方式 | 端点（声明） | 计费 | 能力（create/start/stop/release/snapshot；ssh_rpc/public_port） | 实测状态 |
|---|---|---|---|---|---|---|
| amd（AMD Radeon Cloud / W7900D） | https://amd-aim.github.io/radeon-cloud-docs/zh-cn/api/templates/ | 未接入；凭据环境变量 `AMD_TOKEN`（本 driver 不读登录态） | 无（只声明契约；生命周期走既有 `work/7900_pack/scripts/open_card.py`、`amd_collect.py`，本文件不重写不调用） | unknown | F/F/F/F/F；ssh_rpc=**True**，public_port=**False**（无公网端口转发，只能 SSH RPC） | UNKNOWN（verified=False） |
| autodl（AutoDL 容器实例 Pro） | https://docs.autodl.com/api/instance_pro_api | `Authorization: <token>`（**不带 Bearer**，需企业认证）；环境变量 `AUTODL_TOKEN` | host `https://api.autodl.com`：create `POST /api/v1/dev/instance/pro/create`；list `POST /api/v1/dev/instance/pro/list`；snapshot `GET /api/v1/dev/instance/pro/snapshot`（官方=获取实例详情，带请求体）；status `GET /api/v1/dev/instance/pro/status`；power_on/power_off/release `POST /api/v1/dev/instance/pro/{power_on,power_off,release}`；image_save `POST /api/v1/dev/instance/pro/image/save` | payg（按量） | T/T/T/T/T；ssh_rpc=True，public_port=True | UNKNOWN（verified=False） |
| runpod（RunPod REST v2） | https://docs.runpod.io/api-reference-v2/migrate-from-v1 | `Authorization: Bearer RUNPOD_API_KEY`；环境变量 `RUNPOD_API_KEY` | host `https://api.runpod.io/v2`：`GET/POST /v2/pods`；`GET/PATCH/DELETE /v2/pods/{id}`；start/stop 走 `POST /v2/pods/{id}/action`（body `{"action":"start"|"stop"}`，官方 v2 页面 `https://docs.runpod.io/api-reference-v2/pods/trigger-a-pod-state-transition`） | per-second（每秒计费） | T/T/T/T/**F**；ssh_rpc=True，public_port=True；**snapshot 不支持**（v2 无等价能力） | UNKNOWN（verified=False） |
| modelscope（魔搭，占位） | https://modelscope.cn/posts/1487 | 未公开（占位）；环境变量 `MODELSCOPE_TOKEN` | 无（GPU 实例 API 未实测，官方未见公开实例生命周期 API；托管 MCP 广场需 PyPI 包 + uvx，与本 provider 同为 UNKNOWN） | unknown | F/F/F/F/F；ssh_rpc=False，public_port=False | UNKNOWN（verified=False） |

注：v1 基址 `https://rest.runpod.io/v1` 已于 2026-11-15 退役。

## 凭据与 UNKNOWN 口径

- 环境变量名：`AMD_TOKEN` / `AUTODL_TOKEN` / `RUNPOD_API_KEY` / `MODELSCOPE_TOKEN`；空白字符串视同未设置。
- 环境变量不存在 → 对应方法返回 `ok=False`、`data.status="UNKNOWN"`、`evidence.reason="no credentials"`，且不调用 transport。
- 有凭据但默认 offline transport / 平台未接入 → `ok=False`、`UNKNOWN`、`evidence.reason="not live-verified"`。
- token 值不进入返回值、error、evidence 或 `describe_platform()` 输出；transport 异常只回显异常类型名。
- `release_instance` 为不可逆动作：`confirm is True` 才可能触发 transport；`False / 缺省 / "true" / 1` 一律 `ok=False` 且 error 说明需要确认。

## 契约缺口（一句话）

- AMD 任务未给出 `docs_url`，本层采用仓库既有一手记录 `work/7900_pack/AMD-PORTFOLIO-RESEARCH.md` 中的官方文档站 URL（2026-12-21 HTTP 200）；其 `billing_model` 无官方来源，标 `unknown`。
- AutoDL 官方文档中 `snapshot` 端点实为"获取实例详情"（GET 带请求体），本层 `get_instance` 用它，`snapshot_instance` 映射到官方"保存镜像" `POST /api/v1/dev/instance/pro/image/save`；且 release 官方要求先 power_off，本层未强制串联，调用方需自行先 stop。
- RunPod v2 未提供 snapshot 等价能力，能力位标 False 并在调用时返回 UNKNOWN/unsupported；start/stop 在 v2 是 `POST /v2/pods/{id}/action`，不是任务清单里列的 PATCH。
