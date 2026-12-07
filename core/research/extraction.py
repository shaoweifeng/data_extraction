"""Evidence-linked extraction; numeric candidates are never auto-confirmed."""
import hashlib
import json
import math
import re

from django.db import transaction
from django.utils import timezone

from core.fulltext.models import FulltextAsset
from .errors import ResearchError
from .models import ExtractedEffect

CONTEXT_FIELDS = ('study_id', 'cohort_id', 'outcome', 'timepoint', 'contrast', 'adjustment', 'effect_type')
PATTERN = re.compile(
    r'\b(RR|OR|HR)\s*(?:=|:|of)?\s*(\d+(?:\.\d+)?)\s*[,;(\[]?\s*'
    r'(?:95\s*%\s*(?:CI|confidence interval)\s*[:=,;(\[]?\s*)'
    r'(\d+(?:\.\d+)?)\s*(?:[-–—,]|to)\s*(\d+(?:\.\d+)?)', re.I)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def number(value, field):
    if isinstance(value, bool):
        raise ResearchError(f'{field} 必须是有限数值。')
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ResearchError(f'{field} 必须是有限数值。')
    if not math.isfinite(result):
        raise ResearchError(f'{field} 必须是有限数值。')
    return result


def validate_data(effect_type, raw):
    if effect_type not in ('RR', 'OR', 'HR', 'MD', 'SMD') or not isinstance(raw, dict):
        raise ResearchError('效应量支持 RR、OR、HR、MD、SMD，data 必须是对象。')
    kind = raw.get('kind', 'estimate')
    if kind == 'estimate':
        data = {k: number(raw.get(k), k) for k in ('estimate', 'ci_lower', 'ci_upper')}
        if not data['ci_lower'] < data['estimate'] < data['ci_upper']:
            raise ResearchError('置信区间下限必须小于点估计，且点估计必须小于上限。')
        ratio = effect_type in ('RR', 'OR', 'HR')
        if ratio and data['ci_lower'] <= 0:
            raise ResearchError('比值效应及置信区间必须大于 0。')
        values = [math.log(data[k]) if ratio else data[k] for k in ('estimate', 'ci_lower', 'ci_upper')]
        if abs(values[0] - (values[1]+values[2])/2) > max(0.03, (values[2]-values[1])*0.05):
            raise ResearchError('效应量与区间在分析尺度上不对称，请核对原文；当前仅支持正态近似的 95% CI。')
    elif kind == 'binary' and effect_type in ('RR', 'OR'):
        data = {k: number(raw.get(k), k) for k in ('events_t', 'total_t', 'events_c', 'total_c')}
        if any(v != int(v) or v < 0 for v in data.values()):
            raise ResearchError('事件数与样本量必须是非负整数。')
        for arm in ('t', 'c'):
            if data['total_'+arm] <= 0 or data['events_'+arm] > data['total_'+arm]:
                raise ResearchError('样本量必须大于 0，事件数不能超过样本量。')
        if (data['events_t'] == data['events_c'] == 0 or
            data['events_t'] == data['total_t'] and data['events_c'] == data['total_c']):
            raise ResearchError('双零事件或双全事件研究需单独制定处理方案，当前不进入常规比值合并。')
    elif kind == 'continuous' and effect_type in ('MD', 'SMD'):
        data = {k: number(raw.get(k), k) for k in ('mean_t', 'sd_t', 'n_t', 'mean_c', 'sd_c', 'n_c')}
        if any(data['sd_'+a] <= 0 or data['n_'+a] < 2 or data['n_'+a] != int(data['n_'+a]) for a in ('t', 'c')):
            raise ResearchError('标准差须大于 0，每组样本量须为至少 2 的整数。')
    else:
        raise ResearchError('数据结构与效应量不匹配。')
    return {'kind': kind, **data}


def page_text(asset, page):
    import fitz
    if asset.size_bytes > 50_000_000:
        raise ResearchError('当前提取入口仅处理 50 MB 以内 PDF。')
    with asset.raw_file.open('rb') as stream:
        raw = stream.read(50_000_001)
    if len(raw) > 50_000_000 or hashlib.sha256(raw).hexdigest() != asset.sha256:
        raise ResearchError('全文内容与资产哈希不符，请重新上传。', status=409)
    try:
        with fitz.open(stream=raw, filetype='pdf') as document:
            if not 1 <= page <= len(document):
                raise ResearchError('页码超出全文范围。')
            return document[page-1].get_text()[:100_000]
    except (RuntimeError, ValueError) as exc:
        raise ResearchError('无法读取 PDF；扫描件需要先完成 OCR。') from exc


