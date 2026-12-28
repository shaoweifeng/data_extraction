# API 契约

## 1. 用途

本文档记录当前前后端依赖的正式 HTTP 契约。`/api/qa/*` 和 `/api/review/*` 是现行公开路径；模块实现分别位于 `core/quality` 和 `core/screening`，路径名称不代表旧兼容入口。

## 2. 统一规则

- 认证：使用 Django Session。未登录请求返回 `401/403` 或跳转响应（依视图类型）。
- CSRF：`POST` / `PATCH` / `PUT` / `DELETE` 必须携带 `X-CSRFToken`。前端从 `csrftoken` Cookie 读取。
- 项目可见性：超级管理员和 `role=admin` 可见全部项目；普通用户只可见自己的项目。
- 不存在与无权访问项目级资源时，对外统一使用 `404`，避免泄露资源是否存在。
- QA 函数视图成功响应：`{"ok": true, "data": ...}`。
- QA 函数视图失败响应：`{"ok": false, "error": ...}`。
- 初筛复核视图保留原有顶层响应字段，错误为 `{"error": ...}`。
- 排空和维护期间被阻止的接口返回 `503`，并携带 `SYSTEM_DRAINING` 或 `SYSTEM_MAINTENANCE` 错误码。

## 3. 账户认证

| 方法 | 路径 | 核心契约 |
|---|---|---|
| GET | `/api/auth/legal/current/` | 当前服务协议和隐私政策版本、日期及正文摘要 |
| GET | `/api/auth/legal/{terms|privacy}/` | 获取当前版本协议正文；匿名可访问 |
| POST | `/api/auth/register/` | V2 注册；必须分别同意当前服务协议和隐私政策，接受记录与账户原子创建 |
| POST | `/api/auth/email/verify/` | 消费单次 Token；激活邮箱和账户，使用幂等键发放欢迎积分 |
| POST | `/api/auth/email/resend/` | 重发验证邮件；无论邮箱是否存在均返回相同成功提示 |
| POST | `/api/auth/login/` | 支持用户名或已验证邮箱；未激活用户使用统一的用户名或密码错误响应 |
| POST | `/api/auth/password/forgot/` | 申请重置邮件；无论邮箱是否存在均返回相同成功提示 |
| POST | `/api/auth/password/reset/` | 消费 30 分钟单次 Token、设置新密码并使已有会话失效 |
| POST | `/api/auth/password/change/` | 登录用户验证当前密码后改密；保留当前会话并使其他会话失效 |
| POST | `/api/auth/email/change/request/` | 验证当前密码，向新邮箱发送验证链接；原邮箱继续有效 |
| POST | `/api/auth/email/change/confirm/` | 验证新邮箱后原子替换可信邮箱，并通知旧邮箱 |

验证和密码重置 Token 的原文只进入邮件和 Celery 消息，数据库只保存 SHA-256 摘要。邮件链接使用 URL Fragment，避免 Token 进入 Web 访问日志；前端读取后再通过 POST 提交。重发会作废同用途旧 Token。邮箱激活重复访问返回幂等成功；密码重置和邮箱变更 Token 使用后不可再次消费。

注册请求还必须提交 `accept_terms=true`、`accept_privacy=true`、`terms_version` 和 `privacy_version`。后端拒绝旧版本或未显式同意，并保存正文 SHA-256、接受时间及不可逆请求摘要；不得仅依赖前端勾选状态。

## 4. 核心项目资源

| 方法 | 路径 | 核心契约 |
|---|---|---|
| GET/POST | `/api/projects/` | 列出可见项目 / 创建归属当前用户的项目 |
| GET/PATCH/DELETE | `/api/projects/{id}/` | 读写或直接删除可访问项目 |
| GET | `/api/projects/{id}/stages/` | 项目阶段和步骤 |
| GET | `/api/projects/{id}/ai_screen_inputs/?limit=&offset=` | 数据库待筛文献分页，返回 `reference_id` 与真实题名 |
| GET | `/api/stages/`, `/api/steps/`, `/api/tasks/`, `/api/files/` | 仅返回可见项目的下级资源 |
| POST | `/api/tasks/` | `project`, `task_type`, `config`；项目必须可访问 |
| POST | `/api/files/` | 文件必须归属可访问项目，`stage/step/project` 关系必须一致 |

## 5. 初筛人工复核

| 方法 | 路径 | 输入 / 输出要点 |
|---|---|---|
| GET | `/api/review/list/?project=&step=&decision=&q=&page=&page_size=` | 分页文献，验证 `step` 属于可访问项目的 `review` 步骤 |
| POST | `/api/review/submit/` | `project`, `step`, `screening_run`, `reviews[].reference_id` |
| GET/PATCH | `/api/review/runs/{run_id}/references/{reference_id}/` | 按运行与文献读取详情或更新决定 |
| GET | `/api/review/stats/?project=&run=` | 数据库运行统计；可指定历史运行只读查看 |
| POST | `/api/review/complete/` | `project`, `step`, `screening_run` |
| POST/GET | `/api/review/runs/{run_id}/references/{reference_id}/notes/` | 追加 / 读取运行内文献备注 |

