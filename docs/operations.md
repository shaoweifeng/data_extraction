# 运行维护说明

文献复筛混合导入更新需迁移至 **0065** 并重启后端、Worker、Beat。0056 为后台中文展示元数据迁移；0057 增加持久化导入模式并根据历史导入批次回填，不会清空已有文献或评价。导出私有目录、大小/保留期参数、凌晨清理、回退边界及人工验收统一见 [复筛方案](fulltext-rescreening-plan.md)第 18 节。不要把导出目录映射为公开静态资源。

### 复筛混合导入与清空

上传/导入步骤可自由切换初筛导入、PDF 全文和题录上传，按批次追加到同一个复筛文献集，无需清空。0065 将原有导入模式字段改作来源记录：单一来源沿用原值，多种来源记录为 mixed，历史混合项目也可直接继续导入；迁移不删除或重建业务数据。切换标签不发起导入或修改数据，实际上传仍检查修订号、权限、容量、重复文件及活动任务。

已有文献的全文绑定、AI 结果、人工决定和质量评价来源关联保留；新增文献单独进入待处理流程，全集版本变化会使旧的最终导出完成标记失效。不同来源不会仅按相似标题自动合并。PDF 全文导入会新增复筛文献；给已有题录补 PDF，应在“全文查找绑定”上传或选择本地已有全文，避免重复建文献。

“清空当前文献”仅允许项目所有者或有相应权限的管理员确认执行。服务端拒绝活动任务、处理中 PDF、导出及未结算积分，并检查文献修订号、模式和审核指纹，避免旧页面清空刚更新的内容。操作删除全部复筛输入、标准、AI/审核/导出/任务记录及相关操作日志；初筛数据保持独立，已扣积分及账单不回滚。无人引用的私有全文和导入/导出文件在数据库提交后删除。

已联动质量评价时，保留 QA 文献、书目/原始数据来源快照、共享 PDF 与已有评价，解除指向被清空复筛记录的外键。再次导入时，根据同一项目内的来源初筛 ID、原题录文件哈希及记录位置、PDF 哈希或 DOI 识别保留的 QA 文献；需要确认来源差异，但不重复创建或覆盖原评价。多个旧 QA 条目同时匹配时拒绝自动导入，要求先核对。缺失 QA 来源快照时拒绝清空。未知来源、扫描 PDF 等无法稳定识别的条目仍需人工核对。

排除标准增删直接提交，并允许删至空列表；空列表不能启动 AI。初筛标准通过项目权限校验的只读接口查看。人工审阅点击决定即保存，排除需先确认理由；备注按 Enter 或点击备注保存图标提交。无需新增环境变量。

## 环境变量

