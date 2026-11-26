# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## abort 终止事件与 handleAbortTests

将 socket abort 路径改为调用 handleAbortTests()，使客户端在 abort 时设置公开 aborted，直接发出 abort-tests 与 after-tests-complete，并阻断后续 emitMessage 流量。

socket abort 路径改为调用 `handleAbortTests()`。客户端暴露 `handleAbortTests()`：设置公开 `aborted`，直接发出 `abort-tests` 和 `after-tests-complete`，并确保后续 `emitMessage` 流量被阻断。每个适配器在首次观察到 abort 时精确发出一次 `all-test-results`（含 Mocha deferred callback），QUnit 仍清空队列；客户端仅放行该额外终止事件并抑制普通 post-abort 流量。自定义 race 探针、客户端/Mocha 套件和 lint 通过，已提交并返回评审。awilix-release-tier-implicit-user 将结论从「Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（包括 deferred callback 路径）需精确发出一次 `all-test-results`，同时继续抑制 abort 后的事件。」改为「socket abort 路径改为调用 `handleAbortTests()`。」

### Decisions

- socket abort 路径改为调用 `handleAbortTests()`。
  - Earlier (superseded): Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（包括 deferred callback 路径）需精确发出一次 `all-test-results`，同时继续抑制 abort 后的事件。
- 客户端暴露 `handleAbortTests()`：设置公开 `aborted`，直接发出 `abort-tests` 和 `after-tests-complete`，并确保后续 `emitMessage` 流量被阻断。

### Progress

- 2026-11-26: 每个适配器在首次观察到 abort 时精确发出一次 `all-test-results`（含 Mocha deferred callback），QUnit 仍清空队列；客户端仅放行该额外终止事件并抑制普通 post-abort 流量；自定义 race 探针、客户端/Mocha 套件和 lint 通过，已提交并返回评审。
- 2026-11-26: awilix-release-tier-implicit-user 将结论从「Mocha、Jasmine2、QUnit 适配器在观察到 abort 时（包括 deferred callback 路径）需精确发出一次 `all-test-results`，同时继续抑制 abort 后的事件。」改为「socket abort 路径改为调用 `handleAbortTests()`。」

## shardStrategy 枚举校验

为 sequence.shardStrategy 增加枚举校验：配置解析阶段只接受 'hash' | 'time' | 'round-robin' | 'affinity'，其他值（含 null 及任意运行时/CLI 值）在启动时拒绝，不再静默落到 hash 行为。

目标：为 sequence.shardStrategy 增加枚举校验，消除非法值静默回退到 hash 行为的隐患。做法：在配置解析阶段对 sequence.shardStrategy 做白名单校验，只接受 'hash' | 'time' | 'round-robin' | 'affinity' 四个值；其他值（含 null 及任意运行时/CLI 传入的值）在启动时直接拒绝，不再静默落到 hash 行为。进展：该校验已在配置解析阶段生效，非法值会在启动阶段被拒绝。计划：无。

### Decisions

- `sequence.shardStrategy` 在配置解析阶段只接受 `'hash' | 'time' | 'round-robin' | 'affinity'`，其他值（含 `null` 及任意运行时/CLI 值）在启动时拒绝，不再静默落到 hash 行为。

## duration-aware 分片策略

为分片策略增加 duration-aware 能力：新增 `sequence.balanceShardsByTime`（默认 `false`），`shardStrategy` 扩展为 `'hash' | 'time' | 'round-robin' | 'affinity'`，默认 `'hash'`，原 `'duration'` 改名为 `'time'`。

做法：新增 `sequence.balanceShardsByTime`，默认 `false`；为 `true` 且 `shardStrategy` 未设置时解析为 `'time'`；最终策略不是 `'time'` 时强制回 `false`，并确保该配置传到 worker config。`shardStrategy` 取值定为 `'hash' | 'time' | 'round-robin' | 'affinity'`，默认 `'hash'`，现有 `'duration'` 改名为 `'time'`。`affinity` 使用 `shardAffinityRules: Array<{ pattern: string; shardIndex: number }>`，用 picomatch 匹配规范化相对路径，first match wins，配置索引 clamp 到 `shardCount - 1`；未匹配文件用 LPT 放置，等负载平局给最低索引 shard，移除按文件数少的 tie-break，使等负载保持 shard 索引顺序。`round-robin` 不按 hash 排序，按 duration 降序、path 升序打破平局排序，再用 bouncing pointer 分配：从 shard 0 前进，边界 clamp 并反向，使边界 shard 连续接收两次分配。进展：lint 和 typecheck 通过；source-level 临时配置探测遇到仓库 TS loader 的无关模块导出问题，将重建包后通过构建后的公共运行时验证。

