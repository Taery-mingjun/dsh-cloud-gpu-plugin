# 产品缺口与验收总账（收敛版）

> 本文件已降级为 2026-12-24 专题契约与只读历史快照，不再维护状态、不再作为当前开发指令。
> 产品范围真源：`docs/PROJECT-CONSOLIDATION-20261224.md` §1；当前唯一缺口与验收状态入口：`MASTER-GAP-LEDGER.md`。
> 以下状态行与 CI 证据仅作历史留存，不得据此推断当前主线状态。

## 状态规则
- PASS：代码接线、测试、状态回读均有证据，且属于当前产品范围。
- PARTIAL：有部分实现，但契约、边界、浏览器或权限验收不完整。
- FAIL：当前实现缺失或存在已确认问题。
- UNKNOWN：需要真实设备、外部 Agent、安装包或用户环境验证。
- EXCLUDED：不属于当前产品范围，不作为发布阻断项；保留为历史/可选扩展。

## 只读历史看板（2026-12-24 归档，状态已废止）

| ID | 领域 | 状态 | 已有证据 | 关闭条件 |
|---|---|---|---|---|
| C-001 | 产品范围和入口文档统一 | PASS | PR #38 已合并到产品实施线；准确 head `0674c898` 的 CI run `51487055592` 为 success；合并提交 `f8bb1979` | 后续范围变更持续遵守产品契约 |
| C-002 | Git 基线统一 | PARTIAL | 实施线与 main diverged（本次核验 ahead 268 / behind 2）；main 两个独有提交逐项检查，人工审核测试已有更强版本，session cookie 测试已单独补到审计分支 | PR #38 CI PASS；不盲目合并 main；建立可追溯的单一实施基线 |
| C-003 | 分支/PR 收敛 | PARTIAL | 35 条既有分支逐条 compare：17 条无独有提交，17 条含独有提交，另有 main；PR #34 已关闭为已吸收/扩展，#35/#37/#38 仍开 | 17 条独有提交分支完成语义审查；旧分支和 PR 逐项归档，不批量删除 |
| C-004 | 母版功能映射 | PARTIAL | 母版基线 53e2b0b...；已建立 68 API 路由、82 方法分支、238 DOM ID、26 主要区域等盘点资料 | 每项母版功能映射到当前模块、接口、UI、权限、测试和缺口；确认无功能丢失 |
| C-005 | 后端命令/API 契约 | PARTIAL | 统一 dispatch、API protocol 和命令清单已存在；静态盘点找到 85 个 CMDS 入口 | 逐条补齐 schema、权限、状态、副作用、幂等、恢复、测试和前端调用映射 |
| C-006 | 项目与作品中心 | PARTIAL | 项目创建/列表、项目作品浏览和部分媒体状态已有实现 | 项目、作品、素材、版本、归档数据模型一致；空态/错误/分页/大数据量验证通过 |
| C-007 | 作品集树 | PARTIAL | 本实施分支新增 web/portfolio-tree.js：项目→批次→作品展开浏览，作品点击复用现有灯箱；读取现有 projects/batches API | 补搜索/筛选、节点定位持久化、字段兼容、移动/排序能力与浏览器实机验收 |
| C-008 | 桌面/手机作品网格 | PARTIAL | 当前项目/作品网格已存在；本实施分支新增列数与密度本机自定义设置 | 真实设备布局、数据量/分页/滚动验收；列数设置不等于完整 DIY 拖放布局 |
| C-009 | 图库媒体预览 | PARTIAL | 当前实施分支新增安全媒体读取 API：UI session、asset ID、MIME allowlist、nosniff、no-store、单段 Range/HEAD；素材库 UI 已接图片/视频预览 | 完成浏览器图片/视频真实播放、越权/损坏文件/Range 边界和大文件实机测试；与母版目录范围对齐 |
| C-010 | 灯箱审核与人工介入 | PARTIAL | PR #36 已合并：复制提示词、审核、删除等母版功能保留；新增再生成数量和自然语言微调入口；执行端缺失时 UNKNOWN | 全部按键在真实浏览器可用；媒体身份/实例映射和 Agent 执行端有可验证回执；权限和恢复路径通过测试 |
| C-011 | DIY 布局 | PARTIAL | 本实施分支新增 web/workspace-layouts.js：项目列数、作品密度可调，本机 localStorage 保存并可恢复默认 | 补组件显隐、排序、尺寸拖放、布局迁移和完整无障碍/实机验收 |
| C-012 | 动态插件视图 | PARTIAL | 本实施分支新增 addon.json 声明式 views schema、后端字段白名单、设置页动态表单与 addon.call 执行；禁止插件注入 HTML/JS | 补启停/权限范围/版本兼容/隔离执行/卸载零残留测试；本机 Python 插件仍须视为可信代码 |
| C-013 | Agent 方法论与上下文 | PARTIAL | data/methodology.json 有 12 张通用方法卡；methodology.list/get 已接入 handlers/manifest/MCP；私人经验库默认应为空 | 用户偏好、项目上下文、工作流规程、版本和结果记录有统一 schema；通用方法与私人经验隔离 |
| C-014 | Agent 任务结果回写 | PARTIAL | MCP/manifest 和部分生产记录能力存在 | Agent 任务、工具回执、产物引用、版本、检查证据、失败/重试关系形成可回读闭环 |
| C-015 | 人工决策权限 | PARTIAL | core/permissions.py、core/review_auth.py 已存在；实施线人工决策测试覆盖 Agent 绕过路径；本审计分支补回 test_review_auth.py | PR #38 CI PASS；真实浏览器会话、过期、重放、目标对象绑定和审计回读完整 |
| C-016 | 私人数据隔离 | PARTIAL | `data/experience.json` 已清空；默认 GPU matrix 不作为公开能力包；新建的 starter pack 使用通用模板。仍需审查 `data/recipes.json`、`data/workflows.json`、`data/director_skills.json` 是否会进入默认安装包/公开发布物 | 完成全仓、构建包、安装包、日志和历史文件扫描；明确默认数据白名单；确认升级不覆盖本机数据 |
| C-017 | API 协议统一 | PARTIAL | core/protocol.py 统一部分 HTTP JSON envelope；旧字段兼容仍存在 | 路由级 schema、错误码、request_id、MCP JSON-RPC 和兼容字段退场策略全部测试 |
| C-018 | 运行路径和用户数据持久性 | PARTIAL | core/paths.py 已吸收；store/wizard/addons/experience/flywheel 部分统一；CI 历史通过 | 全仓路径扫描；Windows 安装目录只读、升级备份恢复、卸载保留策略实测 |
| C-019 | 品牌资产统一 | UNKNOWN | 正式 PNG/Forge PNG/ICO 存在；UI 使用资产别名的来源尚需核对 | 导航、favicon、窗口、安装图标均来源于已确认正式资产；不重画、不替换 |
| C-020 | Windows 安装与升级 | UNKNOWN | 自动化打包自检不等于真实 Windows 安装；Draft PR #40 另有签名数据热更新实现，但未合并且不是主程序二进制自更新 | 干净 Windows 安装、启动、签名数据更新、失败回滚、数据保留、卸载和恢复真实验收 |
| C-021 | 浏览器和移动设备 E2E | UNKNOWN | 有 UI 契约测试和 CI；没有本轮真实设备完整验收 | 桌面浏览器、手机触控、灯箱、作品网格、图库和错误状态真实验收 |
| C-022 | 首发公开创作能力包 | PARTIAL | 除 packages/starter-creative-v1 外，本实施分支新增 web/examples/capability-package-starter.json 已签名空白示例；发布者公钥以 key_id ed25519-1fc20c502b996c32 进入 data/trusted_capability_publishers.json；示例不含私人提示词/工作流正文/凭据/GPU 实测 | CI 验签/隐私测试、许可与权利复核、安装包携带信任锚、新用户实际导入验收 |
| C-023 | 能力包导入与生产链路 | PARTIAL | core/creative_capability_packages.py 已提供可信签名验证、隐私/schema 检查、版本化本地注册表；本实施分支新增设置页 JSON 导入入口、已签名示例导入、list/get/import 统一 handlers/MCP 接线及回读测试 | CI 与浏览器实测；补卸载/版本升级/回滚、Agent 在真实生产任务中读取能力包并回写任务/产物证据 |

