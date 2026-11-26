# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## fetch 熔断器请求选项

为 fetch 客户端加入按 origin 的熔断器请求选项，成员已批准发布（Ship it）。实现、文档与 17 个无网络 Vitest 用例已提交，完整套件 45/45 通过，构建与 lint 通过，工作树干净。

目标：为 fetch 客户端提供 `circuitBreaker` 请求选项，按 origin 维护熔断状态。API 形状为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`。`circuitBreaker: true` 默认 `threshold: 5`、`cooldown: 30000`、`halfOpenMaxRequests: 1`、`failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。

语义：fetch 拒绝计为熔断失败，包括调用方 signal 产生的 `AbortError`，不把调用方中止特殊处理为中性，并删除 README 中“调用方中止不改变熔断健康”的表述（提交 `19c26a4`）。响应正常拒绝但状态不在 `failureStatusCodes` 中（如 404）时对熔断中性：不增加失败，也不重置连续失败或关闭 half-open 熔断。body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入熔断失败。`.create()` 派生客户端与父级共享同一份按 origin 的熔断状态；独立 `createFetch(...)` 实例之间可有各自独立的映射。

测试：提交无网络的 Vitest 覆盖，仅使用注入/模拟 fetch，放在常规测试位置（提交 `165c49a`）。17 个熔断测试全部使用注入 fetch 模拟和假定时器；验证时只禁用 onRequestError 钩子，分别检查快速失败与钩子行为。

进展：实现、文档和 17 个无网络 Vitest 用例已通过 `165c49a` 发布；`pnpm test` 45/45 通过，`pnpm build` 通过，lint 通过，工作树干净。

### Decisions

- `circuitBreaker` 请求选项的 API 形状定为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`，并包含 half-open 与状态码配置项。
- body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入熔断失败。
- `circuitBreaker: true` 的默认值为 `threshold: 5`、`cooldown: 30000`、`halfOpenMaxRequests: 1`、`failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。
- 响应正常拒绝但状态不在 `failureStatusCodes` 中（如 404）时对熔断中性：不增加失败，也不重置连续失败或关闭 half-open 熔断。
- 为熔断行为提交无网络的 Vitest 覆盖，仅使用注入/模拟 fetch，放在常规测试位置；此要求覆盖此前不修改测试文件的限制。

### Experiences

- 为熔断快速失败路径编写无网络 Vitest 测试｜默认 onRequestError 钩子在快速失败时抛错，掩盖归一化熔断错误｜验证时只禁用 onRequestError 钩子，分别检查快速失败与钩子行为

### Progress

- 2026-11-26: 熔断 Vitest 覆盖通过：17 个熔断测试全部使用注入 fetch 模拟和假定时器，完整套件 45 个测试通过，构建与 lint 也通过。

## 历史迁移向前新增偏好

明确数据库迁移的向前兼容原则：不重写可能已发布的历史迁移，后续 schema 变更一律新增一个向前的迁移。

本项工作针对数据库迁移的变更方式确立规则：历史迁移一旦可能已发布，就不再重写；后续 schema 变更改为新增一个向前的迁移。当前进展是已形成该原则性结论，尚未记录具体迁移文件、版本号或代码路径。计划按此原则执行后续 schema 变更。

### Decisions

- 数据库迁移不重写可能已发布的历史迁移，后续 schema 变更改为新增一个向前的迁移。

## sqlite-utils 安全导入模式

CLI 文档需为 `sqlite-utils insert ... --safe-mode`、`sqlite-utils upsert ... --safe-mode`、`sqlite-utils bulk ... --safe-mode` 补最小可复制 shell 示例。

