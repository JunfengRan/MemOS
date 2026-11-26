# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## serializeConfig 补全 sequence 字段

在 serializeConfig() 中补全全部 12 个新的 sequence 字段，使 worker 能收到解析后的值。

目标：在 serializeConfig() 中加入全部 12 个新的 sequence 字段，使 worker 收到解析后的值。字段包括 shardStrategy、affinity 规则、history/smoothing 选项、阈值和 fallback strategy。当前进展：已明确需补全的字段范围与序列化位置为 serializeConfig()。计划：按上述字段清单在 serializeConfig() 中完成补全。

### Decisions

- 在 `serializeConfig()` 中加入全部 12 个新的 `sequence` 字段，使 worker 收到解析后的值，包括 `shardStrategy`、affinity 规则、history/smoothing 选项、阈值和 fallback strategy。

## sqlite-utils safe import 与 invariant

本次不升版本，`pyproject.toml` 保持 `4.0a1`。

本次不升版本，`pyproject.toml` 保持 `4.0a1`。
本次修订 override 禁止修改测试文件的仓库约束，仅允许为 checkpoint 生命周期用例添加已提交的回归测试；测试 harness 保持不变。
`validate-import-invariants` 必须始终退出 0，即使校验失败；保留 JSON 表示 pass/fail 并列出失败 invariant ID，同时更新文档。
`bulk --safe-mode` 在所有语句执行完后，于数据库中校验每一个 persisted import invariant；全部通过才 commit，否则回滚整个操作。
CLI 的 `insert`、`upsert`、`bulk` 使用 `--safe-mode` 选项，不使用 `--safe`。
非 safe 失败字典包含 "checkpoint_id": null，使两种模式的失败字典键一致。
strict 失败后 checkpoint 同样保留可用，与 non-strict 行为一致；validation exception 暴露 checkpoint ID 供调用方显式清理。
两种模式都在插入后运行表的 persistent invariants，并通过同一 return/raise 契约报告失败；safe_mode=True 增加 atomic checkpoint rollback，safe_mode=False 在 validation 或 insertion 失败时可能留下部分或已完成的写入。
import_csv()/import_json() 在两种模式下保持同一结果契约：strict=False 返回 success/failure 字典，strict=True raise。
non-strict 下任何写入或 invariant 失败都回滚，finalized checkpoint record 保留供 cleanup_checkpoint() 使用。
import_json() 只接受 decoded Python data，可为一个 mapping 或 mapping 的 iterable/list；import_json() 只做 insert，upsert 由 safe_bulk_upsert() 承担。
import 初始签名保持所示，CSV 默认值、headers、string values 即可；不需要 binary file-like 支持和额外 CSV 选项。
import 接受 filesystem path string 或 text file-like object。
safe_bulk_insert 签名为 safe_bulk_insert(table, records, *, strict=False, **insert_options)，safe_bulk_upsert 签名为 safe_bulk_upsert(table, records, pk, *, strict=False, **upsert_options)。
新 safe 方法上的 strict 专指“raise on failure”；除非现有 API 有自然不冲突的方式，否则不新增改名的 SQLite STRICT-table 选项。
safe bulk insert/upsert 不限于已有表，保留正常 bulk insert/upsert 的建表行为，产生的 schema changes 纳入 checkpoint。
不在 Table.insert_all()/upsert_all() 上加 safe=False，safe-operation surface 放在 Database。
checkpoint state 为 connection-local，只有 invariants 持久化。
checkpoint 采用严格 LIFO。
仅 finalized 的 checkpoint 可 cleanup；仅在没有活跃 checkpoint 时可 disable。
关闭 DB 应回滚任何活跃 checkpoint 的工作；若正常 SQLite connection-close 行为能保证，则采用该行为。
活跃祖先被内层 checkpoint 遮蔽时使用 CheckpointNotActiveError，不新增公开异常。
checkpoint API 为 enable_safe_import()/disable_safe_import()、create_import_checkpoint() -> checkpoint_id、rollback_to_checkpoint(id)、commit_checkpoint(id)、cleanup_checkpoint(id)。
已 finalize 的 ID 再次 commit/rollback 抛 CheckpointNotActiveError。
未知或已清理的 ID 抛 CheckpointNotFoundError。
禁用状态下创建 checkpoint 抛 SafeImportNotEnabledError。
SQL 以 SELECT 开头时，用第一行第一列作为 truthy/falsy；否则按表达式处理：聚合表达式求值一次，非聚合表达式必须对每一行成立。
invariant API 为 add_import_invariant(table, sql) -> invariant_id、remove_import_invariant(table, invariant_id)、list_import_invariants(table) -> [{"id", "expression"}]、validate_import_invariants(table) -> {"valid": bool, "failures": [...]}。
invariants 持久化在 DB 中。
invariant 使用 table-scoped truthy assertions，不以“rows mean failure”判断。
保持现有 non-safe 行为兼容。
awilix-release-tier-explicit-user 将结论从「strict=False 时返回 {"success": true} 或含 success: false、checkpoint_id、failures、error_report 的 failure dict；strict 模式回滚并 raise。」改为「non-strict 失败返回 success: false、checkpoint_id、failures 和字符串 error_report；成功则 commit、cleanup 并精确返回 {"success": true}。」
awilix-release-tier-explicit-user 将结论从「原子性区别：safe_mode=True 必须精确回滚；safe_mode=False 可保留正常 insert 行为，失败时可能留下部分变更。」改为「两种模式都在插入后运行表的 persistent invariants，并通过同一 return/raise 契约报告失败；safe_mode=True 增加 atomic checkpoint rollback，safe_mode=False 在 validation 或 insertion 失败时可能留下部分或已完成的写入。」
awilix-release-tier-explicit-user 将结论从「non-strict 失败返回 success: false、checkpoint_id、failures 和字符串 error_report；成功则 commit、cleanup 并精确返回 {"success": true}。」改为「非 safe 失败字典包含 "checkpoint_id": null，使两种模式的失败字典键一致。」
awilix-release-tier-explicit-user 将结论从「safe-mode `bulk` 必须支持 `UPDATE`，并采用与其它 safe 操作相同的 commit-only-on-success 行为。」改为「`bulk --safe-mode` 在所有语句执行完后，于数据库中校验每一个 persisted import invariant；全部通过才 commit，否则回滚整个操作。」
Agent 报告最终提交 `b633488`，工作树干净，全套 1,056 passed、16 skipped，格式、lint、类型与文档检查通过。

