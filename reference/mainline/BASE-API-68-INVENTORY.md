# 原版基座 68 个 API 路径清单（只读参照）
基准仓库：`Taery-mingjun/cloud-gpu-workbench-base-ref` @ `53e2b0bbf9c97069ac9e1b01aa29dac2d6971734`

来源：对 `workbench.py` 全文件提取 API 路径字面量，去重后得到 68 条。此清单用于后续逐项契约映射，不代表每个路径都具有相同 HTTP 方法、参数或副作用；必须继续回到 handler 实现确认。

机器差异锚点（heritage 最新审计）：`BASE=68 APP=49 MAIN=29 INTERSECT=0 MISSING=68 APP_YOKO=7`。

## 路径清单

1. `/api/agent`
2. `/api/agent/compliance`
3. `/api/agent/spec`
4. `/api/agent_spec_md`
5. `/api/archive`
6. `/api/assemble`
7. `/api/asset`
8. `/api/asset_tree`
9. `/api/auto`
10. `/api/cancel`
11. `/api/catalog_init`
12. `/api/catalog_tree`
13. `/api/commit`
14. `/api/dedup`
15. `/api/dedup_report`
16. `/api/dim`
17. `/api/director/state`
18. `/api/dl`
19. `/api/dsh_media`
20. `/api/edit`
21. `/api/experience`
22. `/api/export`
23. `/api/fav`
24. `/api/federate_status`
25. `/api/fedlibthumb`
26. `/api/film/repro`
27. `/api/flow`
28. `/api/folders`
29. `/api/gallery_library`
30. `/api/gen`
31. `/api/id`
32. `/api/image_meta`
33. `/api/instances`
34. `/api/insthealth`
35. `/api/ledger`
36. `/api/lib`
37. `/api/library`
38. `/api/libthumb`
39. `/api/list`
40. `/api/local`
41. `/api/logs`
42. `/api/loras`
43. `/api/materialize`
44. `/api/materialize_ra`
45. `/api/meta`
46. `/api/metrics`
47. `/api/modules`
48. `/api/ops`
49. `/api/policy`
50. `/api/qc`
51. `/api/ra_meta`
52. `/api/resolve`
53. `/api/restore`
54. `/api/review`
55. `/api/score`
56. `/api/shots`
57. `/api/status`
58. `/api/tag`
59. `/api/thumb`
60. `/api/tick`
61. `/api/trash`
62. `/api/video`
63. `/api/videos`
64. `/api/vlm`
65. `/api/warm`
66. `/api/workflow`
67. `/api/yoko/`
68. `/api/yoko_media`

## 映射表字段要求

每个路径必须在后续实现矩阵中填写：
- 原版方法 / 参数 / 返回结构 / 副作用 / 权限要求；
- 正式产品等价 handler / API 路径 / 前端调用点；
- 数据源与状态持久化位置；
- 成功、失败、超时、重复请求和边界测试；
- 证据与状态：PASS / FAIL / UNKNOWN。

同名交集为 0 时，不得仅凭名称不同就认定功能不存在；应逐项比较行为契约。反过来，也不得仅凭“有相似按钮”认定功能已迁移。
