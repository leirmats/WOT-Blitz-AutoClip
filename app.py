import os, sys, threading, subprocess, shutil, tempfile, time
import base64
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinterdnd2 import TkinterDnD, DND_FILES
import cv2
import numpy as np
import re
try:
    import pytesseract
except Exception:
    pytesseract = None


def _hidden_subprocess_options():
    """Prevent FFmpeg console windows from appearing on Windows."""
    if os.name != "nt":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    # Keep FFmpeg from competing aggressively with the game or other
    # foreground applications while encoding or concatenating clips.
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    creationflags |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    return {
        "creationflags": creationflags,
        "startupinfo": startupinfo,
    }

def _never_show_console_windows():
    """Make every child process on Windows start without a console window.

    The EXE is built with --windowed, so a console program started from it
    (ffmpeg.exe, tesseract.exe, ...) gets a brand new console window unless
    CREATE_NO_WINDOW is passed. That window takes keyboard and mouse focus
    for a moment, which interrupts the game. Patching Popen covers every
    call, including ones made inside libraries such as pytesseract.
    """
    if os.name != "nt" or getattr(subprocess.Popen, "_autoclip_hidden", False):
        return
    original_init = subprocess.Popen.__init__
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    def hidden_init(self, *args, **kwargs):
        kwargs["creationflags"] = (kwargs.get("creationflags") or 0) | no_window
        if kwargs.get("startupinfo") is None:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = subprocess.SW_HIDE
            kwargs["startupinfo"] = si
        original_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = hidden_init
    subprocess.Popen._autoclip_hidden = True


_never_show_console_windows()

APP="WoT Blitz AutoClip"
AUTO_MODE="Automatisk – les tanknavn fra videoen"
MANUAL_MODE="Manuell – én tank for hele videoen"
UNKNOWN_TANK="Ukjent tank"

# In a PyInstaller --onefile build, __file__ points into the temporary
# extraction directory. tank_data.json is packaged next to the EXE, so
# prefer the EXE directory and keep a bundled fallback for development.
if getattr(sys, "frozen", False):
    _tank_data_candidates = [
        Path(sys.executable).resolve().parent / "tank_data.json",
        Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "tank_data.json",
    ]
else:
    _tank_data_candidates = [
        Path(__file__).resolve().parent / "tank_data.json",
    ]

TANK_DATA_PATH = next((p for p in _tank_data_candidates if p.exists()), _tank_data_candidates[0])

try:
    import json
    with TANK_DATA_PATH.open("r", encoding="utf-8") as _f:
        TANK_DATA = json.load(_f)
except Exception as _e:
    TANK_DATA = []

if not TANK_DATA:
    raise RuntimeError("Tankdatabasen mangler. Bygget må inneholde tank_data.json.")

# Replay vehicle id -> in-game name, tier and class (built by build_tanks.py
# from game data; see there). Covers tanks the BlitzHangar list lacks.
_vehicle_names_candidates = [p.with_name("vehicle_names.json") for p in _tank_data_candidates]
try:
    _vn_path = next((p for p in _vehicle_names_candidates if p.exists()), None)
    with _vn_path.open("r", encoding="utf-8") as _f:
        VEHICLE_NAMES = {str(k): v for k, v in json.load(_f).items() if isinstance(v, dict) and v.get("name")}
except Exception:
    VEHICLE_NAMES = {}

_known_tank_names = {x["name"].casefold() for x in TANK_DATA}
for _v in VEHICLE_NAMES.values():
    if _v.get("tier") and _v.get("type") and _v["name"].casefold() not in _known_tank_names:
        TANK_DATA.append({"name": _v["name"], "tier": _v["tier"], "type": _v["type"]})
        _known_tank_names.add(_v["name"].casefold())

TANK_TYPES = ["Alle tanks", "Light", "Medium", "Heavy", "Tank Destroyer"]
TANKS = ["Velg tank…"] + [x["name"] for x in sorted(TANK_DATA, key=lambda x: x["name"].casefold())]
TANKS_BY_TYPE = {
    "Alle tanks": TANKS,
    "Light": ["Velg tank…"] + [x["name"] for x in sorted(TANK_DATA, key=lambda x: x["name"].casefold()) if x["type"] == "Light"],
    "Medium": ["Velg tank…"] + [x["name"] for x in sorted(TANK_DATA, key=lambda x: x["name"].casefold()) if x["type"] == "Medium"],
    "Heavy": ["Velg tank…"] + [x["name"] for x in sorted(TANK_DATA, key=lambda x: x["name"].casefold()) if x["type"] == "Heavy"],
    "Tank Destroyer": ["Velg tank…"] + [x["name"] for x in sorted(TANK_DATA, key=lambda x: x["name"].casefold()) if x["type"] == "Tank Destroyer"],
}
TANK_TIERS = {x["name"]: x.get("tier", "") for x in TANK_DATA}
TANK_STATE_PATH = Path(os.environ.get("APPDATA", str(Path.home()))) / "WoT Blitz AutoClip" / "tank_picker.json"
EXT={".mp4",".mkv",".avi",".mov",".webm",".ts",".m4v"}

def find_ffmpeg():
    """Find the bundled FFmpeg executable in both PyInstaller and source runs."""
    import sys
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys._MEIPASS) / "ffmpeg.exe")
        candidates.append(Path(sys.executable).resolve().parent / "ffmpeg.exe")
    else:
        candidates.append(Path(__file__).resolve().parent / "ffmpeg.exe")
        candidates.append(Path(__file__).resolve().parent / "build_tools" / "ffmpeg.exe")
    for p in candidates:
        if p.exists():
            return str(p)
    return shutil.which("ffmpeg")


REF_B64 = {
    "countdown_text": "iVBORw0KGgoAAAANSUhEUgAAAJoAAAAWCAAAAAAd5tpoAAAA9klEQVRIDc3BQW7TAABFwXn3P/THRm2hxJWIlUVm8rbytvK28rbytvK28rZyZciHhWX51+QvywvlymIZMZosRk6jNTJiDY18mkNuypVl+bCwLIflNIdGlmUxTf5YlptyZU1M08iyLMtpmqaROTVNy2/LstyUK2tyGDktaw45jZjMIYuJ5cuy3JQry1qYFpZlTQ5zalpDFpNvluWmXFlM0zSxLMunoWlOTUyYnJZluSlXhtY0jSzLEOYfWUzT5MOy3JT/thwW1nyT5dGy3JQry2nkyzKEeRTLg+WmPG8e5PXytHmU18uz5kJeL0+aH+TF8pz5SV7sF0czihepBoDuAAAAAElFTkSuQmCC",
    "countdown": "iVBORw0KGgoAAAANSUhEUgAAAKwAAABFCAAAAADyEVJOAAABcUlEQVRo3u2Z4ZKDIAyECXPv/8rfzbTXTrW0RkmCnMmvTg3ZZQ2yaCldQRkUfMemczL98+LnXkPeqSKtnztD9g3nb0TzmkjJyMjIyMjI8I6t/ZaNJGw2bF0Z0bkm+WRxvlWgee39XxSiKcjSyuPh0jYqNDm07pSabN1lTJ8MWdlJPozgdrE1bF1hkdep7KuW6wosSrF7waDloyarhe4dIgZtoO0UTKr4k/U/PdYyUViTFbfkLbIxbwUYoyw758fQNgDXJXnpBea4HE+hrBhlvlorbIjRsBMrE9Jnvm9Za2vLUeuCtKwiCoWNjL7bPjDv00Bihe0DDFcWjq/VXmU5+JyQQLIcOBYMI9vpy2TQAiMQ81JGhpnIliTrRFZSWS+yksom2djGMWg5whCzDf7LSWH0gVHmmGnwSdxKFkLg6jwde8WXHNo+6AWrJ5t0TBvITGQj2NYyEVtbBHyRrOXAE6ee+k65F8cPxkGJ5ZcXDGF+AbiCZkSkUCT8AAAAAElFTkSuQmCC",
    "lobby": "iVBORw0KGgoAAAANSUhEUgAAAJ8AAAAZCAAAAAAKmaP5AAAA9ElEQVRIx+2W0Q6EIAwEGeP///LeSal6Gg0ooA/XB4wa22XaUgnJFCoaZ+4o8TSEd9tf31/fkzZ2iMGNA2J8tboe+pIyqvPDvZPWXch8LlwVOOQmKOqS4lo+DtS2f42U5rU89HdT9DtfKORCaMJPk2dupg2So/r1Z5693rQJ6lzIKj2peqY4BlRAw70s/UvDSrpEQNutxn5LeRfP6lvO0V1U5+ojhkf0nR2oizTDaWI144be8pATRXajuTbjxR5jrxvp47yx1qNyAudCCSuGBpIm+A71eWNk/1yMobPlz7nUPRGnqjeA6gy7cfcBRQloMHJ/7AOEe2Auy2Q6eQAAAABJRU5ErkJggg==",
    "battle_button": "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",
}
_REF_CACHE = {}
_REF_MASK_CACHE = {}
_COUNTDOWN_TEMPLATES = None

def _ref_image(name):
    """Decode a bundled reference image as BGR and validate it."""
    if name not in _REF_CACHE:
        raw = base64.b64decode(REF_B64[name])
        arr = np.frombuffer(raw, dtype=np.uint8)
        image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            raise RuntimeError(f"Referansebildet '{name}' kunne ikke dekodes.")
        _REF_CACHE[name] = image
    return _REF_CACHE[name]


def _ref_mask(name):
    """Return a cached grayscale reference image."""
    if name not in _REF_MASK_CACHE:
        _REF_MASK_CACHE[name] = cv2.cvtColor(_ref_image(name), cv2.COLOR_BGR2GRAY)
    return _REF_MASK_CACHE[name]


def _countdown_templates():
    """Build and cache the same five countdown templates once."""
    global _COUNTDOWN_TEMPLATES
    if _COUNTDOWN_TEMPLATES is None:
        ref = _ref_mask("countdown_text")
        templates = []
        for scale in (0.85, 0.92, 1.00, 1.08, 1.15):
            tw = max(20, int(ref.shape[1] * scale))
            th = max(10, int(ref.shape[0] * scale))
            templates.append(cv2.resize(ref, (tw, th), interpolation=cv2.INTER_NEAREST))
        _COUNTDOWN_TEMPLATES = tuple(templates)
    return _COUNTDOWN_TEMPLATES


def _tank_key(value):
    return re.sub(r"[^a-z0-9]+", "", str(value).casefold())


def _tesseract_setup():
    """Find the bundled OCR engine in the frozen app or source checkout."""
    if pytesseract is None:
        return False
    candidates = []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        candidates.extend([base / "tesseract" / "tesseract.exe",
                           Path(sys.executable).resolve().parent / "tesseract" / "tesseract.exe"])
        tessdata = base / "tesseract" / "tessdata"
        if tessdata.exists():
            os.environ["TESSDATA_PREFIX"] = str(tessdata)
    else:
        base = Path(__file__).resolve().parent
        candidates.extend([base / "build_tools" / "tesseract" / "tesseract.exe",
                           base / "tesseract" / "tesseract.exe"])
    for candidate in candidates:
        if candidate.exists():
            pytesseract.pytesseract.tesseract_cmd = str(candidate)
            return True
    return False


def _tank_match_index(tank_names):
    """Normalized key -> tank name, used for exact and fuzzy OCR matching."""
    index = {}
    for name in tank_names:
        key = _tank_key(name)
        if len(key) >= 2:
            index.setdefault(key, name)
    return index


