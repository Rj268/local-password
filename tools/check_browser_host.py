"""Check a built browser fill helper starts and answers, without opening a vault.

Sends one request the helper must refuse (an http origin), so it replies before it
would show an unlock window. Usage: check_browser_host.py HOST [ARGS...]
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys


def check(command: list[str], environment: dict[str, str] | None = None) -> dict:
    request = json.dumps({'version': 1, 'action': 'fill', 'origin': 'http://example.com'}).encode()
    result = subprocess.run(command, input=struct.pack('=I', len(request)) + request,
                            capture_output=True, timeout=120, env=environment, check=False)
    if result.returncode != 0:
        raise SystemExit(f'The helper exited with {result.returncode}: {result.stderr.decode(errors="replace")[-2000:]}')
    output = result.stdout
    if len(output) < 4 or struct.unpack('=I', output[:4])[0] != len(output) - 4:
        raise SystemExit(f'The helper did not answer with one native message: {output[:200]!r}')
    reply = json.loads(output[4:])
    if reply != {'ok': False, 'error': 'request_failed'}:
        raise SystemExit(f'Unexpected reply: {reply}')
    return reply


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    check(sys.argv[1:], dict(os.environ))
    print('The browser fill helper started and answered.')
