import base64
import ctypes
import math
import struct
import sys
import tkinter as tk
import zlib
from ctypes import wintypes
from pathlib import Path
from tkinter import ttk


BG = '#0c1015'
SURFACE = '#151e27'
INSET = '#0f171f'
RAISED = '#1d2934'
LINE = '#2b3f4b'
INK = '#f1f6f8'
MUTED = '#a7bac4'
LIME = '#c4fa55'
CYAN = '#72e4f7'
HOVER = '#deff8d'


def enable_windows_dpi():
    if sys.platform == 'win32':
        # The Python window process owns the widgets. Set this before creating Tk.
        user = ctypes.windll.user32
        set_dpi = getattr(user, 'SetProcessDpiAwarenessContext', None)
        if set_dpi:
            set_dpi.argtypes = [ctypes.c_void_p]
            set_dpi(ctypes.c_void_p(-2))
        else:
            user.SetProcessDPIAware()


def pixels(widget, value):
    return max(1, round(value * max(1.0, widget.winfo_fpixels('1i') / 96)))


def rounded_image(widget, width, height, radius, color, border, stroke=1, matte=None):
    def rgb(hex_color):
        return tuple(bytes.fromhex(hex_color.lstrip('#')))

    fill, frame = rgb(color), rgb(border)
    background = rgb(matte) if matte else None
    scan = bytearray()
    for y in range(height):
        scan.append(0)
        for x in range(width):
            dx = max(radius - x - 0.5, x + 0.5 - (width - radius))
            dy = max(radius - y - 0.5, y + 0.5 - (height - radius))
            distance = math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius
            coverage = min(1.0, max(0.0, 0.5 - distance))
            inner = min(1.0, max(0.0, 0.5 - stroke - distance))
            blend = inner / coverage if coverage else 0
            shaded = [base + (middle - base) * blend for base, middle in zip(frame, fill)]
            if background:
                scan.extend(round(base + (middle - base) * coverage) for base, middle in zip(background, shaded))
                scan.append(255)
            else:
                scan.extend(round(channel) for channel in shaded)
                scan.append(round(255 * coverage))

    def chunk(tag, payload):
        return (struct.pack('>I', len(payload)) + tag + payload +
                struct.pack('>I', zlib.crc32(tag + payload)))

    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)) +
           chunk(b'IDAT', zlib.compress(scan)) + chunk(b'IEND', b''))
    return tk.PhotoImage(master=widget, data=base64.b64encode(png), format='png')


def panel_corners(widget, radius, color, border, stroke):
    root = widget._root()
    cache = getattr(root, '_pera_corners', None)
    if cache is None:
        cache = root._pera_corners = {}
    key = (radius, color, border, stroke)
    if key not in cache:
        source = rounded_image(widget, radius * 2, radius * 2, radius, color, border, stroke)
        corners = []
        for x, y in ((0, 0), (radius, 0), (0, radius), (radius, radius)):
            image = tk.PhotoImage(master=widget, width=radius, height=radius)
            widget.tk.call(image.name, 'copy', source.name, '-from', x, y, x+radius, y+radius)
            corners.append(image)
        cache[key] = tuple(corners)
    return cache[key]