| 变量 | 必需性 | 说明 |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | 生产必需 | Django 签名密钥，禁止提交到 Git |
| `DJANGO_DEBUG` | 可选 | 生产环境设为 `False` |
| `DJANGO_ALLOWED_HOSTS` | 生产必需 | 逗号分隔的允许主机 |
| `DB_NAME/DB_USER/DB_PASSWORD/DB_HOST/DB_PORT` | 必需 | MySQL 连接参数 |
| `CELERY_BROKER_URL` | 必需 | Redis Broker 地址 |
| `CELERY_RESULT_BACKEND` | 可选 | 默认使用 Django 数据库 |
| `ACCOUNT_REGISTRATION_V2_ENABLED` | 可选 | 新注册链路开关；阶段 2 依赖该开关 |
| `REQUIRE_EMAIL_VERIFICATION` | 可选 | 新用户是否必须通过邮件激活；本地真实 SMTP 链路已验收，生产在发信域名验收后开启 |
| `EMAIL_BACKEND` | 阶段 2～3 必需 | 本地可使用 console，生产必须使用可用的 SMTP backend |
| `DEFAULT_FROM_EMAIL` | 阶段 2～3 必需 | 默认“循证智筛 <account@localhost>”，生产替换为已验证发件地址 |
| `PUBLIC_BASE_URL` | 阶段 2～3 必需 | 激活、重置密码和邮箱变更链接的基地址；生产必须使用公开 HTTPS 域名 |
| `ACCOUNT_RATE_LIMIT_ENABLED` | 生产必需 | 公开注册或登录保护启用时设为 `True` |
| `RATE_LIMIT_REDIS_URL` | 生产必需 | 账户限流专用 Redis 地址，建议使用独立逻辑库 |
| `TRUSTED_PROXY_IPS` | 生产必需 | 可信 CDN/Nginx 地址或 CIDR，逗号分隔 |
| `PASSWORD_RESET_*` | 可选 | 密码重置链接有效期、重发间隔及邮箱/IP 每日限额；默认 30 分钟、60 秒、10 次、20 次 |
| `EMAIL_CHANGE_*` | 可选 | 邮箱变更链接有效期、重发间隔及用户/IP 每日限额；默认 24 小时、60 秒、10 次、20 次 |
| `ACCOUNT_SECURITY_CHANGE_*` | 可选 | 修改密码/邮箱的用户和 IP 防爆破窗口与次数；默认 10 分钟、用户 10 次、IP 30 次 |
| `ACCOUNT_LEGAL_VERSION` | 阶段 4 必需 | 当前服务协议和隐私政策版本；正文变化必须同步升级版本 |
| `LEGAL_OPERATOR_NAME` | 生产必需 | 营业执照上的经营主体全称 |
| `LEGAL_CONTACT_EMAIL` | 生产必需 | 客服、协议说明和个人信息权利请求邮箱 |
| `LEGAL_CONTACT_ADDRESS` | 生产必需 | 经营主体有效联系地址 |
| `ACCOUNT_SECURITY_EVENT_RETENTION_DAYS` | 可选 | 脱敏账户安全事件保留天数，默认 180 |
| `SECURE_SSL_REDIRECT/SECURE_HSTS_*` | 生产必需 | HTTPS 强制跳转和 HSTS；确认全站 HTTPS 后开启 |
| `DEEPSEEK_* / DOUBAO_* / QWEN_*` | 按需 | AI Provider 地址、模型与密钥 |
| `PLATFORM_STORAGE_ROOT` | 可选 | 唯一私有数据根目录，留空为 BASE_DIR/data；项目文件与平台附件在其子目录中，不能映射为公开静态目录 |
| `MPLCONFIGDIR` | 可选 | Matplotlib 缓存目录；启动脚本默认使用项目 `.cache` |
| `FEEDBACK_DAILY_LIMIT` | 可选 | 普通用户每日反馈上限，默认 5 |
| `FEEDBACK_MAX_IMAGES` | 可选 | 单条反馈图片数上限，默认 3 |
| `FEEDBACK_MAX_IMAGE_BYTES` | 可选 | 单张反馈图片字节上限，默认 5 MiB |
| `FEEDBACK_MAX_TOTAL_IMAGE_BYTES` | 可选 | 单条反馈图片总字节上限，默认 10 MiB |
| `EXTERNAL_IMAGE_UPLOAD_ENABLED` | 可选 | 外部图片接收接口总开关，默认关闭 |
| `EXTERNAL_IMAGE_UPLOAD_API_KEY` | 启用接口时必需 | Bearer API Key，至少 32 个随机字符，禁止提交到 Git |
| `EXTERNAL_IMAGE_UPLOAD_MAX_IMAGE_BYTES` | 可选 | 单张外部图片上限，默认 10 MiB |
| `EXTERNAL_IMAGE_UPLOAD_MAX_REQUEST_BYTES` | 可选 | 单次请求体上限，默认 12 MiB |
| `EXTERNAL_IMAGE_UPLOAD_MAX_PIXELS` | 可选 | 解码后最大像素数，默认 2500 万 |
| `SERVICE_CONTACT_ENABLED` | 可选 | 购买与售后联系方式开关，默认开启；关闭后接口不返回任何联系方式 |
| `SERVICE_CONTACT_QR_MAX_BYTES` | 可选 | 联系二维码最大文件大小，默认 2 MiB |
| `SERVICE_CONTACT_QR_MAX_PIXELS` | 可选 | 联系二维码最大像素数，默认 400 万 |

