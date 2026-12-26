# 资料与软件物理分离（Data vs App）

> 版本 `0.0.1`（未发布）· 2026-12-21 · 上层：`AGENTS.md` §2.c
> 一句话：**软件在包内，运行态在 `data/`，客户资料在 `userdata/`，三者物理分离，互相不得污染。**

## 1. 三个根

| 根 | 归属 | 可写性 | 入库 | 进包 | 说明 |
|---|---|---|---|---|---|
| 仓库/软件根（`core/`、`web/`、根脚本） | 软件本体 | 仅开发时改 | 是 | 是 | 代码与模板 |
| `data/` | 运行态数据 | 可写（运行时） | 仅模板/种子 | 仅种子，其余排除 | `core/store.py` 默认 `DATA_DIR` |
| `userdata/` | 客户资料 | **只读引用**，代码不写 | 否 | 否 | 现状仅有 `.gitkeep` 占位 |

- 路径解析：`core/store.py` 的 `PRODUCT_ROOT = core/` 的上级，`DATA_DIR = PRODUCT_ROOT/data`；不写死绝对路径。`userdata/` 同根本仓库根的 `userdata/`（目录已建，当前仅 `.gitkeep` 占位；代码只读引用，不写入；打包已排除）。
- 任何代码不得用相对/绝对路径硬编码他人机器上的 `userdata/` 位置。

## 2. `data/` 明细：哪些入库、哪些不入库

### 2.1 入库（种子/模板，可出厂）

| 文件 | 性质 | 说明 |
|---|---|---|
| `data/experience.json` | 软件种子数据 | 内置 EB 经验卡；**不算客户资料**，随软件分发 |
| `data/recipes.json` | 软件种子数据 | 配方种子 |
| `data/workflows.json` | 软件种子数据 | 工作流种子 |
| `config.template.json` | 模板 | 根目录下，复制为 `data/config.json` 使用；token 留空/占位 |

> 现状说明：`data/config.json`、`data/wizard_state.json` 目前在 git 中已有跟踪记录（历史遗留），按本规范应转为不入库的运行态；迁移动作不在本次文档任务内，需单独处理（`git rm --cached` + 加 `.gitignore`）。

### 2.2 不入库（运行态，客户机自己生成/写入）

| 文件 | 写者 | 说明 |
|---|---|---|
| `data/.env` | `core/secrets.py` | token 真值，权限 600；`.gitignore` 已排除 `data/.env` / `*.env` |
| `data/config.json` | `core/store.py` `save_config_partial` | 本机配置（端口/路径等），只存占位符 token |
| `data/wizard_state.json`（及 `.bak`） | `core/wizard.py` | 九步进度、本人操作记录 |
| `data/flywheel.jsonl` | `core/store.py` `append_flywheel` | 复利事件账本，逐行追加；`.gitignore` 已排除 |
| `data/projects.json` / `data/batches.json` | `core/store.py` 运行时写 | 项目/批次数据 |
| `data/*.tmp` | `store.py` 原子写中间文件 | 瞬时文件，不入库不入包 |

### 2.3 入包排除规则落点

- **`pack_release.py`**（唯一落点，不另写第二套排除表）：`EXCLUDE_DIRS` 含 `.git`、`__pycache__`、`dist`、`userdata` 等；`EXCLUDE_FILES` 含 `.env`、`config.json.bak`、`flywheel.jsonl`；`EXCLUDE_EXACT` 含 `data/.env`、`data/wizard_state.json`、`data/config.json`；`EXCLUDE_SUFFIX` 含 `.bak`/`.log`/`.tmp`/`.pyc`。
- `.gitignore` 是入库侧的排除清单，与 `pack_release.py` 是两份**不同用途**的规则（一个管 git，一个管 zip），不算平行实现；两边都要覆盖 `data/.env`、`data/flywheel.jsonl`、`userdata/**`。

## 3. `userdata/` 客户资料规范

- 内容：用户自己的素材、成片、笔记、项目附件等（可任意层级子目录）。
- **权限**：软件只读。任何 `open(..., "w"/"a")`、`os.replace`、`os.remove`、`shutil.rmtree` 指向 `userdata/` 均为违例；如需计算结果，写到 `data/` 或用产物目录，再以 `data_ref` 引用源资料。
- **引用方式 `data_ref`**：存**相对引用**而非复制内容。

```json
{
  "data_ref": {
    "root": "userdata",
    "path": "projects/短剧A/角色设定.md",
    "mode": "read_only",
    "sha256": "<可选: 引用时记录的源文件哈希>"
  }
}
```

- 解析规则：`data_ref.path` 为相对 `userdata/` 的路径；解析后必须仍位于 `userdata/` 内（拒绝 `..` 越界与绝对路径）。`mode` 固定 `"read_only"`。
- 打开前可选校验 `sha256` 确认源文件未变；源文件缺失 → 报 `UNKNOWN`/缺失，不自动重建。
- 软件自身运行**不依赖** `userdata/` 存在：目录缺省时所有种子/向导/机制照常工作。

## 4. 边界判据（能红能绿）

| # | 判据 | 红（违例） | 绿（通过） |
|---|---|---|---|
| 1 | `userdata/` 不被写 | 代码对 `userdata/` 打开写/删除 | 仅读；写操作命中数为 0 |
| 2 | `userdata/` 不入库 | `git ls-files userdata` 列出客户文件 | 空（`.gitignore` 第 31 行已整目录忽略 `userdata/`，`.gitkeep` 也不入库） |
| 3 | `userdata/` 不入包 | `unzip -l dist/*.zip \| grep userdata/` 有客户文件 | 包内无 `userdata/` 目录条目（`.gitkeep` 也不进包） |
| 4 | `.env` 不入库不入包 | `git ls-files data/.env` 或 zip 含 `data/.env` | 两侧均无 |
| 5 | 运行账本不入库不入包 | `git ls-files data/flywheel.jsonl` 或 zip 含之 | 两侧均无 |
| 6 | 种子可出厂 | 新客户机解压后 `data/experience.json`、`recipes.json`、`workflows.json` 在位 | 三份种子在位且可被 `store.py` 读取 |
| 7 | `data_ref` 不越界 | 解析路径逃出 `userdata/` | 越界引用被拒绝 |

## 5. 实测状态与待办（2026-12-21 13:11 现测）

1. `.gitignore` 第 31 行已含 `userdata/`（整目录忽略；`userdata/.gitkeep` 同样被忽略，不入库）。
2. `pack_release.py` 的 `EXCLUDE_DIRS` 已含 `"userdata"`（第 29 行），整目录排除，`.gitkeep` 也不入包。
3. **待办**：`git ls-files data` 实测仍列出 `data/config.json`、`data/wizard_state.json`（历史跟踪）；按本规范应移出 git 跟踪（`git rm --cached` + `.gitignore` 补 `data/config.json`、`data/wizard_state.json`），本次文档任务未动 git。
