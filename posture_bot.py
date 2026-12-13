#!/usr/bin/env python3
"""PostureBot: a tiny 8-bit bot that bobs in your terminal and says
"Hey <name>, just reminding you to check your posture. Love you!" every N minutes.

Run it in a split pane next to Claude Code (or any terminal). It speaks
for as long as it's running. Press q (or Ctrl+C) to stop.

  python3 posture_bot.py                      # opens straight away; uses saved settings
  python3 posture_bot.py --name Meg --minutes 20
  python3 posture_bot.py --voice Samantha --rate 165
  python3 posture_bot.py --side               # open in a side pane next to your AI tool / editor

Keys:  r my reminder   n remind me now   + / - change minutes   m mute voice   b bot color   c change name   q quit
"""
import argparse
import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import time

IS_WIN = os.name == "nt"
if IS_WIN:
    import msvcrt
else:
    import fcntl
    import select

CONFIG = os.path.expanduser("~/.posture-bot.json")
DEFAULTS = {"name": "", "minutes": 30, "voice": "Kathy", "rate": None, "color": "periwinkle", "custom": ""}

BODY = "\033[38;2;156;168;255m"   # periwinkle
ACCENT = "\033[38;2;255;182;213m"  # blush
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG) as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG, "w") as f:
            json.dump(cfg, f, indent=2)
    except OSError:
        pass


def message(cfg):
    """The custom reminder if the user wrote one, else the default posture check."""
    custom = (cfg.get("custom") or "").strip()
    if custom:
        return custom
    who = f"Hey {cfg['name']}," if cfg["name"] else "Hey,"
    return f"{who} just reminding you to check your posture. Love you!"


WIN_SPEECH = """
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $env:PB_VOICE
if ($v) {
    $m = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Name -like ('*' + $v + '*') } | Select-Object -First 1
    if ($m) { $s.SelectVoice($m.VoiceInfo.Name) }
}
if ($env:PB_RATE) { $s.Rate = [int]$env:PB_RATE }
$s.Speak($env:PB_TEXT)
"""


def speak(text, voice, rate):
    """Start speech without blocking. Returns the Popen handle (or None)."""
    system = platform.system()
    try:
        if system == "Darwin":
            cmd = ["say", "-v", voice] + (["-r", str(rate)] if rate else []) + [text]
            return subprocess.Popen(cmd)
        if system == "Windows":
            # SAPI via PowerShell; text/voice go in env vars so nothing needs quoting.
            # A voice name with no match (e.g. the macOS default, Kathy) uses the system voice.
            env = dict(os.environ, PB_TEXT=text, PB_VOICE=voice or "",
                       PB_RATE=str(max(-10, min(10, round((rate - 170) / 15)))) if rate else "")
            script = base64.b64encode(WIN_SPEECH.encode("utf-16-le")).decode()
            return subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
                env=env, creationflags=0x08000000)    # CREATE_NO_WINDOW
        for tts in ("espeak-ng", "espeak", "spd-say"):
            if shutil.which(tts):
                return subprocess.Popen([tts, text])
    except OSError:
        pass
    return None


# --- the bot -------------------------------------------------------------

# name -> (body, legs); legs are a shade darker so the body reads as in front
PALETTES = {
    "periwinkle": ((156, 168, 255), (118, 130, 226)),
    "butter": ((255, 236, 153), (226, 196, 104)),
}
INK_RGB = (38, 38, 78)
BLUSH_RGB = (255, 182, 213)
BLUSH_TALK_RGB = (255, 150, 190)
SPRITE_W = 14
SPRITE_ROWS = 9               # terminal rows (2 pixels each)


def sprite_grid(blink, talking, happy, sunk, color="periwinkle"):
    """The bot as a grid of RGB pixels (None = transparent).
    Solid periwinkle face, big dark eyes, blush cheeks, no mouth.
    Drawn on a pixel grid (2 pixels per terminal row) so the bob is half a row:
    the legs are painted first and the body, in front, sinks one pixel over them.
    While talking the cheeks pulse; during a reminder the eyes smile shut."""
    BODY_RGB, LEG_RGB = PALETTES.get(color, PALETTES["periwinkle"])
    W, H = SPRITE_W, SPRITE_ROWS * 2
    grid = [[None] * W for _ in range(H)]

    def fill(x0, x1, y0, y1, rgb, dy=0):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                grid[y + dy][x] = rgb

    # legs (behind): 2 pixels tall, below the body
    fill(2, 4, 15, 16, LEG_RGB)
    fill(9, 11, 15, 16, LEG_RGB)

    # body (in front), shifted down half a row when sunk
    d = 1 if sunk else 0
    cheek = BLUSH_TALK_RGB if talking else BLUSH_RGB
    fill(2, 2, 1, 1, BODY_RGB, d)        # ears
    fill(11, 11, 1, 1, BODY_RGB, d)
    fill(0, 13, 3, 14, BODY_RGB, d)      # solid face
    if blink:
        fill(2, 4, 8, 8, INK_RGB, d)
        fill(9, 11, 8, 8, INK_RGB, d)
    elif happy:
        fill(2, 4, 7, 7, INK_RGB, d)
        fill(9, 11, 7, 7, INK_RGB, d)
    else:
        fill(2, 4, 6, 9, INK_RGB, d)
        fill(9, 11, 6, 9, INK_RGB, d)
    fill(1, 3, 10, 11, cheek, d)
    fill(10, 12, 10, 11, cheek, d)

    return grid


