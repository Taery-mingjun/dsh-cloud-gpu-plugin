# 母版 API → 主线 API/命令交叉映射（2026-12-24）

## 口径

- 母版：`cloud-gpu-workbench-base-ref@53e2b0bbf9c97069ac9e1b01aa29dac2d6971734`，68 个唯一 API 路径表达式。
- 主线实施基线：`cloud-gpu-workbench@work/product-completion-20261224`，36 个 HTTP 路由条目、85 个原子命令。
- 本表是功能候选映射，不是已验收的功能等价声明。标为 PARTIAL 的必须继续逐字段/逐副作用核验；UNMAPPED 表示当前没有找到可信对应入口，不代表最终决定不实现。
- 禁止用“同名”“同属图库/工作流”直接判定等价。

## 交叉映射

| 母版路径 | 主线候选入口 | 状态 | 差异/待核 |
|---|---|---|---|
| `/api/agent` | `agent.manifest / product.entry` | PARTIAL | Agent 元数据入口；需核对 compliance 和 agent-specific routes |
| `/api/agent/compliance` | `—` | UNMAPPED | 主线未找到等价合规检查命令 |
| `/api/agent/spec` | `agent.manifest` | PARTIAL | 可返回机器可读能力清单；字段与母版 spec 未逐项核对 |
| `/api/agent_spec_md` | `agent.manifest` | PARTIAL | Markdown 自描述格式未确认等价 |
| `/api/archive` | `—` | UNMAPPED | 归档动作没有独立等价命令 |
| `/api/assemble` | `production.workflow.submit / generate_image` | PARTIAL | 流程提交和生成存在，但组装契约不等价未验证 |
| `/api/asset` | `gallery.get` | PARTIAL | 可读资产元数据；原始媒体字节读取缺失 |
| `/api/asset_tree` | `—` | UNMAPPED | 没有资产树命令/UI |
| `/api/auto` | `review.precheck` | PARTIAL | 技术预检存在；自动质检范围/回执未证明等价 |
| `/api/cancel` | `—` | UNMAPPED | 没有统一任务取消命令 |
| `/api/catalog_init` | `—` | UNMAPPED | 资源库初始化缺失 |
| `/api/catalog_tree` | `—` | UNMAPPED | 资源库目录树缺失 |
| `/api/commit` | `production.shot.promote` | PARTIAL | 镜头晋级存在；合格资源库入库语义未证明等价 |
| `/api/dedup` | `gallery.dedup.report` | PARTIAL | 有报告命令；去重执行/人工确认链不等价 |
| `/api/dedup_report` | `gallery.dedup.report` | EXACT-ENTRY | 报告入口语义对应；响应字段仍需核验 |
| `/api/dim` | `gallery.meta` | PARTIAL | 元数据入口存在；尺寸缓存/刷新策略未核 |
| `/api/director/state` | `canvas.nodes / canvas.edit` | PARTIAL | 后端画布操作存在；状态读写和前端 UI 未接通 |
| `/api/dl` | `—` | UNMAPPED | 受控下载入口缺失 |
| `/api/dsh_media` | `—` | UNMAPPED | DSH 媒体读取入口缺失 |
| `/api/edit` | `engine.adjust / adjust / production.shot.retry` | PARTIAL | 调整/返工命令存在；图像编辑参数契约未核 |
| `/api/experience` | `experience.list / experience.submit` | PARTIAL | 读取/候选提交存在；维护者审批未暴露为受控命令 |
| `/api/export` | `—` | UNMAPPED | 批量导出缺失 |
| `/api/fav` | `gallery.favorite` | EXACT-ENTRY | 收藏动作入口对应；状态/并发/审计仍需核 |
| `/api/federate_status` | `—` | UNMAPPED | 外部知识同步状态缺失 |
| `/api/fedlibthumb` | `—` | UNMAPPED | 外部资源缩略图缺失 |
| `/api/film/repro` | `repro.capture / repro.replay / repro.variants` | PARTIAL | 复现命令存在；影视复现元数据/输出契约未核 |
| `/api/flow` | `engine.flow / production.workflow.advance / skip / goto` | PARTIAL | 流程推进存在；阶段语义/锁稿/恢复规则未核 |
| `/api/folders` | `—` | UNMAPPED | 目录浏览命令缺失 |
| `/api/gallery_library` | `gallery.list / gallery.get / gallery.stats` | PARTIAL | 图库查询存在；合格资源库和外部资源视图未核 |
| `/api/gen` | `generate_image / generate_video` | PARTIAL | 生成命令存在；ComfyUI 参数、队列、取消/回执未逐项映射 |
| `/api/id` | `gallery.get` | PARTIAL | 资产查询存在；稳定身份与历史身份迁移未核 |
| `/api/image_meta` | `gallery.meta` | PARTIAL | 元数据查询存在；完整 EXIF/sidecar 语义未核 |
| `/api/instances` | `provider.list / open_card` | PARTIAL | 平台/资源查询与开卡存在；母版多实例状态能力未证明等价 |
| `/api/insthealth` | `provider.health` | EXACT-ENTRY | 健康查询入口对应；状态字段/超时边界未核 |
| `/api/ledger` | `flywheel.rates` | PARTIAL | 复利率统计存在；生产审计台账不是同一数据域 |
| `/api/lib` | `gallery.list / gallery.get` | PARTIAL | 实例产物列表候选对应；来源/分页/排序未核 |
| `/api/library` | `gallery.materialize` | PARTIAL | 资源落盘存在；合格资源库管理/提交语义未核 |
| `/api/libthumb` | `—` | UNMAPPED | 资源库缩略图缺失 |
| `/api/list` | `gallery.list` | EXACT-ENTRY | 图库列表入口对应；筛选/分页/排序字段未核 |
| `/api/local` | `gallery.get` | PARTIAL | 资产查询存在；本地文件安全读取未接通 |
| `/api/logs` | `—` | UNMAPPED | 运维日志查询缺失 |
| `/api/loras` | `—` | UNMAPPED | LoRA 列表查询缺失 |
| `/api/materialize` | `gallery.materialize` | EXACT-ENTRY | 素材落盘入口对应；原子性/路径身份/副作用需核 |
| `/api/materialize_ra` | `production.shots.add` | PARTIAL | 镜头/角色资源登记存在；RA 元数据落盘语义未核 |
| `/api/meta` | `gallery.meta / production.workflow.get` | PARTIAL | 元数据/工作流读取存在；字段域不完全一致 |
| `/api/metrics` | `gallery.stats / flywheel.rates / sched.status` | PARTIAL | 部分指标可查；GPU/生产/缓存指标不全 |
| `/api/modules` | `adapter.list / addon.call` | PARTIAL | 适配器/插件命令存在；动态模块状态和 UI 未接 |
| `/api/ops` | `doctor.diagnose / health / sched.status` | PARTIAL | 诊断/健康/调度状态存在；运维概览字段未核 |
| `/api/policy` | `agent.manifest` | PARTIAL | Agent 能力清单可承载部分策略；母版 policy 语义未核 |
| `/api/qc` | `review.precheck` | PARTIAL | 技术预检存在；母版 QC/VLM 输出与范围未证明等价 |
| `/api/ra_meta` | `production.shots.list / production.shot.update` | PARTIAL | 镜头元数据可读写；角色/动作资产元数据未核 |
| `/api/resolve` | `—` | UNMAPPED | 安全媒体路径解析缺失 |
| `/api/restore` | `gallery.restore` | EXACT-ENTRY | 恢复入口对应；冲突/审计/版本字段需核 |
| `/api/review` | `review_gate / production.shot.review` | PARTIAL | 审核命令存在；可信人工确认服务端强制缺失 |
| `/api/score` | `—` | UNMAPPED | 质量评分/排名命令缺失；不能把 review.precheck 当评分 |
| `/api/shots` | `production.shots.add / production.shots.list` | PARTIAL | 镜头管理命令存在；字段/批量操作/排序未核 |
| `/api/status` | `provider.health / sched.status` | PARTIAL | 实例/调度状态可查；状态聚合语义未核 |
| `/api/tag` | `gallery.tag` | EXACT-ENTRY | 标注入口对应；标签分类/批量/回滚需核 |
| `/api/thumb` | `—` | UNMAPPED | 通用缩略图读取缺失 |
| `/api/tick` | `sched.tick / production.workflow.advance` | PARTIAL | 调度/工作流推进存在；母版 tick 语义未核 |
| `/api/trash` | `gallery.trash / gallery.trash.list` | EXACT-ENTRY | 回收站/软删除入口对应；保留期/清空/审计需核 |
| `/api/video` | `production.shot.video / generate_video` | PARTIAL | 视频生成/镜头关联存在；视频媒体字节读取和 Range 缺失 |
| `/api/videos` | `production.shot.video / gallery.list` | PARTIAL | 视频产物入口存在；历史视频索引/预览未核 |
| `/api/vlm` | `—` | UNMAPPED | 未找到真实 VLM 推理命令；review.precheck 是技术规则预检 |
| `/api/warm` | `—` | UNMAPPED | 缩略图预热/缓存预热缺失 |
| `/api/workflow` | `production.workflow.get / submit / advance / skip / goto` | PARTIAL | 工作流命令存在；九阶段/门禁/锁稿契约未逐项对齐 |
| `/api/yoko/*` | `—` | UNMAPPED | Yoko 外部工作台代理/适配器未接入 |
| `/api/yoko_media` | `—` | UNMAPPED | Yoko 媒体读取缺失 |

