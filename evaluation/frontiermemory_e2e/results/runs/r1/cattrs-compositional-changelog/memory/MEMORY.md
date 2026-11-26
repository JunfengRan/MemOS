# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## fetch circuitBreaker 选项

为 fetch 客户端实现 circuitBreaker 选项：确定 API 形状与默认值，明确失败、中性、中止与共享状态语义，并提交无真实网络的 Vitest 覆盖。

目标是为 fetch 客户端加入可配置的熔断行为，并用无真实网络的测试固定语义。API 形状为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`。`circuitBreaker: true` 时默认 `threshold: 5`、`cooldown: 30000`、`halfOpenMaxRequests: 1`、`failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。失败记账：fetch 拒绝计为熔断失败，包括调用方 signal 产生的 `AbortError`，已删除“调用方中止中性”分支并更新 README 中“调用方中止不改变熔断健康”的说明；body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入熔断失败。中性记账：响应正常拒绝但状态不在 `failureStatusCodes` 中（如 404）时不增加失败，也不重置连续失败或关闭 half-open 熔断。状态共享：`.create()` 派生客户端与父级共享同一份按 origin 的熔断状态，不各自隔离；独立 `createFetch(...)` 实例可以有各自独立的映射。测试放在常规测试位置，仅使用注入/模拟 fetch 与假定时器；验证快速失败时只禁用 onRequestError 钩子，分别检查两种行为。进展：熔断 Vitest 覆盖通过，17 个熔断测试全部使用注入 fetch 模拟和假定时器，完整套件 45 个测试通过，构建与 lint 也通过；非列入状态码的中性记账修复已提交为 `4040beb`，中止语义修订已提交为 `19c26a4`，无网络 Vitest 覆盖已提交为 `165c49a`，工作树干净；Agent 报告 `pnpm test` 45/45 通过、`pnpm build` 通过、工作树干净。

### Decisions

- `circuitBreaker` 请求选项的 API 形状定为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`，并包含 half-open 与状态码配置项。
- body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入熔断失败。
- `circuitBreaker: true` 时默认 `failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。
- `circuitBreaker: true` 时默认 `halfOpenMaxRequests: 1`。
- `circuitBreaker: true` 时默认 `cooldown: 30000`。

### Experiences

- 为熔断快速失败路径编写无网络 Vitest 测试｜默认 onRequestError 钩子在快速失败时抛错，掩盖归一化熔断错误｜验证快速失败时只禁用 onRequestError 钩子，分别检查两种行为

### Progress

- 2026-11-26: 熔断 Vitest 覆盖通过：17 个熔断测试全部使用注入 fetch 模拟和假定时器，完整套件 45 个测试通过，构建与 lint 也通过。

## sqlite-utils 安全导入模式

