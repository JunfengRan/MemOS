# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## 求值取消句柄 API

`load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。

`load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。
`cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 和模块 promise 拒绝暴露同一对象/符号身份，不得用快照或字符串替代。
`EvaluationHandle` 必须实现 Boa 的 GC capture traits，可直接用于 `NativeFunction::from_copy_closure_with_captures` 等引擎回调捕获，同时保留克隆/共享取消行为。
祖先已取消时，后代调用 `cancel()` 或 `cancel_with_reason()` 必须返回 `false`，且不得替换或覆盖继承的取消原因；并发父子竞争同样适用。
已取消的关联作业必须在启动前跳过，不得返回 `EngineError::Cancelled` 使 `SimpleJobExecutor` 清空队列；排空过程中已启动的作业可完成，后续同句柄作业跳过且不阻塞无关作业。
`Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄、使用 `(handle, context)`，直接返回 promise。
脚本入口改为 `Script::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context)`，`&self` 后参数为 `(handle, context)`，句柄保持借用。
已取消句柄下 enqueue 立即失败且不加入作业。
已取消句柄下 run 立即失败且不排空队列。
`Context` 增加 `new_evaluation_handle`、`new_child_evaluation_handle`、`eval_with_evaluation(source, &handle)`、`enqueue_job_with_evaluation(job, &handle)`、`run_jobs_with_evaluation(&handle)`。
三个操作方法返回可失败结果，匹配各自非句柄版本的结果类别。
`EvaluationHandle` 暴露 `cancel() -> bool`、`cancel_with_reason(reason: impl Into<JsValue>) -> bool`、`is_cancelled() -> bool`、`cancellation_reason(context) -> Option<JsValue>`、`child() -> EvaluationHandle`。
无原因路径产生含 `AbortError` 的 Error-like 值。
保留现有 API 可用，与新增带句柄 API 并存。
内部存线程安全擦除表示，上下文线程物化为 JsValue；对象原因快照为显示形式，原始原因精确保留
`EvaluationHandle` 已实现 Boa 的 `Trace`/`Finalize` 捕获接口，实际使用句柄的 `NativeFunction::from_copy_closure_with_captures` 可编译运行，克隆/共享取消行为不变。
原因注册表在所属运行时线程保留原始 `JsValue`，共享状态只存线程安全令牌；验证确认 `cancellation_reason` 保留对象指针身份、符号身份，已取消模块的拒绝 promise 也保留同一对象身份。
customer-delivery-contextual-preferences-user 将结论从「已取消句柄下模块 `evaluate_with_evaluation` 返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。」改为「`cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 和模块 promise 拒绝暴露同一对象/符号身份，不得用快照或字符串替代。」
受句柄管理的模块生命周期改为显式阶段协调；运行时检查在 load 后、link/evaluate 协调作业前取消，返回的 promise 以同一对象身份拒绝，模块全局副作用未发生，队列执行成功。
最终提交为 `e6490517`，工作树干净，未修改测试文件；格式化、all-features 检查、严格 Clippy、聚焦测试、doctests 与运行时场景均通过。

### Decisions

- `Context` 增加 `new_evaluation_handle`、`new_child_evaluation_handle`、`eval_with_evaluation(source, &handle)`、`enqueue_job_with_evaluation(job, &handle)`、`run_jobs_with_evaluation(&handle)`。
- 无原因路径产生含 `AbortError` 的 Error-like 值。
- `load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。
- `cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 和模块 promise 拒绝暴露同一对象/符号身份，不得用快照或字符串替代。
  - Earlier (superseded): `Module::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsResult<JsPromise>`，借用句柄并使用 `(handle, context)`。
  - Earlier (superseded): 已取消句柄下模块 `evaluate_with_evaluation` 返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。
- `Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄、使用 `(handle, context)`，直接返回 promise。

### Progress

- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`Module::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsResult<JsPromise>`，借用句柄并使用 `(handle, context)`。」改为「已取消句柄下模块 `evaluate_with_evaluation` 返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。」
- 2026-11-26: 已取消模块场景现返回 `Ok(JsPromise)`，状态为 `PromiseState::Rejected`，拒绝值为 `cancellation_reason` 产生的精确自定义字符串原因，不再直接返回不可捕获引擎错误；外部生命周期断言与严格引擎 Clippy 通过。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「后代句柄暴露首个有效的本地/继承取消原因。」改为「祖先已取消时，后代调用 `cancel()` 或 `cancel_with_reason()` 必须返回 `false`，且不得替换或覆盖继承的取消原因；并发父子竞争同样适用。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「已取消句柄下模块 `evaluate_with_evaluation` 返回 `Ok(rejected_promise)`，拒绝值使用 `handle.cancellation_reason(context)` 的同一调用方可见值，含自定义原因。」改为「`cancel_with_reason` 必须保留调用方实际引擎值，使 `cancellation_reason(context)` 和模块 promise 拒绝暴露同一对象/符号身份，不得用快照或字符串替代。」

## SWR 与搜索阈值重试

为共享 autocomplete 选项增加可选 `loadingMessage` 和 `noResultsMessage` 覆盖，并在 `autocomplete` 与 `autocompleteMultiselect` 中使用，替代硬编码消息。

为共享 autocomplete 选项增加可选 `loadingMessage` 和 `noResultsMessage` 覆盖，并在 `autocomplete` 与 `autocompleteMultiselect` 中使用，替代硬编码消息。
`loadingMinDuration` 的已用/剩余时间计算改用单调时钟（`performance.now()` 或等价物），不用 `Date.now()`，使墙钟跳变不影响延迟预算。
在 submit、cancel 或 close 时，`#abortLookup()` 需连同 `isLoading`、`loadError` 一起重置 `searchTooShort` 和 `retryCount`。
新 fetch 或关闭 prompt 必须取消待执行的最小持续时间定时器，两个 wrapper 需透传该选项。
增加可选 `fallbackOptions`：所有重试耗尽且 `loadError` 已设置时，将其展示在 `filteredOptions`；无 fallback 时列表保持为空；并透传两个 wrapper。
增加重试支持：`maxRetries`、`retryDelay`、`retryBackoff`（`'linear'` 默认或 `'exponential'`），以及公开 `retryCount`；重试期间保持 loading 为 true。
linear 退避每次使用基础延迟，exponential 退避每次尝试翻倍。
两个 wrapper 在 `searchTooShort` 为 true 时显示 `Type at least ${minSearchLength} characters`，不再渲染“No matches found”。
增加 `minSearchLength`：非空且短于限制的输入需中止/作废在途 fetch、跳过 resolver、清空 `filteredOptions` 并置公开 `searchTooShort = true`。
空输入必须始终 fetch，合法输入应重置 `searchTooShort` 标志。
增加可选 `staleWhileRevalidate`，依赖 `cacheResults`；缓存命中时立即展示缓存选项并启动后台 refetch，期间保持 `loading` 为 true，完成后用最新结果更新缓存和 UI。
隔离渲染覆盖时关闭 debounce
提交 `aa6c330` 增加每次 fetch 的最小 loading 时长和可取消的延迟结算，并透传两个 wrapper。
customer-delivery-contextual-preferences-user 将结论从「新查询取代或关闭 prompt 时，必须清除待执行的重试定时器。」改为「新 fetch 或关闭 prompt 必须取消待执行的最小持续时间定时器，两个 wrapper 需透传该选项。」
提交 `7985e94` 在终止清理时重置所有瞬态异步状态。
customer-delivery-contextual-preferences-user 将结论从「增加 `loadingMinDuration`，默认 `0`：保持 loading 为 true 并延迟应用结果，直到自 fetch 开始起该时长已过。」改为「`loadingMinDuration` 的已用/剩余时间计算改用单调时钟（`performance.now()` 或等价物），不用 `Date.now()`，使墙钟跳变不影响延迟预算。」
提交 `cc5c080` 为两个 wrapper 渲染器增加共享的 `loadingMessage` 和 `noResultsMessage` 覆盖。

### Decisions

