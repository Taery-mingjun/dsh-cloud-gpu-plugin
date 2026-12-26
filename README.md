# DSH Cloud GPU Workbench

**这个插件本身就是云 GPU 工作台产品；DSH 是可选 Agent 宿主，不是另一套工作台。**

插件内嵌主线 Python 服务和原有 WebUI，DSH 页面复用同一套 UI/业务能力；独立运行时仍可通过本地 WebUI 使用。其他 Agent 通过 harness-agnostic API/manifest 与统一契约接入。

## 已继承的主线能力

- 原有界面、品牌、主题、作品/项目、图库、灯箱和审核操作。
- 功能键注册表、框架/Logo 对齐、响应式作品网格、工作区布局、导演画布和复现视图。
- 项目/批次、作品资产、本地备份/校验/恢复。
- GPU 专项卡、用户矩阵提交、矩阵 Provider、数据热更新。
- 能力包、创作资产包、方法论、复利和经验接口。
- 排行榜提交/质量闸代码及排行榜 Schema。

主线功能的继承清单和缺口见 `docs/MAINLINE-INTEGRATION-MATRIX.md`。源码继承不代表实机验收通过。

## 核心源码唯一真源

共享业务逻辑以私有主库 `Taery-mingjun/cloud-gpu-workbench:main` 为唯一权威。插件内的 `workbench/` 是发行时生成的运行快照，不再作为独立业务代码维护。生成规则、固定源码提交、DSH 专属适配覆盖层见 `docs/CORE-SOURCE-OF-TRUTH.md`。

本地发行构建需要先拉取主库到干净目录，并使用锁定的源码提交：
```bash
WORKBENCH_SOURCE_DIR=/absolute/path/to/cloud-gpu-workbench npm run build:plugin
```
该命令先验证主库 remote、提交 SHA 和工作区洁净状态，再生成 Python/WebUI 运行快照和 SHA-256 清单，最后构建 DSH 插件。直接执行 `npm pack` 也会先同步快照。

## Agent 接入能力

DSH Host 注册只读工具：工作台总览、manifest、项目、批次、矩阵状态/查询、方法论、配方、工作流目录/详情、公开默认工作流模板、用户经验检索、能力包发现、复利状态、备份状态、数据更新状态、Agent 对齐协议和排行榜服务状态。所有请求限制为 loopback GET allowlist，不透传任意 `/api/op`，不向浏览器暴露写 Token。

用户的 AI 助手按 `docs/AGENT-CONFORMANCE-PROTOCOL-v1.md`：
1. 读取 Agent manifest、包/资产契约和权限范围；
2. 盘点用户已有项目树、作品及提示词元数据、工作流、公开模板、经验库、已安装能力包、模型和工具；
3. 将现有步骤映射到工作台能力；
4. 输出缺口、兼容性、权限和证据报告；
5. 先做 Preflight，得到必要授权后再执行；
6. 回写作品、提示词、模型、完整生产脚本、版本和验证证据；图库元数据已具备这些资产的稳定引用字段。

不推倒用户原有工作流，不把建议冒充修复，不因契约不匹配擅自改写锁定产物。

## 统一契约

- `docs/PACKAGE-LOADING-PROTOCOL-v1.md`：plugin / capability / creative_asset / data 四类包加载规则。
- `docs/LEGACY-PRIVATE-ADDON-BRIDGE-v1.md`：旧版 manifest/pipeline/prompts/skills/recipes 私包到统一 capability 包的无损兼容桥。
- `docs/WORKSPACE-CUSTOMIZATION-CONTRACT-v1.md`：用户自定义界面、功能键和稳定动作绑定规则。
- `docs/UNIFIED-ASSET-CONTRACT-v1.md`：作品、提示词、模型、工作流、脚本、矩阵、执行记录、证据与授权关系。
- `docs/GPU-MATRIX-AND-RANKING-CONTRACT-v1.md`：Q1–Q5 质量目标与计算精度分离，实测/公开采集分离。
- `src/contract/creative-asset.schema.json`：创作资产记录 Schema。
- `src/contract/agent-conformance-report.schema.json`：Agent 工作流对齐报告 Schema。
- `src/contract/model-matrix.schema.json`：GPU × 任务 × Q1–Q5 矩阵 v2 Schema。
- `src/contract/gpu-ranking-entry.schema.json`：审核后 GPU 榜单条目 Schema。
- `src/contract/workspace-config.schema.json` 与 `action-binding.schema.json`：用户工作区和按键动作绑定 Schema。

现有 GPU 专项卡/设备绑定加密包继续使用专用 Schema 与母版导入逻辑，不被通用包加载器取代。当前通用加载器已完成校验和隔离存储；各类包后续 Provider/资产索引/能力注册仍需逐项实现。

## 重要状态边界

- 主线 `core/leaderboard.py` 当前是候选提交与质量闸；公开排名服务返回 `SERVER_NOT_CONFIGURED`，不是已上线的 GPU 排行榜。
- 矩阵 Provider 支持查询和热更新，但本次不打包用户私有实测矩阵；无有效数据必须返回 UNKNOWN。
- 用户自己的图片/视频、提示词、模型引用、完整工作流/生产脚本和 GPU 实测矩阵是用户资产，可按用户授权导入、备份、迁移或共享；默认安装包不携带私人数据。
- 插件签名/哈希不是沙箱；可执行插件默认隔离待审，资产脚本永不自动执行。

## 运行

1. 安装到 DSH Web 插件目录并应用 `cordis.patch.yml`。
2. Python 3.10+，运行依赖：`python -m pip install -r workbench/requirements.txt`。
3. 开发/测试环境额外安装：`python -m pip install -r workbench/requirements-dev.txt`；`npm run test:python` 会先从锁定的主库提交重新生成运行快照，再使用 pytest 运行插件与主库共享的关键反例测试。
4. 启动 DSH Web；Host 插件检测并启动本地 Workbench 服务。
5. 打开设置中的“云 GPU 工作台”。

本仓库仍为私有开发仓库，暂不开放；PR 状态以 GitHub 当前记录为准。构建、Python 测试和 DSH 实机验收未执行前均为 UNKNOWN。完整本地测试入口为 `npm run test:all`（同步主库运行快照 + 构建 + Node 测试 + pytest）；单独 Python 测试可运行 `npm run test:python`。


## 工程质量治理

- `docs/ENGINEERING-QUALITY-GOVERNANCE-v1.md`：性能 100× 目标、冗余代码减半目标、Bug 性质测试、不变量证明/反例四项长期工程约束。目标不等于已达成；以可复现基线和实际测试报告为准。
