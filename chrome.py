import ctypes
import queue
import threading
from ctypes import wintypes

from vision import USER32


USER32.GetWindowRect.argtypes = wintypes.HWND, ctypes.POINTER(wintypes.RECT)
USER32.GetWindowRect.restype = wintypes.BOOL
USER32.SetWindowRgn.argtypes = (wintypes.HWND, wintypes.HRGN, wintypes.BOOL)
USER32.SetWindowRgn.restype = ctypes.c_int
USER32.LoadImageW.argtypes = (wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                             ctypes.c_int, ctypes.c_int, wintypes.UINT)
USER32.LoadImageW.restype = wintypes.HANDLE
USER32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
USER32.SendMessageW.restype = ctypes.c_ssize_t
GDI32 = ctypes.WinDLL("gdi32", use_last_error=True)
GDI32.CreateRoundRectRgn.argtypes = (ctypes.c_int,) * 6
GDI32.CreateRoundRectRgn.restype = wintypes.HRGN
GDI32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
GDI32.DeleteObject.restype = wintypes.BOOL

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
OVERLAY_HOTKEY_ID = 1
OVERLAY_PAGE_UP = 2
OVERLAY_PAGE_DOWN = 3
CONTROL_SHIFT_NO_REPEAT = 0x4006
VK_F8 = 0x77
VK_PAGE_UP = 0x21
VK_PAGE_DOWN = 0x22
WM_SETICON = 0x0080
USER32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
USER32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
USER32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
USER32.GetMessageW.restype = ctypes.c_int
USER32.PeekMessageW.argtypes = (*USER32.GetMessageW.argtypes, wintypes.UINT)
USER32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


def set_window_corners(hwnd, width, height, radius):
    if not radius:
        return bool(USER32.SetWindowRgn(hwnd, None, True))
    diameter = min(radius * 2, width, height)
    if diameter < 2:
        return False
    region = GDI32.CreateRoundRectRgn(0, 0, width + 1, height + 1, diameter, diameter)
    if not region:
        return False
    if USER32.SetWindowRgn(hwnd, region, True):
        return True  # Windows now owns the region.
    GDI32.DeleteObject(region)
    return False


class OverlayPlacement:
    def __init__(self, move):
        self.move = move
        self.relative = None
        self.on_finish = None
        self.area = None
        self.current = None
        self.grab = None

    def restore(self, value):
        if (isinstance(value, (list, tuple)) and len(value) == 2
                and all(type(part) in (int, float) and 0 <= part <= 1 for part in value)):
            self.relative = tuple(value)

    def locate(self, client, width, height, default, *, preview=False):
        left, top, right, bottom = client
        max_x, max_y = max(left, right - width), max(top, bottom - height)
        if self.relative is None:
            x, y = default
        else:
            x = left + round(self.relative[0] * (max_x - left))
            y = top + round(self.relative[1] * (max_y - top))
        position = max(left, min(max_x, x)), max(top, min(max_y, y))
        if not preview:
            self.area = left, top, max_x, max_y
            self.current = position
        return position

    def clamp(self, x, y):
        left, top, max_x, max_y = self.area
        return max(left, min(max_x, x)), max(top, min(max_y, y))

    def bind(self, *widgets, can_drag=None):
        for widget in widgets:
            if can_drag is None:
                widget.configure(cursor="fleur")
            else:
                widget.bind("<Motion>", lambda event: event.widget.configure(
                    cursor="fleur" if self.grab or can_drag(event) else "arrow"), add="+")
            widget.bind("<ButtonPress-1>", lambda event: self.start(event)
                        if can_drag is None or can_drag(event) else None, add="+")
            widget.bind("<B1-Motion>", self.drag, add="+")
            widget.bind("<ButtonRelease-1>", self.finish, add="+")

    def start(self, event):
        if self.current is not None:
            self.grab = event.x_root - self.current[0], event.y_root - self.current[1], self.relative

    def drag(self, event):
        if self.grab is None:
            return
        dx, dy, _ = self.grab
        x, y = self.clamp(event.x_root - dx, event.y_root - dy)
        if (x, y) != self.current:
            left, top, max_x, max_y = self.area
            self.relative = (x - left) / max(1, max_x - left), (y - top) / max(1, max_y - top)
            self.current = x, y
            self.move(x, y)

    def finish(self, _=None):
        grab, self.grab = self.grab, None
        if grab and grab[2] != self.relative and self.on_finish is not None:
            self.on_finish()

    def hide(self):
        self.finish()
        self.current = None


def set_taskbar_identity():
    setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
    setter.argtypes = (wintypes.LPCWSTR,)
    setter.restype = ctypes.c_long
    return setter("SpiralBossOverlay.Wizard101") == 0


