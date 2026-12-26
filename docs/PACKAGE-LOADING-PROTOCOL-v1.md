# 统一包加载协议 v1（实施草案）

## 1. 包类型和加载行为

| package_type | 内容 | 加载结果 | 禁止行为 |
|---|---|---|---|
| plugin | Agent/Workbench 扩展代码、入口、依赖、UI/工具适配器 | 校验后隔离登记；权限批准后交给明确运行时 | 不得在主进程自动执行 |
| capability | 技能、方法论、模板、验收规则 | 注册为可发现能力/知识，不自动触发生产 | 不得把文档声明当作执行证据 |
| creative_asset | 作品、提示词、模型引用、工作流、完整复现脚本、执行记录、证据 | 作为用户资产导入、索引和建立关系 | 脚本不得自动执行，不得自动外传 |
| data | 模型矩阵、GPU 能力、公开信息、实测数据、知识集 | Schema 校验后进入对应数据 Provider | 不得把未验证数据混成已验证推荐 |

## 2. 统一外层 manifest

当前外层契约字段：`contract_version`、稳定 `package_id`、`package_type`、`version`、`compatibility`、`publisher`、`permissions`、`integrity`、`signature`、`payload`。

签名和哈希分别解决发布者身份/字节完整性，不代表代码安全、内容真实或授权合法。

## 3. 加载生命周期

`DISCOVER → PARSE → SCHEMA_VALIDATE → HASH_VERIFY → SIGNATURE_VERIFY → COMPATIBILITY_CHECK → TRUST_AND_PERMISSION_REVIEW → TYPE_DISPATCH → REGISTER_OR_INDEX → RECEIPT_AND_AUDIT`

任何一步失败都拒绝激活并保留可诊断原因。版本升级必须保持 package_id 不变；不兼容版本不得静默安装。

## 4. 按类型分派

- plugin：登记到插件目录，默认 `QUARANTINED_MANUAL_REVIEW`。只有用户明确批准、权限最小化、运行时隔离方案满足要求后才可启动。当前实现没有 OS 沙箱，不得宣称已沙箱化。
- capability：登记技能 ID、输入输出、约束、工作流模板和验收标准。执行由用户 Agent 决定，并受 Agent 权限控制。
- creative_asset：导入文件、元数据、版本、授权和关系图。图片/视频可预览；提示词和脚本按所有者权限读取；工作流/脚本仅作为数据。
- data：按具体 Schema 分派给 GPU Matrix、排行榜候选、公开数据或知识 Provider。数据源必须保留 MEASURED/PUBLIC_COLLECTED/UNKNOWN 等证据状态。

## 5. GPU 专项包兼容

母版已有 GPU Specialty Card 设备绑定加密、Ed25519 签名和许可证机制，继续使用专用 Schema 和专用导入逻辑。不得用通用包加载器绕过设备绑定、解密或许可证验证。

## 6. 统一回执

每次导入返回：package_id、version、package_type、publisher、schema_validation、integrity_verified、signature_verified、compatibility_status、permission_status、activation_status、asset_count、rejected_items 和 audit_id。没有执行的检查写 UNKNOWN。

## 7. 用户控制

默认无权限、默认私有、默认不执行。共享、外发、公开、执行、删除和覆盖分别授权。备份许可不等于公开贡献许可。包扩展名暂不固定；当前传输 Envelope 为 `{ manifest, files }`。

## 8. 当前代码实现边界

当前通用 `package-loader.ts` 已实现外层 Schema 校验、文件清单精确匹配、SHA-256、Ed25519 签名验证、路径/符号链接防护、原子暂存导入和本地列表复验。plugin 类型返回 `QUARANTINED_MANUAL_REVIEW`；其他类型当前返回 `IMPORTED_AS_DATA`。

因此，当前代码尚未完成所有类型的后续分派：
- capability → Agent 能力注册/发现；
- creative_asset → 资产目录、关系图和预览索引；
- data/model-matrix → v2 Provider 激活、推荐查询和版本切换；
- data/ranking → 审核、分组、排名发布。

母版已有的 GPU 专项卡与创作能力包导入器继续独立工作。通用加载器不绕过其设备绑定、许可证、加密和人工审核逻辑。上述未完成的分派/激活必须标记 UNKNOWN，不得因导入成功就称为已可用。


## 9. 旧版 Workbench 私包兼容桥

旧版混合 Add-on（manifest.json、pipeline.json、prompts/、skills/、recipes/）通过 src/legacy-addon-bridge.ts 转换为统一 capability envelope。转换器逐文件核对旧 manifest.files 的 SHA-256，要求文件集合精确匹配，原始文件按字节保留；skills/prompts/recipes 以 legacy_bundle.entries 引用；pipeline 阶段保留原 ID、need_human、op、state_machine，并附运行时阶段 ID 映射。转换结果使用发布者 Ed25519 私钥签名，再由通用加载器验证。转换与导入均不执行任何文件或 op。详细字段见 docs/LEGACY-PRIVATE-ADDON-BRIDGE-v1.md。
