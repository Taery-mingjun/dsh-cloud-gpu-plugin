# 私有生产遗产机制差集审计（P0-05）

> 目标：只迁移可复用的产品机制，不把个人生产环境、实测快照、私有提示词/样本/备份带入软件默认数据或安装包。
> 本文只记录机制级结论和数量，不复制遗产卡正文、提示词、账号、端点或私人资产。

## 固定来源与采集口径

- 遗产仓：`Taery-mingjun/cloud-gpu-workbench-heritage`
- 遗产基线：`b6ed9b76c4904e5ba9e637aa9e559fdfd6009f8d`
- 主要来源：`docs/WORKFLOW.md`、`docs/GATES.md`、`docs/ROUTE-INDEX.md`、`docs/DISCIPLINE.md`、`docs/PROJECT-MGMT.md`、`experience/INDEX.md`
- 主线实施基线：`work/product-completion-20261224`
- 主线文件：`core/api.py`、`core/production.py`、`core/experience_ingest.py`、`core/flywheel.py`、`core/manifest.py`、`data/experience.json`
- 采集方式：按源码/文档结构提取阶段、字段、命令、状态和记录数量；不把文档存在当作代码实现。

## 遗产机制清单

| 机制 | 遗产定义 | 主线现状 | 判定 |
|---|---|---|---|
| 阶段门禁 | W0–W9 执行门；9 个生产阶段；每阶段有准入、准出和证据判据 | `core/production.py` 有 9 个阶段（01–09）、服务端 gate、版本、锁定、推进/跳过；阶段内容和遗产门禁并非逐项同构 | 部分实现，需逐阶段映射 |
| 生产 SOP | 每批有意图、参数、产物、验收回执；锁稿后修改走新批次 | 主线有项目/批次/作品生命周期，但尚未证明每批独立目录、完整意图与参数清单、签字回执齐全 | 部分实现 |
| 生产认领 | 单资源单 owner、TTL、释放、冲突拒绝 | `POST /api/production/claim` 有 TTL、owner/token、跨进程锁定和释放；创建批次校验有效 claim | 已有代码，需补并发/过期/跨进程验收证据 |
| 命名规则 | 统一命名与校验 | `POST /api/production/check-name` 存在，但规则将卡型硬编码为 AMD/A10/CPU，未见插件化规则注册 | 部分实现，需配置化 |
| Manifest | 每批的意图、参数、产物、校验、验收元数据 | 批次对象含 `production.schema_version`、owner、状态、时间和 review_round；没有证据证明已实现完整、可独立校验的批次文件 manifest | 部分实现 |
| 机器质检 | 机器先验技术项，输出可复验结果；人工决定主观质量 | Studio `review.precheck` 声明检查比例/尺寸/重复/视频信息；需确认真实实现、证据输出和失败边界；未证明母版 VLM/QC 能力等价 | 部分实现 / 等价性 UNKNOWN |
| 人工审核 | 人工作合格/不合格最终决定 | 主线有 `project-media/action` 与生产批次 reviewing 状态；需完成 UI/API/持久化端到端验收 | 部分实现 |
| 返工历史 | 返工不覆盖旧产物，保留轮次、裁决和历史 | 批次维护 review_round、last_rework_at；被拒素材追加 review_history，但当前可见记录仅含 decision/time，缺少返工原因、对应轮次、旧新产物关联 | 部分实现，历史字段不足 |
| 经验卡 | 有编号、触发条件、证据等级、探针/修法、可检索入口 | 主线有经验读取/搜索、提交 inbox、显式 approve；入口与来源治理仍需完善 | 部分实现 |
| 复利飞轮 | 消费事件、召回命中、决策变化、A/B 对照，计算 R1/R2/R3 | `core/flywheel.py` 有事件校验、append-only JSONL、三率与 UNMEASURED；模块内有 9 项 selftest；独立 CI 是否执行该 selftest 尚未证实 | 代码存在，CI 接线 UNKNOWN |

## 经验卡差异与数据边界

- 遗产 `experience/INDEX.md`：43 个唯一 EB 编号。
- 遗产 `docs/ROUTE-INDEX.md`：42 个唯一 EB 引用；EB-060 未出现在路由索引，索引中的“42 张”统计已过时。
- 主线 `data/experience.json`：51 条记录，其中 43 条带有 `7900-EB-*` 来源标记，8 条为主线自身记录；43/43 遗产卡均能找到来源映射。
- 对主线 51 条记录做字段/文本特征扫描：11 条包含绝对路径样式，4 条包含 IPv4 样式；未检测到邮箱、token/密码字段或明确的提示词正文键。该扫描不能替代人工隐私审查。
- **风险判定：FAIL（不适合作为通用软件默认经验数据原样随包分发）**。这些 43 条记录含个人生产环境与实测上下文，不应直接成为公开软件的默认知识库。后续只保留经过脱敏、抽象和可复验验证的通用方法；具体环境快照留在私有遗产/私包。
- 私有补丁包与其提示词、样本、配方、技能继续独立分发；本次审计未读取或复制任何提示词正文。禁止把 283 条原始提示词、样本、备份写入主线、安装包、默认数据或测试 fixture。

