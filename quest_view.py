import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import font as tkfont, simpledialog, ttk

from PIL import Image, ImageOps, ImageTk

from catalog import name_key
from chrome import OverlayPlacement, set_window_corners
from appearance import PAPER, PAPER_INK, PAPER_MUTED, PAPER_RULE, PAPER_SELECTION, skin
from interface import (
    BossList, RoundedPanel, SearchBox, SmoothTextScroll, attach_scrollbar, glyph_photo, overlay_text_size, rounded,
)
from quests import BASE, WORLDS, QuestData
from vision import USER32, overlay_handle, place_overlay


def label(parent, text="", *, size=10, color=None, display=False, bg=None, **options):
    style = (skin.display_font, size, "bold") if display else (skin.font, size)
    return tk.Label(parent, text=text, font=style, bg=bg or skin.panel, fg=color or skin.text, bd=0, **options)


def xp_text(value):
    return f"{value:,} XP" if value is not None else "XP unavailable"

def world_progress(done, total):
    return f"{done} / {total} complete  ·  {done * 100 // total}%" if total else ""


def filter_quests(quests, query):
    raw = query.strip().lstrip("#")
    number = raw.lstrip("0") if raw.isdecimal() else None
    key = name_key(query)
    if number is not None:
        return tuple(quest for quest in quests if str(quest.number) == number)
    return tuple(quest for quest in quests if not key or key in name_key(quest.title))


class PaperBanner(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, height=114, bg=PAPER, highlightthickness=0)
        self.world = ""
        self.photo = None
        self.photo_size = None
        try:
            with Image.open(Path(__file__).with_name("parchment.webp")) as art:
                self.art = art.copy()
        except OSError:
            self.art = None
        self.bind("<Configure>", lambda _: self.draw())

    def show(self, world):
        self.world = world
        self.draw()

    def draw(self):
        width, height = self.winfo_width(), self.winfo_height()
        self.delete("all")
        if self.art is not None and width > 2:
            if self.photo_size != (width, height):
                image = ImageOps.fit(self.art, (width, height), Image.Resampling.BICUBIC, centering=(.5, .13))
                self.photo = ImageTk.PhotoImage(image, master=self)
                self.photo_size = width, height
            self.create_image(0, 0, anchor="nw", image=self.photo)
        self.create_text(13, height // 2, anchor="w", text=self.world, fill=PAPER_INK,
                         font=(skin.display_font, 32, "bold"))


