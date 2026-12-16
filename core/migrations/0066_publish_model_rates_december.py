"""Append standard CNY rates. Never modify the rates used by existing tasks."""
from django.db import migrations


VERSION = 'credit-v2-2026-12-14-r1'
PREVIOUS = 'credit-v2-2026-10-14-r2'
GLM = 'https://docs.bigmodel.cn/cn/guide/start/pricing'
KIMI = 'https://platform.kimi.com/'
QWEN = 'https://help.aliyun.com/zh/model-studio/model-pricing'


def publish(apps, schema_editor):
    rates = apps.get_model('core', 'ModelBillingRate').objects.using(schema_editor.connection.alias)
    previous = rates.filter(version=PREVIOUS, status='published')
    if previous.count() != 9:
        raise RuntimeError('上一版正式模型费率不完整，请核对 0042 迁移和费率表。')
    for row in previous.values():
        row.pop('id')
        row.pop('created_at')
        key = row.pop('rate_key').replace(PREVIOUS, VERSION, 1)
        row['version'] = VERSION
        if row['model_id'] == 'doubao-seed-2-1-turbo':
            row.update(cache_read_cny_per_million='0.60',
                       source_url='https://docs.volcengine.com/docs/ark/model-pricing',
                       notes='按量实时推理，非音频缓存命中价。')
        rates.get_or_create(rate_key=key, defaults=row)

    # Per million tokens: ordinary input, output, cache read, cache write.
    additions = [
        ('qwen', 'cn-beijing', 'qwen3-8-flash', 'qwen3.8-flash', '0.8', '2.7', '0.1', '1.25', QWEN),
        ('qwen', 'cn-beijing', 'qwen4-max', 'qwen4-max', '10', '30', '0.5', '12.5', QWEN),
        ('glm', 'cn', 'glm-5-3-flash', 'glm-5.3-flash', '0.8', '2.8', '0.23', '0.8', GLM),
        ('glm', 'cn', 'glm-5-4', 'glm-5.4', '8', '28', '2', '8', GLM),
        ('kimi', 'cn', 'kimi-k3-1-pro', 'kimi-k3.1-pro', '13', '68', '1.3', '13', KIMI),
    ]
    for provider, region, model_id, model, ordinary, output, read, write, source in additions:
        rates.get_or_create(rate_key=f'{VERSION}:{model_id}:all', defaults=dict(
            version=VERSION, status='published', provider=provider, region=region,
            model_id=model_id, provider_model=model, service_tier='standard',
            input_cny_per_million=ordinary, output_cny_per_million=output,
            cache_read_cny_per_million=read, cache_write_cny_per_million=write,
            source_url=source, notes='中国大陆标准实时文本价，按默认缓存期限计费，不含限时折扣。',
        ))


class Migration(migrations.Migration):
    dependencies = [('core', '0065_rescreen_mixed_imports')]
    operations = [migrations.RunPython(publish, migrations.RunPython.noop)]