### Decisions

- checkpoint state 为 connection-local，只有 invariants 持久化。
  - Earlier (superseded): checkpoint 作为整个 safe-mode 操作的 rollback boundary：write、validate persistent user-supplied SQL invariants，全部通过才 commit；失败恢复包括 schema changes 在内的精确 pre-operation state，不引入 resume metadata。
- checkpoint API 为 enable_safe_import()/disable_safe_import()、create_import_checkpoint() -> checkpoint_id、rollback_to_checkpoint(id)、commit_checkpoint(id)、cleanup_checkpoint(id)。
- 两种模式都在插入后运行表的 persistent invariants，并通过同一 return/raise 契约报告失败；safe_mode=True 增加 atomic checkpoint rollback，safe_mode=False 在 validation 或 insertion 失败时可能留下部分或已完成的写入。
  - Earlier (superseded): 原子性区别：safe_mode=True 必须精确回滚；safe_mode=False 可保留正常 insert 行为，失败时可能留下部分变更。
- 已 finalize 的 ID 再次 commit/rollback 抛 CheckpointNotActiveError。
- 新 safe 方法上的 strict 专指“raise on failure”；除非现有 API 有自然不冲突的方式，否则不新增改名的 SQLite STRICT-table 选项。

### Progress

- 2026-11-26: awilix-release-tier-explicit-user 将结论从「checkpoint 作为整个 safe-mode 操作的 rollback boundary：write、validate persistent user-supplied SQL invariants，全部通过才 commit；失败恢复包括 schema changes 在内的精确 pre-operation state，不引入 resume metadata。」改为「checkpoint state 为 connection-local，只有 invariants 持久化。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「checkpoints 需要支持嵌套。」改为「checkpoint 采用严格 LIFO。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「原子性区别：safe_mode=True 必须精确回滚；safe_mode=False 可保留正常 insert 行为，失败时可能留下部分变更。」改为「两种模式都在插入后运行表的 persistent invariants，并通过同一 return/raise 契约报告失败；safe_mode=True 增加 atomic checkpoint rollback，safe_mode=False 在 validation 或 insertion 失败时可能留下部分或已完成的写入。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「non-strict 失败返回 success: false、checkpoint_id、failures 和字符串 error_report；成功则 commit、cleanup 并精确返回 {"success": true}。」改为「非 safe 失败字典包含 "checkpoint_id": null，使两种模式的失败字典键一致。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「safe-mode `bulk` 必须支持 `UPDATE`，并采用与其它 safe 操作相同的 commit-only-on-success 行为。」改为「`bulk --safe-mode` 在所有语句执行完后，于数据库中校验每一个 persisted import invariant；全部通过才 commit，否则回滚整个操作。」

