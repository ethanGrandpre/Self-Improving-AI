import base64
import contextlib
import hashlib
import io
import platform
import subprocess
import tarfile
import unittest

from scripts.build_release import build, DIST, ROOT

class ReleaseTests(unittest.TestCase):
    def test_release_payload_manifest_and_platform_guard(self):
        with contextlib.redirect_stdout(io.StringIO()):
            build()
        archive = (DIST/'recursive-lab-0.1.0.tar.gz').read_bytes()
        script = (DIST/'install.sh').read_text()
        encoded = script.split("<<'RECURSIVE_PAYLOAD'\n", 1)[1].split('\nRECURSIVE_PAYLOAD', 1)[0]
        self.assertEqual(base64.b64decode(encoded), archive)
        self.assertIn(hashlib.sha256(archive).hexdigest(), script)
        with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as release:
            manifest = release.extractfile('SHA256SUMS').read().decode()
            for line in manifest.splitlines():
                expected, name = line.split('  ', 1)
                self.assertEqual(hashlib.sha256(release.extractfile(name).read()).hexdigest(), expected)
        for path in [DIST/'install.sh', ROOT/'scripts/install.sh', ROOT/'scripts/uninstall.sh']:
            subprocess.run(['sh', '-n', str(path)], check=True, capture_output=True)
        if platform.system() != 'Darwin':
            process = subprocess.run(['sh', str(DIST/'install.sh')], capture_output=True, text=True)
            self.assertNotEqual(process.returncode, 0)
            self.assertIn('requires macOS', process.stderr)

if __name__ == '__main__':
    unittest.main()
