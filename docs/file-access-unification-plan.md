# 文件访问权限统一：盘点与阶段交付

> 存储布局更新：当前已采用单一 `PLATFORM_STORAGE_ROOT`（默认 `data/`）的新布局。下文早期盘点和阶段记录中的旧目录、分模块根目录参数及兼容说明仅作历史记录；当前读写、配置与清理规则以 [统一文件存储布局](storage-layout-and-backup.md) 为准，不兼容旧项目文件路径。

## 范围和进度

2026-12-09 完成阶段 1～2；2026-12-10 完成阶段 3 的受控链接替换和阶段 4 的应用侧直出关闭。`/media/` 现为数据库记录驱动的鉴权兼容入口，不再使用 Django static.serve。线上 Nginx 尚未连接核查或修改，代理侧收口需按 [部署与验收](file-access-deployment.md) 执行，不能仅凭应用测试宣称线上已完成。

本次不移动现有文件，不修改数据库结构或存储根目录，不删除历史文件。业务链接改为 `/api/files/<id>/preview/` 或 `/download/`；未知文件、目录外路径和跨项目链接不提供兼容。私有目录仍不应移到静态公开根目录下。

## 阶段 1：存储与访问清单（改造前盘点）

| 文件类型 | 数据归属 / 元数据 | 默认存放位置 | 当前读取入口 | 访问规则 |
| --- | --- | --- | --- | --- |
| 通用项目输入、历史题录、初筛结果及图表等产物 | `DataFile.project`、阶段、步骤、产物类型 | `media/projects/project_<id>/stages/...`，默认 Storage | `/api/files/<id>/download/`；同时存在 `/media/...` 直出风险 | 登录 + `file.download` + 项目可见性 |
| 初筛原始题录 | `ReferenceImportFile.import_batch.project`；关联 `DataFile` | `SCREENING_IMPORT_UPLOAD_ROOT`，默认 `private_media/screening_imports` | `/api/files/<source_file_id>/download/`，优先打开私有题录 | 同上；此时 `DataFile.file` 可为空，不能仅依赖该字段 |
| 复筛原始题录 | `RescreenImportFile.batch.project` | `RESCREEN_IMPORT_UPLOAD_ROOT`，默认 `private_media/rescreening/imports` | `/api/rescreening/imports/files/<id>/download/` | 登录 + 项目可见性 |
| 共享全文 PDF | `FulltextAsset.project`；复筛 / QA 通过关联引用同一资产 | `FULLTEXT_UPLOAD_ROOT`，默认 `private_media/fulltext` | `/api/fulltext/assets/<id>/download/` | 登录 + 项目可见性 + ready 状态；支持 HEAD / Range |
| 共享全文提取文本、分块索引 | 同一 `FulltextAsset` | 同上 | 无原始文件通用公开下载入口；领域证据接口返回受控片段 | 与全文所属项目一致；不能整体公开映射 |
| 旧版 QA PDF、提取文本、分块索引 | `QAFulltextAsset.project` 与 `qa_reference.project` | `QA_FULLTEXT_UPLOAD_ROOT`，默认 `private_media/qa_fulltext` | PDF `/api/qa/fulltext-assets/<id>/download/`；文本供内部证据流程读取 | 登录 + QA 文献项目可见性；两项目外键必须一致 |
| 复筛导出文件、快照 | `RescreenExport.project`、状态、完成凭据与保留期 | `RESCREEN_EXPORT_UPLOAD_ROOT`，默认 `private_media/rescreening/exports` | `/api/rescreening/exports/<id>/download/`，只提供产出文件 | 登录 + 项目可见性；未完成或过期维持 410；快照不公开 |
| QA Excel 即时导出 | 请求对应的 QA 项目 | 即时生成响应；部分图表 Excel 为 `DataFile` | POST `/api/qa/export/excel/` | 登录 + 项目可见性；生成条件沿用 QA |
| 检索 RIS / NBIB 即时导出 | `LiteratureSearch.project`；题录在数据库中 | 流式生成，不需先存磁盘文件 | GET `/api/research/searches/<id>/export/` | 登录 + 项目可见性 + 原有可导出状态校验 |
| QA 交通灯图、比例图、历史图表 Excel | `QAChart` 关联项目及 `DataFile` | `media/...`；任务生成过程还有工作目录 | 图表 / 导出状态接口与任务结果当前返回 `.file.url` | 应按项目授权；阶段 3 要替换为受控预览 / 下载链接 |
| 任务日志、进度和检查点 | `Task.project`；`log_file`、`progress_file` | 当前 `workspaces/project_<id>/.../logs`；兼容历史 `media/projects/project_<id>/...` | `/api/tasks/<id>/logs/`、`/tail/` 返回日志 JSON | 登录 + 项目可见性；日志仅允许读取该项目目录 |
| 反馈图片 | `FeedbackAttachment.feedback.user`；反馈可关联项目 | `FEEDBACK_UPLOAD_ROOT`，默认 `private_media/feedback` | `/api/feedback/attachments/<uuid>/` | 提交人或平台管理员；项目关联不额外授权他人 |
| 联系二维码 | 启用的 `ServiceContactSetting` | `SERVICE_CONTACT_UPLOAD_ROOT`，默认 `private_media/service_contact` | `/api/billing/service-contact/qr/` | 登录且全局配置、记录均启用；不是按项目授权 |
| 外部系统上传图片 | `ExternalImageUpload`、外部请求标识 | `EXTERNAL_IMAGE_UPLOAD_ROOT`，默认 `private_media/external_images` | `/api/external/images/` 只有上传，返回路径，无 GET 下载接口 | 独立 Bearer API Key；网页登录角色不能替代 Key |
| 前端静态文件、站点图标等 | 代码发布资源 | `web/dist`、静态文件目录 | `/assets/` 等 | 设计上公开；不纳入用户私有文件鉴权 |