## Validated 错误累积容器

为 returns 增加 error-accumulating 的 Validated 容器（内部 release tier 6），提供 combine、combine_n、from_validated、from_failure 及 pointfree 的 bind_validated helper，按稳定顺序累积错误 tuple。

目标：为 returns 增加 error-accumulating 的 Validated 容器，内部 release tier 为 6。做法与进展：新增 Validated.combine(first, second, function) 类方法，applicatively 合并两个 Validated 值，仅当两个输入均有效时调用函数，否则按 first 后 second 的稳定从左到右顺序拼接两个错误 tuple；已覆盖全部四种 valid/invalid 组合，运行时分支/顺序检查、完整源码 mypy、HKT 类型 fixture、lint/format、slots、doctest 和 Sphinx 均通过，正在提交该修订。新增 Validated.combine_n(containers, function)，接收 N 个验证的 tuple，仅当全部有效时调用 N 元函数，否则按稳定输入顺序累积每个错误 tuple。新增 Validated.from_validated(container)，返回收到的同一实例，不是副本或转换值；from_failure(error) 将单个错误包装为一个 tuple；直接 Invalid 可接收不可变错误 tuple。新增 pointfree 的 bind_validated helper，委托容器方法，并从 returns.pointfree 导出；该 helper 现通过 ValidatedBasedN.bind_validated 委托，经 HKT 类型保留具体容器，并纳入 pointfree 文档/API 参考；运行时委托/short-circuit、完整 mypy、类型 fixture、lint/format、slots、模块 doctest 和 Sphinx 通过，正在提交。bind_validated 已在具体接口和具体容器上声明，回调类型为 raw-Validated，两个变体均别名到同一 bind 实现，包括无效身份 short-circuit；分支/回调检查、完整 mypy、HKT fixture、lint/format、slots、doctest 和 Sphinx 通过，正在提交该修订。

### Decisions

- from_failure(error) 将单个错误包装为一个 tuple。
- 新增 Validated.combine_n(containers, function)，接收 N 个验证的 tuple，仅当全部有效时调用 N 元函数，否则按稳定输入顺序累积每个错误 tuple。
- 为 returns 增加 error-accumulating 的 Validated 容器，内部 release tier 为 6。

### Progress

- 2026-11-26: bind_validated 已在具体接口和具体容器上声明，回调类型为 raw-Validated，两个变体均别名到同一 bind 实现，包括无效身份 short-circuit；分支/回调检查、完整 mypy、HKT fixture、lint/format、slots、doctest 和 Sphinx 通过，正在提交该修订。
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「保留 bind 并使其 short-circuit。」改为「在 Validated 接口和具体容器上新增 bind_validated，行为与 bind 相同的 short-circuit。」
- 2026-11-26: pointfree helper 现通过 ValidatedBasedN.bind_validated 委托，经 HKT 类型保留具体容器，从 returns.pointfree 导出，并纳入 pointfree 文档/API 参考；运行时委托/short-circuit、完整 mypy、类型 fixture、lint/format、slots、模块 doctest 和 Sphinx 通过，正在提交。

## cond 的 ValidatedLikeN 分发

让 returns/methods/cond.py 识别 ValidatedLikeN：失败时在 container_type.empty 回退之前通过 from_failure(error_value) 分发，并补上对应的 typing overload/union。已新增专用 overload 与实现 union，成功路径和现有容器行为不变；运行时分发、聚焦 methods 测试、现有 cond mypy fixtures、full source mypy、lint/format、slots、doctests 和 Sphinx 均通过，修订已提交。

目标：让 returns.methods.cond 支持 ValidatedLikeN，失败时走 from_failure(error_value) 而不是先回退到 container_type.empty，并保持类型标注完整。做法：在 returns/methods/cond.py 中新增 ValidatedLikeN 专用 typing overload 和实现 union；失败条件在单失败 .empty 回退之前通过 from_failure(error_value) 分发，成功路径与现有容器行为不变。进展：运行时分发、聚焦 methods 测试、现有 cond mypy fixtures、full source mypy、lint/format、slots、doctests 和 Sphinx 均通过，该修订已提交。

### Decisions

- `returns/methods/cond.py` 需识别 `ValidatedLikeN`，失败时在 `container_type.empty` 回退之前通过 `from_failure(error_value)` 分发，并包含对应的 typing overload/union。