完整示例见 `.env.example`。

## 购买与售后联系入口

该入口只用于让已登录用户通过微信或邮箱联系平台，不是下单或支付系统。它不会保存用户填写内容，也不会创建申请、金额、订单、支付流水或退款记录。套餐开通仍由管理员发放套餐兑换码完成。

部署代码后先执行数据库迁移：

```bash
python manage.py migrate
```

然后使用超级管理员进入 Django Admin 的「服务联系方式」，创建唯一一条配置，填写联系人名称以及至少一种联系方式（微信号、二维码或邮箱），确认内容无误后再勾选「启用咨询入口」。二维码只支持 PNG/JPEG，最大 2 MiB，存放于私有目录并通过登录鉴权接口读取；不要通过 Nginx 或对象存储公开 URL 直接暴露该目录。

如需紧急关闭入口，将 `.env` 中 `SERVICE_CONTACT_ENABLED=false` 并重启 Web 服务。即使数据库记录仍为启用，接口也只会返回 `enabled=false`，不会泄露原联系方式。修改联系人信息不需要重启服务。

## 启动检查

先激活项目虚拟环境；启停脚本使用当前 `PATH` 中的 `python`、`celery` 和 `gunicorn`，不要求虚拟环境位于项目目录。本地构建模式执行 `./start.sh`。服务器无 Node 环境执行 `./start.sh --no-build` 前，须部署与当前源码提交匹配的 `web/dist` 构建产物；该模式不会重新构建前端。上线前至少确认：

```bash
bash -n start.sh
test -f web/dist/index.html
python manage.py check
python manage.py migrate --check
```

账户系统的生产变量、域名、邮件、法律主体及完整验收步骤统一维护在 [注册、账户与生产上线手册](./account-production-readiness.md)。账户限流启用前必须确认 `RATE_LIMIT_REDIS_URL` 可用；注册限流在 Redis 故障时会拒绝请求，登录限流则降级放行并告警。

部署前后可以执行只读账户审计；命令只输出数量，不输出完整邮箱：

```bash
python manage.py audit_accounts
python manage.py audit_accounts --json
python manage.py audit_accounts --fail-on-issues
```

MySQL 预发布环境使用独立测试库执行账户并发契约；不要把测试命令指向生产数据库：

```bash
python manage.py test core.account.tests.test_mysql_concurrency
```

账户 migration 均为增量迁移，不修改历史 migration。部署顺序为：备份数据库、部署代码、查看并执行 migration、重启 Web/Celery，再验证登录与邮件链路：

```bash
python manage.py migrate --plan
python manage.py migrate
python manage.py showmigrations account
```

上线前必须确认 Celery worker 已加载最新任务，且 `PUBLIC_BASE_URL`、SMTP、Redis 限流均可用。控制台邮件后端只适合本地联调，不能用于生产。安全事件清理默认仅预览：

```bash
python manage.py cleanup_account_security_events
python manage.py cleanup_account_security_events --delete
python manage.py account_security_status --minutes 15 --json --fail-on-alert
```

最后一条命令在超过认证失败或邮件错误阈值时返回非零状态，可接入 cron、systemd、Prometheus exporter 或现有告警平台；项目本身不臆造尚未提供的短信/企业微信接收地址。

公开上线前执行 `python manage.py check --deploy`。域名、HTTPS、HSTS、发信身份和法律文本的待办不在本文重复维护，按 [注册、账户与生产上线手册](./account-production-readiness.md) 执行。

本地邮件联调使用：