## 汇总

- 母版唯一路径表达式：68
- EXACT-ENTRY：8
- PARTIAL：38
- UNMAPPED：22

**注意：EXACT-ENTRY 只表示找到同一类动作入口，不表示参数、返回值、权限、幂等、缓存、错误码和恢复语义已一致。**

## 明确的功能缺口候选（优先核实）

1. 任务取消：母版 `/api/cancel`，主线未找到统一 cancel 命令。
2. 资源库初始化/目录树/资产树：母版 `/api/catalog_init`、`/api/catalog_tree`、`/api/asset_tree`，主线未找到等价树模型。
3. 安全媒体：母版 `/api/asset`、`/api/local`、`/api/dl`、`/api/thumb`、`/api/video`、`/api/yoko_media` 等，主线图库媒体读取未完成；PR #35 尚未合格吸收。
4. 批量导出/目录浏览/运维日志：`/api/export`、`/api/folders`、`/api/logs` 未找到等价命令。
5. 外部联邦资源：`/api/federate_status`、`/api/fedlibthumb`、`/api/yoko/*`、`/api/yoko_media` 未找到适配器。
6. VLM/评分：母版 `/api/vlm`、`/api/score` 未找到真实推理/评分等价实现；主线 `review.precheck` 仅有技术规则检查，不能冒充 VLM 质量判断。
7. 导演画布：有 `canvas.nodes/edit` 命令但前端无对应 UI，且需确认持久化/版本/撤销恢复语义。
8. 合格资源库/提交/归档：母版 `/api/commit`、`/api/archive`、`/api/library` 与主线 materialize/promote 不应直接视为等价。

## 下一步

- 将每条 PARTIAL/UNMAPPED 与母版路由块的真实参数、响应、状态机、副作用和 UI 按钮逐项核实。
- 对 UNMAPPED 做明确决定：实现、由插件提供、或经用户确认废弃；不得默默删除。
- 完成后将此表转成 P0-02 的 PASS/FAIL/UNKNOWN 证据表，并与 85 命令测试矩阵关联。
