# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## FastAPI 路由弃用与 Sunset 支持

为 FastAPI 增加路由弃用与 Sunset 支持：include_router 支持 sunset 等参数并按来源感知优先级解析，Deprecation 头按 RFC 7231 HTTP-date 发出，新增 DeprecationTrackingMiddleware 统计命中，OpenAPI 使用 x-sunset 与 x-deprecation-date 扩展。

目标：为 FastAPI 增加路由弃用与 Sunset 支持，统一生命周期字段与响应头格式，并提供命中统计。做法与进展：include_router(..., sunset=...) 的显式值须覆盖被包含 router 自身默认值（当路由未设 sunset），修复当前 router 默认值已烘焙进路由而胜出的问题；对 deprecated、deprecation_date、sunset、successor_url 均按来源感知解析优先级，显式路由值最高。deprecation_date 以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 Deprecation，而非 RFC 9745 的 @<unix-seconds> 形式，与 Sunset 使用同一格式。deprecated=True 的路由必须发出 Deprecation: true，除非响应已设置 Deprecation 头；若同时存在 deprecation_date，其日期值优先于 deprecated=True 的 Deprecation: true。公共生命周期字段统一命名为 sunset: datetime | None 与 deprecation_date: datetime | None，替代 sunset_at 与 deprecated_at。中间件公共面为 fastapi/middleware/deprecation.py 中的 DeprecationTrackingMiddleware，按 path 维护 {"deprecated_hits": int, "sunset_hits": int} 统计，提供复制语义的 get_stats() 与 reset_stats()，统计排除非 HTTP scope；计数基于配置的路由元数据而非日期是否到达：deprecated=True 或任一 deprecation_date 计为 deprecated，任一 sunset 计为 sunset。OpenAPI 扩展名使用 x-sunset 与 x-deprecation-date，并同步更新 release note 中的名称。默认对用户可见的行为变更添加简洁 changelog 条目。

### Decisions

- deprecation_date 以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 Deprecation，而非 RFC 9745 的 @<unix-seconds> 形式，与 Sunset 使用同一格式。
- 中间件统计排除非 HTTP scope。
- OpenAPI 扩展名使用 x-sunset 与 x-deprecation-date，并同步更新 release note 中的名称。
- 中间件公共面为 fastapi/middleware/deprecation.py 中的 DeprecationTrackingMiddleware。

## aiter_json 异步示例文档

为新增公共 API `aiter_json()` 补充可直接复制运行的异步示例，示例使用真实名称 `Response.aiter_json()`，并采用内存中的 `httpx.Response(..., headers={"Content-Type": "application/json"}, content=...)` 片段，使其按原样运行。

目标是为新增公共 API `aiter_json()` 补充一个可直接复制运行的异步示例。做法：示例实际使用 `Response.aiter_json()` 的真实名称，采用内存中的 `httpx.Response(..., headers={"Content-Type": "application/json"}, content=...)` 片段，使其按原样运行。进展：新增的可复制 `Response.aiter_json()` 异步示例已提交为 `d62dbcf`，示例执行成功，严格文档构建完成，工作树干净。

### Decisions

- 为新增公共 API `aiter_json()` 补充一个可直接复制运行的异步示例，实际使用 `Response.aiter_json()` 的真实名称，采用内存中的 `httpx.Response(..., headers={"Content-Type": "application/json"}, content=...)` 片段，使其按原样运行。

## 后端漂移检测与合规快照

后端漂移检测与合规快照：在 `backend/internal/huma/handlers/compliance.go` 用原生 Gin 路由实现 `/environments/:id/compliance` 下的检测与快照，评分仅基于基线容器，不新增每容器快照表或 detection-run 模型。

目标是在后端本地实现漂移检测与合规快照，不新建共享 compliance 类型包，也不引入 detection-run 模型。handler 位于 `backend/internal/huma/handlers/compliance.go`，路由仍用原生 Gin 挂在 `/environments/:id/compliance` 下，不用 Huma 路由定义。

