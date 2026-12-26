"""Durable lookup runner: concurrent v1.2 network acquisition, serialized asset commits."""
from time import monotonic
from tempfile import TemporaryFile
from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.utils import timezone
from core.fulltext.discovery import article_links, identifiers
from core.fulltext.errors import FulltextError
from core.fulltext.matching import local_candidates, match_asset
from core.fulltext.network import NetworkBudget, SharedNetworkBudget, fetch_to
from core.fulltext.resolvers import europe_pmc, unpaywall, semantic_scholar, crossref
from core.fulltext.services import create_assets
from core.fulltext.processing import process_asset
from core.models import Project
from core.rescreening.models import FulltextLookupJob, FulltextCandidate, RescreenReference
from core.rescreening.services.fulltext_binding import bind_fulltext
from core.rescreening.services.fulltext_lookup import download_blocker


def _download(candidate, item, job, budget, checkpoint, prepared=None):
    blocker = download_blocker(candidate, job.settings_snapshot['allowed_licenses'],
        require_license=job.settings_snapshot.get('require_download_license', True))
    if blocker:
        if job.mode == 'download':
            raise FulltextError(blocker, '无法下载该候选。')
        candidate.error_code = blocker
        candidate.save(update_fields=['error_code'])
        return
    from core.storage_layout import scratch_directory
    folder = scratch_directory(job.project_id, 'fulltext', task_id=job.task_id)
    with TemporaryFile(dir=folder) as temporary:
        if prepared:
            with open(prepared, 'rb') as source_file:
                from shutil import copyfileobj
                copyfileobj(source_file, temporary)
            response = {'url': candidate.url, 'size': temporary.tell()}
        else:
            response = fetch_to(candidate.url, temporary, budget=budget,
                max_bytes=settings.QA_FULLTEXT_MAX_FILE_BYTES, pdf=True)
        temporary.seek(0)
        uploaded = UploadedFile(temporary, name=f'fulltext-{item.reference_id}.pdf',
            size=response['size'], content_type='application/pdf')
        checkpoint(budget)
        assets, _ = create_assets(project=job.project, user=job.created_by, files=[uploaded], schedule=False,
            provenance={'source': candidate.source, 'url': response['url'], 'license': candidate.license,
                        'lookup_job_id': job.pk, 'candidate_id': candidate.pk,
                        'resolver_metadata': candidate.provenance, 'bibliography': item.bibliography_snapshot})
        asset = assets[0]
        if asset.status == 'pending':
            asset = process_asset(asset.pk, check_stop=lambda: _stopped(job))
        checkpoint(budget)
        if asset.status != 'ready':
            raise FulltextError('download_validation_failed', '下载的 PDF 未通过安全处理。')
        candidate.asset, candidate.status = asset, 'downloaded'
        candidate.confidence = match_asset(item.bibliography_snapshot, asset)
        candidate.save(update_fields=['asset', 'status', 'confidence'])


def _stopped(job):
    return not FulltextLookupJob.objects.filter(pk=job.pk, task_id=job.task_id, status='running').exists()


SOURCE_ERRORS = {'source_rate_limited', 'network_timeout', 'network_failed', 'dns_failed',
                 'http_error', 'source_forbidden', 'invalid_metadata', 'request_budget_exceeded',
                 'download_budget_exceeded', 'response_too_large', 'encoded_response', 'unsafe_address'}