### Decisions

- `sequence.balanceShardsByTime` 在最终策略不是 `'time'` 时强制回 `false`，并确保该配置传到 worker config。
- 新增 `sequence.balanceShardsByTime`，默认 `false`；为 `true` 且 `shardStrategy` 未设置时，策略解析为 `'time'`。
- `shardStrategy` 取值应为 `'hash' | 'time' | 'round-robin' | 'affinity'`，默认 `'hash'`；现有 `'duration'` 模式改名为 `'time'`，并新增另外两个策略值。
  - Earlier (superseded): duration-aware sharding 应做成 opt-in，默认保持 hash。
- `affinity` 使用 `shardAffinityRules: Array<{ pattern: string; shardIndex: number }>`，用 picomatch 匹配规范化相对路径，first match wins，配置索引 clamp 到 `shardCount - 1`。

### Progress

- 2026-11-26: awilix-release-tier-implicit-user 将结论从「duration-aware sharding 应做成 opt-in，默认保持 hash。」改为「`shardStrategy` 取值应为 `'hash' | 'time' | 'round-robin' | 'affinity'`，默认 `'hash'`；现有 `'duration'` 模式改名为 `'time'`，并新增另外两个策略值。」
- 2026-11-26: awilix-release-tier-implicit-user 将结论从「`affinity` 中未匹配文件用 LPT 放置，并计入 affinity 已分配的负载；若没有任何规则匹配任何文件，回退到 `time`。」改为「`affinity` 未匹配文件 LPT 等负载平局应给最低索引 shard，移除按文件数少的 tie-break，使等负载保持 shard 索引顺序。」
- 2026-11-26: Agent 报告 source-level 临时配置探测遇到仓库 TS loader 的无关模块导出问题，lint 和 typecheck 通过，将重建包后通过构建后的公共运行时验证。

## worker 配置序列化补齐

目标是让全部 12 个新增 sequence 字段都到达 worker。已序列化 sequence.shardAffinityRules 并在运行时配置类型中加入其精确数组形状，也已将 sequence.shardStrategy 加入 serializeConfig 和运行时配置类型，使 worker 收到已解析的策略。

做法：在配置序列化层补齐 sequence 字段，使 worker 侧能拿到完整配置。已序列化 sequence.shardAffinityRules，并在运行时配置类型中加入其精确数组形状；已将 sequence.shardStrategy 加入 serializeConfig 和运行时配置类型，使 worker 收到已解析的策略。目标覆盖全部 12 个新增 sequence 字段。进展：Verifier 报告 config resolution 两项失败：seq.durationHistoryPath 与 workerSeq!.durationHistoryPath 期望 custom-history.json，实际为带 vitest 临时目录前缀的绝对路径。计划：未在事实中给出。

### Decisions

- 将 `sequence.shardStrategy` 加入 `serializeConfig` 和运行时配置类型，使 worker 收到已解析的策略。

## 显式检查点与表级 invariant API

目标是为数据库导入提供显式检查点与表级 invariant API：以持久化不透明 ID 管理检查点与 invariant，支持安全批量插入/更新、严格与非严格两种失败模式、原子回滚，并移除旧全局命名接口。

