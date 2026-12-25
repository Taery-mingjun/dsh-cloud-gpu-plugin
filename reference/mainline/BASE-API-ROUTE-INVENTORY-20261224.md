# 母版 API 路由盘点（P0-02 工作底稿）

- 母版仓库：`Taery-mingjun/cloud-gpu-workbench-base-ref`
- 固定源码：`53e2b0bbf9c97069ac9e1b01aa29dac2d6971734`
- 采集文件：`workbench.py`、`static/app.html`
- 采集范围：`workbench.py` GET 分发约 4847–6100 行、POST 分发约 6115–7357 行；前端页面 1–4000 行。
- 当前结论：**68 个唯一 API 路由根路径已由 handler 分支逐条枚举确认**。GET 侧 55 个、POST 侧 29 个，16 个路径两种方法均有处理；`/api/yoko/*` 是通配代理，不是每个子路径单独计数。
- 这只是路由清点，不代表 68 项契约都已核完。每项的完整参数、响应、权限、持久化、副作用、幂等与恢复策略仍在逐项补录，P0-02 保持 DOING。

## 68 个路由根路径

| 路由 | 方法 | 功能域 | 初步职责归属 |
|---|---|---|---|
| `/api/agent` | GET + POST | Agent 接入/规范 | AI/人工共用信息 |
| `/api/agent/compliance` | GET | 合规检查 | AI/人工共用信息 |
| `/api/agent/spec` | GET | Agent 自描述 | AI/人工共用信息 |
| `/api/agent_spec_md` | GET | 角色/动作规范 | AI/人工共用信息 |
| `/api/archive` | POST | 资源归档 | 人工决策/系统执行 |
| `/api/assemble` | POST | 提示词/生产组装 | AI 自动/人工可接管 |
| `/api/asset` | GET | 媒体读取 | 系统读取/AI辅助 |
| `/api/asset_tree` | GET | 资产树 | 系统读取/AI辅助 |
| `/api/auto` | GET + POST | 自动质检 | AI 自动/人工可接管 |
| `/api/cancel` | POST | 任务取消 | 人工决策/系统执行 |
| `/api/catalog_init` | POST | 资源库初始化 | 系统读取/AI辅助 |
| `/api/catalog_tree` | GET | 资源库目录 | 系统读取/AI辅助 |
| `/api/commit` | POST | 合格产物入库 | 人工决策/系统执行 |
| `/api/dedup` | GET + POST | 重复素材处理 | AI 自动/人工可接管 |
| `/api/dedup_report` | GET | 重复素材报告 | 系统读取/AI辅助 |
| `/api/dim` | GET | 图像尺寸元数据 | 系统读取/AI辅助 |
| `/api/director/state` | GET + POST | 导演画布状态 | 人工决策/系统执行 |
| `/api/dl` | GET | 下载 | 系统读取/AI辅助 |
| `/api/dsh_media` | GET | DSH 媒体读取 | 系统读取/AI辅助 |
| `/api/edit` | POST | 图像编辑/返工 | AI 自动/人工可接管 |
| `/api/experience` | GET | 经验库 | AI/人工共用信息 |
| `/api/export` | POST | 批量导出 | 系统读取/AI辅助 |
| `/api/fav` | GET + POST | 收藏 | 人工决策/系统执行 |
| `/api/federate_status` | GET | 外部知识同步状态 | 系统读取/AI辅助 |
| `/api/fedlibthumb` | GET | 外部资源缩略图 | 系统读取/AI辅助 |
| `/api/film/repro` | GET | 视频/影视复现 | AI/人工共用信息 |
| `/api/flow` | POST | 生产阶段流转 | AI 自动/人工可接管 |
| `/api/folders` | GET | 目录列表 | 系统读取/AI辅助 |
| `/api/gallery_library` | GET | 图库资产 | 系统读取/AI辅助 |
| `/api/gen` | POST | 图片生成 | AI 自动/人工可接管 |
| `/api/id` | GET | 媒体身份 | 系统读取/AI辅助 |
| `/api/image_meta` | GET | 媒体元数据 | 系统读取/AI辅助 |
| `/api/instances` | GET | 实例列表 | 系统读取/AI辅助 |
| `/api/insthealth` | GET | 实例健康 | 系统读取/AI辅助 |
| `/api/ledger` | GET | 生产台账 | AI/人工共用信息 |
| `/api/lib` | GET | 实例产物列表 | 系统读取/AI辅助 |
| `/api/library` | POST | 合格资源库管理 | 人工决策/系统执行 |
| `/api/libthumb` | GET | 资源库缩略图 | 系统读取/AI辅助 |
| `/api/list` | GET | 图库列表 | 系统读取/AI辅助 |
| `/api/local` | GET | 本地媒体读取 | 系统读取/AI辅助 |
| `/api/logs` | GET | 运维日志 | AI/人工共用信息 |
| `/api/loras` | GET | 模型/LoRA 列表 | 系统读取/AI辅助 |
| `/api/materialize` | GET + POST | 素材落盘 | AI 自动/人工可接管 |
| `/api/materialize_ra` | POST | 角色/动作资源落盘 | AI 自动/人工可接管 |
| `/api/meta` | GET | 生产元数据 | 系统读取/AI辅助 |
| `/api/metrics` | GET | 运行指标 | AI/人工共用信息 |
| `/api/modules` | GET | 模块清单 | AI/人工共用信息 |
| `/api/ops` | GET | 运维概览 | AI/人工共用信息 |
| `/api/policy` | GET | 生产策略 | AI/人工共用信息 |
| `/api/qc` | POST | 质量检查 | AI 自动/人工可接管 |
| `/api/ra_meta` | GET + POST | 角色/动作元数据 | 系统读取/AI辅助 |
| `/api/resolve` | GET | 媒体路径解析 | 系统读取/AI辅助 |
| `/api/restore` | GET + POST | 回收站恢复 | 人工决策/系统执行 |
| `/api/review` | POST | 人工审核 | 人工决策/系统执行 |
| `/api/score` | GET + POST | 质量评分 | AI 自动/人工可接管 |
| `/api/shots` | GET + POST | 镜头管理 | 人工决策/系统执行 |
| `/api/status` | GET | 实例状态 | 系统读取/AI辅助 |
| `/api/tag` | POST | 自动/人工标注 | 人工决策/系统执行 |
| `/api/thumb` | GET | 缩略图 | 系统读取/AI辅助 |
| `/api/tick` | GET + POST | 生产流水线推进 | AI 自动/人工可接管 |
| `/api/trash` | GET | 回收站 | 系统读取/AI辅助 |
| `/api/video` | GET | 视频媒体读取 | 系统读取/AI辅助 |
| `/api/videos` | GET | 视频列表 | 系统读取/AI辅助 |
| `/api/vlm` | GET + POST | 视觉模型质检 | AI 自动/人工可接管 |
| `/api/warm` | GET | 缩略图预热 | AI 自动/人工可接管 |
| `/api/workflow` | GET + POST | 工作流阶段 | 人工决策/系统执行 |
| `/api/yoko/*` | GET + POST | Yoko 外部工作台代理 | 系统读取/AI辅助 |
| `/api/yoko_media` | GET | Yoko 媒体读取 | 系统读取/AI辅助 |

