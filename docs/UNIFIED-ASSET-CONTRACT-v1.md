# 统一创作资产契约 v1（实施草案）

状态：已建立规范草案；尚未标记为稳定版。产品方向以 `reference/mainline/PRODUCT-POSITIONING-AND-CREATION-CONTRACT.md` 为准。

## 1. 目标

让不同 Agent、模型、工作流引擎、GPU 平台和创作者使用同一套可交换、可验证、可追溯的资产描述。契约约束数据结构和权限，不要求所有参与者使用同一 Agent、模型或执行器。

## 2. 资产类型

统一资产类型（JSON 记录当前使用 `kind` 字段，对应概念上的 `asset_type`）：
- `creative_work`：最终图片、视频、音频、3D 等作品。
- `prompt`：提示词正文、变量槽、版本和适用范围。
- `model_ref`：模型标识、版本、来源、许可、依赖和兼容性。
- `workflow`：节点图、步骤图或编排定义。
- `production_script`：完整复现脚本；作为资产数据保存，不因导入而执行。
- `gpu_profile`：GPU/平台/显存/驱动/运行时/价格与支持能力。
- `matrix_entry`：GPU × 任务 × Q1–Q5 的模型/工作流推荐记录。
- `validation_record`：验证、测试、复现和质量证据。
- `execution_record`：一次真实执行的参数、环境、输入输出与状态。
- `capability`：方法、技能、模板和验收规则。
- `dataset`：可追溯的数据集或经验集。

## 3. 每个资产的公共头

每个资产至少应有：
- `asset_id`：全局稳定 ID；改名、迁移、换存储位置不得改变。
- `asset_type`、`version`、`schema_version`。
- `title`、`created_at`、`updated_at`。
- `owner`：权利人/拥有者标识。
- `visibility`：`private`、`shared`、`public`、`revoked`。
- `license` / `authorization`：使用范围、署名、再分发、期限和撤回状态。
- `provenance`：`authored`、`imported`、`generated`、`measured`、`public_collected` 等来源类型、来源引用和时间。
- `content`：内容引用、媒体类型、字节数和 SHA-256；大文件不必内嵌 JSON。
- `relations`：指向其他 `asset_id + version` 的有类型关系。

缺失信息不得编造。无法确认时使用 `UNKNOWN`，而不是空字符串伪装为已知。

## 4. 一图一提示词一完整复现生产脚本

作品可通过关系图关联；主线图库元数据扩展了 `prompt_ref`、`model_ref`、`workflow_ref`、`production_script_ref`、`execution_record_ref` 和 `relations` 字段，可将一张作品与完整复现链绑定：
- 作品版本；
- 提示词及提示词版本；
- 模型及模型版本；
- 完整工作流/生产脚本及版本；
- 输入素材；
- GPU、计算精度、驱动、运行时、依赖和参数；
- 执行记录；
- 质量验收和复现证据。

关系类型至少支持 `uses_prompt`、`uses_model`、`produced_by_workflow`、`produced_by_script`、`uses_input`、`executed_on`、`verified_by`、`derived_from`。

`reproduction_status` 只允许 `COMPLETE`、`PARTIAL`、`UNKNOWN`。只有所有必需引用可解析、版本明确且复现条件完整时才能标记 COMPLETE。

## 5. 提示词和工作流

提示词支持原文、变量槽、参数约束、适用模型、语言、版本、来源和授权。私有提示词可以只保存本地引用或加密内容；共享时必须由所有者授权。

工作流支持引擎、格式、版本、节点/步骤、依赖、输入输出、参数、环境要求、模型引用、执行记录和质量门槛。ComfyUI JSON 是一种可用载体，不是整个契约本身；其他引擎可通过 Adapter 映射。

生产脚本始终是资产数据。只有用户明确选择某个获授权的 Agent/执行器，并通过其权限闸门后，才可由执行器运行。

## 6. GPU 与模型矩阵

矩阵必须区分两种不同维度：
- 创作质量/目标档位：`Q1`、`Q2`、`Q3`、`Q4`、`Q5`。
- 实际计算精度：如 `FP32`、`FP16`、`BF16`、`FP8`、`INT8`、`INT4`。

两者不得混为一个字段。每个 GPU × 任务类型（图片/视频等）× Q 档位，只保留当前最高效率且通过质量门槛的推荐方案；无证据或不支持的组合留空/UNKNOWN，不得猜测补齐或重复计算。

每条矩阵记录必须标明 `evidence_status`：`MEASURED` 或 `PUBLIC_COLLECTED`，并带测量环境/来源、时间、模型版本、工作流版本、价格单位、质量门槛和证据引用。公开采集不得伪装成实测。

现有 GPU 专项卡、测量 payload 和用户提交 Schema 继续作为 GPU 子契约；本契约只定义跨资产关联，不覆盖或破坏现有字段。

## 7. 版本、完整性与迁移

- `asset_id` 稳定，`version` 递增；`schema_version` 独立于软件版本。
- 每个文件引用必须有 SHA-256；校验失败拒绝导入。
- 不兼容 Schema 不得静默降级；必须给出迁移计划或拒绝。
- 未知扩展字段可保留，避免小版本破坏用户资产。
- 导入/导出必须保留 ID、版本、来源、权属、授权和关系。

## 8. 隐私和共享

默认私有。只有所有者明确授权，才可指定共享或公开贡献。不得把用户本地资产、私有提示词、模型矩阵实测记录自动上传到公共仓库或默认安装包。备份、同步和贡献是不同动作，不能把备份同意当作公开授权。

## 9. 加载器行为

加载器只负责解析、校验、验证完整性/签名、检查兼容性与权限、登记资产和关系索引。它不得自动执行脚本、调用云 GPU、外传资产或更改用户授权。
