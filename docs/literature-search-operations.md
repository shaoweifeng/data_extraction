# 文献检索部署与验收

适用于当前 `plan` 的检索合入结果。入口：项目工作区 → 文献检索。支持 PubMed、Europe PMC 在线题录获取；“更多数据库检索式迁移”生成目标库检索式，不代表已经接入其他数据库在线搜索。此次不包含数据提取和 Meta 分析。

## 部署配置

数据库检索、MeSH 查询和手工编译不调用模型；AI 生成、扩词、注释、翻译及提示词试运行使用现有模型费率和积分账本，不增加新售价。

AI 辅助要求原有三个配置均开启；`.env.example` 中仍保留原有分阶段发布默认值，部署时须明确核对：

```ini
MODEL_WEIGHTED_BILLING_ENABLED=true
CREDIT_BATCH_LEDGER_ENABLED=true
BILLING_RESERVATION_ENABLED=true
```

继续使用已有模型 API 配置、`MODEL_WEIGHTED_BILLING_PRICING_VERSION` 及对应已发布费率。不要为此次部署重置已有积分账户或重新运行会清空账本的初始化流程。`CELERY_BROKER_URL` 供任务、共享 AI 槽位和上游限速共同使用，Web、Worker、Beat 必须指向同一套服务。

| 参数 | 默认值 | 含义 |
|---|---:|---|
| `LITERATURE_SEARCH_MAX_RECORDS` | 100000 | 单轮获取上限，独立于初筛容量 |
| `LITERATURE_SEARCH_GLOBAL_RUNNING` | 4 | 全局同时获取的检索轮数 |
| `LITERATURE_SEARCH_GLOBAL_PENDING` | 50 | 全局活动轮数上限，包含排队和运行 |
| `LITERATURE_SEARCH_USER_PENDING` | 2 | 单用户活动轮数上限，包含排队和运行 |
| `LITERATURE_SEARCH_RUN_SECONDS` | 3600 | 每轮最长运行秒数 |
| `LITERATURE_SEARCH_RETENTION_DAYS` | 30 | 已结束的检索预览及 AI 原文/结果缓存保留天数 |
| `LITERATURE_SEARCH_AI_MODEL_ID` | deepseek-v4-flash | API 未指定模型时的默认模型；页面可选择其他已配置模型 |

这些参数可以省略，不是新增的强制环境变量。检索题录、策略、提示词与 AI 调用内容统一计入项目所有者的套餐存储配额；同一账户多个项目共用额度，其他账户的存量不阻断该账户检索。旧的 `LITERATURE_SEARCH_RUN_STORAGE_MB`、`LITERATURE_SEARCH_GLOBAL_STORAGE_MB` 环境变量及历史任务快照中的对应限制均不再生效，可在后续维护时删除。全平台逻辑字节计数仍保留用于核对，不再作为业务准入条件。索引、事务日志、备份和 MySQL 的物理磁盘占用不包含在逻辑存储计数中。

固定保护包括：排队 900 秒、心跳 120 秒；单响应 8 MiB、每轮最多 2000 次请求，累计流量只计量、不设上限；按来源主机跨 Worker 每 400ms 最多一次请求。检索 AI 不设独立分钟频率或在途任务数限制，也不占用同步辅助接口的限流额度。每个任务在公共执行器申请 1 个 AI 槽位，与其他 AI 功能共享用户有效额度和平台总额度；无槽位时后台排队，前端按调用编号轮询。模型子进程最长 180 秒，槽位租约随任务超时为 240 秒，输入最多 48000 UTF-8 字节；预占和生成共用输出上限：注释/翻译为 1024 + 384 × 词条数，单概念 8192，多组 32768 tokens（是上限，不是固定生成量），回答正文预算为 512 KiB、子进程返回封装预算为 2 MiB。每组自由词默认上限为 30 个，已有项目自定义配置及已提交任务的冻结配置保留。数量超限按返回顺序保留并提示；模型明确返回长度耗尽时报告具体原因，不发布不完整建议，不自动重试。

Redis 不可用时不会绕过限速和并发保护。题录检索与 AI 辅助均通过平台公共入口创建任务，再由 `execute_async_step → StepExecutor → 注册 Handler` 执行；Web 请求只提交任务，AI 结果由 `GET /api/research/ai-calls/{call_id}/` 查询。MeSH 查询、命中数预估、检索式编译等有界辅助请求保持同步，不占用付费模型任务。现有 Gunicorn 超时配置无需修改。

## 迁移与发布

