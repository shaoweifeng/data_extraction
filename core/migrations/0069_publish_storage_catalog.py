"""Keep existing subscriptions and issued codes tied to their original versions."""
from django.db import migrations


def publish(apps, schema_editor):
    db = schema_editor.connection.alias
    plans = apps.get_model('core', 'PlanPriceVersion').objects.using(db)
    products = apps.get_model('core', 'AddonProduct').objects.using(db)
    versions = apps.get_model('core', 'AddonProductVersion').objects.using(db)
    for code, count in [('LITE', 3), ('PLUS', 5), ('PRO', 10)]:
        old = plans.get(plan__code=code, version='personal-v1-2026-10-13')
        plans.create(
            plan_id=old.plan_id, version='personal-v2-2026-12-16', status=old.status,
            monthly_price_cny=old.monthly_price_cny, valid_months=old.valid_months,
            included_credits=old.included_credits, ai_call_slots=old.ai_call_slots,
            effective_from=old.effective_from, effective_until=old.effective_until,
            project_limit=count, storage_limit_mb=count * 1024, is_listed=old.is_listed,
        )
        plans.filter(pk=old.pk).update(is_listed=False)

    for gb in (1, 5, 10):
        product = products.create(
            code=f'STORAGE_{gb}G', name=f'{gb} GB 存储扩容包', kind='STORAGE',
            is_active=True, sort_order=100 + gb,
        )
        versions.create(
            product=product, version=f'storage_{gb}g-2026-12-16', status='published',
            kind='STORAGE', reference_price_cny=gb * 10, storage_gb=gb,
            valid_months=1, requires_subscription=False,
        )


class Migration(migrations.Migration):
    dependencies = [('core', '0068_storage_addons')]
    operations = [migrations.RunPython(publish)]
