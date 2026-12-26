# 项目收敛总纲与现状审计（2026-12-24）

> 本文件是本轮收敛工作的审计入口。它不代表功能已经完成；只记录已核对的仓库事实、产品边界和收敛裁决。
> 实施分支：`audit/project-convergence-20261224`，起点：`work/product-completion-20261224@d803151fb77de2967c7ee3a7960e478f25d43ddf`。
> 母版仓库只读；私库 `main`、公开仓库 `main` 均不在本轮写入范围。

## 1. 唯一产品定位

云GPU工作台是面向普通创作者的**作品展示与管理工作台、用户/项目资料管理中心，以及用户自己的 AI 助手的生产规程与知识接口**。

产品使命：**降低 ComfyUI 的硬件门槛和创作者技术门槛，让普通创作者也能利用云 GPU 平台实现自己的 AI 创作。**

工作台自身的职责：

- 管理用户信息、项目资料、素材、作品、版本、生产记录、审核反馈和经验证的知识。
- 展示作品及简略生产状态；支持用户肉眼查看、筛选、归档和审核。
- 保留母版已有的轻量人工介入入口：复制提示词、再生成几张、自然语言微调、合格、不合格、删除/恢复、上一张/下一张、序号、缩放和媒体切换。
- 向用户自己的 AI 助手提供结构化的项目上下文、通用方法论、既有工作流使用规程、Skills/MCP 能力与结果归档接口。
- 展示 AI 助手执行过程的简略状态；不向小白用户暴露节点图、复杂编辑器或内部编排细节。

用户自己的 AI 助手负责调用其已具备且经用户授权的生产工具，遵循工作台提供的规程使用用户已有工作流完成生产、检查、修正和归档。工作台提供规程、知识、项目数据和接口；不承诺任意第三方助手一定执行成功。

### 明确不属于当前工作台核心职责

- 云 GPU 平台的开卡、排队、部署、启停、运维和平台账户生命周期操作。
- 替用户完成平台注册、资料填写、充值、积分活动、领取或兑换。
- 接管第三方平台登录、捕获浏览器会话或代管平台 Cookie。
- 重新设计或替换用户已使用一个半月的母版生产工作流。
- 把节点画布、复杂工作流编辑器或平台运维控制台做成小白用户的主界面。

仓库中已有的 AMD、Provider、SSH、部署、ComfyUI 执行等代码先作为**历史实现/可选扩展/待隔离模块**登记。不得因代码存在就把它们继续扩展为核心产品承诺；在完成调用关系、数据依赖和兼容性审计前，也不得贸然删除。

> **2026-12-25 创造者裁决（九步工作流归属）**：九步平台流程是核心能力，保留在内部工作流，仅经 Agent 接口（`manifest` / MCP / `/api/op`）对用户自己的 AI 助手可见；小白首屏与外部入口（`product.entry` 等）只展示作品、项目、审核与交给 AI 助手的入口，不暴露开卡、排队、部署、充值步骤。不删除九步内部能力，只收紧可见性边界。

## 2. 仓库事实快照

| 项目 | 已核对事实 | 裁决 |
|---|---|---|
| 私库 | `Taery-mingjun/cloud-gpu-workbench`，private | 本轮唯一实施仓库 |
| 当前产品实施线 | `work/product-completion-20261224`，本轮起点 SHA `d803151fb77de2967c7ee3a7960e478f25d43ddf` | 现有功能基线，不直接覆盖 |
| 本轮审计分支 | `audit/project-convergence-20261224` | 本轮收敛文档与后续整理入口 |
| 私库 main | 与实施线比较为 diverged；实施线 ahead 192、behind 2 | 不自动合并、不强推、不重写历史 |
| 分支数量 | 收敛分支创建前 37 条；当前含本轮审计分支共 38 条 | 暂停新增平行分支；35 条既有非 main/work 分支已逐条比较 |
| Draft PR | #34 已关闭为已吸收/扩展；#35、#37、#38 仍为 Draft | 逐项吸收/拒绝/关闭，不以 PR 存在代表功能已交付 |
| 已合并 PR | #36 灯箱人工介入控制已合入实施线 | 代码接线已恢复；执行端和实例/媒体映射仍 UNKNOWN |
| 品牌资产 | 正式 Logo、Forge PNG/ICO 均在实施线资产目录 | 保留原资产，不重画、不替换 |

