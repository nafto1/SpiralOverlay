import base64
import ctypes
import io
import json
import math
import os
import re
import subprocess
from ctypes import wintypes
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageGrab

from catalog import name_key
from wizard404 import resolve_ranked_name


DEFAULT_REGION = (3, 2, 97, 76)
BATTLE_NAME_MASK = (0, 0, 18, 7)
BATTLE_REGION = (19, 24, 81, 80)
DUEL_BUTTON_REGION = (28, 45, 72, 78)
TARGET_HUD_REGION = (0, 0, 18, 14)
ENEMY_LIMIT = 4
DUEL_ACTIONS = {"pass", "draw", "flee"}
DECK_COUNT = re.compile(r"\bcards\s*[\d,]+\s*(?:[o0]f|/)\s*[\d,]+\b")
SELECT_HINT = re.compile(r"\bt[o0]\s+select\b")
DISCARD_HINT = re.compile(r"\bt[o0]\s+discard\b")
ENEMY_RANK = re.compile(
    r"(?:\brank|(?<=elite)rank|(?<=boss)rank|(?<=mob)rank)\s*(\d+)(?:\s*(el[i1l]te|boss|mob))?",
    re.IGNORECASE,
)
ENEMY_NAME = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)
RANK_CAPTION = re.compile(r"(?:(?:r[a-z]{1,4}\s+)?\d+\s*|r[a-z]{1,4}\s+)?(?:el[i1l]te|boss|mob)")
TARGET_HEALTH = re.compile(r"\b(\d+(?:[ ,.\u00a0]\d{3})*)\s*[/|]\s*(\d+(?:[ ,.\u00a0]\d{3})*)\b")
COMBAT_TEXT = re.compile(r"^(?:gained|lost|incoming|outgoing)\b|\b(?:critical|immune|absorb|resist|block(?:ed)?|fizzle|pips?|round)\b",
                         re.IGNORECASE)
USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
SHELL32 = ctypes.WinDLL("shell32")
SHELL32.SHQueryUserNotificationState.argtypes = (ctypes.POINTER(ctypes.c_int),)
SHELL32.SHQueryUserNotificationState.restype = ctypes.c_long
USER32.GetForegroundWindow.restype = wintypes.HWND
USER32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
USER32.GetAsyncKeyState.restype = ctypes.c_short
USER32.SetForegroundWindow.argtypes = (wintypes.HWND,)
USER32.SetForegroundWindow.restype = wintypes.BOOL
USER32.IsIconic.argtypes = (wintypes.HWND,)
USER32.IsIconic.restype = wintypes.BOOL
USER32.ShowWindowAsync.argtypes = (wintypes.HWND, ctypes.c_int)
USER32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
USER32.IsWindowVisible.argtypes = (wintypes.HWND,)
ENUM_WINDOW = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
USER32.EnumWindows.argtypes = (ENUM_WINDOW, wintypes.LPARAM)
USER32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
USER32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
USER32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
USER32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
USER32.GetAncestor.restype = wintypes.HWND
USER32.SetProcessDpiAwarenessContext.argtypes = (wintypes.HANDLE,)
USER32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
USER32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
USER32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
USER32.GetDpiForWindow.argtypes = (wintypes.HWND,)
USER32.GetDpiForWindow.restype = wintypes.UINT
USER32.SetWindowPos.argtypes = (
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
)
USER32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
USER32.SetLayeredWindowAttributes.argtypes = (wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD)
KERNEL32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
KERNEL32.OpenProcess.restype = wintypes.HANDLE
KERNEL32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
)
KERNEL32.CloseHandle.argtypes = (wintypes.HANDLE,)
GAME_EXECUTABLES = {"wizardgraphicalclient.exe", "wizard101.exe"}


def enable_per_monitor_dpi():
    USER32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def game_process(hwnd):
    pid = wintypes.DWORD()
    USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return False
    process = KERNEL32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return False
    path = ctypes.create_unicode_buffer(1024)
    length = wintypes.DWORD(len(path))
    try:
        if not KERNEL32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(length)):
            return False
        return Path(path.value).name.casefold() in GAME_EXECUTABLES
    finally:
        KERNEL32.CloseHandle(process)


