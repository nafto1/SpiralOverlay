import tkinter as tk
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, ImageTk

from appearance import skin
from catalog import name_key


@dataclass(frozen=True)
class BattleStep:
    title: str
    hint: str


HEADMASTER = (
    BattleStep("Roll Call", "Pick the number of players in the duel."),
    BattleStep("Homework", "Choose your attack school to remove its shield."),
    BattleStep("Lecture", "Choose Listen. Snack Break stuns you for the quiz."),
    BattleStep("Pop Quiz", "Choose the school opposite your aura."),
)


def battle_steps(boss):
    if boss is not None and name_key(boss.name) == "the headmaster":
        return HEADMASTER
    return ()


class BattlePlanPanel(tk.Canvas):
    def __init__(self, parent, on_step):
        super().__init__(parent, bg=skin.panel, width=1, height=1, highlightthickness=0)
        self.on_step = on_step
        self.boss = None
        self.steps = ()
        self.selected = 0
        self.photo = None
        self.photo_size = None
        self.art = None
        if skin.key == "astral":
            try:
                with Image.open(Path(__file__).with_name("headmaster.webp")) as image:
                    self.art = image.copy()
            except OSError:
                pass
        self.bind("<Configure>", lambda _: self.draw())

    def show(self, boss):
        if boss != self.boss:
            self.selected = 0
        self.boss = boss
        self.steps = battle_steps(boss)
        self.draw()

    def choose(self, index):
        self.selected = index
        self.on_step(index)
        self.draw()

    def tile(self, left, top, right, bottom, radius, **style):
        radius = min(radius, (right - left) / 2, (bottom - top) / 2)
        points = (left, top + radius, left, top, left + radius, top, right - radius, top, right, top,
                  right, top + radius, right, bottom - radius, right, bottom, right - radius, bottom,
                  left + radius, bottom, left, bottom, left, bottom - radius)
        return self.create_polygon(points, smooth=True, splinesteps=12, **style)

    def draw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if not self.steps or width < 80 or height < 150:
            return
        gold = skin.key == "astral"
        if gold and self.art is not None:
            if self.photo_size != (width, height):
                picture = ImageOps.fit(self.art, (width, height), Image.Resampling.LANCZOS, centering=(.88, .50))
                fade = Image.new("L", (width, 1))
                fade.putdata([round(255 * min(1, max(0, (x / width - .27) / .43))) for x in range(width)])
                panel = Image.new("RGB", (width, height), skin.panel)
                picture = Image.composite(picture, panel, fade.resize((width, height)))
                self.photo = ImageTk.PhotoImage(picture, master=self)
                self.photo_size = width, height
            self.create_image(0, 0, anchor="nw", image=self.photo)

        inset = 28 if width > 410 else 18
        top = max(22, round(height * (.20 if gold else .16)))
        title_x = inset
        small = width < 500 or height < 390
        if not gold:
            tile = 58 if small else 80
            self.tile(inset, top, inset + tile, top + tile, 13, fill=skin.field, outline=skin.border)
            self.create_text(inset + tile // 2, top + tile // 2, text="✦", fill=skin.text,
                             font=(skin.display_font, -tile + 8))
            title_x += tile + 20
        title_size = 32 if small else (45 if gold else 40)
        self.create_text(title_x, top, anchor="nw", fill=skin.text,
                         font=(skin.display_font, -title_size, "bold"), text=self.boss.label)
        health = self.boss.health.lstrip("0")
        health = f"{int(health):,}" if health.isdecimal() else (self.boss.health or "9,040")
        health_text = f"{health} HP"
        if gold:
            meta = " · ".join(item for item in (self.boss.school, self.boss.world) if item)
            self.create_text(inset, top + title_size + 5, anchor="nw", fill=skin.muted, text=meta,
                             font=(skin.display_font, -22 if small else -24, "bold"))
            health_y = top + title_size + 36
            self.tile(inset, health_y, inset + (126 if small else 152), health_y + 32, 13,
                      fill=skin.field, outline=skin.accent)
            self.create_text(inset + 10, health_y + 16, anchor="w", text=f"♥  {health_text}", fill=skin.text,
                             font=(skin.display_font, -18, "bold"))
            section_y = health_y + 45
        else:
            self.create_text(title_x, top + title_size + 8, anchor="nw", fill=skin.muted,
                             font=(skin.font, -21), text=health_text)
            section_y = top + tile + (19 if small else 34)
        right = min(width - inset, inset + max(190, round(width * .53))) if gold else width - inset
        self.create_line(inset, section_y, right, section_y, fill=skin.border)
        self.create_text(inset, section_y + 12, anchor="nw", text="Battle plan", fill=skin.text,
                         font=(skin.display_font, -26, "bold"))
        start = section_y + (46 if small else 55)
        spacing = max(22, min(49 if gold else 56, (height - start - 9) // len(self.steps)))
        if not gold:
            self.create_line(inset + 13, start + spacing / 2, inset + 13, start + (len(self.steps) - .5) * spacing,
                             fill=skin.border, width=2)
        for index, step in enumerate(self.steps):
            y = start + index * spacing
            middle = y + spacing // 2
            tag = f"step-{index}"
            active = self.selected == index
            if gold:
                self.tile(inset, y, right, y + spacing - 5, 11,
                          fill=skin.selection if active else skin.field, outline=skin.border, tags=tag)
                self.tile(inset, y, inset + 36, y + spacing - 5, 11,
                          fill=skin.raised, outline=skin.border, tags=tag)
            else:
                self.create_oval(inset, middle - 13, inset + 26, middle + 13,
                                 fill=skin.accent if active else "#7292E4", outline="", tags=tag)
            self.create_text(inset + (18 if gold else 13), middle - (2 if gold else 0), text=str(index + 1),
                             fill=skin.ink if active and not gold else skin.text,
                             font=(skin.display_font, -17, "bold"), tags=tag)
            self.create_text(inset + 47, middle - (2 if gold else 0), text=step.title, anchor="w",
                             fill=skin.text, font=(skin.display_font, -20, "bold" if gold else "normal"), tags=tag)
            self.tag_bind(tag, "<Button-1>", lambda _, index=index: self.choose(index))
            self.tag_bind(tag, "<Enter>", lambda _: self.configure(cursor="hand2"))
            self.tag_bind(tag, "<Leave>", lambda _: self.configure(cursor="arrow"))
