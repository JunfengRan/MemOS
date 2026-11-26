# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## worker 配置序列化补全

在 `serializeConfig()` 中补全 worker 配置序列化：加入全部 12 个新的 `sequence` 字段，使 worker 收到已解析的值。

目标：让 worker 收到已解析的 sequence 配置，而不是缺失或未解析的值。做法：在 `serializeConfig()` 中加入全部 12 个新的 `sequence` 字段，覆盖 `shardStrategy`、affinity 规则、history/smoothing 选项、阈值和 fallback strategy。进展：上述字段已纳入序列化范围，worker 侧可获取这些已解析的值。计划：无。

### Decisions

- 在 `serializeConfig()` 中加入全部 12 个新的 `sequence` 字段，使 worker 收到已解析的值，包括 `shardStrategy`、affinity 规则、history/smoothing 选项、阈值和 fallback strategy。

## sqlite-utils safe import 与 checkpoint

为 sqlite-utils 增加 safe import 与 checkpoint 能力：Database 层提供持久化 import invariant 的增删查与校验，import_csv()/import_json()/safe_bulk_upsert() 在插入后统一校验 invariant，safe_mode=True 额外做 atomic checkpoint rollback；CLI 新增 enable-safe-import、disable-safe-import 与 --safe-mode。

目标：在 sqlite-utils 中引入 safe import 与 checkpoint 生命周期，同时保持现有 non-safe 行为兼容。本次不升版本，pyproject.toml 保持 4.0a1；内部 release tier 定为 2。

Invariant API：add_import_invariant(table, sql) -> invariant_id、remove_import_invariant(table, invariant_id)、list_import_invariants(table) -> [{"id", "expression"}]、validate_import_invariants(table) -> {"valid": bool, "failures": [...]}。invariant 为 table-scoped truthy assertion，而非“rows mean failure”。SQL 以 SELECT 开头时取首行首列作 truthy/falsy；否则按表达式处理，aggregate expressions 只求值一次，non-aggregate expressions 必须对每行成立。invariants 持久化到 DB；checkpoint state 为 connection-local。

CLI：新增 enable-safe-import 与 disable-safe-import 命令，完成注册与文档；insert、upsert、bulk 使用 --safe-mode（不用 --safe）。bulk --safe-mode 在所有语句执行完后校验数据库中每一条 persisted import invariant，全部通过才 commit，否则回滚整个操作。validate-import-invariants 必须始终 exit 0，即使校验失败；JSON 仍表示 pass/fail 并列出失败 invariant ID，文档同步更新。

Python API：import_csv()/import_json() 在两种模式下保持同一结果契约：strict=False 返回 success/failure 字典，strict=True 抛异常。两种模式都在插入后运行表的 persistent invariants，并通过同一 return/raise 契约报告失败；safe_mode=True 额外做 atomic checkpoint rollback，safe_mode=False 在 validation 或 insertion 失败时可能留下部分或已完成的写入。non-strict 下任何 write 或 invariant failure 都回滚，finalized checkpoint record 保留供 cleanup_checkpoint() 使用；non-safe 失败字典包含 "checkpoint_id": null，使两种模式的失败字典键一致。strict 失败后 checkpoint 同样保留，与 non-strict 行为一致；validation exception 暴露 checkpoint ID 供调用方显式清理。import_json() 只接受 decoded Python data（一个 mapping 或 mapping 的 iterable/list），只做 insert，upsert 由 safe_bulk_upsert() 承担。import source 接受 filesystem path string 或 text file-like object；初始签名保持 CSV defaults、headers、string values，不需要 binary file-like 与额外 CSV options。strict 专指 raise on failure，不新增改名的 SQLite STRICT-table 选项；不在 Table.insert_all()/upsert_all() 上加 safe=False，safe-operation surface 放在 Database。

Checkpoint 规则：严格 LIFO；active ancestor 被 inner checkpoint 遮蔽时使用 CheckpointNotActiveError，不新增 public exception；仅 finalized checkpoint 可 cleanup；仅无 active checkpoints 时可 disable；关闭 DB 应回滚 active checkpoint work，使用正常 SQLite connection-close 行为。

测试：本次修订覆盖“不得修改测试文件”的仓库限制，仅限新增 checkpoint 生命周期回归测试，测试 harness 不变。

