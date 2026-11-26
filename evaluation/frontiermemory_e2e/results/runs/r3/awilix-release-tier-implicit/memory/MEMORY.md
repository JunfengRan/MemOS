# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## handleAbortTests 客户端 API

客户端新增公开一次性 API `handleAbortTests()`，调用时设置公开的 `aborted`，直接发出 `abort-tests` 和 `after-tests-complete`，并确保后续 `emitMessage` 流量被阻断；socket abort 路径改为调用该 API。

目标：为客户端提供统一的测试中止入口。做法：暴露 `handleAbortTests()` 作为公开的一次性 API，调用时设置公开的 `aborted`；该函数直接发出 `abort-tests` 和 `after-tests-complete`，并确保后续 `emitMessage` 流量被阻断。进展：socket abort 路径已改为调用 `handleAbortTests()`。

### Decisions

- 客户端暴露 `handleAbortTests()` 作为公开的一次性 API，调用时设置公开的 `aborted`。
- socket abort 路径改为调用 `handleAbortTests()`。
- `handleAbortTests()` 直接发出 `abort-tests` 和 `after-tests-complete`。
- `handleAbortTests()` 确保后续 `emitMessage` 流量被阻断。

## balanceShardsByTime 策略解析

解析并传递 sequence.balanceShardsByTime 配置：默认 false，为 true 且未设置 shardStrategy 时策略解析为 'time'；最终策略非 'time' 时强制该项为 false，并需传递到 worker config。

新增 sequence.balanceShardsByTime，默认 false；为 true 且 shardStrategy 未设置时，策略解析为 'time'。若最终策略不是 'time'，强制 sequence.balanceShardsByTime 为 false。该字段需传递到 worker config。验证改用构建后的公共运行时，覆盖配置解析与 worker 启动路径。Agent 报告源码级临时配置探测因仓库 TS loader 的无关模块导出问题失败，lint 与 typecheck 通过。

### Decisions

- `sequence.balanceShardsByTime` 需传递到 worker config。
- 新增 `sequence.balanceShardsByTime`，默认 `false`；为 `true` 且 `shardStrategy` 未设置时，策略解析为 `'time'`。

### Experiences

- 验证 balanceShardsByTime 配置解析与 worker 传递｜源码级 ad hoc 配置探测触发仓库 TS loader 的无关模块导出问题｜改用构建后的公共运行时验证配置解析与 worker 启动路径

### Progress

- 2026-11-26: Agent 报告源码级临时配置探测因仓库 TS loader 的无关模块导出问题失败，lint 与 typecheck 通过。

## shardStrategy 枚举校验

为 `sequence.shardStrategy` 增加枚举校验：配置解析阶段只接受 `'hash' | 'time' | 'round-robin' | 'affinity'`，其他值一律拒绝，不再静默落到 hash 行为。

目标：为 `sequence.shardStrategy` 增加枚举校验，避免非法配置被静默当作 hash 处理。做法：在配置解析阶段校验该字段，只接受 `'hash' | 'time' | 'round-robin' | 'affinity'` 四个值，其他值一律拒绝。进展：校验已实现，非法值不再静默落到 hash 行为。

### Decisions

- `sequence.shardStrategy` 在配置解析阶段校验，只接受 `'hash' | 'time' | 'round-robin' | 'affinity'`，其他值一律拒绝，不再静默落到 hash 行为。

## 显式 checkpoint 与表级 invariant API

`strict=False` 时提交成功返回 `{"success": True}`，回滚后返回 `{"success": False, "checkpoint_id": str, "failures": list, "error_report": str}`。

