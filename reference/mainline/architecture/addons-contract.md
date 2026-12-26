# 用户态热插拔扩展契约

主项目只提供通用扩展宿主，不携带任何私有业务资产。

## 安装位置

默认目录：`~/.cloud-gpu-workbench/addons/<addon-id>/`。
可通过环境变量 `FORGE_ADDONS_DIR` 覆盖。主项目每次 dispatch 时扫描目录，因此新增、替换或移除扩展不要求改主程序源码；扩展文件修改后下次调用重新加载。

## 扩展结构

每个扩展目录包含：

- `addon.json`：`id`、`api_version=1`、`entry`、`ops`。
- Python 入口文件：导出 `dispatch(cmd, args, host_dispatch)`。

入口返回统一结构：`{"ok": bool, "data": ..., "error": ""}`。扩展通过 `host_dispatch(cmd, args)` 复用主项目现有 handler，不复制业务逻辑。

## 调用入口

- CLI：`python forge.py op <extension-op> --args '<json-object>'`
- MCP：`addon_call` 工具，传入 `op` 与 `args`。
- 能力发现：`agent.manifest` / `server/discover` 会合并已安装扩展声明的 ops。

扩展 op 不得覆盖主项目已有 op；主项目原生 handler 优先。

## 生命周期

扩展安装器负责文件复制、SHA 校验、备份和卸载。宿主负责发现、加载、调用与能力声明。卸载扩展只移除该扩展登记的文件，不触碰其他扩展或主程序文件。