def _online(item, snapshot, budget, cooldown):
    reference = dict(item.bibliography_snapshot)
    reference.update(identifiers(reference))
    original = identifiers(reference)
    links, rows = {}, {}
    sources = {
        'unpaywall': (unpaywall, {'email': settings.FULLTEXT_UNPAYWALL_EMAIL, 'links': links}),
        'europe_pmc': (europe_pmc, {'links': links}),
        'crossref': (crossref, {'links': links}),
        'semantic_scholar': (semantic_scholar, {}),
    }
    # Resolve missing identifiers before asking DOI-only providers.
    if original['doi']:
        order = list(sources)
    elif original['pmid'] or original['pmcid']:
        order = ['europe_pmc', 'crossref', 'unpaywall', 'semantic_scholar']
    else:
        order = ['crossref', 'europe_pmc', 'unpaywall', 'semantic_scholar']
    title_match = False
    limit = snapshot['max_candidates']
    for name in order:
        if name not in snapshot.get('sources', ['europe_pmc', 'unpaywall']):
            continue
        if cooldown.get(name, 0) > monotonic():
            item.resolver_notes[name] = 'source_rate_limited'
            continue
        resolver, extra = sources[name]
        by_title = (name == 'crossref' and not reference['doi']) or (
            name == 'europe_pmc' and not any(identifiers(reference).values()))
        try:
            found, note = resolver(reference, budget=budget, max_json_bytes=snapshot['max_json_bytes'],
                                   limit=limit, **extra)
        except FulltextError as exc:
            if exc.code == 'lookup_cancelled':
                raise
            item.resolver_notes[name] = exc.code
            if exc.code == 'source_rate_limited':
                cooldown[name] = monotonic() + 60
            if exc.code in ('request_budget_exceeded', 'download_budget_exceeded'):
                break
            continue
        if by_title and (found or identifiers(reference) != original or links):
            title_match = True
        item.resolver_notes[name] = note or ('candidates_found' if found else 'no_pdf_link')
        for row in found[:limit]:
            if title_match:
                row['confidence'] = 'title'
                row['provenance']['title_match'] = True
            previous = rows.get(row['url'])
            if not previous or (not previous['license'] and row['license']):
                rows[row['url']] = row
        # Keep a request for downloading a licensed result in a tight batch.
        if (snapshot['download'] and budget.max_requests - budget.requests <= 1
                and any(r['license'] in snapshot['allowed_licenses'] for r in rows.values())):
            break
    if title_match:
        item.resolver_notes['title'] = 'title_match'
    if links or identifiers(reference) != original:
        item.resolver_notes['_links'] = article_links(reference, links)
    ranked = sorted(rows.values(), key=lambda r: r['license'] not in snapshot['allowed_licenses'])
    return [FulltextCandidate.objects.create(item=item, **row) for row in ranked[:limit]]


