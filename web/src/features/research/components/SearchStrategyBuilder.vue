<template>
  <section class="strategy step-wrap">
    <header class="design-header step-head">
      <div class="design-heading">
        <div class="step-head-icon search-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="10.5" cy="10.5" r="6.5" /><path d="m15.5 15.5 4.5 4.5" /></svg></div>
        <div><h1 class="step-title">设计检索式</h1><p class="step-subtitle">从研究主题整理概念组，组合生成 PubMed 检索式</p></div>
      </div>
      <div class="design-tools">
        <SearchModelSelect v-if="assistance" :ai="assistance" :disabled="disabled" />
        <button v-if="canConfigurePrompt" class="quiet" :disabled="disabled" @click="promptOpen = true">自定义提示词</button>
      </div>
    </header>
    <p v-if="error" role="alert" class="feedback error">{{ error }}</p><p v-if="notice" role="status" class="feedback">{{ notice }}</p>
    <div v-if="suggestionWarnings.length" class="feedback suggestion-warnings" role="status"><p v-for="warning in suggestionWarnings" :key="warning">{{ warning }}</p></div>
    <PromptSettings v-if="canConfigurePrompt" :key="projectId" :project-id="projectId" :open="promptOpen" @close="promptOpen=false" @saved="number => { notice = `提示词版本 #${number} 已生效` }" />
    <fieldset :disabled="busy || loading || disabled || assistance?.busy.value">
      <section class="topic-card">
        <div class="section-title"><h2>研究主题</h2><button class="quiet" @click="resetDraft">重置草稿</button></div>
        <div class="topic-bar">
          <input v-model="draft.topic" aria-label="研究主题" maxlength="2000" placeholder="例如：运动干预对老年人认知功能的影响" @change="commitTopic" />
          <button class="primary" :disabled="!canUseAi" @click="openDecomposition">✦ AI 生成建议</button>
        </div>
      </section>
      <dialog ref="groupWizard" class="strategy-dialog group-wizard" :class="{ 'reviewing-concepts': wizardStep === 'review' }" aria-labelledby="wizard-title" @cancel="cancelWizard">
        <form @submit.prevent="advanceWizard">
          <div class="wizard-header">
            <div><p class="wizard-step">{{ wizardStepLabel }}</p><h3 id="wizard-title">{{ wizardTitle }}<span v-if="wizardStep === 'review'" class="wizard-concept-count">{{ reviewRows.length }} 个概念</span></h3></div>
            <button type="button" aria-label="关闭" :disabled="wizardBusy" @click="groupWizard.close()">×</button>
          </div>
          <div class="wizard-scroll-region" role="region" aria-label="概念配置内容" tabindex="0">
            <p v-if="wizardError" class="error" role="alert">{{ wizardError }}</p>
            <div v-if="suggestionWarnings.length" class="feedback suggestion-warnings" role="status"><p v-for="warning in suggestionWarnings" :key="warning">{{ warning }}</p></div>
            <fieldset :disabled="wizardBusy">
              <div class="wizard-body">
                <div v-if="wizardStep === 'mode'" class="mode-choices">
                  <label v-for="choice in decompositionChoices" :key="choice.value" :class="{chosen: pendingMode === choice.value}">
                    <input v-model="pendingMode" type="radio" name="decomposition-mode" :value="choice.value" />
                    <strong>{{ choice.title }}</strong>
                    <span class="hint">{{ choice.description }}</span>
                  </label>
                </div>
                <template v-else-if="wizardStep === 'review'">
                  <p class="hint">请确认概念名称和检索范围。留空的 PICOs 维度会跳过，S 在检索式最后限定。</p>
                  <p v-if="!addingGroup && draft.groups.length" class="hint">确认生成会替换当前草稿的分组和组间逻辑。已保存的版本仍可载入。</p>
                  <div class="review-concepts">
                    <article v-for="(row, index) in reviewRows" :key="row.key" class="review-concept-card">
                      <div class="review-concept-heading">
                        <span class="review-concept-badge">{{ row.role ? row.role + ' · ' + roles[row.role] : 'G' + (index + 1) }}</span>
                        <label :for="`review-name-${row.key}`" class="review-name"><span>概念名称</span><input :id="`review-name-${row.key}`" v-model.trim="row.name" maxlength="200" placeholder="输入概念名称" /></label>
                        <button v-if="!row.role && !addingGroup" type="button" class="remove-concept" :aria-label="`移除概念 ${index + 1}`" @click="reviewRows.splice(index, 1)"><i class="fas fa-times" /></button>
                      </div>
                      <label :for="`review-definition-${row.key}`" class="review-definition"><span>检索范围与含义</span><textarea :id="`review-definition-${row.key}`" v-model.trim="row.definition" v-auto-size rows="3" maxlength="1000" placeholder="描述这个概念包含的内容与检索边界" @input="fitDefinition($event.target)" /></label>
                    </article>
                  </div>
                  <button v-if="!addingGroup && pendingMode === 'concept' && reviewRows.length < 20" type="button" @click="reviewRows.push(reviewRow())">＋ 增加概念</button>
                </template>
              </div>
            </fieldset>
          </div>
          <div class="dialog-actions wizard-footer">
            <button type="button" :disabled="wizardBusy" @click="backWizard">{{ canGoBack ? '上一步' : '取消' }}</button>
            <button v-if="addingGroup && wizardStep === 'review'" type="button" :disabled="wizardBusy" @click="createManualGroup">仅创建空组</button>
            <button class="primary" type="submit" :disabled="wizardBusy">{{ wizardBusy ? '处理中…' : wizardAction }}</button>
          </div>
        </form>
      </dialog>
      <dialog ref="termDialog" class="strategy-dialog term-dialog" aria-labelledby="term-title">
        <form @submit.prevent="addTerms">
          <div class="wizard-header">
            <h3 id="term-title">{{ termEntry.index === null ? '新增自由词' : '编辑自由词' }}</h3>
            <button type="button" aria-label="关闭" @click="termDialog.close()">×</button>
          </div>
          <div class="wizard-body">
            <label for="term-entry">词条内容</label>
            <textarea id="term-entry" v-model="termEntry.text" rows="3" autofocus placeholder="输入词条，可用换行批量添加" />
            <label v-if="termEntry.index !== null">中文注释（可选）<input v-model.trim="termEntry.annotation" maxlength="160" class="full-width" /></label>
            <p class="hint">{{ termFieldHint }}</p>
            <p v-if="termError" role="alert" class="error">{{ termError }}</p>
          </div>
          <div class="dialog-actions wizard-footer">
            <button type="button" @click="termDialog.close()">取消</button>
            <button class="primary" type="submit">{{ termEntry.index === null ? '添加词条' : '保存修改' }}</button>
          </div>
        </form>
      </dialog>
      <div class="editor-layout">
        <section class="concept-column">
          <div class="section-title">
            <div>
              <h2>{{ isPicos ? '按 PICOs 拆解后的关键词组' : '概念组' }} <span v-if="draft.groups.length">· {{ draft.groups.length }} 组</span></h2>
              <p class="hint">组内词条以 OR 连接，组间关系可调整</p>
            </div>
            <div class="concept-list-actions">
              <template v-if="draft.groups.length"><button class="quiet" :disabled="allGroupsOpen" @click="setAllGroupsOpen(true)">全部展开</button><button class="quiet" :disabled="allGroupsClosed" @click="setAllGroupsOpen(false)">全部收起</button></template>
              <button @click="addGroup">＋ {{ isPicos ? '新增关键词组' : '新增概念组' }}</button>
            </div>
          </div>
          <div v-if="!draft.groups.length" class="empty">
            <div class="empty-symbol" aria-hidden="true">＋</div><h3>暂无概念组</h3>
            <p class="hint">根据研究主题生成建议，或点击上方按钮手动添加。</p>
          </div>
          <template v-for="(g, index) in draft.groups" :key="g.key">
            <article class="concept" :class="{ muted: !g.enabled }">
              <div class="concept-head">
                <button class="group-fold" :aria-expanded="groupIsOpen(g)" :aria-controls="`group-body-${g.key}`" :aria-label="`${groupIsOpen(g) ? '收起' : '展开'}概念组 ${g.group_id}`" @click="toggleGroupBody(g)"><i class="fas" :class="groupIsOpen(g) ? 'fa-chevron-down' : 'fa-chevron-right'" /></button>
                <b class="group-id">{{ g.group_id }}</b>
                <strong :title="groupTitle(g)">{{ groupTitle(g) }}</strong>
                <span class="group-term-count">MeSH {{ g.terms.filter(term => term.field === 'Mesh').length }} · 自由词 {{ g.terms.filter(term => term.field !== 'Mesh').length }}</span>
                <button class="quiet definition-toggle" :aria-controls="`concept-editor-${g.key}`" :aria-expanded="expanded === g.key" @click="toggleGroup(g)">定义 / 编辑</button>
                <label class="inline"><input v-model="g.enabled" type="checkbox" /> 参与</label>
                <button class="quiet" aria-label="删除组" @click="removeGroup(index)">×</button>
              </div>
              <div v-show="groupIsOpen(g)" :id="`group-body-${g.key}`" class="group-body">
                <div v-if="expanded === g.key" :id="`concept-editor-${g.key}`" class="definition-editor">
                  <label v-if="index > 0">与上一组的关系<select v-model="g.connector" :disabled="!!draft.expression.trim()" :aria-label="`连接 ${g.group_id}`"><option>AND</option><option>OR</option><option>NOT</option></select></label>
                  <label class="grow">概念名称<input v-model.trim="g.name" maxlength="200" /></label>
                  <label>概念含义<textarea v-model.trim="g.definition" rows="2" maxlength="1000" /></label>
                  <button :disabled="!canUseAi || regenerating === g.key || !g.name.trim() || !g.definition?.trim()" @click="regenerateGroup(g)">
                    {{ regenerating === g.key ? '正在重新生成…' : '重新生成检索词' }}
                  </button>
                  <button v-if="g.terms.some(term => !term.annotation_zh)" :disabled="!canUseAi || annotating !== null" @click="annotateGroup(g)">
                    {{ annotating === g.key ? '正在补充注释…' : '补充中文注释' }}
                  </button>
                  <p class="hint">按当前定义重新生成，保留手动添加及来源未标记的词条。</p>
                </div>
                <div class="group-field">
                  <label :for="`group-field-${g.key}`">本组自由词字段</label>
                  <select :id="`group-field-${g.key}`" :value="g.free_field || ''" @change="setGroupField(g, $event.target.value)">
                    <option v-if="!g.free_field" value="" disabled>旧策略使用多个字段，请选择统一字段</option>
                    <option v-for="field in pubmedFields" :key="field.tag" :value="field.tag">{{ field.label }} [{{ field.tag }}]</option>
                  </select>
                </div>
                <div v-for="category in termCategories" :key="category.key" class="term-row">
                  <span class="row-label">{{ category.label }}</span>
                  <div class="chips">
                    <span v-for="{ t, ti } in termsFor(g, category.key)" :key="ti" class="chip" :class="{ mesh: t.field === 'Mesh' }">
                      <button class="chip-main" :title="t.field" @click="openTermEntry(g, category.key, ti)">{{ t.text }}<small v-if="t.annotation_zh" class="term-annotation">{{ t.annotation_zh }}</small></button>
                      <a v-if="t.mesh_uri" class="mesh-status" :href="t.mesh_uri" target="_blank" rel="noopener noreferrer" :aria-label="`已核验：${t.text} 官方记录`">✓ 已核验</a>
                      <span v-else-if="t.field === 'Mesh'" class="mesh-status unverified">待核验</span>
                      <button class="chip-remove" :aria-label="`移除 ${t.text} ${t.field}`" @click="removeTerm(g, ti)">×</button>
                    </span>
                    <button class="chip-add" :aria-label="`新增${category.label}`" @click="openTermEntry(g, category.key)">＋ 新增</button>
                  </div>
                </div>
                <div class="group-tools">
                  <button class="chip-add" :aria-expanded="activePanel?.key === g.key && activePanel.mode === 'ai'" @click="toggleAiPanel(g)">✦ AI 词条建议</button>
                </div>
                <div v-if="activePanel?.key === g.key" class="concept-editor">
                  <div class="section-title">
                    <h3>{{ activePanel.mode === 'mesh' ? '官方 MeSH 查找' : 'AI 词条建议' }}</h3>
                    <button class="quiet" @click="activePanel = null">收起</button>
                  </div>
                  <OfficialMeshLookup v-if="activePanel.mode === 'mesh'" :key="activePanel.lookupId" :project-id="projectId" :terms="g.terms" :initial-query="activePanel.initialQuery" @add="item => addOfficialMesh(g, item)" />
                  <template v-else>
                    <p class="hint">已加入的词条会保留。名称或含义修改后，请重新生成建议。</p>
                    <button :disabled="!canUseAi || activePanel.loading || !g.name.trim()" @click="generateForGroup(g)">{{ activePanel.loading ? '正在生成并核验…' : '生成本组词条建议' }}</button>
                    <p v-if="activePanel.error" class="error" role="alert">{{ activePanel.error }}</p>
                    <template v-if="activePanel.row">
                      <SearchTermSuggestions :row="activePanel.row" />
                      <div class="dialog-actions"><button class="primary" @click="appendGroupSuggestions(g)">添加选中词条</button></div>
                    </template>
                  </template>
                </div>
              </div>
            </article>
          </template>
        </section>
        <aside class="query-panel">
          <div class="section-title"><h2>检索策略</h2><span class="database-badge">PubMed</span></div>
          <div class="query-logic">
            <label for="group-expression">自定义逻辑表达式</label>
            <input id="group-expression" v-model="draft.expression" class="full-width" placeholder="例如：(G1 OR G2) AND G3" maxlength="1000" />
            <p class="hint">支持 AND、OR、NOT 和括号。</p>
            <p v-if="logicError" role="alert" class="error">{{ logicError }}</p>
          </div>
          <PublicationDateFilter v-model="draft.date_range" />
          <div class="section-title study-type-heading"><span>研究类型 <small>可多选</small></span><button class="quiet" @click="addStudyType">＋ 自定义类型</button></div>
          <div class="study-type-options">
            <label v-for="(filter, key) in studyDefinitions" :key="key" class="study-type-option">
              <input type="checkbox" :checked="draft.study_types.includes(key)" @change="toggleStudyType(key, $event.target.checked)" />{{ filter.label || '未命名类型' }}
            </label>
          </div>
          <p class="hint study-type-hint">{{ draft.study_types.length ? '所选类型之间使用 OR，满足任意一种即可。' : '未选择时，不限定研究类型。' }}</p>
          <details v-for="(custom, key) in draft.custom_study_types" :key="key" class="custom-study-editor" open>
            <summary>编辑自定义类型：{{ custom.label || '未命名' }}</summary>
            <label class="custom-study-field"><span>类型名称</span><input v-model="custom.label" maxlength="60" placeholder="例如：回顾性研究" /></label>
            <label class="custom-study-field"><span>检索字段</span><select :value="custom.terms[0]?.field || 'tiab'" @change="changeStudyField(key, $event.target.value)"><option value="tiab">标题 / 摘要 [tiab]</option><option value="Mesh">MeSH 主题词 [Mesh]</option><option value="pt">文献类型 [pt]</option><option value="ti">标题 [ti]</option><option value="tw">文本词 [tw]</option></select></label>
            <label class="custom-study-field"><span>检索词 · 每行一个，组内 OR</span><textarea :value="custom.terms.map(term => term.text).join('\n')" rows="3" placeholder="retrospective&#10;retrospectively" @input="changeStudyTerms(key, $event.target.value)" /></label>
            <button class="quiet" @click="removeStudyType(key)">删除此自定义类型</button>
          </details>
          <div v-if="draft.study_types.length" class="rule">
            <div class="study-relation">
              <label for="study-operator">主体检索式与研究类型的关系</label>
              <select id="study-operator" class="full-width" :value="draft.study_operator || 'AND'" @change="draft.study_operator = $event.target.value">
                <option value="AND">AND · 仅检索所选类型</option>
                <option value="OR">OR · 任一满足</option>
                <option value="NOT">NOT · 排除所选类型</option>
              </select>
            </div>
            <fieldset v-for="type in draft.study_types" :key="type" class="study-candidates">
              <legend>{{ studyDefinitions[type]?.label }}候选词（组内 OR）</legend>
              <label v-for="word in filterCandidates(type)" :key="word">
                <input type="checkbox" :checked="candidateSelected(type, word)" @change="setCandidate(type, word, $event.target.checked)" />
                {{ word }}
              </label>
            </fieldset>
          </div>
          <div class="section-title query-title"><span>实时检索式</span><button class="quiet" :disabled="!localQuery" @click="copyQuery">复制</button></div>
          <pre>{{ localQuery || '确认概念后，检索式将在这里生成。' }}</pre>
          <p class="hint">{{ hasUnverified ? '包含待核验 MeSH，请检查后使用。' : draft.groups.length ? '已包含 ' + participatingCount + ' 个概念组' : '等待确认概念组' }}</p>
          <div class="query-actions">
            <button :disabled="!!logicError || !localQuery" @click="save">保存版本</button>
            <button class="primary" :disabled="!!logicError || !localQuery" @click="apply">一键检索</button>
          </div>
          <div v-if="preflight && preflight.sourceQuery === localQuery" class="preflight-result" aria-live="polite">
            <div class="preflight-summary">
              <div class="preflight-copy"><strong>{{ preflight.count === null ? 'PubMed 未返回命中数量' : `PubMed 命中 ${preflight.count.toLocaleString()} 条` }}</strong><p class="hint">{{ new Date(preflight.checked_at).toLocaleString('zh-CN') }}</p></div>
              <button v-if="preflight.count > 0 && !diagnostics(preflight.errors).length" class="primary" @click="enterPreview">进入题录预览</button>
            </div>
            <div v-if="diagnostics(preflight.errors).length" class="error" role="alert">
              <strong>PubMed 返回的错误</strong><ul><li v-for="text in diagnostics(preflight.errors)" :key="text">{{ text }}</li></ul>
            </div>
            <aside v-for="hint in preflightHints" :key="hint.kind" class="search-hint" role="note">
              <svg class="search-hint-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 11v6m0-10v1" /></svg>
              <div class="search-hint-content">
                <strong>{{ hint.title }}</strong><p>{{ hint.description }}</p>
                <div v-if="hint.terms.length" class="hint-terms">
                  <template v-for="term in hint.terms" :key="`${term.text}:${term.field}`">
                    <span v-if="findHintTerm(term)" class="hint-term">
                      <span class="hint-term-label">{{ term.text }}</span>
                      <span class="hint-term-actions">
                        <button class="hint-term-action" :title="`修改 ${term.text}`" :aria-label="`修改检索词 ${term.text}`" @click="editHintTerm(term)">编辑</button>
                        <button class="hint-term-action hint-term-delete" :title="`删除 ${term.text}`" :aria-label="`删除检索词 ${term.text}`" @click="deleteHintTerm(term)">删除</button>
                      </span>
                    </span>
                    <span v-else class="hint-term"><span class="hint-term-label">{{ term.text }}</span></span>
                  </template>
                </div>
              </div>
            </aside>
          </div>
          <details v-if="currentVersions.length">
            <summary>历史版本 · {{ versionNumber(currentVersions[0]) }}</summary>
            <button v-if="versionNumber(currentVersions.at(-1)) > 1" :disabled="busy" @click="loadOlder(false)">加载更早版本</button>
            <div v-for="v in currentVersions" :key="v.id" class="version"><div class="version-copy"><span class="version-name" :title="v.snapshot.topic || '手动方案'">#{{ versionNumber(v) }} {{ v.snapshot.topic || '手动方案' }}</span><small>{{ versionRecordLabel(v) }}</small></div><div class="version-actions"><button @click="restore(v)">载入</button><button class="version-delete" @click="deleteTopic(v)">删除</button></div></div>
          </details>
          <details v-if="otherVersions.length">
            <summary>其他主题历史 · {{ otherVersions.length }}{{ topicCursor ? '+' : '' }}</summary>
            <button v-if="topicCursor" :disabled="busy" @click="loadOlder(true)">加载更多主题</button>
            <div v-for="v in otherVersions" :key="v.id" class="version"><div class="version-copy"><span class="version-name" :title="v.snapshot.topic || '手动方案'">#{{ historyNumber(v) }} {{ v.snapshot.topic || '手动方案' }}</span><small>{{ versionRecordLabel(v) }}</small></div><div class="version-actions"><button @click="restore(v)">载入</button><button class="version-delete" @click="deleteTopic(v)">删除</button></div></div>
          </details>
          <details>
            <summary>更多检索工具</summary>
            <p class="hint">MeSH 按需查询 NLM 官方词表，完整词库统计暂不可用。</p>
          </details>
        </aside>
      </div>
    </fieldset>
  </section>