## 3. PR 收敛裁决

### PR #34：运行路径解析器

- 实施线已经包含 `core/paths.py`，并已将 store、wizard、addons、experience ingest、flywheel 等运行数据路径接入统一解析器。
- 实施线已有审查记录，指出还需审查日志、缓存、插件状态、备份及冻结安装目录只读行为。
- **裁决：功能方向已吸收到实施线；PR #34 不再单独合并，避免重复覆盖。** 后续只补剩余路径审计与真实 Windows 安装验证。

### PR #35：图库安全媒体预览

- 后端按稳定 asset_id 读取、MIME 白名单、文件类型校验、大小限制和 no-follow 思路有价值。
- 当前 PR 前端直接调用 `fetch()` 并读取初始化时的 `window.FORGE_TOKEN`，绕过统一 API 客户端；Blob URL 生命周期不完整；不支持视频 Range。
- 实施线审查文档已明确这些问题。
- **裁决：保留安全读取思路，不合并当前 PR。** 后续如仍需要素材预览，必须纳入唯一 API 客户端、使用动态令牌、统一释放 Blob URL，并明确视频 Range/降级策略及 HTTP 集成测试。

### PR #37：作品网格 12/9 密度

- 将作品网格改为桌面 4 列、窄屏 3 列，测试已覆盖 CSS 契约。
- 本次查询到 PR #37 head `04108d68478c4fa0ed03069595c03e30cc08c35b` 的 GitHub Actions CI 结果为 success。
- 它只完成响应式网格的第一步，不等于完整 12/9 槽位、DIY 布局、分页/虚拟滚动或真实设备验收。
- **裁决：可作为实施线的局部 UI 改进候选；保持 Draft，先确认与 Muse 原始设计及作品数据量行为一致，再决定吸收。**

## 4. 已发现的收敛阻塞

### 4.1 产品文档互相冲突

实施线现有文件仍保留旧方向，包括但不限于：

- `README.md`：将工作台描述为执行 GPU 查询、自动开卡、排队、SSH 部署和资源管理工具。
- `PROJECT.md`：将产品定义为 AMD 云 GPU 九步全流程客户端。
- `PRODUCT-CONTRACT.md`：以零技术前提的云 GPU 全流程自动化作为唯一产品判定式。
- `AGENT-EXECUTION-CONTRACT.md`：要求任意 Agent 通过工作台执行所有平台和生产能力。
- `AGENTS.md`、`ROADMAP.md`、旧 Kanban：仍把平台生命周期自动化列为核心能力/优先事项。

这些内容与本文件第 1 节的最新产品定位冲突。旧文件中的历史决策和技术事实可以保留为历史记录，但不得继续作为当前产品范围和开发指令。

### 4.2 主线、母版、功能分支没有形成单一流转

- 当前实施线与私库 main 分叉，不能简单地以 main 覆盖实施线，也不能直接将 192 个提交当成无需审查的产品差异。
- 多条历史分支包含功能、修复、实验和已被吸收的重复实现。
- 需要逐分支确认：是否已合并、是否仍有独有有效改动、是否被其他分支取代、是否可归档。
- 在完成比较前，不删除分支、不 force-push、不批量合并。

### 4.3 功能清单和验收状态尚未统一

已有 API 路由盘点、命令覆盖盘点、UI 映射、产品缺口总账和 Kanban，但状态口径、范围假设和验收依据并不完全一致。后续只保留一个总账入口；其他文档变为专题契约或只读历史，不重复维护多份状态表。

## 5. 收敛后的模块分类