def process_lookup(job_id, *, expected_task_id=None, check_stop=None, progress=None):
    with transaction.atomic():
        job = FulltextLookupJob.objects.select_for_update().select_related('project', 'created_by').get(pk=job_id)
        if expected_task_id is not None and job.task_id != expected_task_id:
            raise FulltextError('stale_task', '查找任务已被替代。', status=409)
        if job.status != 'pending':
            return job
        job.status = 'running'
        job.save(update_fields=['status', 'updated_at'])
    snapshot = job.settings_snapshot
    shared = None

    def checkpoint(budget):
        FulltextLookupJob.objects.filter(pk=job.pk, task_id=job.task_id).update(
            request_count=max(budget.requests, shared.requests if shared else 0),
            received_bytes=max(budget.received, shared.received if shared else 0), updated_at=timezone.now())
        if _stopped(job) or (check_stop and check_stop()):
            raise FulltextError('lookup_cancelled', '全文查找任务已停止。', status=409)

    budget = NetworkBudget(**{key: snapshot[key] for key in (
        'max_requests', 'max_bytes', 'timeout', 'total_seconds', 'max_redirects')}, checkpoint=checkpoint)
    def advance(total):
        job.processed_count += 1
        FulltextLookupJob.objects.filter(pk=job.pk, status='running').update(processed_count=job.processed_count)
        if progress:
            progress(job.processed_count, total)
    executor = None
    stop_event = None
    futures, accounted_futures = {}, set()
    try:
        # Jobs are bounded at creation. Do not hold a database cursor across
        # external requests and progress callbacks, which can recycle connections.
        items = list(job.items.select_related('reference__project', 'selected_candidate').order_by('pk'))
        total = len(items)
        cooldown = {}
        prepared_results = {}
        if job.mode == 'online' and snapshot.get('engine') == 'v12':
            from concurrent.futures import ThreadPoolExecutor
            from threading import Event
            from core.fulltext.v12.engine import acquire
            from core.storage_layout import scratch_directory
            stop_event = Event()
            executor = ThreadPoolExecutor(max_workers=snapshot.get('workers', 3), thread_name_prefix='fulltext-v12')
            record_requests = snapshot.get('record_max_requests', snapshot['max_requests'])
            # Upgrade old queued snapshots too, without modifying persisted jobs.
            budget.max_requests = record_requests * total
            shared = SharedNetworkBudget(budget.max_requests, snapshot['max_bytes'])
            budget.shared = shared
            per_record = dict(snapshot, max_requests=record_requests,
                max_bytes=snapshot['max_bytes'], _shared_budget=shared,
                max_file_bytes=settings.QA_FULLTEXT_MAX_FILE_BYTES)
            from queue import Queue
            started = Queue()
            def network_work(row, folder):
                started.put(row.pk)
                return acquire(row.bibliography_snapshot, per_record, folder, stop_event, settings.FULLTEXT_UNPAYWALL_EMAIL)
            futures = {}
            for row in items:
                folder = scratch_directory(job.project_id, 'fulltext', task_id=job.task_id) / f'v12-{row.pk}'
                folder.mkdir(parents=True,exist_ok=True)
                if local_candidates(job.project_id, row.bibliography_snapshot, limit=1):
                    from concurrent.futures import Future
                    future=Future()
                    future.set_result({'files':[], 'requests':0, 'bytes':0, 'notes':[]})
                else:
                    future = executor.submit(network_work, row, folder)
                futures[future] = row
            def completed_items():
                pending = set(futures)
                from concurrent.futures import wait, FIRST_COMPLETED
                while pending:
                    checkpoint(budget)
                    while not started.empty():
                        from core.rescreening.models import FulltextLookupItem
                        FulltextLookupItem.objects.filter(pk=started.get_nowait(),status='pending').update(status='processing')
                    done, pending = wait(pending, timeout=.5, return_when=FIRST_COMPLETED)
                    for future in done:
                        row=futures[future]
                        prepared_results[row.pk]=future.result()
                        accounted_futures.add(future)
                        budget.requests += prepared_results[row.pk]['requests']
                        budget.received += prepared_results[row.pk]['bytes']
                        yield row
            items = completed_items()
        for item in items:
            checkpoint(budget)
            ref = item.reference
            if ref.input_version != item.input_version or ref.removed_revision is not None:
                item.status, item.error_code = 'failed', 'input_changed'
                item.save(update_fields=['status', 'error_code'])
                advance(total)
                continue
            item.status = 'processing'
            item.save(update_fields=['status'])
            # Reserve at least one metadata attempt per remaining document.
            remaining_items = total - job.processed_count - 1
            available = snapshot['max_requests'] - budget.requests
            if shared is None:
                budget.max_requests = min(snapshot['max_requests'],
                                          budget.requests + max(1, available - remaining_items))
            candidates = []
            try:
                if job.mode == 'download':
                    candidates = [item.selected_candidate]
                else:
                    for asset in local_candidates(job.project_id, item.bibliography_snapshot, limit=snapshot['max_candidates']):
                        candidates.append(FulltextCandidate.objects.create(item=item, asset=asset,
                            source='local', confidence=match_asset(item.bibliography_snapshot, asset), title=asset.original_filename))
                    if job.mode == 'online' and snapshot.get('engine') == 'v12':
                        result = prepared_results.pop(item.pk)
                        item.resolver_notes['v12'] = 'candidates_found' if result['files'] else next((n['error'] for n in reversed(result['notes']) if n.get('error')), 'not_found')
                        item.resolver_notes['_links'] = article_links(item.bibliography_snapshot, result.get('links'))
                        for file in result['files']:
                            row = FulltextCandidate.objects.create(item=item, source='v12', url=file['url'],
                                title=item.bibliography_snapshot.get('title',''), confidence='title',
                                provenance={'engine':'v12','route':file['source'],'document_kind':file['kind']})
                            if file.get('path') and snapshot['download']:
                                _download(row,item,job,budget,checkpoint,prepared=file['path'])
                                # Identity was checked against the full title; do not infer it from a reference DOI in a supplement.
                                row.confidence = 'identifier' if file['kind']=='fulltext' and file.get('identifier_verified') else 'candidate'
                                row.save(update_fields=['confidence'])
                            candidates.append(row)
                    elif job.mode == 'online' and not candidates:
                        candidates = _online(item, snapshot, budget, cooldown)
                for candidate in candidates:
                    if snapshot['download'] and candidate.url and not candidate.asset_id:
                        try:
                            _download(candidate, item, job, budget, checkpoint)
                        except FulltextError as exc:
                            if exc.code == 'lookup_cancelled':
                                raise
                            candidate.status, candidate.error_code = 'failed', exc.code
                            candidate.save(update_fields=['status', 'error_code'])
                strong = [candidate for candidate in candidates if candidate.asset_id and candidate.confidence == 'identifier']
                # A link alone is not a competing PDF. Multiple actual files still require review.
                files = {c.asset_id for c in candidates if c.asset_id}
                if (snapshot['auto_bind'] and len(strong) == 1 and len(files) == 1
                        and not ref.current_binding_id and not strong[0].provenance.get('title_match')):
                    checkpoint(budget)
                    bind_fulltext(reference=ref, asset=strong[0].asset, user=job.created_by,
                        expected_version=item.input_version, source=strong[0].source,
                        provenance={'candidate_id': strong[0].pk, 'license': strong[0].license}, lookup_job_id=job.pk)
                    strong[0].status = 'bound'
                    strong[0].save(update_fields=['status'])
                    item.status = 'bound'
                else:
                    item.status = ('failed' if all(candidate.status == 'failed' for candidate in candidates) else 'found') if candidates else 'not_found'
                    if item.status == 'failed':
                        item.error_code = candidates[0].error_code
                    elif not candidates:
                        errors = [code for name, code in item.resolver_notes.items()
                                  if name != '_links' and code in SOURCE_ERRORS]
                        if errors:
                            item.status, item.error_code = 'failed', errors[0]
            except FulltextError as exc:
                if exc.code == 'lookup_cancelled':
                    raise
                item.status, item.error_code = 'failed', exc.code
            # Keep the scheduled download auditable, but surface its outcome on the original row.
            if job.mode == 'download' and snapshot.get('origin_candidate_id') and candidates:
                result = candidates[0]
                with transaction.atomic():
                    origin = FulltextCandidate.objects.select_for_update().filter(
                        pk=snapshot['origin_candidate_id'], item__reference_id=item.reference_id,
                        item__input_version=item.input_version, asset__isnull=True).first()
                    if origin:
                        origin.asset_id = result.asset_id
                        origin.status = result.status
                        origin.confidence = result.confidence
                        origin.error_code = result.error_code or item.error_code
                        origin.save(update_fields=['asset', 'status', 'confidence', 'error_code'])
                        if origin.asset_id:
                            origin.item.status, origin.item.error_code = item.status, ''
                            origin.item.save(update_fields=['status', 'error_code'])
            item.save(update_fields=['status', 'error_code', 'resolver_notes'])
            advance(total)
        checkpoint(budget)
        FulltextLookupJob.objects.filter(pk=job.pk, status='running').update(status='completed', finished_at=timezone.now())
    except BaseException as exc:
        code = getattr(exc, 'code', 'lookup_failed')
        cancelled = code == 'lookup_cancelled'
        FulltextLookupJob.objects.filter(pk=job.pk, task_id=job.task_id).update(
            status='cancelled' if cancelled else 'failed', error_code=code, finished_at=timezone.now())
        job.items.filter(status__in=('pending', 'processing')).update(status='cancelled' if cancelled else 'failed', error_code=code)
        raise
    finally:
        if stop_event is not None:
            stop_event.set()
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)
            for future in futures:
                if future not in accounted_futures and not future.cancelled():
                    try:
                        result=future.result()
                        budget.requests += result['requests']
                        budget.received += result['bytes']
                    except Exception:
                        pass
            FulltextLookupJob.objects.filter(pk=job.pk,task_id=job.task_id).update(
                request_count=max(budget.requests, shared.requests if shared else 0),
                received_bytes=max(budget.received, shared.received if shared else 0))
        if snapshot.get('engine') == 'v12':
            from shutil import rmtree
            from core.storage_layout import scratch_directory
            folder = scratch_directory(job.project_id, 'fulltext', task_id=job.task_id)
            for path in folder.glob('v12-*'):
                if path.is_dir(): rmtree(path, ignore_errors=True)
    job.refresh_from_db()
    return job