## 6. QA

| 方法 | 路径 | 输入 / 输出要点 |
|---|---|---|
| GET | `/api/qa/refs/?project_id=` | 项目 QA 文献列表 |
| POST | `/api/qa/refs/import/` | `project_id`, `source_stage`；初筛数据库链路只读取当前文献集匹配的最新已完成运行，返回导入/跳过数量、来源运行和修订；没有匹配运行时返回 409 且保留原 QA 数据 |
| POST | `/api/qa/refs/upload/` | multipart PDF；默认单次 20 个、单文件 50 MiB、合计 200 MiB，并校验 MIME、PDF 文件头和项目内 SHA-256 去重；创建后先返回待处理状态 |
| PATCH | `/api/qa/refs/{id}/` | 只允许 schema 中声明的文献字段 |
| POST | `/api/qa/refs/batch-method/` | `ref_ids[]`, `quality_method`；必须是同一可访问项目 |
| GET | `/api/qa/fulltext-assets/{id}/download/` | 项目权限校验后的私有 PDF 流，不暴露存储 URL |
| POST | `/api/qa/fulltext-assets/{id}/retry/` | 重试保留原始 PDF 的暂时性处理失败；被拒绝或已清理的文件不可重试 |
| POST | `/api/qa/eval/start/` | `project_id`, `ref_ids[]`, `model_ids[]`；验证项目、文献、模型和积分 |
| GET | `/api/qa/eval/progress/?project_id=` | 项目评价进度 |
| GET/PATCH/POST | `/api/qa/signal-items/...` | 仅访问可见项目的 QA 文献和信号问题 |
| GET | `/api/qa/domain-results/?qa_ref_id=` | 文献领域汇总 |
| POST | `/api/qa/chart/preview/` | `project_id`, `quality_method`, `ref_ids[]` |
| POST | `/api/qa/chart/generate/` | 同上，另含 `study_labels`, `orientation`, `lang`；返回 `202` 和异步 `task_id` |
| GET/PATCH | `/api/qa/chart/settings...` | 读写项目图表标签设置 |
| POST | `/api/qa/export/excel/` | `project_id`, `quality_method`, `include_unconfirmed` |

## 7. 运维接口

| 方法 | 路径 | 核心契约 |
|---|---|---|
| GET | `/api/health/live/` | Web 进程存活检查 |
| GET | `/api/health/ready/` | MySQL、Redis和维护状态就绪检查 |
| GET | `/api/system/status/` | 公开的 normal/draining/maintenance 状态与通知 |
| POST | `/api/presence/heartbeat/` | 登录用户页面心跳 |
| GET | `/api/operations/status/` | 仅管理员；在线用户、任务、Celery和安全停机判断 |
| POST | `/api/operations/state/` | 仅管理员；切换系统运行状态 |
| POST | `/api/operations/tasks/pause/` | 仅管理员；协作式暂停可恢复的长任务 |
| POST | `/api/operations/tasks/resume/` | 仅管理员；恢复维护暂停任务 |

## 8. 用户反馈

| 方法 | 路径 | 核心契约 |
|---|---|---|
| POST | `/api/feedback/` | 仅普通登录用户；multipart，必须携带 UUID 格式的 `Idempotency-Key`；返回反馈编号和当日剩余次数 |
| GET | `/api/feedback/attachments/{uuid}/` | 仅附件所属用户或管理员；图片来自私有存储，不暴露真实文件路径 |

反馈正文、图片数量/大小、分钟频率和每日次数均由服务端校验。相同用户使用相同幂等键重试时返回原反馈且不重复计数。反馈提交接口在排空或维护模式下仍可用。

## 9. 自动化门禁

- Python 3.12、Django 5.2 兼容。
- `manage.py check`、迁移漂移检查和 `core.tests` 必须通过。
- 前端使用 Node 22 仅在本地/持续集成构建；服务器可继续使用 `--no-build` 和已提交的 `web/dist`。
- CI 检查构建后 `web/dist` 无差异，确保提交的产物与源码一致。

## 10. 机器可读 Schema

- OpenAPI 3.0 基线文件：`docs/openapi.json`。
- 运行时地址：`GET /api/schema/`。
- Schema 本身、前端关键路径覆盖和核心响应形状由持续集成中的契约测试校验。

## 文献检索（分阶段接入）

`/api/research/` 已完成书目存储、初筛衔接和阶段 3 的统一计费/资源控制，已接入项目工作区“文献检索”。完整范围及后续状态见 [文献检索合入计划](./literature-search-integration-plan.md)。接口使用 Session/CSRF 和项目访问策略，错误为 `{"error": "...", "code": "..."}`（部分通用错误不含 code）。