class Panel(tk.Frame):
    def __init__(self, parent, *, color=SURFACE, padding=(18, 15), border=LINE, radius=25):
        super().__init__(parent, bg=parent.cget('bg'))
        self.radius = pixels(parent, radius)
        self.stroke = pixels(parent, 1)
        self.size = None
        self.art = tk.Canvas(self, bg=self.cget('bg'), highlightthickness=0, borderwidth=0)
        self.art.place(x=0, y=0, relwidth=1, relheight=1)
        self.rectangles = [self.art.create_rectangle(0, 0, 0, 0, fill=fill, width=0)
                           for fill in (border, border, color, color)]
        self.corners = panel_corners(self, self.radius, color, border, self.stroke)
        self.parts = [self.art.create_image(0, 0, anchor='nw', image=corner) for corner in self.corners]
        self.body = tk.Frame(self, bg=color)
        self.body.pack(fill='both', expand=True, padx=pixels(parent, padding[0]), pady=pixels(parent, padding[1]))
        self.bind('<Configure>', self.paint)

    def paint(self, event):
        w, h = event.width, event.height
        r, stroke = self.radius, self.stroke
        if (w, h) == self.size or w < 4 or h < 4:
            return
        self.size = w, h
        if min(w, h) < r*2:
            self.paint_compact(w, h, stroke)
            return
        for item in self.parts:
            self.art.itemconfigure(item, state='normal')
        bounds = ((r, 0, w-r, h), (0, r, w, h-r),
                  (r, stroke, w-r, h-stroke), (stroke, r, w-stroke, h-r))
        for item, coords in zip(self.rectangles, bounds):
            self.art.coords(item, *coords)
        for item, coords in zip(self.parts, ((0, 0), (w-r, 0), (0, h-r), (w-r, h-r))):
            self.art.coords(item, *coords)

    def paint_compact(self, width, height, stroke):
        for item in self.parts:
            self.art.itemconfigure(item, state='hidden')
        self.art.coords(self.rectangles[0], 0, 0, width, height)
        self.art.coords(self.rectangles[1], 0, 0, 0, 0)
        self.art.coords(self.rectangles[2], stroke, stroke, width-stroke, height-stroke)
        self.art.coords(self.rectangles[3], 0, 0, 0, 0)


def install_theme(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    root.option_add('*Font', 'Segoe\\ UI 10')
    root.option_add('*TCombobox*Listbox.background', INSET)
    root.option_add('*TCombobox*Listbox.foreground', INK)
    root.option_add('*TCombobox*Listbox.selectBackground', LINE)
    root.option_add('*TCombobox*Listbox.selectForeground', INK)
    root._pera_tiles = []

    def element(name, palettes):
        r, stroke = pixels(root, 11), pixels(root, 1)
        size = r * 2 + 3
        pictures = [rounded_image(root, size, size, r, *colors, stroke, matte=SURFACE) for colors in palettes]
        root._pera_tiles.extend(pictures)
        style.element_create(name, 'image', pictures[0], ('disabled', pictures[3]),
                             ('pressed', pictures[2]), ('selected', pictures[2]), ('active', pictures[1]),
                             border=r, sticky='nsew')

    element('Pera.Button', [(RAISED, LINE), ('#263942', CYAN), ('#28381f', LIME), (SURFACE, LINE)])
    element('Pera.Accent', [(LIME, LIME), (HOVER, HOVER), ('#a5d943', LIME), (RAISED, LINE)])
    element('Pera.Group', [(INSET, LINE), ('#1c2e37', CYAN), ('#233638', LIME), (INSET, LINE)])

    for style_name, element_name, padding, color in (
        ('TButton', 'Pera.Button', (13, 4), INK),
        ('Accent.TButton', 'Pera.Accent', (18, 6), '#142006'),
        ('Group.TButton', 'Pera.Group', (14, 5), INK),
        ('Segment.TRadiobutton', 'Pera.Button', (13, 3), INK),
    ):
        face = 'Radiobutton.label' if style_name.endswith('TRadiobutton') else 'Button.label'
        style.layout(style_name, [(element_name, {'sticky': 'nsew', 'children': [
            ('Button.padding', {'sticky': 'nsew', 'children': [('Button.focus', {'sticky': 'nsew',
                'children': [(face, {'sticky': 'nsew'})]})]})]})])
        style.configure(style_name, padding=padding, foreground=color,
                        font=('Segoe UI', 10, 'bold'), focuscolor=CYAN)
        style.map(style_name, foreground=[('disabled', '#81949f'), ('selected', LIME)] if 'Radio' in style_name else
                  [('disabled', '#81949f')])
    style.configure('Group.TButton', anchor='w', font=('Segoe UI', 11, 'bold'))
    style.configure('TCombobox', padding=(7, 6), bordercolor=LINE, lightcolor=INSET, darkcolor=INSET,
                    foreground=INK, background=SURFACE, arrowcolor=CYAN, selectbackground=LINE, selectforeground=INK)
    style.map('TCombobox', fieldbackground=[('readonly', INSET), ('disabled', SURFACE)],
              bordercolor=[('focus', CYAN)])
    style.configure('TEntry', padding=(8, 7), bordercolor=LINE, lightcolor=INSET, darkcolor=INSET,
                    fieldbackground=INSET, foreground=INK, insertcolor=INK)
    style.map('TEntry', bordercolor=[('focus', CYAN)])
    style.configure('TCheckbutton', background=SURFACE, foreground=INK, indicatorcolor=INSET)
    style.map('TCheckbutton', background=[('active', SURFACE)], indicatorcolor=[('selected', LIME)])
    style.configure('Vertical.TScrollbar', background=LINE, troughcolor=INSET, bordercolor=INSET,
                    darkcolor=LINE, lightcolor=LINE, arrowcolor=MUTED, gripcount=0, arrowsize=12)


def brand(parent, size=36):
    sizes = (48, 60, 72, 84, 96, 108, 120, 144, 168, 180, 216, 252, 288, 360, 432)
    chosen = min(sizes, key=lambda candidate: abs(candidate-pixels(parent, size)))
    path = Path(__file__).with_name('assets') / f'pera-{chosen}.png'
    mark = tk.Label(parent, bg=parent.cget('bg'), borderwidth=0, highlightthickness=0)
    mark._logo = tk.PhotoImage(master=mark, file=str(path))
    mark.configure(image=mark._logo)
    return mark


def work_area(window):
    if sys.platform == 'win32':
        area = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0):
            return area.left, area.top, area.right - area.left, area.bottom - area.top
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


