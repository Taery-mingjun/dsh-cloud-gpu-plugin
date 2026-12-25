# 安全边界（Security Boundary）

> 版本 `0.0.1`（未发布）· 2026-12-21 · 上层：`AGENTS.md` §2.b / §2.c / §2.e
> 本篇只写边界与判据；正文实现见 `app.py`、`core/api.py`、`core/secrets.py`、`pack_release.py`。

## 1. 信任边界图

```
[浏览器] ──HTTP──▶ [127.0.0.1 工作台 app.py:8199]
                      │  静态页 + /api/*（POST 需 X-Forge-Token）
                      │  读 data/（配置/状态/种子）· 只读引用 userdata/
                      ▼
             [本机 / SSH 隧道（RPC）]
                      │  无公网端口转发的平台（AMD）只能经 SSH
                      ▼
             [云实例 ComfyUI :8188]
                      │  默认接受任意工作流提交 → 工作流节点可执行代码
```

- 信任区：① 浏览器（同机回环）② 工作台进程 ③ 本机 SSH 客户端 ④ 云实例。
- 跨区动作只有：浏览器→工作台（HTTP，回环）、工作台→脚本/平台（本地子进程/HTTPS API）、SSH→云实例。
- 云实例内 ComfyUI 视为**半可信**：提交的工作流即代码，不把只读数据与执行环境混放。

## 2. 默认配置矩阵

