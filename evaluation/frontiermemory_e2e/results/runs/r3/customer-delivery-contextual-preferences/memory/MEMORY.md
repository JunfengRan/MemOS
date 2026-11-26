# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## 异步 search-as-you-type 解析

为异步 search-as-you-type 增加可配置 debounce、thenable 检测、AbortSignal 取消、loadError 暴露与有界缓存，避免过期结果覆盖缓存状态。

目标：让异步 search-as-you-type 的解析可取消、可去抖、可缓存，并正确暴露错误。做法与进展：core 和两个 wrapper 增加可配置 debounceMs，默认 100–300ms，新查询先取消上一个 debounce 再调用 resolver；提交 893a253 采用 200ms 默认值并经两个 styled wrapper 转发，保留初始/静态立即行为并支持 debounceMs: 0。异步检测改为调用一次 resolver 后检查返回值是否 thenable（result?.then 是函数），该次调用即首次 fetch；提交 99eb4e2 用 thenable 检测替换 instanceof Promise。resolver 以 options(search, { signal }) 调用，signal 为该次 fetch 的 AbortSignal；提交 8dc88b7 新增并导出 AutocompleteResolverContext，拓宽两个 styled autocomplete 选项类型，在 core 调用中转发 { signal }，并在查询被取代或 prompt 关闭时中止每查询 signal。提交 cd02d59 暴露 loadError，静默忽略 name 为 'AbortError' 的错误，把当前非 abort 失败转成字符串写入 loadError，两条路径都清除 loading，abort 不得设置 loadError，并在两个 styled autocomplete 变体中渲染非 abort 失败。提交 947d4e8 增加可选 cacheResults、以 maxCacheSize 为上限的缓存和公开 clearCache()，按搜索字符串缓存；非 SWR 缓存命中立即返回且不再调用 resolver，并使在途查询失效/中止，以免其结果覆盖缓存状态。测试方面让模拟查询耗时超过超时，确保在加载中确定中止并执行 finally。计划：事实材料未写明后续安排。

### Decisions

- 异步检测改为调用一次 resolver 后检查返回值是否 thenable（`result?.then` 是函数），该次调用必须就是首次 fetch，不能为检测再调一次。
- 暴露 `loadError`；静默忽略 `name` 为 `'AbortError'` 的错误；把当前非 abort 失败转成字符串写入 `loadError`；两条路径都清除 `loading`，abort 不得设置 `loadError`。
- resolver 以 `options(search, { signal })` 调用，`signal` 是该次 fetch 的 `AbortSignal`；先加到 core 和两个 wrapper 的类型与转发。
- core 和两个 wrapper 增加可配置 `debounceMs`，默认 100–300ms；新查询要先取消上一个 debounce 再调用 resolver。

### Progress

- 2026-11-26: 提交 `99eb4e2` 用 thenable 检测替换 `instanceof Promise`，针对单次存储的 resolver 结果判断。

## loadingMinDuration 最小时长

`loadingMinDuration` 的已用时间计算改用单调时钟（`performance.now()` 或等价物），与其它已用时长路径一致，避免墙钟跳变影响延迟预算。

`loadingMinDuration` 的已用时间计算改用单调时钟（`performance.now()` 或等价物），与其它已用时长路径一致，避免墙钟跳变影响延迟预算。
`#abortLookup()` 在 submit、cancel 或 close 时除 `isLoading`、`loadError` 外还要重置 `searchTooShort` 和 `retryCount`。
新增可选配置项 `loadingMinDuration`，默认 `0`：从 fetch 开始计时，在达到该时长前保持 loading 为 true 并延迟应用结果。
两个 wrapper 都需要透传 `loadingMinDuration` 选项。
新的 fetch 或 prompt 关闭必须取消任何待定的最小时长计时器。
提交 `aa6c330` 增加按 fetch 的最小时长加载与可取消的延迟结算，并透传两个 wrapper。
已用时长路径的起止与剩余预算改用 `performance.now()`。
提交 `7985e94` 在终止清理时重置全部瞬态异步状态。

