"""Internal redemption only; keep public purchasing disabled."""
from django.db import migrations


def publish(apps, schema_editor):
    db = schema_editor.connection.alias
    plans = apps.get_model('core', 'PlanCatalog').objects.using(db)
    versions = apps.get_model('core', 'PlanPriceVersion').objects.using(db)
    lite = versions.get(plan__code='LITE', version='personal-v4-2026-12-17')
    plan, _ = plans.get_or_create(code='LITE_TRIAL', defaults={
        'name': 'Lite 体验版', 'description': '仅限内部兑换码发放',
    })
    values = dict(status='published', is_listed=False, monthly_price_cny=99, included_credits=8000)
    for field in ('valid_months', 'ai_call_slots', 'project_limit', 'storage_limit_mb',
                  'effective_from', 'effective_until'):
        values[field] = getattr(lite, field)
    trial, _ = versions.get_or_create(plan=plan, version='lite-trial-v1', defaults=values)
    if not plan.is_active or any(getattr(trial, k) != v for k, v in values.items()):
        raise RuntimeError('体验版配置冲突，请核对已有版本。')


class Migration(migrations.Migration):
    dependencies = [('core', '0074_rescreen_reference_notes')]
    operations = [migrations.RunPython(publish, migrations.RunPython.noop)]
