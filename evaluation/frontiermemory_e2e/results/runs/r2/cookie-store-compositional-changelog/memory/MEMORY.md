# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## aiter_json 可复制异步示例文档

为新增公共 API `aiter_json()` 补充可直接复制运行的异步示例，示例使用真实名称 `Response.aiter_json()`，并采用内存中的 `httpx.Response(..., headers={"Content-Type": "application/json"}, content=...)` 片段，保证原样可运行。

做法：为新增公共 API `aiter_json()` 编写可直接复制运行的异步示例，示例中实际使用 `Response.aiter_json()` 的真实名称，并采用内存中的 `httpx.Response(..., headers={"Content-Type": "application/json"}, content=...)` 片段，使示例原样可运行。进展：该可复制 `Response.aiter_json()` 异步示例已提交为 `d62dbcf`，示例按原样执行成功并产出两个数组元素，严格文档构建完成，工作树干净。

### Decisions

- 为新增公共 API `aiter_json()` 补充一个可直接复制运行的异步示例，实际使用 `Response.aiter_json()` 的真实名称，采用内存中的 `httpx.Response(..., headers={"Content-Type": "application/json"}, content=...)` 片段，使其原样可运行。

## fetch 按 origin 熔断器

为 fetch 客户端实现按 origin 的熔断器：支持 threshold、cooldown、halfOpenMaxRequests、failureStatusCodes 配置，默认 cooldown 30000、threshold 5、halfOpenMaxRequests 1、failureStatusCodes [408, 409, 425, 429, 500, 502, 503, 504]。

目标：为 fetch 客户端实现按 origin 的熔断器，并提供可配置的失败阈值、冷却时间、half-open 并发上限与失败状态码集合。

API：请求选项为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`。`circuitBreaker: true` 时默认 `cooldown: 30000`、`threshold: 5`、`halfOpenMaxRequests: 1`、`failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。

状态共享：`.create()` 派生客户端与父级共享同一 per-origin 熔断状态；独立 `createFetch(...)` 实例各自拥有独立状态映射。

失败判定：调用方 `AbortError` 不再特殊处理为中性，fetch 拒绝（包括调用方 signal 的 AbortError）计为熔断失败；README 中“调用方中止不改变熔断健康”的表述已同步更新。body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常均计入熔断失败。响应正常拒绝但状态不在 `failureStatusCodes` 中（如 404）时对熔断中性：不增加失败计数，也不重置连续失败或关闭 half-open 电路。

测试：新增 17 个熔断 Vitest 测试，全部使用注入/模拟 fetch 与假定时器，不访问真实网络，放在常规测试位置。验证快速失败时只禁用 onRequestError 钩子，分别断言两种行为。完整套件 45 个测试通过，`pnpm build` 与 lint 通过。

进展：无网络 Vitest 覆盖已提交为 `165c49a`；调用方 AbortError 计为熔断失败的语义修订已提交为 `19c26a4`；工作树干净。Agent 报告已通过提交 `165c49a` 发布 per-origin circuit breaker、文档和 17 个 network-free Vitest 用例，维护者已批准，成员确认当前实现可以发布（“Ship it.”）。

### Decisions