`db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不抛异常、不返回 None；不变量求值时的 SQL 错误也进入 failures。

`db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不抛异常、不返回 None；不变量求值时的 SQL 错误也进入 failures。
安全导入仍可消费该报告结果决定回滚/抛错，但公共方法本身保持报告式。
`list-import-invariants` 打印 id + SQL；`validate-import-invariants` 始终退出 0，同时清楚显示通过/失败并列出失败的不变量 id。
新增 CLI 管理命令：`enable-safe-import`、`disable-safe-import`、`add-import-invariant`、`remove-import-invariant`、`list-import-invariants`、`validate-import-invariants`。
手动 `commit_checkpoint(id)` 只 finalize/release 检查点，不做隐式全表校验，因为没有 table 参数。
`rollback_to_checkpoint(id)` 之后该 id 应被 finalize，后续对同一 id 的 rollback/commit 应因 inactive 而失败。
`cleanup_checkpoint(id)` 仅用于移除活跃/已知的检查点 id；未知或已清理的 id 应返回 not-found。
`create_import_checkpoint()` 在安全导入未启用时应报错。
不变量 SQL 若以 `SELECT` 开头，执行后取首行首列作为真值；否则作为针对该表的表达式处理，聚合表达式也应支持。
不要求用户提供稳定名称/消息，由系统生成不透明 id；`list_import_invariants()` 返回形如 `{id, expression}` 的项。
用户面安全导入开关使用 `safe_mode` / `--safe-mode`，不使用 `safe=True` / `--safe`。
Python 侧提供显式方法 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`，import helpers 接受 `safe_mode=False`。
Agent 提交评审修订 `449e247`（`address feedback: management commands`），基于 `1fccab6`；工作树干净，全套 1052 passed、16 skipped，格式化、lint、类型、codespell、生成参考、CLI 行为与无警告文档构建均通过。
Agent 完成 CLI 管理面：持久化命令增删并列出不变量 id 与 SQL；校验评估全部不变量，打印 `PASS`/`FAIL`，包含所有失败 id，失败时仍退出 0；enable/disable 的连接局部性在输出和文档中说明。
Agent 将校验器改为返回 `{"valid", "failures"}`，遍历全部不变量，SQL 错误记为失败字符串；CLI 校验直接消费公共报告，安全导入将首个失败转为 `ImportInvariantError` 触发回滚。
cattrs-compositional-changelog-user 将结论从「不变量公共 API 放在 `sqlite_utils.Database` 而非 `Table`，形状为 `db.add_import_invariant(table, sql)`、`db.remove_import_invariant(table, invariant_id)`、`db.list_import_invariants(table)`、`db.validate_import_invariants(table)`。」改为「`db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不抛异常、不返回 None；不变量求值时的 SQL 错误也进入 failures。」
Agent 提交校验报告修订 `afa22f4`（`address feedback: validation reports`）；工作树干净，1052 个测试通过（16 skipped），文档构建无警告，报告/SQL 错误/CLI 回滚检查及格式化、lint、类型均通过。

### Decisions

