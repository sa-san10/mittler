"""Report only local capabilities. Never contact a provider or return credentials."""
import json
import shutil
import sys

from gen.credman_secret import get_secret
from h3_jobs import places, Refuse


def present(key):
    try:
        return bool(get_secret(key))
    except OSError:
        return None


def main():
    try:
        places()
        queue = True
    except Refuse:
        queue = False
    print(json.dumps({
        'codex': bool(shutil.which(sys.argv[1] or 'codex')),
        'openai': present('OPENAI_API_KEY'),
        'gemini': present('GEMINI_API_KEY'),
        'h3': queue,
    }))


if __name__ == '__main__':
    main()
