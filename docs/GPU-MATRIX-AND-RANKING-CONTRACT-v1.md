# GPU 模型矩阵与排行榜契约 v1（实施草案）

## 1. 两类东西分开

- **模型矩阵**是 Agent 的决策知识：针对 GPU、任务和质量目标选择最佳合格模型/工作流。
- **排行榜**是经审核的比较视图：用于展示可比较的测量结果或用户提交结果。

两者共享证据与资产契约，但不混成一个数据表，也不把未验证提交直接排进榜单。

## 2. 矩阵索引

矩阵主键：`gpu_id × task_type × quality_tier`。
- `task_type` 至少区分 image、video；其他任务可扩展。
- `quality_tier` 固定 Q1、Q2、Q3、Q4、Q5。
- 实际硬件计算精度另设 `compute_precision`，例如 FP32、FP16、BF16、FP8、INT8、INT4。
- 每个组合只保留当前最高效率且质量门槛合格的模型/工作流方案；候选历史可留在证据记录，不重复计入推荐矩阵。
- 不支持/无证据的组合留空或 UNKNOWN，不能用邻近 GPU 或其他精度推断填充。

## 3. 每条记录

至少关联：
- GPU 型号、显存、平台/实例 SKU、驱动、运行时；
- 任务类型、输出尺寸/时长、Q 档位；
- 模型 ID/版本、LoRA/插件依赖；
- 工作流/生产脚本 ID/版本；
- compute_precision；
- 速度、吞吐、峰值显存、失败率、质量验收；
- 价格数值、币种、计费单位、采集时间；
- evidence_status：MEASURED 或 PUBLIC_COLLECTED；
- 测量环境/来源链接、时间、原始证据引用；
- 兼容性、限制和已知缺口。

公开采集数据不能冒充实测。测量口径不同的记录不能直接混排。

## 4. 推荐规则

1. 先过质量门槛，再比较效率。
2. 只在同一任务、同一 Q 档位、可比测量环境与计价口径内比较。
3. 效率不是单一速度：同时保留成本、速度、质量、显存和稳定性。
4. 最终推荐只返回当前最高效率且合格的一条；并附证据等级和适用条件。
5. 证据不足或没有合格方案，返回 UNKNOWN，不猜测。

## 5. 与现有排行榜的关系及现状

主线 `core/leaderboard.py` 当前实现的是通用“质量闸优先、合格产出单位成本”提交队列；`list_rankings()` 返回 `SERVER_NOT_CONFIGURED`，公开排行榜服务尚未配置。它不是已经上线的 GPU × Q1–Q5 模型排名服务。

因此本插件继承现有排行榜提交/质量闸代码，但不得宣称 GPU 排行榜已可用。GPU 矩阵推荐与公共排行榜展示要分别验收；公开榜单还需要审核、可比性分组、反作弊、来源审查和服务端发布能力。

## 6. 结构化 Schema 与现有实现差距

- `src/contract/model-matrix.schema.json` 定义 GPU × task × Q1–Q5 的矩阵 v2 记录。
- `src/contract/gpu-ranking-entry.schema.json` 定义通过审核后才可进入排名的榜单条目。
- 当前继承的 `core/matrix_provider.py` 是主线 v1 Provider，原始唯一键仍以 GPU × compute precision 为主；本插件已增加 task/Q 查询过滤，但完整 v2 数据迁移、组合唯一性检查和推荐选择器尚未完成。不得把 Schema 已有说成 Provider 已全面支持。
- 当前 `core/leaderboard.py` 仍未实现服务端公开排名；新榜单 Schema 是契约准备，不是上线证据。

## 7. 用户贡献

GPU 测量贡献默认进入本地私有 inbox，未经明确反馈同意不得上传；提交记录初始为 UNVERIFIED、ranking_eligible=false。审核和授权通过后才可进入共享数据集。