def is_game_window(hwnd):
    if not hwnd:
        return False
    title = ctypes.create_unicode_buffer(256)
    USER32.GetWindowTextW(hwnd, title, len(title))
    return bool(title.value.strip()) and "launcher" not in title.value.casefold() and game_process(hwnd)


def find_game_window():
    found = None

    @ENUM_WINDOW
    def visit(hwnd, _):
        nonlocal found
        if USER32.IsWindowVisible(hwnd) and is_game_window(hwnd):
            found = hwnd
            return False
        return True

    USER32.EnumWindows(visit, 0)
    return found


def focus_game_window(hwnd):
    if not is_game_window(hwnd):
        return False
    if USER32.IsIconic(hwnd):
        USER32.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
    return bool(USER32.SetForegroundWindow(hwnd))


def active_game():
    hwnd = USER32.GetForegroundWindow()
    return game_geometry(hwnd)


def exclusive_fullscreen():
    state = ctypes.c_int()
    return SHELL32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value == 3


def game_geometry(hwnd):
    if not is_game_window(hwnd):
        return None
    rect = wintypes.RECT()
    offset = wintypes.POINT()
    if not USER32.GetClientRect(hwnd, ctypes.byref(rect)) or not USER32.ClientToScreen(hwnd, ctypes.byref(offset)):
        return None
    if rect.right < 320 or rect.bottom < 200:
        return None
    return hwnd, (offset.x, offset.y, offset.x + rect.right, offset.y + rect.bottom)


def overlay_handle(window, *, click_through=True, activate=False):
    hwnd = USER32.GetAncestor(window.winfo_id(), 2)
    extended_style = USER32.GetWindowLongW(hwnd, -20)
    style = (extended_style & ~(0x00000020 | 0x08000000)) | 0x00080000 | 0x00000080
    if not activate:
        style |= 0x08000000
    if click_through:
        style |= 0x00000020
    USER32.SetWindowLongW(hwnd, -20, style)
    return hwnd


def place_overlay(hwnd, left, top, width, height):
    # HWND_TOPMOST, SWP_NOACTIVATE | SWP_SHOWWINDOW
    USER32.SetWindowPos(hwnd, ctypes.c_void_p(-1), left, top, width, height, 0x0050)


def region_box(box, region):
    x, y, right, bottom = box
    width, height = right - x, bottom - y
    left_pct, top_pct, right_pct, bottom_pct = region
    return (
        x + round(width * left_pct / 100),
        y + round(height * top_pct / 100),
        x + round(width * right_pct / 100),
        y + round(height * bottom_pct / 100),
    )


def duel_controls_visible(lines, button_lines=(), *, target_health=False):
    normalized = [line.casefold() for line in lines]
    buttons = [line.casefold() for line in button_lines]
    text = " ".join((*normalized, *buttons))
    deck_count = bool(DECK_COUNT.search(text))
    hints = bool(SELECT_HINT.search(text)) + bool(DISCARD_HINT.search(text))
    actions = set()
    for line in normalized:
        labels = set(re.findall(r"[a-z]+", line))
        if labels <= DUEL_ACTIONS:
            actions.update(labels)
    for line in buttons:
        actions.update(DUEL_ACTIONS.intersection(re.findall(r"[a-z]+", line.replace("5", "s"))))
    return (hints == 2 or len(actions) >= 2 or bool(hints and actions)
            or bool((hints or actions) and deck_count)
            or bool(target_health and (hints or actions or deck_count)))


def text_contrast(image, color):
    red, green, blue = image.convert("RGB").split()
    if color == "yellow":
        signal = ImageChops.subtract(ImageChops.darker(red, green), blue)
        return signal.point(lambda value: 0 if value >= 93 else 255)
    signal = ImageChops.subtract(red, ImageChops.lighter(green, blue))
    return signal.point(lambda value: 0 if value >= 58 else 255)


@dataclass(frozen=True)
class OCRLine:
    text: str
    left: float
    top: float
    right: float
    bottom: float
    words: tuple = ()

    @property
    def center(self):
        return (self.left + self.right) / 2

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top