## 前端调用初步盘点

- `static/app.html` 中可见 61 个不同的 `/api/...` 文本路径引用。
- 其中包含注释、说明文字、媒体 URL、动态拼接前缀，不等于 61 个真实调用点。
- 按源码逐行核对，母版页面共有 5 处 `fetch(`：2 处位于请求封装内部，另有 `/api/gen` 两次提交和 `/api/cancel` 一次取消直接调用 `fetch`，绕过了 `j()` 请求审计/统一处理入口；这 3 处应在后续前端协议整改时收编。
- 母版前端代码注释称 `j()` 有 37 处调用，但当前全文静态扫描得到 84 行调用表达式（包含注释、定义和包装层）；因此 49 的历史统计口径需要以 AST/去重规则重新核验。
- 历史总账中的“49 个前端调用”当前尚未复现出同一统计口径；需要基于 JS 调用表达式逐个去重，不能把 61 文本引用直接替换成 49，也不能把注释计为调用。
- 已确认的主要业务调用族：实例与健康、图库/媒体、质量审核、自动质检、Agent、工作流、镜头、Yoko 代理、资源库、经验、日志/运维、视频复现。

## 当前主线 API 对照

在主线 `main@235da5930ab04cc2035537bef110dffbd4e4bcec` 回读：
- `core/api.py`：36 条 HTTP 路由定义；统一业务入口是 `POST /api/op`。
- `core/handlers.py`：统一业务 dispatch 模块，`CMDS` 当前登记 **85 个原子命令**；其中包含向导/适配器/健康、Cookie/调度/排障、Agent 桥接、模型与平台、复现、生产导演、图库和插件扩展命令。命令注册与实际后端实现仍需逐条对照。
- `web/index.html`：11 个导航视图：platforms、projects、batches、experience、recipes、gallery、reproduction、production、workflows、flywheel、settings。
- `web/app.js`：全文件静态文本扫描仅发现 2 处 `fetch(`，两处均位于统一 `API` 客户端内部；其余业务代码应通过 API 包装器调用。仍需检查媒体 URL、原生 `<img>/<video>` 和下载链接的认证/错误处理路径，不能仅凭 fetch 计数判定完全统一。

