"""Windows-only, isolated installer + executable smoke verification."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from PyInstaller.archive.readers import CArchiveReader
import core
import shared_file


def main():
    root = Path(__file__).resolve().parent
    installer = root / 'dist/installer' / core.VERSION
    source_exe = root / 'dist' / core.VERSION / 'MobaQuickConnect.exe'
    archive = CArchiveReader(str(source_exe))
    pyz = archive.open_embedded_archive('PYZ.pyz')
    for module in ('shared_file', 'portable', 'integration', 'moba_import', 'session_state', 'moba_ui', 'themes', 'key_picker', 'core', 'nextcloud_paths', 'updates', 'update_dialog'):
        assert module in pyz.toc, module
    with tempfile.TemporaryDirectory(prefix='moba-shared-verify-') as temporary:
        base = Path(temporary)
        env = os.environ.copy()
        env.update(CLOUDRAGON_SETUP_NO_PAUSE='1', CLOUDRAGON_SETUP_NO_LAUNCH='1',
                   CLOUDRAGON_SETUP_LOCAL_DATA=str(base / 'local'), CLOUDRAGON_SETUP_MENU=str(base / 'menu'),
                   CLOUDRAGON_SETUP_STARTUP=str(base / 'startup'))
        env.pop('CLOUDRAGON_SETUP_PAYLOAD_FILE', None)  # Exercise adjacent offline payload discovery.
        result = subprocess.run(['cmd.exe', '/d', '/c', str(installer / 'Install.cmd')],
                                env=env, capture_output=True, timeout=90)
        assert result.returncode == 0, result.stdout.decode(errors='replace') + result.stderr.decode(errors='replace')
        receipt = json.loads((base / 'local/Cloudragon/MobaQuickConnect/installation.json').read_text(encoding='utf-8-sig'))
        assert receipt['version'] == core.VERSION, receipt
        installed = base / 'local/Cloudragon/MobaQuickConnect/versions' / core.VERSION / 'MobaQuickConnect.exe'
        assert hashlib.sha256(installed.read_bytes()).digest() == hashlib.sha256(source_exe.read_bytes()).digest()
        store = core.Store(base / 'test-data')
        workspace = shared_file.Workspace(store)
        workspace.create(base / 'Connections.mobaquick.zip')
        workspace.sync([core.normalize({**core.new_row(core.DEFAULTS), 'host': '192.0.2.10'})])
        env['QT_QPA_PLATFORM'] = 'offscreen'
        with (base / 'smoke.log').open('wb') as log:
            process = subprocess.Popen([str(installed), '--dry-run', '--no-tray', '--no-hotkey',
                                        '--data-dir', str(store.root)], env=env, stdout=log, stderr=log)
            try:
                time.sleep(4)
                assert process.poll() is None, (base / 'smoke.log').read_text(errors='replace')
            finally:
                # Only this exact smoke executable process tree; no user programs.
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)
                process.wait(timeout=15)
        assert shared_file.read(workspace.path)[1].rows[0]['host'] == '192.0.2.10'
    report = {'version': core.VERSION, 'isolatedCmdInstall': True, 'modulesVerified': True,
              'installedExeSha256': hashlib.sha256(source_exe.read_bytes()).hexdigest(),
              'syntheticSharedFileExeSmoke': True, 'userSettingsOrMobaChanged': False}
    (root / 'qa/package-verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