def opponent_name(text):
    if RANK_CAPTION.fullmatch(name_key(text)):
        return ""
    words = ENEMY_NAME.findall(text)
    midpoint = len(words) // 2
    if midpoint and [word.casefold() for word in words[:midpoint]] == [word.casefold() for word in words[midpoint:]]:
        words = words[:midpoint]
    name = " ".join(words)
    if 1 <= len(words) <= 6 and 4 <= len(name) <= 46 and not any(word.casefold() == "rank" for word in words):
        return name.title() if name.isupper() else name
    return ""


def name_fragment(short, full):
    part, whole = short.casefold(), full.casefold()
    if not part or part == whole:
        return False
    if " " not in part:
        return whole.startswith(part + " ") or whole.endswith(" " + part)
    return len(part.rsplit(" ", 1)[-1]) >= 3 and whole.startswith(part)


def prefer_full_names(names):
    unique = {}
    for name in names:
        unique.setdefault(name_key(name), name)
    return tuple(name for name in unique.values()
                 if not any(name_fragment(name, other) for other in unique.values()))


def same_opponent_name(first, second):
    left, right = name_key(first), name_key(second)
    if left == right or name_fragment(left, right) or name_fragment(right, left):
        return True
    parts = left.split(), right.split()
    if len(parts[0]) != len(parts[1]) or len(parts[0]) < 2:
        return False
    different = [(a, b) for a, b in zip(*parts) if a != b]
    if len(different) != 1:
        return False
    a, b = different[0]
    return (min(len(a), len(b)) >= 6 and abs(len(a) - len(b)) <= 2
            and SequenceMatcher(None, a, b, autojunk=False).ratio() >= .74)


def nearby_labels(rank, labels):
    return [
        line for line in labels
        if line.top < rank.top
        and -line.height / 2 <= rank.top - line.bottom <= max(line.height, rank.height) * 2
        and abs(line.center - rank.center) <= max(line.width, rank.width) * .75
    ]


def nearby_name(rank, nearby):
    closest = min(nearby, key=lambda line: abs(line.center - rank.center) +
                  abs(rank.top - line.bottom), default=None)
    if closest is None:
        return ""
    # WinRT sometimes splits a single label into two lines on the same baseline.
    parts = [closest]
    for line in sorted(nearby, key=lambda line: line.left):
        if line is closest or abs(line.top - closest.top) > max(line.height, closest.height) * .35:
            continue
        left = min(part.left for part in parts)
        right = max(part.right for part in parts)
        gap = max(left - line.right, line.left - right)
        if -3 <= gap <= max(line.height, closest.height) * 1.25:
            parts.append(line)
    return " ".join(line.text for line in sorted(parts, key=lambda line: line.left))


def joined_name(text):
    words = name_key(text).split()
    for index, word in enumerate(words):
        for position, other in enumerate(words):
            if position == index or len(other) < 5:
                continue
            for size in range(len(other) - 1, min(len(other) + 2, len(word) - 3)):
                if any(SequenceMatcher(None, other, part, autojunk=False).ratio() >= .78
                       for part in (word[:size], word[-size:])):
                    return True
    return False


def rank_markers(lines):
    markers = []
    for line in lines:
        words = line.words or (line,)
        text = " ".join(word.text for word in words)
        matches = tuple(ENEMY_RANK.finditer(text))
        for match in matches:
            spans = []
            offset = 0
            for word in words:
                end = offset + len(word.text)
                start_at, end_at = max(offset, match.start()), min(end, match.end())
                if start_at < end_at:
                    advance = word.width / len(word.text)
                    spans.append((word.left + advance * (start_at - offset), word.top,
                                  word.left + advance * (end_at - offset), word.bottom))
                offset = end + 1
            if not spans:
                continue
            rank = OCRLine(match[0], min(span[0] for span in spans), min(span[1] for span in spans),
                           max(span[2] for span in spans), max(span[3] for span in spans))
            if any(abs(rank.center - other.center) < rank.height and abs(rank.top - other.top) < rank.height
                   for other, *_ in markers):
                continue
            inline = opponent_name(text[:match.start()]) if len(matches) == 1 else ""
            tier = (match[2] or "").casefold()
            markers.append((rank, int(match[1]), "elite" if tier in ("el1te", "ellte") else tier, inline))
    return markers