主线 85 个已登记命令按命名空间分组（来自 `CMDS` 元组，具体实现分支仍需继续核对）：

- 向导/基础：`wizard.status`, `wizard.next`, `wizard.reset`, `step.list`, `step.show`, `adapter.list`, `health`, `version`
- 复利/会话/调度/排障：`flywheel.consume`, `flywheel.rates`, `cookie.status`, `cookie.probe`, `sched.status`, `sched.tick`, `doctor.diagnose`
- 用户贡献/入口/Agent：`experience.submit`, `experience.list`, `matrix.submit`, `matrix.list`, `product.entry`, `agent.manifest`
- 执行桥接：`engine.list`, `engine.get`, `engine.flow`, `engine.regen`, `engine.variants`, `engine.adjust`, `engine.submit`
- 模型/平台/工作台操作：`model.matrix_query`, `model.select`, `provider.list`, `provider.health`, `register`, `collect_points`, `open_card`, `deploy`, `stop_card`, `generate_image`, `generate_video`, `adjust`, `review.precheck`, `review_gate`, `canvas.nodes`, `canvas.edit`, `addon.call`
- 复现：`repro.capture`, `repro.replay`, `repro.variants`, `repro.slots.extract`, `repro.slots.apply`, `repro.slots.help`, `repro.sidecar.build`, `repro.sidecar.validate`, `repro.sidecar.save`, `repro.sidecar.load`
- 导演生产：`production.project.create`, `production.project.get`, `production.workflow.get`, `production.workflow.submit`, `production.workflow.advance`, `production.workflow.skip`, `production.workflow.goto`, `production.shots.add`, `production.shots.list`, `production.shot.update`, `production.shot.execute`, `production.shot.review`, `production.shot.retry`, `production.shot.promote`, `production.shot.video`, `production.continuity.check`, `production.stitch.plan`, `production.stitch.execute`
- 图库：`gallery.list`, `gallery.get`, `gallery.refresh`, `gallery.stats`, `gallery.favorite`, `gallery.tag`, `gallery.meta`, `gallery.dedup.report`, `gallery.trash`, `gallery.trash.list`, `gallery.restore`, `gallery.materialize`

主线路由（逐条按源码读取）：

```text
GET /api/health
GET /api/home/status
GET /api/projects
POST /api/projects
GET /api/batches
POST /api/project-media/action
POST /api/production/check-name
POST /api/production/claim
GET /api/production/batch
POST /api/production/batch
GET /api/experience
GET /api/experience/search
GET /api/recipes
GET /api/workflows
GET /api/workflow/{id}
GET /api/config
POST /api/config
GET /api/agent_spec
GET /api/wizard/status
POST /api/wizard/next
POST /api/wizard/reset
GET /api/adapters
GET /api/platform-sessions
GET /api/platform-sessions/{platform}/status
POST /api/platform-sessions/modelscope/api-token
POST /api/platform-sessions/modelscope/api-token/delete
GET /api/platform-sessions/modelscope/hardware
GET /api/cookie/status
GET /api/cookie/probe
GET /api/sched/status
POST /api/sched/tick
POST /api/doctor
GET /api/flywheel/rates
POST /api/flywheel/consume
GET /api/product/entry
POST /api/op
```

## 必须继续完成的契约字段