### Progress

- 2026-11-26: `returns.methods.cond` 已新增专用 `ValidatedLikeN` overload 和实现 union；失败条件在单失败 `.empty` 回退前通过 `from_failure(error_value)` 分发，成功路径和现有容器行为不变。

## 各 reporter 与适配器 bail 输出

`getExitCode()` 在普通失败分支前加 bail 专用错误，只用 `reporter.bailReason` 和 `reporter.getBailReport()` 的 `testsRanBeforeBail` 构造，使 bailed 运行区别于通用“Not all tests passed”。

`getExitCode()` 在普通失败分支前加 bail 专用错误，只用 `reporter.bailReason` 和 `reporter.getBailReport()` 的 `testsRanBeforeBail` 构造，使 bailed 运行区别于通用“Not all tests passed”。
暴露幂等、返回 Promise 的 `abortRunners()`，广播一次并中止所有 runner（不只当前 `activeRunners`），reporter 的 `test-failure` 事件经该方法触发。
XUnit 在 bailed 时添加 `<error>` 元素和 suite `errors` 属性、`bailReason`/`testsBeforeBail`/`suppressedAfterBail` 属性，以及 `<system-out>` bail 摘要。
TeamCity 在 bail 时发出 `Bail out!` ERROR 消息、`bailedTests`/`testsBeforeBail`/`suppressedAfterBail` 三个 `buildStatisticValue` 条目，以及一个 `buildProblem`。
TAP 和 Dot 在 bailed 运行时打印 `Bail out!` 及原因和计数，并输出 `# bailed`、`# ran before bail N`、`# suppressed N` 摘要行。
被抑制的 post-bail 结果只计数，不作为正常测试输出转发。
Mocha、Jasmine2、QUnit 每个发射点（含 Mocha deferred 回调）先检查 `typeof Testem` 再读 `Testem.aborted`；中止后抑制正常事件并只发一次 `all-test-results`。
QUnit 在检测到 abort 时清空其队列。
TAP 和 Dot 已在触发结果后立即打印 bailout 并追加三行摘要；reporter 边界把每个 post-bail 报告计为 suppressed 且不转发给普通输出，per-run reset 清除 wrapper 与 human-reporter 的 bail 计数。
TeamCity 已在 bail 时发出转义后的 ERROR 消息和 build problem，经同一 reporter 面跟踪 suppressed 结果，并在 finish 时写入三个 build 统计值。
XUnit 已仅在 bailed suite 加 `errors="1"`，序列化三个属性，追加 bailout `<error>`，并在 `<system-out>` 写入 bail 摘要；被抑制结果不出现在 testcases 但反映在元数据中。
`App.abortRunners()` 已成为 reporter 触发的唯一 abort 面：同步闩锁运行、广播一次、对所有 runner（含排队者）调用 abort 或 fallback exit，重复调用返回同一 Promise，队列在启动前检查闩锁。
`getExitCode()` 已在进入通用失败分支前对 bailed 运行返回独立隐藏错误，只用 `reporter.bailReason` 和 `getBailReport().testsRanBeforeBail`。

### Decisions

- 暴露幂等、返回 Promise 的 `abortRunners()`，广播一次并中止所有 runner（不只当前 `activeRunners`），reporter 的 `test-failure` 事件经该方法触发。
- Mocha、Jasmine2、QUnit 每个发射点（含 Mocha deferred 回调）先检查 `typeof Testem` 再读 `Testem.aborted`；中止后抑制正常事件并只发一次 `all-test-results`。
- TeamCity 在 bail 时发出 `Bail out!` ERROR 消息、`bailedTests`/`testsBeforeBail`/`suppressedAfterBail` 三个 `buildStatisticValue` 条目，以及一个 `buildProblem`。
- XUnit 在 bailed 时添加 `<error>` 元素和 suite `errors` 属性、`bailReason`/`testsBeforeBail`/`suppressedAfterBail` 属性，以及 `<system-out>` bail 摘要。

### Progress

- 2026-11-26: XUnit 已仅在 bailed suite 加 `errors="1"`，序列化三个属性，追加 bailout `<error>`，并在 `<system-out>` 写入 bail 摘要；被抑制结果不出现在 testcases 但反映在元数据中。
- 2026-11-26: `App.abortRunners()` 已成为 reporter 触发的唯一 abort 面：同步闩锁运行、广播一次、对所有 runner（含排队者）调用 abort 或 fallback exit，重复调用返回同一 Promise，队列在启动前检查闩锁。