</template>
<script setup>
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getResearch, postResearch } from '../api'
import { readSession, writeSession } from '../searchState'
import { dateRangeLabel } from '../dateRange'
import { buildSearchHints } from '../searchHints'
import PublicationDateFilter from './PublicationDateFilter.vue'
import { formatTerm, renumberGroups, buildQuery, dateFields } from '../strategy'
import { mergeTerms, replaceTerm, termKey, validateTerm } from '../terms'
import OfficialMeshLookup from './OfficialMeshLookup.vue'
import SearchTermSuggestions from './SearchTermSuggestions.vue'
import PromptSettings from './PromptSettings.vue'
import SearchModelSelect from './SearchModelSelect.vue'
const props = defineProps({ historyRefreshKey: { type: String, default: '' }, projectId: { type: Number, required: true }, userId: { type: Number, default: 0 }, canConfigurePrompt: Boolean, disabled: Boolean })
const emit = defineEmits(['apply', 'strategy-change', 'topic-change', 'strategy-status'])
const assistance = inject('researchAssistance', null)
const canUseAi = computed(() => assistance?.ready.value && !assistance.pending.value && !assistance.busy.value)
const suggestionWarnings = ref([])
const aiPost = async (path, payload) => {
  if (!assistance) throw Error('AI 设置尚未就绪，请刷新页面。')
  const response = await assistance.call(path, payload)
  if (disposed) return response
  if (Array.isArray(response.warnings)) {
    suggestionWarnings.value = [...new Set([...suggestionWarnings.value, ...response.warnings.filter(item => typeof item === 'string')])]
  }
  return response
}
let disposed = false, noticeTimer
onBeforeUnmount(() => { disposed = true; clearTimeout(noticeTimer) })
let nextKey = 0
let nextGroupNumber = 0
const emptyDraft = () => ({ topic_id: globalThis.crypto.randomUUID(), topic: '', groups: [], operator: 'AND', expression: '', study_types: [], custom_study_types: {}, date_range: {} })
const draft = ref(emptyDraft())
const committedTopic = ref('')
let topicDraft = emptyDraft()
watch(draft, value => { if (value.topic.trim() === committedTopic.value) topicDraft = JSON.parse(JSON.stringify(value)) }, { deep: true, flush: 'sync' })
const preflight = ref(null), regenerating = ref(null), annotating = ref(null)
const groupWizard = ref(null)
const pendingMode = ref('concept'), wizardStep = ref('mode'), addingGroup = ref(false)
const wizardBusy = ref(false), wizardError = ref('')
const reviewRows = ref([])
const adoptedTopic = ref('')
const decompositionChoices = [
  { value: 'concept', title: '按概念组拆解', description: '围绕研究主题识别核心检索元素' },
  { value: 'picos', title: '按 PICOs 拆解', description: '按人群、干预、对照和结局组织关键词组' },
]
const termCategories = [
  { key: 'mesh', label: 'MeSH 词', empty: '暂无 MeSH 候选' },
  { key: 'free', label: '自由词', empty: '暂无自由词建议' },
]
const wizardTitle = computed(() => {
  if (wizardStep.value === 'mode') return '如何理解你的研究主题？'
  if (addingGroup.value) return isPicos.value ? '新增关键词组' : '新增概念组'
  return '确认概念名称与含义'
})
const wizardAction = computed(() => ({
  mode: '下一步：查看拆解建议',
  review: 'AI 生成 MeSH 与自由词',
})[wizardStep.value])
const wizardStepLabel = computed(() => ({
  mode: 'STEP 01 / 拆解方式',
  review: 'STEP 02 / 确认概念与定义',
})[wizardStep.value])
const canGoBack = computed(() => wizardStep.value === 'review' && !addingGroup.value)
const roles = { P: '人群', I: '干预', C: '对照', O: '结局' }
const isPicos = computed(() => draft.value.decomposition_mode === 'picos')
const expanded = ref(null), activePanel = ref(null), promptOpen = ref(false)
const groupExpansion = ref({})
function groupIsOpen(item) { return groupExpansion.value[item.key] ?? (draft.value.groups.length <= 3 || draft.value.groups[0]?.key === item.key) }
const allGroupsOpen = computed(() => draft.value.groups.every(groupIsOpen))
const allGroupsClosed = computed(() => draft.value.groups.every(item => !groupIsOpen(item)))
function setAllGroupsOpen(value) { groupExpansion.value = Object.fromEntries(draft.value.groups.map(item => [item.key, value])) }
function toggleGroupBody(item) { groupExpansion.value[item.key] = !groupIsOpen(item) }
function fitDefinition(element) {
  element.style.height = 'auto'
  element.style.height = `${Math.min(220, Math.max(84, element.scrollHeight))}px`
}
const vAutoSize = { mounted: fitDefinition, updated: fitDefinition }
const participatingCount = computed(() => draft.value.groups.filter(group => group.enabled).length)
const busy = ref(false), loading = ref(true), error = ref(''), notice = ref(''), versions = ref([]), filters = ref({})
const pubmedFields = ref([{ tag: 'tiab', label: 'Title/Abstract' }, { tag: 'ti', label: 'Title' }, { tag: 'tw', label: 'Text Word' }])
const allowedFields = computed(() => ['Mesh', ...pubmedFields.value.map(field => field.tag)])
const studyDefinitions = computed(() => ({ ...filters.value, ...Object.fromEntries(
  Object.entries(draft.value.custom_study_types || {}).map(([key, value]) => [key, {
    label: value.label, candidates: [...new Set(value.terms.filter(term => term.text.trim()).map(term => formatTerm(term.text.trim(), term.field)))],
  }])) }))
