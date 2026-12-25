# 实施与验收计划

## 已提交到工作分支

- [x] 保留 DSH Host 插件入口。
- [x] 将插件定位为工作台产品本体，DSH 为可选宿主。
- [x] 增加 DSH Browser Client，使用 additive `settings.section` Slot。
- [x] 从主项目提炼 Python 服务、完整 `core/` 模块、WebUI、必要依赖和品牌资源。
- [x] 保留现有 Agent Manifest、权限、项目/作品/灯箱、备份、能力包、矩阵、数据更新、向导和复利实现。
- [x] 只保留 PRODUCT_DEFAULT 方法论与 public-default 模板；排除个人经验、私有提示词/工作流、信任密钥、账号数据和邀请 referral。
- [x] DSH Host 自动检查并启动本地工作台服务；服务默认仅绑定 loopback。
- [x] 固定只读 Agent 工具和网关 GET allowlist。
- [x] 四类统一私包契约、Schema、Ed25519 校验、文件完整性检查、原子导入、插件隔离待审状态与本地列表接口。

## 尚未验收

- [ ] TypeScript/tsdown 构建与 DSH bundle purity 检查（UNKNOWN）。
- [ ] Python 运行依赖安装和后端测试（UNKNOWN；依赖清单已随包提供）。
- [ ] DSH 冷启动、自动启动 Python、iframe 加载和登录会话（UNKNOWN）。
- [ ] 作品灯箱、审核、下载、备份等完整 UI 交互验收（UNKNOWN）。
- [ ] 私包加载器单元测试、目录权限/符号链接边界复查（UNKNOWN）。
- [ ] 跨 Agent 适配器和权限映射验证（UNKNOWN）。
- [ ] Windows/Linux/macOS/Android 环境安装与卸载验证（UNKNOWN）。

CI 不触发。PR 保持 Draft，不合并、不公开。
