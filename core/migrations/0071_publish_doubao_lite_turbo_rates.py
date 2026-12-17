"""Append Lite and Turbo 2.2 rates, preserving all historical model rates."""
from django.db import migrations

PREVIOUS = 'credit-v2-2026-12-15-r1'
VERSION = 'credit-v2-2026-12-17-r1'


def publish(apps, schema_editor):
    rates = apps.get_model('core', 'ModelBillingRate').objects.using(schema_editor.connection.alias)
    previous = rates.filter(version=PREVIOUS, status='published')
    if previous.count() != 15:
        raise RuntimeError('上一版正式模型费率不完整，请核对 0067 迁移和费率表。')
    for row in previous.values():
        row.pop('id')
        row.pop('created_at')
        key = row.pop('rate_key').replace(PREVIOUS, VERSION, 1)
        row['version'] = VERSION
        rates.get_or_create(rate_key=key, defaults=row)
    for mid, model, ordinary, output, read in [
        ('doubao-seed-2-1-lite', 'doubao-seed-2-1-lite-260915', '0.80', '2.70', '0.16'),
        ('doubao-seed-2-2-turbo', 'doubao-seed-2-2-turbo-261215', '3.00', '15.00', '0.15'),
    ]:
        rates.get_or_create(rate_key=f'{VERSION}:{mid}:all', defaults=dict(
            version=VERSION, status='published', provider='doubao', region='cn-beijing',
            model_id=mid, provider_model=model, service_tier='standard',
            context_max_tokens=1048576,
            input_cny_per_million=ordinary, output_cny_per_million=output,
            cache_read_cny_per_million=read, cache_write_cny_per_million=ordinary,
            source_url='https://console.volcengine.com/ark/region:cn-beijing/docs/model-pricing',
            notes='2026-12-17 常规在线推理，非音频，0～1024K；缓存写入按普通输入处理，不使用低优或 Batch 折扣。',
        ))


class Migration(migrations.Migration):
    dependencies = [('core', '0070_reduce_plan_prices')]
    operations = [migrations.RunPython(publish, migrations.RunPython.noop)]