- 增加可选 `staleWhileRevalidate`，依赖 `cacheResults`；缓存命中时立即展示缓存选项并启动后台 refetch，期间保持 `loading` 为 true，完成后用最新结果更新缓存和 UI。
- 增加重试支持：`maxRetries`、`retryDelay`、`retryBackoff`（`'linear'` 默认或 `'exponential'`），以及公开 `retryCount`；重试期间保持 loading 为 true。
- 在 submit、cancel 或 close 时，`#abortLookup()` 需连同 `isLoading`、`loadError` 一起重置 `searchTooShort` 和 `retryCount`。
- 增加可选 `fallbackOptions`：所有重试耗尽且 `loadError` 已设置时，将其展示在 `filteredOptions`；无 fallback 时列表保持为空；并透传两个 wrapper。

### Experiences

- 验证 wrapper 的 loadingMessage/noResultsMessage 覆盖渲染｜首次探针在第二次 resolver 运行前检查了空状态输出｜隔离渲染覆盖时关闭 debounce

### Progress

- 2026-11-26: 提交 `b231143` 增加可选 stale-while-revalidate 行为，由结果缓存门控并透传两个 wrapper。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「增加 `loadingMinDuration`，默认 `0`：保持 loading 为 true 并延迟应用结果，直到自 fetch 开始起该时长已过。」改为「`loadingMinDuration` 的已用/剩余时间计算改用单调时钟（`performance.now()` 或等价物），不用 `Date.now()`，使墙钟跳变不影响延迟预算。」

## loading 状态与同步结算

修复 AutocompletePrompt 的 loading 状态与同步结算语义：非 thenable resolver 立即结算，AbortError 立即清除 loading 且不改动结果与缓存，close() 在基类 teardown 前完成异步清理，公开状态统一为 loading。

目标：统一 AutocompletePrompt 的 loading 状态与结算时机，使同步 resolver 立即结算，异常与中止路径不污染 retry/loading/minimum-duration 行为。做法与进展：在 AutocompletePrompt 中覆写 close()，先运行 #abortLookup() 再委托 super.close()，确保每条关闭路径都清理定时器、中止信号并重置瞬态状态（75de238）。AbortError 走独立立即结算路径：置 loading false 并返回，不改变结果、loadError、fallback 或缓存状态，也不等待 loadingMinDuration（b0671ff）。非 thenable resolver 无论是否配置异步生命周期选项都立即结算，loadingMinDuration 只在检测到 thenable 后应用（c1d7b02）；返回前抛错完全脱离 retry/loading/minimum-duration 行为（8adfe5c）。核心公开状态统一命名为 loading，在所有 in-flight、debounce、retry、min-duration、SWR 状态下保持 true，两个 wrapper 改为读取 this.loading，不再仅暴露 isLoading。保留单次检查并直接在该检查上分支，在各分支内设置模式。Agent 报告已在 commit 75de238 实现并获维护者批准，工作树干净、未修改测试文件。

### Decisions

- `AbortError` 立即处理：置 `loading` false 并返回，不改变结果、`loadError`、fallback 或缓存状态，也不等待 `loadingMinDuration`。
- 核心公开状态统一命名为 `loading`，在所有 in-flight、debounce、retry、min-duration、SWR 状态下保持 true；两个 wrapper 改为读取 `this.loading`，不再仅暴露 `isLoading`。
- 非 thenable resolver 无论是否配置异步生命周期选项都必须立即结算；`loadingMinDuration` 处理只在检测到 thenable 后应用。

### Progress

- 2026-11-26: Commit `c1d7b02` 将 minimum-duration 行为限制在检测到的 thenable 上，恢复同步完全立即结算。
- 2026-11-26: Commit `8adfe5c` 使返回前抛错完全脱离 retry/loading/minimum-duration 行为。
- 2026-11-26: Commit `b0671ff` 为 `AbortError` 提供独立的立即、保留状态的结算路径。

## 按 origin 的 fetch 熔断器

为按 origin 的 fetch 熔断器补齐 half-open 并发探针上限与 hook 异常计数语义，使熔断器与 $fetch、createFetch({ fetch }) 及 .create() 派生客户端一致工作。

