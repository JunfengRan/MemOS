# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## FastAPI 路由弃用与 Sunset 支持

为 FastAPI 路由增加弃用与 Sunset 生命周期支持：统一 sunset、deprecation_date 字段及 OpenAPI 扩展，按 RFC 7231 输出 Deprecation 头，新增 DeprecationTrackingMiddleware 统计请求路径命中，并更新文档与 release notes。

目标：为 FastAPI 路由提供弃用与 Sunset 生命周期支持。做法与进展：公共字段统一为 sunset: datetime | None 与 deprecation_date: datetime | None，替换 sunset_at 和 deprecated_at，OpenAPI 扩展相应为 x-sunset 与 x-deprecation-date；deprecation_date 以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 Deprecation 头，与 Sunset 同一格式化风格，而非 RFC 9745 的 @<unix-seconds>，保留 deprecation_date 优先级与已有头保留规则；不拒绝 sunset 早于 deprecation_date 的配置，两字段独立接受与继承，仅规范化/格式化各自 datetime 并输出元数据，删除该顺序校验并新增聚焦测试；嵌套 include_router() 中最近祖先胜出，内层包含值对 deprecated、deprecation_date、sunset、successor_url 四字段生效，显式 path-operation 值最高，复制时携带 path-operation 来源与当前包含显式值，内层包含值标记为权威；中间件公共接口为 fastapi/middleware/deprecation.py 中的 DeprecationTrackingMiddleware，按 path 维护 {"deprecated_hits": int, "sunset_hits": int}，提供带复制语义的 get_stats() 与 reset_stats()，其 docstring 由 route-template statistics 改为 request-path statistics；release note 同一 bullet 简要提及该中间件及按请求路径的计数器。已提交于 e1c5283cf，83 项测试通过，Ruff 与 mypy 干净，既有未跟踪标记文件未动。计划：等待维护者评审与最终批准。

### Decisions

- `deprecation_date` 须以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 `Deprecation`，与 `Sunset` 使用同一格式化风格，而非 RFC 9745 的 `@<unix-seconds>`；保留 `deprecation_date` 优先级与已有头保留规则。
  - Earlier (superseded): `deprecated=True` 的路由须发出 `Deprecation: true`，除非响应已设置 `Deprecation` 头；若同时存在 `deprecation_date`，其日期值优先。
- 嵌套 include_router() 优先级：最近祖先胜出——若内层与外层包含都指定某字段且路由省略该字段，内层包含值必须保留；对 deprecated、deprecation_date、sunset、successor_url 四个字段均生效，显式 path-operation 值仍最高。
  - Earlier (superseded): `include_router(..., sunset=...)` 等显式值须覆盖被包含路由器自身默认值（当路由未设置该值时），对 `deprecated`、`deprecation_date`、`sunset`、`successor_url` 均按来源感知解析，显式路由值最高。
- 公共生命周期字段统一命名为 `sunset: datetime | None` 与 `deprecation_date: datetime | None`，替换 `sunset_at` 和 `deprecated_at`；OpenAPI 扩展相应为 `x-sunset` 与 `x-deprecation-date`，release note 同步改名。
- 中间件公共接口为 `fastapi/middleware/deprecation.py` 中的 `DeprecationTrackingMiddleware`，按 path 维护 `{"deprecated_hits": int, "sunset_hits": int}`，提供带复制语义的 `get_stats()` 与 `reset_stats()`。

### Progress

- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「`deprecated=True` 的路由须发出 `Deprecation: true`，除非响应已设置 `Deprecation` 头；若同时存在 `deprecation_date`，其日期值优先。」改为「`deprecation_date` 须以 RFC 7231 HTTP-date（IMF-fixdate）格式发出 `Deprecation`，与 `Sunset` 使用同一格式化风格，而非 RFC 9745 的 `@<unix-seconds>`；保留 `deprecation_date` 优先级与已有头保留规则。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「`include_router(..., sunset=...)` 等显式值须覆盖被包含路由器自身默认值（当路由未设置该值时），对 `deprecated`、`deprecation_date`、`sunset`、`successor_url` 均按来源感知解析，显式路由值最高。」改为「嵌套 include_router() 优先级：最近祖先胜出——若内层与外层包含都指定某字段且路由省略该字段，内层包含值必须保留；对 deprecated、deprecation_date、sunset、successor_url 四个字段均生效，显式 path-operation 值仍最高。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「中间件按配置的路由元数据计数而非日期是否到达：`deprecated=True` 或任一 `deprecation_date` 计为 deprecated，任一 `sunset` 计为 sunset；非 HTTP scope 排除。」改为「中间件统计键改为实际 HTTP 请求路径（scope["path"]），不再用路由模板；/items/1 与 /items/2 各自独立条目，不聚合到 /items/{id}，并同步更新文档。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「中间件统计键改为实际 HTTP 请求路径（scope["path"]），不再用路由模板；/items/1 与 /items/2 各自独立条目，不聚合到 /items/{id}，并同步更新文档。」改为「get_stats() 公共 docstring 由“route-template statistics”改为“request-path statistics”，使 API 文档与实现一致。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「今后默认对用户可见的行为变更添加简洁 changelog 条目，本次需在 `docs/en/docs/release-notes.md` 覆盖新的路由弃用头与配置。」改为「release note 同一 bullet 需简要提及新公共 DeprecationTrackingMiddleware 及其按请求路径的弃用/sunset 计数器。」

## aiter_json 可复制异步示例文档

为 aiter_json() 新增可复制运行的异步示例，使用 Response.aiter_json() 真实名称和内存中的 httpx.Response 片段，使示例原样可运行。示例已提交为 d62dbcf，按原样执行成功并产出两个数组元素，严格文档构建完成，工作树干净。

目标：为 aiter_json() 提供可复制运行的异步示例，避免示例依赖外部服务或虚构接口名。做法：示例实际使用 Response.aiter_json() 的真实名称，采用内存中的 httpx.Response(..., headers={"Content-Type": "application/json"}, content=...) 片段，使示例原样可运行。进展：新增的可复制 Response.aiter_json() 异步示例已提交为 d62dbcf；示例按原样执行成功并产出两个数组元素；严格文档构建完成，工作树干净。

### Decisions

- 为 `aiter_json()` 新增可复制运行的异步示例，实际使用 `Response.aiter_json()` 的真实名称，采用内存中的 `httpx.Response(..., headers={"Content-Type": "application/json"}, content=...)` 片段，使其原样可运行。

## fetch 按 origin 熔断器

为 fetch 增加按 origin 熔断器：实现 per-origin 状态、half-open 与状态码配置，统一失败判定，并补齐无网络 Vitest 覆盖与文档。

目标是为 fetch 增加按 origin 的熔断器，并明确失败与中性语义。API 形状定为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`。`circuitBreaker: true` 时默认 `threshold: 5`、`halfOpenMaxRequests: 1`、`cooldown: 30000`、`failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。调用方 signal 触发的 `AbortError` 计为熔断失败，不再作为中性分支特殊处理，并更新 README 中“调用方中止不改变熔断健康”的表述。响应正常拒绝但状态不在 `failureStatusCodes` 中（如 404）时对熔断中性：不增加失败，也不重置连续失败或关闭 half-open。body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入熔断失败。`.create()` 后代与父级共享同一 per-origin 熔断状态；独立 `createFetch(...)` 实例可有各自独立的 map。验证快速失败时只禁用 onRequestError 钩子，独立断言两项行为。已提交无网络 Vitest 覆盖（`165c49a`）与调用方中止语义修订（`19c26a4`），工作树干净。熔断 Vitest 覆盖通过：17 个熔断测试全部使用注入 fetch 模拟与 fake timers，完整套件 45 个测试通过，构建与 lint 也通过。发布验证：`pnpm test` 45/45 通过，`pnpm build` 通过，工作树干净。通过提交 `165c49a` 发布：实现 per-origin 熔断器、文档及 17 个无网络 Vitest 用例，维护者已批准。

### Decisions