def sprite(blink, talking, happy, sunk, color="periwinkle"):
    """Terminal rows for the bot: pairs of grid pixels drawn with half-blocks."""
    grid = sprite_grid(blink, talking, happy, sunk, color)
    W = SPRITE_W
    margin = "  "
    rows = []
    for r in range(SPRITE_ROWS):
        line = ""
        for x in range(W):
            t, u = grid[2 * r][x], grid[2 * r + 1][x]
            if t is None and u is None:
                line += " "
            elif u is None:
                line += "\033[38;2;%d;%d;%dm▀%s" % (*t, RESET)
            elif t is None:
                line += "\033[38;2;%d;%d;%dm▄%s" % (*u, RESET)
            elif t == u:
                line += "\033[48;2;%d;%d;%dm %s" % (*t, RESET)
            else:
                line += "\033[38;2;%d;%d;%dm\033[48;2;%d;%d;%dm▀%s" % (*t, *u, RESET)
        rows.append(margin + line + margin)
    return rows


def fmt_clock(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


_last_size = None
PANEL_TEXT_W = 16


def wrap(text, width=PANEL_TEXT_W):
    """Word-wrap to a thin column; words longer than the column are split."""
    lines, line = [], ""
    for w in text.split(" "):
        while len(w) > width:
            if line:
                lines.append(line)
                line = ""
            lines.append(w[:width])
            w = w[width:]
        if len(line) + len(w) + (1 if line else 0) > width:
            lines.append(line)
            line = w
        else:
            line = (line + " " + w) if line else w
    lines.append(line)
    return lines


def render(cfg, remaining, t, talking, muted, flash, editing=None):
    cols, rows = shutil.get_terminal_size((60, 20))
    bob = int(t / 1.6) % 2                    # slow breathe: flips every 1.6s
    blink = (int(t * 10) % 40) == 0
    lines = sprite(blink, talking, flash, bob, cfg.get("color", "periwinkle"))
    sw = 18                                    # sprite width
    left = max(0, cols - sw - 2)               # sit on the right edge

    global _last_size
    out = ["\033[?25l\033[?7l"]                # hide cursor, no auto-wrap
    if _last_size != (cols, rows):             # pane resized: wipe stale frames
        out.append("\033[2J")
        _last_size = (cols, rows)
    canvas = [""] * (rows - 1)
    bubble_rows = {}

    def put(row, text, col=left):
        if 0 <= row < len(canvas):
            plain = bubble_rows.get(row, "")
            pad = " " * max(1, col - len(plain))
            colored = f"{ACCENT}{plain}{RESET}" if plain else ""
            canvas[row] = colored + (pad if plain else " " * col) + text

    top = 2
    for i, ln in enumerate(lines):
        put(top + i, ln)

    status = "voice muted" if muted else "voice on"
    put(top + 11, f"{DIM}  next in {RESET}{BOLD}{fmt_clock(remaining)}{RESET}", left)
    put(top + 12, f"{DIM}  every {cfg['minutes']:g} min{RESET}", left)
    put(top + 14, f"{DIM}  {status}{RESET}", left)
    keys = ("r  my reminder", "n  remind now", "+  longer", "-  shorter", "m  mute",
            "b  bot color", "c  change name", "q  quit")
    for i, note in enumerate(keys):
        put(top + 15 + i, f"{DIM}  {note}{RESET}", left)
    base = top + 24
    if editing is not None:
        field, buf = editing
        put(base, f"{ACCENT}  {'your name' if field == 'name' else 'your reminder'}:{RESET}", left)
        typed = wrap(buf + "▌")[-6:]
        for i, ln in enumerate(typed):
            put(base + 1 + i, f"{BOLD}  {ln}{RESET}", left)
        row = base + 2 + len(typed)
        hints = ["enter  save", "esc  cancel"]
        if field == "custom":
            hints += [""] + wrap("empty = posture check")
        for i, h in enumerate(hints):
            put(row + i, f"{DIM}  {h}{RESET}", left)
    elif flash:
        # what she's saying, in the column under the key notes
        for i, ln in enumerate(wrap(message(cfg))):
            put(base + i, f"{ACCENT}  {ln}{RESET}", left)

    for i, c in enumerate(canvas):             # absolute rows: nothing can scroll
        out.append(f"\033[{i + 1};1H{c}\033[K")
    sys.stdout.write("".join(out))
    sys.stdout.flush()


def read_key():
    if IS_WIN:
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):          # arrow/function key: swallow its second code
                msvcrt.getwch()
                return ""
            return ch
        return ""
    if select.select([sys.stdin], [], [], 0)[0]:
        return sys.stdin.read(1)
    return ""


