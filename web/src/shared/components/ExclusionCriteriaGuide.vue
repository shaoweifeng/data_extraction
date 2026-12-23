<template>
  <!-- 撰写指南抽屉 -->
  <Teleport to="body">
    <Transition name="drawer">
      <div v-if="modelValue" class="criteria-guide-drawer fixed right-0 top-0 bottom-0 z-50" role="dialog" :aria-label="fulltext ? '全文复筛排除标准撰写指南' : '排除标准撰写指南'">
        <div class="w-full max-w-md bg-white h-full shadow-2xl border-l border-gray-200 flex flex-col overflow-hidden rounded-l-xl">
          <!-- 头部 -->
          <div class="flex items-center justify-between px-6 py-4 border-b bg-gradient-to-r from-blue-50 to-white flex-shrink-0">
            <div class="flex items-center gap-2">
              <i class="fas fa-lightbulb text-blue-500 text-lg"></i>
              <h2 class="text-base font-bold text-gray-800">{{ fulltext ? '全文复筛排除标准撰写指南' : '排除标准撰写指南' }}</h2>
            </div>
            <button aria-label="关闭撰写指南" class="text-gray-400 hover:text-gray-600 text-xl leading-none" @click="$emit('update:modelValue', false)">&times;</button>
          </div>
          <!-- 内容 -->
          <div class="flex-1 overflow-y-auto px-6 py-5 space-y-6">
            <!-- 板块一 -->
            <div>
              <div class="flex items-center gap-2 mb-3">
                <span class="w-1 h-5 bg-blue-500 rounded-full inline-block"></span>
                <h3 class="text-sm font-bold text-gray-700">{{ fulltext ? '板块一：全文核查的角度（PICOs / PEO 原则）' : '板块一：排除标准撰写的角度（PICOs / PEO 原则）' }}</h3>
              </div>
              <p class="text-xs text-gray-500 mb-3 leading-relaxed">{{ fulltext ? '结合全文中的方法、结果、表格与补充材料，核对以下四个维度，将不符合要求的情形写成排除条件：' : '撰写排除标准时，建议从以下四个维度逐一考虑，确保标准完整覆盖文献筛选需求：' }}</p>
              <div class="grid grid-cols-2 gap-2">
                <div class="flex items-start gap-2 p-3 rounded-lg bg-blue-50 border border-blue-100">
                  <i class="fas fa-users text-blue-400 mt-0.5 text-xs flex-shrink-0"></i>
                  <div>
                    <p class="text-xs font-semibold text-blue-700">研究对象</p>
                    <p class="text-xs text-gray-500 mt-0.5">P / Population</p>
                  </div>
                </div>
                <div class="flex items-start gap-2 p-3 rounded-lg bg-purple-50 border border-purple-100">
                  <i class="fas fa-flask text-purple-400 mt-0.5 text-xs flex-shrink-0"></i>
                  <div>
                    <p class="text-xs font-semibold text-purple-700">干预措施 / 暴露因素</p>
                    <p class="text-xs text-gray-500 mt-0.5">I / E · Intervention / Exposure</p>
                  </div>
                </div>
                <div class="flex items-start gap-2 p-3 rounded-lg bg-green-50 border border-green-100">
                  <i class="fas fa-chart-bar text-green-400 mt-0.5 text-xs flex-shrink-0"></i>
                  <div>
                    <p class="text-xs font-semibold text-green-700">结局指标</p>
                    <p class="text-xs text-gray-500 mt-0.5">O · Outcome</p>
                  </div>
                </div>
                <div class="flex items-start gap-2 p-3 rounded-lg bg-amber-50 border border-amber-100">
                  <i class="fas fa-file-alt text-amber-400 mt-0.5 text-xs flex-shrink-0"></i>
                  <div>
                    <p class="text-xs font-semibold text-amber-700">研究类型</p>
                    <p class="text-xs text-gray-500 mt-0.5">S · Study design</p>
                  </div>
                </div>
              </div>
            </div>
            <hr class="border-gray-100">
            <!-- 板块二 -->
            <div>
              <div class="flex items-center gap-2 mb-4">
                <span class="w-1 h-5 bg-green-500 rounded-full inline-block"></span>
                <h3 class="text-sm font-bold text-gray-700">板块二：参考示例</h3>
              </div>
              <template v-if="fulltext">
                <div v-for="(example, index) in fulltextExamples" :key="example.topic" :class="{ 'mb-5': index < fulltextExamples.length - 1 }">
                  <div class="bg-gray-50 rounded-lg px-4 py-2 mb-3 border-l-4" :class="index === 0 ? 'border-blue-400' : 'border-green-400'">
                    <p class="text-xs font-semibold text-gray-700">示例 {{ index + 1 }}</p>
                    <p class="text-xs text-gray-500 mt-0.5">{{ example.topic }}</p>
                  </div>
                  <ol class="space-y-1.5 pl-1">
                    <li v-for="(criterion, number) in example.criteria" :key="criterion.text" class="flex gap-2 text-xs text-gray-600">
                      <span class="font-bold text-gray-400 flex-shrink-0">{{ number + 1 }}.</span>
                      <span>{{ criterion.text }}<span class="ml-1 px-1.5 py-0.5 rounded text-[10px] whitespace-nowrap" :class="dimensionClasses[criterion.dimension]">{{ criterion.dimension }}</span></span>
                    </li>
                  </ol>
                </div>
              </template>
              <template v-else>
              <!-- 示例1 -->
              <div class="mb-5">
                <div class="bg-gray-50 rounded-lg px-4 py-2 mb-3 border-l-4 border-blue-400">
                  <p class="text-xs font-semibold text-gray-700">示例 1</p>
                  <p class="text-xs text-gray-500 mt-0.5">食管癌化疗后骨髓抑制影响因素 meta 分析</p>
                </div>
                <ol class="space-y-1.5 pl-1">
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">1.</span><span>无法获取摘要</span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">2.</span><span>会议摘要、评论、社论及学位论文、病例报告、致编辑的信件以及观点类文章</span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">3.</span><span>非中、英文发表的文献</span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">4.</span><span>非人体研究</span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">5.</span><span>研究类型为非原始研究（如综述研究等）<span class="ml-1 px-1.5 py-0.5 bg-amber-100 text-amber-600 rounded text-[10px]">研究类型</span></span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">6.</span><span>患者未患有食道癌且未使用化学治疗<span class="ml-1 px-1.5 py-0.5 bg-blue-100 text-blue-600 rounded text-[10px]">研究对象</span></span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">7.</span><span>未报告患者血象或未对骨髓抑制情况进行研究<span class="ml-1 px-1.5 py-0.5 bg-green-100 text-green-600 rounded text-[10px]">结局指标</span></span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">8.</span><span>未提到影响食道癌患者化疗后骨髓抑制情况的因素<span class="ml-1 px-1.5 py-0.5 bg-purple-100 text-purple-600 rounded text-[10px]">干预/暴露</span></span></li>
                </ol>
              </div>
              <!-- 示例2 -->
              <div>
                <div class="bg-gray-50 rounded-lg px-4 py-2 mb-3 border-l-4 border-green-400">
                  <p class="text-xs font-semibold text-gray-700">示例 2</p>
                  <p class="text-xs text-gray-500 mt-0.5">健康生活方式干预（饮食、运动、心理等）控制体重的研究</p>
                </div>
                <ol class="space-y-1.5 pl-1">
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">1.</span><span>无法获取摘要</span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">2.</span><span>会议摘要、评论、社论及学位论文、病例报告、致编辑的信件以及观点类文章</span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">3.</span><span>非英文文献</span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">4.</span><span>非随机对照研究<span class="ml-1 px-1.5 py-0.5 bg-amber-100 text-amber-600 rounded text-[10px]">研究类型</span></span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">5.</span><span>研究对象非青少年（10–19 岁之间）<span class="ml-1 px-1.5 py-0.5 bg-blue-100 text-blue-600 rounded text-[10px]">研究对象</span></span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">6.</span><span>未进行减重干预<span class="ml-1 px-1.5 py-0.5 bg-purple-100 text-purple-600 rounded text-[10px]">干预/暴露</span></span></li>
                  <li class="flex gap-2 text-xs text-gray-600"><span class="font-bold text-gray-400 flex-shrink-0">7.</span><span>未用体重率、体脂率等指标对减重效果进行评估<span class="ml-1 px-1.5 py-0.5 bg-green-100 text-green-600 rounded text-[10px]">结局指标</span></span></li>
                </ol>
              </div>
              </template>
            </div>
            <template v-if="fulltext">
              <hr class="border-gray-100">
              <div>
                <div class="flex items-center gap-2 mb-3">
                  <span class="w-1 h-5 bg-amber-500 rounded-full inline-block"></span>
                  <h3 class="text-sm font-bold text-gray-700">板块三：撰写要点</h3>
                </div>
                <ul class="space-y-2 text-xs text-gray-500 leading-relaxed list-disc pl-4">
                  <li>示例沿用初筛的研究主题，聚焦全文才能确认的人群、实际干预、结局及可提取数据；请按自己的研究方案调整。</li>
                  <li>每条都是“成立即排除”的条件。背景或参考文献中提到某个关键词，不代表本研究实际包含该内容。</li>
                  <li>“未报告”需核查全文及相关补充材料；证据片段不足时应待定并人工核对。不要把未报告与当前没有看到混为一谈。</li>
                </ul>
              </div>
            </template>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
