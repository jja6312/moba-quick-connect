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
            hwnd=integration.wait_for_window(target)
            user=ctypes.WinDLL('user32');user.ShowWindow.argtypes=[W.HWND,ctypes.c_int];user.SetForegroundWindow.argtypes=[W.HWND]
            user.ShowWindow(hwnd,9);user.ShowWindow(hwnd,9);user.SetForegroundWindow(hwnd)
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
