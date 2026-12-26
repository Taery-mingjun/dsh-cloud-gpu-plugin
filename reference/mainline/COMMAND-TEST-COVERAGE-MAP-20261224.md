# 主线 85 命令实现与测试映射（P0-04 第一轮）

## 命令分组

| 命令组 | 数量 | 分派入口 | 当前测试证据 | 判定 |
|---|---:|---|---|---|
| 显式基础命令 | 22 | `core/handlers.py:dispatch` | `tests/test_api.py`、`tests/test_studio.py`、`tests/test_wizard.py` | 部分；尚未逐命令关联 |
| `engine.*` | 7 | `core.bridge.call()` | 未找到专用 `tests/test_bridge.py`；需确认其他测试覆盖 | UNKNOWN |
| `repro.*` | 10 | `core.reproduction.dispatch()` | `tests/test_reproduction.py` 13 个 test functions | 有模块套件；逐命令映射待做 |
| `gallery.*` | 12 | `core.gallery.dispatch()` | `tests/test_gallery.py` 10 个 test functions | 有模块套件；逐命令映射待做 |
| `production.*` | 18 | `core.production.dispatch()` | `tests/test_production.py` 19 个 test functions | 有模块套件；逐命令映射待做 |
| Studio OPS | 16 | `core.studio.py:OPS` / `ST.dispatch()` | `tests/test_studio.py` 39 个 test functions | 有模块套件；逐命令映射待做 |

合计 85。显式分支之外的命令由前缀 dispatcher 或 OPS 注册表承接，不能把“没有 if cmd ==”判成缺实现。

## 其他关键测试套件

| 文件 | test function 数 | 覆盖领域 |
|---|---:|---|
| `tests/test_api.py` | 51 | HTTP 路由、项目/批次/媒体等 API |
| `tests/test_studio.py` | 39 | 平台、开卡、预检、审核、画布、矩阵等 |
| `tests/test_production.py` | 19 | 生产状态/镜头/产物流程 |
| `tests/test_reproduction.py` | 13 | 复现流程 |
| `tests/test_gallery.py` | 10 | 图库操作 |
| `tests/test_experience_ingest.py` | 8 | 候选提交、去重、审批、并发 |
| `tests/test_atomic.py` | 7 | 原子写入与跨进程锁 |
| `tests/test_addons.py` | 3 | 插件清单/加载边界 |
| `tests/test_secrets.py` | 2 | token 环境/落盘 |
| `tests/test_manifest_human_boundary.py` | 2 | 注册/积分人工职责 |
| `tests/test_ui_entry_contract.py` | 2 | 首次启动平台入口 |
| `tests/test_paths.py` | 新增 | 源码/冻结/平台路径 |
| `tests/test_runtime_data_paths.py` | 2 | experience/flywheel 默认数据路径 |

此外，`verify_all.py` 调用机制验证，`verify_mechanisms.py` 包含 flywheel selftest（9/9）；CI run #1114 的 `verify_all` 与 `pack_release --selftest` 均通过。

## 未完成的覆盖证明

1. 测试函数数量不等于命令覆盖率；一个测试可能覆盖多个命令，也可能完全没有覆盖某个命令。
2. 目前没有一张 `85 命令 → 实现函数 → 权限 → 输入 schema → 输出 schema → 副作用 → 幂等 → 测试` 的逐项矩阵。
3. engine bridge、MCP server 工具注册、插件调用、provider adapter 的专用负向/权限/异常测试证据不足。
4. gallery 12 命令与 10 个测试函数之间的映射尚未逐项证明；视频媒体 Range 仍缺。
5. experience.approve 是函数级维护者操作，但不在 CMDS 中；需要决定安全审批 API/权限模型。
6. 人工审核动作可由 MCP 命令触发的问题见 `AI-HUMAN-RESPONSIBILITY-MATRIX-20261224.md`，测试必须覆盖 Agent 越权拒绝。

## 关闭标准

每个命令建立唯一行，至少包含：
- 命令名、所属模块、实际 dispatch 函数；
- 参数 schema（必填/可选/类型/默认/边界）；
- 返回 schema 和错误码；
- 权限级别（read / ai_write / human_decision / destructive / maintainer）；
- 状态读写、文件/网络/SSH 副作用；
- 幂等键、并发锁、超时/重试/恢复；
- 正常、参数错误、无授权、重复、并发、上游失败测试引用。

P0-04 在上述矩阵完成前保持 DOING；不能以“85 个命令都有分派入口”作为功能完成。