代码定位：

- `platform_backend/settings.py`：MEDIA_ROOT、各模块存储根目录与默认 Storage。
- `platform_backend/urls.py`：生产模式仍有效的 `/media/` 文件直出。
- `core/services/access_policy.py`：项目访问事实来源。
- `core/serializers.py::DataFileSerializer.get_file_url`：通用文件已返回鉴权下载接口。
- `core/fulltext/access.py`：共享全文与旧 QA 全文适配，不为联动重复复制 PDF。
- `core/quality/api/chart_views.py`、`export_views.py` 和 `core/quality/executors/chart.py`：待替换的图表 `.file.url`。
- `core/services/storage_quota_service.py`：数据库引用为基础的配额统计；已有避免初筛原件重复计费的处理。
- `core/artifacts/services.py`、各领域 cleanup 服务：文件注册及清理；本次不修改删除规则。

### 本地只读检查

本地默认目录检查发现 `media/projects`、`private_media/{screening_imports,fulltext,qa_fulltext,external_images,service_contact}` 和项目工作目录；反馈 / 复筛导入导出目录可能为空或使用独立配置，不能根据目录是否存在判断功能是否启用。

这里只检查了代码和本地目录结构，未读取业务文件正文、未查询业务数据库来识别孤儿文件，也未执行清理。因此不将目录中文件数量等同于有效引用数，不根据盘点删除二维码、PDF 或历史导出。

本地未发现可直接核验的 Nginx 可执行文件或上述默认 Homebrew 配置；仓库未提供线上 Nginx 配置，不能推断线上是否已有独立拦截。后续上线前需核对实际生效的 `nginx -T` 中所有 `/media/`、私有目录及工作目录映射。

### 权限决策

