# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## loadingMinDuration 与瞬态状态重置

为异步加载新增 loadingMinDuration 选项（默认 0），从 fetch 开始计时，未满时长前保持 loading 为 true 并延迟应用结果；同时统一瞬态异步状态的重置与计时口径。

做法：新增 loadingMinDuration 选项，默认 0，从 fetch 开始计时，时长未满前保持 loading 为 true 并延迟应用结果；新的 fetch 或 prompt 关闭必须取消待定的最小时长计时器；两个 wrapper 都透传该选项。在 submit、cancel 或 close 时重置所有瞬态异步状态，`#abortLookup()` 连同 `isLoading`、`loadError` 一起重置 `searchTooShort` 和 `retryCount`。`loadingMinDuration` 的已用/剩余时间计算改用单调时钟（`performance.now()` 或等价物），与其它 elapsed-duration 路径一致，避免墙钟跳变影响延迟预算。进展：commit `aa6c330` 加入按每次 fetch 计算的最小时长加载与可取消的延迟结算，并透传到两个 wrapper；commit `7985e94` 在终止清理时重置所有瞬态异步状态，elapsed-duration 路径的起点与剩余预算均改用 `performance.now()`。

### Decisions

- 在 submit、cancel 或 close 时重置所有瞬态异步状态；`#abortLookup()` 需连同 `isLoading`、`loadError` 一起重置 `searchTooShort` 和 `retryCount`。
- `loadingMinDuration` 的已用/剩余时间计算改用单调时钟（`performance.now()` 或等价物），与其它 elapsed-duration 路径一致，避免墙钟跳变影响延迟预算。

## fetch 按 origin 熔断器

为 fetch 增加按 origin 生效的熔断器：请求选项支持 circuitBreaker: true 或配置对象，与 $fetch、createFetch({ fetch }) 及 .create() 派生客户端一致工作，.create() 共享状态。

做法：熔断器按 origin 生效，请求选项为 circuitBreaker: true 或配置对象；对象形式 CircuitBreakerOptions 中 threshold 和 cooldown 必填，halfOpenMaxRequests 与 failureStatusCodes 可选，circuitBreaker: true 保留全部默认值。公共配置字段用 threshold 而非 failureThreshold，默认值 5，类型、选项解析和 README 示例同步。熔断沿用现有错误约定，open-circuit 失败走现有归一化 FetchError 路径，不新增公共错误类。被熔断拦截的请求始终以包含 Circuit breaker is open 的消息拒绝，即使 onRequestError 抛出也不能替换该错误，同时仍跳过底层 fetch。onResponseError 抛出时对失败恰好计一次，保留原 hook 异常，并让 half-open 探针重开/重启冷却；每个 half-open 槽位在内部重试期间保持占用。公共请求类型 FetchRequest 从 RequestInfo 扩展为包含 URL，使 $fetch、raw、createFetch 都能接受 URL。

进展：提交 416411b（address feedback: URL requests）完成，公共请求联合类型已与运行时支持的输入一致；提交 44bf3ab（address feedback: required breaker options）完成，对象形式必填项与布尔默认值已分离。已在 44bf3ab 发布：按 origin 熔断器、.create() 共享状态、可配置 half-open 并发、重试感知的失败记账、URL 输入、规范化错误与 README 文档；验证 28/28 测试通过、构建通过、工作树干净。遵守不修改测试文件的约束，未新增 /tests 下的自动化熔断测试。

计划：无。

### Decisions

- 熔断器请求选项为 `circuitBreaker: true` 或配置对象，按 origin 生效，需与 `$fetch`、`createFetch({ fetch })` 及 `.create()` 派生客户端一致工作。
- 对象形式的 `CircuitBreakerOptions` 中 `threshold` 和 `cooldown` 为必填字段，仅 `halfOpenMaxRequests` 与 `failureStatusCodes` 可选；`circuitBreaker: true` 保留全部默认值。
  - Earlier (superseded): `CircuitBreakerOptions` 增加可选 `halfOpenMaxRequests`，默认 `1`，按 origin 限制并发 half-open 探针数。
- 公共配置字段用 `threshold` 而非 `failureThreshold`，默认值保持 `5`，类型、选项解析和 README 示例同步改为 `threshold`。
- 熔断器沿用现有错误约定，open-circuit 失败走现有归一化 `FetchError` 路径，不新增公共错误类；option/types 贴合仓库现有模式。
- `onResponseError` 抛出时对失败恰好计一次，保留原 hook 异常，并让 half-open 探针重开/重启冷却。
  - Earlier (superseded): body-read 与 `parseResponse` 异常须对逻辑请求恰好计一次失败，包括重开 half-open 熔断并重启冷却。
  - Earlier (superseded): 底层 fetch 拒绝且 `onRequestError` 抛出时，对逻辑失败恰好计一次，保留 hook 异常，并让 half-open 探针重开/重启冷却。
  - Earlier (superseded): `onResponse` 抛出时对失败恰好计一次，保留原 hook 异常，并让 half-open 探针重开/重启冷却。