每个母版路由均需补全：
1. HTTP 方法与路径/查询参数/请求体字段及类型。
2. 成功响应结构、错误响应结构和 HTTP 状态码。
3. 是否读写；写入哪些文件/外部系统；是否可重复执行。
4. Token/身份/角色/实例权限要求。
5. 对应主线 route/handler/command 与数据模型。
6. 前端真实调用点与页面控件。
7. 自动化测试、故障路径、刷新/重启回读证据。
8. AI 自动、人工决策或协作责任；涉及主观采用/删除时保留人工确认。

## 已发现的主线协议缺口（P1 输入）

源码证据：
- `core/handlers.py` 的 `_ok()` 返回 `{"ok":true,"data":...,"error":""}`，`_err()` 返回 `{"ok":false,"data":...,"error":"..."}`。
- `core/api.py` 的部分 handler 直接返回旧结构，例如 `{"items": [...]}`、裸业务对象或 `{"error":"..."}`；`h_op` 又把所有 dispatch 失败统一映射为 HTTP 422。
- `core/api.dispatch()` 对非法 JSON、非法 body、鉴权失败、无路由、handler 缺失和内部异常使用不同错误外壳；例如非法 JSON是 `error.code/message` 对象，鉴权失败则是字符串。
- 因此目前只能判定“有统一业务 dispatch 雏形”，不能判定 HTTP API 已达到统一协议。P1-01 应保留兼容迁移，不得一次性破坏现有 UI。

建议目标协议（待 P1 实施并经测试确认）：

成功：

```json
{"ok":true,"data":{},"error":null,"meta":{"request_id":"...","protocol_version":"1"}}
```

失败：

```json
{"ok":false,"data":null,"error":{"code":"RESOURCE_NOT_FOUND","message":"资源不存在"},"meta":{"request_id":"...","protocol_version":"1"}}
```

## 证据边界与待核项

- 路由数量 68：PASS（以固定母版 commit 的 GET/POST handler 路径分支静态枚举为口径）。
- 68 路由完整契约：DOING。
- 49 前端调用：UNKNOWN（历史数字口径未复现）。
- 母版每条接口与主线 36 条 route 的行为等价关系：UNKNOWN。
- 真实 SSH/GPU/ComfyUI/Yoko 外部平台执行：UNKNOWN，静态源码盘点不能替代实机测试。
- 母版中存在机器特定路径、私钥默认路径、私有外部系统地址/数据；只记录功能边界，不迁移这些值进入通用产品。
- 母版页面或历史数据中若含私有提示词/样本，均不得复制到主线、安装包或测试 fixture。

## 下一步

继续 P0-02：按 GET/POST handler 分段补全每项参数、返回和副作用；同步 P0-03 复现前端调用统计；再完成主线 route/dispatch 对照。此文档只记录经源码确认的事实，不将初步职责标签当成最终权限策略。




## 源码分发位置（母版固定 SHA 回读）

从 `workbench.py` 的 GET/POST handler 分发区逐条提取，包含精确匹配、别名集合、前缀代理和末端路径守卫。GET 区间 4847–6100 行，POST 区间 6115–7356 行。

- 文件实际行数：7356
- API 路由分支记录：82
- 唯一 API 路径表达式：68（包含通配前缀 `/api/yoko/*`）
- 分发位置：