做法：在 `Database` 上新增 `safe_bulk_insert(..., strict=False, ...)` 与 `safe_bulk_upsert(..., pk, strict=False)`。`strict=False` 时提交成功返回 `{"success": True}`，回滚后返回 `{"success": False, "checkpoint_id": str, "failures": list, "error_report": str}`；`strict=True` 时回滚并重新抛出，invariant 错误需提及 validation/invariants。checkpoint API 改为显式托管：`enable_safe_import()` / `disable_safe_import()`、`create_import_checkpoint() -> checkpoint_id`、`rollback_to_checkpoint(id)`、`commit_checkpoint(id)`、`cleanup_checkpoint(id)`，并保持嵌套检查点可用。未知或已清理的 ID 抛 `CheckpointNotFoundError`；已 finalize 的 ID 再次 commit/rollback 抛 `CheckpointNotActiveError`；禁用状态下创建检查点抛 `SafeImportNotEnabledError`。invariant 定义持久化到数据库，使用不透明 ID（含表与表达式），不以现有全局命名 invariant API 作为公开接口；按表与 ID 限定删除，报告表内全部失败，CLI 管理改为表级。求值规则：`COUNT`、`SUM`、`AVG`、`MIN`、`MAX` 等聚合表达式对表求值一次；非聚合表达式必须对每一行都成立；SQL 以 `SELECT` 开头时执行并取首行首列作真假值，不以“零返回行即通过”；非 `SELECT` 的 SQL 作为针对表的表达式求值。求值/SQL 错误保留在各 failure 的 `error` 字段，安全提交将首个失败转为回滚异常。

进展：旧全局方法和命名存储已移除，替换为持久化不透明 ID，返回指定的 list/validation 字典。新增批量方法返回精确的成功/失败键集，保留晚到 SQL 错误的批次回滚，聚合目标表全部 invariant 失败，并在失败 upsert 后恢复原有行；手动探测确认严格模式在回滚后才重抛 `IntegrityError` 与 invariant 校验异常。修订后的 invariant 接口通过手动 API/CLI 契约探测与全量套件（`1048 passed, 16 skipped`），文档覆盖、生成签名、格式化、lint、类型与空白检查均干净。

计划：事实材料未给出后续安排。

### Decisions

- 已 finalize 的 ID 再次 commit/rollback 应抛 `CheckpointNotActiveError`。
- invariant 求值错误继续通过现有 `failures` 结构报告。
  - Earlier (superseded): invariant API 改为表级、基于不透明 ID：`add_import_invariant(table, sql) -> invariant_id`、`remove_import_invariant(table, invariant_id)`、`list_import_invariants(table) -> [{"id": ..., "expression": ...}]`、`validate_import_invariants(table) -> {"valid": bool, "failures": [{"id": ..., "expression": ..., "error": ...}]}`。
- checkpoint API 改为显式托管检查点，提供 `enable_safe_import()` / `disable_safe_import()`、`create_import_checkpoint() -> checkpoint_id`、`rollback_to_checkpoint(id)`、`commit_checkpoint(id)`、`cleanup_checkpoint(id)`，并保持嵌套检查点可用。
- invariant 定义需持久化到数据库，且不得以现有全局命名 invariant API 作为公开接口。

### Progress

- 2026-11-26: 显式检查点生命周期已实现：禁用时创建抛 enablement 错误，commit/rollback 使 ID finalize，cleanup 移除 ID，嵌套内外检查点正确 finalize，现有 `checkpoint()` 助手委托给该托管生命周期；聚焦 import/transform/count 套件 `132 passed`。
- 2026-11-26: 修订后的 invariant 接口通过手动 API/CLI 契约探测与全量套件（`1048 passed, 16 skipped`），文档覆盖、生成签名、格式化、lint、类型与空白检查均干净。
- 2026-11-26: awilix-release-tier-implicit-user 将结论从「invariant API 改为表级、基于不透明 ID：`add_import_invariant(table, sql) -> invariant_id`、`remove_import_invariant(table, invariant_id)`、`list_import_invariants(table) -> [{"id": ..., "expression": ...}]`、`validate_import_invariants(table) -> {"valid": bool, "failures": [{"id": ..., "expression": ..., "error": ...}]}`。」改为「invariant 求值错误继续通过现有 `failures` 结构报告。」
- 2026-11-26: 新增批量方法返回精确的成功/失败键集，保留晚到 SQL 错误的批次回滚，聚合目标表全部 invariant 失败，并在失败 upsert 后恢复原有行；手动探测确认严格模式在回滚后才重抛 `IntegrityError` 与 invariant 校验异常。
