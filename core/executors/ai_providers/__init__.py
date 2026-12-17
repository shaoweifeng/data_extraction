"""
AI Provider 抽象层

架构设计：
- BaseAIProvider: 抽象基类，定义统一接口
- OpenAICompatibleProvider: OpenAI 兼容接口实现（各厂商共用）
- 将来可扩展：ClaudeProvider 等非 OpenAI 接口的模型
"""
from .base import BaseAIProvider, ScreeningResult
from .openai_compatible import OpenAICompatibleProvider


def get_provider(name: str = None, config: dict = None,
                 thinking_enabled: bool = False) -> BaseAIProvider:
    """
    Provider 工厂函数

    Args:
        name:   sub_model id（如 "deepseek-v4-pro"）或 provider id（如 "deepseek"）
        config: 额外配置，None 时从 ai_models_config 读取对应配置
        thinking_enabled: 是否启用深度思考；默认关闭，适合结构化初筛
    """
    from core.services.ai_models_config import DEFAULT_PROVIDER, get_model_config

    if config is None:
        config = get_model_config(name or DEFAULT_PROVIDER)
        if config is None:
            raise ValueError(f"未知 AI 模型：{name}")
    config = dict(config)
    config.setdefault("thinking_enabled", thinking_enabled is True)
    # 所有厂商均兼容 OpenAI 接口，不再按 provider id 匹配，直接返回 OpenAICompatibleProvider
    return OpenAICompatibleProvider(config)


__all__ = ["BaseAIProvider", "ScreeningResult", "OpenAICompatibleProvider", "get_provider"]