def wait_for_key(seconds):
    """Sleep up to `seconds`, waking early on a keypress."""
    if IS_WIN:
        end = time.time() + seconds
        while time.time() < end and not msvcrt.kbhit():
            time.sleep(0.01)
    else:
        select.select([sys.stdin], [], [], seconds)


def lock_file(f):
    """Raise OSError if another copy holds the lock."""
    if IS_WIN:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def setup_windows_console():
    """Turn on ANSI colors/cursor moves and UTF-8 output (Windows 10+)."""
    import ctypes
    k32 = ctypes.windll.kernel32
    handle = k32.GetStdHandle(-11)
    mode = ctypes.c_uint32()
    if k32.GetConsoleMode(handle, ctypes.byref(mode)):
        k32.SetConsoleMode(handle, mode.value | 0x0004)    # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    sys.stdout.reconfigure(encoding="utf-8")


SIDE_COLS = 20


def pane_command(args):
    """The command that runs the bot itself, minus --side, as an argv list."""
    cmd = [sys.executable, os.path.abspath(__file__)]
    for k in ("name", "minutes", "voice", "rate"):
        v = getattr(args, k)
        if v is not None:
            cmd += ["--" + k, str(v)]
    return cmd


def _osa(script):
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True)


def _q(s):
    """Quote for AppleScript string literals."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _shrink_ghostty_split(info):
    """Ghostty splits 50/50; nudge the divider until the new pane is just wide
    enough for the bot. Best effort: it undershoots on purpose (8px steps are a
    bit smaller than a cell), so it converges instead of overshooting."""
    try:
        tid, tty = info.split("|")
        for _ in range(6):
            time.sleep(0.8)
            cols = int(subprocess.run(["stty", "-f", tty, "size"], capture_output=True,
                                      text=True).stdout.split()[1])
            if cols <= SIDE_COLS + 2:
                return
            _osa('tell application "Ghostty" to perform action "resize_split:right,%d" on terminal id %s'
                 % ((cols - SIDE_COLS - 2) * 8, _q(tid)))
    except (OSError, ValueError, IndexError):
        pass


def open_side_pane(args):
    """Open the bot in a new pane beside the current terminal. Returns a message.

    Works without a TTY (e.g. from an AI tool's shell), so it only looks at
    environment variables and the terminal's own CLI/scripting hooks."""
    import shlex
    argv = pane_command(args)
    line = " ".join(shlex.quote(a) for a in argv)
    env = os.environ
    prog = env.get("TERM_PROGRAM", "")

    def run(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True).returncode == 0
        except OSError:
            return False

    if env.get("TMUX") and shutil.which("tmux"):
        if run(["tmux", "split-window", "-h", "-d", "-l", str(SIDE_COLS)] + argv):
            return "opened in a tmux pane"
    if env.get("ZELLIJ") and shutil.which("zellij"):
        if run(["zellij", "run", "-d", "right", "--"] + argv):
            return "opened in a zellij pane"
    if env.get("WEZTERM_PANE") and shutil.which("wezterm"):
        if run(["wezterm", "cli", "split-pane", "--right", "--cells", str(SIDE_COLS), "--"] + argv):
            return "opened in a wezterm pane"
    if env.get("KITTY_WINDOW_ID") and shutil.which("kitten"):
        if run(["kitten", "@", "launch", "--location=vsplit", "--keep-focus"] + argv):
            return "opened in a kitty split"
    if env.get("WT_SESSION") and shutil.which("wt"):
        if run(["wt", "-w", "0", "split-pane", "-V", "-s", "0.2"] + argv):
            return "opened in a Windows Terminal pane"
    if platform.system() == "Darwin":
        if prog == "ghostty":
            r = _osa(
                'tell application "Ghostty"\n'
                '  set cfg to new surface configuration\n'
                '  set command of cfg to ' + _q(line) + '\n'
                '  set t to split (focused terminal of selected tab of front window) direction right with configuration cfg\n'
                '  return (id of t) & "|" & (tty of t)\n'
                'end tell')
            if r.returncode == 0:
                _shrink_ghostty_split(r.stdout.strip())
                return "opened in a Ghostty split"
        elif prog == "iTerm.app":
            r = _osa(
                'tell application "iTerm2" to tell current session of current window\n'
                '  set s to (split vertically with default profile command ' + _q(line) + ')\n'
                'end tell')
            if r.returncode == 0:
                return "opened in an iTerm2 split"
        elif prog == "Apple_Terminal":
            r = _osa('tell application "Terminal"\n  activate\n  do script ' + _q(line) + '\nend tell')
            if r.returncode == 0:
                return "opened in a new Terminal window (Terminal.app can't split panes; try tmux for a true side pane)"
    elif platform.system() == "Linux":
        for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
            if shutil.which(term):
                flag = "--" if term == "gnome-terminal" else "-e"
                if run([term, flag] + argv):
                    return "opened in a new " + term + " window"
    return None


def main():
    ap = argparse.ArgumentParser(prog="posturebot", description="Cute posture reminder bot.")
    ap.add_argument("--name", help="what the bot calls you")
    ap.add_argument("--minutes", type=float, help="reminder interval in minutes")
    ap.add_argument("--voice", help="voice name (macOS: say -v '?'; Windows: part of an installed voice name, e.g. Zira)")
    ap.add_argument("--rate", type=int, help="speech rate, words/min; default is the voice's own speed")
    ap.add_argument("--side", action="store_true",
                    help="open the bot in a new pane beside this terminal (tmux, zellij, wezterm, kitty, Ghostty, iTerm2, Windows Terminal...)")
    args = ap.parse_args()

    if args.side:
        msg = open_side_pane(args)
        if msg:
            print("posturebot: " + msg)
            return
        sys.exit("posturebot: couldn't open a split pane here. Open a new terminal tab or split yourself and run: posturebot")

    if IS_WIN:
        setup_windows_console()
    lock = open(os.path.expanduser("~/.posture-bot.lock"), "w")
    try:
        lock_file(lock)
    except OSError:
        sys.exit("posture-bot is already running in another pane - close that one first.")

    cfg = load_config()
    for k in ("name", "minutes", "voice", "rate"):
        v = getattr(args, k)
        if v is not None:
            cfg[k] = v
    save_config(cfg)

    if not IS_WIN:
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)
    sys.stdout.write("\033[?1049h\033[2J")    # alternate screen: leaves no scrollback junk

    muted = False
    editing = None          # None, or the name being typed
    proc = None
    flash_until = 0
    start = time.time()
    deadline = start + cfg["minutes"] * 60
    try:
        while True:
            now = time.time()
            key = read_key()
            if editing is not None:
                field, buf = editing
                limit = 14 if field == "name" else 140
                if key in ("\n", "\r"):
                    cfg[field] = buf.strip()
                    save_config(cfg)
                    editing = None
                elif key == "\x1b":
                    editing = None
                elif key in ("\x7f", "\x08"):
                    editing = (field, buf[:-1])
                elif key and key.isprintable() and len(buf) < limit:
                    editing = (field, buf + key)
                elif key == "\x03":
                    break
                key = ""
            elif key == "b":
                names = list(PALETTES)
                cfg["color"] = names[(names.index(cfg.get("color")) + 1) % len(names)] if cfg.get("color") in names else names[0]
                save_config(cfg)
                key = ""
            elif key == "c":
                editing = ("name", cfg["name"])
                key = ""
            elif key == "r":
                editing = ("custom", cfg.get("custom", ""))
                key = ""
            if key in ("q", "\x03"):
                break
            if key == "m":
                muted = not muted
            if key in ("+", "="):
                cfg["minutes"] += 1
                deadline = now + cfg["minutes"] * 60
                save_config(cfg)
            if key in ("-", "_"):
                cfg["minutes"] = max(1, cfg["minutes"] - 1)
                deadline = now + cfg["minutes"] * 60
                save_config(cfg)

            if now >= deadline or key == "n":
                if not muted:
                    proc = speak(message(cfg), cfg["voice"], cfg["rate"])
                flash_until = now + 8
                deadline = now + cfg["minutes"] * 60

            talking = bool(proc and proc.poll() is None and int((now - start) * 6) % 2)
            render(cfg, deadline - now, now - start, talking, muted, now < flash_until, editing)
            wait_for_key(0.1)                          # wake instantly on a keypress
    except KeyboardInterrupt:
        pass
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
        if not IS_WIN:
            termios.tcsetattr(fd, termios.TCSANOW, old)
        sys.stdout.write(f"\033[?7h\033[?25h\033[?1049l{BODY}bye! chin up ♡{RESET}\n")


if __name__ == "__main__":
    main()
