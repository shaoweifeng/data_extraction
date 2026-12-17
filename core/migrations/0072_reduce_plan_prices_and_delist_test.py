"""Publish lower prices and delist the payment test without altering history."""
from decimal import Decimal
from django.db import migrations

VERSION = 'personal-v4-2026-12-17'


def publish(apps, schema_editor):
    db = schema_editor.connection.alias
    versions = apps.get_model('core', 'PlanPriceVersion').objects.using(db)
    products = apps.get_model('core', 'AddonProduct').objects.using(db)
    for code, price in [('LITE', 199), ('PLUS', 399), ('PRO', 699)]:
        previous = versions.get(plan__code=code, version='personal-v3-2026-12-16')
        if previous.status != 'published' or previous.monthly_price_cny != Decimal(price + 100):
            raise RuntimeError('原套餐版本与预期不一致，请核对，未覆盖历史价格。')
        defaults = {
            'monthly_price_cny': Decimal(price), 'status': 'published', 'is_listed': True,
            **{name: getattr(previous, name) for name in (
                'valid_months', 'included_credits', 'ai_call_slots', 'project_limit',
                'storage_limit_mb', 'effective_from', 'effective_until',
            )},
        }
        current, _ = versions.get_or_create(plan_id=previous.plan_id, version=VERSION, defaults=defaults)
        if any(getattr(current, name) != value for name, value in defaults.items()):
            raise RuntimeError('新套餐版本与预期不一致，未覆盖已有配置。')
        versions.filter(pk=previous.pk).update(is_listed=False)
    products.filter(code='ALIPAY_PAYMENT_TEST').update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [('core', '0071_publish_doubao_lite_turbo_rates')]
    operations = [migrations.RunPython(publish, migrations.RunPython.noop)]
