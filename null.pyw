"""Null. Needs: py -m pip install pynput"""
import json
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog

from pynput import keyboard, mouse

if sys.platform == "win32":
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass

HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
FOLDER, SETTINGS = HERE / "macros", HERE / "settings.json"
BLACK, LINE, DIM, MID, WHITE = "#000000", "#2A2A2A", "#141414", "#808080", "#F2F2F2"

cfg = {"record": "F8", "play": "F9", "stop": "F10", "delay": "0", "repeat": "1",
       "speed": "1.0", "gap": "0.5", "moves": True, "clicks": True, "keys": True,
       "top": True, "hide": False}
try:
    cfg.update(json.loads(SETTINGS.read_text()))
except (OSError, ValueError):
    pass

events = []
recording = playing = False
unsaved = False
last_time = 0.0
version = 0  # goes up when the macro changes, so the preview redraws
window_box = (0, 0, 0, 0)
stop_flag = threading.Event()
commands = queue.Queue()


def add(kind, **data):
    global last_time
    now = time.perf_counter()
    events.append({"type": kind, "delay": now - last_time, **data})
    last_time = now


def hotkey(action):
    return keyboard.Key[cfg[action].lower()]


def pack_key(key):
    if isinstance(key, keyboard.Key):
        return {"name": key.name}
    return {"vk": key.vk, "char": key.char}


def unpack_key(data):
    if "name" in data:
        return keyboard.Key[data["name"]]
    if data["vk"] is not None:
        return keyboard.KeyCode.from_vk(data["vk"])
    return keyboard.KeyCode.from_char(data["char"])


def on_press(key):
    for name in ("record", "play", "stop"):
        if key == hotkey(name):
            if name == "stop":
                stop_flag.set()
            else:
                commands.put((name,))
            return
    if recording and cfg["keys"]:
        add("key", key=pack_key(key), down=True)


def on_release(key):
    if recording and cfg["keys"] and key not in [hotkey(n) for n in ("record", "play", "stop")]:
        add("key", key=pack_key(key), down=False)


def on_move(x, y):
    if recording and cfg["moves"]:
        add("move", x=x, y=y)


def on_click(x, y, button, pressed):
    left, top, right, bottom = window_box
    if recording and cfg["clicks"] and not (left <= x <= right and top <= y <= bottom):
        add("click", x=x, y=y, button=button.name, down=pressed)


def on_scroll(x, y, dx, dy):
    if recording and cfg["clicks"]:
        add("scroll", x=x, y=y, dx=dx, dy=dy)


def run(steps, times, rate, delay, gap):
    mc, kc = mouse.Controller(), keyboard.Controller()
    keys, buttons = set(), set()
    total = max(sum(e["delay"] for e in steps), 0.001)
    count = 0
    try:
        stop_flag.wait(delay)
        while not stop_flag.is_set() and (times == 0 or count < times):
            done = 0.0
            for e in steps:
                if stop_flag.wait(e["delay"] / rate):
                    break
                done += e["delay"]
                commands.put(("progress", done / total, count + 1))
                if e["type"] == "key":
                    key = unpack_key(e["key"])
                    if e["down"]:
                        kc.press(key)
                        keys.add(key)
                    else:
                        kc.release(key)
                        keys.discard(key)
                    continue
                mc.position = (e["x"], e["y"])
                if e["type"] == "click":
                    button = mouse.Button[e["button"]]
                    if e["down"]:
                        mc.press(button)
                        buttons.add(button)
                    else:
                        mc.release(button)
                        buttons.discard(button)
                elif e["type"] == "scroll":
                    mc.scroll(e["dx"], e["dy"])
            count += 1
            if times == 0 or count < times:
                stop_flag.wait(gap)
    finally:  # never leave a key or button stuck down
        for key in keys:
            kc.release(key)
        for button in buttons:
            mc.release(button)
        commands.put(("done",))


def can_discard():
    return not (unsaved and events) or messagebox.askyesno(
        "Unsaved recording", "Discard the unsaved recording?", default="no", parent=root)


def toggle_record():
    global recording, last_time, version, unsaved
    if playing or (not recording and not can_discard()):
        return
    recording = not recording
    if recording:
        events.clear()
        last_time = time.perf_counter()
        status.set("Recording")
        if cfg["hide"]:
            root.iconify()
    else:
        version += 1
        unsaved = True
        status.set("Recorded")
        root.deiconify()


def play():
    global playing
    if playing or recording or not events:
        return
    try:
        times = int(fields["repeat"].get())
        delay, rate, gap = (float(fields[k].get()) for k in ("delay", "speed", "gap"))
        if not (times >= 0 and 0 <= delay <= 3600 and 0 < rate <= 100 and 0 <= gap <= 3600):
            raise ValueError
    except ValueError:
        messagebox.showerror("Check settings", "Use numbers of 0 or more. Speed must be above 0, up to 100.")
        return
    playing = True
    stop_flag.clear()
    status.set("Playing")
    if cfg["hide"]:
        root.iconify()
    threading.Thread(target=run, args=(list(events), times, rate, delay, gap), daemon=True).start()