### Progress

- 2026-11-26: 完成 `failureThreshold` 到 `threshold` 的重命名并验证：无 `failureThreshold` 残留，`threshold: 1` 行为检查通过，全量测试/构建通过。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「底层 fetch 拒绝且 `onRequestError` 抛出时，对逻辑失败恰好计一次，保留 hook 异常，并让 half-open 探针重开/重启冷却。」改为「`onResponse` 抛出时对失败恰好计一次，保留原 hook 异常，并让 half-open 探针重开/重启冷却。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`onResponse` 抛出时对失败恰好计一次，保留原 hook 异常，并让 half-open 探针重开/重启冷却。」改为「`onResponseError` 抛出时对失败恰好计一次，保留原 hook 异常，并让 half-open 探针重开/重启冷却。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「超出 `halfOpenMaxRequests` 的额外探针以普通 open-circuit 错误快速失败。」改为「被熔断拦截的请求必须始终以包含 `Circuit breaker is open` 的消息拒绝，即使 `onRequestError` 抛出也不能替换该错误，同时仍跳过底层 fetch。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`CircuitBreakerOptions` 增加可选 `halfOpenMaxRequests`，默认 `1`，按 origin 限制并发 half-open 探针数。」改为「对象形式的 `CircuitBreakerOptions` 中 `threshold` 和 `cooldown` 为必填字段，仅 `halfOpenMaxRequests` 与 `failureStatusCodes` 可选；`circuitBreaker: true` 保留全部默认值。」

## Autocomplete 重试配置与 retryCount

为 Autocomplete 增加重试配置与公开重试状态：新增 maxRetries、retryDelay、retryBackoff（linear 为默认，或 exponential），并公开 retryCount。

做法：linear 退避每次使用基础延迟，exponential 退避每次尝试将延迟翻倍；重试期间保持 loading 为 true；superseding 或关闭 prompt 须清除待执行的重试定时器。进展：Commit 625ff3c 加入重试配置与公开重试状态，重试定时器已纳入请求取消。

### Decisions

- 新增重试配置项 `maxRetries`、`retryDelay`、`retryBackoff`（`'linear'` 为默认，或 `'exponential'`），并公开 `retryCount`。

## Boa 求值取消能力

`load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。

`load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。
`cancel_with_reason` 须保留调用方实际引擎值，使 `cancellation_reason(context)` 和模块 promise 拒绝呈现同一对象/符号身份，不得用显示字符串快照或重建符号替代。
`EvaluationHandle` 须实现 Boa 的 GC capture traits，可直接作为 `NativeFunction::from_copy_closure_with_captures` 的捕获值，同时保留克隆/共享取消行为。
祖先已取消时，后代调用 `cancel()` 或 `cancel_with_reason()` 必须返回 `false`，且不得替换或覆盖继承的取消原因。
并发父子取消竞争也须遵循首个生效原因：后代已继承取消后返回 `false`，不覆盖继承原因。
排空中途取消时，已启动的作业可以完成，但后续属于该已取消句柄的作业应跳过，且不清空、不阻塞无关排队作业。
已取消的关联作业必须在启动前跳过，不得返回 `EngineError::Cancelled` 使 `SimpleJobExecutor` 走 bail-and-clear 清空队列。
已取消句柄下 `Module::evaluate_with_evaluation` 应返回 `Ok(rejected_promise)`，promise 以 `handle.cancellation_reason(context)` 的同一调用方可见值拒绝，包括自定义原因。
脚本入口改为 `Script::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context)`，`&self` 之后参数顺序为 `(handle, context)`，句柄保持借用。
`Context` 的三个操作方法需返回可失败结果，匹配各自非句柄版本的结果类别。
对已取消句柄，enqueue/run 必须立即失败：enqueue 不得加入作业，run 不得排空队列。
`Context` 公开面增加 `Context::new_evaluation_handle`、`Context::new_child_evaluation_handle`、`Context::eval_with_evaluation(source, &handle)`、`Context::enqueue_job_with_evaluation(job, &handle)`、`Context::run_jobs_with_evaluation(&handle)`。
无原因取消路径应产生一个 Error-like 值，其中包含 `AbortError`。
启动前检查作用域，启动后取消归一化为跳过
锁内检查完整祖先链后再存储
线程安全令牌加运行时线程原因注册表
非作用域协调作业加阶段边界检查
Agent 报告 `EvaluationHandle` 已实现 Boa 的 `Trace`/`Finalize` 捕获接口，实际使用句柄的 `NativeFunction::from_copy_closure_with_captures` 可编译运行，克隆/共享取消行为不变。
Agent 报告原因注册表将原始 `JsValue` 保留在所属运行时线程，共享状态只存线程安全令牌；外部验证确认 `cancellation_reason` 保留对象指针身份、符号身份，已取消模块拒绝 promise 中对象身份一致。
Agent 报告受处理生命周期改用显式阶段协调；运行时检查在 load 后、排队 link/evaluate 协调器前取消，返回 promise 以同一对象身份拒绝，模块全局副作用未发生，队列执行成功。
customer-delivery-contextual-preferences-user 将结论从「`Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄并使用 `(handle, context)`，直接返回 promise。」改为「`load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。」
Agent 报告最终提交为 `e6490517`，工作树干净，未修改测试文件。