function toggleStudyType(key, checked) {
  draft.value.study_types = checked ? [...new Set([...draft.value.study_types, key])] : draft.value.study_types.filter(type => type !== key)
  if (!checked && draft.value.study_candidates) delete draft.value.study_candidates[key]
}
function addStudyType() {
  if (Object.keys(draft.value.custom_study_types || {}).length >= 20) { error.value = '自定义研究类型最多20个。'; return }
  const key = `custom_${globalThis.crypto.randomUUID()}`
  draft.value.custom_study_types = { ...draft.value.custom_study_types, [key]: { label: '', terms: [{text:'',field:'tiab'}] } }
  toggleStudyType(key, true)
}
function changeStudyTerms(key, value) {
  const field = draft.value.custom_study_types[key].terms[0]?.field || 'tiab'
  draft.value.custom_study_types[key].terms = value.split('\n').map(text => ({ text, field }))
  if (draft.value.study_candidates) delete draft.value.study_candidates[key]
}
function changeStudyField(key, field) {
  draft.value.custom_study_types[key].terms.forEach(term => { term.field = field })
  if (draft.value.study_candidates) delete draft.value.study_candidates[key]
}
function removeStudyType(key) {
  toggleStudyType(key, false)
  delete draft.value.custom_study_types[key]
}
function filterCandidates(type) {
  const filter = studyDefinitions.value[type]
  return filter?.candidates || filter?.query.slice(1, -1).split(' OR ') || []
}
function candidateSelected(type, word) {
  return (draft.value.study_candidates?.[type] || filterCandidates(type)).includes(word)
}
function setCandidate(type, word, checked) {
  const current = filterCandidates(type).filter(candidate => candidate === word ? checked : candidateSelected(type, candidate))
  draft.value.study_candidates = { ...draft.value.study_candidates, [type]: current }
}
const logicError = computed(() => { try { const unfinished=draft.value.groups.findIndex(g=>!g.name.trim() || (g.enabled && !g.terms.length)); if(unfinished>=0) return `请完成 G${unfinished+1} 的名称和词条，或删除空组`; buildQuery(draft.value, filters.value); return '' } catch(e) { return e.message } })
const localQuery = computed(() => { try { return buildQuery(draft.value, filters.value) } catch { return '' } })
watch(localQuery, () => { preflight.value = null })
watch([draft, logicError], ([strategy, error]) => {
  emit('strategy-change', error || !localQuery.value ? null : JSON.parse(JSON.stringify(strategy)))
}, { deep: true, immediate: true })
function diagnostics(data) {
  return Object.entries(data || {}).flatMap(([key, values]) => [values].flat().map(value => `${key}: ${value}`))
}
const preflightHints = computed(() => buildSearchHints(preflight.value?.warnings))
function findHintTerm(hint) {
  const normalized = value => value.trim().replace(/\s+/g, ' ').toLowerCase()
  for (const item of draft.value.groups.filter(group => group.enabled)) {
    const index = item.terms.findIndex(term => term.field !== 'Mesh' && normalized(term.text) === normalized(hint.text)
      && (!hint.field || term.field.toLowerCase() === hint.field || pubmedFields.value.some(field => field.tag === term.field && field.label.toLowerCase() === hint.field)))
    if (index !== -1) return { item, index }
  }
  return null
}
function editHintTerm(hint) {
  const match = findHintTerm(hint)
  if (!match) return
  groupExpansion.value[match.item.key] = true
  expanded.value = match.item.key
  openTermEntry(match.item, 'free', match.index)
}
function deleteHintTerm(hint) {
  const match = findHintTerm(hint)
  if (match) removeTerm(match.item, match.index)
}
const hasUnverified = computed(() => draft.value.groups.some(g => g.enabled &&
  g.terms.some(t => t.field === 'Mesh' && !t.mesh_uri)))
