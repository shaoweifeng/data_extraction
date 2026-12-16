"""Publish new prices without changing existing orders or entitlements."""
from django.db import migrations


def publish_prices(apps, schema_editor):
    versions = apps.get_model('core', 'PlanPriceVersion').objects.using(schema_editor.connection.alias)
    for code, price in [('LITE', 299), ('PLUS', 499), ('PRO', 799)]:
        previous = versions.get(plan__code=code, version='personal-v2-2026-12-16')
        versions.create(
            plan_id=previous.plan_id, version='personal-v3-2026-12-16',
            status=previous.status, is_listed=previous.is_listed,
            monthly_price_cny=price, valid_months=previous.valid_months,
            included_credits=previous.included_credits, ai_call_slots=previous.ai_call_slots,
            project_limit=previous.project_limit, storage_limit_mb=previous.storage_limit_mb,
            effective_from=previous.effective_from, effective_until=previous.effective_until,
        )
        versions.filter(pk=previous.pk).update(is_listed=False)


class Migration(migrations.Migration):
    dependencies = [('core', '0069_publish_storage_catalog')]
    operations = [migrations.RunPython(publish_prices)]