| 分类 | 包含内容 | 处理原则 |
|---|---|---|
| 核心产品 | 用户/项目资料、作品与素材管理、作品集/图库、灯箱审核、版本与归档、用户偏好 | 保留并优先完善 |
| Agent 支持层 | Agent 规程、通用方法论、既有工作流说明、Skills/MCP、上下文读取和结果回写 | 复用已有实现，补齐契约，不另造平行入口 |
| 既有生产资产接口 | 用户已有 ComfyUI 工作流、生产记录、提示词变量槽、结果引用 | 保持兼容；由用户自己的 AI 助手调用其生产工具 |
| 可选/历史扩展 | AMD API、Provider、Cookie、SSH、GPU 生命周期、部署执行 | 冻结扩展；先隔离、标注和评估依赖，不纳入当前核心验收 |
| 工程基础 | 统一 API 协议、路径、权限、数据隔离、测试、安装升级、品牌资产 | 继续收敛，按证据验收 |
| 私有数据 | 私人提示词正文/样本/备份、私有经验、实测 GPU 矩阵和优化数据 | 不进入默认数据、安装包或公开仓库 |

## 6. 本轮收敛执行顺序

1. **范围统一**：以本文件为产品范围真源；修订 AGENTS、PROJECT、README、PRODUCT-CONTRACT、AGENT-EXECUTION-CONTRACT 和 ROADMAP 中的冲突指令。
2. **基线统一**：固定当前实施线 SHA；将 main 的 2 个独有提交逐个审查，只选择性吸收，不进行盲目合并。
3. **分支清点**：收敛分支创建前 37 条分支；35 条既有非 main/work 分支已逐条比较，当前总计 38 条（含审计分支）。逐条归档为当前实施、待吸收、已吸收重复、废弃实验、历史只读；只关闭/删除有明确证据的对象。
4. **PR 清点**：按第 3 节裁决 PR #34/#35/#37；不将旧分支 PR 直接并入主线。
5. **功能总账统一**：把母版功能、现有主线功能、Muse UI 目标和 Agent 接口统一到一张唯一验收总账，逐项标 PASS/PARTIAL/FAIL/UNKNOWN。
6. **代码职责收敛**：先做依赖图与调用关系盘点，再隔离历史平台执行模块；不以删代码代替架构收敛。
7. **测试和交付收敛**：统一唯一验证入口、CI 对应 SHA、安装包/用户数据保留验收和真实设备 UNKNOWN 清单。

## 7. 本轮禁止事项

- 不新增生产功能，不新增平台适配器，不新增开卡/部署/运维自动化。
- 不重写母版工作流，不删除尚未完成依赖审计的旧模块。
- 不将私人提示词、私人 GPU 数据或用户工作流私有正文写入默认安装包或公开仓库。
- 不改私库 `main`、母版仓库或公开仓库 `main`。
- 不批量合并、删除或强制更新分支。
- 不把静态文档、模拟数据、CI 通过或接口存在等同于真实生产验收。

## 8. 完成判据

- 当前产品定位只有一个权威版本，所有入口文档不再给出相反开发指令。
- 私库所有活跃分支和 PR 都有明确归属与处理结论。
- 母版能力、当前实现、UI 目标和 Agent 支持能力映射到唯一验收总账。
- 核心产品与可选/历史扩展边界清晰，核心 UI 不暴露平台运维或复杂节点编辑。
- 所有已吸收改动基于准确 SHA 通过相应 CI；未经真实环境验证的能力保持 UNKNOWN。
- 公开仓库 main 不变；最终软件发布前不提前同步实现代码。


## 9. 分支关系审计（2026-12-24）

本次使用 GitHub compare API，以 `work/product-completion-20261224` 为 base，对其余 35 条既有分支逐条比较。结果只判断提交祖先关系，不代表代码语义已审查。

### 9.1 已包含在实施线历史中的分支

以下 17 条分支相对实施线没有独有提交（compare 状态为 behind，ahead=0）。它们可列为历史/已吸收候选，但本轮不删除：

