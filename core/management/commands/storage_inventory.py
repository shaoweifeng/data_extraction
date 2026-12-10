import json
from django.core.management.base import BaseCommand, CommandError
from core.services.storage_inventory import inventory


class Command(BaseCommand):
    help = 'Read-only storage inventory; --references also reconciles database file names. Never deletes files.'

    def add_arguments(self, parser):
        parser.add_argument('--references', action='store_true')
        parser.add_argument('--json', action='store_true')

    def handle(self, **options):
        try:
            report = inventory(references=options['references'])
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        if options['json']:
            self.stdout.write(json.dumps(report, ensure_ascii=False))
        else:
            for key, row in report['domains'].items():
                if not row['local']:
                    self.stdout.write(f"{key}: remote storage; backup separately")
                    continue
                self.stdout.write(f"{key}: {row['file_count']} files / {row['bytes']} bytes / {row['root']}")
            self.stdout.write(report['note'])