| 项 | 默认值 | 落点 | 判定式 |
|---|---|---|---|
| 监听地址 | `127.0.0.1:8199` | `core/store.py` `DEFAULT_CONFIG.wb_bind`、`config.template.json` | `wb_bind` 主机非回环 → 需显式开关 |
| 写操作鉴权 | 需 header `X-Forge-Token`，缺失/错误 → `401` | `core/api.py` `check_token` | 任一 `POST /api/*` 未校验 token → 违例 |
| 读操作 | 开放（GET /api/* 脱敏，token 显示 `***`） | `core/api.py` `h_config_get` | GET 返回 token 明文 → 违例 |
| token 真值 | 存 `data/.env`，权限 `0o600`；或环境变量 `FORGE_TOKEN` | `core/secrets.py` `write_env_token` / `get_token` | `.env` 权限非 600（POSIX）→ 违例 |
| token 注入 HTML | 运行时把真值注入页面 `<script>window.FORGE_TOKEN=...</script>`，**不落盘配置** | `app.py` 静态响应处理 | token 出现在 `data/config.json` 明文 → 违例 |
| ComfyUI 监听 | 回环或 SSH 转发，默认不公网暴露 | 部署侧（既有 7900 脚本） | 云实例公网端口直出 8188 → 违例 |

- `allow_public_bind` 在 `app.py` 中仅作为非回环监听的显式开关；它**不验证**反向代理、HTTPS、强认证或 IP 白名单。上述条件必须由部署人员/基础设施单独验收。
- `data/config.json` 中只保留占位符（如 `<stored-in-env>`），旧明文在 `secrets.get_token` 迁移时被清空。

## 3. 公网暴露条件（全满足才准暴露）

1. 显式配置 `allow_public_bind: true`（布尔 true，字符串 `"true"` 不算）。
2. 前置**反向代理**（终止 TLS、限流、隐藏内部端口）。
3. **HTTPS**（证书有效，禁止明文 HTTP 对外）。
4. **强认证**（非默认随机串即可，需长随机 token / 独立账户体系；`X-Forge-Token` 只是本机写保护，不足以对外）。
5. **IP 白名单**（代理层只放行已知来源）。

- 五项缺一 → 不暴露；这是文档判据，部署方负责落实。
- **ComfyUI 暴露风险**：CVE-2025-67303 —— ComfyUI-Manager `< 3.38` 未认证 RCE。ComfyUI 默认接受任意工作流提交，公网直出即等于把未认证执行面交给互联网；即使工作台加了认证，只要 8188 直出就绕过了。
- ComfyUI 侧最小要求：升级 ComfyUI-Manager ≥ 3.38；仅绑回环；远程访问走 SSH 隧道或带认证的反向代理。


> **边界说明（必须如实理解）**：程序只能拒绝未显式授权的非回环监听；`allow_public_bind: true` 是操作者确认，不是代理/TLS/认证检测器。没有独立部署证据时，公网安全状态必须记为 UNKNOWN，不得宣称生产安全。

## 4. 凭据分级（四级取值，优先级从高到低）

1. **环境变量** `FORGE_TOKEN`（最高优先，适合临时覆盖/CI）。
2. **`data/.env`** 的 `FORGE_TOKEN=`（持久化真值，chmod 600）。
3. **config 迁移**：若 `data/config.json` 里残留旧明文 token，读取时迁移到 `.env` 并清空 config 字段；占位符不当明文迁移。
4. **自动生成**：前三者都没有时由 `secrets.get_token` 生成随机串写入 `.env`（600），启动面板显示供本人复制。

- **绝不入库**：`data/.env` 在 `.gitignore`（`data/.env`、`*.env`）与 `pack_release.py` `EXCLUDE_EXACT`（`data/.env`）。
- **绝不写日志**：日志/报错/`evidence` 只写"缺失/已就位"，不打印 token 值。
- **绝不进包**：`pack_release.py --selftest` 有正向/反向夹具检查 `data/.env` 未入包。
- 平台密码与验证码仍由用户在平台官网亲自输入，工作台不代填、不记录。平台 Cookie 允许在用户明确登录授权后保存在本机：`core/platform_cookie_vault.py` 使用 AES-256-GCM 加密，Windows 设备密钥由当前 Windows 用户 DPAPI 保护；Cookie 不上传云端、不写日志、不进入诊断报告或发布包。旧 `core/cookie.py` 仅负责旧状态文件的只读新鲜度探测，尚未迁移为新保险库的实时探测。
- 云平台 API key（AutoDL token、RunPod API key 等）只经环境变量/`.env` 注入 driver；无凭据时 driver 状态 `UNKNOWN`。

## 5. 依赖与供应链

- **依赖尽量少**：运行时仅 Python 3.10+ 标准库（清单见 `docs/SBOM.md`）。不引入 pip 包、不引入前端构建链，压缩供应链攻击面；外部 CLI 系统工具（如 `rcc`/`git`/`ssh`）经 `subprocess` 调用、不作为 import 库进入运行依赖，不算违例（口径真源 `docs/DECISION-RCC-DRIVER.md`）。
- **SBOM 是静态声明文件** `docs/SBOM.md`：手写维护的物料清单；**不引入 CycloneDX 等生成工具**（会引入第三方依赖，破“依赖尽量少”口径）。
- 发版校验：`pack_release.py` 产出 `SHA256SUMS`，客户机可独立 `sha256sum -c` 校验；`verify_release.py` 校验版本串与包一致性。
- 任务提交到 ComfyUI 前检查模型/自定义节点来源；不自动从不可信 URL 拉未校验的节点包。

## 6. 威胁模型（6 条：威胁 → 缓解 → 判据）

| # | 威胁 | 缓解 | 可判定判据 |
|---|---|---|---|
| T1 | 本机其他用户/恶意网页调写接口篡改配置、推进向导 | 默认只绑回环；POST 需 `X-Forge-Token`；仅 API 响应对 `127.0.0.1:3081` / `localhost:3081` 开 CORS；含运行时 token 的静态 HTML 不加 CORS | 无 token 的 POST 返回 401；允许来源可预检 API；允许来源读取静态 HTML 不得获得 ACAO |
| T2 | 误配成 `0.0.0.0` 把工作台/ComfyUI 暴露公网 | 启动门 `allow_public_bind`；文档强制五项条件；ComfyUI 仅回环/SSH | `wb_bind` 非回环且未开开关 → 进程拒绝绑定（`app.py` 出口码非 0） |
| T3 | ComfyUI-Manager <3.38 未认证 RCE（CVE-2025-67303）经工作流转发被利用 | 部署默认不公网直出 8188；要求升级 Manager ≥3.38；任意工作流提交前人工/策略审查 | 公网可直连 8188 → 违例；包内记录 Manager 版本 <3.38 → 违例 |
| T4 | token/凭据泄漏（入库/进包/进日志/明文 config） | 四级取值 + `.env` 600 + `.gitignore` + `pack_release` 排除 + 日志脱敏 | `grep -r "FORGE_TOKEN="` 在 git 跟踪文件中命中真值 → 违例；zip 内含 `data/.env` → 违例 |
| T5 | 客户资料被软件写入或随包泄漏 | `userdata/` 只读引用、代码不写入、`pack_release.py` 排除 `userdata`、`.gitignore` 排除 `userdata/**` | 代码对 `userdata/` 写操作 → 违例；`git ls-files userdata` 含客户文件 → 违例；zip 含 `userdata/` → 违例 |
| T6 | 供应链：恶意第三方包或篡改分发包 | 依赖尽量少（运行时仅标准库）；静态 SBOM；`SHA256SUMS` 独立校验；`verify_release.py` 校验 tag 与包 | 代码 import 非标准库模块 → 违例；`sha256sum -c` 失败 → 违例 |

## 6b. 边界不变量（可判定，违反即红）

1. **回环默认**：未显式 `allow_public_bind: true` 时，进程只监听回环地址；任何启动日志中的 URL 必须为 `http://127.0.0.1:<port>` 或 `http://localhost:<port>`。
2. **写必鉴权**：`core/api.py` 路由表内所有 `POST` 均经统一 `check_token`；新增 `POST` 不得绕过该入口。
3. **读必脱敏**：`GET /api/config` 返回的 `token` 字段固定为 `***`；任何读接口不回显 `.env` 内容。
4. **CORS 封闭**：仅 API 响应允许 `127.0.0.1:3081` 与 `localhost:3081`（`app.py` `CORS_ORIGINS`）；静态 HTML 可能含运行时 token，必须不返回 CORS 许可头；新增 API 来源须写入本节并说明理由。
5. **真值不落配置**：`data/config.json` 内 token 只能是空串或占位符（如 `<stored-in-env>`）；出现其他值即视为泄漏并触发迁移。
6. **日志不落密**：异常栈、`evidence`、启动输出不得包含 token、API key、cookie 值；只允许出现键名与"已就位/缺失"。

## 7. 上报渠道

- 安全问题统一上报：`[SECURITY_CONTACT]`（占位，发布前替换为实际邮箱/通道）。
- 上报内容：受影响版本（当前 `0.0.1` 未发布）、复现命令、期望/实际读回、是否涉凭据；不要附真实 token 或客户资料。
- 修复口径：先在 `docs/architecture/security-boundary.md` 更新判据与威胁表，再改代码并跑验证尺；改动留回滚点。

## 8. 本地验证命令（只读，不碰 data/ 真值）

```bash
# 1) 写保护：无 token 的 POST 应返回 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8199/api/projects \
  -H 'Content-Type: application/json' -d '{"name":"probe"}'
# 2) 读脱敏：GET /api/config 的 token 字段应为 ***
curl -s http://127.0.0.1:8199/api/config | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["token"])'
# 3) .env 权限（POSIX）：应为 600
stat -c '%a' data/.env
# 4) 分发包不含 .env（打包自检自带正反夹具）
python3 pack_release.py --selftest
# 5) 零第三方导入核对（脚本见 docs/SBOM.md §6）
python3 -m unittest discover -s tests
```

- 第 1 项期望 `401`；第 2 项期望 `***`；第 3 项期望 `600`（Windows 无 POSIX 权限语义时跳过）。
- 以上命令是核验手段，任何一项不达标即按对应威胁条（§6 T1/T4/T6）处置。

## 9. 未落地差距（实测 2026-12-21）

- `.gitignore` 第 31 行已含 `userdata/`，`pack_release.py` 的 `EXCLUDE_DIRS` 已含 `userdata`（均实测 2026-12-21 13:11）。
- `docs/SBOM.md` 为静态声明；其 §6 的 AST 核对脚本本次实跑输出 `OK: zero third-party imports`（本地模块白名单已补全）。
- `[SECURITY_CONTACT]` 为占位，发布前替换。
- 工作台 token 的 `data/.env` 四级取值已在 `core/secrets.py` 实现；平台 key（`AMD_TOKEN` / `AUTODL_TOKEN` / `RUNPOD_API_KEY` / `MODELSCOPE_TOKEN`）只从环境变量读取（`core/providers.py` 不读文件、不回显值）；`core/providers.py` 的 driver 全部 `verified=False`，未对真实平台发起过调用。