def ask_name(start=""):
    name = simpledialog.askstring("Null", "Name this macro", initialvalue=start, parent=root)
    return "".join(c for c in name or "" if c.isalnum() or c in " -_").strip()


def write(name, data):
    path = FOLDER / f"{name}.json"
    if path.exists() and not messagebox.askyesno("Replace macro", f"Replace {name}?"):
        return False
    try:
        FOLDER.mkdir(exist_ok=True)
        path.write_text(json.dumps(data))
    except OSError:
        messagebox.showerror("Not saved", "Windows would not save that name. Try another.")
        return False
    return True


def save(_=None):
    global unsaved
    if recording or not events:
        status.set("Record something first")
        return
    name = ask_name()
    if name and write(name, events):
        unsaved = False
        status.set(f"Saved {name}")
        refresh()


def selected():
    picked = listing.curselection()
    return FOLDER / f"{listing.get(picked[0])}.json" if picked else None


def load(then_play=False):
    global version, unsaved
    path = selected()
    if not path or recording or playing:
        return
    try:
        data = json.loads(path.read_text())
        if not all("type" in e and "delay" in e for e in data):
            raise ValueError
    except (OSError, ValueError, TypeError):
        messagebox.showerror("Cannot open", "That file is not a Null macro.")
        return
    if not can_discard():
        return
    events[:] = data
    unsaved = False
    version += 1
    status.set(f"Loaded {path.stem}")
    show("Macro")
    if then_play:
        play()


def rename(copy=False):
    path = selected()
    if not path:
        return
    name = ask_name(path.stem + (" copy" if copy else ""))
    if not name or name.lower() == path.stem.lower():
        return
    try:
        if write(name, json.loads(path.read_text())) and not copy:
            path.unlink()
    except (OSError, ValueError):
        messagebox.showerror("Cannot change", "That macro could not be read or moved.")
    refresh()


def delete():
    path = selected()
    if path and messagebox.askyesno("Delete macro", f"Delete {path.stem}? This cannot be undone."):
        path.unlink(missing_ok=True)
        refresh()


def clear():
    global version, unsaved
    if not (recording or playing) and can_discard():
        unsaved = False
        events.clear()
        version += 1
        status.set("Ready")


def refresh(*_):
    listing.delete(0, "end")
    for path in sorted(FOLDER.glob("*.json"), key=lambda p: p.stem.lower()):
        if search.get().lower() in path.stem.lower():
            listing.insert("end", path.stem)
    empty.configure(text="" if listing.size() else "No macros to show. Record one, then press Save.")


if sys.platform == "win32" and not getattr(sys, "frozen", False):
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Null.MacroRecorder")
root = tk.Tk()
try:
    root.iconbitmap(default=str(HERE / "null.ico"))
except tk.TclError:
    pass
scale = max(root.winfo_fpixels("1i") / 96, 1)


def px(n):
    return int(n * scale)


def label(parent, text="", size=10, colour=WHITE, **extra):
    return tk.Label(parent, text=text, bg=BLACK, fg=colour, font=("Segoe UI", size), **extra)


def rule(parent, **pack):
    tk.Frame(parent, bg=LINE, height=1, width=1).pack(**pack)


def button(parent, text, command):
    box = tk.Frame(parent, bg=LINE, padx=1, pady=1)
    b = tk.Button(box, text=text, command=command, bg=BLACK, fg=WHITE, bd=0, pady=px(6),
                  padx=px(10), activebackground=DIM, activeforeground=WHITE,
                  font=("Segoe UI", 10), cursor="hand2", highlightthickness=0)
    b.pack(fill="both", expand=True)
    b.bind("<Enter>", lambda _: (box.configure(bg=MID), b.configure(bg=DIM)))
    b.bind("<Leave>", lambda _: (box.configure(bg=LINE), b.configure(bg=BLACK)))
    box.button = b
    return box


def toolbar(parent, items):
    bar = tk.Frame(parent, bg=BLACK)
    bar.pack(side="bottom", fill="x", pady=(px(10), 0))
    for i, (text, command) in enumerate(items):
        bar.columnconfigure(i, weight=1)
        button(bar, text, command).grid(row=0, column=i, sticky="nsew", padx=px(3))


def show(name):
    for key, page in pages.items():
        page.pack_forget()
        nav[key].button.configure(fg=WHITE if key == name else MID)
        marks[key].configure(bg=WHITE if key == name else LINE)
    pages[name].pack(fill="both", expand=True, padx=px(18), pady=px(14))
    if name == "Library":
        refresh()