def rank_center(rank):
    # The school symbol is left of the words, so the caption is slightly right of the name.
    return rank.center - rank.height * 1.25


def nameplate_split(mask, first, second, labels):
    first_center, second_center = rank_center(first), rank_center(second)
    center = (first_center + second_center) / 2
    height = max(first.height, second.height)
    shared = next((line for line in nearby_labels(first, labels)
                   if line.left <= first_center < second_center <= line.right
                   and .8 <= line.width / (2 * (second_center - first_center)) <= 1.2), None)
    if shared and abs(center - shared.center) > height:
        center = max(first_center + height, min(second_center - height, 2 * center - shared.center))
    center = round(center)
    top = max(0, math.floor(min(first.top, second.top) - height * 3))
    bottom = min(mask.height, math.ceil(min(first.top, second.top)))
    radius = max(1, round(height * .9))
    columns = range(max(1, center - radius), min(mask.width, center + radius + 1))
    return min(columns, key=lambda x: (2 * mask.crop((x, top, x + 1, bottom)).histogram()[0] + abs(x - center),
                                       abs(x - center)), default=center)


def adjacent_ranks(rank, markers):
    neighbors = [other for other, *_ in markers if other is not rank
                 and abs(rank.top - other.top) <= max(rank.height, other.height) * 1.4
                 and max(rank.height, other.height) < abs(rank.center - other.center)
                 <= max(rank.width, other.width) * 3.5]
    left = max((other for other in neighbors if other.center < rank.center),
               key=lambda other: other.center, default=None)
    right = min((other for other in neighbors if other.center > rank.center),
                key=lambda other: other.center, default=None)
    return left, right


def read_name_above_rank(reader, frame, mask, rank, left, right, isolated):
    center = rank_center(rank)
    half_width = max(rank.width * (1.4 if isolated and (left is not None or right is not None) else 1.2),
                     rank.height * 7)
    area = (
        max(0, math.floor(center - half_width)) if left is None else left,
        max(0, math.floor(rank.top - rank.height * 3.4)),
        min(frame.width, math.ceil(center + half_width)) if right is None else right,
        min(frame.height, math.ceil(rank.top)),
    )
    if area[2] - area[0] < 6 or area[3] - area[1] < 6:
        return ""
    crop = frame.crop(area)
    for sample in (mask.crop(area), crop):
        lines = reader.read_lines(sample)
        candidates = []
        for line in lines:
            if line.height < rank.height * .65 or ENEMY_RANK.search(line.text):
                continue
            name = opponent_name(line.text)
            if name and (" " in name or not isolated) and not joined_name(name) and not COMBAT_TEXT.search(name):
                center_distance = abs(area[0] + line.center - center)
                candidates.append((center_distance, name))
        if candidates:
            return min(candidates)[1]
    return ""


def ranked_opponents(lines, reader, frame, mask, *, bosses_only=False):
    markers = rank_markers(lines)
    labels = [line for line in lines if opponent_name(line.text)]
    opponents = []
    blocked = set()
    rescan_budget = ENEMY_LIMIT
    for rank, number, tier, inline in sorted(markers, key=lambda entry: -entry[0].top):
        if bosses_only and tier != "boss":
            continue
        near = nearby_labels(rank, labels)
        previous, following = adjacent_ranks(rank, markers)
        left = nameplate_split(mask, previous, rank, labels) if previous else None
        right = nameplate_split(mask, rank, following, labels) if following else None
        outside = {line for line in near if (left is not None and line.left < left - rank.height * .3)
                   or (right is not None and line.right > right + rank.height * .3)}
        blocked.update(outside)
        contained = [line for line in near if line not in outside]
        label = inline or opponent_name(nearby_name(rank, contained))
        glued = joined_name(label)
        needs_split = bool(outside or glued)
        label = resolve_ranked_name(label, number, tier) if not glued else ""
        if rescan_budget and (glued or not label or " " not in label):
            if not label or not any(name_fragment(label, name) for name in opponents):
                rescan_budget -= 1
                recovered = read_name_above_rank(reader, frame, mask, rank, left, right, needs_split)
                if not label or same_opponent_name(label, recovered):
                    label = recovered or label
        if label:
            opponents.append(label)
    return prefer_full_names(opponents), blocked