def _ocr_carousel(frame):
    """OCR the garage carousel strip. Returns (roi, tokens, underline_x)."""
    h, w = frame.shape[:2]
    # The carousel is at the bottom of the game image. Black letterbox bars
    # are harmless; enlarge the crop to make small tank labels easier to read.
    roi = frame[int(h * 0.68):int(h * 0.83), :]
    if roi.size == 0:
        return roi, [], None
    roi = cv2.resize(roi, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    data = pytesseract.image_to_data(roi, config="--psm 11", output_type=pytesseract.Output.DICT)
    tokens = []
    for i, raw in enumerate(data.get("text", [])):
        token = str(raw).strip()
        if not token:
            continue
        try:
            conf = float(data["conf"][i])
        except Exception:
            conf = 0.0
        if conf >= 15:
            tokens.append((token, int(data["left"][i]), int(data["top"][i]),
                           int(data["width"][i]), int(data["height"][i]), conf))
    # Detect the orange selected-card underline, so a neighbouring carousel
    # tank is not chosen instead of the one actually taken into battle.
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (5, 100, 100), (30, 255, 255))
    lower = orange[int(orange.shape[0] * 0.72):, :]
    contours, _ = cv2.findContours(lower, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    underline_x, best_line = None, 0
    for contour in contours:
        x, y, cw, ch = cv2.boundingRect(contour)
        if cw >= max(18, int(roi.shape[1] * 0.015)) and cw > ch * 2 and cw > best_line:
            best_line, underline_x = cw, x + cw / 2
    return roi, tokens, underline_x


def _token_phrases(tokens, max_words=4):
    """Join neighbouring OCR words on the same line; tank names often have spaces."""
    # Cluster words into text lines by vertical centre, then read left to right.
    lines = []
    for tok in sorted(tokens, key=lambda t: t[2] + t[4] / 2):
        cy = tok[2] + tok[4] / 2
        for line in lines:
            if abs(line[0] - cy) <= max(line[1], tok[4]) * 0.6:
                line[2].append(tok)
                break
        else:
            lines.append([cy, tok[4], [tok]])
    ordered = [tok for line in lines for tok in sorted(line[2], key=lambda t: t[1])]
    phrases = []
    for i in range(len(ordered)):
        group = [ordered[i]]
        phrases.append(list(group))
        for nxt in ordered[i + 1:i + max_words]:
            last = group[-1]
            same_line = abs(nxt[2] - last[2]) <= max(last[4], nxt[4]) * 0.6
            close = 0 <= nxt[1] - (last[1] + last[3]) <= max(last[4], nxt[4]) * 2.5
            if not (same_line and close):
                break
            group.append(nxt)
            phrases.append(list(group))
    return phrases


def match_tank_text(tokens, match_index, underline_x=None, roi_width=1, preferred=()):
    """Return (name, score) for the best tank name among OCR tokens, or (None, 0)."""
    import difflib
    keys = list(match_index)
    preferred = set(preferred)
    best = (None, 0.0)
    for phrase in _token_phrases(tokens):
        key = _tank_key(" ".join(t[0] for t in phrase))
        if len(key) < 3:
            continue
        if key in match_index:
            name, ratio = match_index[key], 1.0
        else:
            # Short names (T-34, IS-7) must match exactly; one misread
            # character would otherwise turn them into a different tank.
            if len(key) < 5:
                continue
            close = difflib.get_close_matches(key, keys, n=1, cutoff=0.78)
            if not close or len(close[0]) < 5:
                continue
            name = match_index[close[0]]
            ratio = difflib.SequenceMatcher(None, key, close[0]).ratio()
        conf = sum(t[5] for t in phrase) / len(phrase)
        # Longer exact names are less likely to be accidental OCR noise.
        score = ratio * 60 + min(conf, 95) * 0.4 + min(len(key), 12)
        if underline_x is not None:
            center = (phrase[0][1] + phrase[-1][1] + phrase[-1][3]) / 2
            score -= abs(center - underline_x) / max(1, roi_width) * 60
        if name in preferred:
            score += 5
        if score > best[1]:
            best = (name, score)
    return best


def recognize_tank_for_battle(video_path, battle_start, tank_names, preferred=(),
                              debug_dir=None, label="kamp", log=None):
    """Read the tank used in one battle by sampling several frames before it.

    Each probe is OCR'd and fuzzy-matched against the tank database. The probes
    then vote, so one misread frame or a neighbouring card cannot decide alone.
    Returns (name, total_score, votes) or (None, 0, {}).
    """
    if pytesseract is None or not _tesseract_setup():
        if log:
            log("OCR-motoren (Tesseract) ble ikke funnet; tanker legges i «Ukjent tank».")
        return None, 0.0, {}
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None, 0.0, {}
    match_index = _tank_match_index(tank_names)
    votes, debug = {}, []
    try:
        for offset in (4, 6, 8, 11, 14, 18, 22, 27):
            t = float(battle_start) - offset
            if t < 0:
                break
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            try:
                roi, tokens, underline_x = _ocr_carousel(frame)
            except Exception as e:
                if log:
                    log(f"OCR feilet ved {t:.1f}s: {e}")
                continue
            name, score = match_tank_text(tokens, match_index, underline_x,
                                          roi.shape[1] if roi.size else 1, preferred)
            debug.append((t, roi, " ".join(x[0] for x in tokens), name, score))
            if name and score >= 45:
                votes[name] = votes.get(name, 0.0) + score
                # Two agreeing probes is enough; stop early to keep weak PCs fast.
                if sum(1 for d in debug if d[3] == name and d[4] >= 45) >= 2:
                    break
    finally:
        cap.release()
    winner = max(votes.items(), key=lambda kv: kv[1]) if votes else (None, 0.0)
    if debug_dir is not None and winner[0] is None and debug:
        # Save what the OCR actually saw, so the screen region can be calibrated.
        try:
            Path(debug_dir).mkdir(parents=True, exist_ok=True)
            with (Path(debug_dir) / f"{label}_ocr.txt").open("w", encoding="utf-8") as f:
                for t, roi, text, name, score in debug:
                    f.write(f"{t:.1f}s  treff={name}  score={score:.0f}  tekst={text}\n")
            for t, roi, *_ in debug[:4]:
                if roi.size:
                    ok, buf = cv2.imencode(".jpg", roi)
                    if ok:
                        (Path(debug_dir) / f"{label}_{t:.0f}s.jpg").write_bytes(buf.tobytes())
        except Exception:
            pass
    return winner[0], winner[1], votes


REPLAY_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "wotblitz" / "DAVAProject" / "replays"


def recording_start_epoch(video_path, duration_s):
    """Wall-clock start of an OBS recording, as a Unix timestamp.

    OBS names files "YYYY-MM-DD HH-MM-SS" in local time by default. If the
    name has been changed, fall back to file modification time minus duration.
    """
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})[ _](\d{2})-(\d{2})-(\d{2})", Path(video_path).stem)
    if m:
        y, mo, d, h, mi, se = (int(x) for x in m.groups())
        return time.mktime((y, mo, d, h, mi, se, 0, 0, -1)), "filnavn"
    try:
        return os.path.getmtime(video_path) - float(duration_s or 0), "filtid"
    except OSError:
        return None, ""


REPLAY_ARCHIVE = Path(os.environ.get("APPDATA", str(Path.home()))) / "WoT Blitz AutoClip" / "replays"


def archive_replays(src=REPLAY_DIR, dst=REPLAY_ARCHIVE):
    """Copy Blitz replays we have not kept yet.

    Blitz appears to keep only the 10 newest replays, so a one-hour session
    would lose its first battles. Copying them as they appear keeps them all.
    Returns the number of newly copied files.
    """
    copied = 0
    try:
        files = list(Path(src).glob("*.wotbreplay"))
    except OSError:
        return 0
    if not files:
        return 0
    try:
        Path(dst).mkdir(parents=True, exist_ok=True)
    except OSError:
        return 0
    for f in files:
        target = Path(dst) / f.name
        try:
            if target.exists() and target.stat().st_size == f.stat().st_size:
                continue
            # A replay still being written is skipped until its size settles.
            size = f.stat().st_size
            time.sleep(0.2)
            if f.stat().st_size != size:
                continue
            shutil.copy2(f, target)
            copied += 1
        except OSError:
            continue
    return copied


def load_all_replays():
    """Replays from Blitz' folder plus our archive, de-duplicated by file name."""
    archive_replays()
    seen, out = set(), []
    for r in load_replays(REPLAY_DIR) + load_replays(REPLAY_ARCHIVE):
        if r["file"] not in seen:
            seen.add(r["file"])
            out.append(r)
    out.sort(key=lambda r: r["start"])
    return out


class _PlainUnpickler:
    """Read the tiny pickle wrapper in battle_results.dat without running code.

    The file is a protocol-2 pickle of (arenaUniqueId, protobuf bytes). A real
    pickle.load could import and run arbitrary objects, so refuse all globals.
    """
    @staticmethod
    def load(raw):
        import io, pickle

        class Safe(pickle.Unpickler):
            def find_class(self, module, name):
                raise pickle.UnpicklingError("globals not allowed")
        return Safe(io.BytesIO(raw), encoding="bytes").load()


def _pb_fields(buf):
    """Minimal protobuf reader: list of (field, wiretype, value)."""
    out, i, n = [], 0, len(buf)

    def varint(i):
        result = shift = 0
        while True:
            if i >= n:
                raise ValueError("truncated varint")
            c = buf[i]; i += 1
            result |= (c & 0x7F) << shift; shift += 7
            if c < 0x80:
                return result, i
    while i < n:
        key, i = varint(i)
        field, wt = key >> 3, key & 7
        if wt == 0:
            val, i = varint(i)
        elif wt == 1:
            val = buf[i:i + 8]; i += 8
        elif wt == 5:
            val = buf[i:i + 4]; i += 4
        elif wt == 2:
            ln, i = varint(i); val = buf[i:i + ln]; i += ln
        else:
            raise ValueError(f"wire type {wt}")
        out.append((field, wt, val))
    return out


def parse_battle_results(raw):
    """Pull out what we need from a Blitz battle_results.dat.

    Field numbers were worked out from Mats' own replays (game 11.22):
      top level 5  = how long the battle itself lasted, in seconds
      top level 3  = winning team, 8 = the recording player ("author")
      author 1     = hit points left (0/missing/negative = destroyed)
      author 102   = the player's team
    Returns a dict, or None if the file does not look as expected.
    """
    try:
        data = _PlainUnpickler.load(raw)
        pb = data[1] if isinstance(data, tuple) and len(data) >= 2 else data
        if isinstance(pb, str):
            pb = pb.encode("latin-1")
        top = _pb_fields(bytes(pb))
    except Exception:
        return None
    result = {}
    for field, wt, val in top:
        if field == 5 and wt == 0:
            result["arena_duration"] = float(val)
        elif field == 3 and wt == 0:
            result["winner_team"] = int(val)
        elif field == 8 and wt == 2:
            try:
                author = _pb_fields(val)
            except Exception:
                continue
            hp = 0
            for af, awt, av in author:
                if af == 1 and awt == 0:
                    hp = av - (1 << 64) if av >= (1 << 63) else av
                elif af == 102 and awt == 0:
                    result["team"] = int(av)
            result["hp_left"] = int(hp)
    return result if "arena_duration" in result or "hp_left" in result else None