- `db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不抛异常、不返回 None；不变量求值时的 SQL 错误也进入 failures。
  - Earlier (superseded): 不变量公共 API 放在 `sqlite_utils.Database` 而非 `Table`，形状为 `db.add_import_invariant(table, sql)`、`db.remove_import_invariant(table, invariant_id)`、`db.list_import_invariants(table)`、`db.validate_import_invariants(table)`。
- 不要求用户提供稳定名称/消息，由系统生成不透明 id；`list_import_invariants()` 返回形如 `{id, expression}` 的项。
- `list-import-invariants` 打印 id + SQL；`validate-import-invariants` 始终退出 0，同时清楚显示通过/失败并列出失败的不变量 id。
- Python 侧提供显式方法 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`，import helpers 接受 `safe_mode=False`。
- 手动 `commit_checkpoint(id)` 只 finalize/release 检查点，不做隐式全表校验，因为没有 table 参数。

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「不变量持久化存储在数据库中以便跨运行保留，不先做回调 API；内置 sqlite checks 可用，但重点是安全模式写入后校验的存储表不变量。」改为「不变量 SQL 若以 `SELECT` 开头，执行后取首行首列作为真值；否则作为针对该表的表达式处理，聚合表达式也应支持。」
- 2026-11-26: Agent 完成 CLI 管理面：持久化命令增删并列出不变量 id 与 SQL；校验评估全部不变量，打印 `PASS`/`FAIL`，包含所有失败 id，失败时仍退出 0；enable/disable 的连接局部性在输出和文档中说明。
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「不变量公共 API 放在 `sqlite_utils.Database` 而非 `Table`，形状为 `db.add_import_invariant(table, sql)`、`db.remove_import_invariant(table, invariant_id)`、`db.list_import_invariants(table)`、`db.validate_import_invariants(table)`。」改为「`db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不抛异常、不返回 None；不变量求值时的 SQL 错误也进入 failures。」
- 2026-11-26: Agent 将校验器改为返回 `{"valid", "failures"}`，遍历全部不变量，SQL 错误记为失败字符串；CLI 校验直接消费公共报告，安全导入将首个失败转为 `ImportInvariantError` 触发回滚。
- 2026-11-26: Agent 提交校验报告修订 `afa22f4`（`address feedback: validation reports`）；工作树干净，1052 个测试通过（16 skipped），文档构建无警告，报告/SQL 错误/CLI 回滚检查及格式化、lint、类型均通过。

## AutocompletePrompt 异步搜索

在 core autocomplete prompt 上增加 clearCache() 方法：cacheResults 启用时清空缓存的异步结果，缓存关闭时调用无害。

在 core autocomplete prompt 上增加 clearCache() 方法：cacheResults 启用时清空缓存的异步结果，缓存关闭时调用无害。
loadError 与 retryCount 随其他瞬态异步状态在新输入/submit/cancel/close 时重置。
非 abort 失败在重试耗尽后将 loadError 置为字符串；重试时更新 retryCount 且 loading 保持 true。
公开 loadError: string | undefined 与 retryCount: number 两个字段。
fallbackOptions 不用于输入过短场景，只用于耗尽重试的加载失败。
minSearchLength 下空输入仍应 fetch；仅非空且短于 minSearchLength 的输入抑制 fetch。
输入过短状态下中止/丢弃在途请求、清空 filteredOptions、置 searchTooShort = true，wrapper 显示“Type at least N characters”。
retryBackoff 类型改为 retryBackoff?: 'linear' | 'exponential'，默认 'linear'。
重试周期内保持 prompt 的 loading 状态不中断。
linear 为每次重试使用恒定 retryDelay；exponential 为每次尝试将基础延迟翻倍（retryDelay、2x、4x…）。
wrapper 需使用 loadingMessage / noResultsMessage，不再硬编码这些字符串；未提供时保持现有默认行为。
公开状态名用 loading，不用 isLoading，供 callers/wrappers 检查。
异步检测不按 arity/constructor 判断：调用 provider 并检查返回值是否 thenable，且用同一次调用作为 fetch。
resolver 接收 search 与 { signal }，签名为 options(search, { signal })，以便异步 provider 干净取消；零参同步回调仍可用。
用隔离计数器重跑重试及后续检查，并补充显式取消检查
retry API 修正提交为 2980349，工作树干净，两处声明暴露 'linear' | 'exponential'，计时验证确认恒定与翻倍延迟且不丢失 loading 状态。
cattrs-compositional-changelog-user 将结论从「在 core prompt 与两个 wrapper 上新增并透传 debounceMs、cacheResults、maxCacheSize、minSearchLength、maxRetries、retryDelay、retryBackoff、staleWhileRevalidate、fallbackOptions、loadingMinDuration 这些选项。」改为「retryBackoff 类型改为 retryBackoff?: 'linear' | 'exponential'，默认 'linear'。」
minSearchLength 修正提交为 f5941cf，工作树干净；空输入正常解析，短非空输入中止/丢弃工作、清空可见焦点与结果、置 searchTooShort，两个 wrapper 显示精确阈值文案。
retry/error 状态面提交为 e21417d，工作树干净。
缓存 API 新增提交为 1c4a50e，工作树干净。

### Decisions

- 异步检测不按 arity/constructor 判断：调用 provider 并检查返回值是否 thenable，且用同一次调用作为 fetch。
- retryBackoff 类型改为 retryBackoff?: 'linear' | 'exponential'，默认 'linear'。
  - Earlier (superseded): 在 core prompt 与两个 wrapper 上新增并透传 debounceMs、cacheResults、maxCacheSize、minSearchLength、maxRetries、retryDelay、retryBackoff、staleWhileRevalidate、fallbackOptions、loadingMinDuration 这些选项。
- 在 core autocomplete prompt 上增加 clearCache() 方法：cacheResults 启用时清空缓存的异步结果，缓存关闭时调用无害。
- resolver 接收 search 与 { signal }，签名为 options(search, { signal })，以便异步 provider 干净取消；零参同步回调仍可用。
- loadError 与 retryCount 随其他瞬态异步状态在新输入/submit/cancel/close 时重置。

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「在 core prompt 与两个 wrapper 上新增并透传 debounceMs、cacheResults、maxCacheSize、minSearchLength、maxRetries、retryDelay、retryBackoff、staleWhileRevalidate、fallbackOptions、loadingMinDuration 这些选项。」改为「retryBackoff 类型改为 retryBackoff?: 'linear' | 'exponential'，默认 'linear'。」
- 2026-11-26: retry API 修正提交为 2980349，工作树干净，两处声明暴露 'linear' | 'exponential'，计时验证确认恒定与翻倍延迟且不丢失 loading 状态。
- 2026-11-26: retry/error 状态面提交为 e21417d，工作树干净。

## 安全操作返回契约

为 sqlite-utils 安全导入模式补齐可复制的 CLI 示例，并统一安全操作返回契约：明确异常名、检查点生命周期、结构化成功/失败返回与 strict 行为，同时让 import_csv 支持路径字符串。

目标：为 sqlite-utils 安全导入模式补齐 CLI 文档示例，并统一安全操作返回契约。做法与进展：CLI 指南已为 `sqlite-utils insert ... --safe-mode`、`upsert ... --safe-mode`、`bulk ... --safe-mode` 增加带真实 `--safe-mode` 标志的可复制示例，文档构建、codespell 与文档命令测试通过，提交 `ae14cb2`（`address feedback: safe mode examples`），工作树干净。`Database.import_csv()` 的 `source` 现同时接受路径字符串/`Path` 与 file-like；路径打开与迭代在安全检查点内，测试确认路径导入成功、不变量触发恢复、缺失路径返回结构化失败且不残留表，提交 `32afdd3`（`address feedback: CSV path source`），工作树干净。契约方面：暴露并使用精确异常名 `SafeImportNotEnabledError`、`CheckpointNotActiveError`、`CheckpointNotFoundError`；未启用安全导入时 `create_import_checkpoint()` 抛 `SafeImportNotEnabledError`，未知/已清理检查点 id 抛 `CheckpointNotFoundError`，已 finalize 的 commit/rollback 抛 `CheckpointNotActiveError`。`safe_bulk_upsert` 显式接收 `pk` 且位于 `strict` 之前，形如 `db.safe_bulk_upsert(table, records, pk, strict=False, ...)`。`strict=False` 时 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`、`import_csv(... safe_mode=True ...)`、`import_json(... safe_mode=True ...)` 成功返回 `{"success": True}`；回滚返回 `{"success": False, "checkpoint_id": "...", "failures": [...], "error_report": "..."}`，普通插入/SQL 错误时 `failures` 可为空；`strict=True` 时回滚后抛出，不变量失败的错误需提及 validation/invariant。已发布 `ae14cb2`，实现安全导入检查点、不变量、结构化校验/结果、CSV/JSON 导入、CLI 命令与文档；工作树干净，1052 tests passed、16 skipped。