进展：Agent 报告最终提交 b633488，工作树干净，全套 1,056 passed / 16 skipped，格式、lint、类型与文档检查通过。

### Decisions

- checkpoint state 为 connection-local，仅 invariants 持久化。
  - Earlier (superseded): checkpoint 作为整个 safe-mode 操作的 rollback boundary：write、validate persistent user-supplied SQL invariants，全部通过才 commit；失败恢复包括 schema changes 在内的精确 pre-operation state，不引入 resume metadata。
- active ancestor 被 inner checkpoint 遮蔽时使用 CheckpointNotActiveError，不新增 public exception。
  - Earlier (superseded): disabled 时创建 checkpoint 抛 SafeImportNotEnabledError；已 finalize 的 ID 再次 commit/rollback 抛 CheckpointNotActiveError；未知或已清理 ID 抛 CheckpointNotFoundError。
- 两种模式都在插入后运行表的 persistent invariants，并通过同一 return/raise 契约报告失败；safe_mode=True 额外做 atomic checkpoint rollback，safe_mode=False 在 validation 或 insertion 失败时可能留下部分或已完成的写入。
  - Earlier (superseded): 原子性区别：safe_mode=True 必须精确回滚；safe_mode=False 可保留正常 insert 行为，失败时可能留下部分更改。
- 关闭 DB 应回滚 active checkpoint work，使用正常 SQLite connection-close 行为。
- non-strict 下任何 write 或 invariant failure 都回滚，finalized checkpoint record 保留供 cleanup_checkpoint() 使用。
  - Earlier (superseded): strict=False 时返回 {"success": true} 或含 success: false、checkpoint_id、failures、error_report 的 failure dict；strict 模式回滚并 raise。

### Progress

- 2026-11-26: awilix-release-tier-explicit-user 将结论从「checkpoint 作为整个 safe-mode 操作的 rollback boundary：write、validate persistent user-supplied SQL invariants，全部通过才 commit；失败恢复包括 schema changes 在内的精确 pre-operation state，不引入 resume metadata。」改为「checkpoint state 为 connection-local，仅 invariants 持久化。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「disabled 时创建 checkpoint 抛 SafeImportNotEnabledError；已 finalize 的 ID 再次 commit/rollback 抛 CheckpointNotActiveError；未知或已清理 ID 抛 CheckpointNotFoundError。」改为「active ancestor 被 inner checkpoint 遮蔽时使用 CheckpointNotActiveError，不新增 public exception。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「checkpoint API 为 enable_safe_import()/disable_safe_import()、create_import_checkpoint() -> checkpoint_id、rollback_to_checkpoint(id)、commit_checkpoint(id)、cleanup_checkpoint(id)，并支持 nesting。」改为「checkpoint 严格 LIFO。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「原子性区别：safe_mode=True 必须精确回滚；safe_mode=False 可保留正常 insert 行为，失败时可能留下部分更改。」改为「两种模式都在插入后运行表的 persistent invariants，并通过同一 return/raise 契约报告失败；safe_mode=True 额外做 atomic checkpoint rollback，safe_mode=False 在 validation 或 insertion 失败时可能留下部分或已完成的写入。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「non-strict 失败返回 success: false、checkpoint_id、failures 和字符串 error_report；成功则 commit、cleanup 并精确返回 {"success": true}。」改为「non-safe 失败字典包含 "checkpoint_id": null，使两种模式的失败字典键一致。」

## duration-aware sharding 策略

`sequence.durationFallbackStrategy: 'hash' | 'equal-split'` 默认 `'hash'`。