<script setup>
defineProps({ modelValue: Boolean, fulltext: Boolean })
defineEmits(['update:modelValue'])
const dimensionClasses = {
  '研究对象': 'bg-blue-100 text-blue-600',
  '干预/暴露': 'bg-purple-100 text-purple-600',
  '结局指标': 'bg-green-100 text-green-600',
  '数据提取': 'bg-amber-100 text-amber-600',
}
const fulltextExamples = [
  {
    topic: '食管癌化疗后骨髓抑制影响因素 meta 分析',
    criteria: [
      { text: '研究对象不是接受化学治疗的食管癌患者', dimension: '研究对象' },
      { text: '混合癌种研究中，未单独报告食管癌化疗患者的数据', dimension: '数据提取' },
      { text: '未报告化疗后骨髓抑制的发生情况或严重程度', dimension: '结局指标' },
      { text: '未分析与化疗后骨髓抑制相关的影响因素', dimension: '干预/暴露' },
      { text: '未报告影响因素与骨髓抑制的关联结果，且无法根据原始数据计算', dimension: '数据提取' },
    ],
  },
  {
    topic: '健康生活方式干预（饮食、运动、心理等）控制体重的研究',
    criteria: [
      { text: '研究对象不属于10–19岁青少年，且无法单独提取该年龄组的数据', dimension: '研究对象' },
      { text: '干预措施不包含饮食、运动或心理等生活方式干预', dimension: '干预/暴露' },
      { text: '生活方式干预与药物或手术联合实施，且无法单独评价生活方式干预的效果', dimension: '干预/暴露' },
      { text: '未报告体重、BMI或体脂率等体重控制相关结局', dimension: '结局指标' },
      { text: '未提供干预前后或组间比较的结局数据，且无法根据全文及补充材料计算', dimension: '数据提取' },
    ],
  },
]
</script>
<style scoped>
.criteria-guide-drawer { width:min(448px, 100vw); }
.drawer-enter-active,
.drawer-leave-active {
  transition: transform 0.28s cubic-bezier(0.4, 0, 0.2, 1);
}
.drawer-enter-from,
.drawer-leave-to {
  transform: translateX(100%);
}
</style>