```dotenv
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
ACCOUNT_EMAIL_SENDER_NAME=循证智筛
DEFAULT_FROM_EMAIL='循证智筛 <account@localhost>'
PUBLIC_BASE_URL=http://127.0.0.1:8000
```

本地确认验证链接、激活和欢迎积分后，再接入 SMTP 并开启 `REQUIRE_EMAIL_VERIFICATION=true`。清理过期待激活账户必须先预览：

```bash
python manage.py cleanup_pending_accounts
python manage.py cleanup_pending_accounts --delete
```

## 在线状态与维护模式

管理员登录平台后，可从顶部「运维」入口查看：

- 最近 90 秒有页面心跳的在线用户及其当前页面；
- 最近 5 分钟活跃用户和未过期登录会话；
- 数据库中的 pending、queuing、running、stopping 任务；
- Celery active、reserved、scheduled 数量；
- 综合判断的「可以安全停机」状态。

登录会话只代表用户尚未退出，不代表用户正在操作。没有普通在线用户且没有活动业务任务时，即可开始停机；Celery、Gunicorn 和 Vite 正是 `stop.sh` 后续负责关闭的对象。管理员自己的心跳不会阻止停机。

运维页每 15 秒自动刷新一次，自动刷新不调用 Celery 远程检查。在线状态来自 Redis，任务查询只读取状态统计和最早 100 条活动任务的必要字段，不会载入任务的配置、结果或日志大字段。手工点击「刷新」时才会额外检查 Celery。

命令行也可以查看相同信息：

```bash
python manage.py operations_status
python manage.py operations_status --json
```

平台具有三种运行状态：

- `normal`：正常开放；
- `draining`：允许查看、下载和保存人工审阅，但禁止创建项目、上传文件以及启动或恢复任务；
- `maintenance`：普通用户业务 API 返回 503，仅管理员和健康检查可继续访问。

可以通过 Django 管理界面、平台运维页面或命令切换。平台运维页只修改运行状态，不会直接关闭 Gunicorn 或 Celery 进程：

```bash
python manage.py maintenance status
python manage.py maintenance draining --message "平台将在 20:30 升级"
python manage.py maintenance maintenance --message "平台正在升级"
python manage.py maintenance normal
```

## 优雅停机与升级

生产环境建议使用守护模式启动，服务器无 Node 环境继续使用已提交的 `web/dist`：

```bash
./start.sh -d --no-build
```

正常升级执行：

```bash
./stop.sh
git pull
pip install -r requirements.txt
python manage.py migrate
npm --prefix web ci
npm --prefix web run build
./start.sh -d --no-build
```

`stop.sh` 默认执行以下流程：

1. 进入 `draining`，停止接收新工作；
2. 等待在线用户离开和短任务自然完成；
3. 进入 `maintenance`；
4. 协作式暂停 AI 初筛和 AI 质量评价，并等待断点及状态写入完成；
5. 向 Celery 发送 TERM，执行 warm shutdown；
6. 向 Gunicorn 发送 TERM，等待正在处理的 HTTP 请求结束；
7. MySQL 和 Redis 保持运行。

默认等待时间可以调整：

```bash
./stop.sh --drain-timeout=600 --task-timeout=1200 --web-timeout=300
```

超过等待时间时，脚本会取消停机并保留维护状态，不会自动执行 `kill -9`。只有明确接受任务中断或中间文件损坏风险时才能使用：

```bash
./stop.sh --force
```

启动时会拒绝与旧 Gunicorn/Celery 进程并行运行，检查数据库迁移，修复异常退出遗留的孤儿任务；健康检查通过后恢复维护暂停的 AI 任务并重新开放平台。

AI 初筛通过 checkpoint 继续执行。AI 质量评价保留已经完成的文献，只重新处理未完成文献，避免重复评价和重复结算。解析、去重等没有断点能力的任务若因异常退出中断，会标记为失败并提示重新执行。

如需手工核对或恢复：