### Decisions

- 已取消句柄下 `Module::evaluate_with_evaluation` 应返回 `Ok(rejected_promise)`，promise 以 `handle.cancellation_reason(context)` 的同一调用方可见值拒绝，包括自定义原因。
  - Earlier (superseded): `Module::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsResult<JsPromise>`，借用句柄并使用 `(handle, context)`。
- 无原因取消路径应产生一个 Error-like 值，其中包含 `AbortError`。
- `load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。
  - Earlier (superseded): `Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄并使用 `(handle, context)`，直接返回 promise。
- `cancel_with_reason` 须保留调用方实际引擎值，使 `cancellation_reason(context)` 和模块 promise 拒绝呈现同一对象/符号身份，不得用显示字符串快照或重建符号替代。
- `Context` 公开面增加 `Context::new_evaluation_handle`、`Context::new_child_evaluation_handle`、`Context::eval_with_evaluation(source, &handle)`、`Context::enqueue_job_with_evaluation(job, &handle)`、`Context::run_jobs_with_evaluation(&handle)`。

### Progress

- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`EvaluationHandle` 公开面改为 `cancel() -> bool`、`cancel_with_reason(reason: impl Into<JsValue>) -> bool`、`is_cancelled() -> bool`、`cancellation_reason(context) -> Option<JsValue>`、`child() -> EvaluationHandle`。」改为「`Context` 的三个操作方法需返回可失败结果，匹配各自非句柄版本的结果类别。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`Module::evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsResult<JsPromise>`，借用句柄并使用 `(handle, context)`。」改为「已取消句柄下 `Module::evaluate_with_evaluation` 应返回 `Ok(rejected_promise)`，promise 以 `handle.cancellation_reason(context)` 的同一调用方可见值拒绝，包括自定义原因。」
- 2026-11-26: 已取消模块场景现在返回 `Ok(JsPromise)`，状态为 `PromiseState::Rejected`，拒绝值为 `cancellation_reason` 产生的精确自定义字符串原因，不再直接返回不可捕获的引擎错误；外部生命周期断言与严格引擎 Clippy 通过。
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「后代句柄应暴露首个生效的本地或继承取消原因。」改为「祖先已取消时，后代调用 `cancel()` 或 `cancel_with_reason()` 必须返回 `false`，且不得替换或覆盖继承的取消原因。」
- 2026-11-26: customer-delivery-contextual-preferences-user 将结论从「`Module::load_link_evaluate_with_evaluation(&self, handle: &EvaluationHandle, context: &mut Context) -> JsPromise`，借用句柄并使用 `(handle, context)`，直接返回 promise。」改为「`load_link_evaluate_with_evaluation` 须在 load/link/evaluate 阶段边界显式检查取消；load 后、求值前取消必须阻止模块副作用，并以 `handle.cancellation_reason(context)` 的精确值拒绝返回的 promise。」

## staleWhileRevalidate 缓存模式

为数据获取 hook 增加可选 staleWhileRevalidate 缓存模式：缓存命中时立即返回缓存选项，同时后台重新获取，期间保持 loading 为 true；后台完成后用最新结果同时更新缓存和 UI。该选项依赖 cacheResults 才能生效。

做法：新增可选 `staleWhileRevalidate` 选项，它依赖 `cacheResults` 才能生效；缓存命中时立即返回缓存选项，同时启动后台重新获取，期间保持 `loading` 为 true；后台重新获取完成后，用最新结果同时更新缓存和 UI。进展：Agent 提交 commit `b231143`，加入可选 stale-while-revalidate 行为，由结果缓存启用并转发到两个 wrapper。

### Decisions

- 增加可选 `staleWhileRevalidate`，它依赖 `cacheResults` 才能生效。

### Progress

- 2026-11-26: Agent 提交 commit `b231143`，加入可选 stale-while-revalidate 行为，由结果缓存启用并转发到两个 wrapper。
