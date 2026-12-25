# DSH 页面内工作台与 Agent 接入

## 产品结构

插件本身就是《云 GPU 工作台》产品。DSH 只是宿主入口；Python 服务和原 WebUI 保持独立运行，其他 Agent 可走同一 harness-agnostic manifest/API。

- Host：`src/index.ts` 注册只读工具。
- Client：`src/client/index.ts` 通过增量 `settings.section` Slot 嵌入完整工作台 WebUI。
- Runtime：`src/runtime-manager.ts` 检查/启动包内 Python 服务；配置、项目和备份写入各操作系统的用户数据目录，端口冲突时拒绝静默漂移。
- Gateway：`src/workbench-client.ts` 固定 loopback GET allowlist。

## DSH Agent 工具

总览、manifest、项目、批次、GPU 矩阵状态/查询、方法论、配方、用户工作流列表/详情、公开默认工作流模板、项目树、作品/提示词元数据、用户经验检索、能力包发现、复利状态、备份状态、数据更新状态、Agent 对齐协议和排行榜服务状态。写操作仍由工作台原权限闸和用户确认处理，不由本 Host 适配器绕过。

## 主线优化继承

UI、功能键、灯箱、响应式网格、工作区布局、备份、GPU 矩阵、排行榜提交、能力包和复利代码均来自主线；逐项映射见 `docs/MAINLINE-INTEGRATION-MATRIX.md`。

## Agent 对齐

用户自己的 Agent 按 `docs/AGENT-CONFORMANCE-PROTOCOL-v1.md` 先读取 manifest、项目、私有工作流目录、公开默认模板、方法论和矩阵，再映射现有流程、报告缺口、检查权限与证据。缺工具/数据/权限时返回 UNKNOWN，不得重建或擅改用户已有工作流。

## 关键限制

- GPU 排行榜服务未配置；只读工具返回真实状态，不伪造排名。
- 没有可用矩阵数据时返回 UNKNOWN；用户私有实测数据不进入默认包。
- DSH 冷启动、Slot 渲染和 UI 实机验收仍 UNKNOWN。
- 签名/哈希不等于沙箱；资产内脚本不自动执行。
