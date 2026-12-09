"""Open a stored bookmark through its exact native tree control.

No global keyboard/mouse input or new Moba process. TVM_GETITEM uses a small,
non-executable buffer allocated for this query in the control's process. Only
that buffer is read; application memory and credential stores aren't inspected.
"""
import ctypes
from contextlib import contextmanager
from ctypes import wintypes as W
import os
import struct
import time


CHARS = 2048


def item_buffer(item, text_address, bits):
    if bits == 32:
        return struct.pack('<IIIIIiiiiI', 1, item & 0xffffffff, 0, 0,
                           text_address, CHARS, 0, 0, 0, 0)
    return struct.pack('<I4xQIIQiiiiQ', 1, item, 0, 0, text_address, CHARS, 0, 0, 0, 0)


def matches_path(path, wanted, roots):
    relative = tuple(part.casefold() for folder in path[1:-1] for part in folder.split('\\')) + (path[-1].casefold(),)
    return path[0].casefold() in roots and relative == wanted


class Tree:
    def __init__(self, user, hwnd, pid):
        self.user, self.hwnd, self.pid = user, hwnd, pid
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        k = self.kernel
        k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]; k.OpenProcess.restype = W.HANDLE
        k.CloseHandle.argtypes = [W.HANDLE]
        k.IsWow64Process.argtypes = [W.HANDLE, ctypes.POINTER(W.BOOL)]
        k.VirtualAllocEx.argtypes = [W.HANDLE, W.LPVOID, ctypes.c_size_t, W.DWORD, W.DWORD]
        k.VirtualAllocEx.restype = W.LPVOID
        k.VirtualFreeEx.argtypes = [W.HANDLE, W.LPVOID, ctypes.c_size_t, W.DWORD]
        k.ReadProcessMemory.argtypes = [W.HANDLE, W.LPCVOID, W.LPVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k.WriteProcessMemory.argtypes = [W.HANDLE, W.LPVOID, W.LPCVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        self.process, self.address, self.pending = None, None, False

    def __enter__(self):
        self.process = self.kernel.OpenProcess(0x1038, False, self.pid)
        if not self.process:
            raise ValueError('MobaXterm 세션 목록에 접근하지 못했습니다. 두 앱의 실행 권한을 확인하세요.')
        try:
            wow = W.BOOL()
            if not self.kernel.IsWow64Process(self.process, ctypes.byref(wow)):
                raise OSError('Process architecture unavailable')
            self.bits = 32 if ctypes.sizeof(ctypes.c_void_p) == 4 or wow.value else 64
            self.address = self.kernel.VirtualAllocEx(self.process, None, 8192, 0x3000, 4)
            if not self.address:
                raise OSError('Control query buffer unavailable')
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        # On a timed-out native pointer message, retain this tiny data buffer
        # until Moba exits so a delayed control callback can't use freed memory.
        if self.address and not self.pending:
            self.kernel.VirtualFreeEx(self.process, self.address, 0, 0x8000)
        if self.process:
            self.kernel.CloseHandle(self.process)
        self.address = self.process = None

    def send(self, message, wparam=0, lparam=0):
        result = ctypes.c_size_t()
        if not self.user.SendMessageTimeoutW(self.hwnd, message, wparam, lparam, 3, 1500, ctypes.byref(result)):
            self.pending = True
            raise ValueError('MobaXterm 세션 목록이 응답하지 않습니다. 열린 확인창을 처리한 뒤 다시 열어주세요.')
        return result.value & (0xffffffff if self.bits == 32 else 0xffffffffffffffff)

    def text(self, item):
        raw = item_buffer(item, self.address + 128, self.bits)
        written = ctypes.c_size_t()
        if not self.kernel.WriteProcessMemory(self.process, self.address, raw, len(raw), ctypes.byref(written)) or written.value != len(raw):
            raise OSError('Native control query failed')
        if not self.send(0x113e, 0, self.address):  # TVM_GETITEMW, TVIF_TEXT
            raise ValueError('MobaXterm 세션 목록이 바뀌었습니다. 다시 열어주세요.')
        data, count = ctypes.create_string_buffer(CHARS * 2), ctypes.c_size_t()
        if not self.kernel.ReadProcessMemory(self.process, self.address + 128, data, len(data), ctypes.byref(count)) or count.value != len(data):
            raise OSError('Native control result unavailable')
        return data.raw.decode('utf-16-le').split('\0', 1)[0]

    def root_names(self):
        item, seen = self.send(0x110a, 0), set()
        while item:
            if item in seen or len(seen) >= 2000:
                raise ValueError('MobaXterm 목록의 최상위 폴더를 확인하지 못했습니다.')
            seen.add(item)
            yield self.text(item)
            item = self.send(0x110a, 1, item)

    def nodes(self):
        stack = [(self.send(0x110a, 0), ())]  # TVGN_ROOT
        visited = set()
        deadline = time.monotonic() + 12
        while stack:
            item, parent = stack.pop()
            if not item:
                continue
            if item in visited or len(visited) >= 20000 or time.monotonic() > deadline:
                raise ValueError('MobaXterm 세션 목록을 확인하지 못했습니다. 목록을 정리한 뒤 다시 열어주세요.')
            visited.add(item)
            path = (*parent, self.text(item))
            yield item, path
            stack.append((self.send(0x110a, 1, item), parent))  # TVGN_NEXT
            stack.append((self.send(0x110a, 4, item), path))  # TVGN_CHILD

    def path(self, item):
        parts, seen = [], set()
        while item:
            if item in seen or len(seen) >= 512:
                raise ValueError('MobaXterm 폴더 경로를 확인하지 못했습니다.')
            seen.add(item)
            parts.append(self.text(item))
            item = self.send(0x110a, 3, item)  # TVGN_PARENT
        return tuple(reversed(parts))


def native_trees(hwnd):
    if os.name != 'nt':
        raise ValueError('MobaXterm 세션 열기는 Windows에서 사용할 수 있습니다.')
    user = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    user.EnumChildWindows.argtypes = [W.HWND, callback_type, W.LPARAM]
    user.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    user.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, ctypes.POINTER(ctypes.c_size_t)]
    user.SendMessageTimeoutW.restype = W.LPARAM
    user.SendNotifyMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    pid = W.DWORD(); user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    controls = []
    @callback_type
    def collect(control, _):
        owner, kind = W.DWORD(), ctypes.create_unicode_buffer(256)
        user.GetWindowThreadProcessId(control, ctypes.byref(owner))
        user.GetClassNameW(control, kind, len(kind))
        if owner.value == pid.value and 'treeview' in kind.value.casefold():
            controls.append(control)
        return True
    user.EnumChildWindows(hwnd, collect, 0)
    return user, pid.value, controls


@contextmanager
def focus_tree(user, main, control):
    # Set focus in the target GUI's own input queue. This also works when
    # Windows refuses foreground activation; no system-wide key is injected.
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetCurrentThreadId.restype = W.DWORD
    user.IsWindowEnabled.argtypes = [W.HWND]
    user.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
    user.SetFocus.argtypes = [W.HWND]; user.SetFocus.restype = W.HWND
    user.GetFocus.restype = W.HWND
    user.PeekMessageW.argtypes = [ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT]
    if not user.IsWindowEnabled(main):
        raise ValueError('MobaXterm에 열린 확인창을 처리한 뒤 다시 열어주세요.')
    pid = W.DWORD()
    target_thread = user.GetWindowThreadProcessId(control, ctypes.byref(pid))
    own_thread = kernel.GetCurrentThreadId()
    message = W.MSG(); user.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
    attached = own_thread != target_thread
    if attached and not user.AttachThreadInput(own_thread, target_thread, True):
        raise ValueError('MobaXterm 연결 목록을 활성화하지 못했습니다.')
    try:
        user.SetFocus(control)
        if user.GetFocus() != control:
            raise ValueError('MobaXterm 연결 목록에 초점을 맞추지 못했습니다.')
        yield
    finally:
        if attached:
            user.AttachThreadInput(own_thread, target_thread, False)


def open_bookmark(hwnd, row, *, roots=('User sessions', 'Sessions'), verify=lambda: True):
    wanted = tuple(part.casefold() for part in [*filter(None, row['folder'].split('\\')), row['name']])
    allowed = {root.casefold() for root in roots if root}
    deadline = time.monotonic() + 12
    while True:
        if not verify():
            raise ValueError('MobaXterm 세션이 바뀌었습니다. 다시 확인하세요.')
        user, pid, controls = native_trees(hwnd)
        matches = []
        for control in controls:
            with Tree(user, control, pid) as tree:
                if not any(name.casefold() in allowed for name in tree.root_names()):
                    continue
                for item, path in tree.nodes():
                    if matches_path(path, wanted, allowed):
                        matches.append((control, item, path))
        if len(matches) > 1:
            raise ValueError('MobaXterm 목록에 같은 세션이 여러 개 있습니다. 이름을 구분하세요.')
        if matches:
            break
        if time.monotonic() >= deadline:
            raise ValueError('MobaXterm 목록에서 해당 세션을 확인하지 못했습니다. 세션 목록이 열린 뒤 다시 시도하세요.')
        time.sleep(.15)
    control, item, path = matches[0]
    with Tree(user, control, pid) as tree:
        if tree.path(item) != path or not verify():
            raise ValueError('열기 전에 MobaXterm 세션이 바뀌었습니다. 다시 확인하세요.')
        if not tree.send(0x110b, 9, item) or tree.send(0x110a, 9) != item:  # Select/caret
            raise ValueError('MobaXterm에서 세션을 선택하지 못했습니다.')
        if tree.path(item) != path:
            raise ValueError('선택한 MobaXterm 세션이 바뀌었습니다.')
        with focus_tree(user, hwnd, control):
            # Dispatch directly while the exact control owns focus. A native
            # RDP password dialog can keep its handler open; that timeout is an
            # accepted open request, with no credential entry or forced close.
            result = ctypes.c_size_t()
            ctypes.set_last_error(0)
            accepted = user.SendMessageTimeoutW(control, 0x100, 13, 0x001c0001, 3, 1200, ctypes.byref(result))
            if not accepted and ctypes.get_last_error() not in (0, 1460):
                raise ValueError('MobaXterm 세션 열기 요청을 전달하지 못했습니다.')
            user.SendNotifyMessageW(control, 0x101, 13, 0xc01c0001)
    return {'nativeTreeSelection': True}
