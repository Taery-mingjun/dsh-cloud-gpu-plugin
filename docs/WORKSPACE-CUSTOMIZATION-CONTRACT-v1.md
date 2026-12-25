# 工作台 UI、功能键与动作绑定契约 v1（实施草案）

## 1. 目标

用户可以自由定制工作台界面、导航、按键、快捷键、面板和功能组合；不同用户不必使用同一套布局。底层操作 ID、数据 Schema、权限、状态机和资产契约保持稳定。

## 2. 三层结构

1. **Workspace Profile**：描述页面、导航、面板、组件显隐/排序、桌面/移动端网格、主题和密度。
2. **Action Binding**：描述按钮如何呈现，以及绑定哪个稳定的 `action_id`、参数 Schema、权限和确认闸。
3. **Capability/Plugin Package**：提供新的业务能力或执行代码。界面配置本身不得内嵌可执行代码。

UI 可以任意重排和组合已注册操作；不能通过改按钮配置绕过权限、审核状态或不可逆操作确认。

## 3. 稳定动作 ID

动作 ID 由工作台 API/Agent manifest/插件宿主注册，例如 `gallery.copy_prompt`、`gallery.approve`、`gallery.reject`、`gallery.delete`、`project.open`、`backup.verify`、`matrix.query`。具体 ID 必须以实际 manifest 为准；示例不构成已注册事实。

每个 action registry entry 应声明：
- `action_id`、版本、标题和描述；
- 参数 JSON Schema 与输出 Schema；
- 所需权限；
- 风险等级与是否需要人工确认；
- 可用宿主/平台与兼容版本；
- 真实实现状态及证据。

不存在或未注册的 action_id 必须显示为 unavailable/UNKNOWN，不得渲染成可用按钮。

## 4. UI Profile

配置支持：
- 页面和导航入口的启用、显隐、顺序；
- 面板、组件、卡片的显隐、顺序、尺寸；
- 桌面/移动端网格、密度、主题；
- 自定义按键标题、图标、位置、快捷键和显示条件；
- 按钮绑定稳定 action_id，并提供符合 Schema 的参数；
- 用户配置版本、来源、继承配置、迁移和回滚。

## 5. 默认与覆盖规则

`builtin-default` < `product-default` < `user-profile` < `workspace-project-override`。低优先级升级不得覆盖高优先级用户配置。用户可随时恢复产品默认版；恢复默认不得删除项目/作品/创作资产。

## 6. 安全规则

- UI Schema 只允许声明式数据，不允许 JavaScript、Python、shell 或任意脚本。
- 自定义动作只能引用注册过的 action_id。
- 高风险动作按权限注册表处理；删除、外发、发布、付费和授权变更需人工确认。
- 不兼容 action/schema 需禁用并说明原因，不能静默重映射。
- 自定义配置必须可校验、可备份、可迁移、可回滚。
- 插件代码单独走 plugin 包加载协议，不能混入 UI 配置。

## 7. 与主线现状的关系

主线已经有 `workspace_layouts.py`，支持组件显隐/排序、网格、密度、乐观锁和审计；`function-keys.js` 是静态默认导航注册表。当前并未实现完整的用户可编辑 Action Registry/按钮绑定系统。本契约定义目标，不把现有局部布局能力夸大为完整 DIY。
