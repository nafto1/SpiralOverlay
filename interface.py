import ctypes
import math
import re
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, simpledialog, ttk

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageOps, ImageTk

from appearance import PAPER, PAPER_ACCENT, PAPER_HIGHLIGHT, PAPER_INK, PAPER_MUTED, PAPER_RULE, PAPER_SELECTION, skin
from battle_plan import battle_steps
from chrome import OverlayPlacement, set_window_corners
from vision import USER32, overlay_handle, place_overlay


SCHOOL_COLORS = {
    "balance": "#E8BC8C", "death": "#C0B0D4", "fire": "#FF8660", "ice": "#81CFFF",
    "life": "#A4D888", "myth": "#F9D867", "storm": "#FFC76A", "shadow": "#CB9EEF",
    "sun": "#FFE28E", "moon": "#ACBDF7", "star": "#E8BAFA",
}
STAT_SCHOOL = re.compile(r"\[?\b(all schools|universal|" + "|".join(SCHOOL_COLORS) + r")\b\]?", re.IGNORECASE)
STAT_PERCENT = re.compile(r"([+−-]?\d+(?:[.,]\d+)?\s*%)\s*(?:to\s+)?", re.IGNORECASE)
STAT_SEPARATOR = re.compile(r"\s*[·•;]\s*|(?<!\d),\s*(?=[+−-]?\d)")
GAME_ICON_FOLDER = Path(__file__).with_name("game_icons")
GAME_ICONS = {path.stem.replace("_", " "): path for path in GAME_ICON_FOLDER.glob("*.webp")}
CHEAT_TAG = re.compile(r"\[([^\[\]\n]+)\]")
CHEAT_ICON_ALIASES = {"healing": "heal", "positive aura": "aura", "negative aura": "harmful aura",
                      "late": "round", "duration": "round", "shadow form": "shadow self",
                      "all friends (squared)": "all friends", "all enemies (squared)": "all enemies",
                      "self": "caster", "regular pip": "pip", "pips": "pip", "rounds": "round",
                      "universal": "spiral", "all schools": "spiral", "aura negative": "harmful aura",
                      "mutate": "mutation", "plant protection": "insect fighting"}
BATTLE_STAT_ICONS = {
    "HP": "health", "Resist": "resist", "Incoming boost": "incoming", "Outgoing boost": "damage",
    "Mastery": "power pip", "Accuracy": "accuracy", "Critical rating": "critical", "Block rating": "block",
    "Pierce": "pierce", "Pip conversion": "pip conversion", "Power pip chance": "power pip chance",
    "Shadow rating": "shadow rating", "Max shadow pips": "shadow pip", "Starting pips": "pip",
    "Archmastery": "archmastery",
}


def configure_theme(root):
    root.configure(bg=skin.bg)
    style = ttk.Style(root)
    theme = f"spiral-{skin.key}"
    if theme in style.theme_names():
        style.theme_use(theme)
        return
    style.theme_create(theme, parent="clam")
    style.theme_use(theme)
    if not hasattr(root, "theme_images"):
        root.theme_images = {}
    references = root.theme_images[theme] = []
    style.configure(".", background=skin.bg, foreground=skin.text, font=(skin.font, 10))
    style.configure("TFrame", background=skin.bg)
    style.configure("Bar.TFrame", background=skin.panel)
    style.configure("Panel.TFrame", background=skin.panel)
    style.configure("Paper.TFrame", background=PAPER)
    style.configure("TLabel", background=skin.bg, foreground=skin.text)
    style.configure("Panel.TLabel", background=skin.panel, foreground=skin.text)
    style.configure("Muted.TLabel", foreground=skin.muted)
    style.configure("PanelMuted.TLabel", background=skin.panel, foreground=skin.muted)
    style.configure("Brand.TLabel", background=skin.panel, font=(skin.display_font, 16, "bold"))
    style.configure("WindowBrand.TLabel", background=skin.panel, font=(skin.display_font, 23, "bold"))
    style.configure("BrandDetail.TLabel", background=skin.panel, foreground=skin.muted, font=(skin.font, 10))
    style.configure("Section.TLabel", background=skin.panel, font=(skin.display_font, 20, "bold"))
    style.configure("Results.TLabel", background=skin.panel, foreground=skin.muted, font=(skin.font, 12, "bold"))
    standard_button = style.layout("TButton")
    for name, fill, border, hover, pressed, foreground in (
        ("TButton", skin.field, skin.border, skin.raised, skin.panel, skin.text),
        ("Primary.TButton", skin.accent, skin.accent, skin.accent, skin.muted, skin.ink),
        ("Sync.TButton", skin.panel, skin.accent, skin.selection, skin.raised, skin.text),
        ("Game.TButton", skin.selection, skin.accent, skin.raised, skin.selection, skin.text),
        ("Link.TButton", skin.panel, skin.panel, skin.raised, skin.field, skin.muted),
        ("PaperPrimary.TButton", skin.accent, PAPER_ACCENT, "#85DFC7", PAPER_SELECTION, PAPER_INK),
        ("PaperLink.TButton", PAPER, PAPER, PAPER_HIGHLIGHT, PAPER_SELECTION, PAPER_ACCENT),
    ):
        images = []
        paper = name.startswith("Paper")
        field, edge, focus = (PAPER_HIGHLIGHT, PAPER_RULE, PAPER_ACCENT) if paper else (
            skin.field, skin.border, skin.accent)
        for state_fill, outline in ((fill, border), (field, edge), (pressed, border),
                                    (hover, border), (fill, focus)):
            icon = Image.new("RGB", (24, 24), PAPER if paper else skin.panel)
            ImageDraw.Draw(icon).rounded_rectangle((0, 0, 23, 23), radius=7, fill=state_fill,
                                                   outline=outline, width=1)
            images.append(ImageTk.PhotoImage(icon, master=root))
        references.extend(images)
        normal, disabled, down, over, focused = images
        element = name.replace(".TButton", "") + ".surface"
        style.element_create(element, "image", normal, ("disabled", disabled), ("pressed", down),
                             ("focus", focused), ("active", over), border=8, padding=0, sticky="nsew")
        style.layout(name, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
        ]})])
        style.configure(name, padding=(12, 8), foreground=foreground, font=(skin.font, 11))
        style.map(name, foreground=[("disabled", PAPER_MUTED if paper else skin.muted)])
    style.configure("Primary.TButton", padding=(16, 10), font=(skin.font, 11, "bold"))
    style.configure("PaperPrimary.TButton", padding=(16, 10), font=(skin.font, 11, "bold"))
    for name, source in (("Navigation.TButton", "TButton"), ("NavigationActive.TButton", "Game.TButton")):
        style.layout(name, style.layout(source))
        style.configure(name, padding=(15, 10), foreground=skin.text, font=(skin.display_font, 14, "bold"))
    for name, hover in (("Window.TButton", skin.raised), ("Close.TButton", "#8E393F")):
        style.layout(name, standard_button)
        style.configure(name, padding=(3, 5), font=(skin.font, 15), background=skin.panel,
                        borderwidth=0, bordercolor=skin.panel, darkcolor=skin.panel, lightcolor=skin.panel, relief="flat")
        style.map(name, background=[("active", hover), ("pressed", skin.bg)])
    style.configure("TEntry", padding=(9, 8), fieldbackground=skin.field, foreground=skin.text,
                    insertcolor=skin.accent, bordercolor=skin.border, lightcolor=skin.field, darkcolor=skin.field)
    style.map("TEntry", bordercolor=[("focus", skin.accent)])
    style.configure("Overlay.Horizontal.TScale", background=skin.accent, troughcolor=skin.raised,
                    bordercolor=skin.border, lightcolor=skin.accent, darkcolor=skin.accent, sliderlength=19, gripcount=0)
    style.map("Overlay.Horizontal.TScale", background=[("active", skin.text)])
    style.configure("TCheckbutton", background=skin.panel, foreground=skin.text, padding=(2, 7),
                    focuscolor=skin.accent)
    style.map("TCheckbutton", background=[("active", skin.panel)])
    toggle_images = []
    for enabled in (False, True):
        icon = Image.new("RGBA", (43, 20))
        draw = ImageDraw.Draw(icon)
        draw.rounded_rectangle((0, 1, 33, 18), radius=8, fill=skin.accent if enabled else skin.raised,
                               outline=skin.accent if enabled else skin.border)
        left = 18 if enabled else 4
        draw.ellipse((left, 4, left + 11, 15), fill=skin.ink if enabled else skin.muted)
        toggle_images.append(ImageTk.PhotoImage(icon, master=root))
    off, on = toggle_images
    references.extend(toggle_images)
    style.element_create("Spiral.toggle", "image", off, ("selected", on))
    style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("Spiral.toggle", {"side": "left"}),
        ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
            ("Checkbutton.label", {"sticky": "nswe"}),
        ]}),
    ]})])
    style.configure("Vertical.TScrollbar", background=skin.border, troughcolor=skin.panel,
                    bordercolor=skin.panel, lightcolor=skin.border, darkcolor=skin.border, arrowsize=7)
    style.map("Vertical.TScrollbar", background=[("active", skin.muted)])
    style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.thumb", {"expand": True, "sticky": "nswe"}),
    ]})])
    style.configure("Paper.Vertical.TScrollbar", background=PAPER_RULE, troughcolor=PAPER,
                    bordercolor=PAPER, lightcolor=PAPER_RULE, darkcolor=PAPER_RULE)
    style.map("Paper.Vertical.TScrollbar", background=[("active", PAPER_ACCENT)])


def attach_scrollbar(parent, widget, row, column, *, style="Vertical.TScrollbar", **spacing):
    scrollbar = ttk.Scrollbar(parent, orient="vertical", command=widget.yview, style=style)
    scrollbar.grid(row=row, column=column, sticky="ns", **spacing)

    def update(first, last):
        scrollbar.set(first, last)
        if not widget.winfo_manager() or float(first) == 0 and float(last) == 1:
            scrollbar.grid_remove()
        else:
            scrollbar.grid()

    widget.configure(yscrollcommand=update)
    return scrollbar


def dark_title_bar(window):
    window.update_idletasks()
    hwnd = USER32.GetAncestor(window.winfo_id(), 2)
    enabled = ctypes.c_int(1)
    dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
    dwm.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint)
    for attribute in (20, 19):
        if dwm(hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled)) == 0:
            break


def spiral_image(size):
    size = max(4, size)
    canvas_size = size * 4
    unit = canvas_size / 100
    mark = Image.new("RGBA", (canvas_size, canvas_size))
    draw = ImageDraw.Draw(mark)
    blue = skin.key == "graphite"
    base, bright = ((76, 125, 234), (193, 240, 252)) if blue else ((223, 117, 39), (255, 226, 139))
    center_x, center_y = 46 if blue else 50, 53 if blue else 50
    previous = None
    for piece in range(141):
        progress = piece / 140
        radius = (34 if blue else 25) * (1 - progress) + 2.5 * progress
        angle = 2.35 + (8.25 if blue else 8.6) * progress
        x = (center_x + radius * math.cos(angle)) * unit
        y = (center_y + radius * math.sin(angle)) * unit
        color = tuple(round(start + (end - start) * progress) for start, end in zip(base, bright))
        stroke = max(1, round(((10 if blue else 6) - 3.2 * progress) * unit))
        if previous:
            draw.line((*previous, x, y), fill=color, width=stroke)
        dot = (stroke - 1) / 2
        draw.ellipse((x - dot, y - dot, x + dot, y + dot), fill=color)
        previous = x, y
    if not blue:
        draw.ellipse(tuple(round(value * unit) for value in (20, 20, 80, 80)),
                     outline=bright, width=max(2, round(2.6 * unit)))
    stars = ((78, 23, 15),) if blue else ((50, 11, 9), (50, 89, 8), (11, 50, 9), (89, 50, 9))
    for x, y, radius in stars:
        inner = radius * .27
        pattern = ((-radius, 0), (-inner, -inner), (0, -radius), (inner, -inner),
                   (radius, 0), (inner, inner), (0, radius), (-inner, inner))
        draw.polygon([((x + dx) * unit, (y + dy) * unit) for dx, dy in pattern], fill=bright)
    glow = mark.filter(ImageFilter.GaussianBlur(canvas_size / 36))
    return Image.alpha_composite(glow, mark).resize((size, size), Image.Resampling.LANCZOS)


def add_logo(parent, size=44):
    icon = tk.Canvas(parent, width=size, height=size, bg=skin.panel, highlightthickness=0)
    icon.logo = ImageTk.PhotoImage(spiral_image(size - 2), master=icon)
    icon.create_image(size / 2, size / 2, image=icon.logo)
    icon.pack(side="left", padx=(4, 12))
    return icon