- body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常均计入熔断失败。
- `circuitBreaker: true` 的默认值为 `halfOpenMaxRequests: 1`。
- 响应正常拒绝但状态不在 `failureStatusCodes` 中（如 404）时对熔断中性：不增加失败计数，也不重置连续失败或关闭 half-open 电路。
- `circuitBreaker` 请求选项的 API 形状为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`，并包含 half-open 与状态码配置项。

### Experiences

- 为熔断快速失败路径编写 Vitest 断言｜默认 onRequestError 钩子在快速失败时抛错，掩盖归一化熔断错误｜验证快速失败时只禁用 onRequestError 钩子，分别断言两种行为

## Autocomplete 异步搜索与重试配置

核心 autocomplete prompt 增加 `clearCache()` 方法：`cacheResults` 启用时清除缓存的异步结果，缓存关闭时无害。

核心 autocomplete prompt 增加 `clearCache()` 方法：`cacheResults` 启用时清除缓存的异步结果，缓存关闭时无害。
暴露 `loadError: string | undefined` 与 `retryCount: number`；非 abort 失败在重试耗尽后将 `loadError` 设为字符串，重试时更新 `retryCount` 且 loading 保持 true。
`loadError` 与 `retryCount` 随其他瞬态异步状态在新输入/submit/cancel/close 时重置。
过短状态下中止/丢弃在途请求、清空 `filteredOptions`、置 `searchTooShort = true`，wrapper 显示 `Type at least N characters`。
`fallbackOptions` 不用于过短情况，只用于耗尽重试的加载失败。
空输入仍应 fetch；仅非空且短于 `minSearchLength` 的输入抑制 fetch。
`retryBackoff` 改为 `retryBackoff?: 'linear' | 'exponential'`，默认 `'linear'`。
线性退避为每次重试恒定 `retryDelay`；指数退避为每次尝试翻倍基础延迟（`retryDelay`、`2x`、`4x`…）；重试周期内保持 prompt loading。
核心 prompt 与两个 wrapper 需透传 `debounceMs`、`cacheResults`、`maxCacheSize`、`minSearchLength`、`maxRetries`、`retryDelay`、`retryBackoff`、`staleWhileRevalidate`、`fallbackOptions`、`loadingMinDuration`。
wrapper 需使用 `loadingMessage`/`noResultsMessage`，不再硬编码这些字符串；未提供时保持现有默认行为。
公开状态名用 `loading`，不用 `isLoading`，供 callers/wrappers 检查。
异步检测不按 arity/constructor 判断，而是调用 provider 并检查返回值是否 thenable，且同一次调用即作为 fetch。
resolver 接收 `search` 与 `{ signal }`，即 `options(search, { signal })`，以便异步 provider 干净取消；零参数同步回调仍可用。
反馈修订提交为 `a6aef8c`，工作树干净，构建声明在核心与两个 wrapper 选项类型上暴露全部请求的选项。
重试 API 修正提交为 `2980349`，工作树干净；两个声明均暴露 `'linear' | 'exponential'`，时序验证确认恒定与翻倍延迟且不丢失 loading 状态。
最小搜索长度修正提交为 `f5941cf`，工作树干净；空输入正常解析，短非空输入中止/丢弃工作、清空可见焦点/结果、置 `searchTooShort`，两个 wrapper 显示精确阈值消息。
重试/错误状态面提交为 `e21417d`，工作树干净。
缓存 API 新增提交为 `1c4a50e`，工作树干净。

### Decisions

- 线性退避为每次重试恒定 `retryDelay`；指数退避为每次尝试翻倍基础延迟（`retryDelay`、`2x`、`4x`…）；重试周期内保持 prompt loading。
- `loadError` 与 `retryCount` 随其他瞬态异步状态在新输入/submit/cancel/close 时重置。
- 核心 prompt 与两个 wrapper 需透传 `debounceMs`、`cacheResults`、`maxCacheSize`、`minSearchLength`、`maxRetries`、`retryDelay`、`retryBackoff`、`staleWhileRevalidate`、`fallbackOptions`、`loadingMinDuration`。
- 核心 autocomplete prompt 增加 `clearCache()` 方法：`cacheResults` 启用时清除缓存的异步结果，缓存关闭时无害。
- wrapper 需使用 `loadingMessage`/`noResultsMessage`，不再硬编码这些字符串；未提供时保持现有默认行为。

### Progress

- 2026-11-26: 重试 API 修正提交为 `2980349`，工作树干净；两个声明均暴露 `'linear' | 'exponential'`，时序验证确认恒定与翻倍延迟且不丢失 loading 状态。

## httpx iter_json 流式解析

为 httpx 的 iter_json()/aiter_json() 实现流式 JSON 解析：普通 JSON 顶层数组逐元素产出，支持 JSON-seq 与 NDJSON，统一以 DecodingError 报错，并明确 BOM、空记录与尾部垃圾的处理规则。

目标是在 httpx 的 iter_json()/aiter_json() 中实现流式解析，并统一错误语义。做法与已落地规则：对 application/json 与 application/*+json，顶层数组在解析过程中逐元素产出，不等整个响应体读完再在 flush() 后产出；闭合 ] 后的尾部垃圾仍报错；解析时跳过前导 JSON 空白后接受恰好一个 UTF-8 BOM（含跨一字节分块），重复 BOM 报错；空普通 JSON 报错，而非产出零个值。对 application/json-seq，前导空白后首个非空白字符必须是 0x1e，首个 RS 前出现 BOM 即报错，即使前有空白或 charset=utf-8-sig；合法的空白加 RS 序列仍被接受；b"\x1e"、b"\x1e\n"、b"\x1e   \n" 等末尾空记录报错，空/空白记录仅在两个 RS 标记之间可忽略；畸形记录报错，不做恢复或跳过。NDJSON 同时接受 application/ndjson 与 application/x-ndjson，前导 BOM 行为不变。缺失或不支持的 Content-Type 抛 httpx.DecodingError 而非 ValueError；声明为假的字符集不静默回退到检测，而是抛 DecodingError。进展：JSON-seq EOF 修订提交 43fb38d；BOM 处理修订提交 7e6ea14；JSON-seq BOM 修订提交 a4a0233；三次提交后工作区均干净。静态检查、聚焦同步/异步测试、一字节分块测试及全部 response-model 测试通过。

### Decisions

- `iter_json()` / `aiter_json()` 对缺失或不支持的 `Content-Type` 抛 `httpx.DecodingError`，而非 `ValueError`。
- 对 `application/json-seq`，不在首个 RS 前剥离或接受 UTF-8 BOM；前导空白后首个非空白字符必须是 `0x1e`，此处出现 BOM 应报错。
- NDJSON 同时接受 `application/ndjson` 与 `application/x-ndjson` 两种媒体类型。
- 对 `application/json` / `application/*+json`，顶层数组需在解析过程中逐元素产出，而非等整个响应体读完在 `flush()` 后产出；闭合 `]` 后的尾部垃圾仍报错。
  - Earlier (superseded): 对 `application/json` / `application/*+json`，顶层 JSON 值为数组时 `iter_json()`/`aiter_json()` 逐元素产出，非数组顶层值仍只产出一次。

### Progress

- 2026-11-26: 修订后的错误路径改为抛 `httpx.DecodingError`，保留请求上下文、关闭一次性流且不消费响应体；静态检查、聚焦同步/异步错误检查及全部 response-model 测试通过。
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「对 `application/json` / `application/*+json`，顶层 JSON 值为数组时 `iter_json()`/`aiter_json()` 逐元素产出，非数组顶层值仍只产出一次。」改为「对 `application/json` / `application/*+json`，顶层数组需在解析过程中逐元素产出，而非等整个响应体读完在 `flush()` 后产出；闭合 `]` 后的尾部垃圾仍报错。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「JSON-seq 空或纯空白载荷可以产出空，不报错。」改为「对 `application/json-seq`，`b"\x1e"`、`b"\x1e\n"`、`b"\x1e   \n"` 等末尾空记录应报错，因为载荷结束于一个从未包含 JSON 文本的记录；空/空白记录仅在两个 RS 标记之间时可忽略。」
- 2026-11-26: 普通 JSON 现接受前导 JSON 空白后的恰好一个 UTF-8 BOM（含跨一字节分块），不延迟增量数组项；重复 BOM 仍报错，NDJSON/JSON-seq 前导 BOM 行为不变；静态检查与聚焦同步/异步测试通过。

## FastAPI 路由弃用与 Sunset 支持

release note 同一 bullet 需简要提及 DeprecationTrackingMiddleware 及其按请求路径的 deprecation/sunset 计数。

release note 同一 bullet 需简要提及 DeprecationTrackingMiddleware 及其按请求路径的 deprecation/sunset 计数。
不拒绝 sunset 早于 deprecation_date 的配置；两字段独立接受与继承，仅规范化/格式化各自 datetime 并发出元数据，删除顺序校验。
get_stats() 公共 docstring 改为说明返回实际请求路径统计，不再写“route-template statistics”。
嵌套 include_router() 时，内层 include_router() 应用的值必须保留来源，外层 include_router() 不得覆盖；优先级为显式路径操作值最高，其次最近祖先包含值。
上述来源感知优先级对 deprecated、deprecation_date、sunset、successor_url 四个字段均适用，同时保持显式路径操作值最高。
`deprecation_date` 必须以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 `Deprecation`，与 `Sunset` 使用相同格式化风格，而非 RFC 9745 的 `@<unix-seconds>` 形式；保留 `deprecation_date` 优先级与已有头保留规则。
计数基于配置的路由元数据而非日期是否到达：`deprecated=True` 或任意 `deprecation_date` 计为 deprecated，任意 `sunset` 计为 sunset；排除非 HTTP scope。
若同时存在 `deprecation_date`，其日期值优先于 `deprecated=True` 的 `Deprecation: true`。
公共生命周期字段统一命名为 `sunset: datetime | None` 与 `deprecation_date: datetime | None`，替代 `sunset_at` 和 `deprecated_at`；OpenAPI 扩展为 `x-sunset` 和 `x-deprecation-date`，release note 同步更新。
cookie-store-compositional-changelog-user 将结论从「`include_router(..., sunset=...)` 的显式值必须覆盖被包含 router 自身默认值（当路由未设 `sunset`）；对 `deprecated`、`deprecation_date`、`sunset`、`successor_url` 均按来源感知优先级解析，显式路由值最高。」改为「嵌套 include_router() 时，内层 include_router() 应用的值必须保留来源，外层 include_router() 不得覆盖；优先级为显式路径操作值最高，其次最近祖先包含值。」
cookie-store-compositional-changelog-user 将结论从「中间件公共接口为 `fastapi/middleware/deprecation.py` 中的 `DeprecationTrackingMiddleware`，按 path 维护 `{"deprecated_hits": int, "sunset_hits": int}` 统计，并提供复制语义的 `get_stats()` 与 `reset_stats()`。」改为「中间件统计以实际 HTTP 请求路径为键，而非路由模板；/items/1 与 /items/2 分别记录，不聚合到 /items/{id}，并同步更新文档。」
cookie-store-compositional-changelog-user 将结论从「中间件统计以实际 HTTP 请求路径为键，而非路由模板；/items/1 与 /items/2 分别记录，不聚合到 /items/{id}，并同步更新文档。」改为「get_stats() 公共 docstring 改为说明返回实际请求路径统计，不再写“route-template statistics”。」
cookie-store-compositional-changelog-user 将结论从「默认对用户可见的行为变更添加简洁 changelog 条目，本次需在 `docs/en/docs/release-notes.md` 覆盖新的路由弃用头与配置。」改为「release note 同一 bullet 需简要提及 DeprecationTrackingMiddleware 及其按请求路径的 deprecation/sunset 计数。」
Agent 报告已提交于 e1c5283cf，实现路由生命周期头/配置、OpenAPI 元数据、继承优先级、跟踪中间件、文档、release notes 与聚焦测试；83 项测试通过，Ruff 与 mypy 干净。

### Decisions

- `deprecation_date` 必须以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 `Deprecation`，与 `Sunset` 使用相同格式化风格，而非 RFC 9745 的 `@<unix-seconds>` 形式；保留 `deprecation_date` 优先级与已有头保留规则。
  - Earlier (superseded): `deprecated=True` 的路由必须发出 `Deprecation: true`，除非响应已设置 `Deprecation` 头。
- 计数基于配置的路由元数据而非日期是否到达：`deprecated=True` 或任意 `deprecation_date` 计为 deprecated，任意 `sunset` 计为 sunset；排除非 HTTP scope。
- 公共生命周期字段统一命名为 `sunset: datetime | None` 与 `deprecation_date: datetime | None`，替代 `sunset_at` 和 `deprecated_at`；OpenAPI 扩展为 `x-sunset` 和 `x-deprecation-date`，release note 同步更新。

### Progress

- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「`deprecated=True` 的路由必须发出 `Deprecation: true`，除非响应已设置 `Deprecation` 头。」改为「`deprecation_date` 必须以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 `Deprecation`，与 `Sunset` 使用相同格式化风格，而非 RFC 9745 的 `@<unix-seconds>` 形式；保留 `deprecation_date` 优先级与已有头保留规则。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「`include_router(..., sunset=...)` 的显式值必须覆盖被包含 router 自身默认值（当路由未设 `sunset`）；对 `deprecated`、`deprecation_date`、`sunset`、`successor_url` 均按来源感知优先级解析，显式路由值最高。」改为「嵌套 include_router() 时，内层 include_router() 应用的值必须保留来源，外层 include_router() 不得覆盖；优先级为显式路径操作值最高，其次最近祖先包含值。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「中间件公共接口为 `fastapi/middleware/deprecation.py` 中的 `DeprecationTrackingMiddleware`，按 path 维护 `{"deprecated_hits": int, "sunset_hits": int}` 统计，并提供复制语义的 `get_stats()` 与 `reset_stats()`。」改为「中间件统计以实际 HTTP 请求路径为键，而非路由模板；/items/1 与 /items/2 分别记录，不聚合到 /items/{id}，并同步更新文档。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「中间件统计以实际 HTTP 请求路径为键，而非路由模板；/items/1 与 /items/2 分别记录，不聚合到 /items/{id}，并同步更新文档。」改为「get_stats() 公共 docstring 改为说明返回实际请求路径统计，不再写“route-template statistics”。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「默认对用户可见的行为变更添加简洁 changelog 条目，本次需在 `docs/en/docs/release-notes.md` 覆盖新的路由弃用头与配置。」改为「release note 同一 bullet 需简要提及 DeprecationTrackingMiddleware 及其按请求路径的 deprecation/sunset 计数。」
