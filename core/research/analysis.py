import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from django.conf import settings
from django.db import transaction
from .errors import ResearchError
from .extraction import digest, snapshot, validate_data
from .models import ExtractedEffect, MetaAnalysisRun


@transaction.atomic
def prepare_analysis(project, user, payload):
    from core.models import Project
    Project.objects.select_for_update().get(pk=project.pk)
    ids = payload.get('effect_ids')
    if (not isinstance(ids, list) or not 2 <= len(ids) <= 200 or
        any(type(i) is not int or i <= 0 for i in ids) or len(set(ids)) != len(ids)):
        raise ResearchError('请选择 2–200 条不同的已确认提取记录。')
    rows = list(ExtractedEffect.objects.filter(project=project, pk__in=ids).order_by('pk'))
    if len(rows) != len(ids) or any(r.status != 'confirmed' for r in rows):
        raise ResearchError('所选记录不存在、不属于该项目或尚未确认。')
    for key in ('effect_type', 'outcome', 'timepoint', 'contrast', 'adjustment'):
        if len({getattr(r, key) for r in rows}) != 1:
            raise ResearchError(f'不能合并不一致的 {key}；请拆分分析。')
    for key in ('study_id', 'cohort_id'):
        if len({getattr(r, key).strip().casefold() for r in rows}) != len(rows):
            raise ResearchError('发现重复研究或队列，请处理多臂、重复报告及相关效应后再合并。')
    for row in rows:
        validate_data(row.effect_type, row.data)
        # Recheck evidence file identity; text matching is not clinical validation.
        if row.source.get('asset_id'):
            from core.fulltext.models import FulltextAsset
            asset = FulltextAsset.objects.filter(project=project, pk=row.source['asset_id'], status='ready').first()
            if not asset or asset.sha256 != row.source.get('sha256'):
                raise ResearchError('全文资产已变化或不可用，请重新审核提取值。', status=409)
    cfg = {'effect_type': rows[0].effect_type, 'model': payload.get('model', 'REML'),
           'test': payload.get('test', 'knha'), 'zero_policy': payload.get('zero_policy', 'reject'),
           'confidence_level': 0.95, 'smd_variance': 'metafor_default_LS'}
    if cfg['model'] not in ('FE', 'REML', 'DL') or cfg['test'] not in ('z', 'knha'):
        raise ResearchError('模型支持 FE/REML/DL，推断方法支持 z/knha。')
    if cfg['model'] == 'FE' and cfg['test'] != 'z':
        raise ResearchError('固定效应模型请选择 z 推断。')
    if cfg['zero_policy'] not in ('reject', 'half_only0'):
        raise ResearchError('零事件策略无效。')
    if payload.get('plan_confirmed') is not True:
        raise ResearchError('请确认合并集合、效应方向、模型和零事件处理方案。')
    saved = [snapshot(row) for row in rows]
    return MetaAnalysisRun.objects.create(project=project, created_by=user, config=cfg,
        input_snapshot=saved, input_sha256=digest(saved))


def execute_analysis(run):
    script = Path(__file__).with_name('pairwise.R')
    binary = getattr(settings, 'META_RSCRIPT', '') or os.environ.get('META_RSCRIPT') or shutil.which('Rscript')
    if not binary:
        raise ResearchError('未找到 Rscript。请配置 META_RSCRIPT，并安装 metafor、jsonlite。')
    with tempfile.TemporaryDirectory(prefix='meta-analysis-') as folder:
        work = Path(folder)
        inputs = {'config': run.config, 'rows': run.input_snapshot}
        raw = json.dumps(inputs, ensure_ascii=False, allow_nan=False)
        (work/'input.json').write_text(raw, encoding='utf-8')
        try:
            process = subprocess.run([binary, '--vanilla', str(script), str(work/'input.json'), str(work)],
                capture_output=True, text=True, timeout=120, env={**os.environ, 'OMP_NUM_THREADS': '1'})
        except subprocess.TimeoutExpired as exc:
            raise ResearchError('分析超过 120 秒，任务已终止。请检查数据或缩小合成集合。') from exc
        if process.returncode:
            raise ResearchError('R 分析失败，请核对数据、零事件策略和统计环境。详情：' + process.stderr[-1200:])
        result = json.loads((work/'result.json').read_text())
        result.update({'forest_png_base64': base64.b64encode((work/'forest.png').read_bytes()).decode(),
            'input_sha256': run.input_sha256, 'script_sha256': hashlib.sha256(script.read_bytes()).hexdigest(),
            'script': script.read_text(), 'schema_version': 'pairwise-v1', 'config': run.config})
        return result


def is_stale(run):
    ids = [r['id'] for r in run.input_snapshot]
    current = [snapshot(r) for r in ExtractedEffect.objects.filter(project=run.project, pk__in=ids).order_by('pk')]
    return digest(current) != run.input_sha256
