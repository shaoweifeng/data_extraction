from io import StringIO
from decimal import Decimal
from django.core.management import call_command, CommandError
from django.test import TestCase
from core.models_billing import AddonProduct, AddonProductVersion
from core.management.commands.payment_test_product import PRODUCT_CODE, VERSION


class PaymentTestProductTests(TestCase):
    def run_command(self, *args):
        call_command('payment_test_product', *args, stdout=StringIO())

    def test_repeat_publish_and_disable_preserve_immutable_version(self):
        self.run_command()
        self.run_command()
        product = AddonProduct.objects.get(code=PRODUCT_CODE)
        version = AddonProductVersion.objects.get(version=VERSION)
        self.assertTrue(product.is_active)
        self.assertEqual(version.reference_price_cny, Decimal('0.01'))
        self.assertEqual(version.credits, 1)
        self.assertFalse(version.requires_subscription)
        self.run_command('--disable')
        product.refresh_from_db()
        self.assertFalse(product.is_active)
        self.assertTrue(AddonProductVersion.objects.filter(pk=version.pk).exists())
        self.run_command()
        self.assertEqual(AddonProductVersion.objects.filter(version=VERSION).count(), 1)
        self.assertTrue(AddonProduct.objects.get(pk=product.pk).is_active)

    def test_disable_does_not_create_a_product(self):
        self.run_command('--disable')
        self.assertFalse(AddonProduct.objects.filter(code=PRODUCT_CODE).exists())

    def test_conflicting_price_is_not_silently_republished(self):
        self.run_command()
        self.run_command('--disable')
        AddonProductVersion.objects.filter(version=VERSION).update(reference_price_cny=Decimal('1.00'))
        with self.assertRaises(CommandError):
            self.run_command()
        self.assertFalse(AddonProduct.objects.get(code=PRODUCT_CODE).is_active)
        self.assertEqual(AddonProductVersion.objects.get(version=VERSION).reference_price_cny, Decimal('1.00'))