| 方法 | 路径表达式 | 匹配方式 | 源码行 |
|---|---|---|---|
| GET | `/api/director/state` | exact | 4864 |
| GET | `/api/instances` | exact | 4866 |
| GET | `/api/status` | exact | 4868 |
| GET | `/api/insthealth` | exact | 4871 |
| GET | `/api/policy` | exact | 4883 |
| GET | `/api/ledger` | exact | 4885 |
| GET | `/api/modules` | exact | 4894 |
| GET | `/api/score` | exact | 4896 |
| GET | `/api/loras` | exact | 4899 |
| GET | `/api/list` | exact | 4907 |
| GET | `/api/metrics` | exact | 4976 |
| GET | `/api/agent/spec` | alias-set | 4978 |
| GET | `/api/agent` | alias-set | 5044 |
| GET | `/api/shots` | exact | 5066 |
| GET | `/api/workflow` | exact | 5129 |
| GET | `/api/yoko/*` | prefix | 5156 |
| GET | `/api/yoko_media` | exact | 5240 |
| GET | `/api/tick` | exact | 5257 |
| GET | `/api/lib` | exact | 5263 |
| GET | `/api/dl` | exact | 5318 |
| GET | `/api/asset` | exact | 5327 |
| GET | `/api/dim` | exact | 5348 |
| GET | `/api/warm` | exact | 5377 |
| GET | `/api/film/repro` | exact | 5382 |
| GET | `/api/videos` | exact | 5390 |
| GET | `/api/dedup` | exact | 5407 |
| GET | `/api/dedup_report` | exact | 5428 |
| GET | `/api/catalog_tree` | exact | 5439 |
| GET | `/api/video` | exact | 5443 |
| GET | `/api/gallery_library` | exact | 5459 |
| GET | `/api/image_meta` | exact | 5513 |
| GET | `/api/libthumb` | exact | 5562 |
| GET | `/api/experience` | exact | 5594 |
| GET | `/api/fedlibthumb` | exact | 5619 |
| GET | `/api/federate_status` | exact | 5627 |
| GET | `/api/local` | exact | 5635 |
| GET | `/api/thumb` | exact | 5652 |
| GET | `/api/fav` | exact | 5698 |
| GET | `/api/meta` | exact | 5700 |
| GET | `/api/vlm` | exact | 5723 |
| GET | `/api/auto` | exact | 5726 |
| GET | `/api/asset_tree` | exact | 5731 |
| GET | `/api/dsh_media` | exact | 5734 |
| GET | `/api/folders` | exact | 5750 |
| GET | `/api/materialize` | exact | 5752 |
| GET | `/api/trash` | exact | 5755 |
| GET | `/api/restore` | exact | 5784 |
| GET | `/api/id` | exact | 5788 |
| GET | `/api/resolve` | exact | 5799 |
| GET | `/api/agent_spec_md` | exact | 5815 |
| GET | `/api/ra_meta` | exact | 5830 |
| GET | `/api/ops` | exact | 5832 |
| GET | `/api/logs` | exact | 5851 |
| GET | `/api/agent/compliance` | exact | 5866 |
| POST | `/api/workflow` | exact | 6131 |
| POST | `/api/score` | exact | 6213 |
| POST | `/api/tick` | exact | 6226 |
| POST | `/api/auto` | exact | 6237 |
| POST | `/api/vlm` | exact | 6245 |
| POST | `/api/materialize` | exact | 6249 |
| POST | `/api/dedup` | exact | 6253 |
| POST | `/api/yoko/*` | prefix | 6268 |
| POST | `/api/shots` | exact | 6447 |
| POST | `/api/director/state` | exact | 6532 |
| POST | `/api/tag` | exact | 6534 |
| POST | `/api/materialize_ra` | exact | 6565 |
| POST | `/api/archive` | exact | 6586 |
| POST | `/api/catalog_init` | exact | 6599 |
| POST | `/api/ra_meta` | exact | 6610 |
| POST | `/api/agent` | alias-set | 6625 |
| POST | `/api/flow` | exact | 6864 |
| POST | `/api/qc` | exact | 6973 |
| POST | `/api/fav` | exact | 6981 |
| POST | `/api/cancel` | exact | 7018 |
| POST | `/api/restore` | exact | 7021 |
| POST | `/api/edit` | exact | 7033 |
| POST | `/api/review` | exact | 7081 |
| POST | `/api/commit` | exact | 7164 |
| POST | `/api/assemble` | exact | 7197 |
| POST | `/api/library` | exact | 7209 |
| POST | `/api/export` | exact | 7266 |
| POST | `/api/gen` | guard | 7282 |

这张表只给出分发入口位置；尚未把每个 handler 的 query/body 参数、成功/失败返回、鉴权、持久化、副作用、幂等与恢复策略全部提取出来。因此 68 路由契约仍未完成，P0-02 保持 DOING。下一轮将按路由块继续补录契约，而不是把路由数量当作功能完成数量。


## 路由字段/副作用初步契约（静态提取）

固定母版 SHA：`53e2b0bbf9c97069ac9e1b01aa29dac2d6971734`。从 GET/POST handler 分发块提取：

- API 方法分支记录：82
- 唯一路径表达式：68
- 下表“字段触及”是该 handler 块中读取到的字段候选，不等于完整参数 schema；“副作用”是源码模式启发式，需人工逐条核验；返回码仅记录静态出现的 HTTP 状态码，不代表穷尽全部路径。