def navigation_photo(master, name, size):
    image = Image.new("RGBA", (60, 60))
    draw = ImageDraw.Draw(image)
    if name == "creatures":
        for bounds in ((8, 17, 19, 33), (20, 8, 31, 27), (33, 8, 44, 27), (46, 17, 57, 33)):
            draw.ellipse(bounds, fill=skin.text)
        draw.rounded_rectangle((15, 30, 50, 53), radius=12, fill=skin.text)
    else:
        draw.rounded_rectangle((13, 9, 50, 50), radius=5, outline=skin.text, width=4)
        draw.line((22, 22, 40, 22), fill=skin.text, width=3)
        draw.line((22, 30, 40, 30), fill=skin.text, width=3)
        draw.line((22, 38, 35, 38), fill=skin.text, width=3)
        draw.arc((4, 35, 20, 50), start=80, end=280, fill=skin.text, width=4)
    photo = ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS), master=master)
    if not hasattr(master, "navigation_images"):
        master.navigation_images = []
    master.navigation_images.append(photo)
    return photo


def rounded(canvas, x0, y0, x1, y1, radius=8, **style):
    radius = min(radius, (x1 - x0) / 2, (y1 - y0) / 2)
    points = []
    for cx, cy, start in ((x0+radius, y0+radius, 180), (x1-radius, y0+radius, 270),
                          (x1-radius, y1-radius, 0), (x0+radius, y1-radius, 90)):
        for angle in range(start, start + 91, 15):
            theta = math.radians(angle)
            points.extend((cx + radius * math.cos(theta), cy + radius * math.sin(theta)))
    return canvas.create_polygon(points, **style)


def surface(canvas, x, y, width, height, top, bottom, border, radius=9, stroke=1, tags=()):
    if width < 3 or height < 3:
        return
    size = (canvas.winfo_width(), canvas.winfo_height())
    if getattr(canvas, "surface_size", None) != size:
        canvas.surface_size = size
        canvas.surface_images = {}
    key = (width, height, top, bottom, border, radius, stroke)
    if key not in canvas.surface_images:
        scale = 3
        w, h = width * scale, height * scale
        a, b = ImageColor.getrgb(top), ImageColor.getrgb(bottom)
        strip = Image.new("RGB", (1, h))
        strip.putdata([tuple(round(m + (n - m) * y / (h - 1)) for m, n in zip(a, b)) for y in range(h)])
        bitmap = strip.resize((w, h)).convert("RGBA")
        mask = Image.new("L", (w, h))
        shape = (1, 1, w - 2, h - 2)
        ImageDraw.Draw(mask).rounded_rectangle(shape, radius=radius * scale, fill=255)
        bitmap.putalpha(mask)
        ImageDraw.Draw(bitmap).rounded_rectangle(shape, radius=radius * scale, outline=border,
                                                 width=round(stroke * scale))
        canvas.surface_images[key] = ImageTk.PhotoImage(
            bitmap.resize((width, height), Image.Resampling.LANCZOS), master=canvas)
    return canvas.create_image(x, y, anchor="nw", image=canvas.surface_images[key], tags=tags)


GLYPHS = {
    "storm": ((3, 14, 3, 11, 6, 9, 9, 9, 11, 5, 16, 5, 19, 9, 22, 9, 24, 12, 23, 15, 16, 15),
              (12, 13, 9, 19, 14, 19, 10, 25)),
    "fire": ((13, 2, 16, 8, 15, 13, 20, 10, 23, 15, 22, 21, 18, 24, 10, 24, 5, 21, 4, 16,
              7, 12, 9, 16, 10, 10, 13, 2), (13, 17, 16, 20, 14, 24)),
    "ice": ((13, 2, 13, 24), (3, 7, 23, 19), (3, 19, 23, 7), (9, 5, 13, 9, 17, 5),
            (9, 21, 13, 17, 17, 21), (4, 11, 8, 10, 8, 6), (18, 20, 18, 16, 22, 15)),
    "hp": ((13, 23, 4, 15, 2, 10, 5, 6, 9, 6, 13, 10, 17, 6, 21, 6, 24, 10, 22, 15, 13, 23),),
    "resist": ((13, 3, 22, 7, 21, 16, 19, 20, 13, 24, 7, 20, 5, 16, 4, 7, 13, 3),),
    "boost": ((4, 13, 13, 4, 22, 13), (4, 22, 13, 13, 22, 22)),
    "balance": ((13, 3, 13, 23), (8, 23, 18, 23), (4, 8, 22, 8),
                (6, 8, 2, 17, 10, 17, 6, 8), (20, 8, 16, 17, 24, 17, 20, 8)),
    "myth": ((2, 13, 7, 8, 13, 6, 19, 8, 24, 13, 19, 18, 13, 20, 7, 18, 2, 13),
             (13, 9, 17, 13, 13, 17, 9, 13, 13, 9), (13, 2, 13, 4), (13, 22, 13, 24)),
    "life": ((4, 22, 9, 16, 16, 10), (8, 17, 5, 12, 7, 7, 13, 4, 23, 3, 21, 13, 17, 19, 11, 20, 8, 17)),
    "death": ((7, 19, 7, 15, 4, 11, 5, 7, 9, 4, 17, 4, 21, 7, 22, 11, 19, 15, 19, 19,
               16, 19, 16, 22, 10, 22, 10, 19, 7, 19), (8, 10, 10, 12), (18, 10, 16, 12),
              (13, 14, 12, 16, 14, 16, 13, 14)),
    "sun": ((13, 7, 17, 9, 19, 13, 17, 17, 13, 19, 9, 17, 7, 13, 9, 9, 13, 7),
            (13, 1, 13, 4), (13, 22, 13, 25), (1, 13, 4, 13), (22, 13, 25, 13),
            (4, 4, 6, 6), (20, 20, 22, 22), (4, 22, 6, 20), (20, 6, 22, 4)),
    "moon": ((16, 3, 10, 5, 6, 10, 6, 16, 10, 21, 16, 23, 21, 20,
              15, 18, 12, 13, 12, 8, 16, 3),),
    "star": ((13, 2, 16, 10, 24, 10, 18, 16, 20, 24, 13, 20, 6, 24,
              8, 16, 2, 10, 10, 10, 13, 2),),
    "shadow": ((13, 2, 7, 6, 4, 13, 7, 20, 13, 24, 19, 20, 22, 13,
                19, 6, 13, 2), (13, 7, 16, 12, 19, 13, 16, 14, 13, 19, 10, 14, 7, 13, 10, 12, 13, 7)),
    "generic": ((13, 2, 23, 13, 13, 24, 3, 13, 13, 2),),
    "pin": ((8, 4, 18, 4, 16, 7, 16, 13, 20, 17, 6, 17, 10, 13, 10, 7, 8, 4),
            (13, 17, 13, 24)),
}


def school_key(value):
    return next((word for word in re.findall(r"[a-z]+", value.casefold()) if word in SCHOOL_COLORS), "generic")


def glyph_photo(master, icon, size, color):
    if not hasattr(master, "glyph_images"):
        master.glyph_images = {}
    key = (icon, size, color)
    if key not in master.glyph_images:
        if source := GAME_ICONS.get(icon):
            with Image.open(source) as asset:
                image = ImageOps.pad(asset.convert("RGBA"), (size, size), method=Image.Resampling.LANCZOS)
            master.glyph_images[key] = ImageTk.PhotoImage(image, master=master)
            return master.glyph_images[key]
        sample = size * 4
        image = Image.new("RGBA", (sample, sample))
        draw = ImageDraw.Draw(image)
        stroke = max(4, round(sample / 12))
        for path in GLYPHS.get(icon, GLYPHS["generic"]):
            points = [(round(path[i] * sample / 26), round(path[i + 1] * sample / 26))
                      for i in range(0, len(path), 2)]
            draw.line(points, fill=color, width=stroke, joint="curve")
            for x, y in (points[0], points[-1]):
                r = stroke // 2
                draw.ellipse((x-r, y-r, x+r, y+r), fill=color)
        master.glyph_images[key] = ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS),
                                                       master=master)
    return master.glyph_images[key]


def draw_glyph(canvas, icon, x, y, size, color):
    return canvas.create_image(x, y, image=glyph_photo(canvas, icon, size, color), anchor="nw")


def stat_segments(value):
    start = 0
    for match in STAT_SCHOOL.finditer(value):
        if match.start() > start:
            yield value[start:match.start()], None
        school = match[1].casefold()
        yield "", "spiral" if school in ("all schools", "universal") else school
        start = match.end()
    if start < len(value):
        yield value[start:], None


def stat_label_icon(label):
    icon = BATTLE_STAT_ICONS.get(label)
    return icon if icon in GAME_ICONS else None


def combat_stat_segments(label, value):
    if icon := stat_label_icon(label):
        yield "", icon
    if label == "HP":
        yield f"{value} HP", None
    else:
        yield label + "  ", None
        yield from stat_segments(value)


def school_stat_entries(value):
    entries = []
    for part in STAT_SEPARATOR.split(value.strip()):
        part = part.strip()
        amount = STAT_PERCENT.match(part)
        if not amount:
            return ()
        schools = part[amount.end():]
        remainder = STAT_SCHOOL.sub("", schools)
        if not schools or re.sub(r"\band\b|[\s,&/]+", "", remainder, flags=re.IGNORECASE):
            return ()
        for school in STAT_SCHOOL.finditer(schools):
            key = school[1].casefold()
            icon = "spiral" if key in ("all schools", "universal") else key
            entries.append((icon, amount[1].replace(" ", "")))
    return tuple(entries)


def insert_stat(widget, value, tag):
    for text, school in stat_segments(value):
        if school:
            widget.image_create("end", image=glyph_photo(widget, school, 17, SCHOOL_COLORS.get(school, skin.accent)),
                                align="center", padx=1)
        else:
            widget.insert("end", text, tag)
    widget.insert("end", "\n", tag)


def cheat_segments(value):
    start = 0
    for match in CHEAT_TAG.finditer(value):
        tag = match[1].strip().casefold()
        icon = CHEAT_ICON_ALIASES.get(tag, tag)
        if icon not in GAME_ICONS:
            continue
        if match.start() > start:
            yield value[start:match.start()], None
        yield "", icon
        start = match.end()
    if start < len(value):
        yield value[start:], None


def insert_cheat(widget, value):
    for text, icon in cheat_segments(value):
        if icon:
            widget.image_create("end", image=glyph_photo(widget, icon, 18, skin.accent), align="center", padx=1)
        else:
            widget.insert("end", text, "cheat")
    widget.insert("end", "\n", "cheat")


def draw_stat(canvas, value, x, y, width, font_style, icon_size, max_lines, height_limit=None, *, color=None):
    return draw_inline(canvas, stat_segments(value), x, y, width, font_style, icon_size, max_lines,
                       height_limit, color=color)