root.title("Null")
root.configure(bg=BLACK)
root.geometry(f"{px(820)}x{px(580)}")
root.minsize(px(760), px(560))
root.attributes("-topmost", cfg["top"])
status, search = tk.StringVar(value="Ready"), tk.StringVar()
fields = {k: tk.StringVar(value=cfg[k]) for k in ("repeat", "speed", "delay", "gap")}

side = tk.Frame(root, bg=BLACK, width=px(160))
side.pack(side="left", fill="y")
side.pack_propagate(False)
tk.Frame(root, bg=LINE, width=1).pack(side="left", fill="y")
label(side, "N U L L", 22).pack(pady=px(20))
rule(side, fill="x", padx=px(18), pady=(0, px(14)))
pages, nav, marks = {}, {}, {}
for name in ("Macro", "Library", "Settings"):
    pages[name] = tk.Frame(root, bg=BLACK)
    row = tk.Frame(side, bg=BLACK)
    row.pack(fill="x", padx=px(12), pady=px(4))
    marks[name] = tk.Frame(row, bg=LINE, width=px(3))
    marks[name].pack(side="left", fill="y")
    nav[name] = button(row, name, lambda n=name: show(n))
    nav[name].pack(side="left", fill="x", expand=True, padx=(px(6), 0))
hint = label(side, colour=MID, justify="left")
hint.pack(side="bottom", pady=px(18))

# Macro page
main = pages["Macro"]
tk.Label(main, textvariable=status, bg=BLACK, fg=WHITE, anchor="w",
         font=("Segoe UI Light", 26)).pack(fill="x")
rule(main, fill="x", pady=px(8))
cards = tk.Frame(main, bg=BLACK)
cards.pack(fill="x")
stats = []
for i, title in enumerate(("Actions", "Seconds", "Clicks", "Key presses")):
    cards.columnconfigure(i, weight=1, uniform="card")
    card = tk.Frame(cards, bg=BLACK, highlightthickness=1, highlightbackground=LINE)
    card.grid(row=0, column=i, sticky="ew", padx=px(3))
    value = label(card, "0", 18)
    value.pack()
    label(card, title, 9, MID).pack()
    stats.append(value)
toolbar(main, [("Record", toggle_record), ("Play", play), ("Stop", stop_flag.set),
               ("Save to library", save), ("Clear", clear)])
loop_text = label(main, "", 9, MID, anchor="w")
loop_text.pack(side="bottom", fill="x")
progress = tk.Canvas(main, bg=DIM, height=px(4), highlightthickness=0)
progress.pack(side="bottom", fill="x")
bar = progress.create_rectangle(0, 0, 0, px(4), fill=WHITE, width=0)
canvas = tk.Canvas(main, bg=BLACK, height=px(200), highlightthickness=1, highlightbackground=LINE)
canvas.pack(fill="both", expand=True, pady=px(10))

# Library page
lib = pages["Library"]
label(lib, "Library", 24, anchor="w").pack(fill="x")
rule(lib, fill="x", pady=px(8))
label(lib, "Search", 9, MID, anchor="w").pack(fill="x")
tk.Entry(lib, textvariable=search, bg=BLACK, fg=WHITE, insertbackground=WHITE, relief="flat",
         highlightthickness=1, highlightbackground=LINE, highlightcolor=MID,
         font=("Segoe UI", 12)).pack(fill="x", ipady=px(5))
toolbar(lib, [("Open", load), ("Play", lambda: load(True)), ("Rename", rename),
              ("Duplicate", lambda: rename(True)), ("Delete", delete)])
empty = label(lib, colour=MID)
empty.pack(side="bottom")
listing = tk.Listbox(lib, bg=BLACK, fg=WHITE, selectbackground=LINE, selectforeground=WHITE,
                     activestyle="none", relief="flat", highlightthickness=1,
                     highlightbackground=LINE, highlightcolor=LINE, font=("Segoe UI", 13))
listing.pack(fill="both", expand=True, pady=(px(10), 0))
listing.bind("<Double-Button-1>", lambda _: load())
search.trace_add("write", refresh)

# Settings page
opts = pages["Settings"]
label(opts, "Settings", 24, anchor="w").pack(fill="x")
rule(opts, fill="x", pady=px(8))


def line(text):
    row = tk.Frame(opts, bg=BLACK)
    row.pack(fill="x", pady=px(1))
    label(row, text).pack(side="left")
    rule(opts, fill="x")
    return row


for key, text in (("repeat", "Repeat (0 = forever)"), ("speed", "Speed"),
                  ("delay", "Start delay, seconds"), ("gap", "Pause between repeats, seconds")):
    tk.Entry(line(text), textvariable=fields[key], width=8, bg=BLACK, fg=WHITE, justify="center",
             insertbackground=WHITE, relief="flat", highlightthickness=1,
             highlightbackground=LINE, highlightcolor=MID).pack(side="right", ipady=px(2))


