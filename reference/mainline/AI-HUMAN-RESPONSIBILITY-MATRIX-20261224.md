# AI / 人工 / 协作职责矩阵（P0-07 第一轮）

## 已明确的产品边界

| 业务 | 正确责任方 | 工作台应做什么 | 禁止事项 |
|---|---|---|---|
| 平台注册/登录/滑块/短信 | 用户 | 展示官方登录链接；等待并检查可验证状态 | 代注册、代填个人资料、代过验证码 |
| 个人资料完善 | 用户 | 只读取可验证的完整状态并提示缺项 | 自动填写/提交个人资料 |
| 积分活动/领取/兑换 | 用户 | 查询余额/活动列表，提示用户去官网操作，之后重新检查 | 自动参加活动、代领取、代兑换 |
| GPU 查询/资源筛选 | AI | 查询、比较、给出可验证资源状态 | 用旧数据冒充实时状态 |
| 开卡/排队/部署/启停 | AI | 在用户已授权且满足平台条件时执行，轮询、超时、恢复 | 伪造平台回执或未授权操作 |
| 生图/视频/镜头生产 | AI | 执行、记录参数/产物/状态，未知状态先对账 | 超时后盲目重复非幂等生成 |
| 技术预审 | AI | 机器规则检查，输出 PASS/FAIL/UNKNOWN 和证据 | 把缺证据当 PASS |
| 主观质量审核/最终合格判定 | 用户 | 提供预审结果、作品预览和一键判定 | AI 自行替用户决定作品是否合格 |
| 返工执行 | AI | 按用户给出的返工方向执行并保留历史 | 自行改变创作意图 |
| 作品删除/恢复/资产晋级 | 用户决策，系统执行 | 二次确认、软删除/恢复、审计 | 无确认永久删除或擅自晋级 |
| 经验候选 | AI 提交，维护者审批 | 收集证据、去重、隔离、提交候选 | 自述证据自动升级或直接写入可信库 |
| 飞轮统计 | AI/系统 | 从真实消费与审计账计算 | 手填数字、分母为零假装 0%/100% |

## 当前代码映射

| 功能组 | 当前入口/实现 | 职责判定 | 证据状态 |
|---|---|---|---|
| 平台入口 | `web/app.js:renderPlatformsHome` | 用户登录/平台选择；系统只展示官方链接和状态 | PASS（代码）；浏览器 E2E UNKNOWN |
| 注册 | `core/studio.py:op_register` | 人工闸；无 readback 返回 `need_human` | PASS（代码） |
| 积分 | `core/studio.py:op_collect_points` | 只读查询余额/活动，不执行领取；Agent manifest 已修正为 `need_human=True` | PASS（代码边界）；CI 待验 |
| 开卡/部署/停止 | `op_open_card/op_deploy/op_stop_card` | AI 自动执行；无凭据/无回执时 UNKNOWN | 代码存在；真实 AMD/SSH E2E UNKNOWN |
| 生产生成 | `core/production.py` / `core/studio.py` | AI 执行，状态和幂等由服务端管理 | 单元测试存在；真实 GPU E2E UNKNOWN |
| 技术预审 | `op_review_precheck` | AI 机器预审 | 代码存在；四项检测的真实数据验收待补 |
| 人工审核 | `op_review_gate`、`h_project_media_action`、`production.review_shot` | 必须由用户决定 | **部分 FAIL**：入口接受 decision/action，但没有可信 caller/人类确认凭据 |
| 返工 | `production.retry_shot`、批次 `rework` | AI 执行，人工给方向 | 部分；批次返工历史字段不完整 |
| 经验摄取 | `experience_ingest.submit/approve` | AI 提交候选，维护者显式审批 | 部分；approve 尚未成为受控 dispatch/API 能力 |
| 飞轮 | `flywheel.consume/rates` | 系统记录和计算 | 代码存在；CI selftest 接线 UNKNOWN |

## 已修正的职责漂移

`core/manifest.py` 原先把 `collect_points` 描述成“领取积分”，且 `need_human=False`。实际 `core/studio.py:op_collect_points` 只调用积分/活动读取接口，没有代领取行为。

本轮已修正为：
- “查询积分状态与活动提示（用户自行领取）”；
- `need_human=True`；
- 要求用户自行完成官网资料/活动/领取，再重新查询；
- 新增 `tests/test_manifest_human_boundary.py`。

