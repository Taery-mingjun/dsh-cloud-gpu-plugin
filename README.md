# DSH Cloud GPU Workbench

**云 GPU 工作台插件本身就是产品；DSH 是可选 Agent 宿主。** 它将主线 Python 服务与 WebUI 作为插件运行时，并通过统一 API/manifest 接入其他 Agent。

## 前置条件与构建边界

本仓库是 **Public 插件仓库**；共享业务源码的唯一权威仍是私有主库 `Taery-mingjun/cloud-gpu-workbench:main`。公开插件仓库不意味着主库开放。

- 直接克隆本仓库即可阅读插件适配层、契约和已提交的 `workbench/` 快照。
- 公共仓库不再从私有主库自动拉取或同步源码；`scripts/sync-workbench-core.mjs` 会明确拒绝同步。只有获授权的开发环境可以准备经过审查的快照，再将快照与 SHA-256 清单提交到本仓库。
- `npm run verify:offline` 校验已提交的 Workbench 快照与清单；快照不匹配、文件缺失或出现符号链接时失败。
- `npm run build:offline` / `npm run build:plugin` 只构建当前检出的 TypeScript 插件源码，不覆盖 `workbench/`。
- `npm run test:python` 与 `npm run test:all` 在已提交快照上运行 Python/Node 测试；它们不需要访问私有主库，但需要安装对应开发测试依赖。
- `npm run pack:offline` 先校验快照并构建，再用 `npm pack --ignore-scripts` 生成离线包；默认 `prepack` 只做快照校验，不执行私有源同步。

## 最小运行步骤（两种安装方式）

离线安装包与逐文件校验见 [INSTALL-OFFLINE.md](INSTALL-OFFLINE.md)，本地离线打包命令 `npm run pack:offline`（零网络、不执行 `prepack`、不触发 GitHub Actions）。

**方式一 · 独立使用（不依赖 DSH）**：只要 Python 3.10+；解压离线包 → `python -m pip install -r workbench/requirements.txt` → `cd workbench && python run.py` → 浏览器打开 `http://127.0.0.1:8199`。

**方式二 · 接入 DSH Web 宿主**：解压离线包 → 把 `package/` 放到 DSH Web 插件目录并应用 `cordis.patch.yml` → `python -m pip install -r workbench/requirements.txt` → 启动 DSH Web 并在设置中打开“云 GPU 工作台”。Host 默认检查并启动 loopback Workbench 服务；端口被其他服务占用时，后端会在 8199–8299 的 loopback 端口范围内自动协商可用端口，并同步 Agent 与浏览器界面；不会绑定到公网地址。

开发依赖：`python -m pip install -r workbench/requirements-dev.txt`。

## 主要能力

- 作品/项目、图库、灯箱审核、批次与本地备份。
- GPU 矩阵查询、公开默认工作流模板、方法论、复利与经验接口。
- plugin / capability / creative_asset / data 四类统一包契约及旧版私包兼容桥。
- Agent 只读发现与工作流对齐；不推倒用户既有工作流。

契约索引：`docs/PACKAGE-LOADING-PROTOCOL-v1.md`、`docs/LEGACY-PRIVATE-ADDON-BRIDGE-v1.md`、`docs/UNIFIED-ASSET-CONTRACT-v1.md`、`docs/AGENT-CONFORMANCE-PROTOCOL-v1.md`、`docs/WORKSPACE-CUSTOMIZATION-CONTRACT-v1.md`、`docs/GPU-MATRIX-AND-RANKING-CONTRACT-v1.md`。

## 边界与常见问题

- 私有主库中的用户私有实测矩阵、提示词、工作流、经验正文和账号资产不属于默认安装包；同步 allowlist 只包含批准的公开数据。
- 没有有效矩阵数据时返回 `UNKNOWN`；排行榜服务未配置时返回 `SERVER_NOT_CONFIGURED`，不是实时排行榜。
- 插件签名/哈希不是沙箱；插件代码不会因导入而自动执行，资产脚本仅作为数据。
- Agent Host 仅提供只读 GET 工具，不透传任意 `/api/op`，不向浏览器暴露写 Token。
- 当前实现与验收缺口见 [docs/STATUS.md](docs/STATUS.md)；主线继承映射见 [docs/MAINLINE-INTEGRATION-MATRIX.md](docs/MAINLINE-INTEGRATION-MATRIX.md)。
- 长期工程治理中的性能 100×、冗余代码减少 50% 是目标，**当前没有自动基线报告**；不得视为已达成。

## 用户操作与发布

- 安装、验收、故障定位、停用/回滚和隐私分享检查：见 [用户操作手册](docs/USER-OPERATIONS-GUIDE.md)。
- 每次打包前的隐私、许可证、安全、测试和回退核对：见 [发布前自检清单](docs/RELEASE-CHECKLIST.md)。

## 本地验证命令

- `npm run typecheck`：TypeScript 类型检查。
- `npm run build:offline`：不触碰快照的离线插件构建。
- `npm run check`：契约静态检查。
- `npm test`：构建并运行 Node 测试。
- `npm run verify:offline`：校验已提交快照 SHA-256 清单。
- `npm run test:python`：在已提交快照上运行 Python 测试（需安装 `workbench/requirements-dev.txt`）。
- `npm run test:all`：校验快照、构建插件并运行 Node/Python 测试。
- `npm run pack:offline`：校验快照、构建并生成离线 npm tarball。

本仓库当前为公开插件仓库，核心业务主库仍为私有仓库。测试和 DSH 实机验收状态以 [状态总账](docs/STATUS.md) 为准。