先备份 MySQL 以及媒体/私有文件和工作区目录，使用现有维护/排空流程停机，保证旧 Worker 不再处理新结构的数据。

```bash
./stop.sh
# 更新已审核的源码，并按当前部署环境安装依赖
pip install -r requirements.txt
python manage.py migrate --plan
python manage.py migrate
python manage.py check
python manage.py migrate --check
python manage.py check_search_runtime --json
```

检索迁移链为 `0060_paymentorder → 0061_literature_search → 0062_search_bibliography → 0063_search_runtime → 0064_search_task_execution`。0063 会扫描旧题录/配置回填逻辑字节数，时间随存量增长。0064 为 AI 调用新增私有异步输入快照、补充操作日志中文名称；不会改写原书目、原始响应、支付记录或历史 AI 结果。

前端生成文件不随此次源码合入。服务器具备 Node 时，从同一提交构建：

```bash
npm --prefix web ci
npm --prefix web run build
./start.sh -d --no-build
```

服务器没有 Node 时，在构建环境从相同提交生成 `web/dist`，完整部署该目录后再 `./start.sh -d --no-build`。只拉源码并启动 `--no-build` 会继续显示旧界面；不要混用不同提交的 HTML 和带哈希静态文件。项目默认构建已包含其他业务页面，无须单独替换检索脚本。

Web、Worker、Beat 全部重启后检查：

```bash
python manage.py check_search_runtime --workers --json
python manage.py operations_status --json
python manage.py reconcile_credit_ledger --fail-on-difference
```

`check_search_runtime` 只读检查迁移/存储计数器、计费开关、默认模型配置、费率、Redis 和每分钟维护计划，失败退出非零。不发起模型请求、查单或任务，不修改数据，不输出密钥。`--workers` 增加在线 Worker 注册检查；所有响应 Worker 必须包含检索、维护和步骤任务。该命令只核对 Beat 配置，不能证明 Beat 进程正在运行，仍需在进程管理中确认只有一个调度器。

Worker 沿用 `start.sh` 的 threads/16 配置；默认检索同时运行 4 轮，为其他任务保留线程。两个检索任务类型共用 `core.executors.celery_tasks.execute_async_step`，配有统一任务状态、任务工作区、文件日志、进度、停止和超时处理；容量不足通过公共排队机制再次派发。`core.research.tasks.search_task` 仅兼容升级前已排队的旧消息，将其转交公共派发入口。`maintain_searches` 每 60 秒恢复过期任务、结算中断调用和清理到期结果。多机部署共享 MySQL 与 Redis，仅一个 Beat；不要让旧 Worker 留在相同默认队列。

检索页沿用平台“任务与日志”面板，可查看检索/AI 辅助的状态、执行日志及操作记录。启动、停止、策略和提示词保存均进入统一操作日志。窄屏默认收起面板，展开时覆盖展示，不挤压检索编辑区。AI 辅助登记在公共 AI 类型表中，复用平台共享槽位与排队；排队期限 900 秒，开始执行后按 Task.started_at 计算恢复期限。模型费率、操作输入和提示词配置在提交时冻结；原始输入只保存在私有调用记录，不进入普通任务接口的配置字段。维护期间停止的付费单次操作不会自动重建调用，应核对原调用结果后决定是否重新提交。

AI 提交返回 202 和 `call_id/task_id`，同一幂等编号在执行/结算中返回同一任务，完成后返回原结果。查询结果在执行/结算中返回 202，完成返回 200，失败返回已保存的错误；断线恢复优先查询已知 `call_id`，未收到提交响应时重放原请求编号。原请求的草稿和模型不会因恢复被替换。不要通过换编号解决网络超时。

启动脚本已包含孤儿任务恢复。手工执行 `reconcile_interrupted_tasks --apply` 必须确认所有 Worker 已停止，否则会将正常执行的任务当作中断处理。检索停止后重试会新建轮次；付费 AI 的不确定结果应复用原 Idempotency-Key 恢复，不换新编号重复生成。

## 数据范围与恢复边界

