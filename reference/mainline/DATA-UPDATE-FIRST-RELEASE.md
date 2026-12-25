# 数据热更新首个 manifest 发布说明（2026.12.25，未发布）

状态：**已备好、未签名、未发布**。`release/data-updates/stable/` 与
`release/data-updates/backup/` 各有一份 `manifest.json` 草稿与数据 ZIP；
草稿 `signature` 为占位符 `PENDING_MAINTAINER_SIGNATURE`，客户端校验必然
失败关闭。真实发布还差维护者私钥签名这一步，本仓库内没有、也不得存放私钥。

## 现有设计（代码真源）

- 客户端：`core/data_updates.py`。默认双源（公开仓库两条分支）：
  - `https://raw.githubusercontent.com/Taery-mingjun/cloud-gpu-workbench-public/data-updates/stable/manifest.json`
  - `https://raw.githubusercontent.com/Taery-mingjun/cloud-gpu-workbench-public/data-updates/backup/manifest.json`
- 信任锚：`data/trusted_data_publishers.json` 已钉公钥
  `key_id=ed25519-1fc20c502b996c32`（Ed25519）。签名输入为移除
  `signature` 字段后的 manifest JSON（UTF-8、键排序、无额外空白）。
- manifest 字段：`product=cloud-gpu-workbench-data`、`version`（三段式）、
  `format_version=1`、`min_client_version`、`files`（路径→SHA256）、
  `package`（`filename`/`url`/`sha256`/`size`）、`key_id`、`signature`（Base64）。
- 载荷只允许 JSON，且只能位于 `workflows/`、`recipes/`、`leaderboard/`
  命名空间或固定文件 `matrix/catalog.json`；程序代码、私人提示词、原始
  实测、凭据一律被客户端拒绝。签名不扩大白名单。
- 校验链：HTTPS → manifest 签名 → 版本单调/最低客户端版本 → ZIP
  SHA256/大小 → 逐文件 SHA256 → 数据内容校验 → 原子切换
  `current.json`；失败保留旧版本；回退为手动且有 rollback hold。

## 首包内容（2026.12.25）

与客户端内置公开基线一致的四份已脱敏 JSON：

| 路径 | 来源 |
|---|---|
| `workflows/t2i.json` | `data/public-defaults/workflows/t2i.json` |
| `workflows/i2v.json` | `data/public-defaults/workflows/i2v.json` |
| `recipes/default.json` | `data/public-defaults/recipes/default.json` |
| `leaderboard/schema.json` | `data/leaderboard/schema.json` |

- `min_client_version=0.0.1`，`key_id=ed25519-1fc20c502b996c32`。
- ZIP 为确定性构建（固定时间戳、排序条目），两渠道 ZIP 字节一致，
  SHA256 见各自 `manifest.json` 的 `package.sha256`；两渠道 manifest
  仅 `package.url` 不同（各自指向本分支的 ZIP），因此须分别签名。
- `release/` 已加入 `pack_release.py` 排除目录，草稿与数据包不进客户端发行包。

## 机制工具

```bash
# 重新生成草稿（确定性；改载荷/版本/URL 后必须重跑并重新签名）
python3 tools/data_update_release.py prepare \
  --output release/data-updates/stable --version 2026.12.25 \
  --min-client-version 0.0.1 --key-id ed25519-1fc20c502b996c32 \
  --package-url https://raw.githubusercontent.com/Taery-mingjun/cloud-gpu-workbench-public/data-updates/stable/cloud-gpu-workbench-data-2026.12.25.zip

# 校验：退出码 0=签名有效；3=结构/哈希有效但未签名；1=校验失败
python3 tools/data_update_release.py verify \
  --manifest release/data-updates/stable/manifest.json
```

## 维护者正式发布步骤（本轮不执行）

1. 确认与已钉公钥 `ed25519-1fc20c502b996c32` 配对的私钥在仓库/CI 之外
   的维护者机器上；若私钥已遗失，必须先换信任锚并随客户端新版本发布，
   不能用新钥匙签旧 `key_id`。
2. 在仓库外组装 staging（`workflows/`、`recipes/`、`leaderboard/` 结构
   与上表一致），对 stable、backup 各跑一次签名工具（URL 分别对应两分支）：
   `python publish_data.py --source <staging> --output <out> --version 2026.12.25 --min-client-version 0.0.1 --key-id ed25519-1fc20c502b996c32 --private-key <仓库外私钥.pem> --package-url <该渠道最终 ZIP URL>`
   注意：签名覆盖 `package.url`，URL 定版后不得再改，改了必须重新签名。
3. 对签名产物跑 `tools/data_update_release.py verify`，必须退出码 0；
   再核对 ZIP SHA256 与 manifest 一致。
4. 把每渠道的 `manifest.json` + ZIP 上传到公开仓库对应分支
   （`data-updates/stable`、`data-updates/backup`）根目录；先 backup 后
   stable，或两边同批，避免主源已新、备源仍旧造成版本不一致困惑。
5. 发布后用一台装有信任锚的客户端实测检查更新、回退到内置基线、
   rollback hold 不立即重装同版本；记录结果再宣布可用。
6. 私钥、cookie、私人配方/工作流、内部实测矩阵永不上传公开仓库。