def toggle(key, text):
    def flip():
        cfg[key] = not cfg[key]
        box.button.configure(text="On" if cfg[key] else "Off", fg=WHITE if cfg[key] else MID)
        root.attributes("-topmost", cfg["top"])

    box = button(line(text), "On" if cfg[key] else "Off", flip)
    box.button.configure(pady=0, width=4, fg=WHITE if cfg[key] else MID)
    box.pack(side="right")


for key, text in (("moves", "Record mouse movement"), ("clicks", "Record clicks and scrolling"),
                  ("keys", "Record keyboard"), ("top", "Always on top"),
                  ("hide", "Minimize while recording or playing")):
    toggle(key, text)


def show_hints():
    hint.configure(text=f"{cfg['record']}   Record\n{cfg['play']}   Play\n{cfg['stop']}   Stop\nCtrl+S   Save")


def key_menu(action, text):
    var = tk.StringVar(value=cfg[action])

    def change(choice):
        if choice != cfg[action] and choice in (cfg["record"], cfg["play"], cfg["stop"]):
            var.set(cfg[action])
            messagebox.showerror("Hotkey in use", f"{choice} already does something else.")
            return
        cfg[action] = choice
        show_hints()

    menu = tk.OptionMenu(line(text), var, *[f"F{n}" for n in range(1, 13)], command=change)
    menu.configure(bg=BLACK, fg=WHITE, activebackground=DIM, activeforeground=WHITE, bd=0,
                   highlightthickness=1, highlightbackground=LINE, width=4)
    menu["menu"].configure(bg=BLACK, fg=WHITE, activebackground=LINE)
    menu.pack(side="right")


for action, text in (("record", "Record key"), ("play", "Play key"), ("stop", "Stop key")):
    key_menu(action, text)


def draw():
    canvas.delete("all")
    w, h = canvas.winfo_width(), canvas.winfo_height()
    for x in range(0, w, px(32)):
        canvas.create_line(x, 0, x, h, fill=DIM)
    for y in range(0, h, px(32)):
        canvas.create_line(0, y, w, y, fill=DIM)
    points = [(e["x"], e["y"]) for e in events if "x" in e]
    if len(points) < 2:
        canvas.create_text(w / 2, h / 2, fill=MID, text=f"Press {cfg['record']} to record")
        return
    xs, ys = zip(*points)
    k = min((w - 40) / max(max(xs) - min(xs), 1), (h - 40) / max(max(ys) - min(ys), 1))
    path = [(20 + (x - min(xs)) * k, 20 + (y - min(ys)) * k) for x, y in points]
    canvas.create_line(*path, fill=MID, width=px(2))
    for e in events:
        if e["type"] == "click" and e["down"]:
            x, y = 20 + (e["x"] - min(xs)) * k, 20 + (e["y"] - min(ys)) * k
            canvas.create_oval(x - 5, y - 5, x + 5, y + 5, outline=WHITE)


def poll():
    global window_box, playing
    x, y = root.winfo_rootx(), root.winfo_rooty()
    window_box = (x, y, x + root.winfo_width(), y + root.winfo_height())
    fraction = None
    while not commands.empty():
        command = commands.get()
        if command[0] == "record":
            toggle_record()
        elif command[0] == "play":
            play()
        elif command[0] == "progress":
            fraction = command[1]
            loop_text.configure(text=f"Loop {command[2]}")
        else:
            playing = False
            fraction = 0
            status.set("Ready")
            loop_text.configure(text="")
            root.deiconify()
    if fraction is not None:
        progress.coords(bar, 0, 0, progress.winfo_width() * fraction, px(4))
    state = (version, recording, len(events), canvas.winfo_width(), canvas.winfo_height())
    if state != poll.drawn:
        poll.drawn = state
        totals = (len(events), f"{sum(e['delay'] for e in events):.1f}",
                  sum(e["type"] == "click" and e["down"] for e in events),
                  sum(e["type"] == "key" and e["down"] for e in events))
        for widget, total in zip(stats, totals):
            widget.configure(text=total)
        if not recording:
            draw()
    root.after(50, poll)


def close():
    stop_flag.set()
    cfg.update({k: v.get() for k, v in fields.items()})
    try:
        SETTINGS.write_text(json.dumps(cfg))
    except OSError:
        pass
    root.after(150, root.destroy)


poll.drawn = None
root.bind("<Control-s>", save)
root.protocol("WM_DELETE_WINDOW", close)
keyboard.Listener(on_press=on_press, on_release=on_release).start()
mouse.Listener(on_move=on_move, on_click=on_click, on_scroll=on_scroll).start()
show_hints()
show("Macro")
poll()
root.mainloop()