def crop_enemy_names(image, bounds, name_region):
    left, top, right, bottom = region_box(bounds, name_region)
    frame = image.crop((left, top, right, bottom))
    # The selected-target panel clips long names. Only read labels over the enemies.
    _, _, hud_right, hud_bottom = region_box(bounds, BATTLE_NAME_MASK)
    mask_right = min(right, hud_right) - left
    mask_bottom = min(bottom, hud_bottom) - top
    if mask_right > 0 and mask_bottom > 0:
        ImageDraw.Draw(frame).rectangle((0, 0, mask_right - 1, mask_bottom - 1), fill="black")
    return frame


def target_health_visible(reader, image, bounds):
    hud = image.crop(region_box(bounds, TARGET_HUD_REGION))
    for line in reader.read(text_contrast(hud, "red")):
        if match := TARGET_HEALTH.search(line):
            current, maximum = (int(re.sub(r"\D", "", value)) for value in match.groups())
            if 0 <= current <= maximum and maximum > 0:
                return True
    return False


def read_target_panels(reader, image):
    # The in-fight target panels keep their HP and name separate from labels in the arena.
    hud = image.crop((0, 0, image.width, round(image.height * TARGET_HUD_REGION[3] / 100)))
    lines = reader.read_lines(hud)
    names = [line for line in lines if not TARGET_HEALTH.search(line.text) and opponent_name(line.text)]
    targets = []
    # Red HP digits sometimes fail in the first pass against the parchment background.
    for line in (*lines, *reader.read_lines(text_contrast(hud, "red"))):
        ratios = tuple(TARGET_HEALTH.finditer(line.text))
        if len(ratios) != 1:
            continue
        ratio = ratios[0]
        current, maximum = (int(re.sub(r"\D", "", value)) for value in ratio.groups())
        if maximum <= 0 or not 0 <= current <= maximum:
            continue
        label = opponent_name(line.text[:ratio.start()])
        if not label:
            nearby = [item for item in nearby_labels(line, names)
                      if abs(item.left - line.left) <= max(line.width * .45, line.height * 2)]
            if closest := min(nearby, key=lambda item: abs(item.bottom - line.top) +
                              abs(item.left - line.left), default=None):
                label = opponent_name(closest.text)
        if label:
            targets.append((label, maximum))
    return tuple(dict.fromkeys(targets))


def red_opponent_labels(lines, frame_height):
    # Red nameplates can remain legible when the smaller rank line is missed by OCR.
    for line in sorted(lines, key=lambda label: -label.top):
        raw = line.text.strip()
        name = opponent_name(raw)
        if (line.bottom <= frame_height * .75 and name and
                (" " in name or (raw.isupper() and len(name) >= 5))
                and not COMBAT_TEXT.search(raw) and not joined_name(name) and not any(char.isdigit() for char in raw)):
            yield name