| 方法 | 路径（省略 `/api`） | 当前行为 |
|---|---|---|
| GET / POST | `/research/searches/` | 项目任务分页 / 派发检索，POST 返回 202 |
| GET | `/research/searches/{run_id}/` | 任务状态及分页题录 |
| POST | `/research/searches/{run_id}/cancel/` | 停止获取，保留已存记录 |
| POST | `/research/searches/{run_id}/retry/` | 新建重试任务，返回 202 |
| GET | `/research/searches/{run_id}/export/` | 流式 RIS，或 `export_format=nbib`；预览不能导出；无 PMID 的 NBIB 请求返回 422，须改用 RIS |
| POST | `/research/searches/{run_id}/export/` | 完整结构化快照送入初筛（202），重复请求返回原批次（200）；部分结果须 `acknowledge_partial=true` |
| GET / POST | `/research/strategies/` | 策略历史/可用字段 / 保存策略版本（201） |
| POST | `/research/strategies/{action}/` | compile、preview、mesh、verify-mesh、suggest、suggest-group、annotate、translate-terms |
| GET / POST | `/research/prompts/` | researcher/管理员读取/保存提示词版本 |
| POST | `/research/prompts/{action}/` | render 预览 / test 测试，均需 researcher/管理员权限 |

GET 项目列表用 `project_id` 查询参数；POST 创建/策略/提示词操作在 JSON 中传 `project_id`。运行级接口按用户可见项目查询，无权资源返回 404；项目级参数无权限返回 403。同项目只能有一个 pending/running 检索任务。题录分页 `page_size` 默认 50、最多 200。

AI 辅助（suggest、suggest-group、annotate、translate-terms 和提示词 test）使用统一模型、积分预占和实际用量结算；手工编译、数据库请求、MeSH 和 render 不调用模型。排空期间阻止新检索/策略写入，但允许读取和停止检索；支付通知等原有例外保持不变。

阶段 3 的补充契约：

- AI 请求可传 `model_id`，省略则使用平台默认模型；建议携带 1～128 字符的 `Idempotency-Key` 请求头。同用户同编号同内容重放已完成结果，进行中或改变内容返回 409；失败后重试须换新编号。不携带时每次按新请求处理。结果过期返回 410。
- AI 成功响应增加 `billing`：`task_id`、`model_id`、`credits_consumed`、`is_unlimited`、`pricing_version`。researcher 正常计费，管理员沿用免费审计规则。提示词读取/保存/render/test 仍须 researcher 或管理员，项目隔离保持不变。
- 余额不足 402，检索 AI 槽位不足时任务排队（提交返回 202），非 AI 辅助接口限频或题录检索队列满返回 429，存储额度不足 413；模型/费率/Redis/计费配置不可用 503。模型超时/无可审计用量/输出格式无效返回 502；格式无效或迟到结果由平台承担成本。结算暂未完成返回 503、`search_settlement_pending`，保留用量并由后台恢复，不要换编号重复调用。
- 检索响应增加 `task_id`、`started_at`、`heartbeat_at`、`storage_bytes`、`limits_snapshot`、`retention_expires_at`。仅转入初筛时检查初筛剩余容量；累计网络流量只统计、不限额；达到预算时保留部分记录并明确提示。重试创建新轮次，不续写旧轮次。取消、总超时或中断后已存记录保留。
- `literature_search` / `search_ai` 可从任务中心读取或停止，不能经通用任务接口修改/删除/恢复；使用检索专用重试。项目中有进行中的检索或待结算 AI 调用时，删除项目返回 403，待停止与恢复结算结束后再删。
- 策略历史 GET 支持 view=topics（每主题最新版本）或 topic_id（主题版本），以 next_before 作为下页 before，page_size 默认 30、最多 50。
- 正式题录随项目保留，停止后仍可下载已保存题录；预览默认保留 30 天。过期检索清理题录和大快照、保留查询历史，导出/转初筛返回 410。AI 原文和缓存结果同期限清理，用量与账本审计保留。新增资源默认值和部署依赖见实施计划及 `.env.example`。

阶段 2 的补充契约：

- 创建检索可选传 `strategy_id`：须是本项目、PubMed 且检索式相同的策略；执行时保存策略副本，后续编辑不会改变旧任务。全量获取和重试继承原快照。
- 任务响应增加 `strategy_snapshot` 和 `screening_batch_id`；题录响应增加完整 `bibliography` 与逐字段 `field_status`，含义见实施计划。原始响应保存在服务端，不在列表中返回。
- 初筛衔接复用上传导入的权限、容量、文件、并发、存储配额及任务状态机；超限不截断数据。派发失败返回 503、`batch_id`、`batch_status` 和错误，重复点击不新建批次，应到初筛重试原批次。
- 筛选参考记录通过“导入批次 + 来源记录标识”关联检索原记录；私有快照包含执行策略、原始响应及哈希，去重保留成员来源。

阶段 4 的补充契约：

- 项目工作区入口 `/workspace/{projectId}?stage=SEARCH`，按原三步检索框架展示。设计页进入题录预览前保存策略版本，通过 `strategy_id` 保留完整执行快照。
- `GET /research/searches/` 在原分页结构上增加 `active_run`（当前项目的 pending/running 任务，或 null），不受当前历史页码影响。任务响应增加 `screening_batch_status`（无关联批次时 null）。
- 转入初筛后前端跳转 `/workspace/{projectId}?stage=SCREEN_1&import_batch={batchId}`，定位文献解析步骤并展示批次上下文；失败批次保留链接，应在初筛重试已有批次。