### Decisions

- `loadingMinDuration` 的已用时间计算改用单调时钟（`performance.now()` 或等价物），与其它已用时长路径一致，避免墙钟跳变影响延迟预算。
- `#abortLookup()` 在 submit、cancel 或 close 时除 `isLoading`、`loadError` 外还要重置 `searchTooShort` 和 `retryCount`。

## Boa 求值取消能力

`load_link_evaluate_with_evaluation` 需在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并用 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。

`load_link_evaluate_with_evaluation` 需在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并用 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。
`cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 与模块 promise 拒绝暴露同一对象/symbol 身份，不得用显示字符串快照或重建 symbol 替代。
`EvaluationHandle` 需实现 Boa 的 GC 捕获 trait，可直接用于 `NativeFunction::from_copy_closure_with_captures` 等引擎回调捕获，同时保留克隆/共享取消行为。
首个生效原因需覆盖父子并发竞争：并发取消时以先取得共享树锁的操作为准，后到的父取消不得覆盖子已生效的本地原因。
祖先已取消时，对后代调用 `cancel()` 或 `cancel_with_reason()` 必须返回 `false`，且不得替换或覆盖继承原因。
排空过程中已启动的作业可以完成，但同一已取消句柄的后续作业应被跳过，且不清空、不阻塞无关排队作业。
已取消的关联作业必须在启动前跳过，不得返回 `EngineError::Cancelled` 使 `SimpleJobExecutor` 中止并清空队列。
脚本入口改为 `Script::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context)`，`&self` 之后参数为 `(handle, context)`，句柄保持借用。
`Context` 公开面增加 `Context::new_evaluation_handle`、`Context::new_child_evaluation_handle`、`Context::eval_with_evaluation(source, &handle)`、`Context::enqueue_job_with_evaluation(job, &handle)`、`Context::run_jobs_with_evaluation(&handle)`。
三个操作方法需返回与其非句柄结果类别匹配的可失败结果。
已取消句柄下 run 必须立即失败且不排空队列。
已取消句柄下 enqueue 必须立即失败且不加入作业。
无原因路径应产生含 `AbortError` 的 Error-like 值。
`EvaluationHandle` 公开面改为 `cancel() -> bool`、`cancel_with_reason(reason: impl Into<JsValue>) -> bool`、`is_cancelled() -> bool`、`cancellation_reason(context) -> Option<JsValue>`、`child() -> EvaluationHandle`。
在进入作业闭包/future 前检查作用域，启动后的取消归一化为跳过
共享树锁下先检查完整祖先链再存储，先取得锁者生效
线程安全 token 加运行时线程原因注册表保存原始 JsValue
customer-delivery-contextual-preferences-user 将结论从「已取消句柄下模块 `evaluate_with_evaluation` 应返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。」改为「`cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 与模块 promise 拒绝暴露同一对象/symbol 身份，不得用显示字符串快照或重建 symbol 替代。」
Agent 报告原因注册表在运行时线程保留原始 `JsValue`，外部校验确认 `cancellation_reason` 保留对象指针身份、symbol 身份，已取消模块的拒绝 promise 暴露同一对象身份。
customer-delivery-contextual-preferences-user 将结论从「`Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄、使用 `(handle, context)`，直接返回 promise。」改为「`load_link_evaluate_with_evaluation` 需在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并用 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。」
Agent 报告受控生命周期改为显式阶段协调，运行时检查在 load 后、link/evaluate 协调作业前取消，返回 promise 以同一对象身份拒绝，模块全局副作用未发生，队列执行成功且严格 Clippy 通过。
Agent 报告已实现并获维护者批准，最新提交为 `e6490517`，工作树干净且未修改测试文件。

### Decisions

- 无原因路径应产生含 `AbortError` 的 Error-like 值。
- `load_link_evaluate_with_evaluation` 需在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并用 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。
  - Earlier (superseded): `Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄、使用 `(handle, context)`，直接返回 promise。