def read_game_frame(reader, image, name_region, detect_names, catalog_available, *, duel_active=False,
                    bosses_only=False):
    bounds = (0, 0, *image.size)
    controls = reader.read(image.crop(region_box(bounds, BATTLE_REGION)))
    in_duel = duel_controls_visible(controls)
    if not in_duel:
        buttons = image.crop(region_box(bounds, DUEL_BUTTON_REGION))
        button_lines = reader.read(text_contrast(buttons, "yellow"))
        in_duel = duel_controls_visible(controls, button_lines)
    if not in_duel:
        if not target_health_visible(reader, image, bounds):
            return False, (), ()
        if duel_active:
            return True, (), ()
        # The selected enemy's HP can confirm a duel when only one center cue is readable.
        in_duel = duel_controls_visible(controls, button_lines, target_health=True)
        if not in_duel:
            return False, (), ()
    if not detect_names:
        return in_duel, (), ()
    name_frame = crop_enemy_names(image, bounds, name_region)
    mask = text_contrast(name_frame, "red")
    if bosses_only:
        raw_lines = reader.read_lines(name_frame)
        ranked, blocked = ranked_opponents(raw_lines, reader, name_frame, mask, bosses_only=True)
        return in_duel, (*ranked, *(line.text for line in raw_lines if line not in blocked)), ranked
    red_lines = reader.read_lines(mask)
    ranked, blocked = ranked_opponents(red_lines, reader, name_frame, mask)
    unassigned = [line for line in red_lines if line not in blocked]
    opponents = prefer_full_names((*ranked, *red_opponent_labels(unassigned, name_frame.height)))[:ENEMY_LIMIT * 3]
    red_labels = tuple(line.text for line in unassigned)
    lines = (*opponents, *red_labels, *reader.read(name_frame)) if catalog_available else (*opponents, *red_labels)
    return in_duel, lines, opponents


def prepare_frames(image):
    width, height = image.size
    tiles = max(1, math.ceil(width / 2200))
    margin = min(180, width // 12) if tiles > 1 else 0
    for index in range(tiles):
        left = max(0, round(width * index / tiles) - margin)
        right = min(width, round(width * (index + 1) / tiles) + margin)
        tile = image.crop((left, 0, right, height))
        scale = min(2.5, 2200 / max(tile.size), max(1.0, 1500 / tile.width))
        size = (max(1, round(tile.width * scale)), max(1, round(tile.height * scale)))
        if tile.size != size:
            tile = tile.resize(size, Image.Resampling.BICUBIC)
        yield tile, left, size[0] / (right - left), size[1] / height


def capture(box, region, overlay_box=None, *extra_overlay_boxes):
    left, top, right, bottom = region_box(box, region)
    image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    for excluded in filter(None, (overlay_box, *extra_overlay_boxes)):
        ox, oy, oright, obottom = excluded
        x0, y0 = max(left, ox), max(top, oy)
        x1, y1 = min(right, oright), min(bottom, obottom)
        if x0 < x1 and y0 < y1:
            ImageDraw.Draw(image).rectangle((x0 - left, y0 - top, x1 - left - 1, y1 - top - 1), fill="black")
    return image


class WindowsOCR:
    def __init__(self):
        self.process = None
        self.language = None

    def _start(self):
        script = Path(__file__).with_name("ocr.ps1").read_text(encoding="utf-8-sig")
        command = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        powershell = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        self.process = subprocess.Popen(
            [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            self.language = self._response()["language"]
        except (OSError, RuntimeError, ValueError, KeyError):
            self.close()
            raise

    def _response(self):
        stdout = self.process.stdout
        result = stdout.readline()
        if not result:
            raise RuntimeError("The Windows OCR process stopped.")
        data = json.loads(result)
        if "error" in data:
            raise RuntimeError(data["error"])
        return data

    def read(self, image):
        return list(dict.fromkeys(line.text for line in self.read_lines(image)))

    def read_lines(self, image):
        if self.process is None:
            self._start()
        lines = []
        try:
            for tile, x_offset, x_scale, y_scale in prepare_frames(image):
                stream = io.BytesIO()
                tile.save(stream, format="PNG")
                request = base64.b64encode(stream.getvalue()).decode("ascii")
                self.process.stdin.write(request + "\n")
                self.process.stdin.flush()
                def coordinates(box):
                    left, top, right, bottom = box
                    return x_offset + left / x_scale, top / y_scale, x_offset + right / x_scale, bottom / y_scale

                for line in self._response()["lines"]:
                    words = tuple(OCRLine(word["text"], *coordinates(word["box"])) for word in line.get("words", ()))
                    lines.append(OCRLine(line["text"], *coordinates(line["box"]), words))
        except (OSError, RuntimeError, ValueError, KeyError):
            self.close()
            raise
        return lines

    def close(self):
        process = self.process
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdin.close()
            process.stdout.close()
            self.process = None
