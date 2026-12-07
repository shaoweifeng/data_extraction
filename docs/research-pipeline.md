# 本地检索、提取与 Meta 分析

## 启动

前端已构建到 `web/dist`，本地不必启动 Vite。运行：

```bash
bash start_research_local.sh
```

打开 http://127.0.0.1:8001。脚本创建独立 SQLite 数据库 `work/research-local.sqlite3`，
初次创建普通研究者账号 `local-research` 和空项目。随机密码保存到仅当前用户可读的
`work/local-login.txt`。不会修改原 MySQL 连接或原有账户。该配置仅供本机开发，不能公开部署。

研究任务在最多两个本地后台线程中执行。进程退出会中断运行；中断任务可以通过新任务重试入口重建。
其他既有任务采用 Celery eager 执行。生产配置仍使用 Celery/Redis，新增任务已注册到 Worker。

本机需有 R、`metafor` 和 `jsonlite`。自定义 R 路径可设置 `META_RSCRIPT`。
平台记录实际 R、metafor、jsonlite 版本及分析脚本 SHA-256；不会自动升级或安装统计包。
数值运行经本机 R 4.4.1、metafor 4.8.0 验证；换版本必须重跑数值回归，尚未提供跨操作系统的依赖锁定安装包。

## 使用流程

1. 项目 → 文献检索：选择 PubMed 或 Europe PMC，填写各自原生检索式。每批 1–1000 条。
2. 后台保存题录、摘要、来源原始记录、响应哈希、检索时间和命中/获取数。`partial` 明确代表部分结果。
   PubMed/Europe PMC 结果不是独立研究数。检索式和限定条件需要研究者审核；不自动宣称检索完整。
3. 下载 RIS，或直接转入现有文献初筛导入流程，接续去重、初筛和全文复筛。部分结果需明确确认后转入。
4. 数据提取：复用项目已就绪全文或上传 PDF。按实际 PDF 页码读取原文，识别显式 RR/OR/HR + 95% CI 候选。
   这是规则提取，不是通用 AI 表格理解；扫描件需另行 OCR。读取页面无结果时仍可人工提取。
5. 填写研究、独立队列、结局、时间点、对照定义、调整方式及数值。支持两组事件数/样本量、两组均值/SD/样本量、
   或效应量及正态近似 95% CI。每条必须有原文证据和定位。绑定 PDF 时校验哈希及引文是否在该页；
   未绑定 PDF 的外部来源明确标为人工声明。文字匹配不验证统计或医学含义。
   也可下载 CSV 模板，每次导入最多 200 条；全部作为待审核记录，任一行出错会整批回滚。
6. 确认后进入 Meta 阶段，选择 2–200 条已审核记录，明确模型、推断和零单元格策略。
   服务端拒绝混合效应量、结局、时间点、比较和调整方式，阻止重复研究/队列。
7. R/metafor 执行 RR/OR/HR/MD/SMD 两两逆方差合并，支持 FE、DL、REML；随机效应支持 z 或 Knapp–Hartung。
   原始二分类含零时必须明确拒绝或对含零研究四格加 0.5；双零及双全事件研究不进入该入口。
   尚未实现 MH/Peto、网络/诊断 Meta、亚组、Meta 回归和发表偏倚检验。
8. 输出森林图、合并效应与 CI、Q/I²/τ²、适用时预测区间及逐一剔除结果。下载 ZIP 包含输入快照、结果、
   图、原版 R 程序与版本清单。修改提取记录会保留版本历史，旧分析标记过期。

## HTTP 契约

接口前缀 `/api/research/`。全部要求登录，项目沿用所有者/管理员隔离规则。

| 方法与路径 | 用途 |
|---|---|
| GET/POST `searches/?project_id=…` | 历史/创建后台检索 |
| GET `searches/{id}/` | 状态及分页题录 |
| GET/POST `searches/{id}/export/` | RIS 下载/交给初筛导入 |
| GET `sources/?project_id=…` | 分页列出就绪全文 |
| POST `candidates/` | `project_id, asset_id, page` 单页候选 |
| GET/POST `effects/csv/` | 空白模板下载/事务性 CSV 导入（所有记录待审核） |
| GET/POST `effects/?project_id=…` | 分页/新增提取 |
| GET/PUT `effects/{id}/` | 历史/修改；需 `expected_version` |
| GET/POST `analyses/?project_id=…` | 历史/新分析 |
| GET `analyses/{id}/` | 状态、结果、输入快照、过期标识 |
| GET `analyses/{id}/download/` | 下载复现包 |
| POST `searches/{id}/retry/` / `analyses/{id}/retry/` | 失败/超时后新建运行；分析输入变更时必须重新确认方案 |