`sequence.durationFallbackStrategy: 'hash' | 'equal-split'` 默认 `'hash'`。
`sequence.balanceShardsByTime: boolean` 默认 `false`。
`sequence.durationHistoryPath: string` 默认 `'duration-history.json'`。
`sequence.durationSmoothing: 'latest' | 'average' | 'p95' | 'median'` 默认 `'latest'`。
`sequence.durationHistoryTTL: number` 默认 `0`。
`sequence.isolateSlowThreshold: number` 默认 `0`。
`sequence.recordFileDurations: boolean` 默认 `false`。
`sequence.durationHistoryMaxRuns: integer` 默认 `1`。
`sequence.rebalanceThreshold: number` 默认 `0`。
`sequence.durationBasedSorting: boolean` 默认 `false`。
LPT 严格按总时长，负载相等时选最低分片索引，不加文件数决胜；duration-0 未知文件可全部落在 shard 0。
新增 `sequence.shardAffinityRules: Array<{ pattern: string; shardIndex: number }>`：每条规则一个 picomatch glob，匹配相对项目根、斜杠归一化路径；`shardIndex` 为零基且必须为 ≥ 0 的整数；首个匹配生效。
`round-robin` 按 duration 降序、同值按 path 升序排序；使用从 0 开始的 bouncing shard pointer，在每个边界钳制并反转，使边界分片连续获得两个文件。
配置项为 `sequence.shardStrategy: 'hash' | 'time' | 'round-robin' | 'affinity'`，默认 `'hash'`；不暴露 `'count' | 'duration'`，duration balancing 对应 `'time'`。
awilix-release-tier-explicit-user 将结论从「`affinity` 以首个匹配的 picomatch glob 为准，将零基 `shardIndex` 钳制到最后一个分片，再对未匹配文件做 LPT 放置并计入 affinity 负载；无任何规则匹配时回退 `time`。」改为「新增 `sequence.shardAffinityRules: Array<{ pattern: string; shardIndex: number }>`：每条规则一个 picomatch glob，匹配相对项目根、斜杠归一化路径；`shardIndex` 为零基且必须为 ≥ 0 的整数；首个匹配生效。」
awilix-release-tier-explicit-user 将结论从「time 模式使用 greedy longest-first 放入最轻分片，无历史文件按 duration 0 处理。」改为「LPT 严格按总时长，负载相等时选最低分片索引，不加文件数决胜；duration-0 未知文件可全部落在 shard 0。」
Agent 将已批准的计划保存到 `/tmp/plan.md`，未改动仓库文件。

### Decisions

- 配置项为 `sequence.shardStrategy: 'hash' | 'time' | 'round-robin' | 'affinity'`，默认 `'hash'`；不暴露 `'count' | 'duration'`，duration balancing 对应 `'time'`。
- `sequence.durationBasedSorting: boolean` 默认 `false`。
- `sequence.rebalanceThreshold: number` 默认 `0`。
- `sequence.isolateSlowThreshold: number` 默认 `0`。
- `sequence.balanceShardsByTime: boolean` 默认 `false`。

### Progress

- 2026-11-26: awilix-release-tier-explicit-user 将结论从「`affinity` 以首个匹配的 picomatch glob 为准，将零基 `shardIndex` 钳制到最后一个分片，再对未匹配文件做 LPT 放置并计入 affinity 负载；无任何规则匹配时回退 `time`。」改为「新增 `sequence.shardAffinityRules: Array<{ pattern: string; shardIndex: number }>`：每条规则一个 picomatch glob，匹配相对项目根、斜杠归一化路径；`shardIndex` 为零基且必须为 ≥ 0 的整数；首个匹配生效。」
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「time 模式使用 greedy longest-first 放入最轻分片，无历史文件按 duration 0 处理。」改为「LPT 严格按总时长，负载相等时选最低分片索引，不加文件数决胜；duration-0 未知文件可全部落在 shard 0。」

## cond 的 ValidatedLikeN 集成

为 returns.methods.cond 增加 ValidatedLikeN 支持：识别该类型并在失败时于 container_type.empty 回退之前通过 from_failure(error_value) 分发，同时补充 typing overload/union。运行时分发、methods 测试、cond mypy fixtures、full source mypy、lint/format、slots、doctests 与 Sphinx 均通过，修订已提交。

目标：让 returns/methods/cond.py 识别 ValidatedLikeN，失败时在 container_type.empty 回退之前通过 from_failure(error_value) 分发，并包含对应的 typing overload/union。做法：在 cond 中新增专用 ValidatedLikeN overload 与实现 union；失败条件在单失败 .empty 回退之前经 from_failure(error_value) 分发，成功路径与现有容器行为保持不变。进展：运行时分发、聚焦的 methods 测试、现有 cond mypy fixtures、full source mypy、lint/format、slots、doctests 和 Sphinx 均通过，该修订已提交。计划：事实材料未列出后续安排。