| 方法 | 路径 | 行号 | 字段触及（候选） | 副作用线索 | 状态码线索 |
|---|---|---:|---|---|---|
| GET | `/api/director/state` | 4864 | — | read/compute | 200 |
| GET | `/api/instances` | 4866 | — | read/compute | 200 |
| GET | `/api/status` | 4868 | — | read/compute | 200 |
| GET | `/api/insthealth` | 4871 | id | read/compute | 200 |
| GET | `/api/policy` | 4883 | — | read/compute | 200 |
| GET | `/api/ledger` | 4885 | n | read/compute | 200 |
| GET | `/api/modules` | 4894 | — | read/compute | 200 |
| GET | `/api/score` | 4896 | — | read/compute | 405 |
| GET | `/api/loras` | 4899 | — | read/compute | 200 |
| GET | `/api/list` | 4907 | deleted, ratio, w, h, action, sub, seq | read/compute | 200 |
| GET | `/api/metrics` | 4976 | f | read/compute | 200 |
| GET | `/api/agent/spec` | 4978 | id, name, artifact, gate, stages, skills, toolGroups | read/compute | 200 |
| GET | `/api/agent` | 5044 | stage, id, op, limit | read/compute | 200 |
| GET | `/api/shots` | 5066 | project, updated, revision, total, counts, ep, shots | read/compute | 200/500 |
| GET | `/api/workflow` | 5129 | project, current, updated, id, name, stages | read/compute | 200/500 |
| GET | `/api/yoko/*` | 5156 | ok, code, data, error, result, view, state | read/compute | 200/404 |
| GET | `/api/yoko_media` | 5240 | p, project, t | read/compute | 404/200 |
| GET | `/api/tick` | 5257 | — | read/compute | 200 |
| GET | `/api/lib` | 5263 | project, batch, n, items, scope | read/compute | 200 |
| GET | `/api/dl` | 5318 | f | read/compute | 404/200 |
| GET | `/api/asset` | 5327 | p | read/compute | 404/200 |
| GET | `/api/dim` | 5348 | f | SSH/remote | 400/200 |
| GET | `/api/warm` | 5377 | f, full | read/compute | 200 |
| GET | `/api/film/repro` | 5382 | — | read/compute | 200/500 |
| GET | `/api/videos` | 5390 | ssh_ready, mtime | read/compute | 200 |
| GET | `/api/dedup` | 5407 | apply, delete, mae | SSH/remote | 405/400/200 |
| GET | `/api/dedup_report` | 5428 | crit | SSH/remote | 200 |
| GET | `/api/catalog_tree` | 5439 | — | read/compute | 200 |
| GET | `/api/video` | 5443 | f | SSH/remote | 400/404 |
| GET | `/api/gallery_library` | 5459 | items, total, rel | read/compute | 200 |
| GET | `/api/image_meta` | 5513 | prompt, negative, unet, seed, steps, cfg, sampler | read/compute | 200 |
| GET | `/api/libthumb` | 5562 | f, full | read/compute | 400/200/404 |
| GET | `/api/experience` | 5594 | ts, items, source | read/compute | 200 |
| GET | `/api/fedlibthumb` | 5619 | f | read/compute | 400/200/404 |
| GET | `/api/federate_status` | 5627 | — | read/compute | 200 |
| GET | `/api/local` | 5635 | f, t | read/compute | 400/404/200 |
| GET | `/api/thumb` | 5652 | f, p, full | read/compute | 400/404/200 |
| GET | `/api/fav` | 5698 | — | read/compute | 200 |
| GET | `/api/meta` | 5700 | prompt, class_type, filename_prefix, prefix, id, stage, w | read/compute | 400/200 |
| GET | `/api/vlm` | 5723 | — | read/compute | 405 |
| GET | `/api/auto` | 5726 | run | read/compute | 405/200 |
| GET | `/api/asset_tree` | 5731 | — | read/compute | 200 |
| GET | `/api/dsh_media` | 5734 | p, t | read/compute | 404/200 |
| GET | `/api/folders` | 5750 | — | read/compute | 200 |
| GET | `/api/materialize` | 5752 | — | read/compute | 405 |
| GET | `/api/trash` | 5755 | scope | SSH/remote | 200 |
| GET | `/api/restore` | 5784 | — | read/compute | 405 |
| GET | `/api/id` | 5788 | id, w, h, date, f | read/compute | 400/404/200 |
| GET | `/api/resolve` | 5799 | id | read/compute | 400/200 |
| GET | `/api/agent_spec_md` | 5815 | character, action, id, seq | read/compute | 200 |
| GET | `/api/ra_meta` | 5830 | — | read/compute | 200 |
| GET | `/api/ops` | 5832 | — | read/compute | 200 |
| GET | `/api/logs` | 5851 | n | read/compute | 200 |
| GET | `/api/agent/compliance` | 5866 | prefix, character, action, stage, agent, by, path | read/compute | 200/404/500/400/409/502 |
| POST | `/api/workflow` | 6131 | action, project, stage, current, locked, force, artifact | state-write | 400/409/500/200 |
| POST | `/api/score` | 6213 | inst, f, by | read/compute | 200 |
| POST | `/api/tick` | 6226 | inst | read/compute | 200 |
| POST | `/api/auto` | 6237 | inst, limit, force | read/compute | 200 |
| POST | `/api/vlm` | 6245 | inst | read/compute | — |
| POST | `/api/materialize` | 6249 | inst, stage, items | read/compute | 200 |
| POST | `/api/dedup` | 6253 | inst, apply, delete, mae | SSH/remote | 400/200 |
| POST | `/api/yoko/*` | 6268 | project, stage, ok, data, error, settings, mode | read/compute | 404/400/502/200/409 |
| POST | `/api/shots` | 6447 | action, ep, id, ids, from, to, want | state-write | 400/200/404 |
| POST | `/api/director/state` | 6532 | — | state-write | 200 |
| POST | `/api/tag` | 6534 | inst, items, character, action, category, pose, auto | state-write | 400/200 |
| POST | `/api/materialize_ra` | 6565 | inst, character, action, items | read/compute | 400/200 |
| POST | `/api/archive` | 6586 | inst, items | read/compute | 400/200 |
| POST | `/api/catalog_init` | 6599 | inst, miss | read/compute | 200 |
| POST | `/api/ra_meta` | 6610 | items, character, action, seq | state-write | 200 |
| POST | `/api/agent` | 6625 | op, idem, stage, limit, id, to, items | state-write | 400/200 |
| POST | `/api/flow` | 6864 | inst, to, from, items, scope, by, committed | state-write | 400/200 |
| POST | `/api/qc` | 6973 | inst, items, suspect | read/compute | 200 |
| POST | `/api/fav` | 6981 | inst, action, group, items | state-write | 400/200 |
| POST | `/api/cancel` | 7018 | — | read/compute | 200 |
| POST | `/api/restore` | 7021 | inst, files, scope | read/compute | 400/200 |
| POST | `/api/edit` | 7033 | rel, edit_type, prompt | file-write+state-write | 400/500/200 |
| POST | `/api/review` | 7081 | inst, action, items, scope, by | state-write+SSH/remote | 200 |
| POST | `/api/commit` | 7164 | inst, items, std, edge, ratio, by | state-write+process+SSH/remote | 200 |
| POST | `/api/assemble` | 7197 | inst, push | file-write+SSH/remote | 200 |
| POST | `/api/library` | 7209 | action, items, file, inst, prefix | file-write+state-write+process+SSH/remote | 200/400 |
| POST | `/api/export` | 7266 | inst, items | read/compute | 400/500/200 |
| POST | `/api/gen` | 7282 | inst, ready, prompt, negative, w, h, steps | SSH/remote | 404/409/400/200/500 |

### 静态提取的边界

1. 路由通过共享辅助函数间接写入文件/远端时，单块扫描可能漏报；标记为 read/compute 不等于无副作用。
2. 字段候选混合 query、body、内部数据字段；正式契约需回到 handler 逐条区分必填、类型、默认值、范围。
3. 状态码需覆盖正常、参数错误、权限失败、并发冲突、上游超时、部分成功和 UNKNOWN。
4. 每条写操作仍需补：权限主体、幂等键、事务/锁范围、审计记录、恢复策略和自动化测试。

因此 P0-02 仍为 DOING；本表是逐条人工审查的定位索引，不是已完成的 API schema。