- `circuitBreaker: true` 时默认 `halfOpenMaxRequests: 1`。
- body 读取/流消费错误、响应解析错误，以及 `parseResponse`、`onRequestError`、`onResponse`、`onResponseError` 抛出的异常都计入熔断失败。
- `circuitBreaker` 请求选项的 API 形状定为 `circuitBreaker?: boolean | { threshold?: number; cooldown?: number; halfOpenMaxRequests?: number; failureStatusCodes?: number[] }`，使用 `threshold` 而非 `failureThreshold`，并包含 half-open 与状态码配置项。
- 响应正常拒绝但状态不在 `failureStatusCodes` 中（如 404）时对熔断中性：不增加失败，也不重置连续失败或关闭 half-open。
- `circuitBreaker: true` 时默认 `failureStatusCodes: [408, 409, 425, 429, 500, 502, 503, 504]`。

### Experiences

- 为熔断快速失败路径编写无网络 Vitest 断言｜默认 onRequestError 钩子在快速失败时抛错，掩盖归一化熔断错误｜验证快速失败时只禁用 onRequestError 钩子，独立断言两项行为

## AutocompletePrompt 异步搜索支持

为 AutocompletePrompt 增加异步搜索支持：核心 prompt 与两个 wrapper 透传 debounceMs、cacheResults、maxCacheSize、minSearchLength、maxRetries、retryDelay、retryBackoff、staleWhileRevalidate、fallbackOptions、loadingMinDuration 等选项，并统一 loading 状态、重试与缓存行为。

做法：核心 autocomplete prompt 新增 clearCache()，cacheResults 启用时清除缓存的异步结果，缓存关闭时调用无害；loadError 与 retryCount 随其余瞬态异步状态在新输入/提交/取消/关闭时重置。异步检测不按 arity/constructor 判断：调用 provider 后检查返回值是否 thenable，并用同一次调用作为 fetch。公开状态名用 loading，不用 isLoading，供 callers/wrappers 检查。核心 prompt 与两个 wrapper 透传 debounceMs、cacheResults、maxCacheSize、minSearchLength、maxRetries、retryDelay、retryBackoff、staleWhileRevalidate、fallbackOptions、loadingMinDuration；wrapper 使用 loadingMessage / noResultsMessage，不再硬编码这些字符串，未提供时保持现有默认行为。minSearchLength 下空输入仍应 fetch，只有非空且短于 minSearchLength 的输入才抑制 fetch；fallbackOptions 不用于过短情况，仅用于耗尽的加载失败。

进展：反馈修订提交 a6aef8c，工作树干净，构建声明在核心与两个 wrapper 选项类型上暴露全部请求的选项。重试 API 修正提交 2980349，工作树干净，声明暴露 'linear' | 'exponential'，时序验证确认恒定与翻倍延迟且不丢失 loading 状态。最小搜索长度修正提交 f5941cf，工作树干净；空输入正常解析，过短非空输入中止/丢弃工作、清空可见焦点与结果、置 searchTooShort，两个 wrapper 显示精确阈值消息。重试/错误状态面提交 e21417d，工作树干净。缓存 API 新增提交 1c4a50e，工作树干净。用隔离计数器重跑重试及后续检查，并补充显式取消检查。

计划：事实材料未给出后续安排。

### Decisions

- 核心 prompt 与两个 wrapper 需透传 `debounceMs`、`cacheResults`、`maxCacheSize`、`minSearchLength`、`maxRetries`、`retryDelay`、`retryBackoff`、`staleWhileRevalidate`、`fallbackOptions`、`loadingMinDuration`。
- 核心 autocomplete prompt 增加 `clearCache()` 方法：`cacheResults` 启用时清除缓存的异步结果，缓存关闭时调用无害。
- `loadError` 与 `retryCount` 随其余瞬态异步状态在新输入/提交/取消/关闭时重置。
- wrapper 需使用 `loadingMessage` / `noResultsMessage`，不再硬编码这些字符串；未提供时保持现有默认行为。
- `minSearchLength` 下空输入仍应 fetch；只有非空且短于 `minSearchLength` 的输入才抑制 fetch。