### Decisions

- `returns/methods/cond.py` 需识别 `ValidatedLikeN`，失败时在 `container_type.empty` 回退之前通过 `from_failure(error_value)` 分发，并包含对应的 typing overload/union。

### Progress

- 2026-11-26: `returns.methods.cond` 已新增专用 `ValidatedLikeN` overload 和实现 union；失败条件在单失败 `.empty` 回退之前通过 `from_failure(error_value)` 分发，成功路径和现有容器行为不变。

## Validated 容器与组合方法

新增 pointfree 的 bind_validated helper，委托给容器方法，并从 returns.pointfree 导出。

新增 pointfree 的 bind_validated helper，委托给容器方法，并从 returns.pointfree 导出。
新增 Validated.combine_n(containers, function)，接收 N 个验证的 tuple，仅当全部有效时调用 N 元函数，否则按稳定输入顺序累积每个错误 tuple。
新增 Validated.combine(first, second, function) 类方法，applicatively 合并两个 Validated 值，按稳定从左到右顺序累积两个错误 tuple。
新增 Validated.from_validated(container)，返回收到的同一实例，不是副本或转换值。
直接 Invalid 可接收不可变错误 tuple。
保留 bind 并使其 short-circuit。
from_failure(error) 将单个错误包装为一个 tuple。
为 returns 增加 error-accumulating 的 Validated 容器，内部 release tier 为 6。
已实现 Validated.from_validated(container) 的 identity 转换，在 specific interface 中标注类型并写入文档；Valid 与 Invalid 的 identity 检查、full source mypy、专用类型 fixture、lint/format、doctest、Sphinx -W 均通过，并提交该反馈修订。
Validated.combine 已覆盖全部四种 valid/invalid 组合，仅当两个输入均有效时调用函数，并按 first-then-second 顺序拼接两个 invalid tuple；运行时分支/顺序检查、full source mypy、HKT typing fixture、lint/format、slots、doctest、Sphinx 均通过，并提交该修订。
bind_validated 已在 specific interface 和具体容器上声明，回调类型为 raw-Validated，两个变体均别名到同一 bind 实现，包含 invalid identity short-circuit；分支/回调检查、full mypy、HKT fixture、lint/format、slots、doctest、Sphinx 均通过，并提交该修订。
pointfree helper 已通过 ValidatedBasedN.bind_validated 委托，经 HKT typing 保留具体容器，从 returns.pointfree 导出，并纳入 pointfree docs/API reference；运行时委托/short-circuit、full mypy、typing fixture、lint/format、slots、module doctest、Sphinx 均通过，并提交。
awilix-release-tier-explicit-user 将结论从「在 Validated 接口和具体容器上新增 bind_validated，行为与 bind 相同的 short-circuit。」改为「新增 pointfree 的 bind_validated helper，委托给容器方法，并从 returns.pointfree 导出。」

### Decisions

- from_failure(error) 将单个错误包装为一个 tuple。
- 新增 Validated.combine_n(containers, function)，接收 N 个验证的 tuple，仅当全部有效时调用 N 元函数，否则按稳定输入顺序累积每个错误 tuple。
- 为 returns 增加 error-accumulating 的 Validated 容器，内部 release tier 为 6。

### Progress

- 2026-11-26: 已实现 Validated.from_validated(container) 的 identity 转换，在 specific interface 中标注类型并写入文档；Valid 与 Invalid 的 identity 检查、full source mypy、专用类型 fixture、lint/format、doctest、Sphinx -W 均通过，并提交该反馈修订。
- 2026-11-26: bind_validated 已在 specific interface 和具体容器上声明，回调类型为 raw-Validated，两个变体均别名到同一 bind 实现，包含 invalid identity short-circuit；分支/回调检查、full mypy、HKT fixture、lint/format、slots、doctest、Sphinx 均通过，并提交该修订。
- 2026-11-26: pointfree helper 已通过 ValidatedBasedN.bind_validated 委托，经 HKT typing 保留具体容器，从 returns.pointfree 导出，并纳入 pointfree docs/API reference；运行时委托/short-circuit、full mypy、typing fixture、lint/format、slots、module doctest、Sphinx 均通过，并提交。