const draftKey = () => `research-search-draft-v2:${props.userId}:${props.projectId}`
watch(draft, () => {
  if (loading.value) return
  writeSession(draftKey(), draft.value)
}, { deep: true })
const payload = () => ({ ...draft.value, project_id: props.projectId })
watch(notice, value => { clearTimeout(noticeTimer); if (value) noticeTimer = setTimeout(() => { notice.value = '' }, 4500) })
async function run(fn) { if (busy.value || disposed) return; busy.value = true; error.value = ''; notice.value = ''; try { await fn() } catch(e) { error.value = e.response?.data?.error || '请求失败，请检查服务连接后重试。' } finally { busy.value = false } }
function group(data) {
  const existingFields = new Set(data.terms.filter(term => term.field !== 'Mesh').map(term => term.field))
  const freeField = data.free_field || (existingFields.size > 1 ? null : [...existingFields][0] || 'tiab')
  return { ...data, free_field: freeField, key: ++nextKey,
    group_id: data.group_id || `G${++nextGroupNumber}`, connector: data.connector || draft.value.operator }
}
let nextReviewKey = 0
function reviewRow(data = {}) {
  return { name: '', definition: '', role: '', ...data, key: ++nextReviewKey,
    originalName: data.name, originalDefinition: data.definition || '' }
}
function openWizard(step, singleGroup) {
  addingGroup.value = singleGroup
  wizardError.value = ''
  suggestionWarnings.value = []
  reviewRows.value = singleGroup ? [reviewRow()] : []
  wizardStep.value = step
  groupWizard.value.showModal()
}
function addGroup() {
  if (draft.value.groups.length >= 20) {
    error.value = '每个策略最多 20 组。'
    return
  }
  openWizard('review', true)
}
function createManualGroup() {
  try {
    const [row] = validatedRows()
    const item = group({ name: row.name, definition: row.definition, enabled: false, terms: [] })
    draft.value.groups.push(item)
    expanded.value = item.key
    groupExpansion.value[item.key] = true
    groupWizard.value.close()
  } catch (cause) {
    wizardError.value = cause.message
  }
}
const termDialog = ref(null), termError = ref('')
const termEntry = ref({ groupKey: null, index: null, text: '', annotation: '' })
const termFieldHint = computed(() => {
  const item = draft.value.groups.find(group => group.key === termEntry.value.groupKey)
  const field = pubmedFields.value.find(option => option.tag === item?.free_field)
  if (!field) return ''
  return dateFields.has(field.tag) ? '日期格式为 YYYY、YYYY/MM 或 YYYY/MM/DD。日期范围用冒号连接。'
    : `使用本组字段 ${field.label} [${field.tag}]。`
})
function groupTitle(item) {
  const name = item.name || '未命名概念'
  if (!isPicos.value) return name
  return item.role ? `${item.role} · ${roles[item.role]} / ${name}` : `补充组 / ${name}`
}
function termsFor(item, category) {
  return item.terms.map((t, ti) => ({ t, ti })).filter(({ t }) => (t.field === 'Mesh') === (category === 'mesh'))
}
function setGroupField(item, field) {
  item.free_field = field
  const remapped = item.terms.map(term => term.field === 'Mesh' ? term : { ...term, field })
  item.terms = mergeTerms([], remapped, allowedFields.value).terms
}
function openTermEntry(item, category, index = null) {
  const text = index === null ? '' : item.terms[index].text
  if (category === 'mesh') {
    activePanel.value = { key: item.key, mode: 'mesh', initialQuery: text, lookupId: ++nextReviewKey }
    return
  }
  if (!item.free_field) {
    error.value = '请先为该组选择统一的自由词字段。'
    return
  }
  termEntry.value = { groupKey: item.key, index, text, annotation: index === null ? '' : item.terms[index].annotation_zh || '' }
  termError.value = ''
  termDialog.value.showModal()
}
function updateTerms(item, terms) {
  if (!item.terms.length && terms.length) item.enabled = true
  item.terms = terms
}
function addTerms() {
  try {
    const { groupKey, index, text, annotation } = termEntry.value
    const item = draft.value.groups.find(group => group.key === groupKey)
    if (!item) throw Error('该组已移除。')
    if (index !== null) {
      const word = validateTerm(text)
      formatTerm(word, item.free_field)
      updateTerms(item, replaceTerm(item.terms, index, { text: word, field: item.free_field, annotation_zh: annotation, origin: 'manual' }, allowedFields.value))
    } else {
      const incoming = text.split(/\r?\n/).map(value => value.trim()).filter(Boolean)
      if (!incoming.length) throw Error('请先输入词条。')
      const result = mergeGroupTerms(item, incoming.map(text => ({ text, field: item.free_field, origin: 'manual' })))
      notice.value = `已添加 ${result.added} 个词条，跳过 ${result.duplicates} 个重复词条。`
    }
    termDialog.value.close()
  } catch (cause) {
    termError.value = cause.message
  }
}
function mergeGroupTerms(item, incoming) {
  const terms = incoming.map(term => {
    const field = term.field === 'Mesh' ? 'Mesh' : item.free_field
    if (!field) throw Error('请先为该组选择统一的自由词字段。')
    formatTerm(term.text, field)
    return { ...term, field }
  })
  const result = mergeTerms(item.terms, terms, allowedFields.value)
  updateTerms(item, result.terms)
  return result
}
function addOfficialMesh(item, match) {
  try {
    mergeGroupTerms(item, [{ text: match.text, field: 'Mesh', mesh_uri: match.uri, origin: 'manual' }])
  } catch (cause) {
    error.value = cause.message
  }
}
function toggleAiPanel(item) {
  const current = activePanel.value
  activePanel.value = current?.key === item.key && current.mode === 'ai' ? null :
    { key: item.key, mode: 'ai', row: null, loading: false, error: '' }
}
function groupContext(item) {
  return JSON.stringify([draft.value.topic, item.name, item.definition || ''])
}
async function generateForGroup(item) {
  const panel = activePanel.value
  const context = groupContext(item)
  panel.loading = true
  panel.error = ''
  panel.row = null
  try {
    const row = await loadCandidates({ name: item.name, definition: item.definition || '' })
    if (panel !== activePanel.value) return
    if (context !== groupContext(item)) throw Error('概念或主题已修改，请重新生成。')
    panel.row = row
    panel.context = context
  } catch (cause) {
    panel.error = cause.response?.data?.error || cause.message
  } finally {
    panel.loading = false
  }
}
function appendGroupSuggestions(item) {
  const panel = activePanel.value
  try {
    if (panel.context !== groupContext(item)) {
      panel.row = null
      throw Error('概念或主题已修改，请重新生成。')
    }
    const selected = selectedTerms(panel.row)
    if (!selected.length) throw Error('请至少选择一个词条。')
    const result = mergeGroupTerms(item, selected)
    notice.value = `已添加 ${result.added} 个词条，跳过 ${result.duplicates} 个重复词条。`
    activePanel.value = null
  } catch (cause) {
    panel.error = cause.message
  }
}
function resetDraft() {
  if (!window.confirm('清空当前草稿？已保存的版本仍可载入。')) return
  rememberTopicDraft(topicDraft)
  committedTopic.value = ''; nextGroupNumber = 0; lastSaved = null
  draft.value = emptyDraft()
  suggestionWarnings.value = []
  emit('topic-change', '')
  adoptedTopic.value = ''
  reviewRows.value = []
  activePanel.value = null
  closeEditor()
  notice.value = '草稿已重置。'
}
async function copyQuery() {
  try {
    await navigator.clipboard.writeText(localQuery.value)
    notice.value = '检索式已复制。'
  } catch {
    error.value = '无法访问剪贴板，请选中检索式后复制。'
  }
}
function closeEditor() { expanded.value = null }
function toggleGroup(item) { groupExpansion.value[item.key] = true; expanded.value = expanded.value === item.key ? null : item.key }
function removeTerm(item, index) { item.terms.splice(index, 1) }
function removeGroup(index) {
  if (window.confirm('删除这个组？引用该组的自定义表达式需要重新编辑。')) {
    const item = draft.value.groups[index]
    if (activePanel.value?.key === item.key) activePanel.value = null
    if (expanded.value === item.key) closeEditor()
    draft.value.groups.splice(index, 1)
  }
}
function openDecomposition() {
  if (draft.value.topic.trim().length < 3) {
    error.value = '请先填写研究主题。'
    return
  }
  pendingMode.value = draft.value.decomposition_mode || 'concept'
  openWizard('mode', false)
}
function cancelWizard(event) {
  if (wizardBusy.value) event.preventDefault()
}
function backWizard() {
  wizardError.value = ''
  if (!canGoBack.value) groupWizard.value.close()
  else wizardStep.value = 'mode'
}
function validatedRows() {
  const rows = reviewRows.value.filter(row => row.name || row.definition)
  if (!rows.length) throw Error('请至少填写一个概念及其含义。')
  for (const row of rows) {
    validateTerm(row.name)
    if (!row.definition.trim()) throw Error(`请填写「${row.name}」的概念含义。`)
  }
  return rows
}
async function loadDecomposition() {
  const response = await aiPost('strategies/suggest/', {
    project_id: props.projectId, topic: draft.value.topic, decomposition_mode: pendingMode.value,
  })
  if (disposed) return
  const groups = response.groups
  if (pendingMode.value === 'picos') {
    reviewRows.value = Object.keys(roles).flatMap(role => {
      const matches = groups.filter(item => item.role === role)
      return (matches.length ? matches : [{ role }]).map(reviewRow)
    })
  } else {
    reviewRows.value = groups.map(reviewRow)
  }
  wizardStep.value = 'review'
}
const candidateCache = new Map()
async function loadCandidates(row) {
  const cacheKey = JSON.stringify([draft.value.topic, row.name, row.definition, assistance?.modelId.value])
  let suggestion = candidateCache.get(cacheKey) || row
  // Reuse suggestions from the first response only if both concept inputs are unchanged.
  if (!candidateCache.has(cacheKey) && (!row.terms || row.name !== row.originalName || row.definition !== row.originalDefinition)) {
    const response = await aiPost('strategies/suggest-group/', {
      project_id: props.projectId, topic: draft.value.topic, concept: row.name, definition: row.definition,
    })
    suggestion = response.groups[0]
  }
  candidateCache.set(cacheKey, suggestion)
  if (disposed) throw Error('页面已离开，AI 结果可在返回后恢复查看。')
  const notes = suggestion.annotation_zh || {}
  const labels = [...new Set(suggestion.mesh_candidates || [])]
  const mesh = new Map()
  if (labels.length) {
    let result
    try { result = await postResearch('strategies/verify-mesh/', { project_id: props.projectId, candidates: labels }) }
    catch { result = { items: labels.map(candidate => ({ candidate, status: 'unavailable' })) }; notice.value = 'MeSH 核验暂不可用，已保留自由词；候选词须核验后使用。' }
    for (const check of result.items) {
      const item = { text: check.match?.text || check.candidate, field: 'Mesh', selected: check.status === 'matched', origin: 'ai', annotation_zh: notes[check.candidate],
        selectable: check.status === 'matched', mesh_uri: check.match?.uri, verification: check.status,
        status: check.status === 'matched' ? '已核验' : check.status === 'unmatched' ? '未匹配官方名称' : '核验服务暂不可用' }
      const key = termKey(item)
      if (!mesh.has(key) || item.selectable) mesh.set(key, item)
    }
  }
  return { ...row, mesh: [...mesh.values()],
    free: mergeTerms([], suggestion.terms.map(term => ({ ...term, origin: 'ai', annotation_zh: notes[term.text] || term.annotation_zh }))).terms.map(term => ({ ...term, selected: true, selectable: true })) }
}
function selectedTerms(row) {
  return [...row.mesh, ...row.free].filter(term => term.selectable && term.selected)
}
function applyGeneratedGroups(review) {
  const additions = review.rows.flatMap(row => {
    const { terms } = mergeTerms([], selectedTerms(row))
    if (!terms.length) return []
    const mesh_candidates = row.mesh.filter(term => !term.selected).map(term => term.text)
    return [{ name: row.name, definition: row.definition, role: row.role, terms, mesh_candidates, enabled: true }]
  })
  if (!additions.length) {
    throw Error('模型未返回可用词条。')
  }
  if (review.single && draft.value.groups.length + additions.length > 20) {
    throw Error('每个策略最多 20 组。')
  }
  if (!review.single) {
    nextGroupNumber = 0
    groupExpansion.value = {}
    if (adoptedTopic.value !== draft.value.topic) { draft.value.study_types = []; draft.value.study_candidates = {} }
    draft.value.groups = []
    draft.value.expression = ''
    draft.value.decomposition_mode = review.mode
    adoptedTopic.value = draft.value.topic
    closeEditor()
    activePanel.value = null
  }
  draft.value.groups.push(...additions.map(group))
  error.value = ''
  notice.value = `已生成 ${additions.length} 组检索词，并加入通过核验的 MeSH。`
}
async function advanceWizard() {
  if (wizardBusy.value) return
  wizardError.value = ''
  wizardBusy.value = true
  try {
    if (wizardStep.value === 'mode') await loadDecomposition()
    else if (wizardStep.value === 'review') {
      const rows = validatedRows()
      const prepared = []
      for (const row of rows) {
        if (disposed) return
        try { prepared.push(await loadCandidates(row)) }
        catch (cause) {
          if (prepared.length) {
            applyGeneratedGroups({ rows: prepared, single: addingGroup.value, mode: pendingMode.value })
            reviewRows.value = rows.slice(prepared.length)
            addingGroup.value = true
            throw Error(`已将 ${prepared.length} 组成功结果保存到草稿。剩余概念暂未完成：${cause.response?.data?.error || cause.message}；稍后重试将继续处理剩余概念。`)
          }
          throw cause
        }
      }
      applyGeneratedGroups({ rows: prepared, single: addingGroup.value, mode: pendingMode.value })
      groupWizard.value.close()
    }
  } catch (cause) {
    wizardError.value = cause.response?.data?.error || cause.message || '请求失败，请重试。'
  } finally {
    wizardBusy.value = false
  }
}
let lastSaved = null
async function saveVersion() {
  const body = payload(), fingerprint = JSON.stringify(body)
  if (lastSaved?.fingerprint === fingerprint) return lastSaved.version
  ++historyGeneration
  const version = await postResearch('strategies/', body)
  if (disposed) return null
  versions.value.unshift(version)
  lastSaved = { fingerprint, version }
  return version
}
function save() { return run(async () => { const version = await saveVersion(); if (version) notice.value = `已保存版本 #${versionNumber(version)}` }) }
function enterPreview() { return run(async () => {
  if (!preflight.value || preflight.value.sourceQuery !== localQuery.value) throw Error('策略已修改，请重新预检。')
  const version = await saveVersion()
  if (version && !disposed) emit('apply', { dateRange: version.snapshot.date_range || {}, queryWithoutDates: version.snapshot.query_without_dates || version.snapshot.query, topic_id: draft.value.topic_id, topic: draft.value.topic.trim(), query: version.snapshot.query, strategyId: version.id })
}) }
function apply() {
  return run(async () => {
    preflight.value = null
    const sourceQuery = localQuery.value
    const result = await postResearch('strategies/preview/', { ...payload(), final_only: true })
    preflight.value = { ...(result.final || result.base), sourceQuery }
  })
}
async function regenerateGroup(item) {
  if (regenerating.value !== null) return
  if (!item.free_field) { error.value = '请先为该组选择统一的自由词字段。'; return }
  const context = groupContext(item)
  regenerating.value = item.key
  error.value = ''
  suggestionWarnings.value = []
  try {
    const row = await loadCandidates({ name: item.name, definition: item.definition })
    if (!draft.value.groups.includes(item) || context !== groupContext(item)) return
    const field = item.free_field
    const incoming = selectedTerms(row).map(term => {
      const targetField = term.field === 'Mesh' ? 'Mesh' : field
      formatTerm(term.text, targetField)
      return { ...term, field: targetField }
    })
    const retained = item.terms.filter(term => term.origin !== 'ai')
    const result = mergeTerms(retained, incoming, allowedFields.value)
    updateTerms(item, result.terms)
    item.mesh_candidates = row.mesh.filter(term => !term.selectable).map(term => term.text)
    if (activePanel.value?.key === item.key) activePanel.value = null
    notice.value = `「${item.name}」已按最新定义重新生成检索词。`
  } catch (cause) {
    error.value = cause.response?.data?.error || cause.message
  } finally {
    regenerating.value = null
  }
}
async function annotateGroup(item) {
  const labels = [...new Set(item.terms.filter(term => !term.annotation_zh).map(term => term.text))]
  const context = groupContext(item)
  annotating.value = item.key
  error.value = ''
  try {
    const response = await aiPost('strategies/annotate/', {
      project_id: props.projectId, terms: labels, definition: item.definition || '',
    })
    if (!draft.value.groups.includes(item) || context !== groupContext(item)) return
    for (const term of item.terms) {
      if (!term.annotation_zh && Object.hasOwn(response.annotations, term.text)) term.annotation_zh = response.annotations[term.text]
    }
    notice.value = '已补充可识别的中文术语注释。'
  } catch (cause) {
    error.value = cause.response?.data?.error || cause.message
  } finally {
    annotating.value = null
  }
}
function historyNumber(version) {
  return version.history_number || versions.value.filter(v => v.id <= version.id).length || 1
}
function topicKey(version) { return version.snapshot.topic_id || `legacy:${version.id}` }
function versionNumber(version) {
  return version.display_number || versions.value.filter(v => topicKey(v) === topicKey(version) && v.id <= version.id).length || 1
}
async function deleteTopic(version) {
  if (!window.confirm(`删除历史主题「${version.snapshot.topic || '手动方案'}」及其全部历史版本？检索记录和已转入初筛的数据会保留。`)) return
  await run(async () => {
    ++historyGeneration
    const response = await postResearch(`strategies/${version.id}/delete-topic/`, { project_id: props.projectId })
    if (disposed) return
    ++historyGeneration
    versions.value = versions.value.filter(v => topicKey(v) !== response.topic_id)
    mergeHistory(response.versions)
    writeSession(`${draftKey()}:topic:${response.topic_id}`, null)
    if (draft.value.topic_id === response.topic_id) {
      committedTopic.value = ''; nextGroupNumber = 0; lastSaved = null
      draft.value = emptyDraft(); topicDraft = JSON.parse(JSON.stringify(draft.value))
      adoptedTopic.value = ''; reviewRows.value = []; activePanel.value = null; groupExpansion.value = {}; closeEditor()
      emit('topic-change', { topic: '', topic_id: draft.value.topic_id })
    }
    notice.value = response.message
  })
}
function versionRecordLabel(version) {
  const records = version.records
  const suffix = version.snapshot.date_range?.from || version.snapshot.date_range?.to ? ` · ${dateRangeLabel(version.snapshot.date_range)}` : ''
  if (!records) return '尚未获取题录' + suffix
  return `${records.preview ? '预览题录' : '完整获取'} ${Number(records.retrieved || 0).toLocaleString('zh-CN')} 篇${['pending', 'running'].includes(records.status) ? ' · 获取中' : records.status === 'partial' ? ' · 部分结果' : records.status === 'expired' ? ' · 题录已清理' : ''}` + suffix
}
function rememberTopicDraft(value) {
  if (value.topic.trim()) writeSession(`${draftKey()}:topic:${value.topic_id}`, value)
}
function commitTopic() {
  const topic = draft.value.topic.trim()
  if (topic === committedTopic.value) return
  rememberTopicDraft(topicDraft)
  restore({ snapshot: { ...emptyDraft(), topic } }, true)
  lastSaved = null; reviewRows.value = []; groupExpansion.value = {}
  notice.value = topic ? '已切换研究主题；原主题的历史版本保留。' : ''
}
function restore(v, initial = false) {
  if (!initial && !window.confirm('载入版本将替换当前未保存的编辑，是否继续？')) return
  if (!initial) rememberTopicDraft(topicDraft)
  suggestionWarnings.value = []
  lastSaved = null
  const snapshot = renumberGroups({ date_range: {}, custom_study_types: {}, ...v.snapshot, topic_id: v.snapshot.topic_id || (v.id ? `legacy:${v.id}` : globalThis.crypto.randomUUID()) })
  committedTopic.value = (snapshot.topic || '').trim()
  nextGroupNumber = Math.max(0, ...snapshot.groups.map(g => Number(g.group_id?.slice(1)) || 0))
  draft.value = { ...snapshot, topic: committedTopic.value, groups: snapshot.groups.map(g => group(JSON.parse(JSON.stringify(g)))) }
  topicDraft = JSON.parse(JSON.stringify(draft.value))
  adoptedTopic.value = v.snapshot.topic; activePanel.value = null; groupExpansion.value = {}; closeEditor()
  emit('topic-change', { topic: committedTopic.value, topic_id: draft.value.topic_id })
  notice.value = initial ? '' : `已载入版本 #${versionNumber(v)}`
}
watch([draft, versions, localQuery, logicError], () => {
  const version = !logicError.value && localQuery.value && versions.value.find(v => topicKey(v) === draft.value.topic_id && v.snapshot.query === localQuery.value)
  emit('strategy-status', { dateRange: draft.value.date_range || {}, queryWithoutDates: (() => { try { return buildQuery({...draft.value,date_range:{}},filters.value) } catch { return '' } })(), topic_id: draft.value.topic_id, topic: draft.value.topic.trim(), query: localQuery.value, completed: !!version, versionId: version?.id })
}, { deep: true, immediate: true })
const currentVersions = computed(() => versions.value.filter(v => topicKey(v) === draft.value.topic_id))
const otherVersions = computed(() => {
  const seen = new Set()
  return versions.value.filter(v => { const key = topicKey(v); if (key === draft.value.topic_id || seen.has(key)) return false; seen.add(key); return true })
})
let historyGeneration = 0
const topicCursor = ref(null)
function mergeHistory(rows) {
  const byId = new Map(versions.value.map(v => [v.id, v]))
  for (const row of rows) byId.set(row.id, row)
  versions.value = [...byId.values()].sort((a, b) => b.id - a.id)
}
function loadOlder(topics) {
  return run(async () => {
    const params = topics ? { view: 'topics', before: topicCursor.value }
      : { topic_id: draft.value.topic_id, before: currentVersions.value.at(-1).id }
    const page = await getResearch('strategies/', { project_id: props.projectId, ...params })
    if (disposed) return
    mergeHistory(page.versions)
    if (topics) topicCursor.value = page.next_before
  })
}
watch(() => props.historyRefreshKey, async () => {
  const token = ++historyGeneration
  try { const response = await getResearch('strategies/', { project_id: props.projectId }); if (!disposed && token === historyGeneration) mergeHistory(response.versions) }
  catch { /* Existing versions remain available when refreshing acquisition counts fails. */ }
})

