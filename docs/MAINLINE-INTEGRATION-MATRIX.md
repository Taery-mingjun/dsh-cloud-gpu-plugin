# 主线优化继承与缺口总账

源仓库：`Taery-mingjun/cloud-gpu-workbench`
源锚点：`main @ edd7d550fdf59104b91f31326f3059ca93016747`
本文件区分“源码已继承”和“功能已验收”，不得把前者写成后者。

## 1. 已逐项核对源码一致性

下列关键文件在插件 `workbench/` 中与主线文件 Git Blob 完全一致：
- `core/leaderboard.py`、`core/matrix_provider.py`、`core/user_matrix.py`、`core/creative_capability_packages.py`、`core/backup.py`；
- `web/index.html`、`web/app.js`、`web/style.css`、`web/brand.css`；
- `web/function-keys.js`、`web/capability-packages.js`、`web/plugin-views.js`、`web/portfolio-tree.js`、`web/director-canvas.js`、`web/workspace-layouts.js`；
- `web/start.js`、`web/start.css`、`web/wizard.js`、`web/onboarding.html`、`web/onboarding.css`；
- `data/methodology.json`、`data/gpu-matrix/amd-cloud-measurement-template.json`、`data/leaderboard/schema.json`。

因此 UI、按键、排行榜、矩阵、备份和能力包不是另写的替代品，而是继承主线实现。

## 2. 主线能力继承表

| 主线能力/优化 | 插件中的承载位置 | 当前判定 |
|---|---|---|
| 品牌、页面框架、亮暗主题与布局 | `workbench/web/*`、`workbench/assets/*.b64` | 源码已继承；实机显示 UNKNOWN |
| 功能键注册表与导航显隐 | `workbench/web/function-keys.js` | 源码已继承；目前是静态默认注册表，用户可编辑的完整动作绑定系统仍待实现；当前平台入口及部分高级入口仍按主线标记 disabled |
| 作品网格、图片/视频浏览、灯箱 | `workbench/web/app.js`、gallery 模块 | 源码已继承；交互验收 UNKNOWN |
| 灯箱人工介入四键 | 主线作品审核 UI/API | 源码已继承；必须继续验收复制提示词、合格、不合格、删除 |
| 项目/批次/作品管理 | `workbench/core/*`、`workbench/web/*` | 源码已继承 |
| 一图一提示词一完整复现链 | `gallery.py` metadata + creative asset schema | 新增稳定 prompt/model/workflow/script/execution refs 与关系类型校验；UI 编辑入口和批量迁移仍待验收 |
| 作品网格 12/9 响应式优化 | 主线 WebUI | 源码已继承；实机布局 UNKNOWN |
| 框架/Logo 对齐与功能键注册表 | 主线 UI 优化 | 源码已继承 |
| 工作区布局 DIY | `workspace_layouts.py`、`workspace-layouts.js` | 已继承局部布局 DIY（显隐/排序/网格/密度）；新建完整 Workspace/Action Binding 契约和 Schema 校验器，但 UI 配置持久化与任意动作绑定尚未实现 |
| 导演画布/复现/作品集树 | 对应 core 与 web 模块 | 源码已继承；普通用户默认不暴露复杂生产面板 |
| 本地备份、验证、恢复预览 | `core/backup.py`、API 与 UI | 源码已继承；真实备份/恢复实测 UNKNOWN |
| GPU 专项卡、用户矩阵提交 | `gpu_specialty_cards.py`、`user_matrix.py`、相关 Schema | 源码已继承；数据仍按用户授权隔离 |
| 矩阵 Provider 与数据热更新 | `matrix_provider.py`、`data_updates.py` | 源码已继承；当前没有可用公开矩阵目录时必须返回 UNKNOWN |
| GPU/效率排行榜 | `core/leaderboard.py`、`data/leaderboard/schema.json` | 提交与质量闸代码已继承；公开排名服务未配置 |
| 能力包/创作包导入 | 两套母版专用模块 + 通用包加载器 | 两者并存；必须按包类型分派，不能互相替代 |
| 复利、经验沉淀、方法论 | `flywheel.py`、`experience_ingest.py`、`methodology.py` | 源码已继承；私有经验正文未打包 |
| 登录/平台入口 | 主线平台状态和导航代码 | 源码已继承；按主线权限/用户操作边界，不代表平台自动化已验收 |