## 只读历史：旧版产品边界状态表（已废止，2026-12-24 归档）

| 项目 | 历史状态 | 处置 |
|---|---|---|
| 历史平台全流程条目 | 只读历史行（已废止） | 与当前产品定位冲突，已废止；当前边界见 `docs/PROJECT-CONSOLIDATION-20261224.md` §1，内部 Agent 能力保留见 `MASTER-GAP-LEDGER.md` INTERNAL 清单，不作为小白产品路线 |
| 未经用户授权的第三方平台会话接管/代登录 | EXCLUDED | 用户在官方平台自行登录；工作台不得窃取会话或代替用户完成注册/充值/资料填写 |
| 任意 Agent 代替用户执行平台账户流程 | EXCLUDED | 用户自行完成平台账户事项 |
| 节点图/复杂工作流编辑器作为小白默认主界面 | EXCLUDED / OPTIONAL ADVANCED | 小白默认界面不暴露节点图；可选高级导演画布作为辅助工具。历史快照：本实施分支已有基础节点/连线 UI |

## 只读历史：2026-12-24 执行顺序（已废止）
1. PR #38 已合并，收敛基线建立；继续审查历史独有分支，但不阻塞首发主路径。
2. 完成首发公开创作能力包：通用流程、空白参数变量、质量验收、返工规程及隐私/许可/签名验收。
3. 将能力包接入真实业务链：导入、签名校验、版本管理、读取、Agent 调用、任务结果与产物回写。
4. 对上述首发路径涉及的母版功能/API/命令/权限/测试做定向五向映射；其余接口继续记账，不阻塞首发。
5. 完成 Windows 干净环境安装、启动、升级、数据保留、卸载和恢复验证。
6. 完善作品集树、作品网格、图库预览、灯箱、DIY 布局和可选高级导演画布；上述 UI 项均需真实浏览器验收。
7. 完成其余母版接口迁移和浏览器/移动设备全面验收。

## 禁止将以下情况标记为 PASS
- 只有按钮或文档，没有真实业务接线。
- 只有 mock/模拟数据，没有真实持久化和回读。
- PR 分支代码尚未合入实施线。
- CI 通过但真实浏览器、Windows 或外部工具未验收。
- Agent 自述“完成”但没有工具回执和产物证据。


## 2026-12-24 CI evidence for this implementation line

- CI run 51557379159: SUCCESS on Python 3.10 and 3.12.
- Ruff static checks: PASS.
- JavaScript syntax checks: all six UI scripts PASS.
- UI contract tests: PASS.
- Unit tests: 557/557 PASS.
- verify_all: 14 green, 0 red, 0 skip.
- pack_release selftest: 12/12 PASS.
- Run: https://github.com/Taery-mingjun/cloud-gpu-workbench/actions/runs/51557379159

This is automated CI evidence only. It does not replace browser/mobile E2E, clean Windows install/update, real AMD GPU lifecycle tests, or the complete 68-API/49-frontend mother-version behavior audit. The PARTIAL and UNKNOWN statuses above remain unchanged until those checks pass.