GET 列表均支持 `page`、`page_size`（最大 200）。POST 项目入口在 JSON 中传 `project_id`。
确认提取必须 `status=confirmed, review_confirmed=true`；分析必须 `plan_confirmed=true`。

## 验证

```bash
MPLCONFIGDIR=/tmp/data-extraction-mpl venv/bin/python manage.py test core.tests.test_research_pipeline --settings=platform_backend.test_settings
cd web && npm ci && npm test && npm run build
```

测试包含项目隔离、版本冲突、未审核/重复队列拒绝、缺失/非法数值、原文候选与引文核对、检索部分结果及失败、
真实 R 固定效应和 RR 数值与独立算式比较、零单元格策略以及 ZIP 复现包。完整研究有效性仍需真实项目验收。

## PubMed 检索式设计

文献检索页新增概念组编辑器，不强制 PICOS。组内 MeSH 与自由词 OR，组间可选择 AND/OR；不支持任意嵌套逻辑，复杂式仍可在原生检索框编辑。自由词默认 tiab，也支持 ti/tw。MeSH 可以手动添加，不要求每组都有；NLM 官方 lookup 查询返回正式 Descriptor 标签与链接，AI 的 MeSH 候选不会自动加入。当前使用在线接口和一天缓存，并非完整离线词库；查询只做标签匹配，不声称语义匹配或同义词全覆盖。恢复版本后 MeSH 重新标为待核验。

AI 概念建议复用已有 AI_PROVIDER / AI_API_KEY / 模型配置，未配置时返回明确错误并保留手动功能。建议逐组采纳，不覆盖已有词。研究类型最后追加，默认不限；基础模板 basic-2026-11-25 依据 PubMed 字段规则组合，未经召回率验证，不等同于 Cochrane 等验证过滤器。

`/api/research/strategies/` GET 获取项目最近 30 个快照、POST 新建不可变快照；`strategies/{suggest,mesh,compile,preview}/` POST 分别提供建议、官方词查找、确定性校验编译、试检索。试检索返回主题与最终式的计数、前 5 个 PMID、查询解释、警告和时间；查看题录使用 PubMed 链接或现有正式检索。编辑后清除旧试检索结果。保存与应用均经后端校验，自动去重，限制概念组/词条/长度并拒绝词条内嵌字段及布尔注入。应用时先保存快照再填入 PubMed 检索框，不自动启动正式检索。

验证：`manage.py test core.tests.test_search_strategy --settings=platform_backend.research_local_settings`；前端 `npm test` 和 `npm run build`。

MeSH 载入更新：采纳 AI 概念组时调用 `strategies/verify-mesh/`，对候选进行大小写不敏感的官方 Descriptor 名称准确匹配，匹配项作为 Mesh 词条载入，未匹配及服务故障逐项提示。词表匹配只确认词条存在，不确认与研究主题的语义相关性。已有组可点击“核验并载入 MeSH”补载；不会覆盖自由词和手动词。候选核验每次最多 20 个、最多 3 并发；不将模糊查询中的相关主题词自动当成准确匹配。

## 检索工作台改版（2026-12-02）

本节替代前述“每批最多 1000 条”和“只支持统一 AND/OR”的限制。

- 概念卡片使用 G1、G2 等引用。统一连接或自定义 `G1 AND (G2 OR G3)`，支持二元 AND/OR/NOT 与嵌套括号。同层从左到右，与 PubMed 一致；编译器增加显式括号。每个启用组必须被引用。禁用、缺失和非法引用均拒绝；删组时更新后续编号，被删引用标为 REMOVED，必须手动修复，避免静默改变策略。表达式与词条一起保存。
- 默认 `limit=0` 表示获取全部；正整数是用户明确选择的抽样上限（API 上限 1000000）。旧运行保留原上限。PubMed 单次最多获取 9999 个 PMID，大结果集按不重叠 UID 范围递归分片，每次验证左右计数之和；叶子取号验证完整性，每 100 条取全文题录。当前分片 UID 域 1–999999999；分片不覆盖或上游数量变化会拒绝宣称完整。含 PubmedBookArticle 的记录也会解析。Europe PMC 使用 cursorMark 直到全部页完成。
- 每批保存题录和进度。仅保存数量等于命中总量时为 completed；抽样、上游缺失、下载中断已有记录时为 partial，并显示原因。运行最长约一天；Celery 软/硬期限同步加长。可以停止任务；失败/部分/停止运行可创建新任务重试，旧记录保留。重试从头执行，不宣称断点续传。`POST searches/<id>/cancel/` 停止排队或运行任务，在当前请求结束后不再保存该批。
- 三步导航：设计检索式、获取文献、检索结果。设计器保存后直接启动全量获取；已有原生式可在第二步执行。结果显示任务进度、题录、RIS 和初筛入口。转入初筛后打开索引导入步骤，重复转入复用已有批次，避免重复导入。
- 界面沿用初筛的紫色步骤导航、白色卡片、边框和标题层级；词条标签紧凑排布，点击编辑，支持批量粘贴；概念组折叠，逻辑和研究类型分区，检索式侧栏同步预览，窄屏转单列。

