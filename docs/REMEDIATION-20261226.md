# 定向整改记录（2026-12-26）

## 基线与范围

- 目标仓库：`Taery-mingjun/dsh-cloud-gpu-plugin`（公开仓库）。
- 请求提供的基线 `6964a1c1a3d9aaf9d4c9c1b19d39b3c3e5d9d1a7` 在 GitHub 中不存在，API 返回 `No commit found`。
- 实际整改基线：`main @ 69642704fea5d819b24d0123971567325afd93b2`。
- 整改分支：`fix/agent-contract-hardening-20261226`。未直接修改 `main`，未触发 GitHub Actions。
- 当前仓库不存在 `src/agent-manifest.ts`、`src/plugin-process-host.ts`；实际 Agent 工具注册入口为 `src/index.ts`，能力 manifest 位于 `workbench/core/manifest.py`，Host 工具清单位于 `workbench/core/conformance.py`。

## R-1 离线快照与打包

- `package.json` 新增 `verify:offline`、`snapshot:manifest`、`pack:offline`；`build:offline` 与 `prepack` 先验证快照。
- 新增 `scripts/verify-workbench-snapshot.mjs`：对 `workbench/` 文件集按稳定路径顺序生成/校验 SHA-256 清单；拒绝符号链接和不支持的文件类型；错误码包括 `SNAPSHOT_MANIFEST_MISSING`、`SNAPSHOT_MANIFEST_INVALID`、`SNAPSHOT_FILE_SET_MISMATCH`、`SNAPSHOT_SHA256_MISMATCH`、`SNAPSHOT_UNSAFE_ENTRY`。
- 删除公开文件 `scripts/workbench-source.json`，避免在公开仓库写入私有源仓库定位与私有源 commit；`scripts/sync-workbench-core.mjs` 改为显式拒绝在公开仓库执行源同步。
- 已提交 `workbench/.source-manifest.json`，覆盖 121 个快照文件，采用 SHA-256；清单不包含自身。文件集来自目标分支的 Git tree，文件摘要按原始 blob 字节计算。离线 build/pack 具备已提交的校验基线；实际本地验证仍待执行。

## R-2 Agent 契约与工具对齐

- 当前 `src/index.ts` 实际注册 **25 个**只读工具，不是请求中提到的 24 个；`workbench/core/conformance.py` 的机器清单也有 25 个。整改加入静态断言，要求两边工具名、数量和顺序一致。
- 25 个工具全部经 `safeAgentCall` 统一包装，返回 `ok/data/error/code/request_id/protocol_version`；错误状态区分 `NOT_READY`、`TIMEOUT`、`FORBIDDEN`、`LOGIN_REQUIRED`、`UNKNOWN`，并带可重试标记与修复提示。HTTP 401 才触发一次登录提示语义；403 仍是权限不足。
- 机器清单增加 `NOT_READY` 错误码；修正能力包版本校验正则。
- 保持 DSH/Cordis 为宿主适配层；其他 Agent 依据 HTTP/JSON 契约接入，不需要模拟 DSH 插件接口。新增 `docs/openapi/agent-api-v1.json`（OpenAPI 3.1），列出固定 GET API、查询参数、统一 envelope 与 401/403 响应。

## R-3 契约校验

- `scripts/check-contract.mjs` 增加工具注册/机器清单一致性、响应包装、进程环境白名单、快照校验、schema 必填字段和枚举断言。
- 断言创意资产身份字段、复现状态、矩阵、GPU 排名、Agent 报告状态和动作确认枚举，减少允许扩展字段时的关键字段漂移。

## R-4 进程与 loopback

- `src/plugin-runtime.ts` 使用进程环境变量白名单；拒绝插件 manifest 注入未允许的环境变量；POSIX 通过进程组终止，Windows 使用 `taskkill /T /F`；不再把插件 stderr 原文写入宿主日志。
- `src/runtime-manager.ts` 为 Workbench 子进程构造环境白名单，记录插件启动的 PID，并导出 `stopWorkbench`；`src/index.ts` 在 Cordis `dispose` 生命周期调用清理函数。默认启动在首次工具调用前静默完成，工具调用等待启动结果。
- `workbench/app.py` 与 `workbench/run.py` 要求 `allow_public_bind=true` 及独立环境确认 `FORGE_CONFIRM_PUBLIC_BIND=I_UNDERSTAND_PUBLIC_EXPOSURE`，并打印公网监听安全警告。
- 端口自愈已接通：Node 将请求端口传入 `FORGE_PORT`，Python 自动配置以该端口为基准顺延避让；Node 探测完整 101 个候选端口，仅在 `/api/health` 确认 Workbench 后调用 `setBaseUrl` 同步客户端地址。`src/plugin-runtime.ts` 在首次执行 Python 插件命令时解析平台 Python 可执行入口。Windows 进程树回收和真实 Cordis dispose 事件仍未实机验证。

## R-5 响应脱敏与包加载

- `src/workbench-client.ts` 对响应递归脱敏凭据类字段及常见 Windows/Linux 本地绝对路径；区分本地服务未就绪、超时、登录失效和越权。
- `src/package-loader.ts` 不接受 ZIP，而是只接受带签名/摘要的 JSON envelope；移除导入结果中的本机绝对注册表路径。
- 新增 JSON envelope / ZIP 边界文档；增加 ZIP 输入拒绝和路径遍历拒绝测试。现有实现限制 512 个文件、单文件 20 MiB、总解压数据 100 MiB，并验证相对路径与 SHA-256。

## R-6 宿主补丁与回滚

- 新增 `docs/CORDIS-PATCH-COMPATIBILITY.md`，明确 Cordis `insert` 补丁的适配边界、未锁定的 DSH Web 版本兼容范围和回滚步骤。
- **残留**：目标 DSH Web 版本的真实补丁加载、工具注册、卸载与回滚验收仍为 UNKNOWN。

## 当前剩余验收缺口\n\n- 代码已推送至整改分支，PR #3 保持 Draft。\n- GitHub Actions 未触发。\n- 由于当前执行容器没有仓库 checkout，五条 npm 命令无法从本轮环境实际执行；`.tgz` 也未生成，不能声称构建、打包或包内敏感信息检查通过。\n- DSH/Cordis 实际加载/卸载、Windows 端口占用恢复和真实 Python 启动仍须在具备 Node/Python 的机器上验收。\n\n## 命令执行记录

| 命令 | 状态 | 原始结果 / 原因 |
|---|---|---|
| `npm run check` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行。 |
| `npm run check:contract` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行。 |
| `npm test` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行。 |
| `npm run build:offline` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行；且快照 SHA-256 清单尚未生成，预期验证会 fail-closed。 |
| `npm run pack:offline` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行；依赖先完成快照清单生成与离线构建。 |

以上状态来自实际执行记录；未执行命令没有标记为 PASS。