async function initializeStrategy() {
  await run(async () => {
    const response = await getResearch('strategies/', { project_id: props.projectId, view: 'topics' })
    if (disposed) return
    topicCursor.value = response.next_before
    versions.value = response.versions
    filters.value = response.filters
    if (response.pubmed_fields?.length) pubmedFields.value = response.pubmed_fields
    const localDraft = readSession(draftKey(), null)
    const hasLocalContent = localDraft?.topic?.trim() || localDraft?.groups?.length || localDraft?.expression?.trim()
    if (Array.isArray(localDraft?.groups) && hasLocalContent) {
      restore({ snapshot: localDraft }, true)
      if (localDraft.topic_id && !currentVersions.value.length) {
        const page = await getResearch('strategies/', { project_id: props.projectId, topic_id: localDraft.topic_id })
        if (!disposed) mergeHistory(page.versions)
      }
    } else if (versions.value.length) {
      restore(versions.value[0], true)
    }
  })
  if (!disposed) loading.value = false
}
onMounted(initializeStrategy)
</script>
<style scoped>
.design-tools { display: flex; align-items: center; justify-content: flex-end; gap: 10px; flex-wrap: wrap; min-width: 0; }

.strategy {
  --design-bg: #f6f7fb;
  --design-ink: #26324a;
  --design-muted: #758097;
  --design-border: #e4e7f0;
  --design-accent: #6854dc;
  background: var(--design-bg);
  color: var(--design-ink);
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  padding: 24px 28px;
  border-radius: 14px;
}
h1, h2, h3, p, ol { margin: 0; }
h1 { font-size: 25px; font-weight: 720; }
h2 { font-size: 17px; font-weight: 680; }
h3 { font-size: 17px; font-weight: 680; }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
.design-header, .section-title, .wizard-header {
  display: flex; justify-content: space-between; align-items: center; gap: 10px;
}
.design-header { flex-wrap: wrap; }
.design-steps { display: flex; flex-wrap: wrap; gap: 20px; padding: 20px 0; list-style: none; color: var(--design-muted); font-size: 12px; }
.design-steps li + li::before { content: '—'; color: #a3a9b9; margin-right: 20px; }
.design-steps .current { color: var(--design-accent); font-weight: 650; }
.study-type-options { display:flex; gap:8px; flex-wrap:wrap; margin-top:8px; }.study-type-option { display:inline-flex; align-items:center; gap:6px; max-width:100%; min-width:0; overflow-wrap:anywhere; padding:6px 9px; border:1px solid #e2e8f0; border-radius:8px; font-size:.8rem; }.study-type-option input { flex-shrink:0; }.study-type-option:has(input:checked) { background:#eef2ff; border-color:#a5b4fc; color:#4338ca; }.custom-study-editor { padding:10px; border:1px solid #e2e8f0; border-radius:8px; margin-top:8px; }.custom-study-editor { min-width:0; overflow-wrap:anywhere; }
.custom-study-editor summary { line-height:1.6; }
.study-type-heading > span { font-size:.82rem; font-weight:650; color:#334155; }
.study-type-heading small { margin-left:5px; font-size:.7rem; font-weight:400; color:#94a3b8; }
.query-panel .study-type-hint { margin:8px 0 0; font-size:.72rem; line-height:1.65; color:#94a3b8; }
.study-relation { display:grid; gap:9px; margin-top:16px; padding-top:14px; border-top:1px solid #e8eaf2; }
.study-relation > label { font-size:.8rem; font-weight:650; line-height:1.6; color:#334155; }
.custom-study-editor .custom-study-field { display:grid; grid-template-columns:minmax(0,1fr); gap:6px; min-width:0; margin:12px 0 0; font-size:.78rem; }
.custom-study-field > span { display:block; line-height:1.5; }
.custom-study-editor .custom-study-field > input,
.custom-study-editor .custom-study-field > select,
.custom-study-editor .custom-study-field > textarea { display:block; box-sizing:border-box; width:100%; max-width:100%; min-width:0; margin:0; }
.custom-study-field > textarea { min-height:96px; resize:vertical; }
.custom-study-editor > button { margin-top:12px; }
.topic-card, .query-panel { background: white; border: 1px solid var(--design-border); border-radius: 14px; padding: 20px; }
.topic-bar { display: flex; gap: 10px; margin-top: 12px; }
.topic-bar input { flex: 1; }
input:not([type=radio],[type=checkbox]), textarea, select {
  box-sizing: border-box; min-width: 0; border: 1px solid #dfe3ee; border-radius: 8px;
  background: white; padding: 8px 10px; color: #34405a; font: inherit;
}
textarea { display: block; width: 100%; margin: 6px 0; resize: vertical; }
input[type=radio], input[type=checkbox] { accent-color: var(--design-accent); }
button {
  padding: 7px 12px; border: 1px solid #dfe3ee; border-radius: 9px;
  background: #fff; color: #52607a; font: inherit; cursor: pointer;
}
button:hover:not(:disabled) { border-color: #7867e8; background: #f8f7ff; }
button:disabled { opacity: .5; cursor: default; }
button.primary { color: white; background: var(--design-accent); border-color: var(--design-accent); }
button.primary:hover:not(:disabled) { background: #5945ca; }
button.quiet { background: transparent; border-color: transparent; padding: 4px 7px; font-size: 12px; }
button:focus-visible, input:focus-visible, textarea:focus-visible, select:focus-visible { outline: 2px solid #9d8ce8; outline-offset: 2px; }
.hint, .section-title h2 span { color: var(--design-muted); font-size: 12px; }
.search-hint { display:flex; gap:8px; margin-top:10px; padding:10px; border:1px solid #e4e0f5; border-radius:10px; background:#f8f7ff; font-size:12px; line-height:1.6; color:#62647b; }
.search-hint-icon { width:16px; height:16px; flex-shrink:0; margin-top:2px; color:#8170cd; }
.search-hint-content { min-width:0; flex:1; }
.search-hint-content > strong { color:#5a527e; font-weight:600; }
.search-hint-content > p { margin:3px 0 0; overflow-wrap:anywhere; }
.hint-terms { display:flex; flex-wrap:wrap; gap:6px; margin-top:7px; }
.hint-term { display:inline-flex; align-items:baseline; gap:8px; min-width:0; max-width:100%; padding:3px 7px; border:1px solid #e0dced; border-radius:6px; background:#fff; color:#5c5676; font-size:12px; line-height:1.6; text-align:left; }
.hint-term-label { min-width:0; overflow-wrap:anywhere; }
.hint-term-actions { display:inline-flex; align-items:center; flex-shrink:0; gap:6px; }
.hint-term-actions .hint-term-action { border:0; padding:0 2px; background:transparent; color:var(--design-accent); font-size:11px; line-height:20px; white-space:nowrap; border-radius:4px; }
.hint-term-actions .hint-term-delete { color:#9a7180; }
.hint-term-actions .hint-term-delete:hover:not(:disabled) { background:#fff1f2; color:#be123c; }
.editor-layout { display: grid; grid-template-columns: minmax(0,1fr) 360px; gap: 20px; margin-top: 22px; align-items: start; }
.concept-column > .section-title { margin-bottom: 12px; }
.empty { text-align: center; padding: 52px 20px; background: white; border: 1px dashed #dce0ed; border-radius: 12px; }
.empty > span { font-size: 28px; color: #8b74db; }
.empty p { margin-top: 6px; }
.concept { background: white; border: 1px solid #e2e5ee; border-radius: 12px; overflow: hidden; }
.concept + .concept { margin-top: 14px; }
.concept.muted { background: #fafbff; }
.concept-head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; background: #fcfcff; padding: 10px 14px; border-bottom: 1px solid #eff0f6; }
.concept-head strong { flex:1 1 120px; min-width:0; overflow-wrap:anywhere; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.group-id { color: #6b53d7; background: #ece8ff; padding: 2px 7px; border-radius: 5px; font-size: 12px; }
.definition-toggle { margin-left: auto; }
.inline { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; font-size: 12px; }
.term-row { display: flex; align-items: flex-start; gap: 10px; padding: 9px 14px; }
.term-row + .term-row { border-top: 1px dashed #eef0f5; }
.row-label { flex: 0 0 50px; padding-top: 3px; color: var(--design-muted); font-size: 12px; }
.chips { min-width: 0; display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.chip { max-width: 100%; display: inline-flex; align-items: center; background: #f8f9fc; border: 1px solid #e1e5ed; border-radius: 6px; }
.chip.mesh { color: #446c62; background: #f1f8f5; border-color: #dcece4; }
.chip-main, .chip-remove { border: 0; background: transparent; color: inherit; padding: 3px 6px; font-size: 12px; overflow-wrap: anywhere; min-width: 0; }
.chip .chip-main { white-space:normal; text-align:left; }
.chip .chip-remove { flex-shrink:0; }
.chip .mesh-status { white-space:normal; }
.chip-remove { color: #68748b; padding-inline: 4px 7px; }
.chip-add { padding: 3px 8px; border-style: dashed; font-size: 12px; }
.definition-editor { padding: 10px 14px 4px; background: #fafbfe; }
.definition-editor label { display: block; margin-bottom: 6px; }
.group-field { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 9px 14px; }
.group-field label { color: var(--design-muted); font-size: 12px; }
.group-field select { flex: 1 1 250px; width: 100%; max-width: 100%; }
.group-tools { padding: 0 14px 10px; }
.mesh-status { white-space: nowrap; color: #286b52; font-size: 10px; }
.mesh-status.unverified { color: #766547; }
.concept-editor { padding: 12px 14px; border-top: 1px solid #e5e7ef; background: #fafbfe; }
.grow input { display: block; width: 100%; margin-top: 4px; }
.query-panel { position: sticky; top: 20px; min-width: 0; }
.query-panel > .section-title:first-child { margin-bottom: 12px; }
.database-badge { border-radius: 5px; padding: 3px 7px; background: #f1edf9; color: #7959a7; font-size: 11px; }
.full-width { width: 100%; margin-top: 7px; }
.query-title { margin-top: 12px; font-size: 12px; }
pre { margin: 5px 0 8px; padding: 12px; max-height: 270px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; color: #4e5b73; background: #f8f9fc; border: 1px solid #ecedf4; border-radius: 9px; font: 12px/1.8 ui-monospace, monospace; }
.study-candidates { margin-top: 10px; padding: 6px 8px; border: 1px solid #e4e7f0; border-radius: 8px; }
.study-candidates label { display: block; overflow-wrap: anywhere; }
.query-logic { padding-bottom: 12px; margin-bottom: 11px; border-bottom: 1px solid #edf0f6; }
.query-logic .hint { margin-top: 5px; }
.preflight-result { margin-top: 12px; padding: 10px; background: #f6f7fb; border-radius: 8px; overflow-wrap: anywhere; }
.preflight-summary { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; gap:8px; }
.preflight-copy { min-width:0; }
.preflight-copy strong { display:block; font-size:13px; line-height:1.5; overflow-wrap:anywhere; }
.preflight-copy .hint { margin:3px 0 0; font-size:11px; line-height:1.4; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.preflight-summary > button { margin:0; padding:6px 9px; min-height:32px; border-radius:8px; font-size:12px; line-height:18px; white-space:nowrap; }
.term-annotation { margin-left: 5px; color: var(--design-muted); font-size: 11px; }
.query-actions, .dialog-actions { display: flex; gap: 8px; margin-top: 16px; }
.query-actions > button { flex: 1; }
.dialog-actions { justify-content: flex-end; }
details { margin-top: 11px; font-size: 12px; color: var(--design-muted); }
summary { cursor: pointer; }
.version-copy { display:flex; flex:1; flex-direction:column; gap:3px; min-width:0; }
.version-name { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.version-actions { display:flex; align-items:center; gap:2px; flex:0 0 auto; }
.version .version-actions > button { display:inline-flex; align-items:center; justify-content:center; width:auto; min-width:0; min-height:26px; margin:0; padding:3px 6px; border:0; border-radius:5px; background:transparent; color:#6366f1; font-size:12px; font-weight:500; line-height:20px; box-shadow:none; }
.version .version-actions > button:hover:not(:disabled) { background:#eef2ff; color:#4f46e5; }
.version .version-actions > .version-delete { color:#94a3b8; }
.version .version-actions > .version-delete:hover:not(:disabled) { background:#fff1f2; color:#dc2626; }
.version .version-actions > button:focus-visible { outline:2px solid #c7d2fe; outline-offset:1px; }
.version-copy small { color:#94a3b8; font-size:.7rem; }
.version { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 5px; }
.strategy-dialog { box-sizing:border-box; position: fixed; inset: 0; margin: auto; background: #fff; color: var(--design-ink); width: min(520px,calc(100vw - 24px)); max-height: calc(100dvh - 24px); overflow:auto; padding: 20px; border: 0; border-radius: 18px; box-shadow: 0 24px 90px #20214b35; }
.term-dialog > form { display:flex; flex-direction:column; max-height:calc(100dvh - 24px); min-height:0; }
.term-dialog .wizard-body { min-height:0; overflow:auto; overscroll-behavior:contain; }
.term-dialog .wizard-header, .term-dialog .wizard-footer { flex-shrink:0; }
.group-wizard {
  --design-ink: #334155;
  width: min(760px, calc(100vw - 24px));
  height: min(440px, calc(100vh - 32px));
  height: min(440px, calc(100dvh - 32px));
  max-height: calc(100vh - 32px);
  max-height: calc(100dvh - 32px);
  overflow: hidden;
}
.group-wizard.reviewing-concepts {
  height: min(820px, calc(100vh - 32px));
  height: min(820px, calc(100dvh - 32px));
}
.group-wizard > form {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}
.group-wizard .wizard-scroll-region {
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}
.group-wizard .wizard-scroll-region > fieldset { display: block; min-width: 0; margin: 0; }
.group-wizard .wizard-footer { position: static; z-index: auto; }
.wizard-concept-count { display: inline-block; margin-left: 10px; color: #94a3b8; font-size: .72rem; font-weight: 500; white-space: nowrap; }
.group-wizard .wizard-header > button { display:grid; place-items:center; flex-shrink:0; width:32px; height:32px; padding:0; border:0; border-radius:8px; background:#f1f5f9; color:#64748b; font-size:20px; }
.group-wizard, .term-dialog { padding: 0; }
.strategy-dialog::backdrop { background: #1e264255; backdrop-filter: blur(3px); }
.wizard-header { padding: 18px 24px; border-bottom: 1px solid #edf0f6; }
.wizard-step { font-size: 11px; letter-spacing: .08em; color: #7566a1; }
.wizard-body { padding: 16px 24px; }
.wizard-footer { justify-content: space-between; align-items: center; flex-wrap:wrap; margin: 0; padding: 14px 24px; border-top: 1px solid #edf0f6; background: #fafbfe; }
.wizard-footer > button { min-width:0; max-width:100%; white-space:normal; overflow-wrap:anywhere; }
.group-wizard .wizard-scroll-region > .error { margin: 9px 24px 0; }
.mode-choices { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; }
.mode-choices label { display:grid; grid-template-columns:18px minmax(0,1fr); column-gap:10px; row-gap:8px; align-items:center; padding:16px; border:1px solid #dce1ee; border-radius:10px; cursor:pointer; }
.mode-choices input[type=radio] { grid-column:1; grid-row:1; width:16px; height:16px; padding:0; margin:0; align-self:center; }
.mode-choices strong { grid-column:2; grid-row:1; min-width:0; line-height:1.5; }
.mode-choices label.chosen { border-color: var(--design-accent); background: #f5f6ff; }
.mode-choices .hint { grid-column:1 / -1; margin:0; line-height:1.7; }
.review-concepts { display:grid; gap:12px; margin:16px 0; }
.review-concept-card { padding:14px 16px; border:1px solid #e2e8f0; border-radius:12px; background:#fafbff; }
.review-concept-heading { display:flex; align-items:flex-end; gap:12px; margin-bottom:12px; }
.review-concept-badge { align-self:center; display:inline-flex; align-items:center; flex-shrink:0; padding:5px 8px; border-radius:7px; background:#eef2ff; color:#6366f1; font-size:.75rem; font-weight:700; }
.review-name { flex:1; min-width:0; }
.review-name,.review-definition { display:flex; flex-direction:column; gap:6px; margin:0; color:#64748b; font-size:.75rem; }
.review-name input { width:100%; height:38px; padding:8px 11px; border-radius:8px; background:#fff; font-size:.85rem; font-weight:600; }
.review-definition textarea { width:100%; min-height:84px; max-height:220px; margin:0; padding:10px 12px; border-radius:8px; background:#fff; color:#475569; font-size:.82rem; line-height:1.7; resize:vertical; }
.review-concept-heading .remove-concept { width:32px; height:38px; flex-shrink:0; display:grid; place-items:center; padding:0; border:0; background:transparent; color:#94a3b8; }
.review-concept-heading .remove-concept:hover { color:#dc2626; background:#fef2f2; }
.concept-list-actions { display:flex; align-items:center; flex-wrap:wrap; gap:6px; }
.concept-head .group-fold { display:grid; place-items:center; width:24px; height:26px; padding:0; flex-shrink:0; border:0; background:transparent; color:#94a3b8; font-size:.68rem; }
.group-term-count { color:#94a3b8; font-size:.68rem; white-space:nowrap; }
@media(max-width:600px) { .review-concept-card { padding:12px; }.review-concept-heading { gap:8px; }.review-concept-badge { max-width:100px; }.group-term-count { width:100%; padding-left:32px; }.concept-list-actions { width:100%; } }
.feedback { margin-bottom: 10px; padding: 8px 10px; border-radius: 8px; background: #eeebff; color: #5240b7; }
.suggestion-warnings { overflow-wrap: anywhere; }
.suggestion-warnings p { margin: 4px 0; font-size: 13px; line-height: 1.6; }
.error, .feedback.error { color: #a42643; }
@media (max-width: 1050px) { .editor-layout { grid-template-columns: minmax(0,1fr); } .query-panel { position: static; } }
@media (max-width: 600px) {
  .strategy { padding: 12px; }
  h1 { font-size: 20px; }
  .design-steps { gap: 6px; }
  .design-steps li + li::before { margin-right: 6px; }
  .topic-bar, .mode-choices { display: grid; grid-template-columns: minmax(0, 1fr); }
  .dialog-actions { flex-wrap: wrap; }
  .wizard-header, .wizard-body, .wizard-footer { padding-inline: 14px; }
}
</style>
