export const valuePillars = [
  { icon: 'fas fa-diagram-project', label: '结构化研究流程' },
  { icon: 'fas fa-layer-group', label: '多模型交叉验证' },
  { icon: 'fas fa-user-check', label: '人工复核优先' },
  { icon: 'fas fa-clock-rotate-left', label: '操作过程留痕' },
]

export const featureCards = [
  {
    icon: 'fas fa-magnifying-glass', tone: 'blue', eyebrow: '发现文献',
    title: '检索策略与数据库检索',
    description: 'AI 辅助设计检索式、扩展检索词，查询 PubMed 与 Europe PMC，并将检索结果直接转入初筛。',
  },
  {
    icon: 'fas fa-filter', tone: 'violet', eyebrow: '题名与摘要',
    title: '文献去重与 AI 初筛',
    description: '导入题录、识别重复文献、制定排除标准，使用单模型或多模型批量筛选，人工复核结论与分歧。',
  },
  {
    icon: 'fas fa-file-pdf', tone: 'indigo', eyebrow: '获取原文',
    title: '全文查找与 PDF 绑定',
    description: '批量查找开放获取全文与原文入口，支持可用 PDF 下载、本地上传和项目已有 PDF 匹配。',
  },
  {
    icon: 'fas fa-book-open', tone: 'amber', eyebrow: '阅读全文',
    title: 'AI 全文复筛与人工审核',
    description: '从初筛导入，也可追加 PDF 或题录，结合全文与排除标准开展 AI 复筛，逐篇核对后确认最终判断。',
  },
  {
    icon: 'fas fa-shield-alt', tone: 'emerald', eyebrow: '评价质量',
    title: '质量评价与结果可视化',
    description: '将纳入文献带入质量评价，配置评价方法，由 AI 辅助逐项判断，人工确认后生成汇总图表。',
  },
  {
    icon: 'fas fa-file-export', tone: 'rose', eyebrow: '交付成果',
    title: '结构化结果与全文导出',
    description: '按阶段导出筛选结论、完整题录与评价结果，复筛支持 Excel、XML、RIS 及 PDF 打包，便于归档与后续研究。',
  },
]

export const screeningSteps = [
  { number: '01', title: '导入解析', text: '解析文献文件并建立项目数据。' },
  { number: '02', title: '文献去重', text: '识别重复记录并保留处理依据。' },
  { number: '03', title: '设定标准', text: '维护明确的纳入与排除条件。' },
  { number: '04', title: '提取字段', text: '按研究需要定义附加信息字段。' },
  { number: '05', title: 'AI 初筛', text: '选择一个或多个模型批量判断。' },
  { number: '06', title: '人工审阅', text: '复核结论、理由与模型分歧。' },
  { number: '07', title: '结果导出', text: '按最终决定汇总并导出结果。' },
]

export const qualitySteps = [
  { icon: 'fas fa-arrow-right-to-bracket', title: '导入纳入文献', text: '导入纳入文献，核对来源与已有评价。' },
  { icon: 'fas fa-file-pdf', title: '补充研究全文', text: '上传 PDF，为逐项评价提供原文依据。' },
  { icon: 'fas fa-sliders', title: '配置评价方法', text: '选择方法并确认信号问题和评价设置。' },
  { icon: 'fas fa-microchip', title: 'AI 辅助评价', text: '批量生成逐项判断及其理由。' },
  { icon: 'fas fa-clipboard-check', title: '人工确认', text: '研究者审核并修订评价结果。' },
  { icon: 'fas fa-chart-simple', title: '图表与导出', text: '生成汇总图表并导出 Excel 结果。' },
]

export const trustCards = [
  {
    icon: 'fas fa-fingerprint',
    title: 'AI 结论与人工判断分开保存',
    description: '人工复核不会抹去 AI 原始判断，最终决定、覆写关系和理由都有独立记录。',
  },
  {
    icon: 'fas fa-route',
    title: '任务状态可以持续追踪',
    description: '检索、导入、筛选与评价接入统一任务管理，通过进度、状态和日志定位问题。',
  },
  {
    icon: 'fas fa-box-archive',
    title: '项目数据相互隔离',
    description: '文献、任务、结果和操作记录均归属于具体项目，普通用户只能访问自己的项目。',
  },
  {
    icon: 'fas fa-magnifying-glass-chart',
    title: '关键操作保留记录',
    description: '文件、标准、模型、Prompt 和任务操作形成时间线，便于还原研究过程与定位异常。',
  },
]

export const workflowStages = [
  {
    id: 'search', title: '文献检索', icon: 'fas fa-magnifying-glass', tag: '从研究问题出发',
    headline: '把研究问题变成可执行的检索策略',
    description: '从概念组、检索词到数据库检索，在获取完整题录前先预览结果，确认范围后继续筛选。',
    outcome: '检索式、来源题录与检索记录一并保留',
    steps: [
      { title: '设计检索式', text: '整理概念组，辅助扩词并查询 MeSH 主题词。' },
      { title: '执行与预览', text: '在 PubMed、Europe PMC 查询，预览并获取题录。' },
      { title: '迁移检索策略', text: '生成其他数据库的检索式草案，供核对后使用。' },
      { title: '转入文献初筛', text: '将已获取的题录导入初筛，保留数据库来源。' },
    ],
  },
  {
    id: 'screening', title: '文献初筛', icon: 'fas fa-filter', tag: '聚焦题名与摘要',
    headline: '七个连续步骤，连接规则、模型和人工判断',
    description: '导入题录并去重，明确筛选标准，再通过 AI 与人工审核缩小待阅读全文的范围。',
    outcome: '纳入、排除、待定与分歧都有明确去向',
    steps: screeningSteps,
  },
  {
    id: 'rescreening', title: '全文复筛', icon: 'fas fa-book-open', tag: '回到全文核对',
    headline: '获取全文、结合标准，再做一次深入判断',
    description: '支持多种方式追加文献，批量查找全文与原文入口；结合 PDF 开展 AI 复筛，并由人工确认。',
    outcome: '完整题录、全文绑定和最终审核结果可导出',
    steps: [
      { title: '导入文献', text: '从初筛导入，或上传 PDF、题录追加文献。' },
      { title: '查找与绑定全文', text: '批量查找原文、上传 PDF 或选择已有全文。' },
      { title: '制定复筛标准', text: '核对初筛规则，补充全文阶段的排除标准。' },
      { title: 'AI 全文复筛', text: '选择模型，结合全文生成筛选建议与理由。' },
      { title: '人工审核', text: '阅读原文，复核依据并确认纳入或排除。' },
      { title: '导出研究结果', text: '导出结构化结果、纳入全文与全文缺失清单。' },
    ],
  },
  {
    id: 'quality', title: '质量评价', icon: 'fas fa-shield-alt', tag: '评价研究质量',
    headline: '从逐项判断到可复核的质量评价结果',
    description: '围绕研究全文配置评价方法，保留 AI 评价与人工修订，让每一项判断都能回看。',
    outcome: '人工确认的评价结果、汇总图表与 Excel 文件',
    steps: qualitySteps,
  },
]

export const modelProviders = [
  { id: 'deepseek', name: 'DeepSeek' },
  { id: 'qwen', name: '通义千问' },
  { id: 'doubao', name: '豆包' },
  { id: 'glm', name: '智谱 GLM' },
  { id: 'kimi', name: 'Kimi' },
]
