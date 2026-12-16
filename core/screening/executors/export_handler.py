"""
结果归纳步骤 Handler

负责：
- 获取 ai_screen 步骤持久化的数据库结果
- 合并人工审阅（ManualReview）覆写 —— 人工决定 > AI 共识
- 按 export_type（all/included/excluded）过滤
- 生成 Excel、RIS 和 XML 文件
- 保存产物到 DataFile

多模型说明：
- 文件命名：使用所有参与模型的简称拼接，单模型保留原来的模型名
- exclusion_reason_id / exclusion_reason：
    1. 人工审阅过 → 使用 ManualReview.reason（纯文本，reason_id 置空）
    2. AI 共识排除 → 使用 number_exclusion_reason / exclusion_reason（JSON 里的合并结果）
- manual_override：ManualReview.is_override=True 时填 'yes'，否则 'no'
- extracted_fields：从数据库结果的 extracted_fields 读取
"""

from datetime import datetime
import hashlib
from pathlib import Path
import re
from typing import List, Dict, Optional

import logging
logger = logging.getLogger(__name__)

from core.executors.registry import register
from core.executors.step_handler import BaseStepHandler
from core.artifacts.types import ArtifactType


MODEL_FILENAME_TAGS = {
    'deepseek-v4-flash': 'ds-flash',
    'deepseek-v4-pro': 'ds-pro',
    'doubao-seed-2-1-turbo': 'db-turbo',
    'doubao-seed-2-1-pro': 'db-pro',
    'qwen3-7-flash': 'qw-flash',
    'qwen3-7-plus': 'qw-plus',
    'qwen3-7-max': 'qw-max',
    'qwen3-8-flash': 'qw38-flash',
    'qwen4-max': 'qw4-max',
    'glm-5-3-flash': 'glm53-flash',
    'glm-5-4': 'glm54',
    'kimi-k3-1-pro': 'kimi31-pro',
}

