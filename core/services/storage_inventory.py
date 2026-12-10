"""Read-only filesystem inventory with optional DB reference reconciliation."""
from collections import defaultdict
from core.storage_layout import iter_local_files, storage_roots, validate_storage_roots


def nonlocal_domains():
    from django.core.files.storage import storages
    result = []
    for key, alias in (('media', 'default'), ('qa_fulltext', 'qa_fulltext')):
        try:
            storages[alias].path('')
        except NotImplementedError:
            result.append(key)
    return result


def reference_names(remote=()):
    from core.models import DataFile, QAFulltextAsset, ServiceContactSetting
    from core.fulltext.models import FulltextAsset
    from core.screening.models import ReferenceImportFile
    from core.rescreening.models import RescreenImportFile, RescreenExport
    from core.feedback.models import FeedbackAttachment
    from core.external_images.models import ExternalImageUpload
    fields = [('media', DataFile, ('file',)), ('screening', ReferenceImportFile, ('raw_file',)),
        ('fulltext', FulltextAsset, ('raw_file', 'extracted_text_file', 'chunk_index_file')),
        ('qa_fulltext', QAFulltextAsset, ('raw_file', 'extracted_text_file', 'chunk_index_file')),
        ('rescreen_imports', RescreenImportFile, ('raw_file',)),
        ('rescreen_exports', RescreenExport, ('output',)), ('feedback', FeedbackAttachment, ('file',)),
        ('external_images', ExternalImageUpload, ('file',)), ('service_contact', ServiceContactSetting, ('wechat_qr',))]
    result = defaultdict(set)
    for key, model, names in fields:
        for values in model.objects.values_list(*names).iterator(chunk_size=500):
            result['remote' if key in remote else 'data'].update(name for name in values if name)
    return result


def inventory(*, references=False):
    problems = validate_storage_roots()
    if problems:
        raise ValueError('; '.join(problems))
    remote = nonlocal_domains()
    refs = reference_names(remote) if references else {}
    report = {'database_accessed': references, 'files_deleted': 0, 'domains': {},
        'note': 'Unreferenced is not a deletion decision. Workspaces include intentional intermediates.'}
    report['nonlocal_domains'] = remote
    for key, root in storage_roots().items():
        files = {path.relative_to(root).as_posix(): path.stat().st_size for path in iter_local_files(root)}
        row = {'root': str(root), 'local': True, 'exists': root.exists(), 'file_count': len(files), 'bytes': sum(files.values())}
        if references:
            report['remote_referenced_names'] = len(refs.get('remote', set()))
            missing = sorted(refs.get(key, set()) - files.keys())
            unreferenced = sorted(name for name in files.keys() - refs.get(key, set())
                if not (name.startswith('projects/') and len(name.split('/')) > 2 and name.split('/')[2] == 'tasks'))
            row.update(referenced_names=len(refs.get(key, set())), missing_count=len(missing),
                missing_samples=missing[:50], unreferenced_count=len(unreferenced), unreferenced_samples=unreferenced[:50])
        report['domains'][key] = row
    return report
