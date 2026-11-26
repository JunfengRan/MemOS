# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## 容器异步初始化

为容器实现异步初始化：按依赖层级调度 initializer，层内并发受限，失败按逆序回滚，并新增初始化相关错误类型与耗时指标。

目标是在容器中支持异步初始化，并保证顺序、并发与失败语义可控。initialize() 严格按层级执行：第 N 层全部完成后才启动第 N+1 层；并发上限只限制层内并行。初始化顺序从正常解析过程中推断依赖，不新增 dependsOn(...) API。结果包含 totalDuration、metrics.<name>.duration、metrics.<name>.level。

错误处理：导出 AwilixInitializationError，initializer 失败时抛出，消息含注册名与原始错误消息，原始错误放 err.cause；回滚 disposer 失败不替换该错误。导出 AwilixNotInitializedError，未初始化时解析带 initializer 的服务抛该错误，消息含 "not initialized"；无 initializer 的服务仍可解析。initializer 失败时按逆初始化顺序用 dispose() 回滚已初始化服务，disposer 抛错时保留原始初始化错误为主错误。图构建阶段循环依赖仍抛 AwilixResolutionError，但不标记容器失败，initialize() 可重试。只对已完成实例断言可解析。

进展：提交 c9f8da2 导出 AwilixNotInitializedError，仅拦截带 initializer 的注册直到其缓存 initializer 完成，并保留容器族内初始化图构建的内部绕过。提交 2e0af9b 实现 AwilixInitializationError 及 cause 传递、回滚 disposer 失败抑制。提交 aee6fd7 改为层级批量调度，层内并发受限，失败后不再启动同层排队任务并等待运行中任务结束。发布时排除无关的 package-lock.json 改动。

### Decisions

- `initialize()` 结果需包含 `totalDuration`、`metrics.<name>.duration`、`metrics.<name>.level`。
- 导出 `AwilixNotInitializedError`；未初始化时解析带 initializer 的服务抛该错误，消息含 "not initialized"；无 initializer 的服务仍可解析。
- 导出 `AwilixInitializationError`；initializer 失败时抛该错误，消息含注册名与原始错误消息，原始错误放 `err.cause`；回滚 disposer 失败不替换该错误。
- `initialize()` 严格按层级执行：第 N 层全部完成后才启动第 N+1 层；并发上限只限制层内并行。
- initializer 失败时按逆初始化顺序用 `dispose()` 回滚已初始化服务；disposer 抛错时保留原始初始化错误为主错误。

### Experiences

- 验证未初始化解析守卫｜同步 initializer 在途窗口内解析行为｜只对已完成实例断言可解析

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「initializer 失败后不允许普通重试，后续 `initialize()` 抛出匹配 `/previously failed|Cannot re-initialize/` 的错误。」改为「图构建阶段循环依赖仍抛 `AwilixResolutionError`，但不标记容器失败，`initialize()` 可重试。」
- 2026-11-26: 提交 `c9f8da2`：导出 `AwilixNotInitializedError`，仅拦截带 initializer 的注册直到其缓存 initializer 完成，并保留容器族内初始化图构建的内部绕过。
- 2026-11-26: 提交 `2e0af9b`：initializer 失败抛 `AwilixInitializationError`，消息含注册名与原始消息，`.cause` 为原始错误对象，原始错误不被修改，回滚 disposer 失败仍被抑制。

## Response.iter_json 流式解析