class OverlayHotkey:
    def __init__(self):
        self.presses = queue.SimpleQueue()
        self.stop = threading.Event()
        self.available = False
        self.can_page = False
        self.thread_id = None
        self.thread = threading.Thread(target=self.listen, name="Overlay hotkey", daemon=True)
        self.thread.start()

    def listen(self):
        message = wintypes.MSG()
        USER32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
        self.thread_id = threading.get_native_id()
        shortcuts = {OVERLAY_HOTKEY_ID: VK_F8, OVERLAY_PAGE_UP: VK_PAGE_UP, OVERLAY_PAGE_DOWN: VK_PAGE_DOWN}
        registered = {
            key for key, code in shortcuts.items()
            if USER32.RegisterHotKey(None, key, CONTROL_SHIFT_NO_REPEAT, code)
        }
        if not registered:
            return
        self.available = OVERLAY_HOTKEY_ID in registered
        self.can_page = {OVERLAY_PAGE_UP, OVERLAY_PAGE_DOWN} <= registered
        try:
            while not self.stop.is_set() and USER32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == WM_HOTKEY and message.wParam in registered:
                    self.presses.put(message.wParam)
        finally:
            for key in registered:
                USER32.UnregisterHotKey(None, key)
            self.available = False
            self.can_page = False

    def close(self):
        self.stop.set()
        if self.thread_id is not None:
            USER32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
        self.thread.join(timeout=.25)


class WindowChrome:
    def __init__(self, root, icon_path=None):
        self.root = root
        self.icons = ()
        if icon_path and icon_path.is_file():
            self.icons = tuple((kind, icon) for kind, size in ((0, 32), (1, 64))
                               if (icon := USER32.LoadImageW(None, str(icon_path), 1, size, size, 0x0010)))
        self.handle = None
        self.drag_offset = None
        self.resize_origin = None
        self.corner_geometry = None
        self.root.bind("<Map>", self.on_map, add="+")
        self.root.bind("<Configure>", self.on_configure, add="+")

    def on_map(self, event):
        if event.widget is self.root:
            self.remove_caption()
            self.update_corners()

    def on_configure(self, event):
        if event.widget is self.root:
            self.update_corners()

    def remove_caption(self):
        hwnd = USER32.GetAncestor(self.root.winfo_id(), 2)
        if not hwnd:
            return
        self.handle = hwnd
        for kind, icon in self.icons:
            USER32.SendMessageW(hwnd, WM_SETICON, kind, icon)
        style = USER32.GetWindowLongW(hwnd, GWL_STYLE)
        frame = WS_CAPTION | WS_THICKFRAME
        if style & frame:
            USER32.SetWindowLongW(hwnd, GWL_STYLE, style & ~frame)
            USER32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                                SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        dwm.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        no_border = wintypes.DWORD(0xFFFFFFFE)
        dwm(hwnd, 34, ctypes.byref(no_border), ctypes.sizeof(no_border))

    def update_corners(self):
        if self.handle is None:
            return
        bounds = wintypes.RECT()
        if not USER32.GetWindowRect(self.handle, ctypes.byref(bounds)):
            return
        width, height = bounds.right - bounds.left, bounds.bottom - bounds.top
        dpi = USER32.GetDpiForWindow(self.handle) or 96
        radius = round(16 * dpi / 96) if self.root.state() == "normal" else 0
        geometry = self.handle, width, height, radius
        if geometry != self.corner_geometry:
            self.corner_geometry = geometry
            if not set_window_corners(*geometry):
                self.corner_geometry = None

    def bind_drag(self, *widgets):
        for widget in widgets:
            widget.bind("<ButtonPress-1>", self.start_drag)
            widget.bind("<B1-Motion>", self.drag)
            widget.bind("<ButtonRelease-1>", self.end_drag)
            widget.bind("<Double-Button-1>", self.toggle_maximize)

    def start_drag(self, event):
        self.drag_offset = None
        if self.handle is None or self.root.state() != "normal":
            return
        box = wintypes.RECT()
        if USER32.GetWindowRect(self.handle, ctypes.byref(box)):
            self.drag_offset = (event.x_root - box.left, event.y_root - box.top)

    def drag(self, event):
        if self.drag_offset is not None:
            dx, dy = self.drag_offset
            USER32.SetWindowPos(self.handle, None, event.x_root - dx, event.y_root - dy, 0, 0,
                                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)

    def end_drag(self, _):
        self.drag_offset = None

    def bind_resize(self, grip):
        grip.bind("<ButtonPress-1>", self.start_resize)
        grip.bind("<B1-Motion>", self.resize)
        grip.bind("<ButtonRelease-1>", lambda _: setattr(self, "resize_origin", None))

    def start_resize(self, event):
        if self.root.state() == "normal":
            self.resize_origin = (event.x_root, event.y_root, self.root.winfo_width(), self.root.winfo_height())

    def resize(self, event):
        if self.resize_origin and self.root.state() == "normal":
            x, y, width, height = self.resize_origin
            min_width, min_height = self.root.minsize()
            width = max(min_width, width + event.x_root - x)
            height = max(min_height, height + event.y_root - y)
            self.root.geometry(f"{width}x{height}")

    def toggle_maximize(self, *_):
        self.drag_offset = None
        current = self.root.state()
        self.root.state("normal" if current == "zoomed" else "zoomed")
        self.root.after_idle(self.update_corners)
        return "break"