代码提交：`8ba507ae27341615d5b17647bee8186a189dd8e3`；测试提交：`de34716bc065b3079c5e17cb3287b657ae3daea2`。最新 CI run #1101：Python 3.10/3.12 的 Ruff、JS 语法、UI 行为、unittest、verify_all 和 pack_release --selftest 全部 PASS。

## 必须整改的审核权限缺口

当前“人工闸”主要依赖 manifest 的 `need_human` 提示，而不是服务端权限约束：

1. MCP 的 `TOOL_TO_CMD` 暴露 `review_gate`、`engine.flow`、`production.shot.review`、`production.shot.promote`。
2. `core/studio.py:op_review_gate` 只在缺少 decision 时返回 `need_human`；调用方直接提供 `approved/rejected` 即会写入状态。
3. `engine.flow` 支持直接流转到 approved/rejected；`production.review_shot` 接受 decision 并写入 history；这些操作未看到 actor/human_confirmation/review_receipt 校验。
4. `h_project_media_action` 由 HTTP token 保护，但当前 token 机制没有区分 WebUI 人工点击与 Agent 调用。

这意味着遵守 manifest 的 Agent 会等待用户，但恶意/失控 Agent 仍可能绕过人工确认。**不能将 need_human 元数据当成权限控制。**

整改方向：
- 在统一命令契约增加 `permission`（read / ai_write / human_decision / destructive）字段；
- 由服务端识别调用通道和主体，MCP/Agent 默认不得执行 `human_decision`；
- WebUI 用户确认生成一次性、短时、绑定目标对象/动作/版本的 review receipt；服务端验证后才能执行；
- 删除、恢复、资产晋级与批量审核采用同一确认协议；
- 增加 MCP 绕过测试：Agent 直接调用 review/approve/promote 必须被拒绝；WebUI 确认后仅对应目标操作成功。

## 当前判定

- P0-07：DOING。平台注册/积分责任边界已修正；AI/人工大类映射已完成第一轮。
- 人工审核/删除/晋级缺少服务端可信授权，是必须修复的 P0/P1 安全边界，不得只靠提示词或 manifest 自律。
- 外部平台、真实 GPU、视频生成和 VLM 质量判断仍按 PASS/FAIL/UNKNOWN 证据分别验收。


## 服务端人工决策闸实施进度（2026-12-24）

已在实施分支加入第一层服务端强制：
- `core/permissions.py` 定义人工决策命令：`production.shot.review/promote`、`gallery.favorite/tag/trash/restore/materialize`；`review_gate` 仅允许 Agent 查询待审核项，不允许提交 approved/rejected 决定。
- `core.handlers.dispatch()` 默认 caller 为 `agent`，敏感命令拒绝；MCP/CLI 默认调用因此无法绕过。
- HTTP `POST /api/op` 对人工决定要求有效 WebUI 会话；只有通过会话校验后才以 `caller="webui"` 调用 dispatch。
- `POST /api/project-media/action` 同样要求 WebUI 会话。
- `app.py` 为 HTML 入口签发 HttpOnly、SameSite=Strict、7 天有效的会话 Cookie；服务重启会使内存会话失效。
- 新增 `tests/test_review_auth.py`、`tests/test_human_decision_gate.py`，并更新 HTTP 集成测试模拟浏览器 Cookie。

CI run #1143：Python 3.10/3.12 全部 PASS。

### 尚未达到完整安全闭环

1. 当前 Cookie 证明请求来自有效 WebUI 会话，不是密码学意义上的“真人证明”；拥有本机任意 HTTP 访问能力的进程仍可能访问 HTML 入口取得会话。
2. 尚未签发一次性、短时、绑定目标对象/动作/版本的 review receipt。
3. 删除/收藏/标记/晋级等 UI 尚需逐项确认真实按钮是否显示二次确认，且浏览器 E2E 未完成。
4. 人工决定审计需要补齐 actor/session/action/target/version/before/after/reason。
5. 对维护者经验审批和插件声明的 destructive/human_decision 权限还需统一接入。

因此 G-SEC-001 从 FAIL 更新为 PARTIAL；不得宣称人工审核权限闭环已完成。