为 Response.iter_json()/aiter_json() 实现流式 JSON 解析：按 Content-Type 区分 application/json、application/*+json、application/json-seq 与 NDJSON，规定 BOM、空白、空记录与错误处理语义，并让顶层数组边解析边产出元素。

目标：让 Response.iter_json()/aiter_json() 按媒体类型流式解析，并统一错误语义。

做法与规则：
- application/json 与 application/*+json：先跳过前导 JSON 空白，再接受一个可选 UTF-8 BOM，然后才是 JSON 文本。顶层数组须边解析边产出元素，不能等 flush() 读完整个响应体；如 [1, 2, ...] 在元素完整后即可产出 1，同时闭合 ] 后的尾部垃圾仍报错。非数组顶层值仍只产出一次；空的普通 JSON 报错，而不是产出零个值。
- application/json-seq：前导空白后第一个非空白字符必须是 0x1e；此处出现 UTF-8 BOM 应报错，不得剥离/接受。b"\x1e"、b"\x1e\n"、b"\x1e   \n" 等以空记录结尾的载荷应报错，因为载荷结束于一个从未包含 JSON 文本的记录内；空/空白记录仅在两个 RS 标记之间可忽略。畸形记录直接报错，不做恢复或跳过。
- NDJSON：同时接受 application/ndjson 与 application/x-ndjson。
- 错误类型：缺失或不支持的 Content-Type 抛 httpx.DecodingError，而非 ValueError；声明的字符集为伪造/未知时抛 DecodingError，不得静默回退到编码检测。
- 编码判定：首两字节已足以判定 UTF-8 时即产出，同时保留区分 UTF-16LE/UTF-32LE 及 BOM 所需字节。

进展：JSON-seq EOF 修订已提交为 43fb38d；BOM 处理修订已提交为 7e6ea14；JSON-seq BOM 修订已提交为 a4a0233；三次提交后工作树均干净。

### Decisions

- 对 `application/json` / `application/*+json`，顶层数组须边解析边产出元素，不能等 `flush()` 读完整个响应体；如 `[1, 2, ...]` 在元素完整后即可产出 `1`，同时闭合 `]` 后的尾部垃圾仍报错。
  - Earlier (superseded): 对 `application/json` / `application/*+json`，顶层 JSON 值为数组时 `iter_json()`/`aiter_json()` 逐元素产出，而非把整个数组作为单个值；非数组顶层值仍只产出一次。
- `iter_json()` / `aiter_json()` 对缺失或不支持的 `Content-Type` 抛 `httpx.DecodingError`，而非 `ValueError`。
- JSON-seq 遇到畸形记录直接报错，不做恢复或跳过，仅忽略 RS 标记之间的空记录。
- 对 `application/json-seq`，`b"\x1e"`、`b"\x1e\n"`、`b"\x1e   \n"` 等以空记录结尾的载荷应报错，因为载荷结束于一个从未包含 JSON 文本的记录内；空/空白记录仅在两个 RS 标记之间可忽略。
  - Earlier (superseded): JSON-seq 的空/纯空白载荷可以产出空（不报错）。
- 声明的字符集为伪造/未知时抛 `DecodingError`，不得静默回退到编码检测。

### Experiences

- 让顶层 JSON 数组在流式输入下尽早产出元素｜编码检测固定等待四字节，单字节/小块输入下元素产出被延迟｜首两字节已足以判定 UTF-8 时即产出，同时保留区分 UTF-16LE/UTF-32LE 及 BOM 所需字节

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「对 `application/json` / `application/*+json`，顶层 JSON 值为数组时 `iter_json()`/`aiter_json()` 逐元素产出，而非把整个数组作为单个值；非数组顶层值仍只产出一次。」改为「对 `application/json` / `application/*+json`，顶层数组须边解析边产出元素，不能等 `flush()` 读完整个响应体；如 `[1, 2, ...]` 在元素完整后即可产出 `1`，同时闭合 `]` 后的尾部垃圾仍报错。」
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「JSON-seq 的空/纯空白载荷可以产出空（不报错）。」改为「对 `application/json-seq`，`b"\x1e"`、`b"\x1e\n"`、`b"\x1e   \n"` 等以空记录结尾的载荷应报错，因为载荷结束于一个从未包含 JSON 文本的记录内；空/空白记录仅在两个 RS 标记之间可忽略。」
- 2026-11-26: Agent 报告 JSON-seq EOF 修订已提交为 `43fb38d`，工作树干净。
- 2026-11-26: Agent 报告 JSON-seq BOM 修订已提交为 `a4a0233`，工作树干净。

## participle 歧义文法静态分析

为 participle 文法实现歧义静态分析：在 Parser[G] 上提供 Analyze 与 AnalyzeWithOptions，报告 first/first、first/follow、unreachable 三类冲突，支持 StrictMode 与按类型抑制，并保证字面量与 token 类型分域、不可达判定收窄。

目标是在 participle 文法上提供可核对的歧义静态分析。公开 API 为 Parser[G] 上的 Analyze() (*AnalysisReport, error) 与 AnalyzeWithOptions(opts ...AnalysisOption) (*AnalysisReport, error)，不是返回值型 Analyze() AnalysisReport。Conflict 不暴露 Production/Alternatives/Tokens，改为 ConflictType、Severity、ConflictLocation 及指定字段的结构，并提供对应 String 方法；所有字符串字段必须非空，GrammarSnippet 为 EBNF 式片段而非仅产生式名。

冲突判定：ConflictUnreachable 只在后一分支被前一分支遮蔽、且两者 FIRST 集完全相同、EBNF 片段完全相同时报告；不因前一可空分支胜出或前一单终结符分支覆盖后一 FIRST 集而报告。FIRST 重叠检测中字面量与 token 类型视为不同域，"keyword" | @Ident 不报冲突；仅同字面量对同字面量或同 token 类型对同 token 类型才重叠。epsilon/nullability 需经嵌入的 @@ 节点传播，而不只直接组。

报告合并与摘要：Merge(other) 返回合并双方并按 (Type, Location.String(), GrammarSnippet) 去重的新报告，保留首次出现且不修改任一输入；Dedup 键即该三元组。Summary() 干净时恰为 no conflicts detected，否则为 N conflict(s): A first/first, B first/follow, C unreachable，三类计数都包含。

选项：SuppressConflictType(t ConflictType) AnalysisOption 按类型抑制；StrictMode 忽略该抑制，任何冲突都失败。另提供普通构建可用的 StrictMode() 选项，使 Build() 在发现冲突时失败。

进展：字面量/token 区分提交 4581594；不可达规则收窄为仅精确重复文法片段且 FIRST 集相同，共享前缀、可空优先和单终结符覆盖不再产生 unreachable，精确重复字面量仍报告，提交 8a470d5；Summary() 非干净格式改为字面 N conflict(s): ... 并保留三类计数，提交 15911dd。成员确认后已发布，最终提交 15911dd；go test ./... 与 go test -tags analyze ./... 通过，工作树干净。

### Decisions

- 带标签 API 增加 `SuppressConflictType(t ConflictType) AnalysisOption`；StrictMode 忽略该抑制，任何冲突都失败。
- 带标签的公开 API 为 `Parser[G]` 上的 `Analyze() (*AnalysisReport, error)` 和 `AnalyzeWithOptions(opts ...AnalysisOption) (*AnalysisReport, error)`，不是返回值型 `Analyze() AnalysisReport`。
  - Earlier (superseded): 歧义文法静态分析在 parser build/analyze 时检测 first/first、first/follow 和不可达分支，并提供报告 API；分析专用部分放在 `//go:build analyze` 标签后。
- 提供普通构建可用的 `StrictMode()` 选项，使 `Build()` 在发现冲突时失败。
- `Summary()` 干净时恰为 `no conflicts detected`，否则为 `N conflict(s): A first/first, B first/follow, C unreachable`，三类计数都包含。
- Dedup 键为 `(Type, Location.String(), GrammarSnippet)`。

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「歧义文法静态分析在 parser build/analyze 时检测 first/first、first/follow 和不可达分支，并提供报告 API；分析专用部分放在 `//go:build analyze` 标签后。」改为「带标签的公开 API 为 `Parser[G]` 上的 `Analyze() (*AnalysisReport, error)` 和 `AnalyzeWithOptions(opts ...AnalysisOption) (*AnalysisReport, error)`，不是返回值型 `Analyze() AnalysisReport`。」
- 2026-11-26: 带标签报告 API 已按要求的展示模型实现：枚举/stringer 类型、severity、结构化 type/field 位置、`Conflict.String()`、EBNF 式片段、示例与建议；结构化消息不再重复类型/位置前缀。
- 2026-11-26: 报告 API 修订提交为 `ed48f57`，工作树干净，普通与带标签测试套件均通过。
- 2026-11-26: 所有请求的报告辅助方法已实现并测试：摘要含三类冲突计数，merge/filter/dedup 保留原报告，dedup 保留首个 `(Type, Location.String(), GrammarSnippet)` 条目，两种构建模式通过。
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「`AnalysisReport` 增加 Errors、Warnings、FilterByType、FilterWith、ConflictCount、HasType、IsClean、Summary、String、Merge、Dedup 方法，且返回新报告值而不修改接收者。」改为「`Merge(other)` 返回合并双方并按 `(Type, Location.String(), GrammarSnippet)` 去重的新报告，保留首次出现且不修改任一输入。」

## sqlite-utils 安全导入模式

为 sqlite-utils 增加安全导入模式：导入前建立检查点，失败时回滚，支持不变量校验、结构化结果、CSV/JSON 导入与 CLI 管理命令，并补齐文档示例。

目标是为 sqlite-utils 提供安全导入模式，使批量写入与 CSV/JSON 导入在失败时可回滚，并可用不变量校验数据。用户面开关统一命名为 safe_mode / --safe-mode。

做法与接口：未启用安全导入时 create_import_checkpoint() 抛 SafeImportNotEnabledError；已 finalize 的 commit/rollback 抛 CheckpointNotActiveError；未知或已清理 id 抛 CheckpointNotFoundError。rollback_to_checkpoint(id) 后该 id 被 finalize，后续对同一 id 的 rollback/commit 因 inactive 失败。cleanup_checkpoint(id) 仅移除活跃/已知检查点，未知或已清理 id 返回 not-found。手动 commit_checkpoint(id) 只 finalize/release，不做隐式全表校验（无 table 参数）。

批量接口：safe_bulk_upsert 显式接收 pk 且位于 strict 之前，形如 db.safe_bulk_upsert(table, records, pk, strict=False, ...)。strict=False 时 safe_bulk_insert、safe_bulk_upsert、import_csv(... safe_mode=True ...)、import_json(... safe_mode=True ...) 成功返回 {"success": True}；回滚时返回 {"success": False, "checkpoint_id": "...", "failures": [...], "error_report": "..."}，普通 insert/SQL 错误的 failures 可为空。strict=True 时回滚后抛出，不变量失败的错误需提及 validation/invariant。

CSV 导入：Database.import_csv() 的 source 接受路径字符串，如 db.import_csv("table_name", "path/to/file.csv", safe_mode=True)，文件打开与整个导入都在检查点内；现同时接受路径字符串/Path 与 file-like。测试确认路径导入成功、不变量触发恢复、缺失路径返回结构化失败且不残留表。

不变量：db.validate_import_invariants(table) 返回 {"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}，不抛异常、不返回 None，求值时的 SQL 错误也进入 failures。不变量 SQL 以 SELECT 开头时取首行首列作真值，否则作为针对该表的表达式处理，支持聚合表达式。不要求用户提供稳定名称或消息，由系统生成不透明 id；list_import_invariants() 返回 {id, expression} 条目。

CLI：新增 enable-safe-import、disable-safe-import、add-import-invariant、remove-import-invariant、list-import-invariants、validate-import-invariants。list-import-invariants 打印 id + SQL；validate-import-invariants 始终退出 0，清楚显示通过/失败并列出失败的不变量 id。CLI 指南已为 insert、upsert、bulk 补带真实 --safe-mode 标志的可复制示例。

进展：CSV 路径修订提交 32afdd3（address feedback: CSV path source），文档修订提交 ae14cb2（address feedback: safe mode examples），工作树干净。已在 ae14cb2 发布，实现检查点、不变量、结构化校验/结果、CSV/JSON 导入、CLI 命令与文档；1052 通过、16 跳过，文档构建、codespell 与文档命令测试通过。

### Decisions

- `db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不抛异常、不返回 None；不变量求值时的 SQL 错误也进入 failures。
  - Earlier (superseded): 不变量持久化存储在数据库中以便跨运行保留，不先做回调 API；内置 sqlite checks 可用，但重点是存储的表级不变量在写入后由安全模式校验。
  - Earlier (superseded): 不变量 API 放在 `sqlite_utils.Database` 而非 `Table`，形状为 `db.add_import_invariant(table, sql)`、`db.remove_import_invariant(table, invariant_id)`、`db.list_import_invariants(table)`、`db.validate_import_invariants(table)`。
- 回滚时安全操作返回 `{"success": False, "checkpoint_id": "...", "failures": [...], "error_report": "..."}`；普通 insert/SQL 错误 `failures` 可为空。
- `strict=False` 时 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`、`import_csv(... safe_mode=True ...)`、`import_json(... safe_mode=True ...)` 成功返回 `{"success": True}`。
- `safe_bulk_upsert` 需显式接收 `pk` 且位于 `strict` 之前，形如 `db.safe_bulk_upsert(table, records, pk, strict=False, ...)`。
  - Earlier (superseded): Python 侧提供显式方法 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`，import helpers 接受 `safe_mode=False`。
- 不要求用户提供稳定名称或消息，由系统生成不透明 id；`list_import_invariants()` 返回形如 `{id, expression}` 的条目。

### Progress

- 2026-11-26: cattrs-compositional-changelog-user 将结论从「不变量持久化存储在数据库中以便跨运行保留，不先做回调 API；内置 sqlite checks 可用，但重点是存储的表级不变量在写入后由安全模式校验。」改为「不变量 API 放在 `sqlite_utils.Database` 而非 `Table`，形状为 `db.add_import_invariant(table, sql)`、`db.remove_import_invariant(table, invariant_id)`、`db.list_import_invariants(table)`、`db.validate_import_invariants(table)`。」
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「不变量 API 放在 `sqlite_utils.Database` 而非 `Table`，形状为 `db.add_import_invariant(table, sql)`、`db.remove_import_invariant(table, invariant_id)`、`db.list_import_invariants(table)`、`db.validate_import_invariants(table)`。」改为「`db.validate_import_invariants(table)` 返回 `{"valid": bool, "failures": [{"id": "...", "expression": "...", "error": "..."}]}`，不抛异常、不返回 None；不变量求值时的 SQL 错误也进入 failures。」
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「安全导入仍可消费校验结果决定回滚/抛错，但公开方法本身应是报告式。」改为「`strict=True` 时回滚后抛出；不变量失败的错误需提及 validation/invariant。」
- 2026-11-26: cattrs-compositional-changelog-user 将结论从「Python 侧提供显式方法 `safe_bulk_insert(...)`、`safe_bulk_upsert(...)`，import helpers 接受 `safe_mode=False`。」改为「`safe_bulk_upsert` 需显式接收 `pk` 且位于 `strict` 之前，形如 `db.safe_bulk_upsert(table, records, pk, strict=False, ...)`。」
- 2026-11-26: 签名修订提交为 `e31d5ed`（`address feedback: upsert signature`），`safe_bulk_upsert(self, table, records, pk, strict=False, **upsert_options)` 同时支持位置调用与既有关键字形式。

## 异步搜索默认防抖与取消

为异步 autocomplete 增加默认防抖与取消：resolver 获得 AbortSignal，新搜索、缓存命中、too-short 状态及 submit/cancel/close 会中止并丢弃旧工作，AbortError 不作为 loadError 暴露。

做法：resolver 接收 AbortSignal；新搜索、缓存命中、too-short 状态中止并丢弃旧工作；submit/cancel/close 中止在途请求并清除 debounce/retry/min-duration 定时器与瞬态状态；AbortError 被忽略而不作为 loadError 暴露。loadingMinDuration 从实际 resolver fetch 开始计时，而非 loading 开始或防抖计时器调度，需单独跟踪 fetch 起始时间用于最短时长延迟。staleWhileRevalidate 缓存命中时保留显示缓存选项，但后台重新获取期间置 loading = true，刷新结束后清除。进展：debounce 默认值修正已提交为 1eabdb5；SWR loading 修正已提交为 284ad7d；loadingMinDuration 计时修正已提交为 d564368；取消生命周期文档已提交为 a53cd7d；以上工作区均干净。已在 a53cd7d 发布：新增可配置异步 autocomplete resolver、取消、缓存、重试、防抖与状态 API，更新两个 styled wrapper 与文档，聚焦测试、构建、格式化与 TypeScript 通过，工作区干净且未修改测试文件。计划：异步取消文档需说明上述 AbortSignal、中止丢弃、定时器与瞬态状态清除及 AbortError 忽略行为。

### Decisions

- 异步取消文档需说明：resolver 获得 AbortSignal；新搜索/缓存命中/too-short 状态中止并丢弃旧工作；submit/cancel/close 中止在途请求并清除 debounce/retry/min-duration 定时器与瞬态状态；AbortError 被忽略而不作为 loadError 暴露。
- loadingMinDuration 从实际 resolver fetch 开始计时，而非 loading 开始/防抖计时器调度；需单独跟踪 fetch 起始时间用于最短时长延迟。

### Progress

- 2026-11-26: 已在 a53cd7d 发布：新增可配置异步 autocomplete resolver、取消、缓存、重试、防抖与状态 API，更新两个 styled wrapper 与文档，聚焦测试、构建、格式化与 TypeScript 通过，工作区干净且未修改测试文件。