def battle_completeness(replay):
    """Was the player still in the battle when it ended?

    Returns (True/False/None, reason). None means we cannot tell, and the
    caller keeps the battle rather than throwing away a good clip.
    """
    res = replay.get("results") if replay else None
    if not res:
        return None, "replayen mangler kampresultat"
    if res.get("hp_left", 0) > 0:
        return True, "overlevde til slutten"
    arena = res.get("arena_duration")
    watched = replay.get("duration") or 0
    if arena and watched:
        # The replay also covers the countdown, so someone who stays to the
        # end has watched clearly MORE than the battle lasted. Measured on
        # Mats' replays: full battles +15..+24 s, half battles -1..-111 s.
        # (Build 47 used "watched + 10 >= arena", which let a battle he left
        # 17 s before the end, at -1 s, through as "full".)
        if watched >= arena + 8:
            return True, f"ødelagt, men ble til slutten (replay {watched:.0f}s, kamp {arena:.0f}s)"
        return False, f"ødelagt og forlot kampen etter {watched:.0f}s av {arena:.0f}s"
    return None, "ødelagt, men kamplengden er ukjent"


def load_replays(replay_dir=REPLAY_DIR):
    """Read meta.json from every Blitz .wotbreplay (a zip archive)."""
    import zipfile
    replays = []
    try:
        files = list(Path(replay_dir).glob("*.wotbreplay"))
    except OSError:
        return replays
    for path in files:
        try:
            with zipfile.ZipFile(path) as z:
                meta = json.loads(z.read("meta.json").decode("utf-8", "replace"))
                try:
                    results = parse_battle_results(z.read("battle_results.dat"))
                except KeyError:
                    results = None
            replays.append({
                "results": results,
                "start": float(meta["battleStartTime"]),
                "duration": float(meta.get("battleDuration") or 0),
                "vehicle": str(meta.get("playerVehicleName") or ""),
                "map": str(meta.get("mapName") or ""),
                "file": path.name,
            })
        except Exception:
            continue
    replays.sort(key=lambda r: r["start"])
    return replays


# Blitz replays store an internal vehicle id, not the name shown in game.
# Most ids contain the real name ("It17_Semovente_mod_56"), but some tanks
# reuse the id of the tank they were built from. The "Oth.._..._Set" tanks
# are a clear case: fuzzy matching turned AC Ocelote into "Pz VIIF" and
# AC Rebelde into "Pz VIIIK". Known ids go here, keyed by the id without its
# nation/number prefix being optional (both forms are checked).
VEHICLE_ALIASES = {
    "Oth63_Pz_VllF_Set": "AC Ocelote",
    "Oth64_Pz_VlllK_Set": "AC Rebelde",
}
TANK_ALIAS_PATH = Path(os.environ.get("APPDATA", str(Path.home()))) / "WoT Blitz AutoClip" / "tank_aliases.json"


def _user_vehicle_aliases():
    """Extra id -> name pairs the user can add without a new build.

    File: %APPDATA%\\WoT Blitz AutoClip\\tank_aliases.json, e.g.
    {"Oth63_Pz_VllF_Set": "AC Ocelote"}
    """
    try:
        with TANK_ALIAS_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): str(v) for k, v in data.items() if str(v).strip()}
    except Exception:
        return {}


def lookup_vehicle_name(internal):
    """Name from vehicle_names.json or the alias files, or None.

    Tries the exact id, then the id ignoring case. No looser matching: a new
    "_BP" variant shares its nation+number prefix with the original tank, so
    a prefix match would give it the wrong name.
    """
    aliases = dict(VEHICLE_ALIASES)
    aliases.update(_user_vehicle_aliases())
    if internal in aliases:
        return aliases[internal]
    if internal in VEHICLE_NAMES:
        return VEHICLE_NAMES[internal]["name"]
    folded = internal.casefold()
    for table in (aliases, {k: v["name"] for k, v in VEHICLE_NAMES.items()}):
        for k, v in table.items():
            if k.casefold() == folded:
                return v
    return None


def vehicle_name_is_certain(internal):
    """True when the name comes from the id table, not a guess from the id."""
    return lookup_vehicle_name(internal) is not None


def vehicle_display_name(internal, tank_names):
    """Map an internal id such as "Oth62_Pz_VlD_Set" to the in-game name.

    The id table (vehicle_names.json + aliases) is the only reliable source:
    many ids name a different tank than the one shown in game ("Object252" is
    the IS-6, "PzVI" the Tiger I). For an id the table does not know (a tank
    newer than the build), accept only an exact match of the cleaned id with a
    tank name; fuzzy matching gave a wrong but plausible name for ~70 tanks,
    which is worse than showing the id. Ids of the "Oth"/"_Set" kind are
    returned unchanged since their cleaned form names another tank.
    """
    name = lookup_vehicle_name(internal)
    if name:
        return name
    if internal.startswith("Oth") or re.search(r"_Set$", internal):
        return internal
    cleaned = re.sub(r"^[A-Za-z]{1,4}\d{1,3}_", "", internal).replace("_", " ").strip() or internal
    index = _tank_match_index(tank_names)
    return index.get(_tank_key(cleaned), cleaned)


def match_replay(replays, battle_abs_start, battle_abs_end, used=()):
    """Return the replay whose battle start falls inside this clip, or None."""
    best, best_gap = None, None
    for r in replays:
        if r["file"] in used:
            continue
        # battleStartTime can be logged a little before the countdown (loading)
        # or shortly after it; allow a generous window around the clip start.
        if not (battle_abs_start - 120 <= r["start"] <= battle_abs_end):
            continue
        gap = abs(r["start"] - battle_abs_start)
        if best is None or gap < best_gap:
            best, best_gap = r, gap
    return best


SOFTWARE_ENCODER = ["-c:v", "libx264", "-preset", "superfast", "-crf", "18"]
HARDWARE_ENCODERS = [
    ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "20", "-b:v", "0"]),
    ("h264_qsv", ["-c:v", "h264_qsv", "-global_quality", "21"]),
    ("h264_amf", ["-c:v", "h264_amf", "-quality", "quality", "-qp_i", "20", "-qp_p", "22"]),
]


def encode_args(ff, video, start, length, encoder, target):
    """The exact FFmpeg command used both for the real cut and the encoder test."""
    return [ff, "-hide_banner", "-y", "-ss", f"{start:.3f}", "-i", str(video), "-t", f"{length:.3f}",
            "-map", "0:v:0", "-map", "0:a?"] + encoder + [
            "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", str(target)]


def ffmpeg_error_summary(stderr, limit=3):
    """The lines of FFmpeg's stderr that say what went wrong."""
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    keys = ("error", "failed", "cannot", "not supported", "no capable", "driver",
            "nvenc", "invalid", "unable", "no device", "required")
    # Lines from the encoder itself ("[h264_nvenc @ ...] Cannot load nvcuda.dll")
    # carry the real reason; the generic "Error while opening encoder" does not.
    own = [ln for ln in lines if re.match(r"\[h264_(nvenc|qsv|amf) @", ln)]
    hits = [ln for ln in lines if any(k in ln.lower() for k in keys) and ln not in own]
    picked = (own[-limit:] + hits)[:limit] if own else (hits or lines)[-limit:]
    return " | ".join(picked)[:600] or "ingen feilmelding fra FFmpeg"


def choose_video_encoder(ff, video, start=0.0, log=None, temp_dir=None):
    """Pick the fastest encoder that actually works on this PC.

    "ffmpeg -encoders" only lists what the FFmpeg build was compiled with,
    not what the graphics card and driver can do. So each hardware encoder
    gets a one-second test encode of the real video with the real settings,
    and the first one that succeeds is used for every battle. The reason a
    hardware encoder failed is written to the log.
    """
    def say(text):
        if log:
            log(text)
    try:
        listed = subprocess.run([ff, "-hide_banner", "-encoders"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=20, **_hidden_subprocess_options()).stdout or ""
    except Exception:
        listed = ""
    test_dir = Path(temp_dir or tempfile.gettempdir())
    for name, args in HARDWARE_ENCODERS:
        if name not in listed:
            continue
        target = test_dir / f"encoder_test_{name}.mp4"
        try:
            r = subprocess.run(encode_args(ff, video, start, 1.0, args, target),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               timeout=60, **_hidden_subprocess_options())
            ok = r.returncode == 0 and target.exists() and target.stat().st_size > 0
            reason = "" if ok else f"kode {r.returncode}: {ffmpeg_error_summary(r.stderr)}"
        except subprocess.TimeoutExpired:
            ok, reason = False, "testen brukte over 60 s"
        except Exception as e:
            ok, reason = False, str(e)
        finally:
            try:
                target.unlink()
            except OSError:
                pass
        if ok:
            say(f"Maskinvarekoder {name} virker på denne PC-en.")
            return args
        say(f"Maskinvarekoder {name} virker ikke her ({reason}).")
    say("Bruker programvarekoding (libx264). Det er tregere og bruker mer prosessor.")
    return list(SOFTWARE_ENCODER)


def _green_mask(frame):
    if frame is None or frame.size == 0:
        return np.zeros((0, 0), dtype=np.uint8)
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (35,70,70), (95,255,255))


def _orange_mask(frame):
    if frame is None or frame.size == 0:
        return np.zeros((0, 0), dtype=np.uint8)
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (5,100,100), (30,255,255))


def _anchor_match(frame, name, source_width, source_height, x_range, y_range):
    """Match a UI reference at normalized screen positions and several scales.

    The search is still independent of monitor resolution: the frame is
    normalized first, and the expected UI position is expressed as a
    percentage of the screen rather than fixed pixels.
    """
    if frame is None or frame.size == 0:
        return 0.0, None

    small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
    x0 = int(960 * x_range[0]); x1 = int(960 * x_range[1])
    y0 = int(540 * y_range[0]); y1 = int(540 * y_range[1])
    roi = small[y0:y1, x0:x1]
    if roi.size == 0:
        return 0.0, None

    ref = _ref_image(name)
    if ref is None or ref.size == 0:
        return 0.0, None
    ref_gray = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY)
    best = 0.0
    best_center = None

    base_x = 960.0 / float(source_width)
    base_y = 540.0 / float(source_height)
    base = (base_x + base_y) * 0.5

    for relative_scale in (0.70, 0.85, 1.00, 1.15, 1.30):
        tw = max(10, int(ref.shape[1] * base * relative_scale))
        th = max(8, int(ref.shape[0] * base * relative_scale))
        if tw >= roi.shape[1] or th >= roi.shape[0]:
            continue

        templ = cv2.resize(ref_gray, (tw, th), interpolation=cv2.INTER_AREA)
        score_map = cv2.matchTemplate(
            cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY),
            templ,
            cv2.TM_CCOEFF_NORMED,
        )
        _, score, _, loc = cv2.minMaxLoc(score_map)

        if score > best:
            best = float(score)
            cx = (x0 + loc[0] + tw / 2) / 960.0
            cy = (y0 + loc[1] + th / 2) / 540.0
            best_center = (cx, cy)

    return best, best_center


COUNTDOWN_COARSE_THRESHOLD = 0.50
COUNTDOWN_REFINE_THRESHOLD = 0.50