@register("export")
class ExportHandler(BaseStepHandler):
    """结果归纳步骤 Handler（Celery 异步执行）"""

    execution_mode = "async"

    def execute(self) -> bool:
        """
        导出流程：
        1. 获取 ai_screen 持久化的数据库结果
        2. 按 export_type 过滤
        3. 生成 Excel
        4. 同一遍遍历生成 RIS（仅 included 条目）和 XML
        5. 保存产物
        """
        self.logger.info("[步骤] 开始结果归纳...")
        export_type = self.config.get("export_type", "all")
        self.logger.info(f"[导出] 导出类型: {export_type}")

        # 1. 获取 ai_screen 步骤输出
        ai_step = self.executor.get_previous_step("ai_screen")
        if not ai_step:
            self.logger.error("[错误] 未找到 ai_screen 步骤")
            return False

        from core.screening.services.screening_run_service import current_completed_screening_run

        screening_run = current_completed_screening_run(self.project_id)
        if screening_run is None:
            self.logger.error('[错误] 当前文献集没有已完成的数据库初筛运行')
            return False
        result_file_count = screening_run.results.count()
        self.logger.info(
            f"[输入] 使用数据库初筛运行 #{screening_run.id}，共 {result_file_count} 条结果"
        )
        if result_file_count == 0:
            self.logger.warning("[警告] 没有筛选结果，将生成空报告")

        # 每批只保留少量结果、人工审阅和 XML 字段，避免 2.5 万篇文献常驻内存。
        criteria_list = self._load_criteria_list()
        self.logger.info(f"[导出] 排除标准条数: {len(criteria_list)}")

        model_ids = self._get_model_ids()
        model_suffix = self._get_model_suffix(model_ids)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        stats = {
            'total': 0,
            'included': 0,
            'excluded': 0,
            'manual_overrides': 0,
            'exported': 0,
        }
        prepared_results = self._iter_prepared_database_results(
            screening_run, export_type, stats, total_count=result_file_count,
        )

        # Excel 使用 openpyxl write-only 模式逐行写；同一遍遍历中同步追加 RIS/XML，
        # 避免为了生成其他格式重新扫描数据库和结果文件。
        from core.screening.exporters.ris import ScreeningRisExporter
        from core.screening.exporters.xml import ScreeningXmlExporter
        ris_exporter = ScreeningRisExporter(self)
        ris_path = self.workspace / f"screening_results_included_{model_suffix}_{ts}.ris"
        ris_output = None
        ris_count = 0
        if export_type != 'excluded':
            ris_output = open(ris_path, 'w', encoding='utf-8')

        xml_path = self.workspace / f"screening_results_{export_type}_{model_suffix}_{ts}.xml"
        xml_output = open(xml_path, 'w', encoding='utf-8')
        ScreeningXmlExporter.write_header(xml_output)
        xml_count = 0

        def append_stream_exports(result, xml_fields, final_decision):
            nonlocal ris_count, xml_count
            include_conflict = (
                final_decision == 'conflict'
                and self.config.get('include_conflicts_in_ris') is True
            )
            if ris_output is not None and (final_decision == 'included' or include_conflict):
                ris_exporter._write_record(ris_output, result, xml_fields)
                ris_count += 1
            if result.get('_export_include_excel', True):
                ScreeningXmlExporter.write_record(
                    xml_output, result, xml_fields, final_decision,
                )
                xml_count += 1

        try:
            excel_path = self._generate_excel(
                prepared_results,
                export_type,
                model_suffix,
                ts,
                {},
                criteria_list,
                on_record=append_stream_exports,
            )
        finally:
            if ris_output is not None:
                ris_output.close()
            ScreeningXmlExporter.write_footer(xml_output)
            xml_output.close()

        if excel_path is None:
            if ris_path.exists():
                ris_path.unlink()
            if xml_path.exists():
                xml_path.unlink()
            return False

        if ris_count == 0:
            if ris_path.exists():
                ris_path.unlink()
            ris_path = None
        else:
            self.logger.info(f"[导出] 生成 RIS: {ris_count} 条")

        self.logger.info(f"[聚合] 有效结果: {stats['total']} 个")
        self.logger.info(f"[过滤] {export_type} → {stats['exported']} 条")

        # 6. 保存产物
        scope_label = {
            'all': '所有文献',
            'included': '纳入文献',
            'excluded': '排除文献',
        }.get(export_type, export_type)
        if excel_path and excel_path.exists():
            self.save_output_file(
                excel_path, excel_path.name, f"初筛结果 Excel（{scope_label}）", "output",
                ArtifactType.SCREENING_EXPORT_XLSX,
                metadata={'export_type': export_type, 'model_ids': model_ids},
            )
        if ris_path and ris_path.exists():
            self.save_output_file(
                ris_path, ris_path.name, "初筛结果 RIS（纳入文献）", "output",
                ArtifactType.SCREENING_EXPORT_RIS,
                metadata={'export_type': 'included', 'model_ids': model_ids},
            )
        if xml_path.exists():
            self.save_output_file(
                xml_path, xml_path.name, f"初筛结果 XML（{scope_label}）", "output",
                ArtifactType.SCREENING_EXPORT_XML,
                metadata={
                    'record_count': xml_count,
                    'export_type': export_type,
                    'model_ids': model_ids,
                },
            )

        # 7. 更新步骤元数据
        self.step_obj.metadata = {
            "total_results": stats['total'],
            "included_count": stats['included'],
            "excluded_count": stats['excluded'],
            "manual_override_count": stats['manual_overrides'],
            "exported_count": stats['exported'],
            "export_formats": ["xlsx", "xml"] + (["ris"] if ris_count else []),
            "completion_time": datetime.now().isoformat(),
        }
        return True

    # ── 私有方法 ─────────────────────────────────────────────────────────

    def _get_model_ids(self) -> List[str]:
        """
        读取本次导出对应的模型 ID；任务配置优先，最近一次初筛任务兜底。
        """
        # 优先从 export 任务自带 config 中读
        model_ids: List[str] = self.config.get("ai_models") or []
        if not model_ids:
            single = self.config.get("ai_model", "")
            if single:
                model_ids = [single]

        # 其次从最近的 ai_screen 任务配置读取
        if not model_ids:
            from core.models import Task
            ai_task = Task.objects.filter(
                project=self.project_obj,
                task_type='ai_screen',
            ).order_by('-created_at').first()
            if ai_task and ai_task.config:
                model_ids = ai_task.config.get("ai_models") or []
                if not model_ids:
                    single = ai_task.config.get("ai_model", "")
                    if single:
                        model_ids = [single]

        return list(dict.fromkeys(model_ids))

    @staticmethod
    def _model_filename_tag(model_id: str) -> str:
        known = MODEL_FILENAME_TAGS.get(model_id)
        if known:
            return known

        safe = re.sub(r'[^A-Za-z0-9._-]+', '-', model_id).strip('._-') or 'model'
        if len(safe) <= 18:
            return safe
        digest = hashlib.sha256(safe.encode('utf-8')).hexdigest()[:6]
        return f'{safe[:11].rstrip("._-")}-{digest}'

    def _get_model_suffix(self, model_ids: Optional[List[str]] = None) -> str:
        """生成短且稳定的模型文件名标识；完整模型列表保存在产物元数据。"""
        model_ids = model_ids if model_ids is not None else self._get_model_ids()
        if not model_ids:
            return 'default'

        tags = [self._model_filename_tag(model_id) for model_id in model_ids]
        if len(tags) <= 3:
            return '+'.join(tags)

        canonical = '+'.join(model_ids)
        digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:8]
        return f'{len(tags)}models-{digest}'

    def _iter_prepared_database_results(
        self,
        screening_run,
        export_type: str,
        stats: Dict,
        batch_size: int = 200,
        total_count: Optional[int] = None,
    ):
        """Stream the current database run without materializing result files."""
        from core.screening.services.final_results import iter_resolved_screening_records

        for resolved in iter_resolved_screening_records(screening_run, batch_size=batch_size):
            if self.check_stop_signal():
                raise RuntimeError('用户已停止导出任务')
            result = resolved.as_payload()
            reference = resolved.reference
            manual_review = resolved.manual_review
            final_decision = resolved.final_decision
            is_included = final_decision == 'included'
            if final_decision == 'pending':
                raise RuntimeError(f'仍有待定文献，不能导出：文献 #{reference.id}')
            if (
                final_decision == 'conflict'
                and self.config.get('allow_unresolved_conflicts') is not True
            ):
                raise RuntimeError(
                    '仍有 AI 分歧文献未经人工裁定；如需继续，请勾选“允许豁免分歧文献”'
                )

            stats['total'] += 1
            stats['included' if is_included else 'excluded'] += 1
            if manual_review and manual_review.is_override:
                stats['manual_overrides'] += 1
            should_export = (
                export_type == 'all'
                or (export_type == 'included' and is_included)
                or (export_type == 'excluded' and not is_included)
            )
            result['_export_manual_review'] = manual_review
            result['_export_final_decision'] = final_decision
            result['_export_xml_fields'] = {
                'ReferenceType': reference.publication_type,
                'Title': reference.title,
                'Author': '; '.join(reference.authors or []),
                'Year': reference.publication_year,
                'Journal': reference.journal,
                'Volume': reference.volume,
                'Issue': reference.issue,
                'Page': reference.pages,
                'Date': reference.publication_date,
                'Doi': reference.doi,
                'PMID': reference.pmid,
                'PMCID': reference.pmcid,
                'ISBN': reference.isbn,
                'ISSN': reference.issn,
                'Abstract': reference.abstract,
                'URL': reference.url,
                'Address': reference.address,
                'Keywords': '; '.join(reference.keywords or []),
                'Language': reference.language,
                'Publisher': reference.publisher,
                'Database': reference.database,
                'Organization': reference.organization,
                'SourceIdentifier': reference.source_identifier,
            }
            result['_export_include_excel'] = should_export
            if should_export:
                stats['exported'] += 1
            yield result

            if total_count:
                self.logger.update_progress(stats['total'], total_count, 'refs')

    def _generate_excel(self, results, export_type: str,
                        model_suffix: str, ts: str, manual_reviews: Dict,
                        criteria_list: List[str] = None,
                        on_record=None) -> Optional[Path]:
        from core.screening.exporters.excel import ScreeningExcelExporter
        return ScreeningExcelExporter(self)._generate_excel(
            results, export_type, model_suffix, ts, manual_reviews, criteria_list,
            on_record,
        )

    def _generate_ris(self, results: List[Dict], model_suffix: str, ts: str) -> Optional[Path]:
        from core.screening.exporters.ris import ScreeningRisExporter
        return ScreeningRisExporter(self)._generate_ris(results, model_suffix, ts)

    def _load_criteria_list(self) -> List[str]:
        """从 criteria 步骤元数据中加载排除标准列表（按序），供导出时反查编号。"""
        try:
            from core.models import StageStep
            criteria_step = StageStep.objects.filter(
                stage__project_id=self.project_id,
                stage__stage_key='SCREEN_1',
                step_key='criteria',
            ).first()
            if criteria_step and criteria_step.metadata:
                criteria = criteria_step.metadata.get('criteria', [])
                if criteria:
                    return [str(c) for c in criteria]
        except Exception as e:
            logger.warning(f"[导出] 加载排除标准失败: {e}")
        return []

    def _load_extraction_field_names(self) -> List[str]:
        try:
            from core.models import StageStep
            fe_step = StageStep.objects.filter(
                stage__project_id=self.project_id,
                stage__stage_key='SCREEN_1',
                step_key='field_extraction',
            ).first()
            if fe_step and fe_step.metadata and fe_step.metadata.get('fields'):
                return [f['name'] for f in fe_step.metadata['fields']]
        except Exception as e:
            logger.warning(f"[导出] 加载提取字段失败: {e}")
        return []
