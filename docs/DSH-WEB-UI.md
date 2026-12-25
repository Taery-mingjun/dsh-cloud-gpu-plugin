# DSH 页面内工作台

状态：DSH Client 页面入口和本地 Python/WebUI 产品运行时已提交到工作分支；TypeScript 构建与 DSH 实机加载仍为 UNKNOWN。

## 产品定位

此插件就是云 GPU 工作台产品。DSH 是可选宿主；工作台可独立运行，也可通过现有 harness-agnostic API 接入其他 Agent。

## 产品组成

- Host：`src/index.ts` 注册只读总览、manifest、项目和批次工具。
- Browser Client：`src/client/index.ts` 向 `settings.section` 增量注入“云 GPU 工作台”完整页面。
- Runtime manager：`src/runtime-manager.ts` 检查本地服务；不可用时启动包内 Python 服务。
- Embedded runtime：`workbench/app.py`、`workbench/core/`、`workbench/web/` 与精简后的 `workbench/data/`，来自主项目现有实现。
- Gateway：仅 loopback、固定 GET allowlist；不开放任意 URL、写 token 或 `/api/op` 透传。

## 母版提炼与脱敏

源锚点：`cloud-gpu-workbench` main commit `edd7d550fdf59104b91f31326f3059ca93016747`。

已提炼：现有 API、Agent manifest、权限、项目/作品/灯箱、备份、能力包、GPU 矩阵、数据更新、向导、复利和 WebUI 模块。

已排除：用户经验记录、私有导演技能正文、私有 workflows/recipes、信任密钥库、账号凭据、运行数据、用户专属邀请 referral。产品通用方法论和 public-default 模板保留。母版的个人邀请 URL 已清除。

## 安全与运行

- 默认监听 `127.0.0.1:8199`。
- DSH 启动只启动本地工作台服务，不启动 GPU 生产任务。
- 需要 Python 3.10+；第三方后端依赖按 `workbench/pyproject.toml` 安装。
- DSH 页面通过 iframe 复用工作台原 UI，不重写项目/作品/灯箱逻辑。
- 不覆盖 DSH 的 root/sidebar/conversation 父槽位。

## 验证状态

GitHub 源码回读：PASS。
源文件静态敏感项筛查：已对核心代码和运行入口筛查并移除个人 referral；完整文件集最终复查待做。
TypeScript/tsdown 构建：UNKNOWN。
Python 后端测试：UNKNOWN。
DSH 冷启动、服务自动启动、页面显示及核心交互：UNKNOWN。