1. 当前产品没有项目协作者。普通用户、研究者只访问自己的项目；超级用户或 `role=admin` 按现有 `ProjectAccessPolicy` 跨项目访问。`is_staff` 本身不等于平台管理员。
2. 文件访问必须先按归属过滤数据库对象，再打开 Storage；无权访问和不存在的 ID 都不透露资源是否存在。
3. `file.download` 的额外权限维持在通用文件接口；其他接口的领域授权不另造一套角色能力。研究诊断权限不会扩展项目读取范围。
4. 反馈以仍存在的提交用户外键授权；用户删除后仅管理员可读，不能拿历史用户 ID 快照授予新账号权限。
5. 联系二维码保留“已登录用户共享”语义；外部图片保留独立 API Key 语义；静态发布资源仍公开。
6. 原始 PDF、题录、生成结果、反馈和日志属于私有内容。取得准确路径、文件名或 ID 并不构成授权。

## 阶段 2：公共逻辑与已接入入口

### 权限过滤

新增 `core/services/file_access.py`：

- `FileAccessPolicy.project_resources` 统一使用 `ProjectAccessPolicy.visible_projects` 过滤，支持服务端指定的项目关联字段。
- `can_read_personal_attachment` 统一处理附件所有者 / 管理员判断，不用关联项目扩大反馈可见性。
- 已接入通用文件、共享全文下载、QA PDF、复筛题录与导出、任务日志的查询，以及反馈附件授权。联系二维码继续由认证装饰器和启用条件授权。

### 文件响应

新增 `core/services/file_response.py`：

- 只接收由业务对象取得的 FieldFile / Storage，不提供客户端任意路径参数。
- 校验持久化文件名，拒绝绝对路径、父级遍历、异常路径及逃出本地 Storage 根目录的符号链接；兼容无本地 path 的对象存储。
- 统一 `private, no-store`、`nosniff` 和安全下载文件名；仅显式允许 PDF / 常见图片 inline，其余内容按附件处理。
- 支持 GET / HEAD、有限单段 Range、If-Range、ETag；不整文件读入内存；关闭响应或中止流时关闭句柄。
- 共用逻辑将文件缺失转换为 Http404，由各接口保留原有 404 / 410 和响应结构。
- `private_response_headers` 也用于 QA Excel、检索 RIS / NBIB 即时导出；任务日志 JSON 复用私有缓存头。
- `core/fulltext/downloads.py::pdf_response` 保留兼容适配入口，复筛及旧 QA PDF 均走公共实现。

QA PDF 的下载入口改用平台会话认证，无登录时与其他受控文件接口一样返回 401，不再跳转到 HTML 登录页；支持 HEAD。上传、执行任务、计费、文件保留期均不变。

### 任务日志路径

`Task.log_file` 不能被当成可信绝对路径：即使当前任务对用户可见，日志路径也只能落在该项目的工作目录或历史 media 项目目录。拒绝跨项目、目录外路径及符号链接逃逸；拒绝时回退已有 Task.logs / 原有状态提示，不回显服务器物理路径异常。

## 阶段 3～6 的实现与部署边界

### 阶段 3：替换直链（已完成）

- 通用文件新增 GET / HEAD 预览接口，仅允许常见图片和 PDF 在线预览；HTML / SVG 等不支持类型返回 415，复用阶段 2 的权限、路径检查和 PDF Range。
- QA 图表信息、导出状态和执行器返回资源接口链接；跨项目文件外键不返回链接。历史 QA 任务结果读取时依据同项目 DataFile 记录改写旧媒体地址，不重写数据库或访问旧域名；未匹配地址置空。
- 浏览器图表缓存不再代替服务端授权，读取时清理旧缓存。图片及历史下载先通过当前会话获取 Blob，401 / 403 或 HTML 登录页不能保存成 PNG。
- 后台通用文件、联系二维码、旧 QA 全文使用受控链接，继续遵守启用条件。结构化日志元数据不再回显磁盘路径；内部数据库记录不变。外部图片 API 的路径返回协议不在本轮变更。

### 阶段 4：关闭直出（应用侧完成，线上 Nginx 待部署核验）

