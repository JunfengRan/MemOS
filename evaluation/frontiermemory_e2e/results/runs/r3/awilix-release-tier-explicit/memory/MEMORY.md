# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## worker 配置序列化补全

在 `serializeConfig()` 中补全 worker 配置序列化，加入全部 12 个新的 `sequence` 字段，使 worker 收到解析后的值。

目标：让 worker 收到解析后的 `sequence` 配置值。做法：在 `serializeConfig()` 中加入全部 12 个新的 `sequence` 字段，包括 `shardStrategy`、affinity 规则、history/smoothing 选项、阈值和 fallback strategy。进展：上述字段已纳入序列化范围。计划：无。

### Decisions

- 在 `serializeConfig()` 中加入全部 12 个新的 `sequence` 字段，使 worker 收到解析后的值，包括 `shardStrategy`、affinity 规则、history/smoothing 选项、阈值和 fallback strategy。

## App.abortRunners 幂等中止接口

目标：把 `abortRunners()` 做成幂等、返回 Promise 的 abort 路径，只广播一次并中止所有 runner（含排队中的），而不只是当前 `activeRunners` 集合。

做法：`App.abortRunners()` 成为 reporter 触发的唯一 abort 接口。reporter 的 `test-failure` 事件通过 `abortRunners()` 方法触发。实现要点：同步锁存运行；只广播一次；对每个 runner（含排队中的）调用 abort 或 fallback exit；重复调用返回同一 Promise；队列启动前检查锁存。进展：上述行为已实现并生效，`abortRunners()` 已取代其他 abort 入口，成为 reporter 触发的唯一接口。

### Decisions

- reporter 的 `test-failure` 事件通过 `abortRunners()` 方法触发。
- `abortRunners()` 作为幂等、返回 Promise 的 abort 路径：只广播一次并中止所有 runner，而不只是当前 `activeRunners` 集合。

### Progress

- 2026-11-26: `App.abortRunners()` 成为 reporter 触发的唯一 abort 接口：同步锁存运行、只广播一次、对每个 runner（含排队中的）调用 abort 或 fallback exit，重复调用返回同一 Promise，队列启动前检查锁存。

## 浏览器适配器 abort 守卫

为 Mocha、Jasmine2、QUnit 三个适配器加入 abort 感知的 emission 守卫：abort 后抑制正常事件并只发出一次 all-test-results，Testem 缺失时安全。

做法：在 Mocha、Jasmine2、QUnit 每个 emission 点（含 Mocha 的 deferred callbacks）读取 Testem.aborted 前先检查 typeof Testem，保证 Testem 缺失时安全；Mocha 在 scheduled callbacks 内重新检查 abort 状态；QUnit 在检测到 abort 时清空其 pending queue。进展：三个适配器均已加入 abort 感知的 emission 守卫，abort 后抑制正常事件并只发出一次 all-test-results；现有 Mocha 适配器测试与三个适配器的直接 abort 模拟均通过。

### Decisions

- Mocha、Jasmine2、QUnit 每个 emission 点（含 Mocha 的 deferred callbacks）在读取 `Testem.aborted` 前先检查 `typeof Testem`。
- 一旦 aborted，适配器抑制正常事件并只发出一次 `all-test-results`。

### Progress

- 2026-11-26: Mocha、Jasmine2、QUnit 三个适配器已加 abort 感知的 emission 守卫，`Testem` 缺失时安全，abort 后抑制正常事件并发出单次完成信号；Mocha 在 scheduled callbacks 内重新检查，QUnit 在检测到 abort 时清空 pending queue。

## Validated 容器组合方法

为 returns 增加 error-accumulating 的 Validated 容器（内部 release tier 为 6），提供 combine、combine_n、from_validated、from_failure 等组合方法，并新增 pointfree 的 bind_validated helper，从 returns.pointfree 导出。

