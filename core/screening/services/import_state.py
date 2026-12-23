"""Live source availability, separate from a batch's historical completion status."""
def batch_source_state(batch):
    if batch.status != 'completed' or batch.operation != 'add':
        return {'state': 'pending', 'active_reference_count': 0}
    count = batch.references.active_at(batch.corpus.revision).count()
    if not count:
        state = 'removed'
    elif count < batch.accepted_count:
        state = 'partial'
    else:
        state = 'active'
    return {'state': state, 'active_reference_count': count}