CLI 文档需为 `sqlite-utils insert ... --safe-mode`、`sqlite-utils upsert ... --safe-mode`、`sqlite-utils bulk ... --safe-mode` 补最小可复制 shell 示例。
`Database.import_csv()` 的 `source` 需接受路径字符串，如 `db.import_csv("table_name", "path/to/file.csv", safe_mode=True)`，由方法自行打开读取且整个导入在安全模式检查点内。
`safe_bulk_upsert` 需显式接收 `pk` 且位于 `strict` 之前，形如 `db.safe_bulk_upsert(table, records, pk, strict=False, ...)`。
未启用安全导入时 `create_import_checkpoint()` 抛 `SafeImportNotEnabledError`。
已 finalize 的 commit/rollback 抛 `CheckpointNotActiveError`。
检查点异常名精确为 `SafeImportNotEnabledError`、`CheckpointNotActiveError`、`CheckpointNotFoundError`。
未知或已清理的检查点 id 抛 `CheckpointNotFoundError`。
普通 insert/SQL 错误时 `failures` 可以为空。
`strict=True` 时回滚后抛出；不变量失败的错误需提及 validation/invariant。
`strict=False` 时 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`、`import_csv(... safe_mode=True ...)`、`import_json(... safe_mode=True ...)` 成功返回 `{"success": True}`，回滚返回含 `checkpoint_id`、`failures`、`error_report` 的失败报告。
安全导入仍可消费该报告结果决定回滚/raise，但公开方法保持 report-style。
CLI 增加安全导入/不变量管理命令：`enable-safe-import`、`disable-safe-import`、`add-import-invariant`、`remove-import-invariant`、`list-import-invariants`、`validate-import-invariants`。
`list-import-invariants` 打印 id + SQL；`validate-import-invariants` 始终 exit 0，同时清楚显示 pass/fail 并列出失败的 invariant id。
手动 `commit_checkpoint(id)` 只 finalize/release 检查点，不做隐式全表校验，因为没有 table 参数。
`cleanup_checkpoint(id)` 仅用于移除 active/known 的检查点 id；未知或已清理的 id 应返回 not-found。
不变量 SQL 若以 `SELECT` 开头，执行后取首行首列作为真值；否则作为针对该表的表达式处理，聚合表达式也应可用。
不要求用户提供稳定名称/消息，由系统生成 opaque id；`list_import_invariants()` 返回 `{id, expression}` 形式的项。
用户面统一使用 `safe_mode` / `--safe-mode`，不使用 `safe=True` / `--safe`。
`import_csv(table, source, ...)` 现同时接受路径字符串/`Path` 与 file-like 源；路径打开与迭代在安全检查点内，测试确认路径导入成功、不变量触发恢复、缺失路径返回结构化失败且不残留表。
CSV 路径修订提交为 `32afdd3`（`address feedback: CSV path source`），工作树干净，签名/路径行为与回滚范围已验证。
文档修订提交为 `ae14cb2`（`address feedback: safe mode examples`），工作树干净，新增示例通过无警告文档构建与命令参考测试。
CLI 指南已为 `insert`、`upsert`、`bulk` 加入带真实 `--safe-mode` 标志的可复制示例，文档构建、codespell 与文档命令测试通过。
已在 `ae14cb2` 发布，实现安全导入检查点、不变量、结构化校验/结果、CSV/JSON 导入、CLI 命令与文档；工作树干净，1052 tests passed、16 skipped。

### Decisions

- `strict=False` 时 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`、`import_csv(... safe_mode=True ...)`、`import_json(... safe_mode=True ...)` 成功返回 `{"success": True}`，回滚返回含 `checkpoint_id`、`failures`、`error_report` 的失败报告。
- `safe_bulk_upsert` 需显式接收 `pk` 且位于 `strict` 之前，形如 `db.safe_bulk_upsert(table, records, pk, strict=False, ...)`。
  - Earlier (superseded): Python 侧提供显式方法 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`，import helpers 接受 `safe_mode=False`。
- `list-import-invariants` 打印 id + SQL；`validate-import-invariants` 始终 exit 0，同时清楚显示 pass/fail 并列出失败的 invariant id。
- 不要求用户提供稳定名称/消息，由系统生成 opaque id；`list_import_invariants()` 返回 `{id, expression}` 形式的项。
- 手动 `commit_checkpoint(id)` 只 finalize/release 检查点，不做隐式全表校验，因为没有 table 参数。

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「不变量 API 放在 `sqlite_utils.Database` 而非 `Table`，形状为 `db.add_import_invariant(table, sql)`、`db.remove_import_invariant(table, invariant_id)`、`db.list_import_invariants(table)`、`db.validate_import_invariants(table)`。」改为「`db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不 raise、不返回 None；不变量求值时的 SQL 错误也进入 failures。」
- 2026-11-26: Agent 将校验器改为返回 `{"valid", "failures"}` 形状，遍历全部不变量，SQL 错误记为 failure 字符串；CLI 校验直接消费公开报告，安全导入将首个报告失败转为 `ImportInvariantError` 触发回滚。
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「`db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不 raise、不返回 None；不变量求值时的 SQL 错误也进入 failures。」改为「普通 insert/SQL 错误时 `failures` 可以为空。」
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「`rollback_to_checkpoint(id)` 之后该 id 应被 finalize，后续对同一 id 的 rollback/commit 应因 inactive 而失败。」改为「已 finalize 的 commit/rollback 抛 `CheckpointNotActiveError`。」
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「Python 侧提供显式方法 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`，import helpers 接受 `safe_mode=False`。」改为「`safe_bulk_upsert` 需显式接收 `pk` 且位于 `strict` 之前，形如 `db.safe_bulk_upsert(table, records, pk, strict=False, ...)`。」

