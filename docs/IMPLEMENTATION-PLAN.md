# 实施与验收计划

## M0：Host 只读接入
- 固定 DSH tag/commit 与依赖版本。
- 编译插件并在临时 profile 加载。
- 从 DSH tool registry 调用 manifest/capability 工具。
- 验证工作台关闭、端口不可达、响应非 JSON、超时等失败路径。

## M1：DSH 页面内连接面板
- 实现独立 `dsh.client` 前端插件。
- 显示连接状态、网关版本、能力列表。
- 不持有写 token，不提供写操作。

## M2：统一私包加载器
- Schema、哈希、签名、依赖和兼容检查。
- plugin/capability/creative_asset/data 四类分派。
- 执行型插件默认不自动加载，权限批准后才启用。

## M3：写操作与复利事件链
- 逐项映射工作台现有 op，不做任意透传。
- 遵守风险、权限和人工闸。
- 回执、证据、资产关系、版本和授权状态可追溯。
- 验证创作→审核→沉淀→复用→改进闭环。

当前运行验收均为 UNKNOWN，不能将源码提交视为 DSH 实机验收。
