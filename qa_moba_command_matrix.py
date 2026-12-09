"""Isolated CI command compatibility diagnostics; loopback SSH only."""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import ctypes
from ctypes import wintypes as W
import core
import integration


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    args=parser.parse_args()
    output=Path('qa');output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='qc-command-') as temporary:
        root=Path(temporary).resolve()
        ini=root/'probe.ini'
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(8)
        row=core.normalize({**core.new_row(core.DEFAULTS), 'folder':'', 'name':'QC Probe',
                            'host':'127.0.0.1', 'port':str(listener.getsockname()[1])})
        ini.write_bytes(b'[Misc]\r\nSingleInstance=1\r\nAllowMultiInstances=0\r\nConfirmExit=0\r\n'+core.export_bytes([row]))
        target=integration.Target(str(args.exe.resolve()), str(ini), str(ini))
        owned=set()
        def start(command):
            process=subprocess.Popen(command,cwd=str(args.exe.parent));owned.add(process.pid)
            return process
        def cleanup():
            owned.update(integration.matching_pids(target))
            for pid in owned:
                subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],capture_output=True)
            time.sleep(.5)
        def probe(label, command, timeout=3):
            process=start(command)
            listener.settimeout(timeout)
            result={'label':label,'command':command,'received':False}
            try:
                peer,_=listener.accept()
                with peer:
                    peer.settimeout(1);peer.sendall(b'SSH-2.0-QuickConnectProbe\r\n')
                    result['handshake']=peer.recv(1024).startswith(b'SSH-')
                result['received']=True
            except OSError:
                pass
            result['exitCode']=process.poll()
            print(json.dumps(result),flush=True)
            return result
        try:
            start([target.exe,'-i',target.ini,'-noX'])
            deadline=time.monotonic()+20
            while not integration.matching_pids(target) and time.monotonic()<deadline: time.sleep(.2)
            time.sleep(3)
            profiles=integration.running_moba()
            user=ctypes.WinDLL('user32')
            callback_type=ctypes.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
            user.EnumWindows.argtypes=[callback_type,W.LPARAM]
            user.GetWindowThreadProcessId.argtypes=[W.HWND,ctypes.POINTER(W.DWORD)]
            user.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,ctypes.c_int]
            user.GetClassNameW.argtypes=[W.HWND,W.LPWSTR,ctypes.c_int]
            user.GetWindowRect.argtypes=[W.HWND,ctypes.POINTER(W.RECT)]
            user.GetWindow.argtypes=[W.HWND,W.UINT];user.GetWindow.restype=W.HWND
            windows=[]
            @callback_type
            def inspect(hwnd,_):
                pid=W.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
                if pid.value in {item[0] for item in profiles}:
                    title=ctypes.create_unicode_buffer(512);kind=ctypes.create_unicode_buffer(256);bounds=W.RECT()
                    user.GetWindowTextW(hwnd,title,len(title));user.GetClassNameW(hwnd,kind,len(kind));user.GetWindowRect(hwnd,ctypes.byref(bounds))
                    windows.append({'pid':pid.value,'hwnd':hwnd,'title':title.value,'class':kind.value,'owner':user.GetWindow(hwnd,4),
                                    'bounds':[bounds.left,bounds.top,bounds.right,bounds.bottom]})
                return True
            user.EnumWindows(inspect,0)
            diagnostics={'profiles':profiles,'windows':windows,'target':target.to_dict()}
            (output/'command-matrix.json').write_text(json.dumps(diagnostics,indent=2)+'\n')
            print(json.dumps(diagnostics),flush=True)
            hwnd=integration.wait_for_window(target)
            user=ctypes.WinDLL('user32');user.ShowWindowAsync.argtypes=[W.HWND,ctypes.c_int];user.SetForegroundWindow.argtypes=[W.HWND]
            user.ShowWindowAsync(hwnd,9);user.ShowWindowAsync(hwnd,9);user.SetForegroundWindow(hwnd)
            results=[]
            for label,tail in [
                ('ini-first',['-i',target.ini,'-bookmark',row['name']]),
                ('bookmark-first',['-bookmark',row['name'],'-i',target.ini]),
                ('newtab-first',['-newtab','-bookmark',row['name'],'-i',target.ini]),
                ('newtab-after-ini',['-i',target.ini,'-newtab','-bookmark',row['name']]),
                ('no-ini',['-bookmark',row['name']]),
                ('newtab-command',['-i',target.ini,'-newtab','ssh -p '+row['port']+' opc@127.0.0.1'])]:
                results.append(probe(label,[target.exe,*tail]))
            cleanup()
            results.append(probe('fresh-bookmark-first',[target.exe,'-bookmark',row['name'],'-i',target.ini],10))
            cleanup()
            results.append(probe('fresh-ini-first',[target.exe,'-i',target.ini,'-bookmark',row['name']],10))
            (output/'command-matrix.json').write_text(json.dumps(results,indent=2)+'\n')
        finally:
            cleanup();listener.close()


if __name__=='__main__': main()
