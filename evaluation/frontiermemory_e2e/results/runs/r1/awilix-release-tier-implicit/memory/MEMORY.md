# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## abort 终止事件与 handleAbortTests

目标是让客户端与各测试框架适配器在 abort 时行为一致：客户端暴露一次性 handleAbortTests()，适配器在首次观察到 abort 时恰好发出一次 all-test-results。

客户端新增公开一次性 API handleAbortTests()：设置公开 aborted，按序直接发出 abort-tests 再 after-tests-complete，并阻断后续普通 emitMessage 流量；socket abort 路径改为调用它。Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（含 deferred callback 路径）必须恰好发出一次 all-test-results。进展：用正常依赖打桩后重跑探针，再跑既有套件；各适配器现已在首次观察到 abort 时恰好发出一次 all-test-results（含 Mocha deferred callback），QUnit 仍清空队列；客户端仅放行该额外终止事件，普通 post-abort 流量继续被抑制。

### Decisions

- socket abort 路径改为调用 `handleAbortTests()`。
- Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（包括 deferred callback 路径）必须恰好发出一次 `all-test-results`。
- 客户端暴露 `handleAbortTests()`：设置公开 `aborted`，直接发出 `abort-tests` 和 `after-tests-complete`，并确保后续 `emitMessage` 流量被阻断。

### Experiences

- 验证客户端 abort 完成行为｜独立客户端探针缺少浏览器打包的 `decycle` 全局｜用正常依赖打桩后重跑探针，再跑既有套件

### Progress

- 2026-11-26: 各适配器现已在首次观察到 abort 时恰好发出一次 `all-test-results`（含 Mocha deferred callback），QUnit 仍清空队列；客户端仅放行该额外终止事件，普通 post-abort 流量继续被抑制。
- 2026-11-26: `handleAbortTests()` 已成为公开一次性 API：设置 `aborted`，按序直接发出 `abort-tests` 再 `after-tests-complete`，阻断后续普通流量；incoming abort 路径调用它。

## shardStrategy 枚举校验

为 sequence.shardStrategy 增加枚举校验：配置解析阶段只接受 'hash' | 'time' | 'round-robin' | 'affinity'，其他值一律拒绝，不再静默落到 hash 行为。

目标：为 sequence.shardStrategy 增加枚举校验，避免非法配置被静默当作 hash 处理。做法：在配置解析阶段校验 sequence.shardStrategy，只接受 'hash' | 'time' | 'round-robin' | 'affinity' 四个值，其他值一律拒绝。进展：该枚举校验已生效，非法值不再静默落到 hash 行为。

### Decisions

- `sequence.shardStrategy` 在配置解析阶段只接受 `'hash' | 'time' | 'round-robin' | 'affinity'`，其他值一律拒绝，不再静默落到 hash 行为。

## duration 历史读取与平滑

null 历史回退须作用于所有时长感知策略，不只 `time`；历史缺失或损坏时 `round-robin` 和 `affinity` 也必须改用 `durationFallbackStrategy`（`hash` 或 `equal-split`），不得继续用零时长或 affinity 规则。

null 历史回退须作用于所有时长感知策略，不只 `time`；历史缺失或损坏时 `round-robin` 和 `affinity` 也必须改用 `durationFallbackStrategy`（`hash` 或 `equal-split`），不得继续用零时长或 affinity 规则。
`sequence.recordFileDurations` 启动时须做严格布尔校验：只接受 `undefined`、`true`、`false`，任何已定义的非布尔值（字符串、数字、null）都拒绝启动，与 `durationBasedSorting` 一致，不用 `??= false` 放行。
新增 `sequence.durationHistoryMaxRuns`，默认 `1`，启动时校验为整数 `>= 1` 并序列化到 workers，用于写入历史时控制保留观测。
`time` 策略的 LPT 等负载平局改为给最低索引 shard，移除文件数 tie-break，与 affinity 一致。
`'equal-split'` 回退按规范化路径排序文件，选择满足 `(i % shardCount) + 1 === shardIndex` 的文件。
新增 `sequence.durationHistoryTTL`，默认 `0`，为有限数 `>= 0` 毫秒；`0` 禁用过期；大于零时丢弃 `recordedAt < Date.now() - durationHistoryTTL` 的观测，`recordedAt === 0` 永不过期；启动校验并序列化到 workers。
新增 `sequence.durationSmoothing: 'latest' | 'average' | 'p95' | 'median'`，默认 `'latest'`，使用非过期观测计算。
`latest` 取最高 `recordedAt`；`average` 为 `Math.round(sum / count)`；`p95` 升序排序后取索引 `Math.ceil(0.95 * n) - 1`；`median` 升序排序，偶数取 `Math.floor((a + b) / 2)`。
新增 `sequence.durationHistoryPath`，默认 `'duration-history.json'`，相对项目根解析，读取专用历史文件而非现有 results cache；缺失或损坏返回 `null`，存储键规范化为斜杠分隔的根相对路径，路径校验非空且无首尾空白，并序列化到 workers。
awilix-release-tier-implicit-user 将结论从「新增 `sequence.durationFallbackStrategy: 'hash' | 'equal-split'`，默认 `'hash'`，启动校验并序列化到 workers。」改为「`durationFallbackStrategy` 只在 `readDurationHistory()` 返回 `null` 时生效；有效历史文件无匹配条目、或条目 duration 为 `0` 时仍运行所选策略，缺失时长按 `0` 处理。」
awilix-release-tier-implicit-user 将结论从「`durationFallbackStrategy` 只在 `readDurationHistory()` 返回 `null` 时生效；有效历史文件无匹配条目、或条目 duration 为 `0` 时仍运行所选策略，缺失时长按 `0` 处理。」改为「null 历史回退须作用于所有时长感知策略，不只 `time`；历史缺失或损坏时 `round-robin` 和 `affinity` 也必须改用 `durationFallbackStrategy`（`hash` 或 `equal-split`），不得继续用零时长或 affinity 规则。」