- `Context` 公开面增加 `Context::new_evaluation_handle`、`Context::new_child_evaluation_handle`、`Context::eval_with_evaluation(source, &handle)`、`Context::enqueue_job_with_evaluation(job, &handle)`、`Context::run_jobs_with_evaluation(&handle)`。
- `cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 与模块 promise 拒绝暴露同一对象/symbol 身份，不得用显示字符串快照或重建 symbol 替代。
  - Earlier (superseded): `Module::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsResult<JsPromise>`，借用句柄并使用 `(handle, context)`。
  - Earlier (superseded): 已取消句柄下模块 `evaluate_with_evaluation` 应返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。
- `EvaluationHandle` 需实现 Boa 的 GC 捕获 trait，可直接用于 `NativeFunction::from_copy_closure_with_captures` 等引擎回调捕获，同时保留克隆/共享取消行为。

### Progress

- 2026-11-26: 显式 `Context` API 运行时验证通过：已取消 enqueue 在加入作业前返回，已取消 run 在调用执行器前返回，队列作业保留供后续正常 `run_jobs` 使用。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`Module::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsResult<JsPromise>`，借用句柄并使用 `(handle, context)`。」改为「已取消句柄下模块 `evaluate_with_evaluation` 应返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。」
- 2026-11-26: Agent 报告 `EvaluationHandle` 已实现 Boa 的 `Trace`/`Finalize` 捕获接口，实际 `NativeFunction::from_copy_closure_with_captures` 使用句柄可编译运行，克隆/共享取消行为不变。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「已取消句柄下模块 `evaluate_with_evaluation` 应返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。」改为「`cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 与模块 promise 拒绝暴露同一对象/symbol 身份，不得用显示字符串快照或重建 symbol 替代。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄、使用 `(handle, context)`，直接返回 promise。」改为「`load_link_evaluate_with_evaluation` 需在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并用 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。」

## staleWhileRevalidate 缓存刷新

为结果缓存增加可选的 staleWhileRevalidate 行为：缓存命中时立即返回缓存选项，同时后台重新获取，期间 loading 保持 true，完成后更新缓存与 UI。该行为依赖 cacheResults，提交 b231143 已实现并转发到两个 wrapper。

目标：在已有结果缓存基础上增加 opt-in 的 stale-while-revalidate 刷新能力，兼顾缓存命中的即时响应与数据新鲜度。做法：新增可选参数 staleWhileRevalidate，它依赖 cacheResults；缓存命中时立即返回缓存选项，同时启动后台重新获取，期间保持 loading 为 true，完成后用最新结果更新缓存和 UI。进展：提交 b231143 增加 opt-in stale-while-revalidate 行为，由结果缓存门控，并转发到两个 wrapper。当前该行为为可选开启，未开启时保持原有缓存语义。

### Decisions

- 增加可选 `staleWhileRevalidate`，它依赖 `cacheResults`；缓存命中时立即返回缓存选项，同时启动后台重新获取，期间保持 `loading` 为 true，完成后用最新结果更新缓存和 UI。

### Progress

- 2026-11-26: 提交 `b231143` 增加 opt-in stale-while-revalidate 行为，由结果缓存门控，并转发到两个 wrapper。

## fetch 按 origin 熔断器

为 fetch 增加按 origin 生效的 opt-in 熔断器，支持 $fetch、createFetch 与 .create() 派生客户端共享状态，并补充 URL 输入、错误归一化与 README 文档。

