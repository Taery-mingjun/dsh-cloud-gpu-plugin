# 当前状态总账

本文件记录代码证据与实际验收状态。源码存在不等于运行验收通过；未实际执行的项目保持 UNKNOWN。

## 仓库与构建

- 插件仓库：Public；默认分支：main。
- 核心业务唯一真源：私有仓库 `Taery-mingjun/cloud-gpu-workbench:main`，锁定提交由 `scripts/workbench-source.json` 管理；本次未改变该锁定策略。
- `build:plugin`、`test:python`、`test:all` 和默认 `npm pack` 需要主库干净检出。
- `build:offline` 仅构建当前插件 TypeScript，不生成或验证快照。
- SHA-256 清单由同步脚本按相对路径排序后生成；跨平台换行归一化尚未完成，不能宣称 Windows/Linux 字节级确定性已验证。
- 同步脚本的路径不存在/非 Git 仓库异常目前可能输出 Git 原始错误；remote 检查使用字符串后缀匹配，尚未改为严格 URL 解析。以上是待修工程项。

## 服务生命周期与网络边界

- Workbench 客户端限制 HTTP(S) loopback 地址，GET pathname 使用 allowlist；未发现任意 `/api/op` 透传或写 Token 暴露。
- 当前查询参数没有逐端点 allowlist；需补充参数白名单和重复参数/编码边界测试。
- Runtime 启动前检查健康接口与端口占用；陌生服务占用时拒绝自动换端口。
- 当前 Python 子进程以 detached + unref 启动；Host dispose/退出时未发现对应的进程持有、终止与回收逻辑。跨平台进程生命周期仍是安全/稳定性缺口。
- `cordis.patch.yml` 仅注入插件 ID/name/config，loopback 默认值为 127.0.0.1:8199；尚未找到可核实的 DSH Web 版本范围，宿主 Slot 生命周期仍需实机验证。

## 包加载边界

- 统一入口接收 JSON envelope（manifest + base64 文件映射），不是 ZIP 解压器；当前代码路径没有 ZIP 解压调用，因此 Zip Slip / Zip Bomb 不适用于此入口。
- 已拒绝绝对路径、反斜杠和 `..` 路径段，并在导入/列举时拒绝符号链接文件与目录。
- 当前 envelope 导入缺少文件数量、单文件和总解码体积上限；需要补齐资源上限。
- 根 package schema 设置 `additionalProperties:false`，嵌套 publisher/compatibility/integrity 等对象也有严格字段约束。creative-asset、model-matrix、GPU-ranking Schema 被注册，但必须继续核查其 payload 分派是否完整覆盖所有类型。
- 插件导入结果为 `QUARANTINED_MANUAL_REVIEW`；creative_asset/data 作为数据导入，不由该函数执行脚本。插件执行另走 PluginProcessHost，并要求 manifest 权限审批；该进程隔离不等于 OS 沙箱。

## 主线继承与实机验收

- 主线源码继承/缺口：见 [MAINLINE-INTEGRATION-MATRIX.md](MAINLINE-INTEGRATION-MATRIX.md)。
- 排行榜服务：`SERVER_NOT_CONFIGURED`，不是上线排名。
- 无有效矩阵数据时必须返回 `UNKNOWN`；默认安装包不携带用户私有实测矩阵。
- DSH 冷启动、Slot 渲染、服务进程清理、真实安装/升级/卸载、灯箱交互、备份恢复：UNKNOWN。

## 本次验证状态

- GitHub Actions：未触发。
- Node/TypeScript 类型检查：NOT_RUN。
- Node 构建：NOT_RUN。
- Node 单元测试：NOT_RUN。
- Python pytest：NOT_RUN；本次环境未取得私有主库本地检出。
- DSH 实机验收：UNKNOWN。
