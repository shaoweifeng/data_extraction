"""Publish the catalog with Doubao Pro without changing existing task snapshots."""
from django.db import migrations


PREVIOUS = 'credit-v2-2026-12-14-r1'
VERSION = 'credit-v2-2026-12-15-r1'


def publish(apps, schema_editor):
    rates = apps.get_model('core', 'ModelBillingRate').objects.using(schema_editor.connection.alias)
    previous = rates.filter(version=PREVIOUS, status='published')
    if previous.count() != 14:
        raise RuntimeError('上一版费率不完整，请核对 0066 迁移及模型费率表。')
    for row in previous.values():
        row.pop('id')
        row.pop('created_at')
        key = row.pop('rate_key').replace(PREVIOUS, VERSION, 1)
        row['version'] = VERSION
        rates.get_or_create(rate_key=key, defaults=row)
    rates.get_or_create(rate_key=f'{VERSION}:doubao-seed-2-1-pro:all', defaults=dict(
        version=VERSION, status='published', provider='doubao', region='cn-beijing',
        model_id='doubao-seed-2-1-pro', provider_model='doubao-seed-2-1-pro-260915',
        service_tier='standard', context_max_tokens=1048576,
        input_cny_per_million='6', output_cny_per_million='30',
        cache_read_cny_per_million='1.2', cache_write_cny_per_million='6',
        source_url='https://console.volcengine.com/ark/region:cn-beijing/docs/model-pricing',
        notes='方舟按量实时推理，非音频输入，0～1024K。',
    ))


class Migration(migrations.Migration):
    dependencies = [('core', '0066_publish_model_rates_december')]
    operations = [migrations.RunPython(publish, migrations.RunPython.noop)]
