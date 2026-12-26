# 实施与验收计划

## 已提交到工作分支

- [x] 从主线提炼现有 Python 服务、52 个 core 模块、WebUI、品牌资源和公开默认数据。
- [x] 对 UI、功能键、排行榜、矩阵、备份、能力包等关键源文件做 Git Blob 对照，确认与主线一致。
- [x] 继承作品/项目/灯箱、四个主要人工审核动作、响应式网格、布局、导演画布和复现 UI。
- [x] 继承 GPU 专项卡、矩阵 Provider、用户矩阵提交、数据热更新、备份、能力包和复利模块。
- [x] 新增只读矩阵状态/查询、方法论、配方、用户工作流详情、公开默认工作流模板、排行榜状态和 Agent 对齐协议 API 与 DSH 工具。
- [x] 建立统一包加载、统一创作资产、GPU 矩阵/排行榜、Agent 工作流自检和 UI/功能键 DIY 契约。
- [x] 通用包加载器完成 Schema/签名/哈希/路径检查与隔离存储；四类包的后续类型分派仍未完成。
- [x] 增加声明式 Workspace Profile/Action Binding Schema 与静态校验器；不执行任意脚本。
- [x] 增加 creative_asset Schema 校验、Agent conformance report Schema、GPU 矩阵 v2 Schema 和 GPU 排名条目 Schema。
- [x] 新增机器可读 Agent 对齐协议接口及 DSH 查询工具。
- [x] 用户 Agent 可通过只读接口读取项目树、作品/提示词元数据、工作流、公开模板、经验库、已安装能力包、方法论、模型矩阵、备份状态和数据更新状态，按协议生成查缺补漏报告。
- [x] 默认排除私人经验、私有提示词/工作流、信任密钥、凭据、运行态数据和个人 referral。

## 已识别但不能冒充完成

- GPU 排行榜：现有主线只有候选提交/质量闸；公共排名服务未配置，UNKNOWN。
- GPU 矩阵：Provider 和 Schema 已继承，当前随包没有用户私有实测数据；无数据时 UNKNOWN。
- 功能键：继承主线启用/禁用状态；未接通入口不能擅自点亮。
- Agent 工作流对齐：协议、报告 Schema、只读查询工具已建立；真实用户 Agent 端到端审计尚未执行。

## 尚未验收

- [ ] TypeScript/tsdown 构建、类型检查、bundle purity（UNKNOWN）。
- [ ] Python API 新增矩阵路由、Provider 过滤、公开模板读取和回归测试（UNKNOWN）。
- [ ] 创作资产包签名导入、Schema 拒绝和文件关联测试（UNKNOWN）。
- [ ] DSH 冷启动、服务自动启动、页面 Slot、登录会话（UNKNOWN）。
- [ ] UI：框架/Logo、12/9 网格、灯箱四键、功能键和工作区 DIY 实机验收（UNKNOWN）。
- [ ] 本地备份、验证、恢复实测（UNKNOWN）。
- [ ] Q1–Q5 × GPU × 任务矩阵实际数据迁移和推荐验收（UNKNOWN）。
- [ ] GPU 排行榜审核、可比性分组、服务端排名发布（UNKNOWN）。
- [ ] 用户 Agent 按协议完成工作流映射、缺口报告、Preflight 和结果回写（UNKNOWN）。
- [ ] Windows/Linux/macOS/Android 安装、升级、卸载验证（UNKNOWN）。

不触发 GitHub Actions。PR 保持 Draft，不合并、不公开。


## 工程质量整改（2026-12-26）

- [x] 新增统一工程质量治理规范：性能 100× 实测目标、冗余代码减少 50% 目标、Bug 修复性质测试、不变量证明/反例。
- [x] 建立首版核心不变量登记册，覆盖包加载、资产、生产、复现、复利、权限、兼容、恢复和审计。
- [x] 新增确定性生成式性质测试：逐字节篡改拒绝、文件清单精确匹配、路径遍历族拒绝、包版本不可覆盖。
- [ ] 建立端到端性能基线和可重复基准报告（UNKNOWN）。
- [ ] 完成全仓库冗余代码盘点及行为等价映射（UNKNOWN）；尚未删除代码，避免无证据破坏功能。
- [ ] 完成生产/复现/复利/跨账户隔离等全部不变量验证（UNKNOWN）。
- [ ] 执行 Node/TypeScript/Python 本地测试及平台验证（UNKNOWN）；未触发 GitHub Actions。