新增 Validated.combine(first, second, function) 类方法，applicatively 合并两个 Validated 值，仅当两个输入均有效时调用函数，否则按稳定从左到右顺序拼接两个错误 tuple；已覆盖全部四种 valid/invalid 组合，运行时分支/顺序检查、完整源码 mypy、HKT 类型 fixture、lint/format、slots、doctest 和 Sphinx 均通过，正在提交该修订。新增 Validated.combine_n(containers, function)，接收 N 个验证的 tuple，仅当全部有效时调用 N 元函数，否则按稳定输入顺序累积每个错误 tuple。新增 Validated.from_validated(container)，返回收到的同一实例，不是副本或转换值；直接 Invalid 可接收不可变错误 tuple；from_failure(error) 将单个错误包装为一个 tuple。bind_validated 在 Validated 接口和具体容器上声明，回调类型为 raw-Validated，两个变体均别名到同一 bind 实现，包括 invalid 身份 short-circuit；分支/回调检查、完整 mypy、HKT fixture、lint/format、slots、doctest 和 Sphinx 通过，正在提交该修订。新增 pointfree 的 bind_validated helper，通过 ValidatedBasedN.bind_validated 委托容器方法，经 HKT 类型保留具体容器，从 returns.pointfree 导出，并纳入 pointfree 文档/API 参考；运行时委托/short-circuit、完整 mypy、类型 fixture、lint/format、slots、模块 doctest 和 Sphinx 通过，正在提交。

### Decisions

- from_failure(error) 将单个错误包装为一个 tuple。
- 新增 Validated.combine_n(containers, function)，接收 N 个验证的 tuple，仅当全部有效时调用 N 元函数，否则按稳定输入顺序累积每个错误 tuple。
- 为 returns 增加 error-accumulating 的 Validated 容器，内部 release tier 为 6。

### Progress

- 2026-11-26: bind_validated 已在具体接口和具体容器上声明，回调类型为 raw-Validated，两个变体均别名到同一 bind 实现，包括 invalid 身份 short-circuit；分支/回调检查、完整 mypy、HKT fixture、lint/format、slots、doctest 和 Sphinx 通过，正在提交该修订。
- 2026-11-26: awilix-release-tier-explicit-user 将结论从「保留 bind 并使其 short-circuit。」改为「在 Validated 接口和具体容器上新增 bind_validated，行为与 bind 相同的 short-circuit。」
- 2026-11-26: pointfree helper 已通过 ValidatedBasedN.bind_validated 委托，经 HKT 类型保留具体容器，从 returns.pointfree 导出，并纳入 pointfree 文档/API 参考；运行时委托/short-circuit、完整 mypy、类型 fixture、lint/format、slots、模块 doctest 和 Sphinx 通过，正在提交。

## CLI safe-mode 参数与 bulk 语义

明确 CLI 的 insert、upsert、bulk 使用 --safe-mode 选项（非 --safe），并修正 bulk 的 safe-mode 语义：所有语句执行完后在数据库中校验每个 persisted import invariant，全部通过才提交，否则回滚整个操作。

目标：统一 CLI safe-mode 参数命名，并确定 bulk 在 safe-mode 下的提交语义。做法与结论：CLI 的 insert、upsert、bulk 使用 --safe-mode 选项，不使用 --safe。bulk --safe-mode 在所有语句执行完后，于数据库中校验每一个 persisted import invariant；全部通过才提交，否则回滚整个操作，原因是从任意 SQL 猜测目标表不可靠。进展：awilix-release-tier-explicit-user 已将结论从「safe-mode 的 bulk 必须支持 UPDATE，并采用仅在成功时提交的行为」改为上述校验后提交/回滚的语义。计划：无额外安排。

### Decisions

- `bulk --safe-mode` 在所有语句执行完后，于数据库中校验每一个 persisted import invariant；全部通过才提交，否则回滚整个操作，因为从任意 SQL 猜测目标表不可靠。
  - Earlier (superseded): safe-mode 的 `bulk` 必须支持 `UPDATE`，并采用仅在成功时提交的行为。

### Progress

- 2026-11-26: awilix-release-tier-explicit-user 将结论从「safe-mode 的 `bulk` 必须支持 `UPDATE`，并采用仅在成功时提交的行为。」改为「`bulk --safe-mode` 在所有语句执行完后，于数据库中校验每一个 persisted import invariant；全部通过才提交，否则回滚整个操作，因为从任意 SQL 猜测目标表不可靠。」
