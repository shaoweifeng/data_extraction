"""Explicitly publish/delist a tiny payment product on the target deployment."""
from decimal import Decimal
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from core.models_billing import AddonProduct, AddonProductVersion

PRODUCT_CODE = 'ALIPAY_PAYMENT_TEST'
VERSION = 'alipay-payment-test-0.01-v1'


class Command(BaseCommand):
    help = '上架支付宝 0.01 元 / 1 积分测试商品；--disable 下架，保留历史记录。'

    def add_arguments(self, parser):
        parser.add_argument('--disable', action='store_true', help='仅下架该测试商品，不删除订单或积分记录')

    @transaction.atomic
    def handle(self, *args, **options):
        if options['disable']:
            count = AddonProduct.objects.filter(code=PRODUCT_CODE).update(is_active=False)
            self.stdout.write(self.style.SUCCESS(f'测试商品已下架（匹配 {count} 条），订单和到账记录保留。'))
            return
        product, _ = AddonProduct.objects.get_or_create(code=PRODUCT_CODE, defaults={
            'name': '支付宝支付测试（1积分）', 'kind': 'TRIAL', 'is_active': False, 'sort_order': 0,
        })
        product = AddonProduct.objects.select_for_update().get(pk=product.pk)
        if product.kind != 'TRIAL':
            raise CommandError('测试商品编码已被其他类型占用，未进行修改。')
        version, _ = AddonProductVersion.objects.get_or_create(version=VERSION, defaults={
            'product': product, 'status': 'published', 'kind': 'TRIAL',
            'reference_price_cny': Decimal('0.01'), 'credits': 1, 'target_slots': 0,
            'valid_months': 1, 'requires_subscription': False,
        })
        if (version.product_id != product.pk or version.status != 'published' or version.kind != 'TRIAL'
                or version.reference_price_cny != Decimal('0.01') or version.credits != 1
                or version.target_slots != 0 or version.valid_months != 1 or version.requires_subscription):
            raise CommandError('已有测试商品版本与 0.01 元 / 1 积分配置不一致，未覆盖历史版本。')
        version.full_clean()
        product.is_active = True
        product.save(update_fields=['is_active'])
        self.stdout.write(self.style.SUCCESS('已上架：支付宝支付测试（1积分），售价 ¥0.01，无需订阅，积分有效 1 个月。'))
        self.stdout.write('普通账号进入“积分商城 → 积分补充”刷新查看。正式环境会真实支付 0.01 元，测试后请执行 --disable。')
