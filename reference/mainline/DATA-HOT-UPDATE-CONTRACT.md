# 数据热更新契约（Data-only Hot Updates）

## 安全边界

- 更新器只接受 HTTPS manifest 与 ZIP 地址，不使用 GitHub Token。
- 更新内容只能包含下列四个文件；不得包含程序代码、插件、自定义节点、用户作品、私人提示词、运行态数据或原始 GPU 实测记录：
  - workflows/t2i.json
  - workflows/i2v.json
  - matrix/catalog.json
  - leaderboard/schema.json
- matrix/catalog.json 只允许维护者整理后的公开推荐模板。原始测试结果、成本明细、实测速度、内部排名依据不得进入客户端。任何下载到客户端的内容都可被本机用户读取；真正保密的矩阵必须留在服务端，客户端只接收推荐结果。
- 发布者公钥是信任锚，位于 data/trusted_data_publishers.json。该文件可以包含公钥，绝不能包含私钥。当前已钉公钥 key_id=ed25519-1fc20c502b996c32；无受信任公钥时更新失败关闭。
- 私钥必须保存在仓库和 CI 之外。publish_data.py 检查私钥路径并拒绝 CI 环境。

## 数据包格式

GitHub Release 附件包含：
- cloud-gpu-workbench-data-<version>.zip
- manifest.json

Manifest 使用 UTF-8 JSON，签名算法 Ed25519。签名输入是移除 signature 字段后的 JSON，按 UTF-8、键排序、无额外空白规范化。字段：
- product: 固定 cloud-gpu-workbench-data
- version: 三段式版本号
- format_version: 当前为 1
- min_client_version: 最低工作台版本
- files: 每个允许文件的 SHA256
- package: HTTPS ZIP URL、ZIP SHA256、字节数、文件名
- key_id: trusted_data_publishers.json 中的公钥 ID
- signature: Base64 Ed25519 签名

数据包内容由签名 manifest 的 files 声明（首包为 workflows/t2i.json、workflows/i2v.json、recipes/default.json、leaderboard/schema.json 四件），且只能位于 workflows/、recipes/、leaderboard/ 命名空间或 matrix/catalog.json。拒绝未知路径、路径穿越、重复文件、目录条目、符号链接、超限文件、格式错误或哈希不匹配。

## 客户端更新流程

1. 启动后台检查一次，之后默认每 6 小时检查；设置页可关闭自动检查。
2. 主源失败后尝试备用源；两个源都失败时保留当前版本。
3. 下载到临时目录，验证 manifest 签名、客户端兼容性、版本单调性、ZIP SHA256、文件 SHA256 和数据格式。
4. 解压到用户数据目录 data-updates/versions/<version>/，完成后以原子写入 current.json 切换版本。
5. 查询/读取时解析当前版本目录；新任务读取新版本，已构建的 ComfyUI 图仍使用开始时读取的模板。
6. 回退只由设置页手动触发，选择已安装的较低版本。回退后自动更新暂时忽略被回退的远程版本，直到维护者发布更高版本。

数据版本存储由 core/paths.py 的用户数据根路径解析；不写入程序安装目录。更新器不写程序代码，也不修改 ComfyUI 节点目录。

## 维护者本地发版

先在仓库外准备四个允许文件，目录结构与上述相对路径一致。私钥为 PEM 编码 Ed25519 私钥，存放在仓库外。

```bash
python publish_data.py \
  --source /secure/staging/data-v1 \
  --output /secure/release-assets \
  --version 2026.12.24 \
  --min-client-version 0.0.1 \
  --key-id cgw-data-release-2026 \
  --private-key /secure/keys/cgw-data-release.pem \
  --package-url https://github.com/OWNER/REPO/releases/download/data-2026.12.24/cloud-gpu-workbench-data-2026.12.24.zip
```

脚本输出 ZIP、manifest 和 trusted-publisher-entry.json。先将公钥条目加入客户端的 data/trusted_data_publishers.json，随工作台程序版本发布；待该版本安装用户拥有信任锚后，再上传 ZIP 与 manifest 到配置的 GitHub Release。不得把私钥加入 GitHub Actions secrets、仓库、发行包或公开数据包。

## 当前限制

- 信任锚已钉（ed25519-1fc20c502b996c32），首个 manifest 草稿已备于 release/data-updates/（未签名）；真实更新待维护者以仓库外私钥签名并上传公开仓库双分支后可用，见 docs/DATA-UPDATE-FIRST-RELEASE.md。
- 默认更新源为公开仓库 data-updates/stable 与 data-updates/backup 两条分支的 manifest.json（core/data_updates.py DEFAULT_UPDATE_SOURCES），设置页可改；不使用私有仓库或 GitHub Token。
- 排行榜当前只有提交数据结构和本地待审核队列；公开榜单、审核后台、服务器端推荐接口尚未实现。
- 客户端本地公开推荐模板仍可被本机用户检查。保密矩阵和真实排名必须由未来服务端托管。