class QuestRows(tk.Canvas):
    """Draw the visible rows and leave the rest to the scroll region."""

    ROW_HEIGHT = 49

    def __init__(self, parent, on_preview, on_toggle, experience, *, paper=False):
        super().__init__(parent, bg=PAPER if paper else skin.bg, bd=0, highlightthickness=0,
                         takefocus=True, yscrollincrement=1)
        self.paper = paper
        self.experience = experience
        self.title_font = tkfont.Font(self, family=skin.display_font if paper else skin.font, size=12,
                                      weight="bold")
        self.number_font = tkfont.Font(self, family=skin.font, size=10)
        self.rows = ()
        self.complete = set()
        self.pinned_id = None
        self.hovered = None
        self.focused_row = None
        self.paint_job = None
        self.on_preview = on_preview
        self.on_toggle = on_toggle
        self.scroller = SmoothTextScroll(self)
        self.bind("<Configure>", self.schedule_paint)
        self.bind("<Motion>", self.motion)
        self.bind("<Leave>", lambda _: self.set_hover(None))
        self.bind("<Button-1>", self.click)
        self.bind("<Up>", lambda _: self.move(-1))
        self.bind("<Down>", lambda _: self.move(1))
        self.bind("<space>", self.toggle_focused)
        self.bind("<FocusIn>", self.focus_list)
        self.bind("<FocusOut>", lambda _: self.schedule_paint())

    def grid_with_scrollbar(self, parent):
        self.grid(row=0, column=0, sticky="nsew")
        attach_scrollbar(parent, self, row=0, column=1, padx=(3, 0))
        update = self.cget("yscrollcommand")
        self.configure(yscrollcommand=lambda first, last: self.scrolled(update, first, last))

    def show(self, rows, complete, pinned_id, *, keep_position=False):
        if rows != self.rows:
            offset = max(0, self.canvasy(0)) if keep_position else 0
            self.scroller.stop()
            self.rows = rows
            self.focused_row = None
            self.set_hover(None)
            height = max(1, len(rows) * self.ROW_HEIGHT)
            self.configure(scrollregion=(0, 0, 1, height))
            self.yview_moveto(min(1, offset / height))
        self.complete = complete
        self.pinned_id = pinned_id
        self.schedule_paint()

    def schedule_paint(self, _=None):
        if self.paint_job is None:
            self.paint_job = self.after_idle(self.paint)

    def stop_updates(self):
        self.scroller.stop()
        if self.paint_job is not None:
            self.after_cancel(self.paint_job)
            self.paint_job = None

    def scrolled(self, update, first, last):
        self.tk.call(update, first, last)
        self.schedule_paint()
        if self.hovered is not None:
            x = self.winfo_pointerx() - self.winfo_rootx()
            y = self.winfo_pointery() - self.winfo_rooty()
            if 0 <= x < self.winfo_width() and 0 <= y < self.winfo_height():
                self.set_hover(self.index_at(y))

    def paint(self):
        self.paint_job = None
        self.delete("row")
        width = self.winfo_width()
        if width < 90:
            return
        start = max(0, int(self.canvasy(0)) // self.ROW_HEIGHT)
        end = min(len(self.rows), int(self.canvasy(self.winfo_height())) // self.ROW_HEIGHT + 1)
        focus = self.focus_get() == self
        muted = PAPER_MUTED if self.paper else skin.muted
        ink = PAPER_INK if self.paper else skin.text
        accent = "#287B68" if self.paper else skin.accent
        for index in range(start, end):
            quest = self.rows[index]
            y = index * self.ROW_HEIGHT
            selected = index == self.hovered or focus and index == self.focused_row
            checked = quest.id in self.complete
            if self.paper:
                if selected:
                    rounded(self, 1, y + 2, width - 3, y + self.ROW_HEIGHT - 4, radius=9,
                            fill=PAPER_SELECTION, outline=accent, tags="row")
                else:
                    self.create_line(7, y + self.ROW_HEIGHT - 1, width - 6, y + self.ROW_HEIGHT - 1,
                                     fill=PAPER_RULE, tags="row")
            else:
                rounded(self, 1, y + 2, width - 3, y + self.ROW_HEIGHT - 4, radius=9,
                        fill=skin.raised if selected else skin.field,
                        outline=skin.accent if selected else skin.border, tags="row")
            rounded(self, 13, y + 14, 32, y + 33, radius=4,
                    fill=accent if checked else PAPER if self.paper else skin.field,
                    outline=accent if checked else muted, tags="row")
            if checked:
                self.create_line(17, y + 23, 21, y + 27, 28, y + 19,
                                 fill=PAPER if self.paper else skin.ink, width=2,
                                 capstyle="round", joinstyle="round", tags="row")
            number = f"{quest.number:02d}" if self.paper else f"#{quest.number:02d}"
            self.create_text(42, y + 24, text=number, anchor="w",
                             font=self.number_font, fill=accent if selected else muted, tags="row")
            experience = self.experience(quest.id)
            reward = xp_text(experience) if width >= 305 and experience is not None else ""
            reward_width = self.number_font.measure(reward) + 12 if reward else 0
            self.create_text(84, y + 24, text=BossList.fit_text(quest.title, self.title_font, width - 109 - reward_width),
                             anchor="w", font=self.title_font, fill=ink, tags="row")
            if reward:
                self.create_text(width - 24, y + 24, text=reward, anchor="e",
                                 font=self.number_font, fill=muted, tags="row")
            if quest.id == self.pinned_id:
                self.create_image(width - 16, y + 24, image=glyph_photo(self, "pin", 15, skin.accent), tags="row")

    def index_at(self, y):
        index = int(self.canvasy(y)) // self.ROW_HEIGHT
        return index if 0 <= index < len(self.rows) else None

    def set_hover(self, index):
        if self.hovered != index:
            self.hovered = index
            self.schedule_paint()
            self.on_preview(self.rows[index] if index is not None else None)

    def motion(self, event):
        index = self.index_at(event.y)
        self.configure(cursor="hand2" if index is not None and 9 <= event.x <= 37 else "arrow")
        self.set_hover(index)

    def click(self, event):
        index = self.index_at(event.y)
        if index is None or not 9 <= event.x <= 37:
            return
        self.focused_row = index
        self.focus_set()
        self.on_toggle(self.rows[index])

    def focus_list(self, _):
        if self.rows:
            if self.focused_row is None:
                self.focused_row = self.hovered if self.hovered is not None else 0
            self.schedule_paint()
            self.on_preview(self.rows[self.focused_row])

    def move(self, step):
        if self.rows:
            current = self.focused_row or 0
            index = self.focused_row = max(0, min(len(self.rows) - 1, current + step))
            top = index * self.ROW_HEIGHT
            height = self.winfo_height()
            if top < self.canvasy(0) or top + self.ROW_HEIGHT > self.canvasy(height):
                fraction = (top if step < 0 else top + self.ROW_HEIGHT - height) / (len(self.rows) * self.ROW_HEIGHT)
                self.yview_moveto(max(0, fraction))
            self.schedule_paint()
            self.on_preview(self.rows[index])
        return "break"

    def toggle_focused(self, _):
        if self.focused_row is not None:
            self.on_toggle(self.rows[self.focused_row])
        return "break"


class ObjectiveList(tk.Text):
    def __init__(self, parent, on_creature):
        super().__init__(parent, width=12, height=4, font=(skin.font, 11), bg=skin.panel, fg=skin.text,
                         bd=0, padx=1, pady=4, highlightthickness=0, wrap="word", cursor="arrow",
                         selectbackground=skin.raised, takefocus=False)
        self.on_creature = on_creature
        self.scroller = SmoothTextScroll(self)
        self.tag_configure("muted", foreground=skin.muted, spacing3=6, lmargin2=26)
        self.tag_configure("objective", spacing1=5, spacing3=5, lmargin2=26)
        self.tag_configure("link", foreground=skin.accent, underline=True)
        self.tag_configure("boss", foreground=skin.accent, font=(skin.font, 9, "bold"))
        self.tag_bind("link", "<Enter>", lambda _: self.configure(cursor="hand2"))
        self.tag_bind("link", "<Leave>", lambda _: self.configure(cursor="arrow"))
        self.tag_bind("link", "<Button-1>", self.open_creature)
        self.targets = {}
        self.configure(state="disabled")

    def open_creature(self, event):
        index = self.index(f"@{event.x},{event.y}")
        for tag in self.tag_names(index):
            if tag in self.targets:
                self.on_creature(self.targets[tag])
                break
        return "break"

    def show(self, objectives, message, is_boss):
        self.scroller.stop()
        self.configure(state="normal", cursor="arrow")
        for tag in self.targets:
            self.tag_delete(tag)
        self.targets.clear()
        self.delete("1.0", "end")
        if not objectives:
            self.insert("end", message, "muted")
        for index, goal in enumerate(objectives or ()):
            boss = goal.boss or goal.combat and is_boss(goal.target)
            icon = "damage" if goal.combat else "friend" if "talk" in goal.action.casefold() else "spiral"
            self.image_create("end", image=glyph_photo(self, icon, 15, skin.accent), padx=3, pady=2)
            self.insert("end", " ", "objective")
            if goal.combat and goal.target:
                tag = f"target-{index}"
                self.targets[tag] = goal.target
                prefix, found, suffix = goal.text.rpartition(goal.target)
                if found:
                    self.insert("end", prefix, "objective")
                    self.insert("end", found, ("objective", "link", tag))
                    self.insert("end", suffix, "objective")
                else:
                    self.insert("end", goal.text, ("objective", "link", tag))
            else:
                self.insert("end", goal.text, "objective")
            if boss:
                self.insert("end", "   BOSS", "boss")
            self.insert("end", "\n", "objective")
            context = " · ".join(dict.fromkeys(value for value in (goal.location, goal.extra) if value))
            if context:
                self.insert("end", f"     {context}\n", "muted")
        self.configure(state="disabled")
        self.yview_moveto(0)


class QuestTracker(tk.Frame):
    def __init__(self, parent, folder, config, on_save, on_creature, is_boss, world_parent=None, data=None):
        super().__init__(parent, bg=skin.bg)
        self.data = QuestData(folder) if data is None else data
        self.config = config
        self.on_save = on_save
        self.is_boss = is_boss
        self.paper = skin.key == "journal"
        self.world_parent = world_parent
        stored = config.get("quest_tracker")
        stored = stored if isinstance(stored, dict) else {}
        characters = stored.get("characters")
        self.characters = {}
        if isinstance(characters, dict):
            for character, value in characters.items():
                if isinstance(value, dict) and isinstance(value.get("done"), list):
                    self.characters[character] = {
                        "done": {item for item in value["done"] if isinstance(item, str) and item.isdecimal()},
                        "pin": self.valid_pin(value.get("pin")),
                    }
        if not self.characters:
            self.characters["My wizard"] = {"done": set(), "pin": None}
        self.character = tk.StringVar(value=next(iter(self.characters)))
        if isinstance(stored.get("character"), str) and stored["character"] in self.characters:
            self.character.set(stored["character"])
        self.world = stored.get("world")
        if not isinstance(self.world, str) or self.world not in WORLDS:
            self.world = "Ahmarra"
        self.quest = None
        self.preview_job = None
        self.hide_job = None
        self.visible = False
        self.catalog_revision = None
        self.query = tk.StringVar()
        self.show_remaining = tk.BooleanVar()
        self.world_names = list(WORLDS)
        self.create_layout(on_creature)

    @staticmethod
    def valid_pin(pin):
        if (isinstance(pin, list) and len(pin) == 4 and isinstance(pin[0], str) and pin[0] in WORLDS
                and isinstance(pin[1], str) and pin[1].isdecimal() and isinstance(pin[2], str)
                and type(pin[3]) is int and pin[3] > 0):
            return pin
        return None

    def profile(self):
        return self.characters[self.character.get()]

    def save(self):
        self.config["quest_tracker"] = {
            "world": self.world,
            "character": self.character.get(),
            "characters": {key: {"done": sorted(value["done"]), "pin": value["pin"]}
                           for key, value in self.characters.items()},
        }
        self.on_save()

    def create_layout(self, on_creature):
        self.columnconfigure(2, weight=1)
        self.rowconfigure(0, weight=1)
        sidebar = self.sidebar = tk.Frame(self.world_parent or self, bg=skin.panel, width=184)
        if self.world_parent is None:
            sidebar.grid(row=0, column=0, sticky="nsew")
            sidebar.grid_propagate(False)
            tk.Frame(self, width=1, bg=skin.border).grid(row=0, column=1, sticky="ns")
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(3, weight=1)
        label(sidebar, "Character", color=skin.muted).grid(row=0, column=0, sticky="w", padx=13, pady=(13, 3))
        self.profile_button = ttk.Button(sidebar, textvariable=self.character, command=self.choose_character,
                                         style="Sync.TButton", width=14)
        self.profile_button.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10)
        label(sidebar, "Worlds", size=16, display=True).grid(row=2, column=0, sticky="w", padx=13, pady=(16, 7))
        self.world_list = tk.Listbox(sidebar, bg=skin.panel, fg=skin.muted, selectbackground=skin.raised,
                                     selectforeground=skin.text, font=(skin.font, 11), activestyle="none",
                                     highlightthickness=0, bd=0, exportselection=False)
        self.world_list.insert("end", *("  " + world for world in self.world_names))
        self.world_list.grid(row=3, column=0, sticky="nsew", padx=(8, 0))
        attach_scrollbar(sidebar, self.world_list, row=3, column=1, padx=(0, 5))
        self.world_list.bind("<<ListboxSelect>>", self.choose_world)
        background = PAPER if self.paper else skin.bg
        text = PAPER_INK if self.paper else skin.text
        secondary = PAPER_MUTED if self.paper else skin.muted
        content = tk.Frame(self, bg=background, padx=25 if self.paper else 19, pady=14)
        content.grid(row=0, column=2, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(5, weight=1)
        self.world_title = PaperBanner(content) if self.paper else label(content, size=28, display=True, bg=background)
        self.world_title.grid(row=0, column=0, sticky="ew" if self.paper else "w")
        meter = tk.Frame(content, bg=background)
        meter.grid(row=1, column=0, sticky="ew", pady=(1, 5))
        label(meter, "Main quests", size=13, display=True, color=text, bg=background).pack(side="left")
        self.progress_label = label(meter, color=secondary, bg=background)
        self.progress_label.pack(side="right")
        self.progress = tk.Canvas(content, height=13 if self.paper else 10, bg=background, highlightthickness=0)
        self.progress.grid(row=2, column=0, sticky="ew")
        self.progress.bind("<Configure>", lambda _: self.draw_progress())
        self.completion = 0, 0

        filters = tk.Frame(content, bg=background)
        filters.grid(row=3, column=0, sticky="ew", pady=(10, 6))
        self.search = SearchBox(filters, self.query, placeholder="Search quests by name or number", paper=self.paper)
        self.search.pack(side="left", fill="x", expand=True)
        if self.paper:
            toggle = tk.Checkbutton(filters, text="Incomplete only", bg=PAPER, fg=PAPER_INK,
                                    activebackground=PAPER, activeforeground=PAPER_INK, selectcolor=PAPER,
                                    borderwidth=0, highlightthickness=0, font=(skin.font, 10),
                                    variable=self.show_remaining, command=self.render_world)
        else:
            toggle = ttk.Checkbutton(filters, text="Incomplete only", variable=self.show_remaining,
                                     command=self.render_world)
        toggle.pack(side="right", padx=(9, 0))
        self.query.trace_add("write", lambda *_: self.render_world())
        self.notice = label(content, color=secondary, bg=background, anchor="w")
        self.notice.grid(row=4, column=0, sticky="ew", pady=(0, 5))

        self.body = tk.Frame(content, bg=background)
        self.body.grid(row=5, column=0, sticky="nsew")
        self.body.columnconfigure(0, weight=15 if self.paper else 11, uniform="quests")
        self.body.columnconfigure(1, weight=9, uniform="quests")
        self.body.rowconfigure(0, weight=1)
        rows = tk.Frame(self.body, bg=background)
        rows.grid(row=0, column=0, sticky="nsew")
        rows.columnconfigure(0, weight=1)
        rows.rowconfigure(0, weight=1)
        self.rows = QuestRows(rows, self.schedule_preview, self.toggle, self.data.experience, paper=self.paper)
        self.rows.grid_with_scrollbar(rows)
        self.preview_space = tk.Frame(self.body, bg=background)
        self.preview_space.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        self.preview = RoundedPanel(self.preview_space)
        card = self.preview.content
        card.columnconfigure(0, weight=1)
        card.rowconfigure(2, weight=1)
        self.preview_title = label(card, size=15, display=True, justify="left", anchor="w")
        self.preview_title.grid(row=0, column=0, columnspan=2, sticky="ew", padx=13, pady=(10, 2))
        label(card, "Objectives", color=skin.accent, anchor="w").grid(
            row=1, column=0, sticky="ew", padx=13, pady=(0, 3))
        self.preview_xp = label(card, color=skin.muted, anchor="e")
        self.preview_xp.grid(row=1, column=0, sticky="e", padx=(0, 8), pady=(0, 3))
        self.objectives = ObjectiveList(card, on_creature)
        self.objectives.grid(row=2, column=0, sticky="nsew", padx=(12, 2))
        attach_scrollbar(card, self.objectives, row=2, column=1, padx=(0, 6))
        actions = tk.Frame(card, bg=skin.panel)
        actions.grid(row=3, column=0, columnspan=2, padx=8, pady=(5, 8), sticky="ew")
        self.pin_button = ttk.Button(actions, style="Sync.TButton", command=self.toggle_pin)
        self.pin_button.pack(side="left")
        ttk.Button(actions, text="Source ↗", style="Link.TButton", command=self.open_source).pack(side="right")
        self.preview.bind("<Configure>", lambda event: self.preview_title.configure(wraplength=max(75, event.width - 30)), add="+")
        self.preview_space.bind("<Configure>", lambda _: self.position_preview())
        for widget in (self.preview, card, self.preview_title, self.objectives, actions, *actions.winfo_children()):
            widget.bind("<Enter>", lambda _: self.cancel_hide(), add="+")
            widget.bind("<Leave>", lambda _: self.schedule_hide(), add="+")
        self.rows.bind("<Escape>", lambda _: self.clear_preview())

    def choose_character(self):
        menu = tk.Menu(self, tearoff=False, bg=skin.panel, fg=skin.text, activebackground=skin.raised,
                       activeforeground=skin.accent, selectcolor=skin.accent, font=(skin.font, 10))
        for character in self.characters:
            menu.add_radiobutton(label=character, variable=self.character, value=character,
                                 command=self.character_changed)
        menu.add_separator()
        menu.add_command(label="Add character…", command=self.add_character)
        try:
            menu.tk_popup(self.profile_button.winfo_rootx(),
                          self.profile_button.winfo_rooty() + self.profile_button.winfo_height())
        finally:
            menu.grab_release()

    def add_character(self):
        name = simpledialog.askstring("Add character", "Wizard name", parent=self)
        if name and (name := name.strip()[:32]):
            existing = next((key for key in self.characters if key.casefold() == name.casefold()), name)
            self.characters.setdefault(existing, {"done": set(), "pin": None})
            self.character.set(existing)
            self.character_changed()

    def character_changed(self):
        self.save()
        self.render_world()

    def activate(self):
        self.visible = True
        if self.world_parent is not None:
            self.sidebar.pack(fill="both", expand=True)
        self.select_world_in_sidebar()
        self.refresh()

    def select_world_in_sidebar(self):
        index = self.world_names.index(self.world)
        self.world_list.selection_clear(0, "end")
        self.world_list.selection_set(index)
        self.world_list.activate(index)
        self.world_list.see(index)

    def deactivate(self):
        self.visible = False
        if self.world_parent is not None:
            self.sidebar.pack_forget()
        self.clear_preview()

    def choose_world(self, _):
        selection = self.world_list.curselection()
        if selection:
            self.set_world(self.world_names[selection[0]])

    def set_world(self, world):
        if world != self.world:
            self.world = world
            self.clear_preview()
            self.select_world_in_sidebar()
            self.query.set("")
            self.save()
            self.refresh()

    def refresh(self):
        self.data.request("world", WORLDS[self.world])
        self.render_world()

    def poll(self):
        changes = self.data.consume(check_catalog=self.visible or self.profile()["pin"] is not None)
        world_key = WORLDS[self.world]
        if self.visible:
            rewards_changed = (self.catalog_revision != self.data.catalog_mtime
                               or any(kind == "experience" for kind, _ in changes))
            if rewards_changed:
                self.catalog_revision = self.data.catalog_mtime
                self.rows.schedule_paint()
            if ("world", world_key) in changes:
                fresh = self.data.read("world", world_key) or ()
                if self.quest and not any(quest == self.quest for quest in fresh):
                    self.clear_preview()
                self.render_world()
            elif self.data.read("world", world_key) is None:
                self.data.request("world", world_key)
            if self.quest is not None:
                self.data.request("objectives", self.quest.id)
                if rewards_changed or ("objectives", self.quest.id) in changes:
                    self.render_preview()
        return changes

    def render_world(self, *, keep_position=False):
        key = WORLDS[self.world]
        quests = self.data.read("world", key)
        error = self.data.errors.get(("world", key), "")
        if self.paper:
            self.world_title.show(self.world)
        else:
            self.world_title.configure(text=self.world)
        complete = self.profile()["done"]
        pinned = self.profile()["pin"]
        if quests is None:
            message = error or "Loading quests…"
            visible = ()
        else:
            visible = tuple(quest for quest in filter_quests(quests, self.query.get())
                            if not self.show_remaining.get() or quest.id not in complete)
            message = "" if visible else "No quests match your filters."
            if error and visible and key not in self.data.catalog["world"]:
                message = "Showing cached quest data."
        self.notice.configure(text=message)
        self.rows.show(visible, complete, pinned[1] if pinned else None, keep_position=keep_position)
        self.completion = sum(quest.id in complete for quest in quests or ()), len(quests or ())
        done, total = self.completion
        self.progress_label.configure(text=world_progress(done, total))
        self.draw_progress()
        if self.quest:
            self.update_pin_button()

    def draw_progress(self):
        canvas = self.progress
        canvas.delete("meter")
        width = canvas.winfo_width()
        done, total = self.completion
        if width > 10:
            height = int(canvas.cget("height")) - 1
            rounded(canvas, 1, 1, width - 1, height, radius=5, fill="#E4D1A4" if self.paper else skin.field,
                    outline=PAPER_RULE if self.paper else skin.border, tags="meter")
            if done and total:
                end = min(width - 1, max(8, round(width * done / total)))
                accent = "#298970" if self.paper else skin.accent
                rounded(canvas, 1, 1, end, height, radius=5, fill=accent, outline=accent, tags="meter")

    def toggle(self, quest):
        self.toggle_completion(self.world, quest.id)

    def toggle_completion(self, world, quest_id):
        done = self.profile()["done"]
        if quest_id in done:
            done.remove(quest_id)
        else:
            quests = self.data.read("world", WORLDS[world]) or ()
            for index, quest in enumerate(quests):
                if quest.id == quest_id:
                    done.update(item.id for item in quests[:index + 1])
                    break
            else:
                self.data.request("world", WORLDS[world])
                return
        self.save()
        self.render_world(keep_position=True)

    def schedule_preview(self, quest):
        if self.preview_job is not None:
            self.after_cancel(self.preview_job)
            self.preview_job = None
        if quest is None:
            self.schedule_hide()
        else:
            self.cancel_hide()
            if quest != self.quest:
                self.preview_job = self.after(95, lambda: self.open_preview(quest))

    def open_preview(self, quest):
        self.preview_job = None
        self.quest = quest
        self.data.request("objectives", quest.id)
        self.render_preview()

    def cancel_hide(self):
        if self.hide_job is not None:
            self.after_cancel(self.hide_job)
            self.hide_job = None

    def schedule_hide(self):
        self.cancel_hide()
        if self.quest is not None:
            self.hide_job = self.after(220, self.dismiss_preview)

    def dismiss_preview(self):
        self.hide_job = None
        x, y = self.winfo_pointerxy()
        widget = self.winfo_containing(x, y)
        if widget is None or not str(widget).startswith(str(self.preview) + ".") and widget != self.preview:
            self.clear_preview()

    def clear_preview(self):
        if self.preview_job is not None:
            self.after_cancel(self.preview_job)
            self.preview_job = None
        self.cancel_hide()
        self.quest = None
        self.preview.place_forget()

    def render_preview(self):
        if self.quest is None:
            return
        quest = self.quest
        goals, message = self.objective_state(quest.id)
        self.preview_title.configure(text=f"#{quest.number:02d}  {quest.title}")
        self.preview_xp.configure(text=xp_text(self.data.experience(quest.id)))
        self.objectives.show(goals, message, self.is_boss)
        self.update_pin_button()
        self.position_preview()

    def objective_state(self, quest_id):
        goals = self.data.read("objectives", quest_id)
        error = self.data.errors.get(("objectives", quest_id), "")
        if goals is None:
            return None, error or "Loading objectives…"
        return goals, "The source lists no objectives for this quest."

    def position_preview(self):
        if self.quest is None:
            return
        available = self.preview_space.winfo_height()
        if available < 45:
            return
        goals = self.data.read("objectives", self.quest.id)
        height = min(available, max(165, min(360, 132 + 38 * len(goals or ()))))
        # The leading edge stays near its row while long lists remain independently scrollable.
        index = self.rows.rows.index(self.quest) if self.quest in self.rows.rows else 0
        y = round(index * self.rows.ROW_HEIGHT - self.rows.canvasy(0))
        y = min(max(0, y), available - height)
        self.preview.place(x=0, y=y, relwidth=1, height=height)

    def update_pin_button(self):
        pin = self.profile()["pin"]
        active = pin is not None and pin[1] == self.quest.id
        self.pin_button.configure(text="Unpin" if active else "Pin in game")

    def toggle_pin(self):
        if self.quest is not None:
            self.toggle_quest_pin(self.quest)

    def toggle_quest_pin(self, quest):
        profile = self.profile()
        pin = profile["pin"]
        profile["pin"] = None if pin and pin[1] == quest.id else [self.world, quest.id, quest.title, quest.number]
        self.save()
        self.render_world()

    def open_source(self):
        if self.quest:
            webbrowser.open(f"{BASE}/quest/{self.quest.id}")

    def unpin(self):
        self.profile()["pin"] = None
        self.save()
        self.render_world()

    def next_pin(self):
        pin = self.profile()["pin"]
        if pin is None:
            return None
        world, quest_id, _, _ = pin
        quests = self.data.read("world", WORLDS[world]) or ()
        passed = False
        for quest in quests:
            if passed and quest.id not in self.profile()["done"]:
                return [world, quest.id, quest.title, quest.number]
            passed = passed or quest.id == quest_id
        return None

    def pin_next(self):
        if pin := self.next_pin():
            self.profile()["pin"] = pin
            self.save()
            self.render_world()


class InGameQuestBrowser(tk.Frame):
    def __init__(self, parent, tracker, on_creature, on_close, placement, *, compact=False):
        super().__init__(parent, bg=skin.panel)
        self.tracker = tracker
        self.on_close = on_close
        self.compact = compact
        self.world = None
        self.quest = None
        self.preview_job = None
        self.list_key = None
        self.preview_key = None
        self.text_font = tkfont.Font(self, family=skin.font, size=12)
        self.text_size = 12

        bar = tk.Frame(self, bg=skin.panel)
        bar.pack(fill="x", padx=10, pady=(5, 2))
        self.heading = label(bar, "World" if compact else "Quests", size=10 if compact else 16, display=True)
        self.heading.pack(side="left")
        placement.bind(bar, self.heading)
        if not compact:
            ttk.Button(bar, text="\u00d7", width=2, style="Window.TButton",
                       command=on_close).pack(side="right")
        self.world_button = ttk.Button(bar, style="Link.TButton", command=self.toggle_worlds)
        self.world_button.pack(side="right", padx=(4, 2))
        self.progress = label(self, size=9, color=skin.muted, anchor="w")
        self.progress.pack(fill="x", padx=12, pady=(0, 5))
        self.query = tk.StringVar(self)
        self.search = SearchBox(self, self.query, placeholder="Quest name or #", text_font=self.text_font)
        self.search.pack(fill="x", padx=9, pady=(0, 5))
        for widget in (self.search, self.search.hint, self.search.entry):
            widget.bind("<Button-1>", self.focus_search, add="+")

        self.body = tk.Frame(self, bg=skin.panel)
        self.body.pack(fill="both", expand=True, padx=9, pady=(0, 8))
        self.body.columnconfigure(0, weight=11, uniform="quests")
        self.body.columnconfigure(1, weight=9, uniform="quests")
        self.body.rowconfigure(0, weight=1)
        listing = tk.Frame(self.body, bg=skin.panel)
        listing.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        listing.columnconfigure(0, weight=1)
        listing.rowconfigure(0, weight=1)
        self.rows = QuestRows(listing, self.schedule_preview, self.toggle_completion, tracker.data.experience)
        self.rows.grid_with_scrollbar(listing)
        self.rows.bind("<Button-1>", self.select_row, add="+")

        details = self.details = tk.Frame(self.body, bg=skin.panel)
        details.grid(row=0, column=1, sticky="nsew")
        details.columnconfigure(0, weight=1)
        details.rowconfigure(2, weight=1)
        self.title = label(details, size=12, display=True, anchor="w", justify="left")
        self.title.grid(row=0, column=0, columnspan=2, sticky="ew", padx=3, pady=(1, 3))
        label(details, "Objectives", size=9, color=skin.accent, anchor="w").grid(
            row=1, column=0, sticky="ew", padx=3)
        self.reward = label(details, size=9, color=skin.muted, anchor="e")
        self.reward.grid(row=1, column=0, sticky="e", padx=3)
        self.objectives = ObjectiveList(details, on_creature)
        self.objectives.grid(row=2, column=0, sticky="nsew", padx=(2, 0))
        attach_scrollbar(details, self.objectives, row=2, column=1, padx=(0, 2))
        self.pin_button = ttk.Button(details, style="Sync.TButton", command=self.toggle_pin)
        self.pin_button.grid(row=3, column=0, sticky="w", padx=2, pady=(2, 0))
        details.bind("<Configure>", lambda event: self.title.configure(wraplength=max(75, event.width - 8)))
        if compact:
            ttk.Button(details, text="List", style="Link.TButton", padding=(4, 2), command=self.hide_details).grid(
                row=3, column=1, sticky="e")
            self.hide_details()

        self.world_picker = tk.Frame(self, bg=skin.panel)
        self.world_picker.columnconfigure(0, weight=1)
        self.world_picker.rowconfigure(0, weight=1)
        self.world_list = tk.Listbox(self.world_picker, bg=skin.field, fg=skin.text, selectbackground=skin.raised,
                                     selectforeground=skin.accent, font=(skin.font, 11), activestyle="none",
                                     highlightthickness=0, bd=0, exportselection=False)
        self.world_list.insert("end", *("  " + world for world in tracker.world_names))
        self.world_list.grid(row=0, column=0, sticky="nsew")
        attach_scrollbar(self.world_picker, self.world_list, row=0, column=1, padx=(3, 0))
        self.world_list.bind("<<ListboxSelect>>", self.choose_world)
        self.query.trace_add("write", lambda *_: self.refresh())
        self.bind("<Configure>", self.adjust_text_size)

    def adjust_text_size(self, event):
        dpi = USER32.GetDpiForWindow(self.winfo_id()) or 96
        size = overlay_text_size(event.width * 96 / dpi)
        if size == self.text_size:
            return
        self.text_size = size
        self.text_font.configure(size=size)
        self.heading.configure(font=(skin.display_font, max(9, size - 2) if self.compact else size + 4, "bold"))
        self.rows.title_font.configure(size=size)
        self.rows.number_font.configure(size=max(9, size - 2))
        self.rows.schedule_paint()
        self.title.configure(font=(skin.display_font, size, "bold"))
        detail_font = (skin.font, max(10, size - 1))
        self.objectives.configure(font=detail_font)
        self.world_list.configure(font=detail_font)

    def focus_search(self, _):
        handle = USER32.GetAncestor(self.winfo_toplevel().winfo_id(), 2)
        USER32.SetForegroundWindow(handle)
        self.search.entry.focus_force()

    def show_list(self):
        self.world_picker.pack_forget()
        if not self.search.winfo_manager():
            self.search.pack(fill="x", padx=9, pady=(0, 5))
        if not self.body.winfo_manager():
            self.body.pack(fill="both", expand=True, padx=9, pady=(0, 8))
        self.world_button.configure(text=f"{self.tracker.world}  \u2304")

    def toggle_worlds(self):
        if self.world_picker.winfo_manager():
            self.show_list()
        else:
            self.cancel_preview()
            self.search.pack_forget()
            self.body.pack_forget()
            self.world_picker.pack(fill="both", expand=True, padx=9, pady=(0, 8))
            index = self.tracker.world_names.index(self.tracker.world)
            self.world_list.selection_clear(0, "end")
            self.world_list.selection_set(index)
            self.world_list.see(index)
            self.world_button.configure(text="Back to quests")

    def choose_world(self, _):
        if selection := self.world_list.curselection():
            self.tracker.set_world(self.tracker.world_names[selection[0]])
            self.show_list()
            self.refresh()

    def select_row(self, event):
        index = self.rows.index_at(event.y)
        if index is not None and event.x > 37:
            self.open_preview(self.rows.rows[index])

    def schedule_preview(self, quest):
        self.cancel_preview()
        if quest is not None and quest != self.quest:
            self.preview_job = self.after(95, lambda: self.open_preview(quest))

    def cancel_preview(self):
        if self.preview_job is not None:
            self.after_cancel(self.preview_job)
            self.preview_job = None

    def open_preview(self, quest):
        self.cancel_preview()
        self.quest = quest
        if self.compact and not self.details.winfo_manager():
            self.body.columnconfigure(1, weight=9)
            self.details.grid()
        self.refresh_preview()

    def hide_details(self):
        self.details.grid_remove()
        self.body.columnconfigure(1, weight=0)
        self.quest = None

    def refresh(self):
        tracker = self.tracker
        if self.world != tracker.world:
            self.world = tracker.world
            self.cancel_preview()
            self.quest = None
            self.list_key = None
            self.show_list()
        key = WORLDS[self.world]
        tracker.data.request("world", key)
        quests = tracker.data.read("world", key)
        profile = tracker.profile()
        done = frozenset(profile["done"])
        pin = profile["pin"]
        pinned = pin[1] if pin else None
        error = tracker.data.errors.get(("world", key), "")
        query = self.query.get()
        list_key = quests, done, pinned, error, tracker.character.get(), query, tracker.data.catalog_mtime
        if list_key != self.list_key:
            self.list_key = list_key
            visible = filter_quests(quests or (), query)
            self.rows.show(visible, done, pinned)
            if quests:
                count = sum(quest.id in done for quest in quests)
                summary = world_progress(count, len(quests))
                self.progress.configure(text=f"{tracker.character.get()}  ·  {summary}" if visible
                                        else f"No matching quests  ·  {summary}")
                if self.quest not in visible and (not self.compact or self.details.winfo_manager()):
                    first = next((quest for quest in visible if quest.id not in done), visible[0] if visible else None)
                    self.quest = next((quest for quest in visible if quest.id == pinned), first)
            else:
                self.progress.configure(text=error or "Loading quests.")
                self.quest = None
        self.refresh_preview()

    def refresh_preview(self):
        tracker = self.tracker
        quest = self.quest
        if quest is not None:
            tracker.data.request("objectives", quest.id)
            goals, message = tracker.objective_state(quest.id)
        else:
            goals, message = None, ""
        pin = tracker.profile()["pin"]
        pinned = bool(quest and pin and pin[1] == quest.id)
        xp = tracker.data.experience(quest.id) if quest else None
        preview_key = quest, goals, message, pinned, xp
        if preview_key != self.preview_key:
            self.preview_key = preview_key
            self.title.configure(text=f"#{quest.number:02d}  {quest.title}" if quest else "")
            self.reward.configure(text=xp_text(xp) if quest else "")
            self.objectives.show(goals, message, tracker.is_boss)
            self.pin_button.configure(text="Unpin" if pinned else "Pin quest")
            self.pin_button.state(["!disabled"] if quest else ["disabled"])

    def toggle_pin(self):
        if self.quest is not None:
            self.tracker.toggle_quest_pin(self.quest)
            if self.tracker.profile()["pin"] is not None:
                self.on_close()
            else:
                self.refresh()

    def toggle_completion(self, quest):
        self.tracker.toggle_completion(self.world, quest.id)
        self.refresh()


class InGameQuest:
    def __init__(self, root, tracker, on_creature, on_return):
        self.tracker = tracker
        self.window = tk.Toplevel(root, bg=skin.panel)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.hwnd = None
        self.bounds = None
        self.content_key = None
        self.browsing = False
        self.presented = None
        self.position = None
        self.on_return = on_return
        self.placement = OverlayPlacement(self.move)
        panel = RoundedPanel(self.window)
        panel.pack(fill="both", expand=True)
        self.launcher = ttk.Button(panel.content, text="Quests", style="Sync.TButton",
                                   command=self.open_browser, takefocus=False)
        self.browser = InGameQuestBrowser(panel.content, tracker, on_creature, self.close_browser, self.placement)
        self.window.bind("<Escape>", lambda _: self.close_browser())
        card = self.pinned = tk.Frame(panel.content, bg=skin.panel)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(2, weight=1)
        self.kicker = label(card, color=skin.accent, anchor="w")
        self.kicker.grid(row=0, column=0, sticky="ew", padx=12, pady=(7, 0))
        ttk.Button(card, text="Quests", command=self.open_browser, style="Link.TButton").grid(
            row=0, column=1, sticky="e")
        ttk.Button(card, text="×", width=2, style="Window.TButton", command=tracker.unpin).grid(
            row=0, column=2, padx=(0, 5), sticky="e")
        self.title = label(card, size=14, display=True, anchor="w", justify="left")
        self.title.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12)
        self.placement.bind(self.kicker, self.title)
        self.xp = label(card, color=skin.muted, anchor="w")
        self.xp.grid(row=2, column=0, columnspan=3, sticky="ew", padx=12)
        card.rowconfigure(2, weight=0)
        card.rowconfigure(3, weight=1)
        self.objectives = ObjectiveList(card, on_creature)
        self.objectives.grid(row=3, column=0, columnspan=2, sticky="nsew", padx=(10, 0))
        attach_scrollbar(card, self.objectives, row=3, column=2, padx=(0, 6))
        actions = tk.Frame(card, bg=skin.panel)
        actions.grid(row=4, column=0, columnspan=3, sticky="ew", padx=9, pady=(3, 8))
        self.complete_button = ttk.Button(actions, command=self.toggle_complete, style="Sync.TButton")
        self.complete_button.pack(side="left")
        self.next_button = ttk.Button(actions, text="Next quest →", command=tracker.pin_next, style="Link.TButton")
        self.next_button.pack(side="right")

    def toggle_complete(self):
        pin = self.tracker.profile()["pin"]
        if pin:
            self.tracker.toggle_completion(pin[0], pin[1])

    def open_browser(self):
        self.browsing = True
        if self.position:
            self.show(*self.position)

    def close_browser(self):
        self.browser.cancel_preview()
        self.browser.show_list()
        self.browsing = False
        if self.position:
            self.show(*self.position)
        if self.active():
            self.on_return()

    def active(self):
        return self.bounds is not None and USER32.GetForegroundWindow() == self.hwnd

    def refresh_pinned(self, pin):
        world, quest_id, title, number = pin
        self.tracker.data.request("world", WORLDS[world])
        self.tracker.data.request("objectives", quest_id)
        goals, message = self.tracker.objective_state(quest_id)
        done = quest_id in self.tracker.profile()["done"]
        xp = self.tracker.data.experience(quest_id)
        key = (*pin, goals, message, done, xp, self.tracker.next_pin())
        if self.content_key != key:
            self.kicker.configure(text=f"{world}   ·   QUEST #{number:02d}")
            self.title.configure(text=title)
            self.xp.configure(text=xp_text(xp))
            self.objectives.show(goals, message, self.tracker.is_boss)
            self.complete_button.configure(text="✓ Complete   ·   Undo" if done else "Mark as complete")
            self.next_button.state(["!disabled"] if key[-1] else ["disabled"])
            self.content_key = key
        return min(360, max(180, 132 + 37 * len(goals or ())))

    def show(self, client, dpi):
        self.position = client, dpi
        left, top, right, bottom = client
        scale = dpi / 96
        margin = round(12 * scale)
        x, y = left + margin, top + round(104 * scale)
        available = bottom - top - 2 * margin
        half = (right - left) // 2 - 2 * margin
        browser_width = min(round(560 * scale), max(round(380 * scale), half), right - left - 2 * margin)
        pin = self.tracker.profile()["pin"]
        if self.browsing:
            view, width, height = self.browser, browser_width, min(round(490 * scale), available)
            self.browser.refresh()
        elif pin and half >= 225 and available >= 155:
            view, width = self.pinned, min(round(360 * scale), half)
            height = min(round(self.refresh_pinned(pin) * scale), available)
        else:
            view, width, height = self.launcher, round(99 * scale), min(round(37 * scale), available)
        if height < 25 or width > right - left - 2 * margin:
            self.hide()
            return
        if self.presented is not view:
            if self.presented is not None:
                self.presented.pack_forget()
            self.presented = view
            view.pack(fill="both", expand=True)
        x, y = self.placement.locate(client, width, height, (x, y))
        bounds = x, y, width, height
        if self.bounds != bounds:
            self.title.configure(wraplength=width - 29)
            self.window.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
            self.window.update_idletasks()
            if self.hwnd is None:
                self.hwnd = overlay_handle(self.window, click_through=False)
            set_window_corners(self.hwnd, width, height, round(13 * scale))
            place_overlay(self.hwnd, *bounds)
            self.bounds = bounds

    def move(self, x, y):
        if self.bounds is not None:
            self.bounds = x, y, *self.bounds[2:]
            place_overlay(self.hwnd, *self.bounds)

    def hide(self):
        self.position = None
        self.browser.cancel_preview()
        self.placement.hide()
        if self.bounds is not None:
            USER32.ShowWindow(self.hwnd, 0)
            self.bounds = None

    def capture_exclusion(self):
        if self.bounds is not None:
            x, y, width, height = self.bounds
            return x, y, x + width, y + height
