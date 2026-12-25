# 本地资产自动备份

## 目标

将创作者资产复制到当前用户设备的数据目录，提供增量复制、SHA-256 完整性校验、可见备份状态和用户指定目录的安全恢复。备份是本地副本，不是工作台云端存储服务。

## 默认范围

| 类别 | 默认来源 |
|---|---|
| 模型矩阵 | `data/model-matrix/`、`data/model_matrix/`、`data/matrix/`、`model-matrix/`，以及当前激活的已验证 `matrix/catalog.json`（或内置 `data/public-matrix.json`） |
| 执行脚本 | `scripts/`、`tools/`、`telemetry/`、`data/scripts/`，以及仓库根目录已知 GPU 执行脚本 |
| 图片与视频 | `data/library/` |
| 提示词及作品元数据 | `data/prompts/`、`prompts/`、`data/batches.json`、`data/library_state.json`、`data/workflows.json`、`data/recipes.json` |

外部矩阵 Provider 若有独立本地数据目录，可在本机 `data/config.json` 的 `backup_sources.model_matrix` 中配置来源路径。每个类别的值必须是路径数组。相对路径相对于产品目录，绝对路径可指向本机挂载的资产目录。

## 本地目标

默认目录由操作系统用户数据目录决定：
- Windows：`%LOCALAPPDATA%/CloudGPUWorkbench/backups/`
- macOS：`~/Library/Application Support/CloudGPUWorkbench/backups/`
- Linux：`~/.local/share/CloudGPUWorkbench/backups/`

可用环境变量 `FORGE_BACKUP_DIR` 指定绝对路径。`manifest.json` 记录来源、相对路径、文件大小和 SHA-256。已有清单损坏时，备份任务会失败并保留原清单，不会自动重置覆盖。

## 云 GPU 远端增量备份

当工作台部署状态为 `DEPLOYED` 且本机 OpenSSH、known_hosts 与已保存的 SSH 私钥可用时，后台备份器复用当前已部署实例的 SSH 端点：
- 执行脚本：ComfyUI `custom_nodes/`、`scripts/`。
- 图片/视频：ComfyUI `output/`、`input/`。
- 提示词/工作流：ComfyUI `user/default/workflows/`、`workflows/`。
- 通过文件修改时间生成增量 tar.gz 包，落到本地 `remote_gpu/<category>/`；每个归档均进入 SHA-256 manifest。
- SSH 使用 `BatchMode=yes` 和 `StrictHostKeyChecking=yes`；实例身份变化时重置增量检查点；只有 manifest 成功提交后才推进检查点。
- 历史增量包会保留。远端失败会报告 `PARTIAL` 并保留失败类别的旧检查点，供下一周期重试。
- 只覆盖当前已部署实例和上述 ComfyUI 路径；多实例轮询、非 SSH 平台传输和云端模型权重目录尚未覆盖。模型矩阵从本地激活的数据目录/公开矩阵目录备份。

## 自动运行与校验

- 工作台启动后由后台线程执行一次备份。
- 工作台保持运行时，每 15 分钟扫描一次来源目录。
- 未变化文件在重新校验 SHA-256 后跳过；新增或变化文件复制到本地。
- 复制后再次计算 SHA-256；不一致时记为错误。
- UI 提供“立即备份”和“校验备份”操作。

## 安全恢复

- 用户必须输入绝对恢复路径，并先执行恢复预览。
- 目标目录必须为空；恢复过程不会覆盖用户已有文件。
- 恢复前逐项检查 manifest、路径、文件大小和 SHA-256。
- 远端增量归档会拒绝绝对路径、路径穿越、符号链接/硬链接、特殊文件、重复归档成员及过大成员；通过校验后按 manifest 顺序回放增量归档。
- 远端文件恢复到所选目录下的 `remote_gpu/<category>/files/`，不会自动覆盖或替换原 GPU 实例。
- 任何恢复过程异常都会清理本次创建的目标目录，避免留下看似完整的半成品。
- 当前提供整库恢复预览与执行；单文件选择恢复和原位覆盖恢复未实现。

## 安全边界

不跟随符号链接；排除版本控制目录、虚拟环境、缓存、隐藏目录、回收站，以及凭据/密钥/Cookie/Token/密码相关文件。JSON、脚本、配置和文本资产会扫描凭据字段或疑似硬编码凭据；命中时整文件跳过。SSH 私钥只用于连接，不备份。POSIX 系统将备份目录/子目录限制为当前用户可访问（0700），备份文件与 manifest 限制为当前用户可读写（0600；原文件带所有者执行位的脚本保留为 0700）；Windows 使用当前用户数据目录继承的系统 ACL。备份只写入本机目标，不上传到工作台服务或 GitHub。

## 当前限制与验收状态

- 代码已接入本地自动备份、当前已部署 ComfyUI 实例 SSH 增量归档、校验、恢复预览和用户指定空目录恢复。
- 尚未连接真实用户 GPU 实例进行文件传输；不能据此宣称云端实机备份成功。
- 完整 Python 回归测试尚未在当前环境执行；GitHub Actions 最近失败且 job steps/logs 不可用，根因未知。
- Windows 用户目录/权限、安装向导、桌面窗口和 WebView2 尚未实机验收。
- 当前备份的是模型矩阵 catalog，不是模型权重。