## 异步搜索防抖与取消行为

为异步 autocomplete 增加可配置 resolver、取消、缓存、重试、防抖与状态 API，并修正防抖默认值、SWR loading 与 loading 时长计时，补齐取消生命周期文档。

在 a53cd7d 发布：新增可配置异步 autocomplete resolver、取消、缓存、重试、防抖与状态 API，更新两个 styled wrapper 与文档，测试/构建/格式化/TypeScript 通过，工作区干净且未修改测试。取消文档写明：resolver 获得 `AbortSignal`；新搜索/缓存命中/too-short 状态中止并丢弃旧工作；submit/cancel/close 中止在途请求并清除 debounce/retry/min-duration 定时器与瞬态状态；`AbortError` 被忽略而不作为 `loadError` 暴露。`loadingMinDuration` 从实际 resolver fetch 开始计时，需单独跟踪 fetch 开始时间。`staleWhileRevalidate` 缓存命中时继续显示缓存选项，但后台重新获取期间置 `loading = true`，该 refetch settle 后清除。`debounceMs` 省略时异步 fetch 仍默认防抖，取值在 100–300ms 范围；显式 `debounceMs: 0` 由 Agent 决定。相关提交：防抖默认值修正 `1eabdb5`、SWR loading 修正 `284ad7d`、loading 时长计时修正 `d564368`、取消生命周期文档 `a53cd7d`，工作区均干净。

### Decisions

- 异步取消文档需写明：resolver 获得 `AbortSignal`；新搜索/缓存命中/too-short 状态中止并丢弃旧工作；submit/cancel/close 中止在途请求并清除 debounce/retry/min-duration 定时器与瞬态状态；`AbortError` 被忽略而不作为 `loadError` 暴露。
- `staleWhileRevalidate` 缓存命中时继续显示缓存选项，但后台重新获取期间置 `loading = true`，该 refetch settle 后清除。
- `loadingMinDuration` 从实际 resolver fetch 开始计时，而非 loading 开始/防抖计时器调度时；需单独跟踪 fetch 开始时间。

### Progress

- 2026-11-26: 在 `a53cd7d` 发布：新增可配置异步 autocomplete resolver、取消、缓存、重试、防抖与状态 API，更新两个 styled wrapper 与文档，测试/构建/格式化/TypeScript 通过，工作区干净且未修改测试。

## runner 分组测试执行

`synchronized_context(name, timeout=None)` 在进入上下文时同步，构造时不同步；退出不同步，超时/错误语义与 `synchronized_step` 一致。