class Workspace(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.minimum = pixels(parent, 670)
        self.viewport_height = 1
        self.content_height = 1
        self.offset = 0
        self.scroll = ttk.Scrollbar(self, command=self.scroll_to)
        self.scroll.pack(side='right', fill='y')
        self.viewport = tk.Frame(self, bg=BG)
        self.viewport.pack(side='left', fill='both', expand=True)
        self.body = tk.Frame(self.viewport, bg=BG)
        self.body.place(x=0, y=0, relwidth=1, height=self.minimum)
        self.viewport.bind('<Configure>', self.resize)
        self.winfo_toplevel().bind('<MouseWheel>', self.wheel, add='+')

    def resize(self, event):
        if self.viewport_height != event.height:
            self.viewport_height = event.height
            self.content_height = max(self.minimum, event.height)
            self.position(self.offset)

    def position(self, offset):
        self.offset = max(0, min(offset, self.content_height - self.viewport_height))
        self.body.place_configure(y=-self.offset, height=self.content_height)
        self.scroll.set(self.offset / self.content_height,
                        (self.offset + self.viewport_height) / self.content_height)

    def scroll_to(self, action, value, unit=None):
        if action == 'moveto':
            self.position(round(float(value) * self.content_height))
        elif action == 'scroll':
            step = self.viewport_height if unit == 'pages' else pixels(self, 40)
            self.position(self.offset + int(value) * step)

    def wheel(self, event):
        if self.winfo_ismapped() and self.content_height > self.viewport_height and not isinstance(event.widget, (tk.Text, ttk.Combobox)):
            steps = max(1, abs(event.delta)//120)
            self.scroll_to('scroll', -steps if event.delta > 0 else steps, 'units')


class Chrome:
    def __init__(self, window, title, close, *, main=False):
        self.window = window
        self.close = close
        self.main = main
        self.normal = None
        self.restoring = False
        self.geometry_job = None
        self.pending_geometry = None
        window.title(title)
        window.overrideredirect(True)
        window.configure(bg=BG)
        window.bind('<Escape>', lambda _: self.close() if not self.main else None)
        window.bind('<Alt-F4>', lambda _: self.close())
        self.shell = tk.Frame(window, bg=BG, highlightthickness=1, highlightbackground=LINE)
        self.shell.pack(fill='both', expand=True)
        bar = tk.Frame(self.shell, bg=INSET, height=pixels(window, 47))
        bar.pack(fill='x')
        bar.pack_propagate(False)
        controls = self.controls = tk.Frame(bar, bg=INSET)
        controls.pack(side='right', padx=(8, 12))
        if main:
            self.light(controls, '#ffc969', '−', self.minimize, 'Minimizar')
            self.light(controls, '#a6ea64', '+', self.maximize, 'Maximizar ou restaurar')
        self.light(controls, '#fe6a76', '×', close, 'Fechar')
        text = tk.Label(bar, text=title, bg=INSET, fg=INK, font=('Segoe UI', 10, 'bold'))
        text.pack(side='left', padx=(15, 0))
        for surface in (bar, text):
            surface.bind('<ButtonPress-1>', self.begin_drag)
            surface.bind('<B1-Motion>', self.drag)
            if main:
                surface.bind('<Double-Button-1>', lambda _: self.maximize())
        self.body = tk.Frame(self.shell, bg=BG)
        self.body.pack(fill='both', expand=True)
        if main:
            grip = tk.Label(self.shell, text='◢', bg=BG, fg=MUTED, cursor='size_nw_se', padx=2)
            grip.place(relx=1, rely=1, anchor='se')
            grip.bind('<ButtonPress-1>', self.resize_begin)
            grip.bind('<B1-Motion>', self.resize)
            window.after_idle(self.taskbar)
            window.bind('<Map>', self.on_map, add='+')

    @staticmethod
    def light(parent, color, symbol, action, name):
        w, h, diameter = (pixels(parent, value) for value in (23, 27, 16))
        item = tk.Canvas(parent, bg=INSET, width=w, height=h, highlightthickness=0,
                         cursor='hand2', takefocus=True, name=name.split()[0].lower())
        item.pack(side='left', padx=1)
        item._light = rounded_image(parent, diameter, diameter, diameter/2, color, color)
        item.create_image(w/2, h/2, image=item._light)
        glyph = item.create_text(w/2, h/2, text=symbol, fill='#20271c', font=('Segoe UI', 9, 'bold'), state='hidden')
        item.bind('<Enter>', lambda _: item.itemconfigure(glyph, state='normal'))
        item.bind('<Leave>', lambda _: item.itemconfigure(glyph, state='hidden'))
        item.bind('<FocusIn>', lambda _: item.itemconfigure(glyph, state='normal'))
        item.bind('<FocusOut>', lambda _: item.itemconfigure(glyph, state='hidden'))
        for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
            item.bind(event, lambda _: action())

    def begin_drag(self, event):
        self.drag_origin = event.x_root - self.window.winfo_x(), event.y_root - self.window.winfo_y()

    def drag(self, event):
        if self.normal is None:
            x, y = self.drag_origin
            self.schedule_geometry(f'{event.x_root-x:+d}{event.y_root-y:+d}')

    def resize_begin(self, event):
        self.resize_origin = event.x_root, event.y_root, self.window.winfo_width(), self.window.winfo_height()

    def resize(self, event):
        if self.normal is None:
            x, y, w, h = self.resize_origin
            mw, mh = self.window.minsize()
            self.schedule_geometry(f'{max(mw, w+event.x_root-x)}x{max(mh, h+event.y_root-y)}')

    def schedule_geometry(self, geometry):
        self.pending_geometry = geometry
        if self.geometry_job is None:
            self.geometry_job = self.window.after(16, self.apply_geometry)

    def apply_geometry(self):
        self.geometry_job = None
        geometry, self.pending_geometry = self.pending_geometry, None
        if geometry is not None and self.normal is None:
            self.window.geometry(geometry)

    def maximize(self):
        if self.normal:
            self.window.geometry(self.normal)
            self.normal = None
        else:
            self.normal = self.window.geometry()
            x, y, width, height = work_area(self.window)
            self.window.geometry(f'{width}x{height}{x:+d}{y:+d}')

    def taskbar(self):
        if sys.platform == 'win32' and self.window.winfo_exists():
            user = ctypes.windll.user32
            hwnd = self.native_handle()
            if hwnd:
                user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
                user.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
                style = user.GetWindowLongW(hwnd, -20)
                user.SetWindowLongW(hwnd, -20, (style & ~0x80) | 0x40000)

    def native_handle(self):
        user = ctypes.windll.user32
        user.GetParent.argtypes = [wintypes.HWND]
        user.GetParent.restype = wintypes.HWND
        return user.GetParent(self.window.winfo_id())

    def minimize(self):
        self.restoring = True
        self.window.overrideredirect(False)
        self.window.iconify()

    def on_map(self, event):
        if event.widget is self.window and self.restoring:
            self.restoring = False
            self.window.overrideredirect(True)
            self.window.after_idle(self.taskbar)


def popup(parent, title, *, width, height, close=None):
    window = tk.Toplevel(parent)
    window.transient(parent)
    ax, ay, aw, ah = work_area(parent)
    width, height = min(pixels(parent, width), aw), min(pixels(parent, height), ah)
    x = min(ax+aw-width, max(ax, parent.winfo_rootx() + (parent.winfo_width() - width)//2))
    y = min(ay+ah-height, max(ay, parent.winfo_rooty() + (parent.winfo_height() - height)//2))
    window.geometry(f'{width}x{height}+{x}+{y}')
    chrome = Chrome(window, title, close or window.destroy)
    return window, chrome.body


def present_modal(window, focus=None):
    def show(event=None):
        if event is not None and event.widget is not window:
            return
        window.lift()
        window.grab_set()
        (focus or window).focus_force()

    if window.winfo_viewable():
        show()
    else:
        window.bind('<Map>', show, add='+')


class Dialogs:
    def show(self, title, text, *, parent, ask=False, entry=False, show=''):
        window, body = popup(parent, title, width=520, height=315 if entry else 340)
        previous = parent.grab_current()
        result = None
        panel = Panel(body, padding=(16, 13))
        panel.pack(fill='both', expand=True, padx=12, pady=12)
        card = panel.body
        message = tk.Text(card, height=4, bg=SURFACE, fg=INK, wrap='word', relief='flat',
                          font=('Segoe UI', 11), highlightthickness=0, padx=2, pady=4)
        message.insert('1.0', text)
        message.configure(state='disabled', takefocus=False)
        message.pack(fill='both', expand=True)
        value = tk.StringVar()
        if entry:
            edit = ttk.Entry(card, textvariable=value, show=show)
            edit.pack(fill='x', pady=(3, 7))
            edit.focus_set()
        buttons = tk.Frame(card, bg=SURFACE)
        buttons.pack(fill='x', pady=(6, 0))

        def accept():
            nonlocal result
            result = value.get() if entry else True
            window.destroy()

        ttk.Button(buttons, text='Continuar' if entry or ask else 'OK', style='Accent.TButton',
                   command=accept).pack(side='right')
        if ask or entry:
            ttk.Button(buttons, text='Cancelar', command=window.destroy).pack(side='right', padx=7)
        window.bind('<Return>', lambda _: accept())
        present_modal(window, edit if entry else None)
        parent.wait_window(window)
        if previous and previous.winfo_exists():
            previous.grab_set()
        return result

    showwarning = show
    showinfo = show
    showerror = show

    def askyesno(self, title, text, *, parent):
        return self.show(title, text, parent=parent, ask=True) is True

    def askstring(self, title, text, *, parent, show=''):
        return self.show(title, text, parent=parent, entry=True, show=show)
