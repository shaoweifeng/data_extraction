from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.signals import post_delete, pre_save, post_save
from django.dispatch import receiver
from django.db import transaction

from .storage import tutorial_storage, tutorial_upload_path
from .validators import validate_video, validate_cover


class TutorialCategory(models.Model):
    name = models.CharField('分类名称', max_length=60, unique=True)
    order = models.PositiveIntegerField('排序', default=0, help_text='数字越小越靠前。')

    class Meta:
        db_table = 'plat_tutorial_category'
        ordering = ['order', 'id']
        verbose_name = '教程分类'
        verbose_name_plural = '教程分类'

    def __str__(self):
        return self.name


class Tutorial(models.Model):
    class Feature(models.TextChoices):
        SEARCH = 'SEARCH', '文献检索'
        SCREEN = 'SCREEN_1', '文献初筛'
        RESCREEN = 'SCREEN_2', '文献复筛'
        QUALITY = 'QUALITY', '质量评价'
        EXTRACT = 'EXTRACT', '数据提取'
        META = 'META', 'Meta 分析'
        BILLING = 'BILLING', '账户与购买'

    title = models.CharField('视频标题', max_length=160)
    category = models.ForeignKey(TutorialCategory, on_delete=models.PROTECT, verbose_name='分类')
    description = models.CharField('简短说明', max_length=300, blank=True)
    feature = models.CharField('关联功能', choices=Feature.choices, max_length=16, blank=True,
                               help_text='选填；用于业务页面的教程入口。')
    video = models.FileField('视频文件', storage=tutorial_storage, upload_to=tutorial_upload_path,
                            validators=[validate_video], help_text='MP4；推荐 H.264 + AAC。不自动转码。')
    cover = models.FileField('封面图片', storage=tutorial_storage, upload_to=tutorial_upload_path,
                            validators=[validate_cover], blank=True, help_text='选填，JPG / PNG / WebP，最大 5 MB。')
    order = models.PositiveIntegerField('排序', default=0)
    published = models.BooleanField('已发布', default=False, help_text='保存草稿并预览确认后，再勾选发布。')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        db_table = 'plat_tutorial'
        ordering = ['order', '-created_at', '-id']
        verbose_name = '教学视频'
        verbose_name_plural = '教学视频'

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if self.published and (not self.video or
                (getattr(self.video, '_committed', True) and not self.video.storage.exists(self.video.name))):
            raise ValidationError({'video': '视频尚未上传成功或文件不存在，不能发布。'})


def delete_unused(name, storage):
    # Run after a successful transaction; a rollback must never remove a live file.
    if name and not Tutorial.objects.filter(models.Q(video=name) | models.Q(cover=name)).exists():
        storage.delete(name)


@receiver(pre_save, sender=Tutorial)
def replace_files(sender, instance, **kwargs):
    old = sender.objects.filter(pk=instance.pk).first() if instance.pk else None
    instance._old_tutorial_files = []
    if old:
        for attr in ('video', 'cover'):
            previous = getattr(old, attr)
            if previous and previous.name != getattr(instance, attr).name:
                instance._old_tutorial_files.append((previous.name, previous.storage))


@receiver(post_save, sender=Tutorial)
def cleanup_replaced_files(sender, instance, **kwargs):
    for name, storage in getattr(instance, '_old_tutorial_files', []):
        transaction.on_commit(lambda n=name, s=storage: delete_unused(n, s))


@receiver(post_delete, sender=Tutorial)
def remove_files(sender, instance, **kwargs):
    for attr in ('video', 'cover'):
        value = getattr(instance, attr)
        if value:
            transaction.on_commit(lambda n=value.name, s=value.storage: delete_unused(n, s))
