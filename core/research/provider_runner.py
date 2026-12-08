"""One isolated standard-provider call. Secrets travel through stdin, never argv/files."""
import json
import os
import sys
from contextlib import redirect_stdout


def main():
    request = json.loads(sys.stdin.buffer.read(256*1024))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'platform_backend.settings')
    with redirect_stdout(sys.stderr):
        import django
        django.setup()
        from core.ai.providers import get_provider
        response, usage = get_provider(request['model_id'], config=request['config']).generate_text(request['prompt'])
    sys.stdout.write(json.dumps({'response': response, 'usage': usage}, ensure_ascii=False))


if __name__ == '__main__':
    main()