`strict=False` 时提交成功返回 `{"success": True}`，回滚后返回 `{"success": False, "checkpoint_id": str, "failures": list, "error_report": str}`。
`strict=True` 时回滚后重抛；invariant 错误需提及 validation/invariants。
在 `Database` 上新增 `safe_bulk_insert(..., strict=False, ...)` 与 `safe_bulk_upsert(..., pk, strict=False)`。
非聚合表达式必须对每一行成立；求值错误仍通过既有 `failures` 结构报告。
invariant 求值不以“零返回行即通过”为准；SQL 以 `SELECT` 开头时执行并取首行首列作真假值。
非 `SELECT` 的 SQL 作为针对表的表达式；`COUNT`、`SUM`、`AVG`、`MIN`、`MAX` 等聚合表达式对表求值一次。
invariant ID 不透明，定义持久化到数据库。
不再以当前全局命名 invariant API 作为公开面。
invariant API 改为表级、ID 制：`add_import_invariant(table, sql) -> invariant_id`、`remove_import_invariant(table, invariant_id)`、`list_import_invariants(table) -> [{"id": ..., "expression": ...}]`、`validate_import_invariants(table) -> {"valid": bool, "failures": [{"id": ..., "expression": ..., "error": ...}]}`。
checkpoint 生命周期改为显式托管 API：`enable_safe_import()` / `disable_safe_import()`、`create_import_checkpoint() -> checkpoint_id`、`rollback_to_checkpoint(id)`、`commit_checkpoint(id)`、`cleanup_checkpoint(id)`，并保留嵌套 checkpoint。
未知或已清理的 checkpoint ID 抛 `CheckpointNotFoundError`。
禁用状态下创建 checkpoint 抛 `SafeImportNotEnabledError`。
已 finalize 的 checkpoint ID 再次 commit/rollback 抛 `CheckpointNotActiveError`。
显式 checkpoint 生命周期已实现：禁用创建抛 enablement 错误，commit/rollback finalize ID，cleanup 移除 ID，嵌套内外 checkpoint 正确 finalize，`checkpoint()` 助手委托到该生命周期；相关套件 `132 passed`。
旧全局方法与命名存储已移除，替换为持久化不透明 ID（含表与表达式），返回所要求的 list/validation 字典，按表与 ID 限定删除，并报告表内全部失败；CLI 管理也改为表级。
修订后的 invariant 接口通过手动 API/CLI 契约探测与全量套件（`1048 passed, 16 skipped`），文档、签名、格式、lint、类型与空白检查均干净。
求值器已按请求的模式选择更新：聚合表达式运行一次，行表达式逐行检查，直接 `SELECT` 取首个结果单元；求值/SQL 错误保留在各 failure 的 `error` 字段，安全提交将首个失败转为回滚异常。
新增 bulk 方法返回精确的成功/失败键集，晚到的 SQL 错误仍整批回滚，聚合目标表全部 invariant 失败，失败 upsert 后恢复原有行；手动探测确认严格模式在回滚后才重抛 `IntegrityError` 与 invariant 校验异常。

### Decisions

- 已 finalize 的 checkpoint ID 再次 commit/rollback 抛 `CheckpointNotActiveError`。
- checkpoint 生命周期改为显式托管 API：`enable_safe_import()` / `disable_safe_import()`、`create_import_checkpoint() -> checkpoint_id`、`rollback_to_checkpoint(id)`、`commit_checkpoint(id)`、`cleanup_checkpoint(id)`，并保留嵌套 checkpoint。
- invariant API 改为表级、ID 制：`add_import_invariant(table, sql) -> invariant_id`、`remove_import_invariant(table, invariant_id)`、`list_import_invariants(table) -> [{"id": ..., "expression": ...}]`、`validate_import_invariants(table) -> {"valid": bool, "failures": [{"id": ..., "expression": ..., "error": ...}]}`。
- 禁用状态下创建 checkpoint 抛 `SafeImportNotEnabledError`。
- 未知或已清理的 checkpoint ID 抛 `CheckpointNotFoundError`。

### Progress

- 2026-11-26: 显式 checkpoint 生命周期已实现：禁用创建抛 enablement 错误，commit/rollback finalize ID，cleanup 移除 ID，嵌套内外 checkpoint 正确 finalize，`checkpoint()` 助手委托到该生命周期；相关套件 `132 passed`。
- 2026-11-26: 修订后的 invariant 接口通过手动 API/CLI 契约探测与全量套件（`1048 passed, 16 skipped`），文档、签名、格式、lint、类型与空白检查均干净。
- 2026-11-26: 新增 bulk 方法返回精确的成功/失败键集，晚到的 SQL 错误仍整批回滚，聚合目标表全部 invariant 失败，失败 upsert 后恢复原有行；手动探测确认严格模式在回滚后才重抛 `IntegrityError` 与 invariant 校验异常。

## 适配器 abort 后 all-test-results

让 Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（含 deferred callback 路径）恰好发出一次 `all-test-results`，客户端仅放行该终止事件并抑制 abort 后的普通流量。

目标：Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（包括 deferred callback 路径）必须恰好发出一次 `all-test-results`。做法：每个适配器在首次观察到 abort 时恰好发出一次该事件，包括 Mocha 的 deferred callback；QUnit 仍清理其队列。客户端仅允许该额外的终止事件通过，同时抑制 abort 后的普通流量。进展：自定义竞态探针、现有 client/Mocha 套件和 lint 通过，已提交并返回 review。

### Decisions

- Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（包括 deferred callback 路径）必须恰好发出一次 `all-test-results`。

### Progress

- 2026-11-26: 每个适配器现已在首次观察到 abort 时恰好发出一次 `all-test-results`，包括 Mocha 的 deferred callback；QUnit 仍清理其队列。