## 当前实现核查

### 经验卡提交与审批

`core/experience_ingest.py` 已有：
- 必填字段校验、指纹去重、append-only inbox；
- 默认证据等级 D / UNVERIFIED，不因用户自述自动升级；
- 需要维护者显式调用 `approve()` 才写入运行时经验库；
- 对常见 API key、token、密码、Cookie、私钥格式做扫描；
- 对应测试文件有 8 项测试，包含跨进程去重/审批。

仍有缺口：
- 私人路径、IP、设备/账号标识不在当前私密扫描规则内；
- `approve()` 函数尚未作为受控命令/API/UI 功能暴露；当前 CMDS 中只有 experience.submit/list；
- 需要确定审批者权限模型，不能让普通客户端通过任意 dispatch 提交未授权审批；
- 需要对历史数据做来源、脱敏和回归校验。

### 生产认领与批次

`core/api.py` 已实现 claim/release、TTL、owner/token 校验、批次状态流转：
`batch_created → producing → reviewing → producing(rework) → completed`。
但返工仅追加部分 review_history 字段，尚不足以完整还原每轮“谁因何拒绝、返工指令、输入版本、输出版本、复审结果”。

### 生产工作流与飞轮

`core/production.py` 有 9 阶段服务端 gate、历史版本、审计记录、镜头生命周期、候选产物、重试/晋级、连戏检查和拼接计划。
`core/flywheel.py` 有消费事件校验、追加账本、R1/R2/R3；分母为零时返回 UNMEASURED，避免假绿。
这些是已存在的代码路径，不代表真实生成器、VLM、外部平台和 CI 全链路已通过。

## 下一步整改卡

1. 将 43 条 `7900-EB-*` 记录从产品默认数据迁出，或逐条转成无个人环境信息的通用方法卡；保留 8 条主线自有卡，前提是逐条隐私检查通过。
2. 建立数据迁移脚本与回归测试：旧经验库备份、脱敏迁移、ID 稳定、重复/引用检查、升级回滚；不在当前审计阶段直接删除历史数据。
3. 补全经验卡审批的受控服务命令与权限测试；增加路径/IP/本机用户名/私有域名等隐私检测或明确的脱敏策略。
4. 将批次 manifest、意图/参数/产物/验收回执做成可校验 schema；完善返工历史字段与每轮产物关联。
5. 将命名规则移入配置/平台能力声明，不把平台型号写死在业务 handler。
6. 为机器质检定义三值 PASS/FAIL/UNKNOWN 和证据结构；与人工最终审核分离。
7. 把飞轮 selftest 接入正式测试套件/CI，并验证断电、并发追加、损坏行、旧卡引用和空分母行为。

## 当前判定

- P0-05：DOING。机制清单与数据差异已完成第一轮审计；私有经验数据清理、批次 manifest、返工历史和机器质检等价性仍未完成。
- 不得将文档/接口存在标记为功能 PASS。


## 额外发现：生产矩阵与部署手册越界进入主线

主线还存在一组不应默认随工作台软件分发的私有生产资料：

- `assets/deploy/model_matrix.json`：约 49.8 KB / 1,488 行，包含 GPU 目录、模型预设、性能数据、部署/软链接规则、来源与排行榜数据；静态扫描还发现 3 个 IPv4 字面值。
- `core/manifest.py` 将 W7900/A10/MI300X 的矩阵数据直接嵌入 Agent manifest；`core/studio.py` 的模型矩阵查询直接从该 manifest 读取。
- `docs/PLAYBOOK-0-TO-DEPLOY.md`、`docs/MULTI-CARD-ROUTING.md` 被 manifest 的 cold-start/playbook 引用，属于具体部署与多卡路由资料。
- 这与“`production-matrix` 独立仓库，不混入工作台”的项目边界冲突。不能仅靠仓库私有来解决，因为这些文件会进入软件默认数据/安装包。
- 处理方向：工作台只保留通用 Matrix Provider/插件契约和空能力声明；实际 GPU×精度×模型最优矩阵、价格/实测数据和部署专属资料留在独立 `production-matrix` 或经授权的插件中。拆除前先梳理所有代码/测试/manifest 引用，确保无功能静默丢失。

本轮尚未删除或迁移这些文件；它们被登记为明确整改项，避免在没有替代接口时粗暴删文件。


## 运行路径整改进度（2026-12-24）

已在实施分支统一运行数据目录：
- 经验候选 inbox 和审批后的 experience.json 不再写到程序根目录，改用动态 `store.DATA_DIR`；
- flywheel 默认调用不再回落到源码/安装目录 `data/`，改用共享 store 模块；
- store/wizard/addons 使用统一 paths provider；secrets、gallery、production 等原本依赖 store.DATA_DIR 的模块随之受益。
- 新增路径与默认数据落点测试；CI run #1114 的 Python 3.10/3.12 全矩阵通过。

本项路径缺口在实施分支判定 PASS（自动化证据）；真实 Windows 安装目录只读、升级保留用户数据、实际打包运行仍 UNKNOWN。遗产数据脱敏、Matrix 独立化、返工历史、机器质检等问题仍未解决，P0-05 整体保持 DOING。