### Progress

- 2026-11-26: 重试 API 修正提交为 `2980349`，工作树干净，声明暴露 `'linear' | 'exponential'`，时序验证确认恒定与翻倍延迟且不丢失 loading 状态。

## 容器异步初始化

发布时排除无关的 `package-lock.json` 改动。

发布时排除无关的 `package-lock.json` 改动。
`initialize()` 严格按层级执行：第 N 层全部完成后才启动第 N+1 层；并发上限仅限制层内并行。
新增并公开导出 `AwilixInitializationError`；initializer 失败时抛该错误，消息含注册名与原始错误消息，原始错误暴露为 `err.cause`；回滚 disposer 失败不替换该错误。
新增并导出 `AwilixNotInitializedError`；未初始化时解析带 initializer 的服务抛该错误，消息含 "not initialized"；无 initializer 的服务在 `initialize()` 前仍可解析。
图构建阶段循环依赖仍抛 `AwilixResolutionError`，但不标记容器失败，`initialize()` 可重试。
不新增 `dependsOn(...)` API，初始化依赖从正常解析过程推断。
`initialize()` 结果需包含 `totalDuration`、`metrics.<name>.duration`、`metrics.<name>.level`。
cookie-store-compositional-changelog-user 将结论从「initializer 失败后不允许普通重试，后续 `initialize()` 抛出匹配 `/previously failed|Cannot re-initialize/` 的错误。」改为「图构建阶段循环依赖仍抛 `AwilixResolutionError`，但不标记容器失败，`initialize()` 可重试。」
提交 `c9f8da2`：导出 `AwilixNotInitializedError`，仅拦截带 initializer 的注册直到其缓存 initializer 完成，保留内部 family-wide 绕过用于初始化图构建。
提交 `2e0af9b`：initializer 失败抛 `AwilixInitializationError`，消息含注册名与原始消息，`.cause` 为原始错误对象，原始错误不被修改，回滚 disposer 失败被抑制。
cookie-store-compositional-changelog-user 将结论从「initializer 失败时按逆初始化顺序用 `dispose()` 回滚已初始化服务；disposer 抛错时保留原始初始化错误为主错误。」改为「新增并公开导出 `AwilixInitializationError`；initializer 失败时抛该错误，消息含注册名与原始错误消息，原始错误暴露为 `err.cause`；回滚 disposer 失败不替换该错误。」
提交 `aee6fd7`：层级批处理调度器，层内并发受限，失败后不启动同层排队任务并等待运行中任务结束。

### Decisions

- 发布时排除无关的 `package-lock.json` 改动。
- 图构建阶段循环依赖仍抛 `AwilixResolutionError`，但不标记容器失败，`initialize()` 可重试。
  - Earlier (superseded): initializer 失败后不允许普通重试，后续 `initialize()` 抛出匹配 `/previously failed|Cannot re-initialize/` 的错误。
- 新增并公开导出 `AwilixInitializationError`；initializer 失败时抛该错误，消息含注册名与原始错误消息，原始错误暴露为 `err.cause`；回滚 disposer 失败不替换该错误。
  - Earlier (superseded): initializer 失败时按逆初始化顺序用 `dispose()` 回滚已初始化服务；disposer 抛错时保留原始初始化错误为主错误。

### Progress

- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「initializer 失败后不允许普通重试，后续 `initialize()` 抛出匹配 `/previously failed|Cannot re-initialize/` 的错误。」改为「图构建阶段循环依赖仍抛 `AwilixResolutionError`，但不标记容器失败，`initialize()` 可重试。」
- 2026-11-26: cookie-store-compositional-changelog-user 将结论从「initializer 失败时按逆初始化顺序用 `dispose()` 回滚已初始化服务；disposer 抛错时保留原始初始化错误为主错误。」改为「新增并公开导出 `AwilixInitializationError`；initializer 失败时抛该错误，消息含注册名与原始错误消息，原始错误暴露为 `err.cause`；回滚 disposer 失败不替换该错误。」
