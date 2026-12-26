# 安全边界

1. Host 插件以 DSH 进程权限运行，是受信任代码；`inject` 不是沙箱。
2. 当前只允许 loopback URL，只调用 `GET /api/agent_spec`。
3. 不把工作台写令牌放入工具参数、模型上下文、日志或客户端 JS。
4. 不开放任意 `/api/op` 透传；写操作必须逐项映射并遵守工作台现有权限和人工审批。
5. 当前契约的签名字段只是占位，尚无签名验证器。
6. 未实现进程隔离、文件系统限制、网络策略和资源限额前，不宣称插件隔离。


## 远程连接补充边界（2026-12-26）

- SSH 目标登记只允许已认证 WebUI 人工确认；主机身份固定依赖用户维护的 `known_hosts` 与 StrictHostKeyChecking。
- 远程探测即使是固定只读命令，也必须由 WebUI 对每次调用逐项确认；Agent/MCP/CLI 不具备绕过确认的能力。
- SFTP 只允许单文件传输；每次传输须人工确认。下载先写本地唯一临时文件，计算 SHA-256 后通过同文件系统硬链接原子发布，目标已存在则拒绝覆盖。
- 上传先写远端唯一临时名，再通过标准 SFTP rename 发布；不请求 OpenSSH 的 posix-rename 覆盖扩展。服务器对标准 rename 的行为仍需真实服务器验证。
- 拒绝远程路径中的换行、控制字符、通配符和路径穿越；本地上传拒绝符号链接。
- 传输记录包含任务标识、方向、状态、字节数和 SHA-256；审计日志使用跨进程锁追加。
- 当前传输仍是同步单文件调用，不是后台队列；没有断点续传、批量队列或跨设备同步服务。远程资产的账号/项目目录归属尚未建立强制隔离契约，不能宣称已实现跨项目隔离。
- 凭据由系统 OpenSSH/SSH Agent 管理；本版本没有内置 Windows Credential Manager/macOS Keychain/Linux Secret Service 的统一 Vault 封装。不要把本地 `.env` 或进程环境变量描述成 OS 密钥保险库。


## OS 原生凭据存储（2026-12-26）

- 新增 `core/credential_vault.py`，通过 Python Keyring 对接 Windows Credential Manager、macOS Keychain、Linux Secret Service。
- 只接受上述 OS 原生安全后端；若 Keyring 选中明文/不安全后端，操作直接失败，不回退到 JSON、配置文件、环境变量或日志。
- 凭据键按 `account_id/project_id/target_id` 命名空间隔离；store/delete 均要求已认证 WebUI 人工确认；Agent 无权调用。
- API 不提供读取秘密的操作；写入响应只返回保存状态和命名空间，不回显凭据。
- 当前是安全存储适配层，**尚未把存储的密钥自动接入 SSH/SFTP 认证流程**。现有 SSH 仍由系统 OpenSSH/SSH Agent 负责认证；不得把此项描述成已完成 SSH 密钥托管。
- 首次使用仍需目标操作系统具备可用的系统密钥服务；无可用后端时状态为 unavailable，不能假装已安全保存。


## Agent 远程目标列表最小披露（2026-12-26）

- Agent/MCP/CLI 调用 `remote.target.list` 仅返回目标 ID、显示标签、审批状态和已授权固定命令。
- 主机地址、SSH 用户、端口、账号 ID、项目 ID 仅在已认证 WebUI 视图返回。
- Agent 仍不能登记目标、执行远程探测或发起 SFTP。