- `backend/complete-functionality-20261223`
- `feat/gallery-ui-parity-20261223`
- `feat/home-real-actions-20261222`
- `feat/mvp-project-gallery-20261222`
- `feat/reproduction-ui-parity-20261223`
- `feat/ui-1-reliability-20261222`
- `feature/production-closed-loop-20261223`
- `fix/ai-workbench-role-boundaries-20261222`
- `fix/backend-concurrency-20261223`
- `fix/muse-e2e-20261222`
- `fix/points-balance-contract`
- `fix/project-home-workspace-dom-20261222`
- `fix/unified-platform-onboarding-automation`
- `integration/base-heritage-20261223`
- `integration/base-parity-20261223`
- `quality/software-grade-clean-20261223`
- `quality/wizard-proof-verification-20261223`

### 9.2 仍有独有提交、必须单独审查的分支

以下 17 条分支包含实施线尚未包含的提交，不能仅凭分支名称认定已吸收，也不能直接合并：

| 分支 | 相对实施线独有提交 | 初步处理 |
|---|---:|---|
| `audit/repair-baseline-20261222` | 2 | 审计资料候选，检查是否仍有未记录结论 |
| `backend/production-pipeline-20261223` | 6 | 检查是否属于母版既有能力兼容；禁止引入新执行器范围 |
| `feat/gallery-media-read-20261223` | 5 | PR #35；不合并当前版本，按第 3 节整改 |
| `feat/platform-session-capture` | 39 | 与当前不接管平台登录态的边界冲突，冻结，不吸收 |
| `feat/runtime-path-provider-20261223` | 4 | PR #34；实现方向已在实施线复用，逐文件核对后关闭重复 PR |
| `feat/ui-implementation-20261222` | 3 | 检查品牌资产和 UI 有效差异，按 Muse 设计取舍 |
| `feat/unified-onboarding-mcp-ui` | 4 | 只吸收仍符合当前首屏/Agent 支持边界的内容 |
| `feat/works-grid-12-9-20261224` | 3 | PR #37；局部 UI 候选，保持 Draft |
| `fix/automatic-login-verification` | 11 | 检查是否依赖平台会话接管；不符合当前边界的部分冻结 |
| `fix/lightbox-human-intervention-20261224` | 10 | PR #36 已 squash 合并；不再重复合并源分支 |
| `fix/production-hardening-20261222` | 2 | 仅吸收通用安全/可靠性修复，先核对差异 |
| `fix/runtime-data-path-single-source-20261223` | 10 | 与已吸收路径提供器重叠；检查遗漏路径后不整支合并 |
| `integration/base-ui-parity-20261223` | 12 | 检查 Muse UI 有效差异；不将节点编辑器/平台控制台引入主界面 |
| `plan/product-kanban-20261223` | 12 | 计划文档候选，按本轮唯一范围和总账重新校准 |
| `quality/deploy-hostkey-strict-20261223` | 24 | 属部署/平台执行质量支线，当前核心范围冻结 |
| `quality/software-grade-20261223` | 1 | 检查是否有未吸收的通用质量修复 |
| `review/fresh-agent-e2e-20261222` | 1 | 审计证据候选；保留真实测试结论，不继承过期状态 |

### 9.3 主线关系

- 私库 `main@293557860c764aea8a5f9d0dd461f3cc36e00819` 与产品实施线比较为 diverged：实施线 ahead 192、behind 2。
- 该关系不是可直接 fast-forward 的状态。两个 main 独有提交须单独查看文件差异与行为影响；不得直接 merge main、rebase 或 force-push。
- 本轮新增审计分支独立于产品实施线；文档收敛完成后通过 Draft PR 审查，不直接合并到 main。

### 9.4 分支清理策略

- 先完成 17 条独有提交分支的语义审查，并对可吸收改动建立明确提交/文件证据。
- 对 17 条无独有提交的历史分支，待 PR/CI/文档引用检查完成后再统一清理。
- 不因分支旧、命名重复或状态落后就自动删除；删除必须有明确归档记录。


