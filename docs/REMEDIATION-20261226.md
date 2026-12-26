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
- **残留**：当前快照没有 `.source-manifest.json`。必须先人工审阅快照，再执行 `npm run snapshot:manifest` 并提交生成的 `workbench/.source-manifest.json`；在这一步完成前，离线 build/pack 按设计 fail-closed。

## R-2 Agent 契约与工具对齐

- 当前 `src/index.ts` 实际注册 **25 个**只读工具，不是请求中提到的 24 个；`workbench/core/conformance.py` 的机器清单也有 25 个。整改加入静态断言，要求两边工具名、数量和顺序一致。
- 25 个工具全部经 `safeAgentCall` 统一包装，返回 `ok/data/error/code/request_id/protocol_version`；错误状态区分 `NOT_READY`、`TIMEOUT`、`FORBIDDEN`、`UNKNOWN`，并带可重试标记与修复提示。
- 机器清单增加 `NOT_READY` 错误码；修正能力包版本校验正则。
- 保持 DSH/Cordis 为宿主适配层；其他 Agent 依据 HTTP/JSON 契约接入，不需要模拟 DSH 插件接口。

## R-3 契约校验

- `scripts/check-contract.mjs` 增加工具注册/机器清单一致性、响应包装、进程环境白名单、快照校验、schema 必填字段和枚举断言。
- 断言创意资产身份字段、复现状态、矩阵、GPU 排名、Agent 报告状态和动作确认枚举，减少允许扩展字段时的关键字段漂移。

## R-4 进程与 loopback

- `src/plugin-runtime.ts` 使用进程环境变量白名单；拒绝插件 manifest 注入未允许的环境变量；POSIX 通过进程组终止，Windows 使用 `taskkill /T /F`；不再把插件 stderr 原文写入宿主日志。
- `src/runtime-manager.ts` 为 Workbench 子进程构造环境白名单，记录插件启动的 PID，并导出 `stopWorkbench`；`src/index.ts` 在 Cordis `dispose` 生命周期调用清理函数。
- `workbench/app.py` 与 `workbench/run.py` 要求 `allow_public_bind=true` 及独立环境确认 `FORGE_CONFIRM_PUBLIC_BIND=I_UNDERSTAND_PUBLIC_EXPOSURE`，并打印公网监听安全警告。
- **残留**：当前端口被其他进程占用时仍采取 fail-closed，不自动切换端口；由于插件客户端 URL 与服务监听端口需要同步，自动端口重试尚未实现。Windows 进程树回收和真实 Cordis dispose 事件未实机验证。

## R-5 响应脱敏与包加载

- `src/workbench-client.ts` 对普通 GET 与排行榜响应递归脱敏凭据类字段；区分本地服务未就绪、超时和越权。
- `src/package-loader.ts` 不接受 ZIP，而是只接受带签名/摘要的 JSON envelope；移除导入结果中的本机绝对注册表路径。
- 新增 JSON envelope / ZIP 边界文档；增加 ZIP 输入拒绝和路径遍历拒绝测试。现有实现限制 512 个文件、单文件 20 MiB、总解压数据 100 MiB，并验证相对路径与 SHA-256。

## R-6 宿主补丁与回滚

- 新增 `docs/CORDIS-PATCH-COMPATIBILITY.md`，明确 Cordis `insert` 补丁的适配边界、未锁定的 DSH Web 版本兼容范围和回滚步骤。
- **残留**：目标 DSH Web 版本的真实补丁加载、工具注册、卸载与回滚验收仍为 UNKNOWN。

## 命令执行记录

| 命令 | 状态 | 原始结果 / 原因 |
|---|---|---|
| `npm run check` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行。 |
| `npm run check:contract` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行。 |
| `npm test` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行。 |
| `npm run build:offline` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行；且快照 SHA-256 清单尚未生成，预期验证会 fail-closed。 |
| `npm run pack:offline` | NOT_RUN | 当前执行环境没有该仓库的本地工作区，未执行；依赖先完成快照清单生成与离线构建。 |

以上状态来自实际执行记录；未执行命令没有标记为 PASS。