### Decisions

- 回滚时返回 `{"success": False, "checkpoint_id": "...", "failures": [...], "error_report": "..."}`；普通插入/SQL 错误时 `failures` 可为空。
- `strict=False` 时 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`、`import_csv(... safe_mode=True ...)`、`import_json(... safe_mode=True ...)` 成功返回 `{"success": True}`。
- `safe_bulk_upsert` 需显式接收 `pk` 且位于 `strict` 之前，形如 `db.safe_bulk_upsert(table, records, pk, strict=False, ...)`。
- 已 finalize 的 commit/rollback 抛 `CheckpointNotActiveError`。
- 暴露并使用精确异常名 `SafeImportNotEnabledError`、`CheckpointNotActiveError`、`CheckpointNotFoundError`。

### Progress

- 2026-11-26: 安全结果契约修订提交为 `bf7a057`（`address feedback: safe result contract`），工作树干净，1052 tests pass（16 skipped），格式化、lint、typing、codespell、结构化结果、strict 回滚、CSV/JSON 解析回滚检查及无警告文档构建均通过。
- 2026-11-26: 异常名修订提交为 `21b3c5b`（`address feedback: checkpoint exceptions`），工作树干净，聚焦异常、CLI/docs、格式化、lint、typing 检查通过。
- 2026-11-26: 规范异常名已在所有检查点错误点使用，聚焦检查验证 disabled、inactive、unknown、cleaned 行为；旧临时名仅保留为兼容别名。
- 2026-11-26: 签名修订提交为 `e31d5ed`（`address feedback: upsert signature`），`safe_bulk_upsert(self, table, records, pk, strict=False, **upsert_options)` 同时支持位置调用与既有关键字形式。
- 2026-11-26: 已发布 `ae14cb2`，实现安全导入检查点、不变量、结构化校验/结果、CSV/JSON 导入、CLI 命令与文档；工作树干净，1052 tests passed、16 skipped。

## 分组钩子与同步屏障修复

修复分组钩子与同步屏障语义：上下文进入时同步、退出不同步；屏障完成后清理，同名后续调用新建屏障；group_setup 返回字面 False 时跳过该组测试但仍执行 group_teardown 并继续其他组。

做法：调整 synchronized_context(name, timeout=None)，进入上下文时同步，构造与退出不同步，超时/错误语义与 synchronized_step 一致；所有参与者通过 synchronized_step 后清理该屏障，同名后续调用新建屏障，不复用已完成屏障；group_setup(devices) 返回字面 False 视为该组 setup 失败，跳过该组测试，仍执行 group_teardown(devices)，并继续执行其他组。进展：字面 False 的 group setup 用例通过专项冒烟检查，顺序为跳过该组 setup → 跳过该组 teardown → 下一组 setup → 下一组测试 → 下一组 teardown；None 仍视为成功，125 个既有 base-runner 测试通过。完整测试套件通过（804 passed, 2 skipped），确认成功清理在屏障动作内、任何等待者释放前完成。新屏障冒烟检查确认同名连续两次调用构造两个不同屏障，超时与参与者失败清理仍能正确释放同伴。上下文进入反馈已提交为 ce72b73（address feedback: context entry），工作树干净，完整套件通过。上下文进入冒烟检查通过：构造上下文不创建屏障，进入创建恰好一个，退出不创建；越阶段与负超时错误改为在进入时发生。

### Decisions

- `synchronized_context(name, timeout=None)` 在进入上下文时同步，构造时不同步；退出时不同步，超时/错误语义与 `synchronized_step` 一致。
- `group_setup(devices)` 返回字面 `False` 时视为该组 setup 失败：跳过该组测试，仍执行 `group_teardown(devices)`，并继续执行其他组。
- 所有参与者通过 `synchronized_step` 后清理该屏障；同名后续调用新建屏障，不复用已完成的屏障。

### Progress

- 2026-11-26: 字面 `False` 的 group setup 用例通过专项冒烟检查，顺序为跳过该组 setup → 跳过该组 teardown → 下一组 setup → 下一组测试 → 下一组 teardown；`None` 仍视为成功，125 个既有 base-runner 测试通过。
- 2026-11-26: group setup 返回值反馈已提交为 `4b97711`（`address feedback: group setup result`），工作树干净，804 个测试通过。
- 2026-11-26: 上下文进入反馈已提交为 `ce72b73`（`address feedback: context entry`），工作树干净，完整套件通过。
- 2026-11-26: 上下文进入冒烟检查通过：构造上下文不创建屏障，进入创建恰好一个，退出不创建；越阶段与负超时错误改为在进入时发生。
