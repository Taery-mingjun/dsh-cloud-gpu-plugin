# 当前状态总账

本文件记录代码证据与实际验收状态。源码存在不等于运行验收通过；未实际执行的项目保持 UNKNOWN。

## 仓库与构建

- 插件仓库：Public；默认分支：main。
- 核心业务唯一真源：私有仓库 `Taery-mingjun/cloud-gpu-workbench:main`，锁定提交由 `scripts/workbench-source.json` 管理；本次未改变该锁定策略。
- `build:plugin`、`test:python`、`test:all` 和默认 `npm pack` 需要主库干净检出。
- `build:offline` 仅构建当前插件 TypeScript，不生成或验证快照。
- SHA-256 清单按相对路径的稳定字典序生成；文本文件在写入快照前统一 CRLF/CR 为 LF，二进制文件按原始字节计算摘要。
- 同步脚本已增加明确的缺失路径/无效目录/Git 错误提示，并严格校验 GitHub HTTPS/SSH remote 主机与仓库路径。
- 上述跨平台确定性与错误分支仍需在 Windows/Linux 环境实际运行验证。

## 服务生命周期与网络边界

- Workbench 客户端限制 HTTP(S) loopback 地址，GET pathname 使用 allowlist；未发现任意 `/api/op` 透传或写 Token 暴露。
- 已增加逐端点查询参数 allowlist，拒绝未知键、重复键、过长值及控制字符；编码/路径边界仍需测试。
- Python 启动配置默认 `wb_bind=127.0.0.1`；`app.py` 对非回环地址要求显式 `allow_public_bind=true`，因此不是无条件强制 loopback。若用户显式打开公网绑定，Host 客户端仍只接受 loopback URL。
- Runtime 启动前检查健康接口与端口占用；端口已被占用时拒绝自动换端口。启动检查与 Python 实际 bind 之间仍有竞态窗口，且健康探测只验证 `/api/health` 的 `ok:true`，没有强服务身份挑战。
- 当前 Python 子进程以 detached + unref 启动；Host dispose/退出时未发现对应的进程持有、终止与回收逻辑。跨平台进程生命周期仍是安全/稳定性缺口。
- `cordis.patch.yml` 仅注入插件 ID/name/config，loopback 默认值为 127.0.0.1:8199；尚未找到可核实的 DSH Web 版本范围，宿主 Slot 生命周期仍需实机验证。

## 包加载边界

- 统一入口接收 JSON envelope（manifest + base64 文件映射），不是 ZIP 解压器；当前代码路径没有 ZIP 解压调用，因此 Zip Slip / Zip Bomb 不适用于此入口。
- 已拒绝绝对路径、反斜杠和 `..` 路径段，并在导入/列举时拒绝符号链接文件与目录。
- envelope 导入现设文件数上限 512、单文件编码输入预检与解码后均限制 20 MiB、总解码后 100 MiB；仍需运行边界测试。
- 根 package schema 设置 `additionalProperties:false`，嵌套 publisher/compatibility/integrity 等对象也有严格字段约束；但 plugin payload 采用封闭字段，capability / creative_asset / data payload 当前仍允许扩展字段（`additionalProperties:true`），未知字段策略是宽容扩展而非全面拒绝。creative-asset、model-matrix、GPU-ranking Schema 通过条件引用参与校验；尚未证明每一种 payload 形态都覆盖完整。
- 插件导入结果为 `QUARANTINED_MANUAL_REVIEW`；creative_asset/data 作为数据导入，不由该函数执行脚本。插件执行另走 PluginProcessHost，并要求 manifest 权限审批；该进程隔离不等于 OS 沙箱。

## 主线继承与实机验收

- 主线源码继承/缺口：见 [MAINLINE-INTEGRATION-MATRIX.md](MAINLINE-INTEGRATION-MATRIX.md)。
- 排行榜服务：`SERVER_NOT_CONFIGURED`，不是上线排名。
- 无有效矩阵数据时必须返回 `UNKNOWN`；默认安装包不携带用户私有实测矩阵。
- DSH 冷启动、Slot 渲染、服务进程清理、真实安装/升级/卸载、灯箱交互、备份恢复：UNKNOWN。

## 本次验证状态

- GitHub Actions：未触发。
- Node/TypeScript 类型检查：NOT_RUN。
- Node 构建：NOT_RUN。
- Node 单元测试：NOT_RUN。
- Python pytest：NOT_RUN；本次环境未取得私有主库本地检出。
- DSH 实机验收：UNKNOWN。


## 产品与交付状态（面向使用者）

| 能力 | 当前状态 | 交付口径 |
|---|---|---|
| 插件入口与嵌入式 UI | 代码存在；DSH 实机 UNKNOWN | 不承诺任意宿主版本可用 |
| 本地 Workbench 服务 | 有启动逻辑；进程回收缺口 | 需要退出/重启实测 |
| 作品、项目、灯箱 | 主线代码已继承；端到端 UNKNOWN | 必须完成实际操作验收 |
| GPU 矩阵 | 有查询接口；数据可能 UNKNOWN | 没有数据不能给出性能结论 |
| 排行榜 | SERVER_NOT_CONFIGURED | 暂未开放真实排行榜 |
| 能力包/资产包 | 有 envelope 校验；全面边界测试 UNKNOWN | 不能宣称 OS 沙箱或绝对安全 |
| 本地备份 | 有实现；恢复演练 UNKNOWN | 未恢复验证前不承诺可恢复 |
| 云费用/显存/磁盘预警 | 未证明存在统一功能 | 需由用户/云平台自行监控 |
| 一键卸载/回滚 | 未证明存在 | 按用户手册人工回退 |

## 对外验收要求

每次对外演示、内测或发行，应填写 USER-OPERATIONS-GUIDE.md 的验收记录，并完成 RELEASE-CHECKLIST.md。未执行测试仍标记 UNKNOWN。
