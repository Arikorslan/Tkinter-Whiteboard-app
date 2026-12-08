from __future__ import annotations

"""Boardly — practical Tkinter whiteboard for Windows and Linux."""

import base64
import copy
import io
import json
import math
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from urllib.parse import urlparse

try:
    from PIL import Image, ImageDraw, ImageFont, ImageTk
except ImportError:
    Image = ImageDraw = ImageFont = ImageTk = None

try:
    import asyncio
    import websockets
except ImportError:
    asyncio = websockets = None

APP_NAME = "Boardly"
BG = "#f5f7fa"
PANEL = "#f0f2f5"
INK = "#263341"
MUTED = "#6c7785"
BLUE = "#3478c5"
GRID = "#e6ebf0"
COLORS = ["#263341", "#d44b47", "#e67d32", "#d4a62b", "#3c9863", "#3197a5", "#3478c5", "#7957a6", "#c24c87"]
TOOLS = [
    ("select", "↖", "Pointer"), ("hand", "✋", "Hand"),
    ("pen", "✎", "Pen"), ("marker", "▰", "Marker"),
    ("eraser", "▱", "Eraser"), ("rect", "□", "Rectangle"),
    ("ellipse", "○", "Ellipse"), ("arrow", "↗", "Arrow"),
    ("text", "T", "Text"), ("sticky", "▤", "Sticky"),
]


def copy_shapes(shapes):
    return copy.deepcopy(shapes)