def _countdown_score(frame, small=None):
    """Detect the fixed green "Battle starts in" text, independent of the number."""
    if frame is None or frame.size == 0:
        return 0.0

    if small is None:
        small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)

    # HSV conversion is pixel-independent, so process only the same fixed
    # countdown ROI instead of converting the entire resized screen.
    x0, x1 = int(960 * 0.35), int(960 * 0.65)
    y0, y1 = int(540 * 0.38), int(540 * 0.49)
    bgr_roi = small[y0:y1, x0:x1]
    if bgr_roi.size == 0:
        return 0.0
    hsv = cv2.cvtColor(bgr_roi, cv2.COLOR_BGR2HSV)
    roi = cv2.inRange(hsv, (40, 110, 145), (90, 255, 255))

    best = 0.0
    for templ in _countdown_templates():
        if templ.shape[1] >= roi.shape[1] or templ.shape[0] >= roi.shape[0]:
            continue
        score_map = cv2.matchTemplate(roi, templ, cv2.TM_CCOEFF_NORMED)
        _, score, _, _ = cv2.minMaxLoc(score_map)
        best = max(best, float(score))
    return best


def _battle_hud_score(frame, small=None):
    """Estimate whether the in-battle team HUD is still visible.

    The orange BATTLE button can occasionally be matched by unrelated orange
    UI during gameplay. The top-left and top-right team panels are a stronger
    signal: during a live battle they contain dense, changing HUD/text
    graphics, while the garage/lobby has much less structure in these areas.

    This is deliberately a soft guard rather than a hard battle detector,
    because players can choose to hide parts of the team roster.
    """
    if frame is None or frame.size == 0:
        return 0.0

    if small is None:
        small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)

    # Grayscale conversion is pixel-independent; convert only the two HUD
    # panels used by the score rather than the entire resized frame.
    rois = (
        small[0:int(540 * 0.18), 0:int(960 * 0.18)],
        small[0:int(540 * 0.18), int(960 * 0.82):960],
    )

    scores = []
    for roi_bgr in rois:
        if roi_bgr.size == 0:
            continue
        roi = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(roi, 100, 200)
        scores.append(float(np.count_nonzero(edges)) / max(1, edges.size))

    return float(np.mean(scores)) if scores else 0.0


def _lobby_score(frame, small=None):
    if frame is None or frame.size == 0:
        return 0.0

    # The BATTLE button can only be accepted in the upper-center region.
    # Include generous margins so components that pass the existing
    # center/size tests remain inside the crop at common resolutions.
    fh, fw = frame.shape[:2]
    crop_x0 = int(fw * 0.05)
    crop_x1 = int(fw * 0.95)
    crop_y0 = 0
    crop_y1 = min(fh, int(fh * 0.40))
    orange = _orange_mask(frame[crop_y0:crop_y1, crop_x0:crop_x1])
    n, labels, stats, _ = cv2.connectedComponentsWithStats(orange)
    # Do not make lobby detection depend on decoding the bundled BATTLE image.
    # Some PyInstaller builds have shown that embedded PNG occasionally fails
    # to decode even though the same image is valid in the source tree.
    # The button itself has a very distinctive orange, wide/short shape, so
    # use resolution-independent geometry as the primary/fallback detector.
    # Do not accept an orange BATTLE-shaped component while the live
    # battle HUD is clearly still visible. This is the important protection
    # against Build 24's remaining failure mode: a gameplay UI element can
    # briefly look like the orange lobby button and falsely end the battle.
    if _battle_hud_score(frame, small=small) >= 0.035:
        return 0.0

    best = 0.0

    for x, y, w, h, area in stats[1:]:
        if area < 80:
            continue
        # Translate cropped component coordinates back to full-frame space.
        full_x = x + crop_x0
        full_y = y + crop_y0
        cx = (full_x + w / 2) / fw
        cy = (full_y + h / 2) / fh
        if not (0.20 <= cx <= 0.80 and 0.02 <= cy <= 0.25):
            continue
        ratio = w / max(1, h)
        if not (2.5 <= ratio <= 6.5):
            continue
        if not (25 <= w <= 360 and 6 <= h <= 100):
            continue

        # BATTLE button reference geometry in the normalized 1280x720 layout:
        # roughly 111x25 px. Score candidates by aspect ratio, relative size,
        # and how much of the component is orange. This avoids a fragile
        # dependency on a binary-embedded reference image.
        ratio_score = max(0.0, 1.0 - abs(ratio - 4.44) / 3.0)
        rel_w = w / max(1, fw)
        rel_h = h / max(1, fh)
        size_score = max(
            0.0,
            1.0
            - 0.5 * abs(rel_w - (111 / 1280)) / (111 / 1280)
            - 0.5 * abs(rel_h - (25 / 720)) / (25 / 720),
        )
        component = orange[y:y+h, x:x+w]
        orange_fill = float(np.count_nonzero(component)) / max(1, w * h)
        fill_score = max(0.0, min(1.0, orange_fill / 0.884))

        score = 0.45 * ratio_score + 0.30 * size_score + 0.25 * fill_score
        best = max(best, score)
    return best


def _refine_candidates(path, countdown_candidates, lobby_candidates, fps, frame_count):
    """Refine all candidates in one pass, reading overlapping frame windows once."""
    windows = []
    for candidate in countdown_candidates:
        first = max(0, int((candidate - 1.2) * fps))
        last = min(frame_count - 1, int((candidate + 1.0) * fps))
        windows.append({"kind": "start", "candidate": candidate, "first": first, "last": last, "found": None})
    for candidate in lobby_candidates:
        first = max(0, int((candidate - 3.0) * fps))
        # Keep scanning after the first possible match so the lobby signal can
        # be confirmed as persistent instead of accepting one matching frame.
        last = min(frame_count - 1, int((candidate + 2.0) * fps))
        windows.append({"kind": "lobby", "candidate": candidate, "first": first, "last": last,
                        "found": None, "streak_start": None, "streak_count": 0})

    windows.sort(key=lambda w: (w["first"], w["last"]))
    if not windows:
        return [], []

    # Merge overlapping/touching windows so each frame in the union is decoded once.
    ranges = []
    for window in windows:
        if not ranges or window["first"] > ranges[-1][1] + 1:
            ranges.append([window["first"], window["last"]])
        else:
            ranges[-1][1] = max(ranges[-1][1], window["last"])

    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("Kunne ikke åpne videoen for finjustering.")

    for range_first, range_last in ranges:
        cap.set(cv2.CAP_PROP_POS_FRAMES, range_first)
        for idx in range(range_first, range_last + 1):
            ok, frame = cap.read()
            if not ok:
                break
            if frame is None or frame.size == 0:
                continue

            start_score = None
            lobby_score = None
            for window in windows:
                if window["found"] is not None or not (window["first"] <= idx <= window["last"]):
                    continue
                if window["kind"] == "start":
                    if start_score is None:
                        small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
                        start_score = _countdown_score(frame, small=small)
                    if start_score >= COUNTDOWN_REFINE_THRESHOLD:
                        window["found"] = idx / fps
                else:
                    if lobby_score is None:
                        small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
                        lobby_score = _lobby_score(frame, small=small)

                    # A real lobby button remains visible. Brief orange shapes
                    # during gameplay must not end a clip, even if one frame
                    # happens to exceed the visual-match threshold.
                    if lobby_score >= 0.72:
                        if window["streak_start"] is None:
                            window["streak_start"] = idx
                            window["streak_count"] = 1
                        else:
                            window["streak_count"] += 1
                        required_frames = max(8, int(round(0.8 * fps)))
                        if window["streak_count"] >= required_frames:
                            window["found"] = window["streak_start"] / fps
                    else:
                        window["streak_start"] = None
                        window["streak_count"] = 0

    cap.release()
    starts = [w["found"] for w in windows if w["kind"] == "start" and w["found"] is not None]
    lobbies = [w["found"] for w in windows if w["kind"] == "lobby" and w["found"] is not None]
    return starts, lobbies


def detect_battles(path, progress, log=None, windows=None):
    """Detect complete battles using two strict visual anchors.

    Start: the first visible "Battle starts in" countdown.
    End: the orange BATTLE button returning in the lobby.

    The detector deliberately rejects isolated matches. A countdown must be
    seen repeatedly in a short time window before it becomes a battle start.
    This prevents green HUD elements inside a battle from creating new clips.

    windows: optional list of (from_s, to_s). When given, only those parts
    of the video are scanned (replay-guided mode); otherwise all of it.
    """
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("Kunne ikke åpne videoen.")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = n / fps if n else 0

    # Build 34: sample every 0.4 s. Build 33's 0.8 s interval was too sparse:
    # a single weak/missed sample could prevent a real countdown from being
    # confirmed. Candidates are still verified frame-by-frame below.
    step = max(1, round(fps * 0.40))
    countdown_candidates = []
    lobby_candidates = []

    recent_cd = []
    recent_lobby = []
    last_lobby = -999

    if windows:
        frame_ranges = []
        for a, b in sorted(windows):
            f0, f1 = max(0, int(a * fps)), min(n, int(b * fps) + 1)
            if f1 <= f0:
                continue
            if frame_ranges and f0 <= frame_ranges[-1][1]:
                frame_ranges[-1][1] = max(frame_ranges[-1][1], f1)
            else:
                frame_ranges.append([f0, f1])
    else:
        frame_ranges = [[0, n]]
    to_scan = max(1, sum(f1 - f0 for f0, f1 in frame_ranges))
    scanned = 0

    scan_started = time.perf_counter()
    for range_first, range_last in frame_ranges:
      if range_first > 0:
          cap.set(cv2.CAP_PROP_POS_FRAMES, range_first)
      recent_cd = []
      recent_lobby = []
      i = range_first
      while i < range_last:
          # Advance each frame, but only retrieve full pixel arrays for samples.
          # This avoids building a BGR image for every skipped frame.
          ok = cap.grab()
          if not ok:
              break

          if i % step == 0:
              ok, frame = cap.retrieve()
              if not ok or frame is None or frame.size == 0:
                  i += 1
                  continue

              t = i / fps
              # Resize each sampled frame once and reuse it for the two detectors
              # that use the normalized 960x540 image. Keep lobby orange-mask
              # processing on the original frame to preserve component geometry.
              small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
              cd = _countdown_score(frame, small=small)
              lb = _lobby_score(frame, small=small)

              recent_cd.append((t, cd))
              recent_cd = [(tt, ss) for tt, ss in recent_cd if t - tt <= 2.0]

              # Use a more forgiving coarse threshold, then validate the actual
              # countdown at frame-level in _refine_start. The state machine
              # below still requires a confirmed lobby before accepting a new
              # battle, limiting false positives during gameplay.
              # Build 46: real countdowns on bright maps score only ~0.53-0.55
              # (measured on a 1080p OBS recording with a 21:9 letterboxed
              # game), while in-battle noise peaked at 0.45 as a single sample.
              # Accept a lower score, but only when it persists for 3 samples.
              strong = [tt for tt, ss in recent_cd if ss >= COUNTDOWN_COARSE_THRESHOLD]
              if len(strong) >= 3:
                  candidate = strong[0]
                  if not countdown_candidates or candidate - countdown_candidates[-1] > 8:
                      countdown_candidates.append(candidate)
                  recent_cd = [(t, cd)]

              # Require two strong lobby observations close together.
              # A single orange UI element can appear briefly during normal
              # gameplay and look like the BATTLE button. The real lobby button
              # remains visible for several frames/seconds, so persistence is a
              # much safer signal than one isolated geometry match.
              recent_lobby.append((t, lb))
              recent_lobby = [(tt, ss) for tt, ss in recent_lobby if t - tt <= 2.0]
              # Lobby candidates are also verified at frame-level in
              # _refine_lobby, which retains its stricter 0.72 threshold.
              strong_lobbies = [tt for tt, ss in recent_lobby if ss >= 0.62]
              if len(strong_lobbies) >= 2 and t - last_lobby > 5:
                  lobby_candidates.append(strong_lobbies[0])
                  last_lobby = t
                  recent_lobby = [(t, lb)]

              progress(min(70, 70 * (scanned + i - range_first) / to_scan))

          i += 1
      scanned += range_last - range_first

    cap.release()
    scan_elapsed = time.perf_counter() - scan_started

    if log:
        log(f"Grovanalyse ferdig på {scan_elapsed/60:.1f} min.")
        log(f"Grovanalyse: {len(countdown_candidates)} mulige kampstarter og {len(lobby_candidates)} mulige lobby-overganger.")

    refinement_started = time.perf_counter()
    refined_starts, refined_lobbies = _refine_candidates(path, countdown_candidates, lobby_candidates, fps, n)

    starts = []
    for exact in refined_starts:
        if not starts or exact - starts[-1] > 8:
            starts.append(exact)

    if log:
        log("Startkandidater: " + (", ".join(f"{x:.1f}s" for x in countdown_candidates) or "ingen"))

    lobby_points = []
    for exact in refined_lobbies:
        if not lobby_points or exact - lobby_points[-1] > 5:
            lobby_points.append(exact)

    if log:
        log(f"Finjustering ferdig på {(time.perf_counter()-refinement_started)/60:.1f} min.")

    if log:
        log("Bekreftede kampstarter: " + (", ".join(f"{x:.1f}s" for x in starts) or "ingen"))
        log("Bekreftede lobby-overganger: " + (", ".join(f"{x:.1f}s" for x in lobby_points) or "ingen"))

    if not starts:
        return []

    # Use a strict state machine after the first detected battle.
    #
    # A false "Battle starts in" match can occasionally happen during normal
    # gameplay because the HUD contains green elements. Previously such a
    # false start was accepted as a new battle, and the real battle was then
    # cut at that false start. From Build 23 onward, a later battle start is
    # only accepted AFTER a confirmed lobby has been seen following the
    # previous battle.
    #
    # This gives us the intended sequence:
    #   battle start -> whole battle/results -> lobby -> next battle start
    #
    # If no lobby is found after a started battle, never cut that battle in
    # the middle: keep it to the end of the recording instead.
    kept = []

    first_start = starts[0]
    current_start = first_start

    # Ignore any other countdown candidates until the first confirmed lobby.
    remaining_starts = starts[1:]

    while True:
        after_lobby = [lp for lp in lobby_points if current_start + 20 < lp]
        if not after_lobby:
            # No confirmed lobby means we have no safe end anchor. Keeping to
            # the end is safer than losing the last part of an actual battle.
            if dur - current_start >= 20:
                kept.append((current_start, dur))
            break

        lobby = after_lobby[0]
        kept.append((current_start, lobby))

        # The next battle must start after this lobby. This prevents a false
        # countdown detected during the previous battle from ending it.
        next_candidates = [s for s in remaining_starts if s > lobby + 0.5]
        if not next_candidates:
            break

        current_start = next_candidates[0]
        remaining_starts = [s for s in next_candidates[1:]]

    return kept


