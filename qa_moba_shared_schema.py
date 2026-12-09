"""Create a synthetic native shared-session profile through Moba's own UI."""
import argparse
import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import core
import integration


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--exe',type=Path,required=True)
    args=parser.parse_args()
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        raise SystemExit('Isolated GitHub CI desktop only')
    from PySide6.QtWidgets import QApplication
    capture_app=QApplication.instance() or QApplication([])
    output=Path('qa/shared-schema.json');output.parent.mkdir(exist_ok=True)
    report={}
    user=ctypes.WinDLL('user32',use_last_error=True)
    cb=ctypes.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    user.EnumWindows.argtypes=[cb,W.LPARAM];user.EnumChildWindows.argtypes=[W.HWND,cb,W.LPARAM]
    user.GetWindowThreadProcessId.argtypes=[W.HWND,ctypes.POINTER(W.DWORD)]
    user.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,ctypes.c_int];user.GetClassNameW.argtypes=[W.HWND,W.LPWSTR,ctypes.c_int]
    user.IsWindowVisible.argtypes=[W.HWND];user.GetWindowRect.argtypes=[W.HWND,ctypes.POINTER(W.RECT)]
    user.GetMenu.argtypes=[W.HWND];user.GetMenu.restype=W.HMENU
    user.GetSubMenu.argtypes=[W.HMENU,ctypes.c_int];user.GetSubMenu.restype=W.HMENU
    user.GetMenuItemCount.argtypes=[W.HMENU];user.GetMenuItemID.argtypes=[W.HMENU,ctypes.c_int];user.GetMenuItemID.restype=W.UINT
    user.GetMenuStringW.argtypes=[W.HMENU,W.UINT,W.LPWSTR,ctypes.c_int,W.UINT]
    user.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
    user.SendMessageTimeoutW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM,W.UINT,W.UINT,ctypes.POINTER(ctypes.c_size_t)]
    def text(hwnd):
        value=ctypes.create_unicode_buffer(1024);user.GetWindowTextW(hwnd,value,len(value));return value.value
    def info(hwnd):
        kind=ctypes.create_unicode_buffer(256);bounds=W.RECT();user.GetClassNameW(hwnd,kind,len(kind));user.GetWindowRect(hwnd,ctypes.byref(bounds))
        return {'hwnd':hwnd,'text':text(hwnd),'class':kind.value,'bounds':[bounds.left,bounds.top,bounds.right,bounds.bottom]}
    def children(hwnd):
        values=[]
        @cb
        def collect(child,_):
            if user.IsWindowVisible(child):values.append(info(child))
            return True
        user.EnumChildWindows(hwnd,collect,0);return values
    def dialogs(pids,main_hwnd):
        values=[]
        @cb
        def collect(hwnd,_):
            pid=W.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            if pid.value in pids and hwnd!=main_hwnd and user.IsWindowVisible(hwnd):
                item=info(hwnd)
                if item['bounds'][2]-item['bounds'][0]>300 and item['bounds'][3]-item['bounds'][1]>150:
                    item['children']=children(hwnd);values.append(item)
            return True
        user.EnumWindows(collect,0);return values
    def menus(handle, parents=()):
        values=[]
        for index in range(user.GetMenuItemCount(handle)):
            label=ctypes.create_unicode_buffer(512);user.GetMenuStringW(handle,index,label,len(label),0x400)
            path=(*parents,label.value);sub=user.GetSubMenu(handle,index)
            values.append({'id':user.GetMenuItemID(handle,index),'path':path})
            if sub:values.extend(menus(sub,path))
        return values
    def click(hwnd): user.PostMessageW(hwnd,0xf5,0,0);time.sleep(.4)
    def button(dialog, wanted):
        return next((item['hwnd'] for item in children(dialog) if item['text'].replace('&','').strip().casefold() in wanted and ('button' in item['class'].casefold() or 'btn' in item['class'].casefold())),None)
    with tempfile.TemporaryDirectory(prefix='qc-native-schema-') as temporary:
        root=Path(temporary).resolve();ini=root/'Moba.ini';source=root/'source.mxtsessions'
        row=core.normalize({**core.new_row(core.DEFAULTS),'name':'QC Schema','host':'127.0.0.1','port':'1'})
        source.write_bytes(b'[SharedSettings]\r\nAllowedEditors=*\r\n'+core.export_bytes([row]))
        ini.write_bytes(b'[Misc]\r\nSingleInstance=1\r\nAllowMultiInstances=0\r\nConfirmExit=0\r\n')
        target=integration.Target(str(args.exe.resolve()),str(ini),str(ini))
        process=subprocess.Popen([str(args.exe),'-i',str(ini),'-config','-noX']);owned={process.pid}
        try:
            hwnd=integration.wait_for_window(target);owned.update(integration.matching_pids(target))
            import moba_ui
            deadline=time.monotonic()+25
            while True:
                ready=False
                try:
                    api,pid,trees=moba_ui.native_trees(hwnd)
                    for tree_hwnd in trees:
                        with moba_ui.Tree(api,tree_hwnd,pid) as tree:
                            ready=any(path==('User sessions',) for _,path in tree.nodes()) or ready
                except (ValueError,OSError):pass
                if ready:break
                if time.monotonic()>deadline:raise ValueError('Native main tree not ready')
                time.sleep(.2)
            time.sleep(5)
            visible=dialogs(integration.matching_pids(target),hwnd)
            report['configuration']=visible
            config=next((item['hwnd'] for item in visible if 'configuration' in item['text'].casefold()),None)
            shared_button=next((item['hwnd'] for item in children(config) if 'shared' in item['text'].casefold() and ('button' in item['class'].casefold() or 'btn' in item['class'].casefold())),None) if config else None
            items=menus(user.GetMenu(hwnd));report['sharedMenus']=[item for item in items if 'shared' in ' '.join(item['path']).casefold()]
            panels=([item for item in children(config) if item['class'].casefold().endswith('panel') and 200<item['bounds'][2]-item['bounds'][0]<400 and 140<item['bounds'][3]-item['bounds'][1]<200] if config else [])
            if shared_button:
                click(shared_button)
            elif panels:
                # The documented General-tab action is a graphic control in
                # this native panel, not a separate HWND. Isolated CI only.
                panel=panels[0]['hwnd'];point=W.POINT(80,110)
                user.ClientToScreen.argtypes=[W.HWND,ctypes.POINTER(W.POINT)]
                user.WindowFromPoint.argtypes=[W.POINT];user.WindowFromPoint.restype=W.HWND
                user.ClientToScreen(panel,ctypes.byref(point))
                report['generalPanelPoint']=[point.x,point.y]
                if user.WindowFromPoint(point)!=panel:raise ValueError('CI graphic action target changed')
                user.SetCursorPos(point.x,point.y);user.mouse_event(2,0,0,0,0);user.mouse_event(4,0,0,0,0)
                time.sleep(.4)
            elif report['sharedMenus']:
                entry=next(item for item in report['sharedMenus'] if 'manage' in ' '.join(item['path']).casefold())
                user.PostMessageW(hwnd,0x111,entry['id'],0)
            else:
                # CI-owned 96-DPI default Moba layout, verified in the captures.
                # The product uses exact control handles and never this route.
                user.SetWindowPos.argtypes=[W.HWND,W.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,W.UINT]
                user.ClientToScreen.argtypes=[W.HWND,ctypes.POINTER(W.POINT)]
                user.WindowFromPoint.argtypes=[W.POINT];user.WindowFromPoint.restype=W.HWND
                user.GetForegroundWindow.restype=W.HWND
                user.SetWindowPos(hwnd,W.HWND(-1),0,0,0,0,0x43);time.sleep(.2)
                point=W.POINT(330,-10);user.ClientToScreen(hwnd,ctypes.byref(point))
                report['menuPoint']=[point.x,point.y];report['mainInfo']=info(hwnd)
                pointed=user.WindowFromPoint(point);owner=W.DWORD();user.GetWindowThreadProcessId(pointed,ctypes.byref(owner))
                if owner.value not in integration.matching_pids(target):raise ValueError('CI menu click is outside owned Moba')
                user.SetCursorPos(point.x,point.y);user.mouse_event(2,0,0,0,0);user.mouse_event(4,0,0,0,0);time.sleep(.2)
                from PySide6.QtWidgets import QApplication
                capture_app=QApplication.instance() or QApplication([]);capture_app.processEvents()
                capture_app.primaryScreen().grabWindow(0).save('qa/shared-menu.png')
                for key in (0x4d,0x0d):
                    owner=W.DWORD();user.GetWindowThreadProcessId(user.GetForegroundWindow(),ctypes.byref(owner))
                    if owner.value not in integration.matching_pids(target):raise ValueError('CI keyboard target changed')
                    user.keybd_event(key,0,0,0);user.keybd_event(key,0,2,0);time.sleep(.2)
            time.sleep(.6)
            current=dialogs(integration.matching_pids(target),hwnd);report['manager']=current
            if not current or 'shared' not in current[0]['text'].casefold():raise ValueError('Expected shared-session manager')
            manager=current[0]['hwnd']
            manage=button(manager,{'manage existing shared sessions'})
            if manage:
                click(manage);current=dialogs(integration.matching_pids(target),hwnd);report['manager']=current
                manager=next(item['hwnd'] for item in current if 'shared' in item['text'].casefold())
            add=button(manager,{'add','add...'})
            if not add:raise ValueError('No Add button')
            click(add);current=dialogs(integration.matching_pids(target),hwnd);report['editor']=current
            editor=next((item['hwnd'] for item in current if item['hwnd']!=manager and 'shared' in item['text'].casefold()),manager)
            locations=[item for item in children(editor) if 'groupbox' in item['class'].casefold() and 'location' in item['text'].casefold()]
            if locations:
                backend=next(item['hwnd'] for item in children(locations[0]['hwnd']) if 'combobox' in item['class'].casefold())
                result=ctypes.c_size_t();user.SendMessageTimeoutW(backend,0x146,0,0,3,2000,ctypes.byref(result))
                choices=[]
                for index in range(result.value):
                    label=ctypes.create_unicode_buffer(512)
                    user.SendMessageTimeoutW(backend,0x148,index,ctypes.addressof(label),3,2000,ctypes.byref(result));choices.append(label.value)
                report['backends']=choices
                local=next(index for index,value in enumerate(choices) if 'folder' in value.casefold() or value.casefold() in ('file','local file'))
                user.SendMessageTimeoutW(backend,0x14e,local,0,3,2000,ctypes.byref(result))
                user.GetParent.argtypes=[W.HWND];user.GetParent.restype=W.HWND
                user.GetDlgCtrlID.argtypes=[W.HWND]
                user.SendMessageTimeoutW(user.GetParent(backend),0x111,0x10000|(user.GetDlgCtrlID(backend)&0xffff),backend,3,2000,ctypes.byref(result));time.sleep(.2)
                report['localEditor']=children(editor)
            user.IsWindowEnabled.argtypes=[W.HWND]
            fields=sorted([item for item in children(editor) if item['class'].casefold() in ('tedit','tmaskedit','tsedit','tsmaskedit','tsfilenameedit','tsdirectoryedit') and user.IsWindowEnabled(item['hwnd']) and not item['text'].isdigit()],key=lambda item:(item['bounds'][1],item['bounds'][0]))
            if len(fields)!=2:raise ValueError('Expected two local-file editor fields')
            for item,value in zip(fields,('QC Shared',str(source))):
                result=ctypes.c_size_t();buffer=ctypes.create_unicode_buffer(value)
                if not user.SendMessageTimeoutW(item['hwnd'],0xc,0,ctypes.addressof(buffer),3,2000,ctypes.byref(result)):raise ValueError('SetText failed')
            ok=button(editor,{'ok','save','save and apply'})
            if not ok:raise ValueError('No editor Save button')
            click(ok);report['afterEditor']=dialogs(integration.matching_pids(target),hwnd)
            save=button(manager,{'ok','save','save and apply','apply','close'})
            if save:click(save)
            report['afterApply']=dialogs(integration.matching_pids(target),hwnd)
            cancel_manager=button(manager,{'cancel','close'})
            if cancel_manager:click(cancel_manager)
            if config:
                config_ok=button(config,{'ok','save and apply'})
                if config_ok:click(config_ok)
            integration.request_normal_close(integration.matching_pids(target))
            deadline=time.monotonic()+10
            while integration.matching_pids(target) and time.monotonic()<deadline:time.sleep(.1)
            report['cleanExit']=not integration.matching_pids(target)
            raw=ini.read_bytes();report['fixtureIni']=str(ini);report['fixtureSource']=str(source)
            report['iniTemplate']=integration.decode(raw)
        except Exception as exc:
            report['error']=str(exc)
            try:
                from PySide6.QtWidgets import QApplication
                capture_app=QApplication.instance() or QApplication([]);capture_app.processEvents()
                capture_app.primaryScreen().grabWindow(0).save('qa/shared-result.png')
            except Exception:pass
        finally:
            owned.update(integration.matching_pids(target))
            for pid in owned:subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],capture_output=True)
    output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
