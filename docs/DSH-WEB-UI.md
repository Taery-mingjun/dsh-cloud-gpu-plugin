# DSH 页面内 UI 接入

DSH Web UI 前端插件不是 Host 插件的自动副产物。它运行在浏览器中的第二套 Cordis 树，需要独立的 `dsh.client` 元数据、client bundle、正确的共享模块外部化包装和 Slot 注入。

当前先交付 Host 只读适配器，避免提交未经目标 DSH 版本验证的假 UI。下一步按固定 DSH checkout 核对：

- Slot 声明者及其 `dsh.client.inject` 包 ID；
- 设置页插件卡片所需 props、locale、settings scope；
- 前端构建包装器及共享模块加载方式；
- 暗色/浅色主题 token；
- 页面热更新、禁用、卸载和回滚。

目标 UI：在 DSH 设置页显示工作台连接状态、网关地址、能力清单和契约版本；不复制工作台完整作品/项目界面。