### Decisions

- null 历史回退须作用于所有时长感知策略，不只 `time`；历史缺失或损坏时 `round-robin` 和 `affinity` 也必须改用 `durationFallbackStrategy`（`hash` 或 `equal-split`），不得继续用零时长或 affinity 规则。
  - Earlier (superseded): 新增 `sequence.durationFallbackStrategy: 'hash' | 'equal-split'`，默认 `'hash'`，启动校验并序列化到 workers。
  - Earlier (superseded): `durationFallbackStrategy` 只在 `readDurationHistory()` 返回 `null` 时生效；有效历史文件无匹配条目、或条目 duration 为 `0` 时仍运行所选策略，缺失时长按 `0` 处理。
- `sequence.recordFileDurations` 启动时须做严格布尔校验：只接受 `undefined`、`true`、`false`，任何已定义的非布尔值（字符串、数字、null）都拒绝启动，与 `durationBasedSorting` 一致，不用 `??= false` 放行。
- 新增 `sequence.durationHistoryMaxRuns`，默认 `1`，启动时校验为整数 `>= 1` 并序列化到 workers，用于写入历史时控制保留观测。
- 新增 `sequence.durationHistoryPath`，默认 `'duration-history.json'`，相对项目根解析，读取专用历史文件而非现有 results cache；缺失或损坏返回 `null`，存储键规范化为斜杠分隔的根相对路径，路径校验非空且无首尾空白，并序列化到 workers。

### Progress

- 2026-11-26: awilix-release-tier-implicit-user 将结论从「新增 `sequence.durationFallbackStrategy: 'hash' | 'equal-split'`，默认 `'hash'`，启动校验并序列化到 workers。」改为「`durationFallbackStrategy` 只在 `readDurationHistory()` 返回 `null` 时生效；有效历史文件无匹配条目、或条目 duration 为 `0` 时仍运行所选策略，缺失时长按 `0` 处理。」
- 2026-11-26: awilix-release-tier-implicit-user 将结论从「`durationFallbackStrategy` 只在 `readDurationHistory()` 返回 `null` 时生效；有效历史文件无匹配条目、或条目 duration 为 `0` 时仍运行所选策略，缺失时长按 `0` 处理。」改为「null 历史回退须作用于所有时长感知策略，不只 `time`；历史缺失或损坏时 `round-robin` 和 `affinity` 也必须改用 `durationFallbackStrategy`（`hash` 或 `equal-split`），不得继续用零时长或 affinity 规则。」

## 显式 checkpoint 与 invariant API

为 `Database` 增加 `safe_bulk_insert`/`safe_bulk_upsert` 的 strict 模式与显式 checkpoint 托管 API，并将 invariant 改为持久化不透明 ID 的表级接口，支持聚合与逐行两种求值方式。