```bash
python manage.py reconcile_interrupted_tasks
python manage.py reconcile_interrupted_tasks --apply
python manage.py maintenance_tasks pause
python manage.py maintenance_tasks resume
```

健康检查接口：

```text
GET /api/health/live/
GET /api/health/ready/
```

`live` 只表示 Web 进程存活；`ready` 同时检查 MySQL、Redis及维护状态。

## 文件保留策略自动清理

Celery Beat 默认按 `Asia/Shanghai` 时区每天凌晨 4 点开始执行文件保留策略：

- 04:00 清理超过 `TASK_WORKSPACE_RETENTION_DAYS` 的任务工作目录；
- 04:10 清理超过 `SCREENING_IMPORT_FAILED_RETENTION_DAYS` 的失败或已取消索引原文件；
- 04:20 清理超过 `QA_FULLTEXT_FAILED_RETENTION_DAYS` 的失败全文，以及超过
  `QA_EXTRACTED_TEXT_RETENTION_DAYS` 且评价已完成的派生文本。

调度开关和开始小时可通过环境变量调整：

```bash
FILE_RETENTION_CLEANUP_ENABLED=true
FILE_RETENTION_CLEANUP_HOUR=4
```

修改配置后需要重启 Celery Beat 才会加载新调度。清理只处理满足状态和保留期限的文件，
不会删除正常项目的原始索引、可用全文或数据库审计记录。

## 数据库备份与恢复

备份前停止写任务或进入维护窗口：

```bash
mysqldump --single-transaction --routines --triggers -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p "$DB_NAME" > backup.sql
```

恢复到空数据库后执行迁移检查：

```bash
mysql -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p "$DB_NAME" < backup.sql
python manage.py migrate
python manage.py check
```

项目文件、全文、任务日志与临时数据、反馈、外部图片及服务二维码统一放在 `PLATFORM_STORAGE_ROOT`（默认 `BASE_DIR/data`）中，项目子树为 `projects/{项目ID}`，平台附件为 `platform/{业务名}`。数据库备份必须与对应文件快照一起保存。新布局不兼容旧版文件路径，也不自动删除旧目录。删除项目按产品规则清空该项目子树，不保留应用内回收站；平台反馈不会因关联项目删除而丢失。详细目录与边界见 [统一文件存储布局](storage-layout-and-backup.md)。

异常退出可能留下未完成数据库提交的孤立反馈图片。命令默认只预览，确认后再执行删除：

```bash
python manage.py cleanup_feedback_orphans
python manage.py cleanup_feedback_orphans --apply --older-than-hours=24
```

外部图片接口仅接受 `multipart/form-data` 的单个 `image` 字段，支持 JPEG、PNG、WebP；服务端会校验真实格式、像素和大小，移除 EXIF 并重新编码。调用示例：

供外部调用方使用的完整接入文档见 [外部图片上传 API 使用说明](./external-image-upload-api.md)。

```bash
curl -X POST "https://your-domain.example/api/external/images/" \
  -H "Authorization: Bearer $EXTERNAL_IMAGE_UPLOAD_API_KEY" \
  -H "Idempotency-Key: 4d65891d-bb89-4e30-a3cd-7e23c6620825" \
  -F "source=private-tool" \
  -F "image=@/path/to/image.png"
```

接口返回图片 ID、服务器绝对路径 `path`、私有存储相对路径 `relative_path`、格式、尺寸、哈希和上传时间，但不提供公开 URL。绝对路径只应提供给受信任的 API 调用方，不应继续暴露给浏览器或第三方用户。孤立文件清理同样默认仅预览：

```json
{
  "id": "b6a1e06c-0434-4735-9877-3ba72f5543b6",
  "path": "/root/data_extraction/private_media/external_images/2026/10/10/b6a1e06c0434473598773ba72f5543b6.png",
  "relative_path": "2026/10/10/b6a1e06c0434473598773ba72f5543b6.png",
  "mime_type": "image/png",
  "file_size": 18342,
  "width": 1280,
  "height": 720,
  "sha256": "...",
  "source": "private-tool",
  "created_at": "2026-10-10T14:30:00+08:00"
}
```

