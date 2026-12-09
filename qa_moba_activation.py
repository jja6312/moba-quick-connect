"""CI-only native Home Edition proof: pause/restore then loopback handshake.

Requires explicit --execute. No authentication, keys, customer data or external
connection. Only this script's exact temporary-profile processes are stopped.
"""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time

import core
import integration


def run_case(exe, root, kind, shared):
    root.mkdir()
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    listener.settimeout(25)
    result = {'protocol': kind, 'shared': shared, 'received': False}
    port = listener.getsockname()[1]
    row = core.normalize({**core.new_row(core.DEFAULTS, kind), 'host': '127.0.0.1',
                          'port': str(port), 'name': 'QC Local Probe', 'folder': r'Clients\Nested'})
    ini, source = root/'Moba.ini', root/'sessions.mxtsessions'
    raw = core.export_bytes([row])
    settings = b'[Misc]\r\nSingleInstance=1\r\nAllowMultiInstances=0\r\nConfirmExit=0\r\nX11DisplayMode=0\r\n'
    if shared:
        source.write_bytes(b'[SharedSettings]\r\nAllowedEditors=*\r\n' + raw)
        settings += ('[SharedSessions0]\r\nSessionName=QC Shared\r\nFilePath=' + str(source) + '\r\n').encode()
        ini.write_bytes(settings)
    else:
        ini.write_bytes(settings + raw)
        source = ini
    target = integration.Target(str(exe.resolve()), str(ini.resolve()), str(source.resolve()), shared=shared)
    process = subprocess.Popen([str(exe), '-i', str(ini), '-noX'], cwd=str(exe.parent))
    owned = {process.pid}
    try:
        deadline = time.monotonic() + 25
        while not integration.matching_pids(target) and time.monotonic() < deadline:
            time.sleep(.2)
        if not integration.matching_pids(target):
            result['initialExitCode'] = process.poll()
            result['observedProfiles'] = integration.running_moba()
            result['expectedTarget'] = target.to_dict()
            raise ValueError('Native Moba startup was not detected; source not edited.')
        time.sleep(3)
        owned.update(integration.matching_pids(target))
        receipt = integration.register(target, [], root/'qc', managed=[row], pause=[row])
        result['paused'] = not integration.bookmark_records(source.read_bytes())
        result['pauseBackup'] = bool(receipt['backup'])
        receipt = integration.register(target, [row], root/'qc', managed=[], resume=[row])
        result['restored'] = integration.active_view_contains(target, [row])
        owned.update(integration.matching_pids(target))
        def receive():
            try:
                peer, _ = listener.accept()
                result['received'] = True
                with peer:
                    peer.settimeout(4)
                    if kind == 'SSH':
                        peer.sendall(b'SSH-2.0-QuickConnectProbe\r\n')
                    data = peer.recv(1024)
                    result['handshake'] = 'SSH' if data.startswith(b'SSH-') else 'RDP' if data.startswith(b'\x03\x00') else 'other'
            except OSError as exc:
                result['probeError'] = type(exc).__name__
            finally:
                listener.close()
        worker = threading.Thread(target=receive, daemon=True)
        worker.start()
        request = integration.open_session(target, row)
        owned.add(request.pid)
        worker.join(30)
        result['pass'] = result['paused'] and result['restored'] and result['received'] and result.get('handshake') == kind
    except Exception as exc:
        result['error'] = str(exc)
        result['pass'] = False
    finally:
        listener.close()
        owned.update(integration.matching_pids(target))
        for pid in owned:
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True)
        time.sleep(1)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if not args.execute:
        print('Pass --execute for owned, loopback-only Home Edition probes.')
        return
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='qc-native-activation-') as temporary:
        results = []
        for index, (kind, shared) in enumerate([('SSH', False), ('RDP', False), ('SSH', True)]):
            result = run_case(args.exe, Path(temporary)/str(index), kind, shared)
            results.append(result)
            print(json.dumps(result), flush=True)
    report = {'scope': 'CI-owned Home Edition, nested bookmarks, loopback handshakes only; no authentication',
              'exeSha256': hashlib.sha256(args.exe.read_bytes()).hexdigest(), 'tests': results}
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    if not all(r['pass'] for r in results):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
