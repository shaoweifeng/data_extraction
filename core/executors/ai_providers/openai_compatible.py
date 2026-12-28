"""
OpenAI 兼容接口 Provider

参考 xxc/develop 分支 structural_screening/02_screening_ai/screener.py 实现。
使用 OpenAI 兼容接口（/v1/chat/completions），可切换任何兼容格式的模型。

连接参数由模型配置表提供，执行时不回退到其他厂商的凭据或接口。
"""

import json
import logging
import re
import requests
from typing import List, Dict, Optional

from core.screening.abstracts import first_abstract
from core.services.ai_models_config import AI_TIMEOUT
from core.ai.usage_schema import normalize_provider_usage
from .base import BaseAIProvider, ScreeningResult

logger = logging.getLogger(__name__)


class OpenAICompatibleProvider(BaseAIProvider):
    """
    OpenAI 兼容接口 Provider（OpenAI 兼容格式）

    将来扩展其他模型时，只需新建类继承 BaseAIProvider 并实现 screen_single()。
    """

    def _setup(self):
        # A missing provider key must never send another vendor's credential.
        self.api_key = self.config.get("api_key") or ""
        self.base_url = self.config["api_url"].rstrip("/")
        self.model = self.config["model"]
        self.provider_id = self.config.get("provider", "")
        self.platform_model_id = self.config.get("id") or self.model
        self.region = self.config.get("region", "")
        self.service_tier = self.config.get("service_tier", "standard")
        self.timeout = int(self.config.get("timeout") or AI_TIMEOUT)
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        # 是否为推理模型（思维链模型）：完全依赖配置文件中的 is_reasoning 字段。
        # 不再用模型名关键词猜测，避免误判非 DeepSeek 的 flash/think 命名模型。
        self.is_reasoning: bool = bool(self.config.get("is_reasoning", False))
        # 初筛默认关闭深度思考；只有任务配置显式传入 true 才开启。
        self.thinking_enabled: bool = self.config.get("thinking_enabled") is True

    @property
    def name(self) -> str:
        return f"openai_compatible/{self.model}"

    def screen_single(self, entry: Dict, criteria: List[str], prompt_template: str) -> ScreeningResult:
        """
        对单篇文献调用 DeepSeek API 执行筛选

        Args:
            entry: 文献信息字典
            criteria: 纳排标准列表（每条一个字符串）
            prompt_template: prompt 模板，含 {screening_criteria} 和
                {literature_record} 占位符

        Returns:
            ScreeningResult（含 token_usage 字段）
        """
        title = entry.get("title", "Unknown")

        # 使用标准化 JSON 注入当前单篇文献。只发送白名单字段，避免把来源格式
        # 或完整原始元数据耦合到 Provider。摘要显式传 null，其余空字段省略。
        literature_record = self._literature_record_json(entry)
        criteria_text = "\n".join(
            f"{i+1}. {c}" for i, c in enumerate(criteria)
        )
        full_prompt = self._render_screening_prompt(
            prompt_template,
            screening_criteria=criteria_text,
            literature_record=literature_record,
        )

        # 调用 API，同时获取 token 用量
        raw_response, token_usage = self.generate_text(full_prompt)
        if raw_response is None:
            return ScreeningResult(
                title=title,
                decision="error",
                model=self.name,
                error="API 调用失败，返回为空",
                token_usage=token_usage,
            )

        # 解析 JSON 响应，携带 token_usage
        result = self._parse_response(title, raw_response)
        result.token_usage = token_usage
        return result

    @staticmethod
    def _render_screening_prompt(
        template: str,
        *,
        screening_criteria: str,
        literature_record: str,
    ) -> str:
        """Expand known placeholders once without reprocessing injected data."""
        replacements = {
            "{screening_criteria}": screening_criteria,
            "{literature_record}": literature_record,
        }
        pattern = re.compile(r"\{(?:screening_criteria|literature_record)\}")
        return pattern.sub(lambda match: replacements[match.group(0)], template)

    @staticmethod
    def _literature_record_json(entry: Dict) -> str:
        """Serialize one normalized screening record for the prompt."""
        field_names = (
            "reference_id", "title", "authors", "journal",
            "publication_year", "publication_date", "publication_type",
            "language", "keywords", "volume", "issue", "pages", "doi",
            "pmid", "pmcid", "isbn", "url", "address", "source_identifier",
        )
        record = {"abstract": first_abstract(entry.get("abstract"))}
        record.update({
            field: entry[field]
            for field in field_names
            if field in entry and entry[field] not in (None, "", [], {})
        })
        if "publication_year" not in record and entry.get("year"):
            record["publication_year"] = entry["year"]
        return json.dumps(record, ensure_ascii=False, indent=2, default=str)

    def _call_api(self, full_prompt: str):
        """
        发送请求到 OpenAI 兼容接口。

        Returns:
            (content: str | None, token_usage: dict | None)
            token_usage 格式：{'prompt': int, 'completion': int, 'total': int}
            API 调用失败或模型不返回 usage 时 token_usage 为 None。
        """
        if not self.api_key:
            raise ValueError(f"{self.provider_id.upper() or 'AI'}_API_KEY 未配置，无法调用真实 AI API")

        # 截断超长内容（API 限制）
        if len(full_prompt) > 100000:
            if self.config.get('reject_prompt_truncation'):
                raise ValueError('请求正文超过 Provider 字符预算，拒绝静默截断')
            full_prompt = full_prompt[:100000] + "\n\n[内容已截断...]"

        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": full_prompt}],
            "temperature": 0.1,
            "max_tokens": int(self.config.get('max_output_tokens', 4000)),
        }
        # Callers requiring machine-readable output opt in at the API level.
        # Other AI features keep their existing request format.
        if self.config.get('response_format') is not None:
            payload['response_format'] = self.config['response_format']
        # 各厂商的 OpenAI 兼容接口使用不同扩展字段：Qwen 使用顶层布尔值，
        # DeepSeek 与豆包使用 thinking.type。初筛默认关闭，任务可显式开启。
        if self.provider_id in ("glm", "kimi"):
            # GLM-5.3 Flash / 5.4 and Kimi K3.1 Pro are reasoning-only.
            payload.pop("temperature")
            payload["reasoning_effort"] = "high" if self.thinking_enabled else "low"
            if self.provider_id == "glm":
                payload["thinking"] = {"type": "enabled"}
        elif self.is_reasoning:
            if self.provider_id == "qwen":
                payload["enable_thinking"] = self.thinking_enabled
            else:
                payload["thinking"] = {
                    "type": "enabled" if self.thinking_enabled else "disabled",
                }

        try:
            response = requests.post(
                f"{self.base_url}/chat/completions",
                headers=self.headers,
                json=payload,
                timeout=self.timeout,
            )
            if response.status_code == 200:
                body = response.json()
                msg = body["choices"][0]["message"]
                content = msg.get("content") or ""
                # Never use private reasoning as a completed screening decision.
                if body["choices"][0].get("finish_reason") == "length" and self.provider_id in ("glm", "kimi"):
                    content = ""
                # 采集并规范化用量。保留 prompt/completion/total 旧字段，
                # 同时提供逐调用 v2 明细供影子计费和后续账单复算。
                raw_usage = body.get("usage") or {}
                request_id = (
                    body.get("id")
                    or response.headers.get("x-request-id")
                    or response.headers.get("x-dashscope-request-id")
                    or ""
                )
                token_usage = normalize_provider_usage(
                    raw_usage,
                    provider=self.provider_id,
                    model_id=self.platform_model_id,
                    provider_model=body.get("model") or self.model,
                    region=self.region,
                    service_tier=body.get("service_tier") or self.service_tier,
                    provider_request_id=request_id,
                )
                if token_usage is not None and self.config.get('capture_finish_reason'):
                    token_usage['finish_reason'] = body['choices'][0].get('finish_reason')
                if not content.strip():
                    logger.warning("[%s] 未返回完整回答", self.model)
                    return None, token_usage
                return content, token_usage
            else:
                logger.error(f"[{self.model}] API 返回错误: {response.status_code} {response.text[:200]}")
                return None, None
        except requests.Timeout:
            logger.error(f"[{self.model}] 请求超时（{self.timeout}s）")
            return None, None
        except Exception as e:
            logger.error(f"[{self.model}] 请求异常: {e}")
            return None, None

    def generate_text(self, prompt: str):
        """Public raw-generation API shared by screening and quality evaluation."""
        return self._call_api(prompt)

    def _parse_response(self, title: str, raw: str) -> ScreeningResult:
        """解析 AI 返回的 JSON，生成 ScreeningResult"""
        cleaned = raw.strip()
        # 去除 ```json ... ``` 包裹
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        if cleaned.startswith("```"):
            cleaned = cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()

        try:
            parsed = json.loads(cleaned)
            # AI 返回的是列表（如 [{...}]）或对象（{...}）
            if isinstance(parsed, list) and len(parsed) > 0:
                ai = parsed[0]
            elif isinstance(parsed, dict):
                ai = parsed
            else:
                raise ValueError(f"无法识别的 JSON 格式: {type(parsed)}")

            include_or_not = ai.get("include_or_not", "no").strip().lower()
            decision = "included" if include_or_not == "yes" else "excluded"
            extracted_fields = ai.get("extracted_fields", {})
            if not isinstance(extracted_fields, dict):
                extracted_fields = {}

            return ScreeningResult(
                title=title,
                decision=decision,
                exclusion_reason=ai.get("exclusion_reason", ""),
                exclusion_criterion_no=str(ai.get("number_exclusion_reason", "")),
                model=self.name,
                raw_response=raw,
                extracted_fields=extracted_fields,
            )

        except (json.JSONDecodeError, ValueError) as e:
            logger.warning(f"[{self.model}] JSON 解析失败: {e}, 原始响应: {raw[:200]}")
            return ScreeningResult(
                title=title,
                decision="error",
                model=self.name,
                raw_response=raw,
                error=f"JSON 解析失败: {e}"
            )
