<template>
  <section class="publication-date-filter" aria-label="发表日期范围">
    <div class="date-filter-heading"><span>发表日期</span><small>{{ modelValue.from || modelValue.to ? '已限定' : '不限时间' }}</small></div>
    <div class="date-presets">
      <button v-for="preset in presets" :key="preset.key" type="button" :class="{ selected: mode === preset.key }" :aria-pressed="mode === preset.key" :disabled="disabled" @click="choose(preset.key)">{{ preset.label }}</button>
    </div>
    <div v-if="mode !== 'all'" class="date-inputs">
      <label>开始日期<input type="date" :value="modelValue.from || ''" min="1000-01-01" :max="modelValue.to || '3000-12-31'" :disabled="disabled" @input="edit('from',$event.target.value)" /></label>
      <label>结束日期<input type="date" :value="modelValue.to || ''" :min="modelValue.from || '1000-01-01'" max="3000-12-31" :disabled="disabled" @input="edit('to',$event.target.value)" /></label>
    </div>
    <p v-if="error" class="date-error" role="alert">{{ error }}</p>
    <p v-else-if="mode !== 'all'" class="date-hint">{{ modelValue.from || modelValue.to ? dateRangeLabel(modelValue) : '起止日期可只填一端，留空的一端不限。' }}</p>
  </section>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import { dateRangeLabel, normalizeDateRange, recentYears } from '../dateRange'
const props = defineProps({modelValue:{type:Object,default:()=>({})},disabled:Boolean})
const emit=defineEmits(['update:modelValue'])
const mode=ref(props.modelValue.from || props.modelValue.to ? 'custom' : 'all')
const presets=[{key:'all',label:'不限'},{key:'1',label:'近1年'},{key:'5',label:'近5年'},{key:'10',label:'近10年'},{key:'custom',label:'自定义'}]
const error=computed(()=>{try{normalizeDateRange(props.modelValue);return ''}catch(e){return e.message}})
watch(()=>props.modelValue, value=>{
  if(!Object.keys(value).length) mode.value='all'
  else if(mode.value !== 'custom') {
    const preset = ['1','5','10'].find(key=>{const dates=recentYears(Number(key));return dates.from===value.from && dates.to===value.to})
    mode.value=preset || 'custom'
  }
},{deep:true})
function choose(key){mode.value=key;if(key==='all')emit('update:modelValue',{});else if(key!=='custom')emit('update:modelValue',recentYears(Number(key)))}
function edit(key,value){mode.value='custom';emit('update:modelValue',{...props.modelValue,[key]:value})}
</script>
<style scoped>
.publication-date-filter { min-width:0; padding:12px; margin:14px 0; border:1px solid #e2e8f0; border-radius:10px; background:#f8fafc; }
.date-filter-heading { display:flex; justify-content:space-between; align-items:center; gap:10px; font-size:.8rem; font-weight:600; color:#475569; }
.date-filter-heading small { color:#94a3b8; font-weight:400; font-size:.7rem; }
.date-presets { display:flex; gap:4px; flex-wrap:nowrap; margin-top:9px; overflow-x:auto; }
.publication-date-filter .date-presets > button { flex:1 0 auto; min-width:0; margin:0; border:1px solid #e2e8f0; background:#fff; padding:5px 4px; border-radius:6px; font-size:12px; line-height:20px; white-space:nowrap; color:#64748b; cursor:pointer; }
.publication-date-filter .date-presets > button.selected { background:#eef2ff; border-color:#a5b4fc; color:#4f46e5; }
.date-inputs { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; margin-top:10px; }
.date-inputs label { display:grid; gap:5px; min-width:0; font-size:.72rem; color:#64748b; }
.date-inputs input { box-sizing:border-box; width:100%; min-width:0; padding:7px; border:1px solid #dce1ee; border-radius:7px; background:#fff; font:inherit; color:#334155; }
.date-hint,.date-error { font-size:.7rem; line-height:1.5; margin:8px 0 0; overflow-wrap:anywhere; }.date-hint{color:#94a3b8}.date-error{color:#dc2626}
@media(max-width:380px){.date-inputs{grid-template-columns:minmax(0,1fr)}}
</style>
