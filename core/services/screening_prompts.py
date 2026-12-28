"""Administrator-managed default prompts shared by screening entry points."""

from pathlib import Path

from django.conf import settings


def builtin_prompt(stage):
    if stage == 'rescreen':
        from core.rescreening.services.ai_protocol import PROMPT
        return PROMPT
    path = Path(settings.BASE_DIR) / 'core/resources/prompts/prompt1.txt'
    if path.exists():
        return path.read_text(encoding='utf-8')
    return (
        '你是文献筛选助手，按排除标准筛选，返回严格 JSON 数组：'
        '[{"exclusion_reason":"","number_exclusion_reason":"","include_or_not":"yes"}]\n'
        '<exclusion_criteria>{screening_criteria}</exclusion_criteria>\n'
        '<literature_record>{literature_record}</literature_record>'
    )


def default_prompt(stage):
    from core.models import ScreeningPromptSetting
    override = ScreeningPromptSetting.objects.filter(stage=stage, enabled=True).first()
    return override.template if override else builtin_prompt(stage)