- 去重采用现有代表记录规则，不把不同来源有冲突的值自动混写。所有成员的标准书目与原始响应保留在检索/初筛来源表，可按批次、来源记录键及去重组追溯；下游文献与独立导出沿用代表记录的快照。
- 检索转初筛使用完整结构化快照，后续复筛保留原始响应、字段状态、响应哈希和策略版本。质量评价自身展示字段较窄，但完整书目及原始来源保存在不可覆盖的来源快照中；QA Excel 的“复筛来源元数据”附录可还原。
- 部分结果必须显式确认后才能转入初筛；预览不能下载或转入。达到数量/时间/单响应大小/存储预算时保留部分记录并显示原因，不能把已获取数当成全部命中数。
- 转入初筛幂等复用已有批次。解析失败应从初筛重试该批次，检索结果不删除；复筛到 QA 为增量导入，已有评价方法、模型结果和人工确认不被覆盖。
- 正式检索随项目保留，停止后可下载已保存题录，不能直接转入初筛。结束满保留期的预览清理题录/大快照，留下查询历史；过期导出返回 410。AI 提示词/响应/缓存结果同期限清理，账本及用量审计保留；策略/提示词版本继续计入存储，不因本轮结果过期自动删除。
- 回滚优先进入维护模式、停止新请求和 Worker，保留数据库及私有文件进行前向修复。已产生关联数据或计费记录后，不执行 `migrate core 0060` 等倒退迁移来删除新表。若必须恢复升级前快照，数据库与文件须一起恢复，并核对升级后支付/积分/导入变更；不得丢弃已经发生的真实交易记录。

## 自动验证与人工验收

常规回归使用临时 SQLite；其中 Redis 槽位测试自行创建临时实例，不清空业务 Redis：

```bash
python manage.py test core --settings=platform_backend.test_settings --noinput
npm --prefix web test
npm --prefix web run build -- --outDir /tmp/metaflow-search-build
```

MySQL 行锁验收使用显式隔离配置，不继承 `DB_*`。先准备专用测试实例与可建库的测试账户，设置 `METAFLOW_TEST_MYSQL_HOST`（主机或 socket）、`METAFLOW_TEST_MYSQL_USER`、`METAFLOW_TEST_MYSQL_PASSWORD`；可选端口 `METAFLOW_TEST_MYSQL_PORT`、库名 `METAFLOW_TEST_MYSQL_NAME`（默认 `test_metaflow_search`，强制 `test_` 前缀）。测试运行器会创建和删除该库，不可指向业务库。

```bash
python manage.py test core.tests.test_search_mysql core.tests.test_search_delivery \
  core.tests.test_search_metadata core.tests.test_search_runtime \
  core.tests.test_rescreening_mysql core.tests.test_credit_ledger_v2 \
  core.tests.test_billing_addons_mysql core.account.tests.test_mysql_concurrency \
  --settings=platform_backend.test_mysql_settings --noinput
```

Celery 的 `CELERY_BROKER_URL`/`CELERY_RESULT_BACKEND` 环境值会优先于设置文件；隔离联调必须在进程环境中覆盖，并显式使用专用队列，启动前断言实际 broker、数据库和队列。不要只在测试设置文件中改地址后启动 Worker。

人工验收路径：

1. 普通用户进入检索，确认没有提示词配置入口；researcher 可配置及试运行，仍正常计费。
2. 设计两个概念组并进入题录预览；确认策略版本关联。修改检索式后重新预览，完整获取后区分命中与已保存数量。
3. 运行期间刷新、切换项目再返回；停止并重试，旧轮次保留，活动任务不重复启动。网络中断后的 AI 操作使用“恢复上次结果”。
4. 同一篇文献分别从两库获取后转入初筛，重复点击不新增批次；执行去重、筛选与人工决定，检查书目、原始来源和导出。
5. 将初筛纳入项转入复筛，绑定 PDF、执行全文复筛并人工确认；分别检查 Excel/XML/RIS 的字段及完整来源。
6. 增量转入质量评价，确认已有 QA 保留；完成评价及人工确认，核对 QA Excel 来源附录。跨项目/跨用户下载应被拒绝。
7. 在预发布环境模拟余额不足、Redis/Worker 不可用、部分结果、配额不足及重复请求；已有成果保留且错误明确。真实付费模型与真实支付须单独由操作者确认，不属于自动回归。

PubMed ESearch、EFetch 统一使用表单 POST，检索式及日期限定不再设置平台原有的 5000 字符上限，参数不截断。仍保留词条格式、组数和每组词条数校验。

检索 AI 辅助在模型 API 请求中显式传入 `response_format={"type":"json_object"}`，配合完整的逐组字段示例约束生成。JSON 模式约束 JSON 语法，平台仍严格校验每组独立定义及其他业务字段；缺失定义会明确失败，不自动编写范围，不修补结束括号，不自动重复调用模型。单概念扩词可保留用户已经确认并提交的定义。其他 AI 功能不随此次变更启用 JSON 模式。