首次保存返回 HTTP `201`；使用相同 `Idempotency-Key` 重试返回 HTTP `200`，并返回原记录及相同的 `path` 和 `relative_path`。

```bash
python manage.py cleanup_external_image_orphans
python manage.py cleanup_external_image_orphans --apply --older-than-hours=24
```

### PDF 直接导入的复筛题录补全

新上传 PDF 完成处理后，会根据首页可核对的作者行、期刊年卷期以及与原文吻合的 PDF 属性，补全作者、发表年份、期刊的空字段。扫描件、缺失文本或无法明确识别的版式可能仍为空；PDF 创建时间、文件名年份、CNKI 等软件署名不会作为书目信息。PDF 属性可能只有第一作者，不能视为完整作者名单。索引导入的题录和已有非空字段不会被覆盖。

历史 PDF 可以按项目先预览，再写入：

```bash
python manage.py backfill_rescreen_pdf_bibliography --project-id 71
python manage.py backfill_rescreen_pdf_bibliography --project-id 71 --apply
```

命令仅读取已提取的首页文本，无外网请求或模型调用。写入时创建新的文献输入、原始元数据和全文绑定版本，保留旧 AI 结果和人工审核历史；旧结果不再作为当前输入的有效结果，已有人工决定需要重新确认。项目存在活动复筛任务时拒绝写入。重复执行不会重复补全已填写的字段。无需数据库迁移或新增环境变量。

## 支付宝在线支付

部署与配置统一见 [支付宝支付部署说明](alipay-payment-setup.md)。0059/0060 迁移完成后填好 APPID、商户 PID、应用私钥及支付宝公钥，重启 Django、Worker 和 Beat。收款通知需允许公网匿名 POST；仅通知接口豁免 CSRF。禁止把私钥提交到仓库或前端。


## 文献检索部署

检索源码已接入项目工作区；生成文件不随此次合入。配置默认值、0061～0063 迁移、前端产物部署、只读 `check_search_runtime` 命令及回滚边界见 [文献检索部署与验收](./literature-search-operations.md)。不要只更新源码后沿用旧 `web/dist`，也不要在在线 Worker 正常运行时执行强制孤儿任务恢复。

## 步骤导航预览

复筛和质量评价当前允许直接点击任意步骤预览，底部“下一步”同样放开。统一配置位于 `web/src/features/projects/workspaceNavigation.js` 的 `STEP_NAVIGATION_RESTRICTIONS`：`SCREEN_2`、`QUALITY` 当前均为 `false`，分别改成 `true` 并重新构建前端，即可恢复对应流程原有的前置步骤限制。导航放开不改变任务提交条件、权限、配额或后端数据校验，也不会替用户完成步骤；没有输入时页面展示空状态。

## 文件访问权限统一

存储配置、目录盘点、备份及可回退复制流程见 [阶段 5 存储说明](storage-layout-and-backup.md)。默认目录保持不变，新增配置可留空；不要仅改根目录环境变量就启动服务。`storage_inventory` 默认只读文件系统，`--references` 才只读数据库核对引用；`relocate_storage` 默认仅生成校验清单，只有维护停写后显式 `--apply --writers-stopped` 才复制，绝不自动删除源文件。

文件类型、存储目录、权限规则及分阶段改造边界见 [文件访问权限统一盘点](file-access-unification-plan.md)。阶段 1～4 的应用侧改造已完成：受控预览、历史图表链接替换和 Django 媒体目录直出关闭。线上 Nginx 仍需按 [部署与验收](file-access-deployment.md) 替换旧静态映射，并验证匿名和跨项目请求。`python manage.py check_file_access_runtime --json` 只检查应用侧，不证明代理无旁路。无需新增环境变量或数据库迁移。