实现按 origin 生效的 opt-in 熔断器：通过请求选项 circuitBreaker: true 或配置对象启用，与 $fetch、createFetch({ fetch }) 及 .create() 派生客户端一致工作。对象形式 CircuitBreakerOptions 中 threshold 与 cooldown 必填，仅 halfOpenMaxRequests 和 failureStatusCodes 可选；circuitBreaker: true 保持全部默认值，threshold 默认 5。half-open 槽位在内部重试期间保持占用至完整重试链结束；onResponseError 抛错时按逻辑请求恰好计一次失败，保留原 hook 异常，并使 half-open 探针重新打开并重启冷却。被拦截请求始终以包含 Circuit breaker is open 的消息拒绝，即使 onRequestError 抛错也不替换该错误，同时跳过底层 fetch。open-circuit 失败沿用现有归一化 FetchError 路径，不新增公开错误类。公开 FetchRequest 类型包含 URL，使 $fetch、raw、createFetch 均接受 URL 输入。遵守不修改 /tests 下测试文件的约束，不新增自动化熔断测试。提交 ce436bd、416411b、44bf3ab 完成，最终交付于 44bf3ab：28/28 测试通过、构建通过、工作树干净。

### Decisions

- 熔断器为 opt-in、按 origin 生效，通过请求选项 `circuitBreaker: true` 或配置对象启用，需与 `$fetch`、`createFetch({ fetch })` 及 `.create()` 派生客户端一致工作。
- 对象形式的 `CircuitBreakerOptions` 中 `threshold` 与 `cooldown` 为必填，仅 `halfOpenMaxRequests` 和 `failureStatusCodes` 可选；`circuitBreaker: true` 保持全部默认值。
  - Earlier (superseded): `CircuitBreakerOptions` 新增可选 `halfOpenMaxRequests`，默认 `1`，按 origin 限制并发 half-open 探针数量。
- open-circuit 失败沿用现有归一化 `FetchError` 路径，不新增公开错误类；option/types 遵循仓库现有模式。
- 公开配置字段命名为 `threshold`（不是 `failureThreshold`），默认值保持 `5`，需同步更新类型、选项解析和 README 示例。
- `onResponseError` 抛错时按逻辑请求恰好计一次失败，保留原 hook 异常，并使 half-open 探针重新打开并重启冷却。
  - Earlier (superseded): body-read 与 `parseResponse` 异常按逻辑请求恰好计一次失败，包括重新打开 half-open 熔断并重启冷却。
  - Earlier (superseded): 底层 fetch 拒绝且 `onRequestError` 抛错时，按逻辑请求恰好计一次失败，保留 hook 异常，并使 half-open 探针重新打开并重启冷却。
  - Earlier (superseded): `onResponse` 抛错时按逻辑请求恰好计一次失败，保留原 hook 异常，并使 half-open 探针重新打开并重启冷却。

### Progress

- 2026-11-26: 完成 `failureThreshold` 到 `threshold` 的重命名并验证：无 `failureThreshold` 残留，`threshold: 1` 行为检查通过，全量测试/构建通过。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「底层 fetch 拒绝且 `onRequestError` 抛错时，按逻辑请求恰好计一次失败，保留 hook 异常，并使 half-open 探针重新打开并重启冷却。」改为「`onResponse` 抛错时按逻辑请求恰好计一次失败，保留原 hook 异常，并使 half-open 探针重新打开并重启冷却。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`onResponse` 抛错时按逻辑请求恰好计一次失败，保留原 hook 异常，并使 half-open 探针重新打开并重启冷却。」改为「`onResponseError` 抛错时按逻辑请求恰好计一次失败，保留原 hook 异常，并使 half-open 探针重新打开并重启冷却。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「超出 `halfOpenMaxRequests` 的额外探针必须以正常 open-circuit 错误快速失败。」改为「被熔断拦截的请求必须始终以包含 `Circuit breaker is open` 的消息拒绝，即使 `onRequestError` 抛错也不能替换该错误，同时仍跳过底层 fetch。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`CircuitBreakerOptions` 新增可选 `halfOpenMaxRequests`，默认 `1`，按 origin 限制并发 half-open 探针数量。」改为「对象形式的 `CircuitBreakerOptions` 中 `threshold` 与 `cooldown` 为必填，仅 `halfOpenMaxRequests` 和 `failureStatusCodes` 可选；`circuitBreaker: true` 保持全部默认值。」