数据模型：`EnvironmentBaseline` 含 env id、name/desc、createdBy、`container_configs` JSON text、capturedAt、containerCount、isActive，基线自身存配置。`ContainerConfig` 含 image/restart/network/env/ports/volumes/labels/memory/cpu。`DriftRecord` 含 baseline/env/container 信息及 driftType/field/expected/actual/severity/status、detected/resolved 时间戳。`ComplianceSnapshot` 是一次检测运行的聚合结果，不是每容器一行。不新增每容器快照表或 run 模型，检测历史由 compliance snapshots + drift records 保留。

评分只基于基线容器而非并集：`TotalContainers` 为基线数量，`complianceScore = CompliantContainers / TotalContainers * 100`；基线数量为零时 complianceScore 为 `100.0`。

设置项使用 `driftDetectionEnabled` 和 `driftDetectionInterval`，interval 默认 `0 0 * * * *`。

进展：已保存批准的计划到 `/tmp/plan.md`，未修改实现文件。

### Decisions

- handler 位置为 `backend/internal/huma/handlers/compliance.go`，但仍用原生 Gin 路由注册。
  - Earlier (superseded): 服务命名为 drift detection，handler 放在 compliance。
- `EnvironmentBaseline` 含 env id、name/desc、createdBy、`container_configs` JSON text、capturedAt、containerCount、isActive。
- 路由使用原生 Gin 挂在 `/environments/:id/compliance` 下，不用 Huma 路由定义。
- 基线数量为零时 complianceScore 为 `100.0`。
- 不新增每容器快照表或 run 模型，检测历史由 compliance snapshots + drift records 保留。

### Progress

- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「持久化模型为 environment baselines、drift records、compliance snapshots 三类。」改为「`ComplianceSnapshot` 是一次检测运行的聚合结果，不是每容器一行；基线自身存配置。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「服务命名为 drift detection，handler 放在 compliance。」改为「handler 位置为 `backend/internal/huma/handlers/compliance.go`，但仍用原生 Gin 路由注册。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「`ComplianceSnapshot` 含聚合计数与 complianceScore。」改为「评分只基于基线容器而非并集：`TotalContainers` 为基线数量，`complianceScore = CompliantContainers / TotalContainers * 100`。」

## fetch circuitBreaker 选项

为 fetch 客户端实现 per-origin circuit breaker 请求选项，明确失败与中性语义，并用注入 mock 的无网络 Vitest 测试验证。

目标：为 fetch 客户端加入 `circuitBreaker` 请求选项，API 形状为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`。`circuitBreaker: true` 时默认 `threshold: 5`、`cooldown: 30000`、`halfOpenMaxRequests: 1`、`failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。

失败语义：fetch 拒绝（包括调用方 signal 的 `AbortError`）计为 breaker 失败，不把调用方 abort 特殊处理为中性，并更新 README 中“caller aborts 不改变 circuit health”的表述。body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入失败。响应正常拒绝但状态码不在 `failureStatusCodes` 中（如 404）时对 breaker 中性：不增加失败，也不重置 streak 或关闭 half-open circuit。

状态共享：`.create()` 派生客户端与父级共享同一份 per-origin circuit 状态；独立 `createFetch(...)` 实例可以有各自独立的 map。

测试：为 breaker 行为提交使用注入/mock fetch、不访问真实网络的 Vitest 测试，放在常规测试位置；新增 17 个 breaker 测试，全部使用注入 fetch mock 和 fake timers，完整套件 45 个测试通过。验证 fast-fail 时只禁用 onRequestError hook，分别检查两种行为。

进展：调用方 abort 计为失败的语义修订已提交为 `19c26a4`；无网络 Vitest 覆盖已提交为 `165c49a`；两次提交后工作树均干净。Agent 报告 `pnpm test` 45/45 通过、`pnpm build` 通过、lint 通过，per-origin circuit breaker、文档和 17 个 network-free Vitest 用例已由 `165c49a` 发布，维护者已批准。

### Decisions

- `circuitBreaker: true` 时默认 `halfOpenMaxRequests: 1`。
- body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入 breaker 失败。
- `circuitBreaker` 请求选项的 API 形状为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`，并包含 half-open 与状态码配置项。
- `circuitBreaker: true` 时默认 `failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。
- 响应正常拒绝但状态码不在 `failureStatusCodes` 中（如 404）时，对 breaker 中性：不增加失败，也不重置 streak 或关闭 half-open circuit。

### Experiences