### 9.5 私库 main 的两个独有提交

已检查 main 的两个提交：

- `f8f3922f3f67c60ed9b05103c96a87a8d222bb6b`：新增 WebUI session cookie 安全测试 `tests/test_review_auth.py`。实施线缺少该测试文件，但已有 `core/review_auth.py`；已将该测试单独补入本轮审计分支（提交 `9a67d9ad7848ee457def8c237396945fecc6e51b`）。
- `293557860c764aea8a5f9d0dd461f3cc36e00819`：新增人工审核权限测试 `tests/test_human_decision_gate.py`。实施线已有同名测试，并额外覆盖 Agent 通过 `engine.flow` 绕过审核闸的情况；无需再合并 main 的版本。

裁决：**不合并 main 整条历史**。两个独有提交的有效测试价值已逐项处理；其余实施线与 main 的差异仍需按文件/行为审查。


### 9.6 独有分支的代码级初审（非最终吸收结论）

- `backend/production-pipeline-20261223`：包含带 token 校验的图库文件读取、Range/HEAD 流式响应和 HTTP 集成测试。这是当前图库安全预览可复用的候选，但其文件路径打开、竞态防护、MIME/大小策略仍需逐行审查；暂不合并整支。
- `feat/gallery-media-read-20261223`：即 PR #35；与上项有相同目标，但当前 PR 前端绕过统一 API。暂不合并。
- `fix/runtime-data-path-single-source-20261223`：包含 launcher/store/session vault 路径改动和旧 store.resolve_data_dir 测试。实施线已有 core/paths.py 及更完整的 source/frozen Windows/Linux 测试；该分支不能整支合并。只检查 launcher 仍未覆盖的路径点；session vault 不属于当前核心范围。
- `integration/base-ui-parity-20261223`：包含额外导演生产界面和画布节点编辑操作。它会把复杂生产编辑器暴露给用户，与小白优先、复杂操作交给用户自己的 AI 助手的边界冲突；不吸收该 UI。
- `feat/platform-session-capture`、`fix/automatic-login-verification`、`feat/unified-onboarding-mcp-ui`：主要涉及平台会话捕获、浏览器登录和平台 session 管理；当前范围 EXCLUDED，冻结。
- `quality/deploy-hostkey-strict-20261223`：主要涉及 SSH/部署/HostKey；属于当前冻结的平台运维扩展，不吸收为核心产品。
- `fix/lightbox-human-intervention-20261224`：其功能通过 PR #36 squash 合入实施线；源分支的提交关系不同不构成再次合并理由。
- `feat/works-grid-12-9-20261224`：只改网格 CSS、UI 契约测试和映射文档；作为 PR #37 单独审查，不与本轮文档收敛混合。
- `feat/runtime-path-provider-20261223`：PR #34 已关闭；实施线已有路径提供器和更多运行时路径接入，原分支保留历史即可。
- `backend/production-pipeline-20261223` 的图库 HTTP Range 能力、`fix/production-hardening-20261222` 的 app/studio 小范围硬化、`quality/software-grade-20261223` 的 API 测试、`audit/repair-baseline-20261222` 的旧 API 测试，仍需基于当前实施线逐项比对，不能按分支整体合并。
- `feat/ui-implementation-20261222`：仅涉及 index/onboarding/wizard 三个文件的小改动；未见品牌资产文件变更。是否吸收须先确认不会引入旧入口或替换正式 Logo。
- `plan/product-kanban-20261223`：除路径相关代码外主要是旧 Kanban 文档；该文档已在本轮降级为历史入口，剩余路径改动按上文单独审查。
- `review/fresh-agent-e2e-20261222`：是一份 2026-12-22 历史实测报告，包含已过时的平台会话捕获和部署验收目标；保留为历史证据，不作为当前产品验收清单。

以上为代码文件范围和职责边界的初审，不代表这些候选已通过完整测试或安全审查。
