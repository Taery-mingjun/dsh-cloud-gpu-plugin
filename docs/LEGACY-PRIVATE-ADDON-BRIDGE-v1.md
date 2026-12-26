# Legacy 私包到统一契约的兼容桥

状态：转换器已加入开发分支；实际私包导入、能力激活和生产执行仍须分别验收。

## 保留原则

旧版 manifest.json + pipeline.json + prompts/ + skills/ + recipes/ 不要求重排或改写。转换器逐文件校验 SHA-256，要求清单与实际文件集合完全一致，保留原始字节、路径、文件分组、版本、安装目标、流水线阶段 ID、操作声明、人工闸和 request_id 状态机。

## 统一映射

- 混合型旧 Add-on 作为一个 capability 包登记；文件内容作为签名包内数据，不自动执行。
- skills、prompts、recipes 映射为 legacy_bundle.entries[]，每项保留稳定 asset_id、kind、entry、files、逐文件 SHA-256、private 可见性和 OWNER_REVIEW_REQUIRED 授权状态。
- pipeline.stages[] 映射为 capability workflow；原始 S01…ID 不变，另加运行时阶段 ID 映射。need_human 必须是显式布尔值；op 仅作为声明保存。
- state_machine、旧版目标 Workbench 版本、Python 版本和安装目录作为来源元数据保留。
- 转换后由发布者 Ed25519 私钥签名；importLegacyAddon() 随后调用统一 importPackage()，走同一信任根、兼容性、哈希和签名校验，并登记为 IMPORTED_AS_DATA。

## 安全与权属

转换不代表授权升级。旧包 LICENSE 文本原样进入 license 字段；若授权口径未定稿，仍须由所有者明确授权后才能共享或发布。默认 visibility 为 private。任何脚本、op、提示词或工作流都不会因转换/导入而执行。GPU 专项卡仍走设备绑定加密的专用导入器，不经过此桥。

## 证据边界

转换器有对应单元测试；未执行的测试不代表通过。转换、签名、导入、激活、真实 Agent 调用与生产复现是不同状态，必须分别回执。
