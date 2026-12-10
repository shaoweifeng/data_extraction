import json
from django.core.management.base import BaseCommand, CommandError
from core.services.storage_relocation import plan, execute


class Command(BaseCommand):
    help = 'Plan/check a checksummed storage copy. Default creates a manifest only; never deletes sources or edits configuration.'

    def add_arguments(self, parser):
        parser.add_argument('--manifest', required=True)
        parser.add_argument('--target-root')
        group = parser.add_mutually_exclusive_group()
        group.add_argument('--apply', action='store_true')
        group.add_argument('--verify', action='store_true')
        parser.add_argument('--writers-stopped', action='store_true')

    def handle(self, **options):
        try:
            if options['apply'] or options['verify']:
                if options['target_root']:
                    raise ValueError('Use the destination already recorded in the reviewed manifest')
                result = execute(options['manifest'], apply=options['apply'], writers_stopped=options['writers_stopped'])
            else:
                if not options['target_root']:
                    raise ValueError('--target-root is required to prepare a new copy plan')
                data = plan(options['target_root'], options['manifest'])
                result = {'planned_files': len(data['files']), 'manifest': options['manifest'], 'copied': 0}
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False))
