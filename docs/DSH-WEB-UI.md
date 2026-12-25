# DSH 页面内工作台

状态：Client 页面入口已提交；构建产物与 DSH 实机加载仍为 UNKNOWN。

## 产品定位

此插件就是云 GPU 工作台产品。DSH 只是可选宿主；工作台仍可独立运行，并通过现有 harness-agnostic API 接入其他 Agent。

## 实现

- Host：`src/index.ts` 注册只读总览、manifest、项目和批次工具。
- Gateway client：`src/workbench-client.ts` 只允许 loopback，并限制在固定 GET allowlist；不开放任意 URL、写请求或 token。
- Browser Client：`src/client/index.ts` 向 `settings.section` 增量注入“云 GPU 工作台”页面。
- 页面承载：复用母版/主项目已有 WebUI（默认 `http://127.0.0.1:8199`），不另写一套项目、作品和灯箱逻辑。
- DSH baseline：`dsh-v0.1.1-rc.2` / `b150a551`。

## 边界

- 不注册 `root`，不 shadow DSH 的 sidebar/conversation。
- 不把写 token 放入浏览器，不把 `/api/op` 任意透传给 Agent。
- 工作台的项目、作品、灯箱、备份、能力包与复利逻辑仍以主项目实现为准。
- iframe 接入不等于把主项目 Python 服务和静态资源打包进此插件；当前仍要求工作台服务运行在本机 8199 端口。此项是完整独立安装包之前必须补齐的集成点。

## 验证状态

源码回读：PASS。
Client bundle 构建：UNKNOWN。
DSH 冷启动与页面显示：UNKNOWN。
iframe 内工作台实际 API 交互：UNKNOWN。