# Replay-guided analysis. Measured on Mats' recordings (2026-12-01):
# the countdown is found 6-13 s after the replay's battleStartTime, and the
# lobby 6-24 s after the replay ends. The windows leave room on both sides.
GUIDE_START_BEFORE, GUIDE_START_AFTER = 10.0, 35.0
GUIDE_END_BEFORE, GUIDE_END_AFTER = 15.0, 75.0
# A gap this long between replays may hide a battle without a replay.
GUIDE_MAX_GAP = 240.0


def plan_guided_scan(replays, rec_start, duration, skip_half, log=None):
    """Decide which parts of the video to scan, from the Blitz replays.

    Returns (windows, expected) or (None, reason). expected is a list of
    (start_window, end_window) per battle that must be confirmed afterwards.
    Half battles are left out entirely when skip_half is set (they would be
    thrown away anyway). Returns None when a battle could be missing its
    replay, so the caller falls back to scanning the whole video.
    """
    if not replays or not rec_start or not duration:
        return None, "mangler replays eller opptakstid"
    inside = []
    for r in replays:
        rs = r["start"] - rec_start
        re_ = rs + (r.get("duration") or 0)
        if re_ > 0 and rs < duration:
            inside.append((rs, re_, r))
    if not inside:
        return None, "ingen replay passer med opptaket"
    if not skip_half:
        # With every battle kept, a battle without a replay would be lost.
        edges = [0.0] + [x for rs, re_, _ in inside for x in (rs, re_)] + [duration]
        for k in range(0, len(edges), 2):
            if edges[k + 1] - edges[k] > GUIDE_MAX_GAP:
                return None, (f"{edges[k + 1] - edges[k]:.0f} s uten replay rundt {edges[k]:.0f}s; "
                              "kan være en kamp uten replay")
    windows, expected = [], []
    for rs, re_, r in inside:
        full, _why = battle_completeness(r)
        if skip_half and full is not True:
            continue
        sw = (max(0.0, rs - GUIDE_START_BEFORE), min(duration, rs + GUIDE_START_AFTER))
        ew = (max(0.0, re_ - GUIDE_END_BEFORE), min(duration, re_ + GUIDE_END_AFTER))
        windows += [sw, ew]
        expected.append((sw, ew))
    if not expected:
        return None, "ingen hele kamper å lete etter"
    return windows, expected


def guided_result_ok(segs, expected):
    """Every expected battle must have its start and lobby inside its windows."""
    for (s0, s1), (e0, e1) in expected:
        if not any(s0 <= a <= s1 and e0 <= b <= e1 for a, b in segs):
            return False, f"fant ikke kampen som skulle starte rundt {s0 + GUIDE_START_BEFORE:.0f}s"
    return True, ""



# ---------------------------------------------------------------------------
# Merging finished tank videos across runs (Build 52)
# ---------------------------------------------------------------------------
USED_DIR_NAME = "Brukt"
_SKIP_DIRS = {USED_DIR_NAME.casefold(), "_tankgjenkjenning"}
_CLIP_RE = re.compile(r"^(?P<tank>.+?)_(?P<stem>\d{4}-\d{2}-\d{2}.*)_klipp$")


def parse_tank_clip(path, root):
    """(tank name, recording stem) for a video this program saved, else None.

    Saved names are "<tank>_<OBS file name or date>_klipp.mp4". OBS names
    start with a date, which marks where the tank name ends. With
    "undermapper" the folder name is the tank, which covers other names too.
    """
    path, root = Path(path), Path(root)
    stem = path.stem
    if not stem.endswith("_klipp"):
        return None
    m = _CLIP_RE.match(stem)
    if m:
        return m.group("tank"), m.group("stem")
    folder = path.parent.name
    if path.parent != root and stem.startswith(folder + "_"):
        return folder, stem[len(folder) + 1:-len("_klipp")]
    return None


def find_tank_clips(root):
    """Finished tank videos under root, grouped per tank, oldest first.

    Returns (groups, skipped): groups maps tank name to a list of paths,
    skipped lists files whose tank could not be read from the name.
    """
    root = Path(root)
    groups, skipped = {}, []
    for path in sorted(root.rglob("*.mp4")):
        rel_dirs = [d.casefold() for d in path.relative_to(root).parts[:-1]]
        if any(d in _SKIP_DIRS for d in rel_dirs):
            continue
        parsed = parse_tank_clip(path, root)
        if not parsed:
            if path.stem.endswith("_klipp"):
                skipped.append(path)
            continue
        tank, rec = parsed
        # Clips saved before a tank's id was in the name table carry the raw
        # replay id ("Oth62_Pz_VlD_Set"); group them under the real name.
        tank = lookup_vehicle_name(tank) or tank
        groups.setdefault(tank, []).append((rec, path.stat().st_mtime, path))
    ordered = {tank: [p for _rec, _mt, p in sorted(items)] for tank, items in groups.items()}
    return ordered, skipped


def merged_clip_name(tank, clips):
    """File name for one tank's merged video, with the date range it covers.

    It has no "_klipp" ending, so a merged video is never picked up as a
    source the next time.
    """
    dates = []
    for c in clips:
        m = re.search(r"\d{4}-\d{2}-\d{2}", Path(c).stem)
        if m:
            dates.append(m.group(0))
    span = (dates[0] if dates[0] == dates[-1] else f"{dates[0]}_til_{dates[-1]}") if dates else f"{len(clips)}_klipp"
    return f"{safe_tank_folder(tank)}_{span}.mp4"


def safe_tank_folder(tank):
    return re.sub(r'[<>:"/\\|?*]+', "_", tank).strip(" .") or UNKNOWN_TANK


def free_path(path):
    """path, or path with _2, _3 … added if a file of that name exists."""
    path = Path(path)
    n = 2
    candidate = path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}_{n}{path.suffix}")
        n += 1
    return candidate


def clip_duration(ff, video):
    """Length in seconds from FFmpeg's file header, or None."""
    try:
        r = subprocess.run([ff, "-hide_banner", "-i", str(video)], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, timeout=30, **_hidden_subprocess_options())
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr or "")
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None
    except Exception:
        return None


def stream_signature(ff, video):
    """What must match for FFmpeg to join files without re-encoding.

    Codec, profile, pixel format, size and frame rate for video; codec,
    sample rate and channels for audio. Bitrates and stream ids are ignored.
    """
    try:
        r = subprocess.run([ff, "-hide_banner", "-i", str(video)], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, timeout=30, **_hidden_subprocess_options())
        info = r.stderr or ""
    except Exception:
        return None
    sig = []
    for line in info.splitlines():
        m = re.search(r"Stream #\d+:\d+.*?: (Video|Audio): (.*)", line)
        if not m:
            continue
        kind, rest = m.groups()
        parts = [x.strip() for x in re.split(r",(?![^(]*\))", rest)]
        if kind == "Video":
            keep = [parts[0]] + [x for x in parts[1:] if re.match(r"(yuv|nv|rgb|bgr)\w*|\d+x\d+|[\d.]+ fps", x)]
            keep = [re.sub(r"\s*\[SAR.*?\]", "", x) for x in keep]
        else:
            keep = [x for x in parts if not x.endswith("kb/s") and "(default)" not in x]
        sig.append(kind + ": " + ", ".join(keep))
    return tuple(sig) or None


