"""Modern, restrained ttk/Tk layout inspired by the selected Boardly mockup."""
from __future__ import annotations

import asyncio
import queue
import time
import tkinter as tk
from tkinter import messagebox, ttk

from board_core import BLUE, COLORS, INK, MUTED, TOOLS, BoardlyApp, copy_shapes


class ModernBoardlyApp(BoardlyApp):
    """Keep the canvas/data engine; replace the UI with the selected layout."""

    def _configure_style(self):
        self.ui_bg = "#f7f8fa"
        self.surface = "#ffffff"
        self.side = "#f4f6f8"
        self.border = "#dce1e7"
        self.hover = "#eef3f9"
        self.text_main = "#263341"
        self.text_muted = "#73808e"
        self.accent = "#3979c6"
        self.root.configure(bg=self.ui_bg)
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=self.ui_bg)
        style.configure("Panel.TFrame", background=self.side)
        style.configure("Surface.TFrame", background=self.surface)
        style.configure("TLabel", background=self.ui_bg, foreground=self.text_main, font=("Segoe UI", 9))
        style.configure("Panel.TLabel", background=self.side, foreground=self.text_main, font=("Segoe UI", 9))
        style.configure("Header.TLabel", background=self.side, foreground=self.text_main, font=("Segoe UI", 10, "bold"))
        style.configure("Muted.TLabel", background=self.side, foreground=self.text_muted, font=("Segoe UI", 8))
        style.configure("Top.TLabel", background=self.surface, foreground=self.text_main, font=("Segoe UI", 9))
        style.configure("Brand.TLabel", background=self.surface, foreground="#263f59", font=("Segoe UI", 15, "bold"))
        style.configure("TButton", padding=(8, 5), font=("Segoe UI", 9), background=self.surface)
        style.map("TButton", background=[("active", self.hover), ("disabled", self.side)])
        style.configure("Primary.TButton", padding=(9, 5), font=("Segoe UI", 9, "bold"), background=self.accent, foreground="white")
        style.map("Primary.TButton", background=[("active", "#2e68ad")], foreground=[("active", "white")])
        style.configure("TCombobox", padding=(5, 5), fieldbackground=self.surface, background=self.surface)
        style.configure("TEntry", padding=(5, 5), fieldbackground=self.surface)
        style.configure("TScale", background=self.side, troughcolor="#d9e0e8")

    def _build_layout(self):
        # Window header, with the familiar desktop brand/title and compact actions.
        header = tk.Frame(self.root, bg=self.surface, padx=14, pady=8)
        header.pack(fill="x")
        mark = tk.Label(header, text="B", bg=self.accent, fg="white", font=("Segoe UI", 12, "bold"), width=2, height=1)
        mark.pack(side="left", padx=(0, 8))
        ttk.Label(header, text="Boardly", style="Brand.TLabel").pack(side="left", padx=(0, 18))
        self.title_var = tk.StringVar(value=self.name)
        title = ttk.Entry(header, textvariable=self.title_var, width=25, font=("Segoe UI", 10, "bold"))
        title.pack(side="left", ipady=2)
        title.bind("<FocusOut>", self._name_changed)
        title.bind("<Return>", self._name_changed)

        self.undo_btn = ttk.Button(header, text="↶  Undo", command=self.undo)
        self.undo_btn.pack(side="right", padx=(4, 0))
        self.redo_btn = ttk.Button(header, text="↷  Redo", command=self.redo)
        self.redo_btn.pack(side="right", padx=4)
        ttk.Button(header, text="Export", command=self._export_menu).pack(side="right", padx=4)
        ttk.Button(header, text="Save", command=self.save_board).pack(side="right", padx=4)
        self.connection_label = tk.Label(header, text="●  Offline", bg=self.surface, fg=self.text_muted, font=("Segoe UI", 9))
        self.connection_label.pack(side="right", padx=(12, 2))
        self.connect_btn = ttk.Button(header, text="Share", style="Primary.TButton", command=self.connect_dialog)
        self.connect_btn.pack(side="right", padx=4)
        tk.Frame(self.root, bg=self.border, height=1).pack(fill="x")

        # Traditional menu is created by the base class. The modern action strip sits below it.
        toolbar = tk.Frame(self.root, bg=self.surface, padx=10, pady=6)
        toolbar.pack(fill="x")
        self.tool_buttons = {}
        self.tool_icons = {}
        self.tool_labels = {}
        for idx, (key, _glyph, label) in enumerate(TOOLS):
            button = tk.Frame(toolbar, bg=self.surface, width=68, height=55,
                              highlightthickness=0, highlightbackground="#b9d2ef", cursor="hand2")
            button.pack(side="left", padx=2, pady=1)
            button.pack_propagate(False)
            icon = tk.Canvas(button, width=32, height=26, bg=self.surface,
                             highlightthickness=0, bd=0, cursor="hand2")
            icon.pack(pady=(4, 0))
            caption = tk.Label(button, text=label, bg=self.surface, fg="#536272",
                               font=("Segoe UI", 8), cursor="hand2")
            caption.pack(pady=(0, 3))
            callback = lambda _e=None, k=key: self._set_tool(k)
            for widget in (button, icon, caption):
                widget.bind("<Button-1>", callback)
            self.tool_buttons[key] = button
            self.tool_icons[key] = icon
            self.tool_labels[key] = caption
            self._draw_tool_icon(icon, key, "#526273")
            if idx in (1, 4, 7):
                tk.Frame(toolbar, bg=self.border, width=1, height=32).pack(side="left", padx=7)
        tk.Frame(self.root, bg=self.border, height=1).pack(fill="x")

        body = tk.Frame(self.root, bg=self.surface)
        body.pack(fill="both", expand=True)
        self.left_panel = tk.Frame(body, bg=self.side, width=154, padx=12, pady=14)
        self.left_panel.pack(side="left", fill="y")
        self.left_panel.pack_propagate(False)
        self._build_properties(self.left_panel)

        canvas_shell = tk.Frame(body, bg=self.border, padx=1, pady=1)
        canvas_shell.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(canvas_shell, bg="white", highlightthickness=0, cursor="crosshair", takefocus=True)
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

        self.right_panel = tk.Frame(body, bg=self.side, width=246, padx=14, pady=14)
        self.right_panel.pack(side="right", fill="y")
        self.right_panel.pack_propagate(False)
        self._build_collab_panel(self.right_panel)

        footer = tk.Frame(self.root, bg=self.surface, padx=12, pady=6)
        footer.pack(fill="x")
        tk.Frame(self.root, bg=self.border, height=1).place(relx=0, rely=1, anchor="sw", relwidth=1)
        self.status_var = tk.StringVar(value="Ready  ·  Offline editing")
        ttk.Label(footer, textvariable=self.status_var, style="Top.TLabel").pack(side="left")
        self.zoom_var = tk.StringVar(value="100%")
        self.shape_var = tk.StringVar(value="0 objects")
        ttk.Label(footer, textvariable=self.zoom_var, style="Top.TLabel").pack(side="right")
        ttk.Label(footer, textvariable=self.shape_var, style="Top.TLabel").pack(side="right", padx=(0, 16))

    def _draw_tool_icon(self, canvas, tool, color):
        canvas.delete("all")
        common = {"fill": color, "width": 2, "capstyle": tk.ROUND, "joinstyle": tk.ROUND}
        if tool == "select":
            canvas.create_polygon(7, 4, 7, 22, 12, 17, 16, 24, 19, 22, 15, 15, 23, 15,
                                  fill=color, outline=color, width=1)
        elif tool == "hand":
            canvas.create_line(8, 14, 8, 8, 10, 8, 11, 13, 11, 6, 14, 6, 15, 13, 15, 8, 18, 8, 19, 14, 20, 12, 23, 13, 21, 21, 17, 24, 12, 23, 8, 18, **common)
        elif tool == "pen":
            canvas.create_line(7, 21, 20, 8, **common)
            canvas.create_polygon(18, 6, 22, 10, 24, 5, fill=color, outline=color)
            canvas.create_line(6, 22, 10, 21, **common)
        elif tool == "marker":
            canvas.create_polygon(7, 18, 18, 7, 23, 12, 12, 23, fill="", outline=color, width=2)
            canvas.create_line(9, 20, 14, 22, **common)
            canvas.create_line(17, 8, 22, 13, **common)
        elif tool == "eraser":
            canvas.create_polygon(6, 17, 15, 7, 24, 15, 17, 23, 10, 23, fill="", outline=color, width=2)
            canvas.create_line(12, 21, 20, 21, **common)
        elif tool == "rect":
            canvas.create_rectangle(5, 6, 25, 21, outline=color, width=2)
        elif tool == "ellipse":
            canvas.create_oval(5, 6, 25, 21, outline=color, width=2)
        elif tool == "arrow":
            canvas.create_line(6, 21, 22, 6, **common)
            canvas.create_line(14, 6, 22, 6, 22, 14, **common)
        elif tool == "text":
            canvas.create_text(16, 14, text="T", fill=color, font=("Segoe UI", 19, "bold"))
            canvas.create_line(8, 6, 24, 6, **common)
        elif tool == "sticky":
            canvas.create_rectangle(6, 4, 22, 22, outline=color, width=2)
            canvas.create_line(16, 22, 16, 16, 22, 16, **common)
            canvas.create_line(9, 9, 18, 9, **common)
            canvas.create_line(9, 13, 16, 13, **common)

    def _build_properties(self, parent):
        ttk.Label(parent, text="Colors", style="Header.TLabel").pack(anchor="w", pady=(1, 8))
        palette = tk.Frame(parent, bg=self.side)
        palette.pack(anchor="w", pady=(0, 8))
        self.swatch_buttons = []
        for i, color in enumerate(COLORS):
            swatch = tk.Canvas(palette, width=28, height=28, bg=self.side, highlightthickness=0, bd=0, cursor="hand2")
            swatch.grid(row=i // 3, column=i % 3, padx=3, pady=3)
            swatch.create_oval(4, 4, 24, 24, fill=color, outline="#ffffff", width=1, tags=("dot",))
            if color.lower() == self.color.lower():
                swatch.create_oval(1, 1, 27, 27, outline=self.accent, width=2, tags=("ring",))
                swatch.tag_raise("dot")
            swatch.bind("<Button-1>", lambda _e, col=color: self._set_color(col))
            self.swatch_buttons.append((swatch, color))
        custom = ttk.Button(parent, text="＋  Custom color", command=self._choose_color)
        custom.pack(fill="x", pady=(1, 16))

        tk.Frame(parent, bg=self.border, height=1).pack(fill="x", pady=(0, 14))
        ttk.Label(parent, text="Stroke width", style="Header.TLabel").pack(anchor="w")
        self.size_var = tk.IntVar(value=self.size)
        self.size_scale = ttk.Scale(parent, from_=1, to=24, command=self._size_changed)
        self.size_scale.set(self.size)
        self.size_scale.pack(fill="x", pady=(8, 3))
        self.size_label = ttk.Label(parent, text="3 px", style="Muted.TLabel")
        self.size_label.pack(anchor="e")

    def _build_collab_panel(self, parent):
        self.server_var = tk.StringVar(value="ws://localhost:8765")
        self.room_var = tk.StringVar(value="TEAM-42")
        self.completed_stroke_ids = set()
        self.user_var = tk.StringVar(value=self.user_name)
        self.people_var = tk.StringVar(value="1 person")

        head = tk.Frame(parent, bg=self.side)
        head.pack(fill="x", pady=(0, 4))
        ttk.Label(head, text="Collaborators", style="Header.TLabel").pack(side="left")
        ttk.Label(head, textvariable=self.people_var, style="Muted.TLabel").pack(side="right")
        self.people_list = tk.Frame(parent, bg=self.side)
        self.people_list.pack(fill="x", pady=(3, 12))
        tk.Frame(parent, bg=self.border, height=1).pack(fill="x", pady=(0, 14))

        ttk.Label(parent, text="Board settings", style="Header.TLabel").pack(anchor="w", pady=(0, 9))
        ttk.Label(parent, text="Background", style="Panel.TLabel").pack(anchor="w")
        self.template_var = tk.StringVar(value=self.template)
        combo = ttk.Combobox(parent, textvariable=self.template_var,
                             values=["Dots", "Grid", "Lined", "Blank"], state="readonly")
        combo.pack(fill="x", pady=(4, 12))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._template_changed())

        ttk.Label(parent, text="Zoom", style="Panel.TLabel").pack(anchor="w", pady=(0, 4))
        zoom_row = tk.Frame(parent, bg=self.side)
        zoom_row.pack(fill="x")
        ttk.Button(zoom_row, text="−", width=3, command=lambda: self.zoom_at(1/1.2)).pack(side="left")
        self.zoom_panel_var = tk.StringVar(value="100%")
        ttk.Label(zoom_row, textvariable=self.zoom_panel_var, style="Panel.TLabel", width=7, anchor="center").pack(side="left", expand=True)
        ttk.Button(zoom_row, text="＋", width=3, command=lambda: self.zoom_at(1.2)).pack(side="left")
        ttk.Button(parent, text="Fit board", command=self.zoom_fit).pack(fill="x", pady=(8, 4))

        tk.Frame(parent, bg=self.border, height=1).pack(fill="x", pady=(14, 12))
        self.collab_hint = ttk.Label(parent, text="Offline editing is ready. Invite your team to work on this board live.", style="Muted.TLabel", wraplength=208, justify="left")
        self.collab_hint.pack(anchor="w", pady=(0, 8))
        ttk.Button(parent, text="Invite teammates…", style="Primary.TButton", command=self.connect_dialog).pack(fill="x")
        ttk.Button(parent, text="Copy invite details", command=self.copy_invite).pack(fill="x", pady=(6, 0))

        tk.Frame(parent, bg=self.border, height=1).pack(fill="x", pady=(13, 10))
        chat_head = tk.Frame(parent, bg=self.side)
        chat_head.pack(fill="x", pady=(0, 5))
        ttk.Label(chat_head, text="Team chat", style="Header.TLabel").pack(side="left")
        self.chat_status_var = tk.StringVar(value="Connect to chat")
        ttk.Label(chat_head, textvariable=self.chat_status_var, style="Muted.TLabel").pack(side="right")
        chat_box = tk.Frame(parent, bg=self.surface, highlightthickness=1, highlightbackground=self.border)
        chat_box.pack(fill="both", expand=True, pady=(0, 7))
        self.chat_log = tk.Text(chat_box, height=5, wrap="word", state="disabled", bd=0,
                                padx=8, pady=7, bg=self.surface, fg=self.text_main,
                                font=("Segoe UI", 8), spacing1=1, spacing3=3,
                                highlightthickness=0)
        self.chat_log.pack(fill="both", expand=True)
        self.chat_log.tag_configure("time", foreground=self.text_muted, font=("Segoe UI", 7))
        self.chat_log.tag_configure("mine", foreground=self.accent, font=("Segoe UI", 8, "bold"))
        self.chat_log.tag_configure("peer", foreground=self.text_main, font=("Segoe UI", 8, "bold"))
        self.chat_log.tag_configure("body", foreground=self.text_main, font=("Segoe UI", 8))
        self.chat_messages = []
        self.chat_row = tk.Frame(parent, bg=self.side)
        self.chat_row.pack(fill="x")
        self.chat_entry = tk.Entry(self.chat_row, bg=self.surface, fg=self.text_main,
                                  insertbackground=self.accent, relief="flat", bd=0,
                                  highlightthickness=1, highlightbackground=self.border,
                                  highlightcolor=self.accent, font=("Segoe UI", 9))
        self.chat_entry.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 6))
        self.chat_entry.insert(0, "Message the team…")
        self.chat_entry.configure(fg=self.text_muted)
        self.chat_entry.bind("<FocusIn>", self._chat_focus_in)
        self.chat_entry.bind("<FocusOut>", self._chat_focus_out)
        self.chat_entry.bind("<Return>", self._send_chat_message)
        ttk.Button(self.chat_row, text="↑", width=3, style="Primary.TButton",
                   command=self._send_chat_message).pack(side="right")
        self._update_people()

    def _on_down(self, event):
        if self.tool in ("text", "sticky"):
            self.canvas.focus_set()
            wx, wy = self._world(event.x, event.y)
            self._open_note_editor(wx, wy, sticky=(self.tool == "sticky"))
            return
        super()._on_down(event)

    def _open_note_editor(self, wx, wy, sticky=False):
        dialog = tk.Toplevel(self.root)
        dialog.title("New sticky note" if sticky else "Add text")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)
        paper = "#fff8df"
        dialog.configure(bg="#f2f4f7")

        card = tk.Frame(dialog, bg=self.surface, padx=18, pady=16, highlightthickness=1,
                        highlightbackground=self.border)
        card.pack(fill="both", expand=True, padx=12, pady=12)
        head = tk.Frame(card, bg=self.surface)
        head.pack(fill="x", pady=(0, 10))
        tk.Label(head, text="✎", bg="#e9f1fb", fg=self.accent, width=3, height=1,
                 font=("Segoe UI Symbol", 12, "bold")).pack(side="left", padx=(0, 9))
        labels = tk.Frame(head, bg=self.surface)
        labels.pack(side="left", fill="x", expand=True)
        tk.Label(labels, text="STICKY NOTE" if sticky else "TEXT", bg=self.surface,
                 fg=self.text_muted, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(labels, text="Add a clear thought to the board", bg=self.surface,
                 fg=self.text_main, font=("Segoe UI", 12, "bold")).pack(anchor="w")

        field_wrap = tk.Frame(card, bg=paper, highlightthickness=1, highlightbackground="#e9ddb5")
        field_wrap.pack(fill="both", expand=True)
        field = tk.Text(field_wrap, width=38, height=7, wrap="word", undo=True,
                        bg=paper, fg="#263341", insertbackground=self.accent,
                        relief="flat", bd=0, padx=13, pady=11,
                        font=("Segoe UI", 11), spacing1=2, spacing3=3)
        field.pack(fill="both", expand=True)
        field.focus_set()
        hint = tk.Label(card, text="Tip: keep it short and specific.  Ctrl+Enter to add  ·  Esc to cancel",
                        bg=self.surface, fg=self.text_muted, font=("Segoe UI", 8))
        hint.pack(anchor="w", pady=(8, 12))
        actions = tk.Frame(card, bg=self.surface)
        actions.pack(fill="x")
        done = {"value": False}
        def close():
            if not done["value"]:
                done["value"] = True
                dialog.destroy()
        def commit(_event=None):
            value = field.get("1.0", "end-1c").strip()
            if not value:
                field.focus_set()
                return "break"
            done["value"] = True
            if sticky:
                shape = {"id": self._id(), "type": "sticky", "x": wx, "y": wy,
                         "x2": wx+240, "y2": wy+170, "text": value,
                         "color": self.color, "fill": "#fff0ac"}
            else:
                shape = {"id": self._id(), "type": "text", "x": wx, "y": wy,
                         "text": value, "color": self.color, "font_size": 18, "width": 360}
            dialog.destroy()
            self._add_shape(shape)
            return "break"
        ttk.Button(actions, text="Cancel", command=close).pack(side="right")
        ttk.Button(actions, text="Add to board", style="Primary.TButton", command=commit).pack(side="right", padx=(0, 8))
        field.bind("<Control-Return>", commit)
        dialog.bind("<Escape>", lambda _e: close())
        dialog.protocol("WM_DELETE_WINDOW", close)
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width()-dialog.winfo_width())//2
        y = self.root.winfo_rooty() + (self.root.winfo_height()-dialog.winfo_height())//2
        dialog.geometry(f"+{x}+{y}")

    def _set_color(self, color):
        self.color = color
        for swatch_canvas, swatch_color in getattr(self, "swatch_buttons", []):
            swatch_canvas.delete("ring")
            if swatch_color.lower() == color.lower():
                swatch_canvas.create_oval(1, 1, 27, 27, outline=self.accent, width=2, tags=("ring",))
                swatch_canvas.tag_raise("dot")
        self._redraw()

    def _set_tool(self, tool):
        self.tool = tool
        self.eraser_active = False
        self.eraser_changed = False
        if tool != "eraser":
            self.eraser_cursor = None
            if hasattr(self, "canvas"):
                self.canvas.delete("eraser-cursor")
        cursors = {"select": "arrow", "hand": "hand2", "pen": "pencil", "marker": "crosshair", "eraser": "crosshair", "text": "xterm", "sticky": "crosshair"}
        self.canvas.configure(cursor=cursors.get(tool, "crosshair"))
        for key, button in self.tool_buttons.items():
            active = key == tool
            fill = "#e7f0fb" if active else self.surface
            ink = self.accent if active else "#536272"
            button.configure(bg=fill, highlightthickness=1 if active else 0,
                             highlightbackground="#b9d2ef", highlightcolor="#b9d2ef")
            self.tool_icons[key].configure(bg=fill)
            self.tool_labels[key].configure(bg=fill, fg=ink)
            self._draw_tool_icon(self.tool_icons[key], key, ink)

    def disconnect(self):
        super().disconnect()
        self.connect_btn.configure(text="Share", state="normal")
        self.connection_label.configure(text="●  Offline", fg=self.text_muted)
        self.collab_hint.configure(text="Offline editing is ready. Invite your team to work on this board live.")
        self.chat_status_var.set("Connect to chat")
        self._update_people()

    def connect_dialog(self):
        if self.sync.connected.is_set():
            self.disconnect()
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Invite teammates")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)
        dialog.configure(bg=self.surface)
        panel = tk.Frame(dialog, bg=self.surface, padx=22, pady=20)
        panel.pack(fill="both", expand=True)
        tk.Label(panel, text="Share this board", bg=self.surface, fg=self.text_main,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w")
        tk.Label(panel, text="Teammates connect with the same server and board code.", bg=self.surface,
                 fg=self.text_muted, font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 16))
        for label, variable in [("Your name", self.user_var), ("Sync server address", self.server_var), ("Board code", self.room_var)]:
            tk.Label(panel, text=label, bg=self.surface, fg=self.text_main, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(6, 3))
            ttk.Entry(panel, textvariable=variable, width=42).pack(fill="x", ipady=2)
        note = tk.Label(panel, text="Start sync_server.py on a computer the team can reach. For a remote team, use a secure wss:// endpoint.",
                        bg=self.surface, fg=self.text_muted, font=("Segoe UI", 8), wraplength=340, justify="left")
        note.pack(anchor="w", pady=(12, 14))
        actions = tk.Frame(panel, bg=self.surface)
        actions.pack(fill="x")
        ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="right")
        def connect_and_close():
            url = self.server_var.get().strip()
            room = self.room_var.get().strip()
            if not url or not room:
                messagebox.showwarning("Missing details", "Enter a server address and board code.", parent=dialog)
                return
            self.user_name = self.user_var.get().strip() or "Guest"
            try:
                self.sync.connect(url, room, self.user_name, self.user_color)
                self.connect_btn.configure(text="Connecting…", state="disabled")
                self.status_var.set(f"Connecting to {room}…")
                self.collab_hint.configure(text=f"Connecting to board {room}…")
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror("Connect failed", str(exc), parent=dialog)
        ttk.Button(actions, text="Connect", style="Primary.TButton", command=connect_and_close).pack(side="right", padx=(0, 8))
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width()-dialog.winfo_width())//2
        y = self.root.winfo_rooty() + (self.root.winfo_height()-dialog.winfo_height())//2
        dialog.geometry(f"+{x}+{y}")

    def _chat_focus_in(self, _event=None):
        if self.chat_entry.get() == "Message the team…":
            self.chat_entry.delete(0, "end")
            self.chat_entry.configure(fg=self.text_main)

    def _chat_focus_out(self, _event=None):
        if not self.chat_entry.get().strip():
            self.chat_entry.delete(0, "end")
            self.chat_entry.insert(0, "Message the team…")
            self.chat_entry.configure(fg=self.text_muted)

    def _send_chat_message(self, _event=None):
        text = self.chat_entry.get().strip()
        if not text or text == "Message the team…":
            return "break"
        if not self.sync.connected.is_set():
            self.chat_status_var.set("Connect to send")
            return "break"
        text = text[:1000]
        message = {"type": "chat", "text": text, "name": self.user_name,
                   "color": self.user_color, "sent_at": time.time()}
        self._append_chat_message(message)
        self.sync.send(message)
        self.chat_entry.delete(0, "end")
        self.chat_entry.focus_set()
        return "break"

    def _append_chat_message(self, message):
        text = str(message.get("text", "")).strip()
        if not text:
            return
        name = str(message.get("name", "Teammate"))[:48]
        sent_at = message.get("sent_at", time.time())
        try:
            stamp = time.strftime("%H:%M", time.localtime(float(sent_at)))
        except (TypeError, ValueError, OSError):
            stamp = time.strftime("%H:%M")
        self.chat_messages.append((stamp, name, text))
        self.chat_messages = self.chat_messages[-40:]
        self.chat_log.configure(state="normal")
        self.chat_log.delete("1.0", "end")
        for stamp, sender, body in self.chat_messages:
            self.chat_log.insert("end", stamp + "  ", "time")
            tag = "mine" if sender == self.user_name else "peer"
            self.chat_log.insert("end", sender + "\n", tag)
            self.chat_log.insert("end", body + "\n\n", "body")
        self.chat_log.configure(state="disabled")
        self.chat_log.see("end")

    def _update_people(self):
        if not hasattr(self, "people_list"): 
            return
        for child in self.people_list.winfo_children():
            child.destroy()
        participants = [(self.user_name, self.user_color, True)]
        participants.extend((name, data.get("color", BLUE), False)
                            for name, data in sorted(self.remote_users.items())
                            if name != self.user_name)
        self.people_var.set(f"{len(participants)} {('person' if len(participants)==1 else 'people')}")
        for name, color, is_self in participants:
            row = tk.Frame(self.people_list, bg=self.side, pady=4)
            row.pack(fill="x")
            initials = "".join(part[0] for part in name.split()[:2]).upper()[:2] or "?"
            avatar = tk.Label(row, text=initials, bg=color, fg="white", width=3, height=1,
                              font=("Segoe UI", 8, "bold"), padx=4, pady=3)
            avatar.pack(side="left", padx=(0, 9))
            detail = tk.Frame(row, bg=self.side)
            detail.pack(side="left", fill="x", expand=True)
            tk.Label(detail, text=name + ("  (you)" if is_self else ""), bg=self.side,
                     fg=self.text_main, font=("Segoe UI", 9)).pack(anchor="w")
            tk.Label(detail, text="Online" if is_self or self.sync.connected.is_set() else "Local", bg=self.side,
                     fg=self.text_muted, font=("Segoe UI", 8)).pack(anchor="w")

    def _poll_sync(self):
        try:
            while True:
                kind, payload = self.sync_queue.get_nowait()
                if kind == "status":
                    if payload:
                        self.connection_label.configure(text="●  Live", fg="#218653")
                        self.connect_btn.configure(text="Disconnect", state="normal")
                        self.status_var.set(f"Live collaboration  ·  {self.room_var.get()}")
                        self.collab_hint.configure(text=f"Collaborating on {self.room_var.get()}")
                        self.chat_status_var.set("Live")
                    else:
                        self.connection_label.configure(text="●  Offline", fg=self.text_muted)
                        if self.connect_btn.winfo_exists():
                            self.connect_btn.configure(text="Share", state="normal")
                        self.chat_status_var.set("Connect to chat")
                    self._update_people()
                elif kind == "error":
                    self.connection_label.configure(text="●  Offline", fg=self.text_muted)
                    self.connect_btn.configure(text="Share", state="normal")
                    self.status_var.set("Connection failed")
                    self.collab_hint.configure(text="Could not connect. Check the server address and try again.")
                    self.chat_status_var.set("Unavailable")
                    messagebox.showerror("Collaboration connection", payload, parent=self.root)
                elif kind == "message":
                    self._handle_sync_message(payload)
        except queue.Empty:
            pass
        self.root.after(20, self._poll_sync)

    def _handle_sync_message(self, message):
        typ = message.get("type")
        if typ == "snapshot":
            if message.get("authoritative"):
                self.shapes = copy_shapes(message.get("shapes", []))
                self.template = message.get("template", self.template)
                self.template_var.set(self.template)
                self.name = message.get("name", self.name)
                self.title_var.set(self.name)
                self._redraw()
            else:
                self._broadcast_snapshot()
        elif typ == "chat":
            self._append_chat_message(message)
        elif typ == "live_stroke":
            self._handle_live_stroke(message)
        elif typ == "operation":
            if message.get("preview"):
                self._handle_preview_shape(message.get("shape", {}), message.get("name", "Teammate"))
                return
            op = message.get("op")
            if op == "upsert":
                shape = message.get("shape", {})
                sid = shape.get("id")
                if not sid:
                    return
                existing = self._find_shape(sid)
                if existing:
                    existing.clear(); existing.update(shape)
                else:
                    self.shapes.append(shape)
                if shape.get("type") in ("pen", "marker"):
                    self.completed_stroke_ids.add(str(sid))
                self.remote_live_strokes.pop(str(sid), None)
                self.canvas.delete(f"remote-live:{sid}")
                self._refresh_shape_on_canvas(sid)
            elif op == "delete":
                sid = message.get("id")
                self.shapes = [shape for shape in self.shapes if shape.get("id") != sid]
                self.canvas.delete(f"shape:{sid}")
                if self.selected == sid:
                    self.selected = None
        elif typ == "presence":
            name = message.get("name", "Guest")
            was_present = name in self.remote_users
            if message.get("x") is None or message.get("y") is None:
                self.remote_cursors.pop(name, None)
            else:
                self.remote_cursors[name] = message
            if message.get("online"):
                self.remote_users[name] = message
            else:
                self.remote_users.pop(name, None)
                self.remote_cursors.pop(name, None)
                for sid, stroke in list(self.remote_live_strokes.items()):
                    if stroke.get("name") == name:
                        self.remote_live_strokes.pop(sid, None)
                        self.canvas.delete(f"remote-live:{sid}")
            is_present = name in self.remote_users
            if was_present != is_present:
                self._update_people()
            self._draw_remote_cursors()

    def _handle_preview_shape(self, shape, name):
        """Consume a full-shape preview as a fallback for older clients/servers."""
        sid = str(shape.get("id", ""))
        points = shape.get("points", [])
        if sid in self.completed_stroke_ids or not sid or not points or shape.get("type") not in ("pen", "marker"): 
            return
        current = self.remote_live_strokes.get(sid)
        known = len(current.get("points", [])) if current else 0
        if current is None and points:
            self._handle_live_stroke({
                "action": "start", "id": sid, "tool": shape.get("type", "pen"),
                "color": shape.get("color", BLUE), "size": shape.get("size", 3),
                "name": name, "point": points[0],
            })
            known = 1
        for point in points[known:]:
            self._handle_live_stroke({
                "action": "point", "id": sid, "tool": shape.get("type", "pen"),
                "color": shape.get("color", BLUE), "size": shape.get("size", 3),
                "name": name, "point": point,
            })

    def _handle_live_stroke(self, message):
        sid = str(message.get("id", ""))
        if not sid:
            return
        action = message.get("action")
        tag = f"remote-live:{sid}"
        if action in ("end", "cancel"):
            self.remote_live_strokes.pop(sid, None)
            self.canvas.delete(tag)
            return
        point = message.get("point")
        if action == "start":
            self.completed_stroke_ids.discard(sid)
            self.canvas.delete(tag)
            stroke = {
                "id": sid, "tool": message.get("tool", "pen"),
                "color": message.get("color", BLUE), "size": message.get("size", 3),
                "name": message.get("name", "Guest"), "points": [],
            }
            self.remote_live_strokes[sid] = stroke
        else:
            stroke = self.remote_live_strokes.get(sid)
            if not stroke:
                # Recover gracefully if a point packet arrives after a dropped start packet.
                stroke = {
                    "id": sid, "tool": message.get("tool", "pen"),
                    "color": message.get("color", BLUE), "size": message.get("size", 3),
                    "name": message.get("name", "Guest"), "points": [],
                }
                self.remote_live_strokes[sid] = stroke
        if not isinstance(point, (tuple, list)) or len(point) != 2:
            return
        old = stroke["points"][-1] if stroke["points"] else None
        stroke["points"].append([float(point[0]), float(point[1])])
        color = self._lighten(stroke["color"]) if stroke["tool"] == "marker" else stroke["color"]
        width = max(1, float(stroke.get("size", 3))*self.zoom)
        if stroke["tool"] == "marker":
            width = max(width, 10*self.zoom)
        current = self._screen(*stroke["points"][-1])
        if old is None:
            radius = max(1, width/2)
            self.canvas.create_oval(current[0]-radius, current[1]-radius, current[0]+radius, current[1]+radius,
                fill=color, outline="", tags=("remote-live", tag))
        else:
            previous = self._screen(*old)
            self.canvas.create_line(*previous, *current, fill=color, width=width,
                capstyle=tk.ROUND, joinstyle=tk.ROUND, tags=("remote-live", tag))

    def _redraw(self):
        super()._redraw()
        if hasattr(self, "zoom_panel_var"):
            self.zoom_panel_var.set(f"{round(self.zoom * 100)}%")


def run():
    root = tk.Tk()
    ModernBoardlyApp(root)
    root.mainloop()