## 3. 必须如实标出的功能缺口

### GPU 排行榜不是已上线的实时排名

主线 `core/leaderboard.py` 当前负责提交候选、质量闸和待审核队列；`list_rankings()` 返回 `SERVER_NOT_CONFIGURED`。插件新增只读状态工具，明确把该状态呈现为 UNKNOWN。不能把它宣传为已经完成的 GPU 排行榜。

### 模型矩阵当前没有可直接使用的完整公开目录

主线 Provider 支持版本感知热加载和查询，但本次随包只保留公开 Schema/空白模板，不携带用户私有实测矩阵；缺少有效目录时应返回 UNKNOWN。Q1–Q5 质量目标与 FP32/FP16/BF16/FP8/INT8 等计算精度已在新契约中拆成两个维度，尚需矩阵数据迁移与测试。

### UI 的功能键启用状态仍继承主线现状

功能键注册表中有些入口当前为 disabled。继承表示不丢失主线设计和代码，不等于擅自把未接通的按钮点亮。必须按功能键审计表逐项完成接口与交互验收。

## 4. 本轮补齐的跨 Agent 规范

- `docs/UNIFIED-ASSET-CONTRACT-v1.md`：作品、提示词、模型、工作流、生产脚本、矩阵、证据和授权的统一资产关系。
- `docs/PACKAGE-LOADING-PROTOCOL-v1.md`：plugin/capability/creative_asset/data 四类包的统一加载生命周期。
- `docs/AGENT-CONFORMANCE-PROTOCOL-v1.md`：用户 Agent 读取工作台契约、映射既有工作流、查缺补漏、Preflight、执行回写和证据验收。
- `docs/GPU-MATRIX-AND-RANKING-CONTRACT-v1.md`：Q1–Q5、计算精度、实测/公开采集、质量优先和榜单治理。
- `src/contract/creative-asset.schema.json`：创作资产记录 Schema，已接入通用包加载器。
- `src/contract/agent-conformance-report.schema.json`：Agent 自检报告 Schema。
- DSH 只读工具新增项目树、图库作品/提示词元数据、经验检索、已签名能力包读取、矩阵查询、方法论、配方、用户/公开工作流、备份状态、复利状态和排行榜状态读取。

## 5. 数据边界

- 私有经验记录、私有提示词/工作流正文、用户凭据、信任密钥和账号运行态不进入默认包。
- 用户自己的图片/视频、提示词、模型引用、完整工作流/生产脚本、执行记录和 GPU 实测矩阵是用户资产，可在用户明确授权下导入、备份、迁移或共享。
- 默认公开数据与用户私有资产分开；“本地保留”不等于“永远不能共享”，“能读取”也不等于“有权公开”。

## 6. 尚未完成的验收

- TypeScript 构建、类型检查、插件 bundle 检查：UNKNOWN。
- Python API 新增矩阵路由与 Provider 查询测试：UNKNOWN。
- DSH 实机加载、页面呈现、自动启动、登录会话：UNKNOWN。
- 作品灯箱四键、12/9 网格、布局 DIY、备份恢复：UNKNOWN。
- GPU 矩阵实际数据导入、Q1–Q5 推荐与证据校验：UNKNOWN。
- 排行榜服务端审核、可比性分组、排名发布：UNKNOWN。
- Agent 自检报告在真实用户工作流上的端到端验证：UNKNOWN。

不触发 GitHub Actions。PR 保持 Draft，未经批准不合并、不公开。