- 已删除 Django 媒体目录直出，旧媒体地址只匹配已授权 DataFile 记录。无记录的磁盘文件对管理员也返回 404；private_media / workspaces URL 明确拒绝，不回退到 SPA。
- 提供 `deployment/nginx/private-files.conf`，媒体兼容地址转发 Django，私有目录和工作目录拒绝访问。它需要部署到实际 HTTP / HTTPS server，不能与旧静态 alias 并存。
- 提供只读 `check_file_access_runtime --json` 检查应用路由和静态目录边界，不查询数据库；输出明确标注 Nginx 未验证，不能代替线上代理与 HTTP 验收。
- 未取得线上 Nginx 配置，未执行服务器修改。API 通过权限校验不等于代理已安全；具体发布和验证见 [部署与验收](file-access-deployment.md)。

### 阶段 5：配置、历史处理与备份边界（已完成，布局按后续决策调整）

- 后续按用户要求直接采用统一 `data` 布局，替代最初保留三目录的方案，不兼容旧项目文件路径。
- 只有 `PLATFORM_STORAGE_ROOT` 一个根目录配置，按项目、功能及文件生命周期划分子目录；全文集中在项目 fulltext 下，任务按任务 ID 隔离。
- 正式文件、上传临时文件、工作目录、日志与断点、平台附件共用根目录。新文件记录和任务路径使用根目录相对键。
- 盘点和校验复制只扫描一棵数据树；复制工具版本 2 不转换旧布局。旧业务目录保持原样，不自动搬迁或删除。
- 项目删除、任务保留、复筛临时导出与平台附件清理均按新布局重新限定范围，保留事务和活动任务保护。
- 当前配置、操作与扩展约定见 [统一文件存储布局](storage-layout-and-backup.md)。此前验证记录保留为阶段历史，最终布局以此文档为准。

### 阶段 6：真实部署与验收（待执行）

线上 Nginx 修改按用户要求暂缓。真实代理访问验证、备份恢复演练及可选数据盘切换仍需在部署阶段执行；应用测试与临时文件复制测试不代替线上验收。

## 验收方法

测试使用 `platform_backend.test_settings`、临时目录和测试文件；不运行业务数据库迁移，不调用真实支付 / 模型 / 文献网络接口。

新增 `core/tests/test_file_access.py`，覆盖用户 / 研究者 / 管理员 / 未登录矩阵、跨项目 ID、HEAD、原始文件缺失、QA 两项目字段不一致、PDF Range / If-Range、文件名安全、目录 / 符号链接逃逸、无本地 path 的存储、流句柄释放和任务日志目录限制。

同时回归初筛导入原件、复筛导出、QA PDF、反馈附件、服务二维码、检索导出及平台任务日志。阶段 3～4 新增测试覆盖受控预览、历史链接、跨项目、无记录磁盘文件、后台展示和部署检查。线上仍需核对代理，不能将应用检查当成 Nginx 验收。

验证结果：完整后端回归共 875 项，858 项通过、17 项按条件跳过；新增 12 项文件访问测试已包含其中。`makemigrations --check --dry-run` 显示无变更；本轮未修改前端源码或生成文件。

2026-12-10 阶段 3～4 验证：后端完整回归共 884 项，867 项通过、17 项按条件跳过；前端 135 项测试及临时目录构建通过。模拟接口的浏览器验收确认两张 PNG 文件的名称与字节正确，403 显示失败且不产生额外下载。`check_file_access_runtime --json` 应用侧通过、Nginx 明确为未验证；迁移检查无变化。阶段 3 修改了前端源码，未修改仓库中的前端生成文件。

2026-12-10 阶段 5 验证：后端完整回归共 896 项，879 项通过、17 项按条件跳过；随后补充复制完成后的源 / 目标复核，并通过包含该场景的 13 项存储专项测试。迁移检查无变化，文件访问运行检查应用侧通过。实际本地盘点禁止数据库访问，只读扫描目录；所有复制及删除验证均使用临时目录和测试数据。本阶段未修改前端生成文件，未执行线上 Nginx 操作。