def candidates(asset, page):
    text = page_text(asset, page)
    rows = []
    for match in PATTERN.finditer(text):
        effect_type, estimate, lower, upper = match.groups()
        try:
            data = validate_data(effect_type.upper(), dict(kind='estimate', estimate=estimate, ci_lower=lower, ci_upper=upper))
        except ResearchError:
            continue
        rows.append({'effect_type': effect_type.upper(), 'data': data, 'source': {
            'asset_id': asset.pk, 'sha256': asset.sha256, 'document': asset.original_filename,
            'page': page, 'quote': match.group(0), 'verification': 'candidate_only'}})
    return {'text': text, 'candidates': rows[:100], 'scanned_page': page,
            'notice': '仅识别显式 RR/OR/HR 与 95% CI；候选不代表结局、时间点或研究归属已核实。'}


def normalized(text):
    return ' '.join(text.split())


def source_for(project, raw):
    if not isinstance(raw, dict):
        raise ResearchError('source 必须是对象。')
    document, location, quote = (str(raw.get(k, '')).strip() for k in ('document', 'location', 'quote'))
    if len(quote) < 8 or len(quote) > 5000:
        raise ResearchError('请提供 8–5000 字符的原文证据。')
    if raw.get('asset_id'):
        if type(raw['asset_id']) is not int or raw['asset_id'] <= 0:
            raise ResearchError('全文资产标识必须是正整数。')
        asset = FulltextAsset.objects.filter(project=project, pk=raw['asset_id'], status='ready').first()
        if not asset:
            raise ResearchError('全文不存在、不属于当前项目或尚未就绪。')
        page = raw.get('page')
        if isinstance(page, bool) or not isinstance(page, int):
            raise ResearchError('全文页码必须是整数。')
        if normalized(quote) not in normalized(page_text(asset, page)):
            raise ResearchError('证据文字未在指定 PDF 页找到，请核对原文。')
        return {'asset_id': asset.pk, 'sha256': asset.sha256, 'document': asset.original_filename,
                'page': page, 'location': f'page {page}', 'quote': quote, 'verification': 'local_text_match'}
    if not document or not re.search(r'(?i)(page|p\.|table|figure|页|表)\s*\w+', location):
        raise ResearchError('手工提取必须填写文献来源及页码/表格位置。')
    return {'document': document[:500], 'location': location[:200], 'quote': quote,
            'verification': 'user_attested_not_machine_verified'}


def snapshot(row):
    return {'id': row.pk, 'version': row.version, **{k: getattr(row, k) for k in CONTEXT_FIELDS},
            'data': row.data, 'source': row.source, 'status': row.status}


@transaction.atomic
def save_effect(project, user, payload, row_id=None):
    from core.models import Project
    # Serializes analysis snapshots and extraction edits for the same project.
    Project.objects.select_for_update().get(pk=project.pk)
    fields = {}
    for key in CONTEXT_FIELDS:
        value = payload.get(key, 'unadjusted' if key == 'adjustment' else '')
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > (100 if key in ('timepoint', 'adjustment') else 200):
            raise ResearchError(f'请填写有效的 {key}。')
        fields[key] = value.strip()
    data = validate_data(fields['effect_type'], payload.get('data'))
    source = source_for(project, payload.get('source'))
    status = payload.get('status', 'draft')
    if status not in ('draft', 'confirmed', 'excluded'):
        raise ResearchError('提取状态无效。')
    if status == 'confirmed' and payload.get('review_confirmed') is not True:
        raise ResearchError('请明确确认已核对原文、单位、结局、方向与时间点。')
    if row_id:
        row = ExtractedEffect.objects.select_for_update().get(project=project, pk=row_id)
        if payload.get('expected_version') != row.version:
            raise ResearchError('数据已被修改，请刷新后重试。', status=409)
        history = [*row.history, {'snapshot': snapshot(row), 'replaced_by': user.pk,
                                'replaced_at': timezone.now().isoformat()}]
        row.version += 1
        row.history = history
    else:
        if ExtractedEffect.objects.filter(project=project).count() >= 10000:
            raise ResearchError('单项目提取记录上限为 10000。', status=413)
        row = ExtractedEffect(project=project)
    for key, value in fields.items():
        setattr(row, key, value)
    row.data, row.source, row.status = data, {**source, 'reviewed_by': user.pk,
        'reviewed_at': timezone.now().isoformat()}, status
    row.save()
    return row
