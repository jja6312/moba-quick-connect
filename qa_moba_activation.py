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


def run_case(exe, root, kind, shared, *, folder=r'Clients\Nested', bookmark_override=None):
    root.mkdir()
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    listener.settimeout(30)
    result = {'protocol': kind, 'shared': shared, 'folder': folder, 'bookmarkOverride': bookmark_override, 'received': False}
    port = listener.getsockname()[1]
    row = core.normalize({**core.new_row(core.DEFAULTS, kind), 'host': '127.0.0.1',
                          'port': str(port), 'name': 'QC Local Probe', 'folder': folder})
    ini, source = root/'Moba.ini', root/'sessions.mxtsessions'
    decoy_listener = socket.socket();decoy_listener.bind(('127.0.0.1', 0));decoy_listener.listen(1)
    decoy = {**row, 'folder': 'Other', 'port': str(decoy_listener.getsockname()[1])}
    stale = core.normalize({**core.new_row(core.DEFAULTS), 'host': '127.0.0.1', 'port': '1', 'name': 'Unrelated stale draft',
                            'bastion_host': '127.0.0.1', 'bastion_port': '1', 'bastion_key_path': r'C:\Example\missing-draft.key'})
    changed = {**stale, 'user': 'native-edited', 'bastion_key_path': r'C:\Example\missing-native.key'}
    raw = core.export_bytes([row, decoy, changed])
    settings = b'[Misc]\r\nSingleInstance=1\r\nAllowMultiInstances=0\r\nConfirmExit=0\r\nX11DisplayMode=0\r\n'
    if shared:
        source.write_bytes(b'[SharedSettings]\r\nAllowedEditors=*\r\n' + raw)
        # Generated through Home 26.6's native Shared sessions manager.
        settings += ('[SharedSessions0]\r\nFolderName=QC Shared\r\nFolderIcon=43\r\n'
                     'RefreshInt=0\r\nBackendProto=0\r\nFilePath=' + str(source.resolve()) +
                     '\r\nLogin=\r\nPort=0\r\nSshPrivKey=\r\nRemoteFilePath=\r\n').encode()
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
        receipt = integration.register(target, [stale], root/'qc', managed=[row, stale], pause=[row])
        records = integration.bookmark_records(source.read_bytes())
        result['paused'] = (row['folder'].casefold(), row['name'].casefold()) not in records
        result['unrelatedPreserved'] = integration.same_connection(records[('other', decoy['name'].casefold())], decoy)
        result['pauseBackup'] = bool(receipt['backup'])
        result['unrelatedConflictPreserved'] = integration.same_connection(records[('quick connect', stale['name'].casefold())], changed)
        receipt = integration.register(target, [row, stale], root/'qc', managed=[stale], resume=[row])
        result['restored'] = integration.active_view_contains(target, [row])
        result['unrelatedConflictPreserved'] &= integration.same_connection(integration.bookmark_records(source.read_bytes())[('quick connect', stale['name'].casefold())], changed)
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
        request = (integration.open_session(target, row) if bookmark_override is None else
                   subprocess.Popen([str(exe), '-i', target.ini, '-bookmark', bookmark_override], cwd=str(exe.parent)))
        if hasattr(request, 'pid'): owned.add(request.pid)
        worker.join(35)
        decoy_listener.settimeout(.05)
        result['decoyConnected'] = False
        try:
            wrong, _ = decoy_listener.accept();wrong.close();result['decoyConnected'] = True
        except OSError:
            pass
        if kind == 'RDP' and not result['received']:
            import ctypes
            from ctypes import wintypes as W
            user = ctypes.WinDLL('user32');callback_type=ctypes.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
            user.EnumWindows.argtypes=[callback_type,W.LPARAM];user.EnumChildWindows.argtypes=[W.HWND,callback_type,W.LPARAM]
            user.GetWindowThreadProcessId.argtypes=[W.HWND,ctypes.POINTER(W.DWORD)]
            user.GetClassNameW.argtypes=[W.HWND,W.LPWSTR,ctypes.c_int]
            user.IsWindowVisible.argtypes=[W.HWND]
            user.GetWindowLongW.argtypes=[W.HWND,ctypes.c_int];user.GetWindowLongW.restype=W.LONG
            result['rdpPasswordPromptOpened']=False
            @callback_type
            def inspect_dialog(hwnd,_):
                pid=W.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
                if pid.value in integration.matching_pids(target) and user.IsWindowVisible(hwnd):
                    @callback_type
                    def inspect_edit(child,_):
                        kind_name=ctypes.create_unicode_buffer(256);user.GetClassNameW(child,kind_name,len(kind_name))
                        if user.IsWindowVisible(child) and 'edit' in kind_name.value.casefold() and user.GetWindowLongW(child,-16)&0x20:
                            result['rdpPasswordPromptOpened']=True
                        return True
                    user.EnumChildWindows(hwnd,inspect_edit,0)
                return True
            user.EnumWindows(inspect_dialog,0)
        result['pass'] = bookmark_override is None and result['unrelatedPreserved'] and result['unrelatedConflictPreserved'] and not result['decoyConnected'] and result['paused'] and result['restored'] and ((result['received'] and result.get('handshake') == kind) or result.get('rdpPasswordPromptOpened',False))
        if kind == 'SSH' and result['pass']:
            # A locally inactive session can be re-added outside Quick Connect.
            # Whole-document reflection must remove it even without old history.
            integration.register(target, [], root/'qc', managed=[], disabled=[row])
            result['bulkInactiveReapplied'] = (row['folder'].casefold(), row['name'].casefold()) not in integration.bookmark_records(source.read_bytes())
            result['pass'] &= result['bulkInactiveReapplied']
    except Exception as exc:
        result['error'] = str(exc)
        result['pass'] = False
    finally:
        if not result.get('pass'):
            try:
                import ctypes
                from ctypes import wintypes as W
                hwnd = integration.wait_for_window(target, timeout=1)
                user = ctypes.WinDLL('user32')
                user.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
                user.SetWindowPos(hwnd, W.HWND(-1), 0, 0, 0, 0, 0x43)
                time.sleep(.2)
                if shared:
                    import moba_ui
                    native, pid, trees = moba_ui.native_trees(hwnd)
                    result['nativePaths'] = []
                    for tree_hwnd in trees:
                        with moba_ui.Tree(native, tree_hwnd, pid) as tree:
                            result['nativePaths'].extend([path for _, path in tree.nodes()])
                from PySide6.QtWidgets import QApplication
                application = QApplication.instance() or QApplication([])
                application.processEvents()
                screen = application.primaryScreen()
                if screen:
                    destination = Path('qa/native-diagnostics')
                    destination.mkdir(parents=True, exist_ok=True)
                    screen.grabWindow(0).save(str(destination/(root.name + '.png')))
            except Exception as exc:
                result['captureError'] = str(exc)
        listener.close();decoy_listener.close()
        # Dismiss only this fixture's credential dialog, without entering any
        # credentials, then let Moba clean up its own X/Unix helper processes.
        try:
            import ctypes
            from ctypes import wintypes as W
            api=ctypes.WinDLL('user32');cb=ctypes.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
            api.EnumWindows.argtypes=[cb,W.LPARAM];api.EnumChildWindows.argtypes=[W.HWND,cb,W.LPARAM]
            api.GetWindowThreadProcessId.argtypes=[W.HWND,ctypes.POINTER(W.DWORD)]
            api.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,ctypes.c_int]
            api.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
            @cb
            def dismiss(hwnd,_):
                pid=W.DWORD();api.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
                if pid.value in integration.matching_pids(target):
                    @cb
                    def cancel(child,_):
                        value=ctypes.create_unicode_buffer(128);api.GetWindowTextW(child,value,len(value))
                        if value.value.replace('&','').casefold()=='cancel':api.PostMessageW(child,0xf5,0,0)
                        return True
                    api.EnumChildWindows(hwnd,cancel,0)
                return True
            api.EnumWindows(dismiss,0);time.sleep(.2)
            integration.request_normal_close(integration.matching_pids(target))
            end=time.monotonic()+6
            while integration.matching_pids(target) and time.monotonic()<end:time.sleep(.1)
        except Exception:pass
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
        cases = [('SSH', False, '', None), ('SSH', False, r'Clients\Nested', None),
                 ('RDP', False, r'Clients\Nested', None), ('SSH', True, r'Clients\Nested', None)]
        for index, (kind, shared, folder, override) in enumerate(cases):
            result = run_case(args.exe, Path(temporary)/str(index), kind, shared,
                              folder=folder, bookmark_override=override)
            results.append(result)
            print(json.dumps(result), flush=True)
    report = {'scope': 'CI-owned Home Edition, nested bookmarks, loopback handshakes only; no authentication',
              'exeSha256': hashlib.sha256(args.exe.read_bytes()).hexdigest(), 'tests': results}
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    if not all(r['pass'] for r in results):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
