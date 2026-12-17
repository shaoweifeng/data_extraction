"""Append credit-pack prices. Issued codes and payment snapshots keep their versions."""
from decimal import Decimal
from django.db import migrations


def publish(apps, schema_editor):
    versions = apps.get_model('core', 'AddonProductVersion').objects.using(schema_editor.connection.alias)
    for code, credits, price in [
        ('TRIAL_5K', 5000, 49), ('CREDIT_10K', 10000, 79),
        ('CREDIT_50K', 50000, 299), ('CREDIT_100K', 100000, 499),
    ]:
        previous = versions.get(product__code=code, version=f'{code.lower()}-2026-10-26')
        if previous.credits != credits or previous.kind not in ('CREDIT', 'TRIAL'):
            raise RuntimeError('原积分商品权益与预期不一致，未覆盖。')
        defaults = {
            'product_id': previous.product_id,
            'status': 'published', 'reference_price_cny': Decimal(price),
            **{name: getattr(previous, name) for name in (
                'kind', 'credits', 'target_slots', 'storage_gb', 'valid_months', 'requires_subscription',
            )},
        }
        current, _ = versions.get_or_create(version=f'{code.lower()}-2026-12-17', defaults=defaults)
        if any(getattr(current, name) != value for name, value in defaults.items()):
            raise RuntimeError('新积分商品版本与预期不一致，未覆盖。')


class Migration(migrations.Migration):
    dependencies = [('core', '0072_reduce_plan_prices_and_delist_test')]
    operations = [migrations.RunPython(publish, migrations.RunPython.noop)]