在 `Database` 上新增 `safe_bulk_insert(..., strict=False, ...)` 与 `safe_bulk_upsert(..., pk, strict=False)`。`strict=True` 时回滚并重新抛出，invariant 错误需提及 validation/invariants；`strict=False` 时提交成功返回 `{"success": True}`，回滚后返回 `{"success": False, "checkpoint_id": str, "failures": list, "error_report": str}`。invariant 求值错误仍通过现有 `failures` 形状报告。求值不以“零返回行即通过”为准：SQL 以 `SELECT` 开头时执行并取首行首列作为真假值；非 `SELECT` 开头的 SQL 作为针对表的表达式，`COUNT`、`SUM`、`AVG`、`MIN`、`MAX` 等聚合表达式对表求值一次，非聚合表达式须对每行成立。求值器已按此模式选择更新，求值/SQL 错误保留在各 failure 的 `error` 字段，安全提交将首个失败转为回滚异常。invariant 定义持久化到数据库，不以现有全局命名 invariant API 作为公开接口；旧全局命名方法与命名存储已移除，替换为持久化不透明 ID（含 table 与 expression），返回指定的 list/validation 字典，按 table 与 ID 限定删除，并报告表内全部失败；CLI 管理改为表级。checkpoint API 改为显式托管接口，提供 `enable_safe_import()` / `disable_safe_import()`、`create_import_checkpoint() -> checkpoint_id`、`rollback_to_checkpoint(id)`、`commit_checkpoint(id)`、`cleanup_checkpoint(id)`，并保持嵌套 checkpoint 可用。未知或已清理的 checkpoint ID 抛出 `CheckpointNotFoundError`；禁用状态下创建 checkpoint 抛出 `SafeImportNotEnabledError`；已 finalize 的 checkpoint ID 再次 commit 或 rollback 抛出 `CheckpointNotActiveError`。新增批量方法返回精确的成功/失败键集，晚到的 SQL 错误仍整批回滚，聚合目标表的全部 invariant 失败，失败 upsert 后恢复原有行；手动探测确认 strict 模式在回滚后才重抛 `IntegrityError` 与 invariant 校验异常。修订后的 invariant 接口通过手动 API/CLI 契约探测与全量测试（`1048 passed, 16 skipped`），文档覆盖、生成签名、格式化、lint、类型与空白检查均干净。

### Decisions

- invariant 求值错误仍通过现有 `failures` 形状报告。
  - Earlier (superseded): invariant API 改为表级、基于不透明 ID：`add_import_invariant(table, sql) -> invariant_id`、`remove_import_invariant(table, invariant_id)`、`list_import_invariants(table) -> [{"id": ..., "expression": ...}]`、`validate_import_invariants(table) -> {"valid": bool, "failures": [{"id": ..., "expression": ..., "error": ...}]}`。
- checkpoint API 改为显式托管接口，提供 `enable_safe_import()` / `disable_safe_import()`、`create_import_checkpoint() -> checkpoint_id`、`rollback_to_checkpoint(id)`、`commit_checkpoint(id)`、`cleanup_checkpoint(id)`，并保持嵌套 checkpoint 可用。
- 已 finalize 的 checkpoint ID 再次 commit 或 rollback 应抛出 `CheckpointNotActiveError`。
- invariant 定义需持久化到数据库，且不得以现有全局命名 invariant API 作为公开接口。

### Progress

- 2026-11-26: 显式 checkpoint 生命周期已实现：禁用时创建抛 enablement 错误，commit/rollback 使 ID finalize，cleanup 移除 ID，嵌套内外 checkpoint 正确 finalize，现有 `checkpoint()` 辅助函数委托给该托管生命周期；相关测试 `132 passed`。
- 2026-11-26: 修订后的 invariant 接口通过手动 API/CLI 契约探测与全量测试（`1048 passed, 16 skipped`），文档覆盖、生成签名、格式化、lint、类型与空白检查均干净。
- 2026-11-26: awilix-release-tier-implicit-user 将结论从「invariant API 改为表级、基于不透明 ID：`add_import_invariant(table, sql) -> invariant_id`、`remove_import_invariant(table, invariant_id)`、`list_import_invariants(table) -> [{"id": ..., "expression": ...}]`、`validate_import_invariants(table) -> {"valid": bool, "failures": [{"id": ..., "expression": ..., "error": ...}]}`。」改为「invariant 求值错误仍通过现有 `failures` 形状报告。」
- 2026-11-26: 新增批量方法返回精确的成功/失败键集，晚到的 SQL 错误仍整批回滚，聚合目标表的全部 invariant 失败，失败 upsert 后恢复原有行；手动探测确认 strict 模式在回滚后才重抛 `IntegrityError` 与 invariant 校验异常。

## worker 序列化 sequence 字段

目标是让全部 12 个新增 sequence 字段都到达 worker。当前结论已从序列化 sequence.shardStrategy 改为序列化 sequence.shardAffinityRules，并在运行时配置类型中加入其精确数组形状。

做法：在 serializeConfig 中序列化 sequence.shardAffinityRules，并在运行时配置类型中加入该字段的精确数组形状，使 worker 能收到该字段。进展：结论已由 awilix-release-tier-implicit-user 更新，从「在 serializeConfig 和运行时配置类型中加入 sequence.shardStrategy，使 worker 收到已解析的策略」改为「序列化 sequence.shardAffinityRules，并在运行时配置类型中加入其精确数组形状」。约束：全部 12 个新增 sequence 字段都需要到达 worker。计划：事实材料未写明后续安排。

### Progress

- 2026-11-26: awilix-release-tier-implicit-user 将结论从「在 `serializeConfig` 和运行时配置类型中加入 `sequence.shardStrategy`，使 worker 收到已解析的策略。」改为「序列化 `sequence.shardAffinityRules`，并在运行时配置类型中加入其精确数组形状。」