def concat_clips(ff, clips, dst, temp_dir, video_encoder=None, log=None):
    """Join clips into dst. Stream copy when the files match, else re-encode.

    Returns "copy" or "encode". Stream copy takes seconds and costs no
    quality; re-encoding is only needed when the clips came from runs that
    used different encoders or recording settings.
    """
    def say(text):
        if log:
            log(text)
    temp_dir = Path(temp_dir)
    concat_list = temp_dir / f"merge_{abs(hash(str(dst)))}.txt"
    with concat_list.open("w", encoding="utf-8") as f:
        for c in clips:
            # Absolute paths: FFmpeg reads relative ones from the list's folder.
            f.write("file '" + str(Path(c).resolve()).replace("'", "'\\''") + "'\n")
    tmp_dst = Path(dst).with_suffix(".tmp.mp4")
    sigs = {stream_signature(ff, c) for c in clips}
    can_copy = len(sigs) == 1 and None not in sigs
    if can_copy:
        cmd = [ff, "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
               "-map", "0", "-c", "copy", "-movflags", "+faststart", str(tmp_dst)]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **_hidden_subprocess_options())
        if r.returncode == 0:
            os.replace(tmp_dst, dst)
            return "copy"
        say("Rask sammenslåing feilet (" + ffmpeg_error_summary(r.stderr) + "); koder på nytt.")
    else:
        say("Videoene har ulike innstillinger (f.eks. ulik videokoder), så de må kodes på nytt.")
    encoder = video_encoder or list(SOFTWARE_ENCODER)
    cmd = ([ff, "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-map", "0:v:0", "-map", "0:a?"] + encoder +
           ["-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", str(tmp_dst)])
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **_hidden_subprocess_options())
    if r.returncode and encoder != SOFTWARE_ENCODER:
        say("Maskinvarekoding feilet (" + ffmpeg_error_summary(r.stderr) + "); bruker programvarekoding.")
        i = cmd.index(encoder[0])
        cmd[i:i + len(encoder)] = SOFTWARE_ENCODER
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **_hidden_subprocess_options())
    if r.returncode:
        try:
            tmp_dst.unlink()
        except OSError:
            pass
        raise RuntimeError("FFmpeg kunne ikke slå sammen videoene:\n" + r.stderr[-1600:])
    os.replace(tmp_dst, dst)
    return "encode"


