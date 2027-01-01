# 离线安装包 · 两种安装方式

适用版本：`dsh-cloud-gpu-plugin@0.1.0`（离线包 `dist-offline/dsh-cloud-gpu-plugin-0.1.0-offline.tgz` / `.zip`）。
许可证：**PolyForm Noncommercial License 1.0.0（禁商用，非 OSI 开源）**，见 `LICENSE.txt`。

本包自带主线 `workbench/` 只读快照与 `lib/` 已编译插件，无需访问 GitHub、无需私有主库权限、不触发 GitHub Actions、不执行 `prepack` 同步钩子。

## 0. 包内容与校验

- `package/` 顶层：所有文件与 `SHA256SUMS.txt`、`PACKAGE-MANIFEST.json` 同源现算。
- 校验：`cd package && sha256sum -c SHA256SUMS.txt`（或 Python `hashlib` 逐行核对）。
- `PACKAGE-MANIFEST.json` 写明 `built_offline=true`、`github_actions_triggered=false`、`prepack_hook_executed=false`、`locked_workbench_source`、`runtime_requirements`、`install_modes`。

## 1. 方式一：独立使用（不装 DSH，直接用工作台）

不需要 Node / npm / DSH，只要 **Python 3.10+**。

1. 解压 `.zip`（或 `tar -xzf ...tgz`），进入 `package/`。
2. 安装 Python 运行依赖（仅两项，标准库之外的全部依赖）：
   ```bash
   python3 -m pip install -r workbench/requirements.txt
   ```
   内容：`cryptography>=42.0,<47`、`keyring>=25.0,<27`。开发/测试额外依赖见 `workbench/requirements-dev.txt`（pytest 等），运行不需要。
3. 启动：
   ```bash
   cd workbench && python3 run.py
   ```
   默认只绑定 `127.0.0.1:8199`；浏览器打开 `http://127.0.0.1:8199`。`run.py` 退出码：0 正常退出，2 Python 版本不足，3 配置缺失/损坏，4 端口被占，5 `app.py` 缺失，6 服务启动异常。
4. 若要把工作台当 Agent 工具接入：`node` 侧 `import { createWorkbenchClient } from 'dsh-cloud-gpu-plugin/client'` 或 `import ... from 'dsh-cloud-gpu-plugin'`；仅只读 GET，不透传写 Token，端点限制在 loopback。
5. 停止：Ctrl+C（或 `python3 run.py --stop`，以实际 manifest 支持为准）。卸载：直接删除解压目录；`data/` 下运行态数据需手动确认后清理。

## 2. 方式二：接入 DSH Web 宿主（插件模式）

### 从 Git 源码安装时的构建要求

仓库不提交 `lib/` 构建目录（它由 `.gitignore` 排除）。因此，不能把 GitHub 源码 ZIP 直接当作已经编译好的插件目录使用。当前版本提供 npm `prepare` 生命周期：通过 npm/Git 依赖安装时自动执行 `npm run build`，生成 Host 入口 `lib/index.js` 与浏览器入口 `lib/client.js`。若采用手工复制源码目录，必须先在该目录执行 `npm install` 并确认两个文件都生成，再把目录交给 DSH；缺少 `lib/client.js` 时，DSH 的 Web Client 无法加载工作台页面。


需要 **Node.js 22+ / npm**（运行时 peerDependencies 由 DSH 宿主注入：`@deepseek-ai/cordis`、`@deepseek-ai/dsh-tools`、`@deepseek-ai/schemastery`、`react`；包内唯一运行依赖 `ajv@^8.17.1`）。

1. 解压包，把 `package/` 整个目录放到 DSH Web 的插件目录（例如 `~/.dsh/plugins/dsh-cloud-gpu-plugin/`）。
2. 应用注入补丁 `cordis.patch.yml`：
   ```yaml
   - insert:
       - id: dsh-cloud-gpu-plugin
         name: dsh-cloud-gpu-plugin
         config:
           workbenchUrl: http://127.0.0.1:8199
           requestTimeoutMs: 8000
           autoStartWorkbench: true
           pythonExecutable: ''
   ```
   `pythonExecutable` 留空表示由宿主按当前 `PATH` 选 Python 3.10+。
3. 安装 Python 依赖：`python3 -m pip install -r workbench/requirements.txt`。
4. 启动 DSH Web，在设置中打开「云 GPU 工作台」。Host 默认检查并拉起 loopback 工作台；端口被占用时，后端会在 8199–8299 的 loopback 端口范围内自动协商可用端口，并同步 Agent 与浏览器界面；不会绑定到公网地址。
5. 插件包默认 `QUARANTINED_MANUAL_REVIEW`；资产脚本仅作数据，不因导入自动执行；插件签名/哈希不是 OS 沙箱。DSH 宿主兼容的准确版本区间尚未钉死，每次宿主升级后复验 `cordis.patch.yml`。
6. 停用/回滚：从插件目录移除 `dsh-cloud-gpu-plugin/` 并删除补丁条目即可；工作台本体的 `data/` 不动。

## 3. 依赖矩阵（离线包现测）

| 层 | 依赖 | 来源 |
|---|---|---|
| Node 运行 | `ajv@^8.17.1` | 包内 `dependencies`，随包声明 |
| Node peer | `@deepseek-ai/cordis`、`@deepseek-ai/dsh-tools`、`@deepseek-ai/schemastery`、`react`（均 `*`） | DSH Web 宿主提供 |
| 构建期（不在包内） | `typescript@^5.9.3`、`tsdown@^0.19.0`、`@types/node@^22.15.0`、`@types/react@^19.0.0` | 仅开发机 `devDependencies` |
| Python 运行 | `cryptography>=42.0,<47`、`keyring>=25.0,<27` | `workbench/requirements.txt` |
| Python 开发 | 见 `workbench/requirements-dev.txt` | 运行不需要 |

## 4. 未验证边界（诚实标注）

- Python `pytest` 套件需在私有主库完整检出中运行；本离线包未执行。
- DSH 真实宿主的插件装载/插槽渲染/进程回收为 `UNKNOWN`，须在宿主内实测后更新 `docs/STATUS.md`。
- 公开模型矩阵只有空白模板：无有效数据时接口返回 `UNKNOWN`；排行榜服务返回 `SERVER_NOT_CONFIGURED`。