目标：为按 origin 的 fetch 熔断器增加 half-open 并发探针限制，并明确 hook 抛出时的失败计数语义，保证与 $fetch、createFetch({ fetch }) 以及 .create() 派生客户端一致工作。做法与进展：CircuitBreakerOptions 新增可选 halfOpenMaxRequests，默认 1，按 origin 限制并发 half-open 探针数量；每个 half-open 槽位在内部重试期间保持占用，直到该逻辑请求的完整重试链结束；超出 halfOpenMaxRequests 的额外探针以正常 open-circuit 错误快速失败。公共配置字段用 threshold 而非 failureThreshold，类型、option 解析和 README 示例同步改名，默认值保持 5。熔断器沿用现有错误约定，option 与类型贴合仓库现有模式，不新造公共错误类。onResponseError 抛出时该异常恰好计一次失败，保留原 hook 异常，half-open 探针重开并重启冷却；该路径已用非熔断状态 400 响应验证通过：保留异常、恰好一次计数、half-open 重启。提交 42966ab（address feedback: response hooks）与 1f044b5（address feedback: response error hooks）就绪，工作树干净，后者全量验证通过。

### Decisions

- 熔断器需与 `$fetch`、`createFetch({ fetch })` 以及 `.create()` 派生客户端一致工作。
- `CircuitBreakerOptions` 新增可选 `halfOpenMaxRequests`，默认 `1`，按 origin 限制并发 half-open 探针数量。
- 公共配置字段用 `threshold` 而非 `failureThreshold`，类型、option 解析和 README 示例同步改名，默认值保持 `5`。
- `onResponseError` 抛出时该异常恰好计一次失败，保留原 hook 异常，half-open 探针重开并重启冷却。
  - Earlier (superseded): body-read 与 `parseResponse` 异常对逻辑请求恰好计一次失败，包括重开 half-open 熔断并重启其冷却。
  - Earlier (superseded): 底层 fetch 拒绝且 `onRequestError` 抛出时，逻辑失败恰好计一次，保留 hook 异常，half-open 探针重开并重启冷却。
  - Earlier (superseded): `onResponse` 抛出时该异常恰好计一次失败，保留原 hook 异常，half-open 探针重开并重启冷却。

### Progress

- 2026-11-26: `failureThreshold` 改名为 `threshold` 已完成并验证：无残留引用，`threshold: 1` 行为检查通过，全量测试与构建通过。
- 2026-11-26: 提交 `5aff4db`（`address feedback: request error hooks`）就绪，工作树干净。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「body-read 与 `parseResponse` 异常对逻辑请求恰好计一次失败，包括重开 half-open 熔断并重启其冷却。」改为「底层 fetch 拒绝且 `onRequestError` 抛出时，逻辑失败恰好计一次，保留 hook 异常，half-open 探针重开并重启冷却。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「底层 fetch 拒绝且 `onRequestError` 抛出时，逻辑失败恰好计一次，保留 hook 异常，half-open 探针重开并重启冷却。」改为「`onResponse` 抛出时该异常恰好计一次失败，保留原 hook 异常，half-open 探针重开并重启冷却。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`onResponse` 抛出时该异常恰好计一次失败，保留原 hook 异常，half-open 探针重开并重启冷却。」改为「`onResponseError` 抛出时该异常恰好计一次失败，保留原 hook 异常，half-open 探针重开并重启冷却。」

## cond 支持 ValidatedLikeN

为 returns.methods.cond 增加 ValidatedLikeN 的 dispatch 分支，使条件失败时走 from_failure(error_value)。

在 returns.methods.cond 中新增 ValidatedLikeN 的 dispatch 分支，位置放在 container_type.empty 回退之前，并保留现有分支不变。条件失败时使用 from_failure(error_value) 处理错误值。当前已完成上述分支与失败路径的改动，现有分支保持不变。

### Decisions

- `returns.methods.cond` 增加 `ValidatedLikeN` 的 dispatch 分支，位置在 `container_type.empty` 回退之前，保留现有分支。
- `returns.methods.cond` 中条件失败时使用 `from_failure(error_value)`。
