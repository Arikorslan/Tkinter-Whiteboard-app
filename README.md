# Boardly — Tkinter desktop edition

A practical desktop whiteboard built with Python's Tkinter/ttk, with the modern light layout from the selected mockup: classic menu, icon toolbar, focused canvas, compact color dock, collaborator avatars, and board settings. This replaces the earlier Tauri UI as a separate runnable edition; the existing `app/` project remains untouched.

## Features in this starter

- Traditional menu bar, labeled toolbar, properties panel, collaborators panel, and status bar
- Canvas with pan/zoom and dot, grid, lined, or blank background
- Separate Pointer and Pen tools; marker, partial rectangular stroke eraser, shapes, arrows, text, and sticky notes
- Incremental low-latency ink rendering, color swatches/custom color, adjustable stroke width, undo/redo, duplicate/delete
- A note-style text-entry editor with explicit Add/Cancel actions and multiline support
- Save/open `.board.json`, import images, export PNG/PDF
- Fullscreen presentation mode
- Optional self-hosted WebSocket collaboration relay with shared board codes, live pen/marker strokes while drawing (plus upsert previews for older clients), immediate shape and partial-erase updates, remote cursors, a compact live team chat, and persisted rooms
- PyInstaller build workflow for Windows `.exe` and Linux binary

## Run from source

Install Python 3.10+ (3.11 or 3.12 recommended) with Tk support, then:

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Ubuntu/Debian may need the OS Tk package: `sudo apt install python3-tk`.

## Real-time collaboration

Install the requirements and start the sync server on a machine reachable by the team:

```bash
python sync_server.py --host 0.0.0.0 --port 8765
```

In the app, choose **Share** or **Invite teammates…**, enter the server URL (same computer: `ws://localhost:8765`) and a shared board code, then connect. Teammates use the same server and code. Board snapshots are persisted to `board-data/`; set `BOARDLY_DATA_DIR` to change the directory.

This small starter relay does not include authentication or transport encryption. A board code acts as a room identifier, not a strong access-control system. Keep the server on a trusted private network, or put it behind TLS (`wss://`) and add authentication before public deployment.

## Build Windows `.exe` / Linux binary

Build on the target operating system because PyInstaller does not cross-compile platform executables:

```bash
python -m pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --onefile --windowed --name Boardly main.py
```

The executable is written to `dist/` (`dist/Boardly.exe` on Windows; `dist/Boardly` on Linux).

### GitHub Actions builds

The repository workflow at `.github/workflows/build-tkinter.yml` builds on Windows and Ubuntu and uploads both artifacts. Push this project to GitHub and run **Actions → Build Tkinter desktop app → Run workflow**. Linux build requires `python3-tk`; Windows output is a standalone `.exe`.

## Keyboard shortcuts

`V` Pointer/select · `H` Hand · `P` Pen · `M` Marker · `E` Eraser · `R` Rectangle · `O` Ellipse · `A` Arrow · `T` Text · `S` Sticky

`Ctrl+S` Save · `Ctrl+O` Open · `Ctrl+Z` Undo · `Ctrl+Shift+Z` Redo · `Ctrl+D` Duplicate · `Delete` Remove · `F11` Presentation · Ctrl+mouse-wheel Zoom · Right-drag Pan