def draw_inline(canvas, segments, x, y, width, font_style, icon_size, max_lines, height_limit=None, *, color=None):
    font = canvas_font(canvas, font_style)
    line_height = max(font.metrics("linespace"), icon_size) + 1
    if height_limit is not None:
        max_lines = max(1, min(max_lines, (height_limit - y) // line_height))
    rows = [[]]
    offset = 0
    truncated = False
    for text, school in segments:
        tokens = [("", school)] if school else [(word, None) for word in re.findall(r"\n|[^\S\n]+|\S+", text)]
        for word, icon in tokens:
            if word == "\n":
                if len(rows) == max_lines:
                    truncated = True
                    break
                offset = 0
                rows.append([])
                continue
            size = icon_size + 2 if icon else font.measure(word)
            if not icon and word.isspace():
                offset = min(width, offset + size) if offset else 0
                continue
            if offset and offset + size > width:
                if len(rows) == max_lines:
                    truncated = True
                    break
                offset = 0
                rows.append([])
            if size > width:
                truncated = True
                break
            rows[-1].append((offset, size, word, icon))
            offset += size
        if truncated:
            break
    if truncated:
        last = rows[-1]
        ellipsis = font.measure("…")
        while last and last[-1][0] + last[-1][1] + ellipsis > width:
            last.pop()
        end = last[-1][0] + last[-1][1] if last else 0
        last.append((end, ellipsis, "…", None))
    for number, row in enumerate(rows):
        top = y + number * line_height
        for offset, _, word, icon in row:
            if icon:
                draw_glyph(canvas, icon, x + offset + 1, top + (line_height - icon_size) // 2,
                           icon_size, SCHOOL_COLORS.get(icon, skin.accent))
            else:
                canvas.create_text(x + offset, top, text=word, anchor="nw", fill=color or skin.text, font=font)
    return y + len(rows) * line_height


def canvas_font(canvas, font_style):
    if not hasattr(canvas, "stat_fonts"):
        canvas.stat_fonts = {}
    if font_style not in canvas.stat_fonts:
        family, size, weight = font_style
        canvas.stat_fonts[font_style] = tkfont.Font(root=canvas, family=family, size=size, weight=weight)
    return canvas.stat_fonts[font_style]


def draw_school_stat_chips(canvas, entries, x, y, width, font, icon_size, scale):
    gap = max(3, round(6 * scale))
    inset = max(4, round(6 * scale))
    height = max(font.metrics("linespace"), icon_size) + 2 * max(2, round(3 * scale))
    offset = 0
    for icon, amount in entries:
        chip_width = 2 * inset + icon_size + gap + font.measure(amount)
        if offset and offset + chip_width > width:
            y += height + gap
            offset = 0
        left = x + offset
        rounded(canvas, left, y, left + chip_width, y + height, radius=round(5 * scale),
                fill=skin.raised, outline=skin.border, tags="school_stat_chip")
        draw_glyph(canvas, icon, left + inset, y + (height - icon_size) // 2, icon_size,
                   SCHOOL_COLORS.get(icon, skin.accent))
        canvas.create_text(left + inset + icon_size + gap, y + height / 2, text=amount,
                           font=font, fill=skin.text, anchor="w", tags="school_stat_value")
        offset += chip_width + gap
    return y + height


def draw_combat_summary(canvas, stats, x, y, width, scale):
    if not stats:
        return y
    y += round(8 * scale)
    top = y
    inset = max(5, round(10 * scale))
    spacing = max(4, round(7 * scale))
    icon_size = max(10, round(15 * scale))
    label_font = canvas_font(canvas, (skin.font, -max(9, round(11 * scale)), "bold"))
    value_style = (skin.font, -max(10, round(13 * scale)), "bold")
    value_font = canvas_font(canvas, value_style)
    labels = {"HP": "Health", "Outgoing boost": "Outgoing damage"}
    label_width = max(label_font.measure(labels.get(label, label)) for label, _ in stats)
    content_width = width - 2 * inset
    column = icon_size + 2 * spacing + label_width + inset
    stacked = content_width - column < round(95 * scale)
    first = None
    for label, value in stats:
        if first is not None:
            canvas.create_line(x + inset, y, x + width - inset, y, fill=skin.border)
        y += spacing
        icon = stat_label_icon(label)
        icon_item = draw_glyph(canvas, icon, x + inset, y, icon_size, skin.accent) if icon else None
        title = canvas.create_text(x + inset + icon_size + spacing, y, text=labels.get(label, label),
                                   font=label_font, fill=skin.muted, anchor="nw",
                                   width=max(1, content_width - icon_size - spacing), tags="combat_stat_label")
        if first is None:
            first = icon_item or title
        label_bottom = max(y + icon_size, canvas.bbox(title)[3])
        if stacked:
            value_x = x + inset
            value_y = label_bottom + max(2, spacing // 2)
        else:
            value_x = x + inset + column
            value_y = y
        value_width = x + width - inset - value_x
        entries = school_stat_entries(value)
        chip_padding = 2 * max(4, round(6 * scale)) + max(3, round(6 * scale))
        if entries and max(value_font.measure(amount) for _, amount in entries) + icon_size + chip_padding <= value_width:
            value_bottom = draw_school_stat_chips(canvas, entries, value_x, value_y, value_width,
                                                  value_font, icon_size, scale)
        else:
            value_bottom = draw_stat(canvas, value, value_x, value_y, value_width,
                                     value_style, icon_size, len(value) + 1)
        y = max(label_bottom, value_bottom) + spacing
    tile = rounded(canvas, x, top, x + width, y, radius=max(5, round(8 * scale)),
                   fill=skin.field, outline=skin.border, tags="combat_summary")
    canvas.tag_lower(tile, first)
    return y


class RoundedPanel(tk.Canvas):
    def __init__(self, parent, *, paper=False):
        super().__init__(parent, bg=skin.bg, highlightthickness=0, width=1, height=1)
        self.fill, self.outline = (PAPER, PAPER_RULE) if paper else (skin.panel, skin.border)
        self.content = tk.Frame(self, bg=self.fill)
        self.inset = self.create_window(2, 2, anchor="nw", window=self.content)
        self.edge = None
        self.bind("<Configure>", self.fit)

    def fit(self, event):
        self.itemconfigure(self.inset, width=max(1, event.width - 4), height=max(1, event.height - 4))
        if self.edge:
            self.delete(self.edge)
        self.edge = rounded(self, 1, 1, event.width - 1, event.height - 1, fill=self.fill, outline=self.outline)
        self.tag_lower(self.edge)


class ModePicker(ttk.Button):
    def __init__(self, parent, root, automatic, on_change):
        super().__init__(parent, command=self.toggle, style="Sync.TButton", width=14)
        self.root = root
        self.automatic = automatic
        self.on_change = on_change
        self.popup = RoundedPanel(root)
        self.options = {}
        for value, label in ((True, "OCR"), (False, "Manual")):
            button = ttk.Button(self.popup.content, text=label, command=lambda value=value: self.choose(value))
            button.pack(fill="x", padx=6, pady=(4, 0))
            button.bind("<Escape>", self.cancel)
            self.options[value] = button
        self.bind("<Escape>", self.cancel)
        self.refresh()

    def refresh(self):
        automatic = self.automatic.get()
        self.configure(text="OCR  ▾" if automatic else "Manual  ▾")
        for value, button in self.options.items():
            button.configure(style="Game.TButton" if value == automatic else "TButton")

    def toggle(self):
        if self.popup.winfo_manager():
            self.cancel()
            return
        self.refresh()
        self.popup.update_idletasks()
        width = self.popup.content.winfo_reqwidth() + 4
        height = self.popup.content.winfo_reqheight() + 8
        x = self.winfo_rootx() - self.root.winfo_rootx()
        y = self.winfo_rooty() - self.root.winfo_rooty() - 7
        self.popup.place(x=max(0, min(x, self.root.winfo_width() - width)), y=y, anchor="sw",
                         width=width, height=height)
        self.popup.tk.call("raise", self.popup._w)
        self.options[self.automatic.get()].focus_set()

    def choose(self, automatic):
        self.cancel()
        if self.automatic.get() != automatic:
            self.automatic.set(automatic)
            self.refresh()
            self.on_change()

    def cancel(self, _=None):
        if self.popup.winfo_manager():
            self.popup.place_forget()
            self.focus_set()
        return "break"

    def dismiss_on_click(self, event):
        if self.popup.winfo_manager() and event.widget != self:
            pathname = str(event.widget)
            if pathname != str(self.popup) and not pathname.startswith(str(self.popup) + "."):
                self.popup.place_forget()


class SearchBox(tk.Canvas):
    def __init__(self, parent, query, *, placeholder="Search by name", paper=False, text_font=None):
        super().__init__(parent, height=42, width=1, bg=PAPER if paper else skin.panel, highlightthickness=0)
        self.fill = "#F9EDD0" if paper else skin.field
        self.muted = PAPER_MUTED if paper else skin.muted
        self.outline = PAPER_RULE if paper else skin.border
        self.query = query
        text_font = text_font if text_font is not None else (skin.font, 12)
        self.entry = tk.Entry(self, textvariable=query, bg=self.fill, fg=PAPER_INK if paper else skin.text, font=text_font,
                              insertbackground=skin.accent, relief="flat", bd=0, highlightthickness=0)
        self.window = self.create_window(40, 21, anchor="w", window=self.entry)
        self.hint = tk.Label(self, text=placeholder, bg=self.fill, fg=self.muted, font=text_font, bd=0)
        self.hint.bind("<Button-1>", lambda _: self.entry.focus_set())
        self.bind("<Button-1>", lambda _: self.entry.focus_set())
        self.bind("<Configure>", lambda _: self.draw())
        self.entry.bind("<FocusIn>", lambda _: self.draw())
        self.entry.bind("<FocusOut>", lambda _: self.draw())
        self.query_trace = query.trace_add("write", lambda *_: self.draw())
        self.bind("<Destroy>", self.unbind_query)

    def unbind_query(self, event):
        if event.widget is self:
            self.query.trace_remove("write", self.query_trace)

    def draw(self):
        width = self.winfo_width()
        if width < 50:
            return
        self.delete("shape")
        focused = self.focus_get() == self.entry
        outline = skin.accent if focused else self.outline
        surface(self, 1, 1, width - 2, 40, self.fill, self.fill, outline, radius=8, stroke=1.3, tags="shape")
        self.create_oval(14, 12, 27, 25, outline=self.muted, width=2, tags="shape")
        self.create_line(25, 23, 31, 29, fill=self.muted, width=2, capstyle="round", tags="shape")
        self.tag_lower("shape")
        self.itemconfigure(self.window, width=width - 52)
        if not focused and not self.query.get():
            self.hint.place(x=40, y=21, anchor="w")
        else:
            self.hint.place_forget()


class BossList(tk.Canvas):
    def __init__(self, parent, *, open_rows=False):
        super().__init__(parent, bg=skin.panel, highlightthickness=0, width=1, height=100, takefocus=True)
        self.rows = ()
        self.selected = None
        self.hovered = None
        self.backgrounds = {}
        self.draw_width = 0
        self.scroll_job = None
        self.scroll_target = 0
        self.accent_job = None
        self.accent = None
        self.simple_rows = skin.key == "graphite" and not open_rows
        self.row_height = 55 if self.simple_rows else 67
        self.open_rows = open_rows
        self.row_font = tkfont.Font(root=self, family=skin.font, size=12, weight="bold")
        self.meta_font = tkfont.Font(root=self, family=skin.font, size=10)
        self.bind("<Configure>", lambda event: self.draw() if event.width != self.draw_width else None)
        self.bind("<Button-1>", self.click)
        self.bind("<Motion>", self.hover)
        self.bind("<Leave>", self.hover)
        self.bind("<MouseWheel>", self.wheel)
        self.bind("<Up>", lambda _: self.move(-1))
        self.bind("<Down>", lambda _: self.move(1))
        self.bind("<Home>", lambda _: self.select(self.rows[0][0]) if self.rows else None)
        self.bind("<End>", lambda _: self.select(self.rows[-1][0]) if self.rows else None)
        self.configure(yscrollincrement=1)

    def show(self, rows):
        self.stop_scroll()
        previous = self.selected
        self.rows = tuple(rows)
        self.hovered = None
        if not any(index == previous for index, _ in self.rows):
            self.selected = self.rows[0][0] if self.rows else None
            self.yview_moveto(0)
        self.draw()

    def select(self, index):
        if self.selected == index:
            return
        previous = self.selected
        self.selected = index
        self.stop_scroll()
        position = next(pos for pos, row in enumerate(self.rows) if row[0] == index)
        top = position * self.row_height
        bottom = top + self.row_height
        current = self.canvasy(0)
        height = self.winfo_height()
        total = len(self.rows) * self.row_height
        if top < current:
            self.yview_moveto(top / total)
        elif bottom > current + height:
            self.yview_moveto(max(0, bottom - height) / total)
        for item in (previous, index):
            self.paint_row(item)
        self.start_accent(top)
        self.event_generate("<<BossSelected>>")

    def move(self, step):
        if self.rows:
            position = next((pos for pos, row in enumerate(self.rows) if row[0] == self.selected), 0)
            self.select(self.rows[max(0, min(len(self.rows) - 1, position + step))][0])
        return "break"

    def row_at(self, y):
        position = int(self.canvasy(y)) // self.row_height
        return self.rows[position][0] if 0 <= position < len(self.rows) else None

    def click(self, event):
        self.focus_set()
        if (index := self.row_at(event.y)) is not None:
            self.select(index)

    def hover(self, event):
        index = None if event.type == tk.EventType.Leave else self.row_at(event.y)
        if index != self.hovered:
            previous = self.hovered
            self.hovered = index
            for item in (previous, index):
                self.paint_row(item)

    def wheel(self, event):
        limit = max(0, len(self.rows) * self.row_height - self.winfo_height())
        origin = self.scroll_target if self.scroll_job is not None else self.canvasy(0)
        self.scroll_target = min(limit, max(0, origin - event.delta / 120 * self.row_height * 1.6))
        if self.scroll_job is None:
            self.scroll_step()
        return "break"

    def stop_scroll(self):
        if self.scroll_job is not None:
            self.after_cancel(self.scroll_job)
            self.scroll_job = None

    def scroll_step(self):
        total = len(self.rows) * self.row_height
        if not total:
            self.scroll_job = None
            return
        current = self.canvasy(0)
        self.scroll_target = min(self.scroll_target, max(0, total - self.winfo_height()))
        remaining = self.scroll_target - current
        done = abs(remaining) < 2
        position = self.scroll_target if done else current + remaining * .34
        self.yview_moveto(position / total)
        self.scroll_job = None if done else self.after(12, self.scroll_step)

    def stop_accent(self):
        if self.accent_job is not None:
            self.after_cancel(self.accent_job)
            self.accent_job = None
        if self.accent is not None:
            self.delete(self.accent)
            self.accent = None

    def start_accent(self, top):
        self.stop_accent()
        self.accent = self.create_line(5, top + 29, 5, top + 30, fill=skin.accent, width=2.5, capstyle="round")
        self.accent_step(top, 0)

    def accent_step(self, top, frame):
        fraction = 1 - (1 - frame / 7) ** 3
        length = 2 + 32 * fraction
        self.coords(self.accent, 5, top + 30 - length / 2, 5, top + 30 + length / 2)
        self.accent_job = self.after(15, lambda: self.accent_step(top, frame + 1)) if frame < 7 else None

    def paint_row(self, index):
        if index not in self.backgrounds:
            return
        top, old = self.backgrounds[index]
        if old is not None:
            self.delete(old)
        selected = index == self.selected
        fill = skin.selection if selected else skin.raised if index == self.hovered else skin.field
        shade = skin.selection if selected else skin.field
        background = surface(self, 1, top, self.draw_width - 2, self.row_height - 8, fill, shade,
                             skin.accent if selected else skin.border,
                             radius=10, stroke=1.7 if selected else 1)
        self.backgrounds[index] = top, background
        self.tag_lower(background)

    def draw(self):
        self.stop_accent()
        self.delete("all")
        width = self.winfo_width()
        self.draw_width = width
        self.backgrounds.clear()
        self.configure(scrollregion=(0, 0, width, len(self.rows) * self.row_height))
        if width < 66:
            return
        for position, (index, boss) in enumerate(self.rows):
            top = position * self.row_height + 2
            self.backgrounds[index] = top, None
            self.paint_row(index)
            if self.simple_rows:
                title = self.fit_text(boss.label, self.row_font, width - 40)
                self.create_text(17, top + 23, text=title, anchor="w", fill=skin.text, font=self.row_font)
                continue
            school = school_key(boss.school)
            draw_glyph(self, school, 16, top + 15, 30, SCHOOL_COLORS.get(school, skin.muted))
            text_width = width - (94 if self.open_rows else 75)
            label = self.fit_text(boss.label, self.row_font, text_width)
            role = "Boss" if boss.is_boss else "Creature"
            meta = " · ".join(part for part in (role, boss.world or boss.school) if part)
            self.create_text(60, top + 19, text=label, anchor="w", fill=skin.text, font=self.row_font)
            self.create_text(60, top + 41, text=self.fit_text(meta, self.meta_font, text_width), anchor="w",
                             fill=skin.muted, font=self.meta_font)
            if self.open_rows:
                self.create_text(width - 18, top + 30, text="›", anchor="e", fill=skin.accent, font=(skin.font, 16))

    @staticmethod
    def fit_text(text, font, width):
        if font.measure(text) <= width:
            return text
        text = text[:80]
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…" if text else ""


class StatTile(tk.Canvas):
    def __init__(self, parent, label, value, icon, *, paper=False):
        super().__init__(parent, bg=PAPER if paper else skin.panel, highlightthickness=0, width=1, height=79)
        self.label = label
        self.value = value
        self.icon = icon
        self.paper = paper
        self.bind("<Configure>", lambda _: self.draw())

    def draw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 5:
            return
        top, bottom, edge = (PAPER_HIGHLIGHT, PAPER, PAPER_RULE) if self.paper else (
            skin.raised, skin.field, skin.border)
        surface(self, 1, 1, width - 2, height - 2, top, bottom, edge, radius=10, stroke=1.25)
        icon_size = 24 if width >= 150 else 18
        draw_glyph(self, self.icon, 12, 15, icon_size, PAPER_ACCENT if self.paper else skin.accent)
        text_x = 22 + icon_size
        self.create_text(text_x, 14, anchor="nw", text=self.label, fill=PAPER_MUTED if self.paper else skin.muted,
                         font=(skin.font, 10 if width >= 145 else 8))
        size = 17 if self.label == "HP" and width > 165 else 12 if width >= 145 else 10
        draw_stat(self, self.value, text_x, 35, max(30, width - text_x - 8),
                  (skin.display_font, size, "bold"), 17 if width >= 145 else 14, 2,
                  height - 5, color=PAPER_INK if self.paper else skin.text)


class SmoothTextScroll:
    def __init__(self, widget):
        self.widget = widget
        self.job = None
        self.target = 0
        widget.bind("<MouseWheel>", self.wheel)

    def stop(self):
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None

    def wheel(self, event):
        first, last = self.widget.yview()
        visible_fraction = last - first
        origin = self.target if self.job is not None else first
        self.target = min(1 - visible_fraction, max(0, origin - event.delta / 120 * visible_fraction * .19))
        if self.job is None and visible_fraction < 1:
            self.step()
        return "break"

    def step(self):
        current, bottom = self.widget.yview()
        visible = bottom - current
        target = min(self.target, 1 - visible)
        difference = target - current
        pixel = visible / max(1, self.widget.winfo_height())
        done = abs(difference) <= pixel * 2
        self.widget.yview_moveto(target if done else current + difference * .34)
        if not done and self.widget.yview()[0] == current:
            self.widget.yview_moveto(target)
            done = True
        self.job = None if done else self.widget.after(12, self.step)


class DetailTransition:
    def __init__(self, widget, *, paper=False):
        self.widget = widget
        self.job = None
        self.colors = (PAPER_INK, PAPER_MUTED, PAPER_ACCENT) if paper else (skin.text, skin.muted, skin.accent)

    def show(self):
        self.stop()
        self.step(0)

    def stop(self):
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None

    def step(self, frame):
        amount = .45 + .55 * (1 - (1 - frame / 8) ** 3)
        background = ImageColor.getrgb(self.widget.cget("background"))
        ink, muted, accent = self.colors
        for tag, end in (("cheat", ink), ("bullet", accent), ("stat", ink), ("value", muted),
                         ("meta", muted), ("section", ink)):
            channels = ImageColor.getrgb(end)
            color = "#" + "".join(f"{round(a+(b-a)*amount):02x}" for a, b in zip(background, channels))
            self.widget.tag_configure(tag, foreground=color)
        self.job = self.widget.after(15, lambda: self.step(frame + 1)) if frame < 8 else None


class DossierHeader(tk.Canvas):
    def __init__(self, parent, *, paper=False):
        super().__init__(parent, height=245, bg=PAPER if paper else skin.panel, highlightthickness=0, bd=0)
        self.paper = paper
        self.boss = None
        self.pinned = False
        self.art = None
        self.photo = None
        self.image_layout = None
        self.portrait = None
        self.portrait_photo = None
        self.portrait_layout = None
        self.transition_job = None
        self.transition_offset = 0
        self.bind("<Configure>", lambda _: self.render())

    def show(self, boss, pinned):
        changed = (boss.name, boss.label, boss.wiki_url) if boss else None
        previous = (self.boss.name, self.boss.label, self.boss.wiki_url) if self.boss else None
        self.boss = boss
        self.pinned = pinned
        if changed != previous:
            self.portrait = None
            self.portrait_layout = None
        if self.art is None and skin.key != "graphite":
            assets = ("parchment.webp",) if self.paper else ("astral.webp", "dossier.webp")
            for asset in assets:
                try:
                    with Image.open(Path(__file__).with_name(asset)) as image:
                        if self.paper:
                            self.art = image.crop((0, 0, image.width // 2, image.height)).convert("RGB")
                        else:
                            self.art = image.copy()
                    break
                except OSError:
                    continue
        self.render()
        if changed != previous and self.winfo_width() > 2:
            self.begin_transition("heading")

    def show_portrait(self, image):
        if image is self.portrait:
            return
        self.portrait = image
        self.render()
        if image is not None:
            self.begin_transition("portrait")

    def begin_transition(self, tag):
        self.stop_transition()
        self.move(getattr(self, "transition_tag", ""), 0, -self.transition_offset)
        self.transition_tag = tag
        self.transition_offset = 0
        self.transition_step(0)

    def transition_step(self, frame):
        offset = round(9 * (1 - frame / 8) ** 3)
        self.move(self.transition_tag, 0, offset - self.transition_offset)
        self.transition_offset = offset
        self.transition_job = self.after(15, lambda: self.transition_step(frame + 1)) if frame < 8 else None

    def stop_transition(self):
        if self.transition_job is not None:
            self.after_cancel(self.transition_job)
            self.transition_job = None

    def render(self):
        self.stop_transition()
        self.transition_offset = 0
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 2 or height <= 2:
            return
        boss = self.boss
        title = boss.label if boss else "Boss details"
        school = school_key(boss.school) if boss else "generic"
        ink, muted = (PAPER_INK, PAPER_MUTED) if self.paper else (skin.text, skin.muted)
        accent = PAPER_ACCENT if self.paper else SCHOOL_COLORS.get(school, skin.accent)
        if self.art is not None:
            layout = (width, height)
            if layout != self.image_layout:
                image = ImageOps.fit(self.art, layout, Image.Resampling.BICUBIC, centering=(1, .25)).convert("RGB")
                if self.paper:
                    composite = Image.blend(Image.new("RGB", layout, PAPER), image, .32)
                else:
                    horizontal = Image.new("L", (width, 1))
                    horizontal.putdata([round(255 * max(0, min(1, (x / width - .10) / .55))) for x in range(width)])
                    vertical = Image.new("L", (1, height))
                    vertical.putdata([round(255 * max(0, min(1, (height - y - 1) / 42))) for y in range(height)])
                    mask = ImageChops.multiply(horizontal.resize((width, height)), vertical.resize((width, height)))
                    composite = Image.composite(image, Image.new("RGB", layout, skin.panel), mask)
                self.photo = ImageTk.PhotoImage(composite, master=self)
                self.image_layout = layout
            self.create_image(0, 0, image=self.photo, anchor="nw")
        limit = width - 44
        if self.portrait is not None and width > 320:
            portrait_size = min(178, round(height * .76), round(width * .31))
            left = width - portrait_size - 19
            top = (height - portrait_size) // 2
            background = surface(self, left, top, portrait_size, portrait_size, skin.raised, skin.bg,
                                 skin.border, radius=13, stroke=1.2)
            self.addtag_withtag("portrait", background)
            if self.portrait_layout != (id(self.portrait), portrait_size):
                portrait = ImageOps.contain(self.portrait, (portrait_size - 16, portrait_size - 16),
                                            Image.Resampling.LANCZOS)
                self.portrait_photo = ImageTk.PhotoImage(portrait, master=self)
                self.portrait_layout = id(self.portrait), portrait_size
            self.create_image(left + portrait_size / 2, top + portrait_size / 2,
                              image=self.portrait_photo, tags="portrait")
            limit = left - 38
        elif self.paper and boss and width >= 380:
            size = min(round(height * .60), 92)
            left, top = width - size - 24, (height - size) // 2
            self.create_oval(left, top, left + size, top + size, fill=PAPER_HIGHLIGHT, outline=PAPER_RULE, width=2)
            glyph_size = min(size - 16, 64)
            inset = (size - glyph_size) // 2
            draw_glyph(self, school, left + inset, top + inset, glyph_size, accent)
            limit = left - 37
        size = 36 if (height >= 205 or self.paper) and len(title) < 30 else 24
        if limit < 315:
            size = min(size, 22)
        title_item = self.create_text(22, height * .41, text=title, anchor="w", fill=ink,
                                      width=max(80, min(round(width * .84) - 22, limit)),
                                      font=(skin.display_font, size, "bold"), tags="heading")
        meta_y = min(height - 26, self.bbox(title_item)[3] + 8)
        if boss:
            x = 24
            if boss.world:
                world = boss.world + ("  ·  " if boss.school else "")
                item = self.create_text(x, meta_y, text=world, anchor="nw", fill=muted, font=(skin.font, 12),
                                        tags="heading")
                x = self.bbox(item)[2] + 4
            if boss.school:
                glyph = draw_glyph(self, school, x, meta_y + 3, 16, accent)
                self.addtag_withtag("heading", glyph)
                self.create_text(x + 22, meta_y, text=boss.school, anchor="nw", fill=accent, font=(skin.font, 12),
                                 tags="heading")
        if self.pinned:
            self.create_text(width - 14, 10, text="Pinned", anchor="ne", fill=accent, font=(skin.font, 9, "bold"))


def boss_stats(boss):
    return tuple((label, value) for label, value in (
        ("HP", boss.health), ("Resist", boss.resist),
        ("Incoming boost", boss.boost), ("Outgoing boost", boss.outgoing_boost),
    ) if value)


class RegionDialog(simpledialog.Dialog):
    def __init__(self, parent, region, validate, screenshot, default_region):
        self.selection = region
        self.default_region = default_region
        self.validate_region = validate
        self.screenshot = screenshot
        self.start_point = None
        super().__init__(parent, title="Scan area")

    def body(self, master):
        self.configure(bg=skin.bg)
        master.configure(bg=skin.bg, padx=12, pady=8)
        ttk.Label(master, text="Drag a rectangle around the enemies’ names.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        self.preview = tk.Canvas(master, bg=skin.field, height=290, width=640, cursor="crosshair",
                                 highlightbackground=skin.border, highlightthickness=1)
        self.preview.pack()
        self.preview.bind("<ButtonPress-1>", self.start)
        self.preview.bind("<B1-Motion>", self.move)
        self.preview.bind("<ButtonRelease-1>", self.finish)
        self.feedback = ttk.Label(master, text="", style="Muted.TLabel")
        self.feedback.pack(anchor="w", pady=(6, 0))
        self.load_preview(self.screenshot)
        self.after_idle(lambda: dark_title_bar(self))
        return self.preview

    def load_preview(self, screenshot):
        self.preview.delete("all")
        if screenshot is not None:
            width = max(320, min(780, self.parent.winfo_screenwidth() - 80))
            height = max(220, min(475, self.parent.winfo_screenheight() - 210))
            image = ImageOps.contain(screenshot, (width, height), Image.Resampling.LANCZOS)
            self.frame_width, self.frame_height = image.size
            self.photo = ImageTk.PhotoImage(image, master=self.preview)
            self.preview.create_image(0, 0, image=self.photo, anchor="nw")
        else:
            self.frame_width, self.frame_height = 640, 340
            self.preview.create_text(320, 274, text="Game window outline · load a screenshot for a live reference",
                                     fill=skin.muted, font=(skin.font, 10))
        self.preview.configure(width=self.frame_width, height=self.frame_height)
        self.draw_selection()

    def draw_selection(self):
        self.preview.delete("selection")
        left, top, right, bottom = self.selection
        x0, x1 = left * self.frame_width / 100, right * self.frame_width / 100
        y0, y1 = top * self.frame_height / 100, bottom * self.frame_height / 100
        for area in ((0, 0, self.frame_width, y0), (0, y1, self.frame_width, self.frame_height),
                     (0, y0, x0, y1), (x1, y0, self.frame_width, y1)):
            self.preview.create_rectangle(*area, fill="#0C0811", stipple="gray50", outline="", tags="selection")
        self.preview.create_rectangle(x0, y0, x1, y1, outline=skin.accent, width=2, tags="selection")
        self.feedback.configure(text=f"Scan area  ·  {right-left}% wide × {bottom-top}% tall")

    def point(self, event):
        return (max(0, min(100, round(100 * event.x / self.frame_width))),
                max(0, min(100, round(100 * event.y / self.frame_height))))

    def start(self, event):
        self.start_point = self.point(event)

    def move(self, event):
        if self.start_point is None:
            return
        x0, y0 = self.start_point
        x1, y1 = self.point(event)
        self.selection = min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
        self.draw_selection()

    def finish(self, event):
        self.move(event)
        self.start_point = None

    def reset_area(self):
        self.selection = self.default_region
        self.draw_selection()

    def choose_preview(self):
        path = filedialog.askopenfilename(parent=self, title="Select a game screenshot")
        if path:
            try:
                with Image.open(path) as source:
                    self.load_preview(source.convert("RGB"))
            except (OSError, ValueError) as error:
                messagebox.showerror("Scan area", str(error), parent=self)

    def buttonbox(self):
        actions = ttk.Frame(self, padding=(16, 0, 16, 12))
        ttk.Button(actions, text="Load screenshot", command=self.choose_preview).pack(side="left")
        ttk.Button(actions, text="Reset", command=self.reset_area).pack(side="left", padx=8)
        ttk.Button(actions, text="Save area", style="Primary.TButton", command=self.ok).pack(side="right")
        ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="right", padx=(0, 8))
        actions.pack(fill="x")
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def validate(self):
        if not self.validate_region(self.selection):
            self.feedback.configure(text="Draw an area at least 10% wide and tall.")
            return False
        self.result = self.selection
        return True


MIN_CARD_WIDTH_PERCENT = 8
MAX_CARD_WIDTH_PERCENT = 49
MIN_CARD_HEIGHT_PERCENT = 8
MAX_CARD_HEIGHT_PERCENT = 90


@dataclass(frozen=True)
class OverlayPreferences:
    scale: int = 100
    height: int = 74
    navigation: str = "scroll"
    fit_content: bool = True
    width: int | None = None

    @classmethod
    def from_config(cls, config):
        defaults = cls()
        if not isinstance(config, dict):
            return defaults
        scale = config.get("scale")
        height = config.get("height")
        navigation = config.get("navigation")
        width = config.get("width")
        return cls(scale if type(scale) is int and 75 <= scale <= 150 and scale % 5 == 0 else defaults.scale,
                   height if type(height) is int and MIN_CARD_HEIGHT_PERCENT <= height <= MAX_CARD_HEIGHT_PERCENT
                   else defaults.height,
                   navigation if navigation in ("scroll", "pages") else defaults.navigation,
                   config.get("fit_content") is not False,
                   width if type(width) is int and MIN_CARD_WIDTH_PERCENT <= width <= MAX_CARD_WIDTH_PERCENT
                   else None)


class OverlaySettings(ttk.Frame):
    def __init__(self, parent, preferences, on_change):
        super().__init__(parent, style="Bar.TFrame", padding=(14, 10, 14, 9))
        ttk.Label(self, text="Overlay settings", style="Results.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(self, text="Reset to defaults", style="Link.TButton", command=self.reset).grid(
            row=0, column=2, sticky="e", pady=(0, 5))
        self.scale = self.slider("Scale", 0, preferences.scale, 75, 150, 5)
        self.height = self.slider("Screen height", 1, preferences.height,
                                  MIN_CARD_HEIGHT_PERCENT, MAX_CARD_HEIGHT_PERCENT, 1)
        self.width = preferences.width
        self.fit_content = preferences.fit_content

        navigation = ttk.Frame(self, style="Bar.TFrame")
        navigation.grid(row=1, column=2, sticky="e")
        ttk.Label(navigation, text="Navigation", style="PanelMuted.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        self.mode = tk.StringVar(self, preferences.navigation)
        self.buttons = {}
        for column, (value, label) in enumerate((("scroll", "Smooth scroll"), ("pages", "Pages"))):
            button = ttk.Button(navigation, text=label, command=lambda value=value: self.mode.set(value))
            button.grid(row=1, column=column, sticky="ew", padx=(5 if column else 0, 0))
            self.buttons[value] = button
        ttk.Label(self, text="Drag the card's lower-left grip in game to set its width and height.",
                  style="PanelMuted.TLabel", font=(skin.font, 9)).grid(
                      row=2, column=0, columnspan=3, sticky="w", pady=(7, 0))

        def changed(*_):
            self.update_mode()
            on_change()

        self.mode.trace_add("write", changed)
        for variable in (self.scale, self.height):
            variable.trace_add("write", lambda *_: on_change())
        self.update_mode()

    def slider(self, label, column, value, start, end, step):
        frame = ttk.Frame(self, style="Bar.TFrame")
        frame.grid(row=1, column=column, sticky="ew", padx=(0, 18))
        self.columnconfigure(column, weight=1)
        frame.columnconfigure(0, weight=1)
        variable = tk.IntVar(frame, value)
        thumb = tk.DoubleVar(frame, value)
        percentage = tk.StringVar(frame, f"{value}%")

        def update_label(*_):
            value = variable.get()
            thumb.set(value)
            percentage.set(f"{value}%")

        def move(raw):
            value = start + step * round((float(raw) - start) / step)
            if value != variable.get():
                variable.set(value)

        def key_move(delta):
            variable.set(max(start, min(end, variable.get() + delta * step)))
            return "break"

        variable.trace_add("write", update_label)
        ttk.Label(frame, text=label, style="PanelMuted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(frame, textvariable=percentage, style="PanelMuted.TLabel", foreground=skin.accent).grid(
            row=0, column=1, sticky="e")
        slider = ttk.Scale(frame, from_=start, to=end, orient="horizontal", variable=thumb, length=120,
                           style="Overlay.Horizontal.TScale", command=move)
        slider.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(7, 0))
        slider.bind("<Left>", lambda _: key_move(-1))
        slider.bind("<Right>", lambda _: key_move(1))
        slider.bind("<ButtonRelease-1>", lambda _: thumb.set(variable.get()), add="+")
        return variable

    def update_mode(self):
        mode = self.mode.get()
        for value, button in self.buttons.items():
            button.configure(style="Game.TButton" if value == mode else "TButton")

    def preferences(self):
        return OverlayPreferences(self.scale.get(), self.height.get(), self.mode.get(),
                                  self.fit_content, self.width)

    def resize_card(self, width, height):
        if not self.fit_content and self.width == width and self.height.get() == height:
            return False
        self.fit_content = False
        self.width = width
        self.height.set(height)
        return True

    def reset(self):
        defaults = OverlayPreferences()
        self.fit_content = defaults.fit_content
        self.width = defaults.width
        self.scale.set(defaults.scale)
        self.height.set(defaults.height)
        self.mode.set(defaults.navigation)


def overlay_text_size(logical_width):
    if logical_width < 335:
        return 10
    return 11 if logical_width < 410 else 12


class InGameSearch:
    def __init__(self, root, on_query, on_select, on_return, on_close_card, on_hide, on_quests,
                 on_resize=None, saved_sizes=None):
        self.window = tk.Toplevel(root, bg=skin.panel)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-alpha", .99)
        self.placement = OverlayPlacement(self.move)
        self.context = None
        self.on_resize = on_resize
        self.sizes = {}
        if isinstance(saved_sizes, dict):
            for key in ("search", "quests"):
                value = saved_sizes.get(key)
                if (isinstance(value, (tuple, list)) and len(value) == 2
                        and all(type(part) in (int, float) and 0 < part <= 1 for part in value)):
                    self.sizes[key] = tuple(value)
        self.resize_start = None
        self.resize_selection = None
        self.resize_job = None
        self.resize_render_job = None
        self.text_font = tkfont.Font(self.window, family=skin.font, size=12)
        self.text_size = 12
        self.minimized = False
        self.badge_press = None
        self.badge_dragged = False
        self.on_return = on_return
        self.border = tk.Frame(self.window, bg=skin.panel, highlightthickness=1, highlightbackground=skin.border)
        self.border.pack(fill="both", expand=True)
        self.frame = ttk.Frame(self.border, style="Panel.TFrame", padding=(12, 9, 12, 11))
        self.frame.pack(fill="both", expand=True)
        self.resize_grip = tk.Label(self.border, text="◢", bg=skin.panel, fg=skin.accent,
                                    cursor="size_nw_se", font=(skin.font, 12), bd=0)
        self.resize_grip.place(relx=1, rely=1, x=-3, y=-3, anchor="se")
        self.resize_grip.bind("<ButtonPress-1>", self.start_resize)
        self.resize_grip.bind("<B1-Motion>", self.drag_resize)
        self.resize_grip.bind("<ButtonRelease-1>", self.finish_resize)
        self.badge = add_logo(self.border)
        self.badge.pack_forget()
        self.badge.configure(cursor="hand2", takefocus=True)
        self.badge.bind("<ButtonPress-1>", self.start_badge_drag)
        self.badge.bind("<B1-Motion>", self.drag_badge)
        self.badge.bind("<ButtonRelease-1>", self.finish_badge_drag)
        for key in ("<Return>", "<space>"):
            self.badge.bind(key, lambda _: self.set_minimized(False))

        title = self.title_bar = ttk.Frame(self.frame, style="Panel.TFrame")
        title.pack(fill="x")
        title.columnconfigure(1, weight=1)
        self.logo = add_logo(title, size=32)
        self.logo.pack_forget()
        self.logo.grid(row=0, column=0, padx=(0, 7))
        self.brand = ttk.Frame(title, style="Panel.TFrame")
        self.brand.grid(row=0, column=1, sticky="ew")
        self.title_name = ttk.Label(self.brand, style="Brand.TLabel")
        self.title_name.pack(anchor="w")
        self.subtitle = ttk.Label(self.brand, text="SpiralOverlay", style="BrandDetail.TLabel")
        self.placement.bind(title, self.logo, self.brand, self.title_name, self.subtitle)
        actions = ttk.Frame(title, style="Panel.TFrame")
        actions.grid(row=0, column=2, padx=(4, 0))
        self.return_button = ttk.Button(actions, text="Back to game", padding=(7, 4), command=on_return,
                                        style="Link.TButton")
        self.return_button.pack(side="left")
        self.minimize_button = self.make_minimize_button(actions)
        self.minimize_button.pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="×", width=2, padding=(6, 4), command=on_hide).pack(side="left", padx=(4, 0))
        self.header_layout = None

        query_bar = self.query_bar = ttk.Frame(self.frame, style="Panel.TFrame")
        query_bar.pack(fill="x", pady=(8, 0))
        self.close_button = ttk.Button(query_bar, text="Close card", padding=(8, 9), command=on_close_card,
                                       style="Sync.TButton")
        self.query = tk.StringVar(self.window)
        self.search = SearchBox(query_bar, self.query, placeholder="Search by creature name",
                                text_font=self.text_font)
        self.search.pack(side="left", fill="x", expand=True)
        shortcuts = self.shortcuts = ttk.Frame(self.frame, style="Panel.TFrame")
        shortcuts.pack(fill="x", pady=(6, 0))
        self.quest_button = ttk.Button(shortcuts, text="Quests", style="Sync.TButton",
                                       padding=(13, 5), command=on_quests)
        self.creatures_button = None
        if skin.key == "graphite":
            shortcuts.pack_configure(before=self.query_bar)
            self.creatures_button = ttk.Button(
                shortcuts, text="Creatures", image=navigation_photo(shortcuts, "creatures", 17),
                compound="left", padding=(9, 5), style="Game.TButton",
                command=lambda: on_quests() if self.quests_open else None,
            )
            self.creatures_button.pack(side="left", padx=(0, 7))
            self.quest_button.configure(image=navigation_photo(shortcuts, "quests", 17),
                                        compound="left", style="TButton",
                                        command=lambda: on_quests() if not self.quests_open else None)
            self.quest_button.pack(side="left")
        else:
            self.quest_button.pack(side="right")
        self.quest_host = tk.Frame(self.frame, bg=skin.panel)
        self.quest_host.pack_propagate(False)
        self.quests_open = False
        self.results_frame = ttk.Frame(self.frame, style="Panel.TFrame")
        self.results_caption = ttk.Label(self.results_frame, style="PanelMuted.TLabel")
        self.results_caption.pack(anchor="w", pady=(0, 4))
        self.result_list = BossList(self.results_frame, open_rows=True)
        self.result_list.bind("<ButtonRelease-1>", self.open_clicked)
        self.result_list.bind("<Return>", self.open_selected)

        self.results = ()
        self.status = ""
        self.hwnd = None
        self.bounds = None
        self.height = 0
        self.dirty = True
        self.on_select = on_select
        self.query.trace_add("write", lambda *_: on_query())
        for widget in (self.search, self.search.hint, self.search.entry):
            widget.bind("<Button-1>", self.focus_search, add="+")
        self.search.entry.bind("<Return>", self.open_selected)
        self.search.entry.bind("<Down>", self.focus_results)
        self.window.bind("<Escape>", lambda _: on_quests() if self.quests_open and not self.minimized else on_return())

    def make_minimize_button(self, parent):
        return ttk.Button(parent, text="\N{MINUS SIGN}", width=2, padding=(6, 4),
                          command=lambda: self.set_minimized(True))

    def set_minimized(self, minimized):
        if self.minimized == minimized:
            return
        self.stop_resize()
        self.minimized = minimized
        if minimized:
            self.resize_grip.place_forget()
            self.frame.pack_forget()
            self.badge.pack(expand=True)
        else:
            self.badge.pack_forget()
            self.frame.pack(fill="both", expand=True)
            self.resize_grip.place(relx=1, rely=1, x=-3, y=-3, anchor="se")
            self.resize_grip.lift()
            self.dirty = True
        if self.context is not None:
            self.show(*self.context)
        if minimized and self.active():
            self.on_return()

    def start_badge_drag(self, event):
        self.badge_press = event.x_root, event.y_root
        self.badge_dragged = False
        self.placement.start(event)

    def drag_badge(self, event):
        if self.badge_press is not None:
            x, y = self.badge_press
            self.badge_dragged |= max(abs(event.x_root - x), abs(event.y_root - y)) >= 4
            if self.badge_dragged:
                self.placement.drag(event)

    def finish_badge_drag(self, event):
        self.drag_badge(event)
        restore = self.badge_press is not None and not self.badge_dragged
        self.badge_press = None
        self.placement.finish()
        if restore:
            self.set_minimized(False)

    def focus_search(self, _):
        if self.hwnd is not None:
            USER32.SetForegroundWindow(self.hwnd)
            self.search.entry.focus_force()

    def show_close_card(self, visible):
        if visible:
            if not self.close_button.winfo_manager():
                self.close_button.pack(side="right", padx=(7, 0))
        else:
            self.close_button.pack_forget()

    def set_results(self, results, status=""):
        if (results, status) == (self.results, self.status):
            return
        self.results, self.status = results, status
        self.dirty = True
        self.result_list.show(results)
        self.show_results()

    def show_results(self):
        if self.quests_open or not (self.results or self.status):
            self.results_frame.pack_forget()
            return
        self.results_frame.pack(fill="x", pady=(7, 0))
        self.results_caption.configure(text=self.status or "Search results")
        if self.results:
            self.result_list.pack(fill="x")
        else:
            self.result_list.pack_forget()

    def focus_results(self, _):
        if self.results:
            self.result_list.focus_set()
        return "break"

    def open_clicked(self, event):
        if (index := self.result_list.row_at(event.y)) is not None:
            self.on_select(index)
        return "break"

    def open_selected(self, _):
        if self.result_list.selected is not None:
            self.on_select(self.result_list.selected)
        return "break"

    def active(self):
        return self.bounds is not None and USER32.GetForegroundWindow() == self.hwnd

    def set_quests_open(self, open_now):
        if self.quests_open == open_now:
            return
        self.stop_resize()
        self.quests_open = open_now
        if self.creatures_button is not None:
            self.creatures_button.configure(style="TButton" if open_now else "Game.TButton")
            self.quest_button.configure(style="Game.TButton" if open_now else "TButton")
        else:
            self.quest_button.configure(text="Close quests" if open_now else "Quests")
        if open_now:
            self.query_bar.pack_forget()
            self.quest_host.pack(fill="both", expand=True, pady=(6, 0))
        else:
            self.quest_host.pack_forget()
            if self.creatures_button is None:
                self.query_bar.pack(fill="x", pady=(8, 0), before=self.shortcuts)
            else:
                self.query_bar.pack(fill="x", pady=(8, 0), after=self.shortcuts)
        self.show_results()
        self.dirty = True
        if self.context is not None:
            self.show(*self.context)

    def layout_header(self, width, scale):
        text_size = overlay_text_size(width / scale)
        if text_size != self.text_size:
            self.text_size = text_size
            self.text_font.configure(size=text_size)
            self.title_name.configure(font=(skin.display_font, text_size + 4, "bold"))
            self.result_list.row_font.configure(size=text_size)
            caption_size = max(9, text_size - 2)
            self.result_list.meta_font.configure(size=caption_size)
            self.results_caption.configure(font=(skin.font, caption_size))
            self.result_list.draw()
            self.dirty = True
        compact = width < round(410 * scale) or self.quests_open and skin.key == "graphite"
        layout = compact, self.quests_open
        if layout == self.header_layout:
            return
        self.header_layout = layout
        self.title_name.configure(text="Quests" if self.quests_open else
                                  ("Creatures" if compact else "Find a creature"))
        if compact:
            self.return_button.configure(text="→", width=2, padding=(6, 4))
            self.subtitle.pack_forget()
        else:
            self.return_button.configure(text="Back to game", width=0, padding=(7, 4))
            self.subtitle.pack(anchor="w")
        self.search.hint.configure(text="Search by name" if compact else "Search by creature name")
        self.dirty = True

    def panel_size(self, client, scale, margin):
        left, top, right, bottom = client
        preferred_width = (462 if skin.key == "graphite" else 565) if self.quests_open else 430
        key = "quests" if self.quests_open else "search"
        size = self.sizes.get(key)
        preferred_width = round(size[0] * (right - left)) if size else round(preferred_width * scale)
        width = min(max(round(280 * scale), preferred_width), right - left - 2 * margin)
        self.layout_header(width, scale)
        if self.results:
            row_height = self.result_list.row_height
            height = min(len(self.results) * row_height, 3 * row_height, max(row_height, (bottom - top) // 3))
            if height != int(self.result_list.cget("height")):
                self.result_list.configure(height=height)
                self.dirty = True
        if self.dirty:
            self.window.update_idletasks()
            self.height = self.border.winfo_reqheight()
            self.dirty = False
        desired_height = round((425 if skin.key == "graphite" else 565) * scale) if self.quests_open else self.height
        if size:
            desired_height = round(size[1] * (bottom - top))
            if not self.quests_open:
                desired_height = max(self.height, desired_height)
            else:
                desired_height = max(round(250 * scale), desired_height)
        height = max(50, min(desired_height, bottom - top - 2 * margin))
        return width, height

    def start_resize(self, event):
        if self.bounds is not None and self.context is not None and not self.minimized:
            left, top, right, bottom = self.bounds
            self.resize_start = event.x_root, event.y_root, left, top, right - left, bottom - top
            self.resize_selection = None
            self.resize_button = 2 if USER32.GetSystemMetrics(23) else 1
            self.resize_job = self.window.after(25, self.poll_resize)

    def drag_resize(self, event):
        if self.resize_start is None or self.context is None:
            return
        start_x, start_y, left, top, width, height = self.resize_start
        client, dpi = self.context
        client_width, client_height = client[2] - client[0], client[3] - client[1]
        margin = round(12 * dpi / 96)
        width = max(round(280 * dpi / 96), min(client[2] - left - margin, width + event.x_root - start_x))
        min_height = round(250 * dpi / 96) if self.quests_open else self.height
        height = max(min_height, min(client[3] - top - margin, height + event.y_root - start_y))
        selection = width / client_width, height / client_height
        if self.resize_selection == selection:
            return
        self.resize_selection = selection
        if self.resize_render_job is None:
            self.resize_render_job = self.window.after(33, self.render_resize)

    def render_resize(self):
        self.resize_render_job = None
        if self.resize_start is None or self.resize_selection is None or self.context is None:
            return
        _, _, left, top, _, _ = self.resize_start
        client, dpi = self.context
        width = round(self.resize_selection[0] * (client[2] - client[0]))
        height = round(self.resize_selection[1] * (client[3] - client[1]))
        self.layout_header(width, dpi / 96)
        self.window.geometry(f"{width}x{height}+{max(0, left)}+{max(0, top)}")
        set_window_corners(self.hwnd, width, height, round(13 * dpi / 96))
        place_overlay(self.hwnd, left, top, width, height)
        self.bounds = left, top, left + width, top + height

    def poll_resize(self):
        self.resize_job = None
        if self.resize_start is None:
            return
        x, y = self.resize_grip.winfo_pointerxy()
        event = type("Pointer", (), {"x_root": x, "y_root": y})()
        if not USER32.GetAsyncKeyState(self.resize_button) & 0x8000:
            self.finish_resize(event)
            return
        self.drag_resize(event)
        self.resize_job = self.window.after(25, self.poll_resize)

    def finish_resize(self, event):
        if self.resize_start is not None:
            start_x, start_y, left, top, _, _ = self.resize_start
            if (event.x_root, event.y_root) != (start_x, start_y):
                self.drag_resize(event)
            selection = self.resize_selection
            if selection is not None:
                if self.resize_render_job is not None:
                    self.window.after_cancel(self.resize_render_job)
                    self.resize_render_job = None
                self.render_resize()
            self.stop_resize()
            if selection is not None and self.context is not None:
                client, dpi = self.context
                self.sizes["quests" if self.quests_open else "search"] = selection
                width, height = self.panel_size(client, dpi / 96, round(12 * dpi / 96))
                self.placement.relative = ((left - client[0]) / max(1, client[2] - width - client[0]),
                                           (top - client[1]) / max(1, client[3] - height - client[1]))
                self.placement.relative = tuple(max(0, min(1, value)) for value in self.placement.relative)
                self.show(client, dpi)
                if self.on_resize is not None:
                    self.on_resize()

    def stop_resize(self):
        self.resize_start = None
        self.resize_selection = None
        if self.resize_job is not None:
            self.window.after_cancel(self.resize_job)
            self.resize_job = None
        if self.resize_render_job is not None:
            self.window.after_cancel(self.resize_render_job)
            self.resize_render_job = None

    def show(self, client, dpi):
        self.context = client, dpi
        _, top, right, _ = client
        scale = dpi / 96
        margin = round(12 * scale)
        if self.minimized:
            width = height = round(46 * max(1, scale))
        else:
            width, height = self.panel_size(client, scale, margin)
        x, y = self.placement.locate(client, width, height, (right - width - margin, top + margin))
        bounds = x, y, x + width, y + height
        if bounds != self.bounds:
            self.window.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
            self.window.update_idletasks()
            if self.hwnd is None:
                self.hwnd = overlay_handle(self.window, click_through=False, activate=True)
            set_window_corners(self.hwnd, width, height, round(13 * scale))
            place_overlay(self.hwnd, x, y, width, height)
            self.bounds = bounds
        return bounds[3]

    def move(self, x, y):
        if self.bounds is not None:
            left, top, right, bottom = self.bounds
            width, height = right - left, bottom - top
            self.bounds = x, y, x + width, y + height
            place_overlay(self.hwnd, x, y, width, height)

    def hide(self):
        self.stop_resize()
        self.context = None
        self.badge_press = None
        self.placement.hide()
        if self.bounds is not None:
            USER32.ShowWindow(self.hwnd, 0)
            self.bounds = None


class Overlay:
    def __init__(self, root, on_resize=None):
        self.window = tk.Toplevel(root, bg=skin.panel)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-alpha", 0.97)
        self.window.attributes("-topmost", True)
        self.canvas = tk.Canvas(self.window, bg=skin.panel, bd=0, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.placement = OverlayPlacement(self.move)
        self.drag_band = 30
        self.placement.bind(self.canvas, can_drag=lambda event: 0 <= event.y < self.drag_band)
        self.navigator = tk.Toplevel(root, bg=skin.panel)
        self.navigator.withdraw()
        self.navigator.overrideredirect(True)
        self.navigator.attributes("-alpha", .98)
        self.navigation = tk.Canvas(self.navigator, bg=skin.panel, bd=0, highlightthickness=0)
        self.navigation.pack(fill="both", expand=True)
        self.navigation.bind("<Button-1>", self.page_click)
        self.navigation.bind("<MouseWheel>", self.wheel)
        self.on_resize = on_resize
        self.grip_window = tk.Toplevel(root, bg=skin.panel)
        self.grip_window.withdraw()
        self.grip_window.overrideredirect(True)
        self.grip_window.attributes("-alpha", .99)
        self.grip = tk.Canvas(self.grip_window, bg=skin.panel, bd=0, highlightthickness=0, cursor="size_ne_sw")
        self.grip.pack(fill="both", expand=True)
        self.grip.bind("<ButtonPress-1>", self.start_resize)
        self.grip.bind("<ButtonRelease-1>", self.finish_resize)
        self.grip_handle = None
        self.grip_bounds = None
        self.grip_size = 0
        self.grip_drawn_size = 0
        self.resize_start = None
        self.resize_job = None
        self.resize_selection = None
        self.outline = None
        self.outline_bounds = None
        self.client = None
        self.anchor = None
        self.dpi = 96
        self.nav_handle = None
        self.nav_bounds = None
        self.nav_size = (0, 0)
        self.nav_items = ()
        self.content_key = None
        self.scroll_span = 1
        self.scroll_limit = 0
        self.scroll_y = 0
        self.scroll_target = 0
        self.scroll_job = None
        self.page_step = 1
        self.wheel_step = 1
        self.page_offsets = (0,)
        self.page_index = 0
        self.preferences = OverlayPreferences()
        self.background = None
        self.bounds = None
        self.hwnd = None
        self.layout = None
        self.fade_job = None
        self.corner_geometry = None
        self.badge_images = {}
        self.badges_in_use = set()
        self.plan = ()
        self.plan_index = 0
        self.plan_refresh = None
        self.guide_full = False
        self.guide_steps = ()

    def draw_badge(self, x, y, size, portrait):
        canvas = self.canvas
        surface(canvas, x, y, size, size, skin.raised, skin.field, skin.border,
                radius=max(5, size // 4), stroke=1.1)
        key = (size, id(portrait))
        self.badges_in_use.add(key)
        if key not in self.badge_images:
            inset = max(3, size // 8)
            limit = size - 2 * inset
            image = (ImageOps.contain(portrait, (limit, limit), Image.Resampling.LANCZOS)
                     if portrait is not None else spiral_image(limit))
            photo = ImageTk.PhotoImage(image, master=canvas)
            self.badge_images[key] = (portrait, photo)
        _, photo = self.badge_images[key]
        canvas.create_image(x + size / 2, y + size / 2, image=photo, tags="overlay_badge")

    def draw(self, cards, width, scale, opponents, note, height_limit, portraits, page_shortcuts, heading):
        canvas = self.canvas
        canvas.delete("all")
        self.badges_in_use.clear()
        padding = round(17 * scale)
        self.grip_size = max(17, min(34, round(24 * scale))) if self.on_resize is not None else 0
        if self.plan:
            self.draw_plan(cards[0][0], width, scale, height_limit)
            return
        wrap = max(45, width - 2 * padding)
        cursor = padding
        badge_size = max(20, min(wrap // 3, round(39 * scale)))
        badge_bottom = padding + badge_size
        reserved = badge_size + round(9 * scale)

        def badge(top, image=None):
            nonlocal badge_bottom
            self.draw_badge(width - padding - badge_size, top, badge_size, image)
            badge_bottom = top + badge_size

        def text(value, color, size=13, weight="normal", gap=0, family=skin.font, inset=0,
                 left=None, by_badge=False):
            nonlocal cursor
            cursor += round(gap * scale)
            x = padding + inset if left is None else left
            trailing = reserved if by_badge and cursor < badge_bottom else 0
            item = canvas.create_text(x, cursor, text=value, fill=color, anchor="nw",
                                      font=(family, -max(1, round(size * scale)), weight),
                                      width=max(40, wrap - inset - trailing))
            cursor = canvas.bbox(item)[3]
            return item

        dot = max(4, round(6 * scale))
        y = cursor + round(6 * scale)
        canvas.create_oval(padding, y, padding + dot, y + dot, fill=skin.accent, outline="")
        text(heading, skin.accent, 10, "bold", inset=dot + round(8 * scale), by_badge=True)
        if self.guide_steps:
            canvas.create_text(width - padding - reserved, y + round(5 * scale), text="Battle plan",
                               anchor="e", fill=skin.accent, font=(skin.font, -round(11 * scale), "bold"),
                               tags="toggle-guide")
            canvas.tag_bind("toggle-guide", "<Button-1>", lambda _: self.toggle_guide())
        badge(padding, portraits[0] if cards and portraits else None)
        if not cards and not opponents:
            cursor = max(cursor, badge_bottom)
            text(note, skin.muted, 12, gap=5)
        for number, (boss, multiple) in enumerate(cards):
            if number:
                cursor += round(10 * scale)
                canvas.create_line(padding, cursor, width - padding, cursor, fill=skin.border)
                badge(cursor + round(7 * scale), portraits[number] if number < len(portraits) else None)
            text(boss.label, skin.text, 22, "bold", 7, skin.display_font, by_badge=True)
            meta = "  ·  ".join(value for value in (boss.school, boss.world) if value)
            if meta:
                school = school_key(boss.school)
                color = SCHOOL_COLORS.get(school, skin.accent)
                icon_size = max(10, round(15 * scale))
                draw_glyph(canvas, school, padding, cursor + round(5 * scale), icon_size, color)
                text(meta, color, 11, "bold", 4, inset=icon_size + round(6 * scale), by_badge=True)
            cursor = max(cursor, badge_bottom)
            if multiple:
                text("Possible variant", skin.muted, 12, gap=7)
            cursor = draw_combat_summary(canvas, boss_stats(boss), padding, cursor, wrap, scale)
            for cheat in boss.cheats:
                cursor += round(6 * scale)
                bullet_y = cursor + round(7 * scale)
                radius = max(2, round(2 * scale))
                canvas.create_oval(padding, bullet_y, padding + 2 * radius, bullet_y + 2 * radius,
                                   fill=skin.accent, outline="")
                inset = round(12 * scale)
                segments = tuple(cheat_segments(cheat))
                if any(icon for _, icon in segments):
                    cursor = draw_inline(canvas, segments, padding + inset, cursor, wrap - inset,
                                         (skin.font, -round(13 * scale), "normal"), max(12, round(16 * scale)),
                                         len(cheat) + 1)
                else:
                    text(cheat, skin.text, 13, inset=inset)
            if boss.extra_stats:
                text("More combat stats", skin.accent, 12, "bold", gap=11)
                for label, value in boss.extra_stats:
                    cursor = draw_inline(canvas, combat_stat_segments(label, value), padding,
                                         cursor + round(4 * scale), wrap, (skin.font, -round(12 * scale), "normal"),
                                         max(11, round(14 * scale)), len(value) + 1)
        for number, name in enumerate(opponents):
            if cards or number:
                cursor += round(10 * scale)
                canvas.create_line(padding, cursor, width - padding, cursor, fill=skin.border)
                badge(cursor + round(7 * scale))
            text(name, skin.text, 21, "bold", 7, skin.display_font, by_badge=True)
            cursor = max(cursor, badge_bottom)
        if opponents:
            text(note, skin.muted, 12, gap=5)
        requested = cursor + max(padding, self.grip_size + 4 if self.grip_size else 0)
        height = min(requested, height_limit) if self.preferences.fit_content else height_limit
        nav_height = min(round(34 * scale), height // 3) if requested > height else 0
        nav_gap = round(6 * scale) if nav_height else 0
        reserve = nav_height + nav_gap
        self.scroll_span = max(height, requested + reserve)
        self.scroll_limit = self.scroll_span - height
        viewport = height - reserve
        self.page_step = viewport - min(viewport // 4, round(48 * scale))
        self.wheel_step = min(self.page_step, round(48 * scale))
        if self.preferences.navigation == "pages" and self.scroll_limit:
            steps = math.ceil(self.scroll_limit / self.page_step)
            self.page_offsets = tuple(round(self.scroll_limit * index / steps) for index in range(steps + 1))
            self.page_index = min(self.page_index, steps)
            self.scroll_y = self.page_offsets[self.page_index]
        else:
            self.page_offsets = (0,)
            self.page_index = 0
        canvas.configure(width=width, height=height, scrollregion=(0, 0, width, self.scroll_span))
        self.background = surface(canvas, 0, 0, width, height, skin.field, skin.panel, skin.border,
                                  radius=max(8, round(16 * scale)), stroke=1.3)
        canvas.tag_lower(self.background)
        self.badge_images = {key: self.badge_images[key] for key in self.badges_in_use}
        self.prepare_navigation(width, nav_height, nav_gap, scale, page_shortcuts)

    def draw_plan(self, boss, width, scale, height_limit):
        canvas = self.canvas
        item = self.plan[self.plan_index]
        height = min(self.plan_height(scale), height_limit) if self.preferences.fit_content else height_limit
        canvas.configure(width=width, height=height, scrollregion=(0, 0, width, height))
        self.scroll_limit = self.scroll_y = self.scroll_target = self.page_index = 0
        self.scroll_span, self.page_offsets = height, (0,)
        self.background = surface(canvas, 0, 0, width, height, skin.field, skin.panel, skin.accent,
                                  radius=max(8, round(16 * scale)), stroke=1.1)
        padding = round(14 * scale)
        self.draw_badge(padding, padding - 4, round(32 * scale), None)
        self.badge_images = {key: self.badge_images[key] for key in self.badges_in_use}
        canvas.create_text(padding + round(43 * scale), round(26 * scale), text=boss.label, fill=skin.text,
                           font=(skin.display_font, -round(20 * scale), "bold"), anchor="w")
        canvas.create_text(width - padding, round(26 * scale), text="Details", fill=skin.muted,
                           font=(skin.font, -round(11 * scale)), anchor="e", tags="toggle-guide")
        canvas.tag_bind("toggle-guide", "<Button-1>", lambda _: self.toggle_guide())
        y = round(54 * scale)
        pill = round(34 * scale)
        rounded(canvas, padding, y, width - padding, y + pill, radius=pill / 2,
                fill=skin.selection, outline=skin.accent)
        canvas.create_text(width / 2, y + pill / 2, text=f"{self.plan_index + 1}  ·  {item.title}",
                           font=(skin.display_font, -round(19 * scale), "bold"), fill=skin.text)
        canvas.create_text(width / 2, y + pill + round(9 * scale), text=item.hint, anchor="n",
                           width=max(80, width - 2 * padding), font=(skin.font, -round(13 * scale)), fill=skin.muted)
        if item.title == "Homework" and height >= round(175 * scale):
            schools = ("fire", "ice", "storm", "myth", "life", "death", "balance")
            spacing = (width - 4 * padding) / len(schools)
            center_y = round(147 * scale)
            icon = min(round(21 * scale), max(10, round(spacing) - 6))
            for index, school in enumerate(schools):
                center_x = 2 * padding + (index + .5) * spacing
                radius = (icon + 8) / 2
                canvas.create_oval(center_x-radius, center_y-radius, center_x+radius, center_y+radius,
                                   fill=skin.field, outline=SCHOOL_COLORS[school])
                canvas.create_image(center_x, center_y,
                                    image=glyph_photo(canvas, school, icon, SCHOOL_COLORS[school]))
        for delta, x, title, anchor, tag in (
            (-1, max(padding, self.grip_size + 10), "‹  Prev", "w", "previous-step"),
            (1, width - padding, "Next  ›", "e", "next-step"),
        ):
            canvas.create_text(x, height - round(15 * scale), text=title, anchor=anchor, tags=tag,
                               font=(skin.font, -round(12 * scale), "bold"),
                               fill=skin.accent if 0 <= self.plan_index + delta < len(self.plan) else skin.muted)
            canvas.tag_bind(tag, "<Button-1>", lambda _, step=delta: self.page(step))
        self.prepare_navigation(width, 0, 0, scale, False)

    def plan_height(self, scale):
        return round((201 if self.plan[self.plan_index].title == "Homework" else 168) * scale)

    def set_battle_step(self, index):
        self.plan_index = max(0, index)
        self.guide_full = False
        if self.plan_refresh is not None:
            self.plan_refresh()

    def toggle_guide(self):
        self.guide_full = not self.guide_full
        if self.plan_refresh is not None:
            self.plan_refresh()

    def prepare_navigation(self, width, height, gap, scale, shortcuts):
        nav_width = max(1, width - 2 * gap - (self.grip_size + 5 if self.grip_size else 0))
        self.nav_size = nav_width, height
        self.nav_gap = gap
        self.nav_shortcuts = shortcuts
        self.nav_scale = scale
        if not height:
            self.nav_items = ()
            return
        navigation = self.navigation
        navigation.configure(width=nav_width, height=height)
        navigation.delete("all")
        surface(navigation, 0, 0, nav_width, height, skin.raised, skin.field, skin.border,
                radius=max(5, round(7 * scale)), stroke=1)
        font = skin.font, -max(10, round(11 * scale)), "bold"
        padding = max(5, round(9 * scale))
        compact = nav_width < 180 * scale
        self.nav_items = (
            navigation.create_text(padding, height / 2, text="↑" if compact else "↑ Prev", anchor="w", font=font),
            navigation.create_text(nav_width / 2, height / 2, fill=skin.muted, font=font),
            navigation.create_text(nav_width - padding, height / 2, text="↓" if compact else "Next ↓",
                                   anchor="e", font=font),
        )

    def sync_navigation(self, bounds):
        width, height = self.nav_size
        if not height:
            if self.nav_bounds is not None:
                USER32.ShowWindow(self.nav_handle, 0)
                self.nav_bounds = None
            return
        x = bounds[2] - self.nav_gap - width
        y = bounds[3] - height - self.nav_gap
        geometry = x, y, width, height
        if geometry != self.nav_bounds:
            if self.nav_bounds is None or self.nav_bounds[2:] != geometry[2:]:
                self.navigator.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
                self.navigator.update_idletasks()
            if self.nav_handle is None:
                self.nav_handle = overlay_handle(self.navigator, click_through=False)
            place_overlay(self.nav_handle, *geometry)
            self.nav_bounds = geometry

    def sync_grip(self, bounds):
        size = self.grip_size
        if not size:
            self.hide_grip()
            return
        geometry = bounds[0] + 5, bounds[3] - size - 5, size, size
        if geometry == self.grip_bounds:
            return
        new_size = size != self.grip_drawn_size
        if new_size:
            self.grip.delete("all")
            self.grip.configure(width=size, height=size)
            rounded(self.grip, 0, 0, size, size, radius=6, fill=skin.raised, outline=skin.border)
            for offset in (.38, .57):
                self.grip.create_line(size * .26, size * (1 - offset), size * (1 - offset), size * .26,
                                      fill=skin.accent, width=1.5)
            self.grip_drawn_size = size
        x, y, _, _ = geometry
        if self.grip_bounds is None or new_size:
            self.grip_window.geometry(f"{size}x{size}+{max(0, x)}+{max(0, y)}")
            self.grip_window.update_idletasks()
        if self.grip_handle is None:
            self.grip_handle = overlay_handle(self.grip_window, click_through=False)
        place_overlay(self.grip_handle, *geometry)
        self.grip_bounds = geometry

    def hide_grip(self):
        self.stop_resize()
        if self.grip_bounds is not None:
            USER32.ShowWindow(self.grip_handle, 0)
            self.grip_bounds = None

    def min_resize_width(self):
        client_width = self.client[2] - self.client[0]
        readable_width = math.ceil(210 * self.dpi / 96 * 100 / client_width)
        return max(MIN_CARD_WIDTH_PERCENT, min(44, readable_width))

    def start_resize(self, event):
        if not self.on_resize or not self.grip_bounds or not self.bounds:
            return
        self.stop_resize()
        left, top, right, bottom = self.bounds
        self.resize_start = event.x_root, event.y_root, right - left, bottom - top
        # Poll the button during this drag so the game can keep focus while the cursor leaves the grip.
        self.resize_button = 2 if USER32.GetSystemMetrics(23) else 1  # SM_SWAPBUTTON
        self.resize_job = self.grip.after(16, self.resize_drag)

    def resize_drag(self):
        self.resize_job = None
        if not self.resize_start:
            return
        if not USER32.GetAsyncKeyState(self.resize_button) & 0x8000:
            self.finish_resize()
            return
        start_x, start_y, start_width, start_height = self.resize_start
        x, y = self.grip.winfo_pointerxy()
        if (x, y) != (start_x, start_y) or self.resize_selection is not None:
            self.preview_resize(start_width + start_x - x, start_height + y - start_y)
        self.resize_job = self.grip.after(16, self.resize_drag)

    def preview_resize(self, width, height):
        left, top, right, bottom = self.client
        client_width, client_height = right - left, bottom - top
        min_width = self.min_resize_width()
        width_percent = max(min_width, min(MAX_CARD_WIDTH_PERCENT, round(width * 100 / client_width)))
        height_percent = max(MIN_CARD_HEIGHT_PERCENT,
                             min(MAX_CARD_HEIGHT_PERCENT, round(height * 100 / client_height)))
        self.resize_selection = width_percent, height_percent
        width = client_width * width_percent // 100
        scale = self.dpi / 96 * self.preferences.scale / 100
        x, y, height, above = self.card_layout(width, height_percent, scale, fit_content=False)
        position = self.placement.locate(self.client, width, height, (x, y - height if above else y), preview=True)
        bounds = (*position, width, height)
        if bounds == self.outline_bounds:
            return
        if self.outline is None:
            key = "#010203"
            window = tk.Toplevel(self.window.master, bg=key)
            window.withdraw()
            window.overrideredirect(True)
            window.attributes("-transparentcolor", key)
            canvas = tk.Canvas(window, bg=key, bd=0, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            border = canvas.create_rectangle(1, 1, width - 2, height - 2, outline=skin.accent, width=2)
            x, y, _, _ = bounds
            window.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
            window.update_idletasks()
            self.outline = window, canvas, border, overlay_handle(window)
        _, canvas, border, handle = self.outline
        canvas.coords(border, 1, 1, width - 2, height - 2)
        place_overlay(handle, *bounds)
        self.outline_bounds = bounds

    def finish_resize(self, event=None):
        if self.resize_start is not None:
            start_x, start_y, width, height = self.resize_start
            x, y = (self.grip.winfo_pointerxy() if event is None else (event.x_root, event.y_root))
            if (x, y) != (start_x, start_y):
                self.preview_resize(width + start_x - x, height + y - start_y)
            else:
                self.resize_selection = None
        selection = self.resize_selection
        self.stop_resize()
        if selection is not None:
            self.on_resize(*selection)

    def stop_resize(self):
        self.resize_start = None
        self.resize_selection = None
        if self.resize_job is not None:
            self.grip.after_cancel(self.resize_job)
            self.resize_job = None
        if self.outline_bounds is not None:
            USER32.ShowWindow(self.outline[-1], 0)
            self.outline_bounds = None

    def update_navigation(self):
        if not self.nav_items:
            return
        up, label, down = self.nav_items
        at_end = self.scroll_y >= self.scroll_limit
        if self.preferences.navigation == "pages":
            hint = f"Page {self.page_index + 1} / {len(self.page_offsets)}"
        else:
            hint = f"{round(100 * self.scroll_y / self.scroll_limit)}%"
        if self.nav_shortcuts and self.nav_size[0] >= 355 * self.nav_scale:
            hint += "  ·  Ctrl+Shift+PgUp/PgDn"
        self.navigation.itemconfigure(label, text=hint)
        self.navigation.itemconfigure(up, fill=skin.accent if self.scroll_y > 0 else skin.muted)
        self.navigation.itemconfigure(down, fill=skin.muted if at_end else skin.accent)

    def scroll_to(self, value):
        self.scroll_y = max(0, min(self.scroll_limit, value))
        self.canvas.yview_moveto(self.scroll_y / max(1, self.scroll_span))
        self.canvas.coords(self.background, 0, self.canvas.canvasy(0))
        self.update_navigation()

    def page_click(self, event):
        width = self.nav_size[0]
        if event.x < width / 3:
            self.page(-1)
        elif event.x > width * 2 / 3:
            self.page(1)

    def page(self, direction):
        if self.plan:
            index = max(0, min(len(self.plan) - 1, self.plan_index + direction))
            if index != self.plan_index:
                self.set_battle_step(index)
        elif self.preferences.navigation == "pages":
            if self.bounds and self.scroll_limit:
                self.page_index = max(0, min(len(self.page_offsets) - 1, self.page_index + direction))
                self.scroll_to(self.page_offsets[self.page_index])
        else:
            self.scroll_by(direction * self.page_step)

    def wheel(self, event):
        if self.plan or self.preferences.navigation == "pages":
            if event.delta:
                self.page(-1 if event.delta > 0 else 1)
        else:
            self.scroll_by(-event.delta * self.wheel_step / 120)

    def scroll_by(self, distance):
        if not self.bounds or not self.scroll_limit:
            return
        origin = self.scroll_target if self.scroll_job is not None else self.scroll_y
        self.scroll_target = max(0, min(self.scroll_limit, origin + distance))
        if self.scroll_job is None and self.scroll_target != self.scroll_y:
            self.scroll_step()

    def scroll_step(self):
        delta = self.scroll_target - self.scroll_y
        finished = abs(delta) < 2
        self.scroll_to(self.scroll_target if finished else self.scroll_y + delta * .36)
        self.scroll_job = None if finished else self.canvas.after(12, self.scroll_step)

    def stop_scroll(self):
        if self.scroll_job is not None:
            self.canvas.after_cancel(self.scroll_job)
            self.scroll_job = None

    def reset_reading(self):
        self.stop_scroll()
        self.scroll_y = self.scroll_target = self.page_index = 0
        if self.bounds is not None:
            self.scroll_to(0)

    def card_layout(self, width, height_percent, scale, *, fit_content):
        left, top, right, bottom = self.client
        margin = round(12 * scale)
        desired_height = (bottom - top) * height_percent // 100
        if self.plan and not fit_content:
            desired_height = max(desired_height, self.plan_height(scale))
        available_height = max(60, min(bottom - top - 2 * margin, desired_height))
        x, y = right - width - margin, top + margin
        above_anchor = False
        if self.anchor:
            below = bottom - self.anchor[3] - 2 * margin
            above = self.anchor[1] - top - 2 * margin
            if max(below, above) >= 85:
                x = self.anchor[2] - width
                above_anchor = below < min(available_height, round(160 * scale)) and above > below
                available_height = min(available_height, above if above_anchor else below)
                y = self.anchor[1] - margin if above_anchor else self.anchor[3] + margin
        return x, y, available_height, above_anchor

    def show(self, client, cards, dpi, *, opponents=(), note="", portraits=(), page_shortcuts=False,
             preferences=OverlayPreferences(), heading="DUEL DETECTED", anchor=None):
        if not cards and not opponents and not note:
            self.hide()
            return
        self.guide_steps = battle_steps(cards[0][0]) if skin.key == "astral" and len(cards) == 1 and not opponents else ()
        self.plan = () if self.guide_full else self.guide_steps
        if self.guide_steps:
            self.plan_index = min(self.plan_index, len(self.guide_steps) - 1)
            self.plan_refresh = lambda: self.show(client, cards, dpi, opponents=opponents, note=note,
                                                 portraits=portraits, page_shortcuts=page_shortcuts,
                                                 preferences=preferences, heading=heading, anchor=anchor)
        else:
            self.plan_refresh = None
        left, _, right, _ = client
        self.client, self.dpi, self.anchor = client, dpi, anchor
        scale = dpi / 96 * preferences.scale / 100
        long_read = len(cards) + len(opponents) > 2 or any(
            len(boss.cheats) > 3 or sum(map(len, boss.cheats)) > 330 for boss, _ in cards)
        if preferences.width is None:
            width = min(round((475 if long_read else 365) * scale), (right - left) * 44 // 100)
        else:
            width = (right - left) * max(self.min_resize_width(), preferences.width) // 100
        self.drag_band = max(22, round(34 * scale))
        x, y, available_height, above_anchor = self.card_layout(width, preferences.height, scale,
                                                                fit_content=preferences.fit_content)
        layout = (cards, width, available_height, dpi, preferences, opponents, note, heading, self.plan_index if self.plan else None,
                  tuple(map(id, portraits)), page_shortcuts)
        redrawn = self.layout != layout
        if redrawn:
            content_key = (tuple((boss.name, boss.label) for boss, _ in cards), opponents)
            if content_key != self.content_key or preferences.navigation != self.preferences.navigation:
                self.reset_reading()
            self.content_key = content_key
            self.preferences = preferences
            self.draw(cards, width, scale, opponents, note, available_height,
                      portraits, page_shortcuts, heading)
            self.scroll_target = min(self.scroll_target, self.scroll_limit)
            self.layout = layout
        height = int(self.canvas.cget("height"))
        x, y = self.placement.locate(client, width, height, (x, y - height if above_anchor else y))
        bounds = (x, y, x + width, y + height)
        radius = round(15 * scale)
        geometry = width, height, radius
        if self.bounds == bounds and self.corner_geometry == geometry:
            if redrawn:
                self.scroll_to(self.scroll_y)
                self.sync_navigation(bounds)
                self.sync_grip(bounds)
            return
        # Move before mapping so the overlay never flashes at its default position.
        self.window.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        self.window.update_idletasks()
        if self.hwnd is None:
            self.hwnd = overlay_handle(self.window, click_through=False)
        if self.corner_geometry != geometry and set_window_corners(self.hwnd, *geometry):
            self.corner_geometry = geometry
        starting = self.bounds is None
        if starting:
            USER32.SetLayeredWindowAttributes(self.hwnd, 0, 130, 2)
        place_overlay(self.hwnd, x, y, width, height)
        self.bounds = bounds
        self.scroll_to(self.scroll_y)
        self.nav_bounds = None if self.nav_size[1] else self.nav_bounds
        self.sync_navigation(bounds)
        self.sync_grip(bounds)
        if starting:
            self.fade(0)

    def move(self, x, y):
        if self.bounds is not None:
            left, top, right, bottom = self.bounds
            width, height = right - left, bottom - top
            self.bounds = x, y, x + width, y + height
            place_overlay(self.hwnd, x, y, width, height)
            self.sync_navigation(self.bounds)
            self.sync_grip(self.bounds)

    def fade(self, frame):
        alpha = round(130 + 118 * (1 - (1 - frame / 6) ** 3))
        USER32.SetLayeredWindowAttributes(self.hwnd, 0, alpha, 2)
        self.fade_job = self.window.after(16, lambda: self.fade(frame + 1)) if frame < 6 else None

    def hide(self):
        self.plan_refresh = None
        self.placement.hide()
        if self.bounds is not None:
            self.stop_scroll()
            self.hide_grip()
            if self.nav_bounds is not None:
                USER32.ShowWindow(self.nav_handle, 0)
                self.nav_bounds = None
            if self.fade_job is not None:
                self.window.after_cancel(self.fade_job)
                self.fade_job = None
            USER32.ShowWindow(self.hwnd, 0)
            self.bounds = None
