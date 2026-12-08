from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0063_search_runtime')]
    operations = [migrations.AddField(model_name='researchaicall', name='operation_snapshot',
        field=models.JSONField(default=dict, verbose_name='异步操作输入快照')),
        migrations.AlterField(model_name='activitylog', name='operation_type',
            field=models.CharField(choices=[('file_add', '添加文献索引'), ('file_delete', '删除文献索引'), ('criteria_add', '添加纳排标准'), ('criteria_delete', '删除纳排标准'), ('task_start_parse', '启动文献解析'), ('task_start_dedup', '启动文献去重'), ('task_start_ai_screen', '启动AI初筛'), ('task_start_export', '启动结果归纳'), ('task_start_qa_eval', '启动AI质量评价'), ('task_start_literature_search', '启动文献检索'), ('task_start_search_ai', '启动AI检索辅助'), ('search_strategy_save', '保存检索策略'), ('search_prompt_save', '保存检索提示词'), ('task_stop', '暂停任务'), ('task_resume', '继续任务'), ('task_abandon', '放弃任务'), ('prompt_set', '自定义Prompt'), ('prompt_reset', '重置默认Prompt'), ('model_select', '切换AI模型'), ('field_extraction_add', '添加提取字段'), ('field_extraction_delete', '删除提取字段'), ('review_decision', '人工审阅决定'), ('review_note', '人工审阅备注'), ('review_complete', '完成人工审阅'), ('qa_import', 'QA导入文献'), ('qa_upload_pdf', 'QA上传全文'), ('qa_set_method', 'QA设置评价方法'), ('qa_confirm_signal', 'QA确认信号问题'), ('qa_batch_confirm', 'QA批量确认'), ('qa_generate_chart', 'QA生成图表'), ('qa_export_excel', 'QA导出Excel')], max_length=50, verbose_name='操作类型')),
    ]