验证覆盖：自定义逻辑校验与注入拒绝、12000 条分片覆盖/去重、计数变化、图书题录、默认全量、取消、Europe PMC 跨页超过 200 条和中断保留。真实 HTTP 测试 PubMed `osimertinib AND 2025[dp]` 保存 769/769 条；验证用脚本在忽略目录 work 中。

另通过真实 PubMed 查询 `asthma AND randomized controlled trial[pt]` 验证大结果取号：命中 11205 条，分片得到 11205 个唯一 PMID；此验证只获取标识符，未下载该查询的全部题录。

## 单组 AI 扩展与编辑区（2026-12-02）

新增空白概念组，填写概念名称后使用“AI 补全本组词条”；已有组也支持补全。`POST strategies/suggest-group/` 接受 project_id、concept（必填）和 topic（可空，作为语境），复用同一模型封装和 JSON 校验，但要求恰好一个概念组，名称以用户输入为准。自由词仍是 AI 建议（最多 15 个），MeSH 最多 5 个候选，经官方准确名称核验后才载入。前端去重追加，不覆盖手动词；超过容量则保留原组并提示。待核验候选现在保存在方案快照中，恢复版本后可重新核验。

词条再次点击可收起；组标题切换展开/收起，编辑区上下方均有明确收起按钮。操作仅收起界面，不删除当前编辑，保存方案版本后持久化。

本地统计 NLM 2026 Descriptor XML：31,110 个 DescriptorRecord，内含 267,023 个 Term 记录（含首选及非首选表达，并非同样数量的独立主标题）。来源 https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/desc2026.gz ，统计脚本 work/count_mesh.py。未将下载文件接入平台词库；平台仍使用 NLM 在线 lookup 和缓存，不声称已导入完整离线词库，也未自动基于官方 Entry Terms 扩展自由词。

## 词条编辑与项目提示词调试（2026-12-03）

词条编辑分为“手动词条 / AI 词条建议 / 官方 MeSH 查找”。新建词条使用独立输入缓冲，确认后才写入；修改也需确认，可取消。空词、重复词、内嵌字段或括号表达式和容量超限在前端提示；批量添加原子验证，不插入半批数据。标签提供快捷移除。单组 AI 结果是待采纳列表：自由词默认勾选，MeSH 必须主动选择，未准确匹配的候选只能手动转为自由词。关闭编辑区保留编辑器状态，避免丢失未确认输入。只保存已确认进入词组的词条。

检索式侧栏仅保留“一键检索”和“保存版本”。前者保存策略后调用现有后台全量检索；后者不启动检索。空概念组会阻止执行并提示补全。

MeSH lookup 改为 exact 优先，再合并 contains 候选，解决 Health 被模糊查询前 15 条挤出而误判未匹配的问题。精确结果存在时，相关查询失败不丢弃准确结果；缓存键更新。名称核验与主题相关性分开，后者仍需用户审核；官方 Entry Terms 和定义/树状层级用于进一步匹配的方案尚未自动实现。

提示词入口在检索设计页右上角“提示词配置与调试”。主题拆解和单概念扩展分别配置，支持自由词上限 1–40、MeSH 候选上限 0–10；系统追加固定 JSON 合同和输入数据。默认提示词强调同义表达，不把疾病、量表、仅相关概念混作同义词，不要求凑满上限。`ResearchPromptVersion` 为项目内不可变版本，最后保存的版本生效，历史配置可载入草稿后重新保存。普通生成每次读取本项目的当前版本；不影响其他项目。

API：`GET/POST research/prompts/` 获取默认及最近 20 个版本/创建生效版本；`POST prompts/render/` 预览完整请求；`POST prompts/test/` 使用未保存配置调用模型，返回模型、耗时、实际提示词、原始输出和解析结果。无效 JSON 在调试接口保留原始输出和 parse_error，普通生成仍拒绝。调试不保存配置、不改词组、不执行数据库检索。所有接口均验证登录与项目访问权限。AI 密钥仍使用既有后端封装，不经过配置面板。
