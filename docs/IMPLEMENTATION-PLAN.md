# 实施与验收计划

## 已提交到工作分支

- [x] 保留 DSH Host 插件入口。
- [x] 将插件定位纠正为工作台产品本体，DSH 为宿主。
- [x] 增加浏览器 Client 插件入口与 `dsh.client` package metadata。
- [x] 使用 DSH `settings.section` 增量 Slot，不覆盖 root/sidebar/conversation。
- [x] 将 Host 只读能力扩展为总览、manifest、项目和批次查询。
- [x] 网关 URL 固定 loopback，GET 路径使用 allowlist。
- [x] 统一私包契约草案保留四类包，并保留 GPU 专项卡作为 data 子 Schema。

## 当前仍需验证/补齐

- [ ] TypeScript/tsdown 构建与 client bundle purity 检查（未执行，UNKNOWN）。
- [ ] 对照目标 DSH checkout 冷启动加载、Slot 渲染和卸载（UNKNOWN）。
- [ ] 确认工作台 WebUI 在 DSH iframe 中的登录、主题、媒体访问与下载行为（UNKNOWN）。
- [ ] 将母版/主项目必要的 Python 服务、静态资源、配置和运行时依赖提炼进可安装发行包；清除个人路径、凭据和私有数据后再纳入。
- [ ] 完整四类私包的按类型校验、导入/索引/权限审批与审计。
- [ ] 逐项映射需要的写操作，保留工作台现有 token、权限与人工审批，不做任意透传。
- [ ] 跨 Agent 适配器与包生命周期/回滚。
- [ ] 本地自动化测试和实机验收。

CI 不触发。PR 保持 Draft，不合并。
