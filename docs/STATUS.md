# 当前状态总账

本文件记录当前提交中的代码证据与实际验收状态。源码存在不等于运行验收通过；未实际执行的项目保持 UNKNOWN / NOT_RUN。

## 仓库与构建

- 插件仓库：Public；默认分支：main。当前统一整改在 Draft PR #7，尚未合并。
- 核心业务唯一真源仍是私有主库；公开插件仓库不代表私有主库开放。
- 公共仓库的 `scripts/sync-workbench-core.mjs` 已明确禁用私有源同步；授权开发环境准备经过审查的快照后，才可提交到公开仓库。
- 已提交的 Workbench 快照含 121 个文件，并带 SHA-256 manifest；`npm run verify:offline` 用于核对文件集合与摘要。清单正确性尚未在本地执行验证。
- `build:offline` / `build:plugin` 只构建当前 TypeScript 插件源码；`test:python` / `test:all` 使用已提交快照，不需要访问私有主库。
- `prepack` 只执行快照校验；`pack:offline` 校验快照、构建插件，再以 `npm pack --ignore-scripts` 生成离线包。
- 包清单不包含顶层 `reference/`；公开工作流是通用占位符模板，矩阵模板标记为 `UNMEASURED`。本轮对快照文件名和部分模板/方法文件做了抽样静态隐私审查，未执行最终 tarball 内容扫描。
- 许可证为 PolyForm Noncommercial License 1.0.0：允许非商业用途，禁止商业用途；它不是 OSI 认可的标准开源许可证。公开可读不等于可商用。

## 服务生命周期与网络边界

- Host 客户端限制 HTTP(S) loopback 地址，GET pathname 使用 allowlist；未发现任意 `/api/op` 透传或写 Token 暴露。
- Agent Host 注册只读工具，并统一返回协议 envelope；401 映射为 `LOGIN_REQUIRED`，403 保留权限错误。工具契约静态检查尚未执行。
- Python Workbench 默认绑定 `127.0.0.1`；`app.py` 对非回环绑定要求显式 `allow_public_bind=true` 与额外环境变量确认。用户主动启用公网绑定时风险由其配置承担。
- Host Runtime 会在启动前检查健康接口；端口被占用时通过 `FORGE_PORT` 让后端在初始端口起最多 100 个候选端口，并在健康检查成功后更新 Agent endpoint。
- DSH 浏览器 Client 会先探测 8199，再并行发现 8200–8299 的 loopback health endpoint，并用发现的 URL 加载 iframe；健康检查有超时。此修复只完成代码审查，尚未在 DSH 实机验证。
- Workbench CORS 精确允许 DSH 默认 Web loopback Origin（`127.0.0.1:3080` / `localhost:3080`），并保留 `3081` 两个 loopback 来源兼容旧部署；不放行任意 localhost 端口。真实宿主 Origin 与浏览器 CORS 行为仍需实机确认。
- Host Runtime 已实现插件启动的子进程登记，以及 Cordis dispose 时的进程树/进程组停止逻辑（Windows 使用 taskkill /T，POSIX 使用进程组信号）；正常停用、宿主崩溃和系统重启后的行为仍需跨平台实测。
- `src/client/index.ts` 使用 `settings.section` + `ctx.slots.inject()`；当前上游 DSH 官方文档确认这是 Settings 页面扩展点及正确生命周期模式。准确兼容的 DSH Web 版本范围尚未钉死，真实宿主渲染仍需实机验证。
- `cordis.patch.yml` 仅注入插件 ID/name/config；补丁解析、Host 注入与工具注册仍需在目标 DSH 版本实测。

## 包加载边界

- 统一入口接收 JSON envelope（manifest + base64 文件映射），不是 ZIP 解压器；当前代码路径没有 ZIP 解压调用，因此 Zip Slip / Zip Bomb 不适用于该入口。
- 已拒绝绝对路径、反斜杠和 `..` 路径段，并在导入/列举时拒绝符号链接文件与目录。
- envelope 导入结果为 `QUARANTINED_MANUAL_REVIEW`；creative_asset/data 作为数据导入，不由该函数执行脚本。插件执行另走 PluginProcessHost，并要求 manifest 权限审批；这不等于 OS 沙箱。
- 文件数、单文件与总解码体积有代码上限；边界与恶意输入测试尚未运行。未知字段策略与各 payload schema 的覆盖范围仍需按契约测试确认。

## 主线继承与实机验收

- 主线源码继承/缺口：见 [MAINLINE-INTEGRATION-MATRIX.md](MAINLINE-INTEGRATION-MATRIX.md)。
- 排行榜服务：`SERVER_NOT_CONFIGURED`，不是上线排名。
- 无有效矩阵数据时必须返回 `UNKNOWN`；公开矩阵模板为未测量空白模板，不得用于性能结论。
- DSH 冷启动、Settings Slot 渲染、CORS、端口冲突恢复、Agent 工具调用、服务进程清理、真实安装/升级/卸载、灯箱交互、备份恢复：UNKNOWN。

## 本次验证状态

- GitHub Actions：未触发。
- TypeScript typecheck/build：NOT_RUN。
- Node 契约/单元测试：NOT_RUN。
- Python pytest：NOT_RUN。
- 离线 tarball 生成与内容扫描：NOT_RUN。
- DSH 实机验收：UNKNOWN。
- GitHub PR #7 的分支基于当前 main，代码比较未落后；PR 仍为 Draft，未合并。GitHub 的 mergeable 状态可能短暂变化，不作为测试证据。

## 产品与交付状态（面向使用者）

| 能力 | 当前状态 | 交付口径 |
|---|---|---|
| 插件入口与嵌入式 UI | 代码存在；DSH 实机 UNKNOWN | 不承诺任意宿主版本可用 |
| 本地 Workbench 服务 | 有自动启动、端口协商和 dispose 清理逻辑；实测 UNKNOWN | 需验证冷启动、端口占用与退出 |
| 作品、项目、灯箱 | 主线代码已继承；端到端 UNKNOWN | 必须完成实际操作验收 |
| Agent 接入 | 只读工具与统一契约代码已纳入 | 注册、调用、错误处理需实机验收 |
| GPU 矩阵 | 有查询接口；公开模板 UNMEASURED | 没有实测数据不能给出性能结论 |
| 排行榜 | SERVER_NOT_CONFIGURED | 暂未开放真实排行榜 |
| 能力包/资产包 | 有 envelope 校验；全面边界测试 UNKNOWN | 不能宣称 OS 沙箱或绝对安全 |
| 本地备份 | 有实现；恢复演练 UNKNOWN | 未恢复验证前不承诺可恢复 |
| 一键卸载/回滚 | 有插件移除说明；完整数据清理与恢复未验证 | 不自动删除用户数据 |

## 对外验收要求

每次对外演示、内测或发行，应填写 USER-OPERATIONS-GUIDE.md 的验收记录，并完成 RELEASE-CHECKLIST.md。未执行测试仍标记 UNKNOWN；PR 合并不等于产品验收完成。