class SyncClient:
    """Small JSON/WebSocket collaboration client, isolated from Tk's UI thread."""
    def __init__(self, ui_queue):
        self.ui_queue = ui_queue
        self.loop = None
        self.thread = None
        self.ws = None
        self.connected = threading.Event()
        self.stop_event = threading.Event()
        self.url = ""
        self.room = ""
        self.name = "Guest"
        self.color = BLUE

    def connect(self, url, room, name, color):
        if websockets is None:
            raise RuntimeError("Collaboration needs the 'websockets' package. Run: pip install -r requirements.txt")
        self.disconnect()
        self.url, self.room, self.name, self.color = url, room, name, color
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._thread_main, daemon=True)
        self.thread.start()

    def _thread_main(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._run())
        except Exception as exc:
            self.ui_queue.put(("error", str(exc)))
        finally:
            self.connected.clear()
            self.ui_queue.put(("status", False))
            self.loop.close()
            self.loop = None

    async def _run(self):
        async with websockets.connect(self.url, ping_interval=20, open_timeout=8) as ws:
            self.ws = ws
            self.connected.set()
            self.ui_queue.put(("status", True))
            await ws.send(json.dumps({"type": "join", "room": self.room, "name": self.name, "color": self.color}))
            async for raw in ws:
                if self.stop_event.is_set():
                    break
                try:
                    message = json.loads(raw)
                    self.ui_queue.put(("message", message))
                except (json.JSONDecodeError, TypeError):
                    continue

    def send(self, payload):
        if not self.connected.is_set() or not self.loop or not self.ws:
            return
        async def _send():
            try:
                await self.ws.send(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass
        asyncio.run_coroutine_threadsafe(_send(), self.loop)

    def disconnect(self):
        self.stop_event.set()
        if self.loop and self.ws:
            async def _close():
                try:
                    await self.ws.close()
                except Exception:
                    pass
            try:
                asyncio.run_coroutine_threadsafe(_close(), self.loop)
            except RuntimeError:
                pass
        self.connected.clear()
        self.ws = None


class BoardlyApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Boardly — Team Whiteboard")
        self.root.geometry("1360x850")
        self.root.minsize(1020, 650)
        self.root.configure(bg=BG)
        self._configure_style()

        self.shapes = []
        self.undo_stack = []
        self.redo_stack = []
        self.tool = "select"
        self.color = INK
        self.size = 3
        self.template = "Dots"
        self.zoom = 1.0
        self.cam_x = 0.0
        self.cam_y = 0.0
        self.name = "Untitled board"
        self.user_name = os.environ.get("USER", os.environ.get("USERNAME", "Guest"))
        self.user_color = BLUE
        self.selected = None
        self.draft = None
        self.draft_live_item = None
        self.drag_state = None
        self.pan_state = None
        self.eraser_active = False
        self.eraser_changed = False
        self.eraser_cursor = None
        self.eraser_size_px = 18
        self.remote_users = {}
        self.remote_cursors = {}
        self.remote_cursor_items = {}
        self.remote_live_strokes = {}
        self._last_live_stroke_sent = 0.0
        self._last_compat_preview_sent = 0.0
        self.sync_queue = queue.Queue()
        self.sync = SyncClient(self.sync_queue)
        self._photo_cache = {}
        self._last_cursor_send = 0.0
        self._build_menus()
        self._build_layout()
        self._bind_keys()
        self._set_tool("pen")
        self._redraw()
        self.root.after(20, self._poll_sync)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _configure_style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=INK, font=("Segoe UI", 9))
        style.configure("Panel.TLabel", background=PANEL, foreground=INK, font=("Segoe UI", 9))
        style.configure("Header.TLabel", background=PANEL, foreground=INK, font=("Segoe UI", 10, "bold"))
        style.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 8))
        style.configure("Toolbar.TButton", padding=(7, 4), font=("Segoe UI", 8))
        style.configure("Selected.Toolbar.TButton", padding=(7, 4), font=("Segoe UI", 8, "bold"))
        style.configure("TButton", padding=(7, 4), font=("Segoe UI", 9))
        style.configure("TCombobox", padding=3)
        style.configure("TScale", background=PANEL)

    def _build_menus(self):
        bar = tk.Menu(self.root, tearoff=False, bg="#f7f8fa", fg=INK,
                      activebackground="#e4edf8", activeforeground=INK)
        file_menu = tk.Menu(bar, tearoff=False)
        file_menu.add_command(label="New board", accelerator="Ctrl+N", command=self.new_board)
        file_menu.add_command(label="Open…", accelerator="Ctrl+O", command=self.open_board)
        file_menu.add_command(label="Save", accelerator="Ctrl+S", command=self.save_board)
        file_menu.add_command(label="Save as…", command=lambda: self.save_board(save_as=True))
        file_menu.add_separator()
        file_menu.add_command(label="Import image…", command=self.import_image)
        file_menu.add_command(label="Export PNG…", command=lambda: self.export_image("PNG"))
        file_menu.add_command(label="Export PDF…", command=lambda: self.export_image("PDF"))
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        bar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(bar, tearoff=False)
        edit_menu.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo)
        edit_menu.add_command(label="Redo", accelerator="Ctrl+Shift+Z", command=self.redo)
        edit_menu.add_separator()
        edit_menu.add_command(label="Delete selection", accelerator="Delete", command=self.delete_selected)
        edit_menu.add_command(label="Duplicate selection", accelerator="Ctrl+D", command=self.duplicate_selected)
        bar.add_cascade(label="Edit", menu=edit_menu)

        view_menu = tk.Menu(bar, tearoff=False)
        view_menu.add_command(label="Zoom in", accelerator="Ctrl++", command=lambda: self.zoom_at(1.2))
        view_menu.add_command(label="Zoom out", accelerator="Ctrl+-", command=lambda: self.zoom_at(1/1.2))
        view_menu.add_command(label="Fit board", command=self.zoom_fit)
        view_menu.add_separator()
        view_menu.add_command(label="Presentation mode", accelerator="F11", command=self.toggle_present)
        bar.add_cascade(label="View", menu=view_menu)

        board_menu = tk.Menu(bar, tearoff=False)
        board_menu.add_command(label="Clear board…", command=self.clear_board)
        board_menu.add_command(label="Board properties…", command=self.board_properties)
        bar.add_cascade(label="Board", menu=board_menu)

        collab_menu = tk.Menu(bar, tearoff=False)
        collab_menu.add_command(label="Connect to a board…", command=self.connect_dialog)
        collab_menu.add_command(label="Disconnect", command=self.disconnect)
        collab_menu.add_command(label="Copy invite details", command=self.copy_invite)
        bar.add_cascade(label="Collaborate", menu=collab_menu)

        help_menu = tk.Menu(bar, tearoff=False)
        help_menu.add_command(label="Keyboard shortcuts", command=self.show_help)
        help_menu.add_command(label="About Boardly", command=lambda: messagebox.showinfo("About Boardly", "Boardly — Team Whiteboard\nTkinter desktop edition"))
        bar.add_cascade(label="Help", menu=help_menu)
        self.root.config(menu=bar)

    def _build_layout(self):
        top = ttk.Frame(self.root, padding=(12, 7))
        top.pack(fill="x")
        brand = ttk.Label(top, text="▦  Boardly", font=("Segoe UI", 15, "bold"), foreground="#253c54")
        brand.pack(side="left", padx=(0, 18))
        self.title_var = tk.StringVar(value=self.name)
        title = ttk.Entry(top, textvariable=self.title_var, width=28, font=("Segoe UI", 10, "bold"))
        title.pack(side="left", padx=(0, 10))
        title.bind("<FocusOut>", self._name_changed)
        title.bind("<Return>", self._name_changed)
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8)
        self.connection_label = ttk.Label(top, text="● Offline", foreground=MUTED)
        self.connection_label.pack(side="left", padx=8)
        self.undo_btn = ttk.Button(top, text="↶ Undo", command=self.undo)
        self.undo_btn.pack(side="right", padx=3)
        self.redo_btn = ttk.Button(top, text="↷ Redo", command=self.redo)
        self.redo_btn.pack(side="right", padx=3)
        ttk.Button(top, text="Export", command=self._export_menu).pack(side="right", padx=3)
        ttk.Button(top, text="Save", command=self.save_board).pack(side="right", padx=3)

        toolbar = ttk.Frame(self.root, padding=(8, 3, 8, 5))
        toolbar.pack(fill="x")
        self.tool_buttons = {}
        for key, glyph, label in TOOLS:
            btn = ttk.Button(toolbar, text=f"{glyph}\n{label}", width=9, style="Toolbar.TButton",
                             command=lambda k=key: self._set_tool(k))
            btn.pack(side="left", padx=2)
            self.tool_buttons[key] = btn
        ttk.Separator(self.root).pack(fill="x")

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True)
        self.left_panel = ttk.Frame(body, style="Panel.TFrame", padding=12, width=182)
        self.left_panel.pack(side="left", fill="y")
        self.left_panel.pack_propagate(False)
        self._build_properties(self.left_panel)

        canvas_frame = ttk.Frame(body, padding=0)
        canvas_frame.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(canvas_frame, bg="white", highlightthickness=0,
                                cursor="crosshair", takefocus=True)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<ButtonPress-1>", self._on_down)
        self.canvas.bind("<B1-Motion>", self._on_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_up)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", lambda _e: self._clear_local_cursor())
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._on_wheel_linux(e, 1))
        self.canvas.bind("<Button-5>", lambda e: self._on_wheel_linux(e, -1))
        self.canvas.bind("<Button-3>", self._pan_start)
        self.canvas.bind("<B3-Motion>", self._pan_move)
        self.canvas.bind("<ButtonRelease-3>", lambda _e: setattr(self, "pan_state", None))

        self.right_panel = ttk.Frame(body, style="Panel.TFrame", padding=12, width=220)
        self.right_panel.pack(side="right", fill="y")
        self.right_panel.pack_propagate(False)
        self._build_collab_panel(self.right_panel)

        bottom = ttk.Frame(self.root, style="Panel.TFrame", padding=(10, 5))
        bottom.pack(fill="x")
        self.status_var = tk.StringVar(value="Ready · Offline editing")
        ttk.Label(bottom, textvariable=self.status_var, style="Muted.TLabel").pack(side="left")
        self.shape_var = tk.StringVar(value="0 objects")
        ttk.Label(bottom, textvariable=self.shape_var, style="Muted.TLabel").pack(side="right", padx=12)
        self.zoom_var = tk.StringVar(value="100%")
        ttk.Label(bottom, textvariable=self.zoom_var, style="Muted.TLabel").pack(side="right")

    def _build_properties(self, parent):
        ttk.Label(parent, text="Drawing style", style="Header.TLabel").pack(anchor="w", pady=(2, 12))
        ttk.Label(parent, text="Color", style="Panel.TLabel").pack(anchor="w")
        swatches = ttk.Frame(parent, style="Panel.TFrame")
        swatches.pack(anchor="w", pady=(5, 12))
        self.swatch_buttons = []
        for i, c in enumerate(COLORS):
            b = tk.Button(swatches, bg=c, activebackground=c, width=2, height=1, relief="flat",
                          bd=0, cursor="hand2", command=lambda col=c: self._set_color(col))
            b.grid(row=i // 5, column=i % 5, padx=2, pady=2)
            self.swatch_buttons.append((b, c))
        ttk.Button(parent, text="Custom color…", command=self._choose_color).pack(fill="x", pady=(0, 13))
        ttk.Label(parent, text="Stroke width", style="Panel.TLabel").pack(anchor="w")
        self.size_var = tk.IntVar(value=self.size)
        self.size_scale = ttk.Scale(parent, from_=1, to=24, command=self._size_changed)
        self.size_scale.set(self.size)
        self.size_scale.pack(fill="x", pady=(6, 2))
        self.size_label = ttk.Label(parent, text="3 px", style="Muted.TLabel")
        self.size_label.pack(anchor="e", pady=(0, 16))
        ttk.Separator(parent).pack(fill="x", pady=6)
        ttk.Label(parent, text="Canvas", style="Header.TLabel").pack(anchor="w", pady=(6, 8))
        ttk.Label(parent, text="Background", style="Panel.TLabel").pack(anchor="w")
        self.template_var = tk.StringVar(value=self.template)
        combo = ttk.Combobox(parent, textvariable=self.template_var, values=["Dots", "Grid", "Lined", "Blank"], state="readonly")
        combo.pack(fill="x", pady=(4, 8))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._template_changed())
        ttk.Button(parent, text="Fit content", command=self.zoom_fit).pack(fill="x", pady=3)
        ttk.Button(parent, text="Clear board…", command=self.clear_board).pack(fill="x", pady=3)

    def _build_collab_panel(self, parent):
        ttk.Label(parent, text="Collaborators", style="Header.TLabel").pack(anchor="w", pady=(2, 4))
        self.people_var = tk.StringVar(value="Just you")
        ttk.Label(parent, textvariable=self.people_var, style="Muted.TLabel", wraplength=190).pack(anchor="w", pady=(0, 12))
        ttk.Separator(parent).pack(fill="x", pady=5)
        ttk.Label(parent, text="Live collaboration", style="Header.TLabel").pack(anchor="w", pady=(8, 8))
        ttk.Label(parent, text="Your name", style="Panel.TLabel").pack(anchor="w")
        self.user_var = tk.StringVar(value=self.user_name)
        ttk.Entry(parent, textvariable=self.user_var).pack(fill="x", pady=(4, 8))
        ttk.Label(parent, text="Server address", style="Panel.TLabel").pack(anchor="w")
        self.server_var = tk.StringVar(value="ws://localhost:8765")
        ttk.Entry(parent, textvariable=self.server_var).pack(fill="x", pady=(4, 8))
        ttk.Label(parent, text="Board code", style="Panel.TLabel").pack(anchor="w")
        self.room_var = tk.StringVar(value="TEAM-42")
        ttk.Entry(parent, textvariable=self.room_var).pack(fill="x", pady=(4, 8))
        self.connect_btn = ttk.Button(parent, text="Connect…", command=self.connect_dialog)
        self.connect_btn.pack(fill="x", pady=3)
        ttk.Button(parent, text="Copy invite details", command=self.copy_invite).pack(fill="x", pady=3)
        ttk.Label(parent, text="Share the same server and board code with teammates. Start sync_server.py on a reachable computer first.", style="Muted.TLabel", wraplength=190).pack(anchor="w", pady=(8, 0))

    def _bind_keys(self):
        def is_typing(event):
            try:
                return event.widget.winfo_class() in {"Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox"}
            except tk.TclError:
                return False
        def bind(sequence, callback):
            self.root.bind_all(sequence, lambda event: None if is_typing(event) else callback())
        bind("<Control-n>", self.new_board)
        bind("<Control-o>", self.open_board)
        bind("<Control-s>", self.save_board)
        bind("<Control-z>", self.undo)
        bind("<Control-Shift-Z>", self.redo)
        bind("<Control-y>", self.redo)
        bind("<Control-d>", self.duplicate_selected)
        bind("<Delete>", self.delete_selected)
        bind("<F11>", self.toggle_present)
        self.root.bind_all("<KeyPress-space>", lambda _e: setattr(self, "space_down", True))
        self.root.bind_all("<KeyRelease-space>", lambda _e: setattr(self, "space_down", False))
        for key, tool in [("v", "select"), ("h", "hand"), ("p", "pen"), ("m", "marker"), ("e", "eraser"), ("r", "rect"), ("o", "ellipse"), ("a", "arrow"), ("t", "text"), ("s", "sticky")]:
            bind(f"<{key}>", lambda t=tool: self._set_tool(t))

    # ------------------------------ canvas drawing and transforms
    def _world(self, sx, sy):
        return ((sx - self.cam_x) / self.zoom, (sy - self.cam_y) / self.zoom)

    def _screen(self, wx, wy):
        return (wx * self.zoom + self.cam_x, wy * self.zoom + self.cam_y)

    def _redraw(self):
        if not hasattr(self, "canvas"):
            return
        c = self.canvas
        c.delete("all")
        self.remote_cursor_items.clear()
        self.draft_live_item = None
        w, h = max(c.winfo_width(), 2), max(c.winfo_height(), 2)
        if self.template == "Dots":
            step = 26 * self.zoom
            if step >= 7:
                ox, oy = self.cam_x % step, self.cam_y % step
                for x in _frange(ox, w, step):
                    for y in _frange(oy, h, step):
                        c.create_oval(x-1, y-1, x+1, y+1, fill=GRID, outline="")
        elif self.template == "Grid":
            step = 28 * self.zoom
            if step >= 8:
                ox, oy = self.cam_x % step, self.cam_y % step
                for x in _frange(ox, w, step): c.create_line(x, 0, x, h, fill="#e8edf2")
                for y in _frange(oy, h, step): c.create_line(0, y, w, y, fill="#e8edf2")
        elif self.template == "Lined":
            step = 30 * self.zoom
            oy = self.cam_y % step
            for y in _frange(oy, h, step): c.create_line(0, y, w, y, fill="#dce8f2")
        for shape in self.shapes:
            self._draw_shape(shape)
        if self.draft:
            self._draw_shape(self.draft)
        self._draw_remote_live_strokes()
        if self.selected:
            shape = self._find_shape(self.selected)
            if shape:
                box = self._bounds(shape)
                if box:
                    x1, y1 = self._screen(box[0], box[1]); x2, y2 = self._screen(box[2], box[3])
                    c.create_rectangle(x1-5, y1-5, x2+5, y2+5, outline=BLUE, dash=(4, 3), width=1)
        self._draw_remote_cursors()
        if self.tool == "eraser" and self.eraser_cursor:
            ex, ey = self.eraser_cursor
            half = self.eraser_size_px / 2
            c.create_rectangle(ex-half, ey-half, ex+half, ey+half, outline="#526170", fill="white", stipple="gray25", width=1, tags="eraser-cursor")
        self.shape_var.set(f"{len(self.shapes)} object" + ("s" if len(self.shapes) != 1 else ""))
        self.zoom_var.set(f"{round(self.zoom*100)}%")

    def _draw_remote_live_strokes(self):
        """Recreate temporary remote ink after a pan/zoom or full scene refresh."""
        for sid, stroke in self.remote_live_strokes.items():
            points = stroke.get("points", [])
            if not points:
                continue
            flat = [coord for point in points for coord in self._screen(*point)]
            color = self._lighten(stroke.get("color", BLUE)) if stroke.get("tool") == "marker" else stroke.get("color", BLUE)
            width = max(1, stroke.get("size", 3) * self.zoom)
            if stroke.get("tool") == "marker":
                width = max(width, 10*self.zoom)
            if len(points) == 1:
                x, y = self._screen(*points[0]); r = max(1, width/2)
                self.canvas.create_oval(x-r, y-r, x+r, y+r, fill=color, outline="", tags=("remote-live", f"remote-live:{sid}"))
            else:
                self.canvas.create_line(*flat, fill=color, width=width, capstyle=tk.ROUND, joinstyle=tk.ROUND,
                                        smooth=True, splinesteps=8, tags=("remote-live", f"remote-live:{sid}"))

    def _draw_remote_cursors(self):
        """Update only the presence overlay; do not repaint the board for cursor traffic."""
        c = self.canvas
        active = {name for name, data in self.remote_cursors.items() if data.get("x") is not None and data.get("y") is not None}
        for name in list(self.remote_cursor_items):
            if name not in active:
                for item in self.remote_cursor_items.pop(name):
                    try: c.delete(item)
                    except tk.TclError: pass
        for name in active:
            data = self.remote_cursors[name]
            sx, sy = self._screen(data["x"], data["y"])
            color = data.get("color", BLUE)
            label_w = max(34, min(120, len(name)*7+14))
            items = self.remote_cursor_items.get(name)
            if items and all(c.type(item) for item in items):
                pointer, label_bg, label_text = items
                c.coords(pointer, sx, sy, sx+5, sy+15, sx+9, sy+11, sx+14, sy+18, sx+17, sy+16, sx+12, sy+9, sx+19, sy+9)
                c.itemconfigure(pointer, fill=color)
                c.coords(label_bg, sx+18, sy+7, sx+18+label_w, sy+25)
                c.coords(label_text, sx+24, sy+10)
                c.itemconfigure(label_bg, fill=color)
                c.itemconfigure(label_text, text=name)
                for item in items: c.tag_raise(item)
            else:
                pointer = c.create_polygon(sx, sy, sx+5, sy+15, sx+9, sy+11, sx+14, sy+18, sx+17, sy+16, sx+12, sy+9, sx+19, sy+9,
                                           fill=color, outline="white", width=1, tags=("remote-cursor",))
                label_bg = c.create_rectangle(sx+18, sy+7, sx+18+label_w, sy+25,
                                             fill=color, outline="", tags=("remote-cursor",))
                label_text = c.create_text(sx+24, sy+10, text=name, fill="white", anchor="nw",
                                           font=("Segoe UI", 8, "bold"), tags=("remote-cursor",))
                self.remote_cursor_items[name] = [pointer, label_bg, label_text]

    def _draw_shape(self, s):
        c = self.canvas
        typ = s.get("type")
        color = s.get("color", INK)
        width = max(1, s.get("size", 3) * self.zoom)
        if typ in ("pen", "marker"):
            pts = s.get("points", [])
            if len(pts) == 1:
                x, y = self._screen(*pts[0]); r = max(width/2, 1)
                c.create_oval(x-r, y-r, x+r, y+r, fill=color, outline="", tags=(f"shape:{s.get('id','')}",))
            elif len(pts) > 1:
                flat = [v for p in pts for v in self._screen(*p)]
                if typ == "marker":
                    width = max(width, 10*self.zoom)
                    color = self._lighten(color)
                c.create_line(*flat, fill=color, width=width, capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True, splinesteps=12, tags=(f"shape:{s.get('id','')}",))
        elif typ in ("rect", "ellipse"):
            x1, y1 = self._screen(s["x"], s["y"]); x2, y2 = self._screen(s["x2"], s["y2"])
            if typ == "rect": c.create_rectangle(x1, y1, x2, y2, outline=color, width=width, tags=(f"shape:{s.get('id','')}",))
            else: c.create_oval(x1, y1, x2, y2, outline=color, width=width, tags=(f"shape:{s.get('id','')}",))
        elif typ in ("line", "arrow"):
            x1, y1 = self._screen(s["x"], s["y"]); x2, y2 = self._screen(s["x2"], s["y2"])
            c.create_line(x1, y1, x2, y2, fill=color, width=width, arrow=tk.LAST if typ == "arrow" else tk.NONE, arrowshape=(12, 15, 5), tags=(f"shape:{s.get('id','')}",))
        elif typ == "text":
            x, y = self._screen(s["x"], s["y"])
            c.create_text(x, y, text=s.get("text", ""), anchor="nw", fill=color,
                          width=max(60, int(s.get("width", 420)*self.zoom)),
                          font=("Segoe UI", max(8, int(s.get("font_size", 20)*self.zoom))), justify="left",
                          tags=(f"shape:{s.get('id','')}",))
        elif typ == "sticky":
            x1, y1 = self._screen(s["x"], s["y"]); x2, y2 = self._screen(s["x2"], s["y2"])
            c.create_rectangle(x1, y1, x2, y2, fill=s.get("fill", "#fff0ac"), outline="#e4d48c", width=1, tags=(f"shape:{s.get('id','')}",))
            c.create_text(x1+10*self.zoom, y1+9*self.zoom, text=s.get("text", ""), anchor="nw", width=max(40, (x2-x1-20*self.zoom)), fill=INK,
                          font=("Segoe UI", max(8, int(14*self.zoom))), justify="left", tags=(f"shape:{s.get('id','')}",))
        elif typ == "image" and ImageTk:
            try:
                raw = base64.b64decode(s["data"])
                image = Image.open(io.BytesIO(raw)).convert("RGBA")
                target_w = max(1, int(s["x2"]-s["x"])); target_h = max(1, int(s["y2"]-s["y"]))
                image.thumbnail((target_w, target_h))
                photo = ImageTk.PhotoImage(image.resize((max(1, int(image.width*self.zoom)), max(1, int(image.height*self.zoom)))))
                self._photo_cache[s["id"]] = photo
                x, y = self._screen(s["x"], s["y"])
                c.create_image(x, y, image=photo, anchor="nw", tags=(f"shape:{s.get('id','')}",))
            except Exception:
                pass

    @staticmethod
    def _lighten(color):
        try:
            rgb = tuple(int(color[i:i+2], 16) for i in (1, 3, 5))
            rgb = tuple(int(v + (255-v)*0.58) for v in rgb)
            return "#%02x%02x%02x" % rgb
        except Exception:
            return "#9dc2e8"

    def _bounds(self, s):
        t = s.get("type")
        if t in ("rect", "ellipse", "line", "arrow", "sticky", "image"):
            return (min(s["x"], s["x2"]), min(s["y"], s["y2"]), max(s["x"], s["x2"]), max(s["y"], s["y2"]))
        if t in ("pen", "marker") and s.get("points"):
            xs = [p[0] for p in s["points"]]; ys = [p[1] for p in s["points"]]
            return min(xs), min(ys), max(xs), max(ys)
        if t == "text":
            lines = s.get("text", "").splitlines() or [""]
            return s["x"], s["y"], s["x"]+max(map(len, lines))*s.get("font_size", 20)*.65, s["y"]+len(lines)*s.get("font_size",20)*1.3
        return None

    def _hit_test(self, x, y):
        for s in reversed(self.shapes):
            b = self._bounds(s)
            if b and b[0]-10 <= x <= b[2]+10 and b[1]-10 <= y <= b[3]+10:
                return s
        return None

    def _find_shape(self, sid):
        return next((s for s in self.shapes if s.get("id") == sid), None)

    def _refresh_shape_on_canvas(self, sid):
        """Replace just one rendered shape, preserving the rest of the scene."""
        tag = f"shape:{sid}"
        self.canvas.delete(tag)
        shape = self._find_shape(sid)
        if shape:
            self._draw_shape(shape)

    # ----------------------------------------- pointer and editing operations
    def _on_down(self, e):
        self.canvas.focus_set()
        wx, wy = self._world(e.x, e.y)
        if self.tool == "hand" or getattr(self, "space_down", False):
            self.pan_state = (e.x, e.y, self.cam_x, self.cam_y)
            return
        if self.tool == "select":
            found = self._hit_test(wx, wy)
            self.selected = found.get("id") if found else None
            if found:
                self.drag_state = (found["id"], wx, wy, copy.deepcopy(found))
                self.drag_changed = False
            else:
                self.pan_state = (e.x, e.y, self.cam_x, self.cam_y)
            self._redraw()
            return
        if self.tool == "eraser":
            self.eraser_active = True
            self.eraser_changed = False
            self.eraser_cursor = (e.x, e.y)
            self._erase_at(wx, wy)
            self._redraw()
            return
        if self.tool in ("pen", "marker"):
            self.draft = {"id": self._id(), "type": self.tool, "color": self.color, "size": self.size, "points": [[wx, wy]]}
            sx, sy = self._screen(wx, wy)
            radius = max(1.0, self.size * self.zoom / 2)
            ink = self._lighten(self.color) if self.tool == "marker" else self.color
            radius = max(radius, 5 * self.zoom / 2) if self.tool == "marker" else radius
            self.draft_live_item = self.canvas.create_oval(sx-radius, sy-radius, sx+radius, sy+radius,
                fill=ink, outline="", tags=("draft-live",))
            self._send_live_stroke("start", point=[wx, wy])
        elif self.tool in ("rect", "ellipse", "arrow"):
            self.draft = {"id": self._id(), "type": self.tool, "color": self.color, "size": self.size, "x": wx, "y": wy, "x2": wx, "y2": wy}
            sx, sy = self._screen(wx, wy)
            if self.tool == "rect":
                self.draft_live_item = self.canvas.create_rectangle(sx, sy, sx, sy, outline=self.color, width=max(1, self.size*self.zoom), tags=("draft-live",))
            elif self.tool == "ellipse":
                self.draft_live_item = self.canvas.create_oval(sx, sy, sx, sy, outline=self.color, width=max(1, self.size*self.zoom), tags=("draft-live",))
            else:
                self.draft_live_item = self.canvas.create_line(sx, sy, sx, sy, fill=self.color, width=max(1, self.size*self.zoom), arrow=tk.LAST, arrowshape=(12, 15, 5), tags=("draft-live",))

    def _draw_draft_segment(self, previous, current):
        """Append just the new ink segment; do not rebuild the entire canvas per mouse event."""
        ink = self._lighten(self.color) if self.tool == "marker" else self.color
        width = max(1, self.size*self.zoom)
        if self.tool == "marker":
            width = max(width, 10*self.zoom)
        if self.tool in ("pen", "marker"):
            px, py = self._screen(*previous)
            cx, cy = self._screen(*current)
            self.canvas.create_line(px, py, cx, cy, fill=ink, width=width,
                capstyle=tk.ROUND, joinstyle=tk.ROUND, tags=("draft-live",))
            return
        if not self.draft:
            return
        x1, y1 = self._screen(self.draft["x"], self.draft["y"])
        x2, y2 = self._screen(self.draft["x2"], self.draft["y2"])
        item = self.draft_live_item
        if item is not None and self.canvas.type(item):
            self.canvas.coords(item, x1, y1, x2, y2)
        elif self.draft["type"] == "rect":
            self.draft_live_item = self.canvas.create_rectangle(x1, y1, x2, y2, outline=ink, width=width, tags=("draft-live",))
        elif self.draft["type"] == "ellipse":
            self.draft_live_item = self.canvas.create_oval(x1, y1, x2, y2, outline=ink, width=width, tags=("draft-live",))
        else:
            self.draft_live_item = self.canvas.create_line(x1, y1, x2, y2, fill=ink, width=width, arrow=tk.LAST, arrowshape=(12, 15, 5), tags=("draft-live",))

    def _on_move(self, e):
        wx, wy = self._world(e.x, e.y)
        if self.tool == "eraser":
            self.eraser_cursor = (e.x, e.y)
            changed = self._erase_at(wx, wy) if self.eraser_active else False
            if changed:
                self._redraw()
            else:
                self._draw_eraser_cursor()
            self._send_cursor(wx, wy)
            return
        if self.pan_state:
            sx, sy, cx, cy = self.pan_state
            self.cam_x = cx + e.x-sx
            self.cam_y = cy + e.y-sy
            self._redraw()
            return
        if self.drag_state:
            sid, x0, y0, original = self.drag_state
            shape = self._find_shape(sid)
            if shape:
                dx, dy = wx-x0, wy-y0
                if not self.drag_changed and (abs(dx) > .01 or abs(dy) > .01):
                    self._push_undo()
                    self.drag_changed = True
                moved = copy.deepcopy(original)
                if "x" in moved: moved["x"] += dx
                if "y" in moved: moved["y"] += dy
                if "x2" in moved: moved["x2"] += dx
                if "y2" in moved: moved["y2"] += dy
                if "points" in moved: moved["points"] = [[px+dx, py+dy] for px, py in moved["points"]]
                shape.clear(); shape.update(moved)
                self._redraw()
                return
        if self.draft:
            if self.draft["type"] in ("pen", "marker"):
                points = self.draft["points"]
                prev = points[-1]
                px, py = self._screen(*prev)
                if math.hypot(e.x-px, e.y-py) >= 1.6:
                    points.append([wx, wy])
                    self._draw_draft_segment(prev, (wx, wy))
                    self._send_live_stroke("point", point=[wx, wy])
            else:
                self.draft["x2"], self.draft["y2"] = wx, wy
                self._draw_draft_segment((self.draft["x"], self.draft["y"]), (wx, wy))
        self._send_cursor(wx, wy)

    def _on_up(self, e):
        if self.tool == "eraser" and self.eraser_active:
            self.eraser_active = False
            self.eraser_changed = False
            self._redraw()
            return
        if self.pan_state:
            self.pan_state = None
            return
        if self.drag_state:
            sid, _, _, original = self.drag_state
            self.drag_state = None
            current = self._find_shape(sid)
            if current and current != original:
                self._send_op({"op": "upsert", "shape": current})
            self.drag_changed = False
            self._redraw()
            return
        if self.draft:
            shape = self.draft
            if shape["type"] in ("pen", "marker"):
                self._send_live_stroke("end")
            self.draft = None
            self.canvas.delete("draft-live")
            self.draft_live_item = None
            if shape["type"] in ("rect", "ellipse", "arrow") and math.hypot(shape["x2"]-shape["x"], shape["y2"]-shape["y"]) < 3:
                self._redraw()
                return
            self._add_shape(shape)
        else:
            self._redraw()

    def _on_motion(self, e):
        wx, wy = self._world(e.x, e.y)
        if self.tool == "eraser":
            self.eraser_cursor = (e.x, e.y)
            self._draw_eraser_cursor()
        self._send_cursor(wx, wy)

    def _draw_eraser_cursor(self):
        if self.tool != "eraser" or not self.eraser_cursor:
            return
        x, y = self.eraser_cursor
        half = self.eraser_size_px / 2
        self.canvas.delete("eraser-cursor")
        self.canvas.create_rectangle(x-half, y-half, x+half, y+half,
            outline="#526170", fill="white", stipple="gray25", width=1, tags=("eraser-cursor",))

    def _send_cursor(self, x, y):
        now = time.monotonic()
        if now - self._last_cursor_send > .06:
            self._last_cursor_send = now
            self.sync.send({"type": "cursor", "name": self.user_name, "color": self.user_color, "x": x, "y": y})

    def _clear_local_cursor(self):
        self.sync.send({"type": "cursor", "name": self.user_name, "color": self.user_color, "x": None, "y": None})
        if self.tool == "eraser":
            self.eraser_cursor = None
            self.canvas.delete("eraser-cursor")

    def _pan_start(self, e):
        self.pan_state = (e.x, e.y, self.cam_x, self.cam_y)
        self.canvas.configure(cursor="fleur")

    def _pan_move(self, e):
        if self.pan_state:
            sx, sy, cx, cy = self.pan_state
            self.cam_x, self.cam_y = cx+e.x-sx, cy+e.y-sy
            self._redraw()

    def _on_wheel(self, e):
        if e.state & 0x0004:
            self.zoom_at(1.12 if e.delta > 0 else 1/1.12, e.x, e.y)
        else:
            self.cam_y += 35 if e.delta > 0 else -35
            self._redraw()

    def _on_wheel_linux(self, _e, direction):
        self.zoom_at(1.12 if direction > 0 else 1/1.12)

    def zoom_at(self, factor, px=None, py=None):
        px = px if px is not None else self.canvas.winfo_width()/2
        py = py if py is not None else self.canvas.winfo_height()/2
        wx, wy = self._world(px, py)
        self.zoom = max(.15, min(5, self.zoom*factor))
        self.cam_x = px-wx*self.zoom; self.cam_y = py-wy*self.zoom
        self._redraw()

    def zoom_fit(self):
        if not self.shapes:
            self.zoom = 1; self.cam_x = self.canvas.winfo_width()/2; self.cam_y = self.canvas.winfo_height()/2
        else:
            bounds = [self._bounds(s) for s in self.shapes if self._bounds(s)]
            x1=min(b[0] for b in bounds); y1=min(b[1] for b in bounds)
            x2=max(b[2] for b in bounds); y2=max(b[3] for b in bounds)
            w=max(1, x2-x1); h=max(1,y2-y1)
            self.zoom=max(.15,min(3,min((self.canvas.winfo_width()-80)/w,(self.canvas.winfo_height()-80)/h)))
            self.cam_x=self.canvas.winfo_width()/2-(x1+x2)/2*self.zoom
            self.cam_y=self.canvas.winfo_height()/2-(y1+y2)/2*self.zoom
        self._redraw()

    # -------------------------------------------------------- history + tools
    @staticmethod
    def _id():
        return f"{time.time_ns():x}{os.getpid():x}"

    def _push_undo(self):
        self.undo_stack.append(copy_shapes(self.shapes))
        self.undo_stack = self.undo_stack[-100:]
        self.redo_stack.clear()
        self._update_undo_buttons()

    def _add_shape(self, shape):
        self._push_undo()
        self.shapes.append(shape)
        self.selected = shape.get("id")
        self._send_op({"op": "upsert", "shape": shape})
        self._redraw()

    def _send_live_stroke(self, action, point=None):
        if not self.draft or self.draft.get("type") not in ("pen", "marker"):
            return
        now = time.monotonic()
        if action == "point" and now - self._last_live_stroke_sent < .024:
            return
        self._last_live_stroke_sent = now
        self.sync.send({
            "type": "live_stroke", "action": action,
            "id": self.draft["id"], "tool": self.draft["type"],
            "color": self.draft["color"], "size": self.draft["size"],
            "point": point, "name": self.user_name,
        })
        # Compatibility preview: older Tkinter clients only understand ordinary
        # upsert operations. Updated servers relay this packet without persisting it.
        if action == "start" or (action == "point" and now-self._last_compat_preview_sent >= .05):
            preview = copy.deepcopy(self.draft)
            self.sync.send({"type": "operation", "op": "upsert", "shape": preview,
                            "preview": True, "name": self.user_name})
            self._last_compat_preview_sent = now

    def _send_op(self, op):
        self.sync.send({"type": "operation", **op})

    def undo(self):
        if not self.undo_stack: return
        self.redo_stack.append(copy_shapes(self.shapes))
        self.shapes = self.undo_stack.pop()
        self._broadcast_snapshot(); self._redraw(); self._update_undo_buttons()

    def redo(self):
        if not self.redo_stack: return
        self.undo_stack.append(copy_shapes(self.shapes))
        self.shapes = self.redo_stack.pop()
        self._broadcast_snapshot(); self._redraw(); self._update_undo_buttons()

    def _update_undo_buttons(self):
        if hasattr(self, "undo_btn"):
            self.undo_btn.configure(state="normal" if self.undo_stack else "disabled")
            self.redo_btn.configure(state="normal" if self.redo_stack else "disabled")

    def delete_selected(self):
        if not self.selected: return
        sid = self.selected
        self._push_undo(); self.shapes = [s for s in self.shapes if s.get("id") != sid]
        self.selected = None; self._send_op({"op": "delete", "id": sid}); self._redraw()

    def duplicate_selected(self):
        shape = self._find_shape(self.selected) if self.selected else None
        if not shape: return
        duplicate = copy.deepcopy(shape); duplicate["id"] = self._id()
        for k in ("x", "x2"):
            if k in duplicate: duplicate[k] += 24
        for k in ("y", "y2"):
            if k in duplicate: duplicate[k] += 24
        if "points" in duplicate: duplicate["points"] = [[x+24,y+24] for x,y in duplicate["points"]]
        self._add_shape(duplicate)

    def _erase_at(self, x, y):
        """Erase a small rectangular brush-width from freehand strokes; remove objects only on direct overlap."""
        half = (self.eraser_size_px / 2) / max(self.zoom, .05)
        left, top, right, bottom = x-half, y-half, x+half, y+half
        changed = False
        idx = 0
        while idx < len(self.shapes):
            shape = self.shapes[idx]
            bounds = self._bounds(shape)
            if not bounds or bounds[2] < left or bounds[0] > right or bounds[3] < top or bounds[1] > bottom:
                idx += 1
                continue
            if shape.get("type") in ("pen", "marker") and shape.get("points"):
                pieces = self._stroke_after_erase(shape, left, top, right, bottom)
                if pieces is None:
                    idx += 1
                    continue
                if not self.eraser_changed:
                    self._push_undo()
                    self.eraser_changed = True
                old_id = shape["id"]
                self.shapes.pop(idx)
                if pieces:
                    for part_index, points in enumerate(pieces):
                        replacement = copy.deepcopy(shape)
                        replacement["id"] = old_id if part_index == 0 else self._id()
                        replacement["points"] = points
                        self.shapes.insert(idx + part_index, replacement)
                        self._send_op({"op": "upsert", "shape": replacement})
                    idx += len(pieces)
                else:
                    self._send_op({"op": "delete", "id": old_id})
                changed = True
            else:
                if not self.eraser_changed:
                    self._push_undo()
                    self.eraser_changed = True
                self.shapes.pop(idx)
                if self.selected == shape.get("id"):
                    self.selected = None
                self._send_op({"op": "delete", "id": shape.get("id")})
                changed = True
        return changed

    def _stroke_after_erase(self, shape, left, top, right, bottom):
        pts = shape.get("points", [])
        if not pts:
            return None
        if len(pts) == 1:
            x, y = pts[0]
            if left <= x <= right and top <= y <= bottom:
                return []
            return None
        kept_runs = []
        current = []
        erased_any = False
        max_step = max(1.0, ((right-left) * .35))
        previous_sample = None
        for p0, p1 in zip(pts, pts[1:]):
            distance = math.hypot(p1[0]-p0[0], p1[1]-p0[1])
            steps = max(1, int(math.ceil(distance / max_step)))
            for step in range(steps + 1):
                if previous_sample is not None and step == 0:
                    continue
                ratio = step / steps
                point = [p0[0] + (p1[0]-p0[0])*ratio, p0[1] + (p1[1]-p0[1])*ratio]
                previous_sample = point
                inside = left <= point[0] <= right and top <= point[1] <= bottom
                if inside:
                    erased_any = True
                    if current:
                        kept_runs.append(current)
                        current = []
                else:
                    if not current or math.hypot(point[0]-current[-1][0], point[1]-current[-1][1]) >= .25:
                        current.append(point)
        if current:
            kept_runs.append(current)
        if not erased_any:
            return None
        return [run for run in kept_runs if run]

    def clear_board(self):
        if not self.shapes: return
        if not messagebox.askyesno("Clear board", "Delete every object on this board? You can undo this action.", parent=self.root): return
        self._push_undo(); self.shapes=[]; self.selected=None; self._broadcast_snapshot(); self._redraw()

    def _set_tool(self, tool):
        self.tool = tool
        cursors = {"select":"arrow", "hand":"hand2", "pen":"pencil", "marker":"crosshair", "eraser":"X", "text":"xterm", "sticky":"crosshair"}
        self.canvas.configure(cursor=cursors.get(tool, "crosshair"))
        for key, button in self.tool_buttons.items():
            button.configure(style="Selected.Toolbar.TButton" if key == tool else "Toolbar.TButton")

    def _set_color(self, color):
        self.color = color
        self._redraw()

    def _choose_color(self):
        picked = colorchooser.askcolor(color=self.color, parent=self.root, title="Choose drawing color")[1]
        if picked: self._set_color(picked)

    def _size_changed(self, value):
        self.size = max(1, int(float(value)))
        self.size_label.configure(text=f"{self.size} px")

    def _template_changed(self):
        self.template = self.template_var.get(); self._redraw()

    # ---------------------------------------------------------- file actions
    def _name_changed(self, _event=None):
        self.name = self.title_var.get().strip() or "Untitled board"
        self.root.title(f"{self.name} — Boardly")

    def _document(self):
        return {"app":"boardly-tkinter", "version":1, "name":self.name, "template":self.template, "shapes":self.shapes}

    def save_board(self, save_as=False):
        self._name_changed()
        path = filedialog.asksaveasfilename(parent=self.root, title="Save Boardly board",
            defaultextension=".board.json", initialfile=(self.name.replace("/","-")+".board.json"),
            filetypes=[("Boardly board", "*.board.json"), ("JSON", "*.json")])
        if not path: return
        try:
            with open(path,"w",encoding="utf-8") as f: json.dump(self._document(),f,ensure_ascii=False,indent=2)
            self.status_var.set(f"Saved {os.path.basename(path)}")
        except OSError as exc: messagebox.showerror("Save failed", str(exc), parent=self.root)

    def open_board(self):
        path = filedialog.askopenfilename(parent=self.root, title="Open Boardly board", filetypes=[("Boardly board", "*.json"), ("All files", "*.*")])
        if not path: return
        try:
            with open(path,encoding="utf-8") as f: data=json.load(f)
            if not isinstance(data.get("shapes"),list): raise ValueError("This file does not contain a Boardly board.")
            self._push_undo(); self.shapes=data["shapes"]; self.name=data.get("name","Untitled board")
            self.title_var.set(self.name); self.template=data.get("template","Dots"); self.template_var.set(self.template)
            self.selected=None; self._broadcast_snapshot(); self._redraw()
            self.status_var.set(f"Opened {os.path.basename(path)}")
        except (OSError, ValueError, json.JSONDecodeError) as exc: messagebox.showerror("Open failed", str(exc), parent=self.root)

    def new_board(self):
        if self.shapes and not messagebox.askyesno("New board", "Start a new board? Save your current work first if needed.", parent=self.root): return
        self._push_undo(); self.shapes=[]; self.name="Untitled board"; self.title_var.set(self.name); self.selected=None
        self._broadcast_snapshot(); self._redraw()

    def import_image(self):
        if Image is None:
            messagebox.showerror("Pillow required", "Install Pillow with: pip install Pillow", parent=self.root); return
        path=filedialog.askopenfilename(parent=self.root,title="Import image",filetypes=[("Images","*.png *.jpg *.jpeg *.gif *.bmp *.webp")])
        if not path: return
        try:
            image=Image.open(path).convert("RGBA"); image.thumbnail((1400,1000))
            out=io.BytesIO(); image.save(out,format="PNG")
            wx,wy=self._world(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2)
            self._add_shape({"id":self._id(),"type":"image","x":wx,"y":wy,"x2":wx+image.width,"y2":wy+image.height,"data":base64.b64encode(out.getvalue()).decode("ascii"),"name":os.path.basename(path)})
        except Exception as exc: messagebox.showerror("Image import failed", str(exc), parent=self.root)

    def export_image(self, fmt="PNG"):
        if Image is None:
            messagebox.showerror("Pillow required", "Install Pillow with: pip install Pillow", parent=self.root); return
        if not self.shapes:
            messagebox.showinfo("Export", "The board is empty.", parent=self.root); return
        path=filedialog.asksaveasfilename(parent=self.root,title=f"Export {fmt}",defaultextension="."+fmt.lower(),
            initialfile=self.name.replace("/","-")+"."+fmt.lower(),filetypes=[(fmt+" image", "*."+fmt.lower())])
        if not path:return
        try:
            bounds=[self._bounds(s) for s in self.shapes if self._bounds(s)]
            x0=min(b[0] for b in bounds); y0=min(b[1] for b in bounds); x1=max(b[2] for b in bounds); y1=max(b[3] for b in bounds)
            scale=2; pad=40; width=max(100,int((x1-x0+2*pad)*scale)); height=max(100,int((y1-y0+2*pad)*scale))
            img=Image.new("RGB",(width,height),"white"); draw=ImageDraw.Draw(img,"RGBA")
            def tr(x,y): return ((x-x0+pad)*scale,(y-y0+pad)*scale)
            for s in self.shapes:
                typ=s.get("type"); color=s.get("color",INK); sw=max(1,int(s.get("size",3)*scale))
                if typ in ("pen","marker"):
                    pts=[tr(*p) for p in s.get("points",[])]
                    if typ=="marker": sw=max(sw,18)
                    if len(pts)==1:
                        x,y=pts[0]; draw.ellipse((x-sw//2,y-sw//2,x+sw//2,y+sw//2),fill=color)
                    elif pts: draw.line(pts,fill=color,width=sw,joint="curve")
                elif typ in ("rect","ellipse","sticky","image"):
                    a=tr(s["x"],s["y"]); b=tr(s["x2"],s["y2"]); box=(a[0],a[1],b[0],b[1])
                    if typ=="rect": draw.rectangle(box,outline=color,width=sw)
                    elif typ=="ellipse": draw.ellipse(box,outline=color,width=sw)
                    elif typ=="sticky":
                        draw.rectangle(box,fill=s.get("fill","#fff0ac"),outline="#e4d48c",width=2)
                        draw.multiline_text((a[0]+16,a[1]+14),s.get("text",""),fill=INK,spacing=5)
                    elif typ=="image":
                        raw=base64.b64decode(s.get("data","")); paste=Image.open(io.BytesIO(raw)).convert("RGBA")
                        paste.thumbnail((box[2]-box[0],box[3]-box[1])); img.paste(paste,box[:2],paste)
                elif typ in ("line","arrow"):
                    a=tr(s["x"],s["y"]); b=tr(s["x2"],s["y2"]); draw.line((a,b),fill=color,width=sw)
                    if typ=="arrow":
                        angle=math.atan2(b[1]-a[1],b[0]-a[0]); size=18
                        for delta in (-.45,.45):
                            draw.line((b,(b[0]-size*math.cos(angle+delta),b[1]-size*math.sin(angle+delta))),fill=color,width=sw)
                elif typ=="text":
                    draw.multiline_text(tr(s["x"],s["y"]),s.get("text",""),fill=color,spacing=4)
            if fmt.upper()=="PDF": img.save(path,"PDF",resolution=150)
            else: img.save(path,"PNG")
            self.status_var.set(f"Exported {os.path.basename(path)}")
        except Exception as exc: messagebox.showerror("Export failed",str(exc),parent=self.root)

    def _export_menu(self):
        menu=tk.Menu(self.root,tearoff=False); menu.add_command(label="PNG image…",command=lambda:self.export_image("PNG")); menu.add_command(label="PDF document…",command=lambda:self.export_image("PDF"))
        try: menu.tk_popup(self.root.winfo_pointerx(),self.root.winfo_pointery())
        finally: menu.grab_release()

    def board_properties(self):
        self._set_tool("select")
        messagebox.showinfo("Board settings", f"Background: {self.template}\nObjects: {len(self.shapes)}\nZoom: {round(self.zoom*100)}%", parent=self.root)

    # ---------------------------------------------------------- collaboration
    def connect_dialog(self):
        url=self.server_var.get().strip(); room=self.room_var.get().strip()
        if not room:
            room=simpledialog.askstring("Board code","Enter a board code to join:",parent=self.root) or ""
            self.room_var.set(room)
        if not room:return
        self.user_name=self.user_var.get().strip() or "Guest"
        try:
            self.sync.connect(url,room,self.user_name,self.user_color)
            self.connect_btn.configure(text="Connecting…",state="disabled")
            self.status_var.set(f"Connecting to {room}…")
        except Exception as exc: messagebox.showerror("Connect failed",str(exc),parent=self.root)

    def disconnect(self):
        self.sync.disconnect(); self.remote_users.clear(); self.remote_cursors.clear()
        self.connection_label.configure(text="● Offline",foreground=MUTED)
        self.connect_btn.configure(text="Connect…",state="normal")
        self.people_var.set("Just you"); self.status_var.set("Offline editing")
        self._redraw()

    def copy_invite(self):
        text=f"Join my Boardly board\nServer: {self.server_var.get()}\nBoard code: {self.room_var.get()}"
        self.root.clipboard_clear(); self.root.clipboard_append(text); self.status_var.set("Invite details copied")

    def _broadcast_snapshot(self):
        self.sync.send({"type":"snapshot","name":self.name,"template":self.template,"shapes":self.shapes})

    def _poll_sync(self):
        try:
            while True:
                kind,payload=self.sync_queue.get_nowait()
                if kind=="status":
                    if payload:
                        self.connection_label.configure(text="● Live",foreground="#218653")
                        self.connect_btn.configure(text="Connected",state="normal")
                        self.status_var.set(f"Live collaboration · {self.room_var.get()}")
                        self._broadcast_snapshot()
                    else:
                        self.connection_label.configure(text="● Offline",foreground=MUTED)
                        self.connect_btn.configure(text="Connect…",state="normal")
                    self._update_people()
                elif kind=="error":
                    self.connection_label.configure(text="● Offline",foreground=MUTED)
                    self.connect_btn.configure(text="Connect…",state="normal")
                    self.status_var.set("Connection failed")
                    messagebox.showerror("Collaboration connection",payload,parent=self.root)
                elif kind=="message":
                    self._handle_sync_message(payload)
        except queue.Empty:
            pass
        self.root.after(100,self._poll_sync)

    def _handle_sync_message(self,m):
        typ=m.get("type")
        if typ=="snapshot":
            # Server sends canonical state when a participant joins. Keep local edits if already populated.
            if not self.shapes and m.get("shapes"):
                self.shapes=copy_shapes(m["shapes"]); self.template=m.get("template",self.template); self.template_var.set(self.template)
                self.name=m.get("name",self.name); self.title_var.set(self.name); self._redraw()
        elif typ=="operation":
            op=m.get("op")
            if op=="upsert":
                shape=m.get("shape",{}); existing=self._find_shape(shape.get("id"))
                if existing: existing.clear(); existing.update(shape)
                else:self.shapes.append(shape)
            elif op=="delete": self.shapes=[s for s in self.shapes if s.get("id")!=m.get("id")]
            elif op=="snapshot": self.shapes=copy_shapes(m.get("shapes",[]))
            self._redraw()
        elif typ=="presence":
            name=m.get("name","Guest")
            if m.get("x") is None: self.remote_cursors.pop(name,None)
            else:self.remote_cursors[name]=m
            if m.get("online"): self.remote_users[name]=m
            else:self.remote_users.pop(name,None)
            self._update_people(); self._redraw()

    def _update_people(self):
        names=sorted(set(self.remote_users)-{self.user_name})
        self.people_var.set("You · "+", ".join(names) if names else ("You · waiting for teammates" if self.sync.connected.is_set() else "Just you"))

    # --------------------------------------------------------------- dialogs
    def toggle_present(self):
        current=self.root.attributes("-fullscreen")
        self.root.attributes("-fullscreen",not current)

    def show_help(self):
        text="""Boardly shortcuts\n\nV — Pointer/select    H — Hand/pan\nP — Pen       M — Marker\nE — Eraser   R — Rectangle\nO — Ellipse  A — Arrow\nT — Text      S — Sticky note\n\nCtrl+S save · Ctrl+O open\nCtrl+Z undo · Ctrl+Shift+Z redo\nCtrl+D duplicate · Delete remove\nCtrl+mouse wheel zoom · F11 present\nRight-drag to pan the canvas."""
        messagebox.showinfo("Keyboard shortcuts",text,parent=self.root)

    def _on_close(self):
        self.sync.disconnect()
        self.root.destroy()


def _frange(start, stop, step):
    if step <= 0: return
    value=start
    while value < stop:
        yield value
        value += step


def main():
    root=tk.Tk()
    BoardlyApp(root)
    root.mainloop()

if __name__=="__main__":
    main()
