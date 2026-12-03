#!/usr/bin/env python3
"""Deterministic source release and self-contained inspectable shell installer."""
import base64
import gzip
import hashlib
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT/'dist'

def build():
    DIST.mkdir(exist_ok=True)
    files = [p for p in ROOT.rglob('*') if p.is_file() and p.relative_to(ROOT).parts[0] in
             {'main.py', 'requirements.txt', 'README.md', 'VALIDATION.md', 'LICENSE',
              'protected', 'seed', 'scripts', 'tests', 'docs'} and '__pycache__' not in p.parts]
    files.sort()
    manifest = ''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(ROOT))+'\n'
                       for p in files).encode()
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode='w') as archive:
        for name, data in [(str(p.relative_to(ROOT)), p.read_bytes()) for p in files] + [('SHA256SUMS', manifest)]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))
    payload = gzip.compress(raw.getvalue(), mtime=0)
    checksum = hashlib.sha256(payload).hexdigest()
    (DIST/'recursive-lab-0.1.0.tar.gz').write_bytes(payload)
    # sh parses and executes this complete block before reaching the base64 data.
    # It also works when stdin is a pipe, because no child consumes that stdin.
    encoded = base64.encodebytes(payload).decode()
    installer = '''#!/bin/sh
set -eu
umask 077
[ "$(uname -s)" = Darwin ] || { echo 'This installer requires macOS.' >&2; exit 1; }
TEMP_RELEASE=$(mktemp -d "${TMPDIR:-/tmp}/recursive-release.XXXXXX")
trap 'rm -rf "$TEMP_RELEASE"' EXIT
cat >"$TEMP_RELEASE/source.b64" <<'RECURSIVE_PAYLOAD'
''' + encoded + '''RECURSIVE_PAYLOAD
/usr/bin/base64 -D <"$TEMP_RELEASE/source.b64" >"$TEMP_RELEASE/source.tgz"
ACTUAL=$(/usr/bin/shasum -a 256 "$TEMP_RELEASE/source.tgz" | /usr/bin/cut -d' ' -f1)
''' + f'''[ "$ACTUAL" = "{checksum}" ] || {{ echo 'Release integrity check failed' >&2; exit 1; }}
''' + '''/usr/bin/tar -xzf "$TEMP_RELEASE/source.tgz" -C "$TEMP_RELEASE"
RECURSIVE_SOURCE="$TEMP_RELEASE" /bin/sh "$TEMP_RELEASE/scripts/install.sh"
'''
    (DIST/'install.sh').write_text(installer)
    (DIST/'SHA256SUMS').write_text(''.join(hashlib.sha256((DIST/name).read_bytes()).hexdigest()+'  '+name+'\n'
                               for name in ['recursive-lab-0.1.0.tar.gz', 'install.sh']))
    print(DIST/'install.sh')
    print('Source archive SHA256:', checksum)

if __name__ == '__main__':
    build()