class App:
    def __init__(self,root):
        self.root=root; root.title(APP); root.geometry("760x700"); root.minsize(700,640)
        self.video=None; self.videos=[]; self.user_dir=False; self.running=False
        p=ttk.Frame(root,padding=14); p.pack(fill="both",expand=True)
        ttk.Label(p,text=APP,font=("Segoe UI",16,"bold")).pack(anchor="w",pady=(0,10))
        self.drop=tk.Label(p,text="DRA VIDEO HIT (én eller flere økter)\n\neller bruk «Velg video…»",relief="groove",bd=2,height=5,font=("Segoe UI",11))
        self.drop.pack(fill="x",pady=(0,8)); self.drop.drop_target_register(DND_FILES); self.drop.dnd_bind("<<Drop>>",self.drop_video)
        row=ttk.Frame(p); row.pack(fill="x")
        self.path=tk.StringVar(); ttk.Entry(row,textvariable=self.path,state="readonly").pack(side="left",fill="x",expand=True)
        ttk.Button(row,text="Velg video…",command=self.choose_video).pack(side="left",padx=(8,0))
        ttk.Label(p,text="Tankgjenkjenning:").pack(anchor="w",pady=(10,2))
        self.mode=tk.StringVar(value=AUTO_MODE)
        self.mode_box=ttk.Combobox(p,textvariable=self.mode,values=[AUTO_MODE,MANUAL_MODE],state="readonly")
        self.mode_box.pack(fill="x")
        self.mode_box.bind("<<ComboboxSelected>>",lambda _=None:(self._update_name_field(),self.tank_changed()))
        ttk.Label(p,text="Tanktype:").pack(anchor="w",pady=(8,2))
        self.tank_type=tk.StringVar(value=TANK_TYPES[0])
        self.type_box=ttk.Combobox(p,textvariable=self.tank_type,values=TANK_TYPES,state="readonly")
        self.type_box.pack(fill="x")
        self.type_box.bind("<<ComboboxSelected>>",self.tank_type_changed)

        self._load_tank_preferences()
        ttk.Label(p,text="Manuell tank (kun når gjenkjenning er «Manuell»):").pack(anchor="w",pady=(8,2))
        self.tank=tk.StringVar(value="")
        self.tank_search=tk.StringVar(value="")
        search_row=ttk.Frame(p); search_row.pack(fill="x")
        ttk.Entry(search_row,textvariable=self.tank_search).pack(side="left",fill="x",expand=True)
        self.favorite_button=ttk.Button(search_row,text="☆ Favoritt",command=self.toggle_favorite,state="disabled")
        self.favorite_button.pack(side="left",padx=(8,0))
        self.tank_search.trace_add("write",self.tank_search_changed)
        list_row=ttk.Frame(p); list_row.pack(fill="x",pady=(3,0))
        self.tanks=tk.Listbox(list_row,height=6,exportselection=False,selectmode="browse")
        tank_scroll=ttk.Scrollbar(list_row,orient="vertical",command=self.tanks.yview)
        self.tanks.configure(yscrollcommand=tank_scroll.set)
        self.tanks.pack(side="left",fill="both",expand=True)
        tank_scroll.pack(side="right",fill="y")
        self.tanks.bind("<<ListboxSelect>>",self.tank_selected)
        self.refresh_tank_suggestions()

        ttk.Label(p,text="Nytt filnavn:").pack(anchor="w",pady=(10,2))
        self.name=tk.StringVar(value="Automatisk tanknavn"); self.name_entry=ttk.Entry(p,textvariable=self.name,state="disabled"); self.name_entry.pack(fill="x")
        ttk.Label(p,text="Organisering:").pack(anchor="w",pady=(10,2))
        self.organization=tk.StringVar(value="Én fil per tank – felles mappe")
        self.organization_box=ttk.Combobox(
            p, textvariable=self.organization,
            values=["Én fil per tank – felles mappe", "Én fil per tank – undermapper"],
            state="readonly")
        self.organization_box.pack(fill="x")
        self.full_only=tk.BooleanVar(value=self.full_only_saved)
        ttk.Checkbutton(p,text="Kun hele kamper (hopp over kamper der jeg ble ødelagt og gikk ut før slutt)",
                        variable=self.full_only,command=self._save_tank_preferences).pack(anchor="w",pady=(10,0))
        ttk.Label(p,text="Lagre i:").pack(anchor="w",pady=(10,2))
        orow=ttk.Frame(p); orow.pack(fill="x"); self.out=tk.StringVar(); ttk.Entry(orow,textvariable=self.out).pack(side="left",fill="x",expand=True); ttk.Button(orow,text="Velg mappe…",command=self.choose_dir).pack(side="left",padx=(8,0))
        self.start=ttk.Button(p,text="▶  START REDIGERING",command=self.start_edit); self.start.pack(fill="x",ipady=8,pady=(14,4))
        self.merge_button=ttk.Button(p,text="Slå sammen klipp av samme tank…",command=self.start_merge)
        self.merge_button.pack(fill="x",pady=(0,10))
        self.bar=ttk.Progressbar(p,maximum=100); self.bar.pack(fill="x")
        self.status=tk.StringVar(value="Klar. Ingenting starter før START REDIGERING."); ttk.Label(p,textvariable=self.status,wraplength=700).pack(anchor="w",pady=6)
        self.log=tk.Text(p,height=9,state="disabled"); self.log.pack(fill="both",expand=True)
        self.replay_status=tk.StringVar(value="Replay-vakt: starter…")
        ttk.Label(p,textvariable=self.replay_status,foreground="#555").pack(anchor="w",pady=(4,0))
        self.replays_archived=0
        threading.Thread(target=self.replay_watch,daemon=True).start()

    def replay_watch(self):
        """Keep copying new Blitz replays while the program is open.

        Polls every 20 s; listing a folder of ~10 files costs next to nothing,
        so it is safe to leave running while playing on a weak PC.
        """
        while True:
            try:
                n=archive_replays()
                self.replays_archived+=n
                if n: self.msg(f"Replay-vakt: kopierte {n} ny(e) replay(s) til {REPLAY_ARCHIVE}.")
                state="aktiv" if REPLAY_DIR.exists() else f"fant ikke {REPLAY_DIR}"
                self.root.after(0,lambda s=state:self.replay_status.set(
                    f"Replay-vakt: {s} – {self.replays_archived} kopiert denne økten. La programmet stå åpent mens du spiller."))
            except Exception:
                pass
            time.sleep(20)

    def msg(self,s):
        self.root.after(0,lambda:(self.log.configure(state="normal"),self.log.insert("end",s+"\n"),self.log.see("end"),self.log.configure(state="disabled")))
    def set_status(self,s): self.root.after(0,lambda:self.status.set(s))
    def set_progress(self,v): self.root.after(0,lambda:self.bar.configure(value=v))
    def set_videos(self,files):
        """Several recordings in one run: battles are grouped per tank across
        all of them, in recording order, so one tank gets one video."""
        files=[os.path.abspath(f) for f in files if Path(f).suffix.lower() in EXT]
        if not files: return messagebox.showerror(APP,"Velg en videofil.")
        def started(f):
            t,_src=recording_start_epoch(f,0)
            return t or 0
        files=sorted(dict.fromkeys(files),key=started)
        if len(files)==1:
            return self.set_video(files[0])
        self.set_video(files[0])
        self.videos=files
        self.path.set(f"{len(files)} opptak: "+", ".join(Path(f).name for f in files))
        self.msg(f"{len(files)} opptak valgt. Kampene samles per tank på tvers av opptakene.")
    def set_video(self,f):
        f=os.path.abspath(f)
        if Path(f).suffix.lower() not in EXT: return messagebox.showerror(APP,"Velg en videofil.")
        self.video=f; self.videos=[f]; self.path.set(f); stem=Path(f).stem; tank=self.tank.get() if (not self._auto_mode() and self.tank.get() in TANK_TIERS) else ""
        self._update_name_field()
        if not self.user_dir: self.out.set(str(Path(f).parent/"WoT Blitz Klipp"/tank))
        self.status.set("Video valgt. Trykk START REDIGERING." if self._auto_mode() else "Video valgt. Velg tank og trykk START REDIGERING.")
        self.msg("Video valgt: "+f)
    def _auto_mode(self):
        return self.mode.get()!=MANUAL_MODE
    def _update_name_field(self):
        if self._auto_mode():
            self.name.set("Automatisk tanknavn"); self.name_entry.configure(state="disabled")
            return
        self.name_entry.configure(state="normal")
        t=self.tank.get()
        if self.video and t in TANK_TIERS:
            self.name.set(f"{t}_{Path(self.video).stem}_klipp.mp4")
    def drop_video(self,e):
        files=[f for f in self.root.tk.splitlist(e.data) if Path(f).suffix.lower() in EXT]
        if files: return self.set_videos(files)
        messagebox.showerror(APP,"Slipp inn en gyldig videofil.")
    def choose_video(self):
        files=filedialog.askopenfilenames(filetypes=[("Video","*.mp4 *.mkv *.avi *.mov *.webm *.ts *.m4v"),("Alle filer","*.*")])
        if files:self.set_videos(self.root.tk.splitlist(files) if isinstance(files,str) else files)
    def _load_tank_preferences(self):
        self.favorites = []
        self.recent_tanks = []
        self.full_only_saved = False
        try:
            if TANK_STATE_PATH.exists():
                with TANK_STATE_PATH.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                known = set(TANK_TIERS)
                self.favorites = [x for x in data.get("favorites", []) if x in known]
                self.recent_tanks = [x for x in data.get("recent", []) if x in known][:10]
                self.full_only_saved = bool(data.get("full_battles_only", False))
        except Exception:
            self.favorites = []
            self.recent_tanks = []

    def _save_tank_preferences(self):
        try:
            TANK_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            full_only = self.full_only.get() if hasattr(self, "full_only") else self.full_only_saved
            with TANK_STATE_PATH.open("w", encoding="utf-8") as f:
                json.dump({"favorites": self.favorites, "recent": self.recent_tanks,
                           "full_battles_only": bool(full_only)}, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.msg("Kunne ikke lagre tankfavoritter/-historikk: " + str(e))

    @staticmethod
    def _normalize_tank_search(value):
        return "".join(ch for ch in value.casefold() if ch.isalnum())

    def _tank_options(self):
        tank_type = self.tank_type.get()
        return [x["name"] for x in TANK_DATA
                if tank_type == "Alle tanks" or x["type"] == tank_type]

    def refresh_tank_suggestions(self, _=None):
        if not hasattr(self, "tanks"):
            return
        query = self._normalize_tank_search(self.tank_search.get())
        options = self._tank_options()
        if query:
            options = [name for name in options if query in self._normalize_tank_search(name)]
        favorite_matches = [x for x in self.favorites if x in options]
        recent_matches = [x for x in self.recent_tanks if x in options and x not in favorite_matches]
        ordered = favorite_matches + recent_matches + [x for x in options if x not in favorite_matches and x not in recent_matches]
        self.tanks.delete(0, "end")
        for name in ordered:
            self.tanks.insert("end", name)
        if not ordered:
            self.tanks.insert("end", "Ingen treff")
        if self.tank.get() in ordered:
            index = ordered.index(self.tank.get())
            self.tanks.selection_clear(0, "end")
            self.tanks.selection_set(index)
            self.tanks.see(index)
        selected = self.tank.get()
        is_valid = selected in TANK_TIERS
        self.favorite_button.configure(
            state="normal" if is_valid else "disabled",
            text=("★ Favoritt" if selected in self.favorites else "☆ Favoritt")
        )

    def tank_search_changed(self, *_):
        self.refresh_tank_suggestions()

    def tank_selected(self, _=None):
        selection = self.tanks.curselection()
        if not selection:
            return
        selected = self.tanks.get(selection[0])
        if selected not in TANK_TIERS:
            return
        self.tank.set(selected)
        self.recent_tanks = [selected] + [x for x in self.recent_tanks if x != selected]
        self.recent_tanks = self.recent_tanks[:10]
        self._save_tank_preferences()
        self.tank_changed()

    def toggle_favorite(self):
        selected = self.tank.get()
        if selected not in TANK_TIERS:
            return
        if selected in self.favorites:
            self.favorites.remove(selected)
        else:
            self.favorites.insert(0, selected)
        self._save_tank_preferences()
        self.refresh_tank_suggestions()

    def tank_type_changed(self,_=None):
        selected = self.tank.get()
        if selected not in self._tank_options():
            self.tank.set("")
        self.refresh_tank_suggestions()
        self.tank_changed()
        self.status.set("Tanktype valgt. Ingenting starter før START REDIGERING.")

    def tank_changed(self,_=None):
        t=self.tank.get()
        if self.video and t in TANK_TIERS:
            self._update_name_field()
            if not self.user_dir:self.out.set(str(Path(self.video).parent/"WoT Blitz Klipp"/("" if self._auto_mode() else t)))
        self.refresh_tank_suggestions()
        self.status.set("Tank valgt. Ingenting starter før START REDIGERING.")

    def choose_dir(self):
        d=filedialog.askdirectory()
        if d:self.user_dir=True; self.out.set(os.path.abspath(d))
    def start_edit(self):
        if self.running:return
        if not self.video:return messagebox.showwarning(APP,"Velg eller dra inn en video først.")
        if not self._auto_mode():
            if self.tank.get() not in TANK_TIERS:return messagebox.showwarning(APP,"Velg en tank fra trefflisten, eller slå på automatisk gjenkjenning.")
        if not self.out.get().strip():return messagebox.showwarning(APP,"Velg lagringsmappe.")
        self.running=True; self.start.configure(state="disabled"); self.merge_button.configure(state="disabled"); self.bar["value"]=0
        threading.Thread(target=self.process,daemon=True).start()
    def start_merge(self):
        """Join finished clips of the same tank, after the user has checked a list."""
        if self.running:return
        start_dir=self.out.get().strip() or str(Path.home())
        d=filedialog.askdirectory(title="Velg mappen med ferdige tankklipp (f.eks. WOT Blitz Klipp)",initialdir=start_dir)
        if not d:return
        self._set_busy(True)
        threading.Thread(target=self.scan_for_merge,args=(Path(d),),daemon=True).start()
    def _set_busy(self,busy):
        self.running=busy
        state="disabled" if busy else "normal"
        self.root.after(0,lambda:(self.start.configure(state=state),self.merge_button.configure(state=state)))
        if busy: self.root.after(0,lambda:self.bar.configure(value=0))
    def scan_for_merge(self,root):
        try:
            ff=find_ffmpeg()
            if not ff: raise RuntimeError("FFmpeg mangler i programmet.")
            self.set_status("Leter etter ferdige tankklipp…")
            groups,skipped=find_tank_clips(root)
            for path in skipped:
                self.msg(f"Hopper over {path.name}: fant ikke tanknavnet i filnavnet.")
            if not groups:
                raise RuntimeError("Fant ingen ferdige tankklipp (…_klipp.mp4) i "+str(root)+".")
            overview={}
            for tank,clips in groups.items():
                overview[tank]=[(c,clip_duration(ff,c)) for c in clips]
            self.set_status("Velg hvilke klipp som skal slås sammen.")
            self.root.after(0,lambda:self.show_merge_overview(root,overview))
        except Exception as e:
            self.set_status("Feil – se loggen."); self.msg("FEIL: "+str(e)); self._set_busy(False)
    def show_merge_overview(self,root,overview):
        """One line per clip with date and length; click a line to toggle its check mark."""
        win=tk.Toplevel(self.root); win.title("Slå sammen klipp av samme tank"); win.geometry("720x480")
        win.transient(self.root); win.grab_set()
        ttk.Label(win,text="Klikk på et klipp for å ta det med (☑) eller ikke (☐). En tank trenger minst to klipp med hake.\n"
                  "Klipp uten hake blir liggende. Klipp som blir brukt, flyttes til mappen «Brukt».",
                  wraplength=690,padding=(10,8)).pack(anchor="w")
        frame=ttk.Frame(win,padding=(10,0)); frame.pack(fill="both",expand=True)
        tree=ttk.Treeview(frame,columns=("len",),selectmode="none")
        tree.heading("#0",text="Tank / klipp"); tree.heading("len",text="Lengde")
        tree.column("#0",width=560); tree.column("len",width=90,anchor="e")
        sb=ttk.Scrollbar(frame,orient="vertical",command=tree.yview); tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left",fill="both",expand=True); sb.pack(side="right",fill="y")
        checked={}; paths={}; seconds={}; tank_rows={}
        def fmt(sec):
            return "?" if sec is None else f"{int(sec//60)}:{int(sec%60):02d}"
        def label(iid):
            return ("☑ " if checked[iid] else "☐ ")+paths[iid].name
        def refresh_tank(tank):
            row=tank_rows[tank]; kids=tree.get_children(row)
            n=sum(checked[k] for k in kids)
            note="" if n>=2 else "  – blir ikke slått sammen nå"
            tree.item(row,text=f"{tank}: {n} av {len(kids)} klipp valgt{note}")
            tree.set(row,"len",fmt(sum(seconds[k] or 0 for k in kids if checked[k])))
        for tank in sorted(overview,key=str.casefold):
            row=tree.insert("", "end", text=tank, open=True)
            tank_rows[tank]=row
            for path,sec in overview[tank]:
                iid=tree.insert(row,"end",values=(fmt(sec),))
                checked[iid]=tank!=UNKNOWN_TANK; paths[iid]=path; seconds[iid]=sec
                tree.item(iid,text=label(iid))
            refresh_tank(tank)
        def toggle(event):
            iid=tree.identify_row(event.y)
            if iid in checked:
                checked[iid]=not checked[iid]; tree.item(iid,text=label(iid))
                refresh_tank(row_tank[tree.parent(iid)])
        row_tank={r:t for t,r in tank_rows.items()}
        tree.bind("<Button-1>",toggle)
        buttons=ttk.Frame(win,padding=10); buttons.pack(fill="x")
        def cancel():
            win.destroy(); self.set_status("Sammenslåing avbrutt. Ingen filer er endret."); self._set_busy(False)
        def go():
            plan={}
            for tank,row in tank_rows.items():
                chosen=[paths[k] for k in tree.get_children(row) if checked[k]]
                if len(chosen)>=2: plan[tank]=chosen
            if not plan:
                return messagebox.showwarning(APP,"Ingen tank har minst to valgte klipp.",parent=win)
            win.destroy()
            threading.Thread(target=self.merge_tanks,args=(root,plan),daemon=True).start()
        ttk.Button(buttons,text="Avbryt",command=cancel).pack(side="right")
        ttk.Button(buttons,text="Slå sammen valgte",command=go).pack(side="right",padx=(0,8))
        win.protocol("WM_DELETE_WINDOW",cancel)
    def merge_tanks(self,root,plan):
        temp_dir=None
        try:
            ff=find_ffmpeg()
            used_dir=root/USED_DIR_NAME; used_dir.mkdir(parents=True,exist_ok=True)
            temp_dir=Path(tempfile.mkdtemp(prefix="wot_autoclip_merge_"))
            encoder=None; outputs=[]
            for n,(tank,clips) in enumerate(plan.items(),1):
                self.set_status(f"Slår sammen {len(clips)} klipp for {tank} ({n}/{len(plan)})…")
                for c in clips: self.msg(f"  {tank}: {c.name}")
                tank_dir=root/safe_tank_folder(tank); tank_dir.mkdir(parents=True,exist_ok=True)
                dst=free_path(tank_dir/merged_clip_name(tank,clips))
                sigs={stream_signature(ff,c) for c in clips}
                if encoder is None and (len(sigs)!=1 or None in sigs):
                    self.set_status("Tester maskinvarekoding…")
                    encoder=choose_video_encoder(ff,clips[0],0.0,self.msg,temp_dir)
                how=concat_clips(ff,clips,dst,temp_dir,encoder,self.msg)
                outputs.append(dst)
                self.msg(f"Lagret {tank}: {dst}"+(" (uten ny koding)" if how=="copy" else " (kodet på nytt)"))
                for c in clips:
                    shutil.move(str(c),str(free_path(used_dir/c.name)))
                self.msg(f"Flyttet {len(clips)} brukte klipp til {used_dir}.")
                self.set_progress(100*n/len(plan))
            self.set_status(f"Ferdig. {len(outputs)} sammenslått(e) tankvideo(er). Brukte klipp ligger i {used_dir}.")
            self.msg("FERDIG: " + " | ".join(str(p) for p in outputs))
        except Exception as e:
            self.set_status("Feil – se loggen."); self.msg("FEIL: "+str(e))
        finally:
            if temp_dir: shutil.rmtree(temp_dir,ignore_errors=True)
            self._set_busy(False)
    def _battles_from_video(self, video, vno, nvids, replays, used_replays, out):
        """Find, filter and name the battles in one recording.

        Returns [(tank name, video, start, end, label)]. used_replays is shared
        between recordings so a replay is never used twice.
        """
        K=f"Opptak {vno}, kamp " if nvids>1 else "Kamp "
        cap=cv2.VideoCapture(video)
        fps=cap.get(cv2.CAP_PROP_FPS) or 30
        video_dur=(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)/fps
        cap.release()
        rec_start,rec_source=recording_start_epoch(video,video_dur)

        self.set_status(f"Analyserer opptak {vno}/{nvids}…"); self.msg(f"Starter analyse av {Path(video).name}.")
        progress=lambda v:self.set_progress(60*((vno-1)+min(70,v)/70)/nvids)
        analysis_started = time.perf_counter()
        windows,expected=plan_guided_scan(replays,rec_start,video_dur,self.full_only.get(),self.msg)
        segs=None
        if windows:
            covered=sum(b-a for a,b in windows)
            self.msg(f"Replay-styrt analyse: leter i {len(expected)} kamp(er), "
                     f"ca. {covered/60:.1f} av {video_dur/60:.1f} min video.")
            segs=detect_battles(video,progress,self.msg,windows=windows)
            ok,why=guided_result_ok(segs,expected)
            if not ok:
                self.msg(f"Replay-styrt analyse stemte ikke ({why}); analyserer hele videoen.")
                segs=None
        else:
            self.msg(f"Analyserer hele videoen ({expected}).")
        if segs is None:
            segs=detect_battles(video,progress,self.msg)
        self.msg(f"Analyse ferdig på {(time.perf_counter()-analysis_started)/60:.1f} min.")
        if not segs:
            self.msg(f"Fant ingen sikre kamper med «Battle starts in» i {Path(video).name}.")
            return []

        # Match every battle to its Blitz replay once. Used both for the
        # tank name and for "Kun hele kamper".
        if replays and rec_start:
            self.msg(f"Fant {len(replays)} replay-filer (Blitz-mappa + arkivet). Opptaket startet "
                     f"{time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(rec_start))} (fra {rec_source}).")
        else:
            self.msg(f"Ingen brukbare replay-filer i {REPLAY_DIR}.")
        seg_replays=[]
        for a,b in segs:
            replay=match_replay(replays,rec_start+a,rec_start+b,used_replays) if (replays and rec_start) else None
            if replay: used_replays.add(replay["file"])
            seg_replays.append(replay)

        numbered=list(enumerate(zip(segs,seg_replays),1))
        if self.full_only.get():
            kept=[]
            for i,((a,b),replay) in numbered:
                full,why=battle_completeness(replay) if replay else (None,"fant ingen replay")
                # Mats' choice (2026-12-05): with "Kun hele kamper" on,
                # battles that cannot be judged are skipped too.
                if full is False:
                    self.msg(f"{K}{i} hoppes over: {why}.")
                elif full is None:
                    self.msg(f"{K}{i} hoppes over fordi det ikke kan avgjøres om den er hel ({why}).")
                else:
                    kept.append((i,((a,b),replay)))
            skipped=len(numbered)-len(kept)
            self.msg(f"Kun hele kamper: beholder {len(kept)} av {len(numbered)} kamper.")
            numbered=kept
            if not numbered:
                self.msg(f"Ingen av de {skipped} kampene i {Path(video).name} kunne bekreftes som hele.")
                return []
        else:
            trimmed=[]
            for i,((a,b),replay) in numbered:
                full,why=battle_completeness(replay) if replay else (None,"")
                if full is False:
                    self.msg(f"{K}{i}: {why} (tas med fordi «Kun hele kamper» er av).")
                    # The replay stops when the player leaves the battle;
                    # the lobby button is only detected a few seconds
                    # later. Cut at the replay's end so the lobby is left
                    # out. Only ever shorten, never lengthen, the clip.
                    replay_end=replay["start"]+replay["duration"]-rec_start+2.0
                    if a+30<replay_end<b:
                        self.msg(f"{K}{i}: kutter lobby-halen, slutter {replay_end:.1f}s i stedet for {b:.1f}s.")
                        b=replay_end
                trimmed.append((i,((a,b),replay)))
            numbered=trimmed

        # Tank OCR is a separate pass. detect_battles() and its cut points
        # are deliberately left unchanged.
        assignments=[]
        if not self._auto_mode():
            manual_tank=self.tank.get()
            self.msg(f"Manuell modus: alle {len(numbered)} kamper lagres som {manual_tank}.")
            assignments=[(manual_tank,video,a,b,K+str(i)) for i,((a,b),_r) in numbered]
        else:
            tank_names=[x["name"] for x in TANK_DATA]
            preferred=list(dict.fromkeys(self.favorites+self.recent_tanks))
            debug_dir=out/"_tankgjenkjenning"
            for n,(i,((a,b),replay)) in enumerate(numbered,1):
                self.set_status(f"Gjenkjenner tank {n}/{len(numbered)}…")
                if replay:
                    name=vehicle_display_name(replay["vehicle"],tank_names)
                    if not vehicle_name_is_certain(replay["vehicle"]):
                        self.msg(f"{K}{i}: kjøretøy-ID {replay['vehicle']} finnes ikke i navnetabellen; "
                                 f"filen får navnet «{name}» (gjettet fra ID-en). Er det feil, legg riktig navn i "
                                 f'{TANK_ALIAS_PATH}, f.eks. {{"{replay["vehicle"]}": "Tanknavn"}}.')
                    offset=replay["start"]-(rec_start+a)
                    self.msg(f"{K}{i}: replay {replay['file']} → {name} (kart {replay['map']}, "
                             f"replay-start {offset:+.0f}s fra klippstart).")
                    assignments.append((name,video,a,b,K+str(i)))
                    self.set_progress(60*vno/nvids)
                    continue
                name,score,votes=recognize_tank_for_battle(
                    video,a,tank_names,preferred,debug_dir,f"opptak{vno}_kamp_{i:02d}",self.msg)
                if name:
                    others=", ".join(f"{n} {v:.0f}" for n,v in sorted(votes.items(),key=lambda kv:-kv[1]) if n!=name)
                    self.msg(f"{K}{i}: OCR fant {name} (score {score:.0f}"+(f"; andre kandidater: {others}" if others else "")+").")
                else:
                    name=UNKNOWN_TANK
                    self.msg(f"{K}{i}: tanknavn kunne ikke leses sikkert; legges i «{UNKNOWN_TANK}». Diagnosebilder: {debug_dir}")
                assignments.append((name,video,a,b,K+str(i)))
                self.set_progress(60*vno/nvids)
        return assignments

    def process(self):
        temp_dir=None
        try:
            ff=find_ffmpeg()
            if not ff: raise RuntimeError("FFmpeg mangler i programmet.")
            run_started = time.perf_counter()
            out=Path(self.out.get()).expanduser()
            out.mkdir(parents=True,exist_ok=True)

            # Replays first: they say roughly where each battle is, so only
            # those parts of the video need to be scanned.
            replays=load_all_replays()
            used_replays=set(); assignments=[]
            for vno,video in enumerate(self.videos,1):
                assignments+=self._battles_from_video(video,vno,len(self.videos),replays,used_replays,out)
            if not assignments:
                raise RuntimeError("Fant ingen kamper å lagre.")

            groups={}
            for tank_name,video,a,b,label in assignments:
                groups.setdefault(tank_name,[]).append((video,a,b,label))
            temp_dir=Path(tempfile.mkdtemp(prefix="wot_autoclip_"))
            self.set_status("Tester maskinvarekoding…")
            first_video,first_a=assignments[0][1],assignments[0][2]
            video_encoder=choose_video_encoder(ff,first_video,first_a,self.msg,temp_dir)
            self.msg("Valgt videokoder: "+" ".join(video_encoder))
            def encode_segment(video,a,b,target):
                nonlocal video_encoder
                def run_encode(encoder):
                    return subprocess.run(encode_args(ff,video,a,b-a,encoder,target),
                                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,**_hidden_subprocess_options())
                result=run_encode(video_encoder)
                if result.returncode and video_encoder!=SOFTWARE_ENCODER:
                    self.msg("Maskinvarekoding feilet midt i jobben ("+ffmpeg_error_summary(result.stderr)+
                             "); bruker programvarekoding resten av jobben.")
                    video_encoder=list(SOFTWARE_ENCODER)
                    result=run_encode(video_encoder)
                if result.returncode:
                    raise RuntimeError("FFmpeg feilet under klipping:\n"+result.stderr[-1600:])

            total_parts=sum(len(items) for items in groups.values())
            done_parts=0
            outputs=[]
            for tank_name,items in groups.items():
                safe_name=re.sub(r'[<>:"/\\\\|?*]+',"_",tank_name).strip(" .") or UNKNOWN_TANK
                if self.organization.get()=="Én fil per tank – undermapper":
                    tank_out=out/safe_name
                else:
                    tank_out=out
                tank_out.mkdir(parents=True,exist_ok=True)
                parts=[]
                for video,a,b,label in items:
                    done_parts+=1
                    self.set_status(f"Klipper kamp {done_parts}/{total_parts} – {tank_name}…")
                    self.msg(f"{label} ({tank_name}): {a:.2f}s → {b:.2f}s"+(f" i {Path(video).name}" if len(self.videos)>1 else ""))
                    part=temp_dir/f"part_{done_parts:03d}.mp4"
                    encode_segment(video,a,b,part)
                    parts.append(part)
                    self.set_progress(65+25*done_parts/max(1,total_parts))
                used=list(dict.fromkeys(v for v,_a,_b,_l in items))
                stem=Path(used[0]).stem
                if len(used)>1:
                    dates={m.group(0) for m in (re.match(r"\d{4}-\d{2}-\d{2}",Path(v).stem) for v in used) if m}
                    stem=(dates.pop() if len(dates)==1 and all(re.match(r"\d{4}-\d{2}-\d{2}",Path(v).stem) for v in used) else stem)+f"_{len(used)}_opptak"
                safe_stem=re.sub(r'[<>:"/\\\\|?*]+',"_",stem).strip(" .")
                dst=tank_out/f"{safe_name}_{safe_stem}_klipp.mp4"
                if not self._auto_mode() and self.name.get().strip():
                    manual_name=re.sub(r'[<>:"/\\|?*]+',"_",Path(self.name.get().strip()).name).strip(" .")
                    if manual_name:
                        dst=tank_out/(manual_name if manual_name.lower().endswith(".mp4") else manual_name+".mp4")
                concat_list=temp_dir/f"concat_{len(outputs):03d}.txt"
                with concat_list.open("w",encoding="utf-8") as f:
                    for part in parts:
                        safe=str(part).replace("'","'\\''")
                        f.write(f"file '{safe}'\n")
                if len(parts)==1:
                    shutil.copy2(parts[0],dst)
                else:
                    self.set_status(f"Slår sammen {len(parts)} kamper for {tank_name}…")
                    cmd=[ff,"-y","-f","concat","-safe","0","-i",str(concat_list),
                         "-map","0","-c","copy","-movflags","+faststart",str(dst)]
                    r=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,**_hidden_subprocess_options())
                    if r.returncode:
                        raise RuntimeError("FFmpeg kunne ikke sette sammen klippene:\n"+r.stderr[-1600:])
                outputs.append(dst)
                self.msg(f"Lagret {len(parts)} kamp(er) for {tank_name}: {dst}")
            self.set_progress(100)
            self.msg(f"Total behandlingstid: {(time.perf_counter()-run_started)/60:.1f} min.")
            self.set_status(f"Ferdig. {len(assignments)} kamper fordelt på {len(outputs)} tankvideoer.")
            self.msg("FERDIG: " + " | ".join(str(p) for p in outputs))
            # No pop-up here: a dialog would grab focus from the game.
        except Exception as e:
            self.set_status("Feil – se loggen."); self.msg("FEIL: "+str(e))
        finally:
            if temp_dir: shutil.rmtree(temp_dir,ignore_errors=True)
            self.running=False; self.root.after(0,lambda:(self.start.configure(state="normal"),self.merge_button.configure(state="normal")))

if __name__=="__main__":
    root=TkinterDnD.Tk(); App(root); root.mainloop()