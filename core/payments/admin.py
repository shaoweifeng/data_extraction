from django.contrib import admin, messages
from core.payments.models import PaymentOrder
from core.payments.services import reconcile
from core.payments.alipay import PaymentError


@admin.register(PaymentOrder)
class PaymentOrderAdmin(admin.ModelAdmin):
    list_display = ('number','user','amount','status','created_at','paid_at','fulfilled_at')
    list_filter = ('status','created_at')
    search_fields = ('number','trade_no','user__username','user__email')
    readonly_fields = tuple(field.name for field in PaymentOrder._meta.fields)
    actions = ('check_payment',)

    def has_add_permission(self, request): return False
    def has_delete_permission(self, request, obj=None): return False

    def has_change_permission(self, request, obj=None):
        # Allow authorized reconciliation actions, never a direct order edit.
        return obj is None and super().has_change_permission(request)

    @admin.action(permissions=['change'], description='向支付宝查单并重试发放已付款权益')
    def check_payment(self, request, queryset):
        for order in queryset[:20]:
            try:
                result = reconcile(order)
                self.message_user(request, f'{result.number}：{result.get_status_display()}', messages.INFO)
            except PaymentError as exc:
                self.message_user(request, f'{order.number}：{exc}', messages.ERROR)