`synchronized_context(name, timeout=None)` 在进入上下文时同步，构造时不同步；退出不同步，超时/错误语义与 `synchronized_step` 一致。
全部参与者通过 `synchronized_step` 后清理该屏障；同名后续调用创建新屏障，不复用已完成的屏障。
`group_setup(devices)` 返回字面 `False` 视为该组 setup 失败：跳过该组测试，仍执行 `group_teardown(devices)`，并继续其他组。
公开生命周期钩子为 `global_setup` 和 `global_teardown`，setup 失败的错误记在 `global_setup` 名下；`global_setup` 失败时不运行测试，但仍执行 `global_teardown`。
`timeout < 0` 抛 `ValueError`；`timeout == 0` 抛 `signals.TestError`。
超时、屏障损坏或参与者异常时应释放等待者、清理该屏障并抛 `signals.TestError`，其消息/详情须提及同步 `name`；`threading.BrokenBarrierError` 不得从同步 API 逃逸。
`synchronized_step(...)` 和 `synchronized_context(...)` 仅允许在 `group_setup`、`group_teardown` 和测试方法中调用；其他位置调用抛 `signals.TestError`，错误详情须包含字面量子串 `synchronized_step`。
`current_device` / `current_device_id` 仅在 `group_setup`、`group_teardown` 和测试方法中可用，其他阶段访问抛 `AttributeError` 或 `RuntimeError`。
group setup/teardown 阶段 `current_device`/`current_device_id` 指向该组第一个 device/id；显式测试执行指向执行参与者；隐式模式指向第一个 device/id；测试中无控制器条目时访问应抛错。
显式模式为每个参与者输出单独的结果记录而非一条聚合记录；测试名保持原方法名，不加 `"[id]"` 后缀；期望失败记在命中该失败的参与者记录上。
device 取值：已注册控制器对象与 `controller_configs` 一一对应时用这些对象，否则用原始配置条目；group/id 始终来自配置条目。
有条目但均无 `group` 时为隐式模式：只建一个 `"default"` 组，每个测试总共只跑一次。
无配置条目时每个测试跑一次，不执行 group setup/teardown。
改为检查类方法并只绑定匹配测试
cattrs-compositional-changelog-user 将结论从「新增同步 API `synchronized_step(name, timeout=None)` 和 `synchronized_context(name, timeout=None)`；显式测试执行时同步当前组全部参与者，隐式/无条目模式基本立即返回，context 仅在进入时同步。」改为「全部参与者通过 `synchronized_step` 后清理该屏障；同名后续调用创建新屏障，不复用已完成的屏障。」
Agent 报告新屏障冒烟检查确认同名连续两次调用构造两个不同屏障，超时与参与者失败清理仍能释放同伴。
Agent 报告全套测试通过（804 passed, 2 skipped），成功清理在屏障动作内、释放等待者之前完成。
Agent 报告 context-entry 反馈提交为 `ce72b73`（`address feedback: context entry`），工作树干净，全套测试通过。
Agent 报告上下文进入冒烟检查通过：构造不创建屏障，进入恰好创建一个，退出不创建；越阶段与负超时错误改为在进入时发生。

### Decisions

- `synchronized_step(...)` 和 `synchronized_context(...)` 仅允许在 `group_setup`、`group_teardown` 和测试方法中调用；其他位置调用抛 `signals.TestError`，错误详情须包含字面量子串 `synchronized_step`。
- `current_device` / `current_device_id` 仅在 `group_setup`、`group_teardown` 和测试方法中可用，其他阶段访问抛 `AttributeError` 或 `RuntimeError`。
  - Earlier (superseded): 不改变测试方法签名，按普通方式调用；执行参与者通过 `current_device` / `current_device_id` 暴露。
- `synchronized_context(name, timeout=None)` 在进入上下文时同步，构造时不同步；退出不同步，超时/错误语义与 `synchronized_step` 一致。
- 全部参与者通过 `synchronized_step` 后清理该屏障；同名后续调用创建新屏障，不复用已完成的屏障。
  - Earlier (superseded): 新增同步 API `synchronized_step(name, timeout=None)` 和 `synchronized_context(name, timeout=None)`；显式测试执行时同步当前组全部参与者，隐式/无条目模式基本立即返回，context 仅在进入时同步。
- 公开生命周期钩子为 `global_setup` 和 `global_teardown`，setup 失败的错误记在 `global_setup` 名下；`global_setup` 失败时不运行测试，但仍执行 `global_teardown`。

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「`config.controller_configs` 的每个条目即一个参与者；若任一条目含 `group` 则为显式模式，按 `entry["group"]` 分组、缺省 `"default"`，每组独立运行，每个测试对组内每个参与者并发各跑一次。」改为「显式模式为每个参与者输出单独的结果记录而非一条聚合记录；测试名保持原方法名，不加 `"[id]"` 后缀；期望失败记在命中该失败的参与者记录上。」
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「不改变测试方法签名，按普通方式调用；执行参与者通过 `current_device` / `current_device_id` 暴露。」改为「`current_device` / `current_device_id` 仅在 `group_setup`、`group_teardown` 和测试方法中可用，其他阶段访问抛 `AttributeError` 或 `RuntimeError`。」
- 2026-11-26: Agent 报告 group-return 反馈提交为 `4b97711`（`address feedback: group setup result`），工作树干净，804 个测试通过。
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「新增同步 API `synchronized_step(name, timeout=None)` 和 `synchronized_context(name, timeout=None)`；显式测试执行时同步当前组全部参与者，隐式/无条目模式基本立即返回，context 仅在进入时同步。」改为「全部参与者通过 `synchronized_step` 后清理该屏障；同名后续调用创建新屏障，不复用已完成的屏障。」
- 2026-11-26: Agent 报告 context-entry 反馈提交为 `ce72b73`（`address feedback: context entry`），工作树干净，全套测试通过。