- 为 circuit breaker 编写网络无关的 Vitest 测试｜fast-fail 断言被默认 onRequestError hook 的抛错掩盖｜验证 fast-fail 时只禁用 onRequestError hook，分别检查两种行为

## Autocomplete 异步搜索选项透传

核心 autocomplete prompt 增加 `clearCache()` 方法，在 `cacheResults` 启用时清除缓存的异步结果，关闭缓存时无害。

核心 autocomplete prompt 增加 `clearCache()` 方法，在 `cacheResults` 启用时清除缓存的异步结果，关闭缓存时无害。
暴露 `loadError: string | undefined` 与 `retryCount: number`；非 abort 失败在重试耗尽后将 `loadError` 设为字符串，重试时更新 `retryCount` 且 loading 保持 true。
`loadError` 与 `retryCount` 随其他瞬态异步状态在新输入/submit/cancel/close 时重置。
`fallbackOptions` 不用于过短情况，只用于加载失败耗尽。
过短状态下中止/丢弃在途请求、清空 `filteredOptions`、置 `searchTooShort = true`，wrapper 显示 `Type at least N characters`。
空输入仍应 fetch；仅非空且短于 `minSearchLength` 的输入抑制 fetch。
线性退避为每次重试固定 `retryDelay`；指数退避为每次尝试翻倍基础延迟（`retryDelay`、`2x`、`4x`…）；重试周期内保持 prompt loading。
`retryBackoff` 改为 `retryBackoff?: 'linear' | 'exponential'`，默认 `'linear'`。
核心 prompt 与两个 wrapper 需透传 `debounceMs`、`cacheResults`、`maxCacheSize`、`minSearchLength`、`maxRetries`、`retryDelay`、`retryBackoff`、`staleWhileRevalidate`、`fallbackOptions`、`loadingMinDuration`。
wrapper 需使用 `loadingMessage`/`noResultsMessage`，不再硬编码这些字符串；未提供时保持现有行为为默认。
公开状态名用 `loading`，不用 `isLoading`，供 callers/wrappers 检查。
resolver 接收 `search` 与 `{ signal }`，即 `options(search, { signal })`，以便异步 provider 干净取消；零参数同步回调仍可用。
异步检测不按 arity/constructor 判断，而是调用 provider 并检查返回值是否 thenable，且同一次调用即作为 fetch。
用隔离计数器重跑重试及后续检查，并补充显式取消检查
反馈修订提交为 `a6aef8c`，工作树干净，构建声明在核心与两个 wrapper 选项类型上暴露全部请求的选项。
重试 API 修正提交为 `2980349`，工作树干净，两个声明均暴露 `'linear' | 'exponential'`，时序验证确认固定与翻倍延迟且不丢失 loading 状态。
最小搜索长度修正提交为 `f5941cf`，工作树干净；空输入正常解析，短非空输入中止/丢弃工作、清空可见焦点/结果、置 `searchTooShort`，两个 wrapper 显示精确阈值消息。
重试/错误状态面提交为 `e21417d`，工作树干净。
缓存 API 新增提交为 `1c4a50e`，工作树干净。

### Decisions

- 线性退避为每次重试固定 `retryDelay`；指数退避为每次尝试翻倍基础延迟（`retryDelay`、`2x`、`4x`…）；重试周期内保持 prompt loading。
- `loadError` 与 `retryCount` 随其他瞬态异步状态在新输入/submit/cancel/close 时重置。
- 核心 prompt 与两个 wrapper 需透传 `debounceMs`、`cacheResults`、`maxCacheSize`、`minSearchLength`、`maxRetries`、`retryDelay`、`retryBackoff`、`staleWhileRevalidate`、`fallbackOptions`、`loadingMinDuration`。
- wrapper 需使用 `loadingMessage`/`noResultsMessage`，不再硬编码这些字符串；未提供时保持现有行为为默认。
- 核心 autocomplete prompt 增加 `clearCache()` 方法，在 `cacheResults` 启用时清除缓存的异步结果，关闭缓存时无害。

### Progress

- 2026-11-26: 重试 API 修正提交为 `2980349`，工作树干净，两个声明均暴露 `'linear' | 'exponential'`，时序验证确认固定与翻倍延迟且不丢失 loading 状态。
