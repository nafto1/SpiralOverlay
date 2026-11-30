import json
import os
import queue
import threading
import time
import tkinter as tk
import webbrowser
from collections import Counter, OrderedDict
from dataclasses import asdict
from http.client import HTTPException
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.error import HTTPError

from PIL import Image, ImageGrab

from catalog import Catalog, fetch_codex, name_key
from chrome import (
    OVERLAY_HOTKEY_ID, OVERLAY_PAGE_DOWN, OVERLAY_PAGE_UP, OverlayHotkey, WindowChrome,
    set_taskbar_identity,
)
from appearance import APPEARANCES, PAPER, PAPER_ACCENT, PAPER_INK, PAPER_MUTED, PAPER_RULE, PAPER_SELECTION, skin
from battle_plan import BattlePlanPanel, battle_steps
from interface import (
    BossList, DetailTransition, DossierHeader, InGameSearch, ModePicker, Overlay, OverlayPreferences,
    OverlaySettings, RegionDialog,
    RoundedPanel, SearchBox, StatTile, SmoothTextScroll,
    add_logo, attach_scrollbar, boss_stats, configure_theme, glyph_photo, insert_cheat, insert_stat,
    navigation_photo, stat_label_icon,
)
from portraits import load_portrait, mob_page
from quest_view import InGameQuest, InGameQuestBrowser, QuestTracker
from vision import (
    DEFAULT_REGION, ENEMY_LIMIT, USER32, WindowsOCR, active_game, capture,
    enable_per_monitor_dpi, exclusive_fullscreen, find_game_window, focus_game_window, game_geometry,
    read_game_frame, read_target_panels, region_box,
)
from wizard404 import HAUNTED_MINION, combined_bosses, lookup


APP_FOLDER = Path(os.getenv("LOCALAPPDATA", Path.home())) / "Wizard101BossOverlay"
CONFIG_FILE = APP_FOLDER / "settings.json"
DEFAULT_CATALOG = Path(__file__).with_name("bosses.json")
CODEX_CACHE = APP_FOLDER / "bosses.json"
MOB_CACHE = APP_FOLDER / "wizard404.json"
POLL_MS = 160
SCAN_SECONDS = 1.5
COMBAT_GRACE_SECONDS = 16
DUEL_MISSES = 3


def read_config():
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def valid_region(value):
    if not isinstance(value, (tuple, list)) or len(value) != 4 or any(type(item) is not int for item in value):
        return False
    left, top, right, bottom = value
    return 0 <= left < right <= 100 and 0 <= top < bottom <= 100 and right - left >= 10 and bottom - top >= 10


def read_mob_cache():
    try:
        rows = json.loads(MOB_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(rows, list):
        return {}
    return {str(row["id"]): row for row in rows if isinstance(row, dict)
            and str(row.get("id", "")).isdecimal() and isinstance(row.get("name"), str)}


class Detection:
    def __init__(self):
        self.counts = Counter()
        self.confirmed = ()
        self.sightings = {}

    def update(self, groups, opponents):
        self.counts = Counter({group: self.counts[group] + 1 for group in groups})
        self.confirmed = tuple(dict.fromkeys((*self.confirmed, *(
            group for group, count in self.counts.items() if count >= 2))))
        self.sightings.update(dict.fromkeys(opponents))


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("SpiralOverlay")
        icon = Path(__file__).with_name("SpiralBossOverlay.ico")
        if icon.is_file():
            self.root.iconbitmap(default=str(icon))
        width = min(1120, self.root.winfo_screenwidth() - 48)
        height = min(785, self.root.winfo_screenheight() - 90)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(790, width), min(560, height))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.config = read_config()
        if not isinstance(self.config, dict):
            self.config = {}
        skin.select(self.config.get("appearance"))
        configure_theme(root)
        self.chrome = WindowChrome(root, icon)
        self.overlay_save_job = None
        region = self.config.get("region")
        self.region = tuple(region) if valid_region(region) else DEFAULT_REGION
        if self.region == (3, 7, 97, 76):
            self.region = DEFAULT_REGION
        self.catalog = None
        self.boss_catalog = Catalog(())
        self.boss_indices = ()
        self.codex = None
        self.mob_records = read_mob_cache()
        self.mob_jobs = queue.Queue()
        self.mob_results = queue.Queue()
        self.mob_requested = {}
        self.mob_pending = set()
        self.mob_aliases = {}
        self.search_timer = None
        self.portrait_jobs = queue.Queue(maxsize=1)
        self.portrait_results = queue.SimpleQueue()
        self.portraits = OrderedDict()
        self.portrait_key = None
        self.portraits_pending = set()
        self.portrait_retry_after = {}
        self.loaded_path = None
        self.download_pending = False
        self.download_results = queue.Queue()
        self.last_game_frame = None
        self.pinned = None
        self.manual_index = None
        self.manual_search_job = None
        self.game_hwnd = None
        self.connected_game = None
        self.exclusive_game = False
        self.next_window_check = 0
        self.last_combat = None
        self.missed_duel_scans = 0
        self.combat_opponents = ()
        self.last_game_result = None
        self.scan_kind = None
        self.last_read = None
        self.last_read_error = False
        self.indicator_state = None
        self.generation = 0
        self.next_scan = 0
        self.detection = Detection()
        self.recent_groups = ()
        self.job = queue.Queue()
        self.result = queue.Queue()
        self.worker = threading.Thread(target=self.read_frames, daemon=True)
        self.worker.start()
        threading.Thread(target=self.read_mobs, daemon=True).start()
        threading.Thread(target=self.read_portraits, daemon=True).start()
        self.automatic = tk.BooleanVar(value=self.config.get("automatic", True) is not False)
        self.overlay_enabled = tk.BooleanVar(value=self.config.get("overlay_enabled") is not False)
        self.hotkey = OverlayHotkey()
        self.status = tk.StringVar(value="Loading battle data.")
        self.results_label = tk.StringVar(value="Browse creatures")
        self.query = tk.StringVar()
        self.indices = ()
        self.presented_boss = None
        self.create_views("quests" if skin.key == "journal" else "creatures")
        self.query.trace_add("write", self.search_changed)
        self.root.bind("<Control-f>", self.focus_search)
        self.root.bind("<Configure>", self.update_maximize_button, add="+")
        self.root.bind("<Button-1>", lambda event: self.mode_picker.dismiss_on_click(event), add="+")
        saved_path = self.config.get("catalog")
        for candidate in (Path(saved_path) if isinstance(saved_path, str) and saved_path else None, CODEX_CACHE, DEFAULT_CATALOG):
            if candidate is not None and candidate.is_file() and self.load_catalog(candidate, report=False):
                break
        if self.catalog is None:
            self.rebuild_catalog()
        self.root.after_idle(lambda: self.download_catalog(on_startup=True))
        self.root.after(POLL_MS, self.poll)

    def create_views(self, start_tab, quest_data=None):
        self.overlay = Overlay(self.root, self.resize_overlay)
        self.manual_search = InGameSearch(
            self.root, self.manual_query_changed, self.choose_manual_creature, self.leave_manual_search,
            self.close_manual_creature, lambda: self.set_overlay_enabled(False), self.open_quests_from_search,
            self.schedule_overlay_save, self.config.get("manual_panel_sizes"),
        )
        self.build_ui(start_tab, quest_data)
        self.panel_positions = {
            "search": self.manual_search.placement,
            "quests": self.in_game_quest.placement,
            "creature": self.overlay.placement,
        }
        positions = self.config.get("overlay_positions")
        for name, placement in self.panel_positions.items():
            if isinstance(positions, dict):
                placement.restore(positions.get(name))
            placement.on_finish = self.schedule_overlay_save

    def update_maximize_button(self, event):
        if event.widget is self.root:
            self.maximize_button.configure(text="❐" if self.root.state() == "zoomed" else "□")

    def choose_appearance(self):
        menu = tk.Menu(self.root, tearoff=False, bg=skin.panel, fg=skin.text, activebackground=skin.raised,
                       activeforeground=skin.text, selectcolor=skin.accent, font=(skin.font, 10))
        current = tk.StringVar(menu, value=skin.key)
        for key, appearance in APPEARANCES.items():
            menu.add_radiobutton(label=appearance.title, variable=current, value=key,
                                 command=lambda key=key: self.change_appearance(key))
        menu.bind("<Unmap>", lambda _: menu.after_idle(menu.destroy))
        try:
            menu.tk_popup(self.appearance_button.winfo_rootx(),
                          self.appearance_button.winfo_rooty() + self.appearance_button.winfo_height())
        finally:
            menu.grab_release()

    def change_appearance(self, key):
        if key == skin.key:
            return
        self.save_config()
        selected = self.selected_index()
        quests_open = self.manual_search.quests_open
        minimized = self.manual_search.minimized
        manual_query = self.manual_search.query.get()
        quest_query = self.quest_tracker.query.get()
        quest_data = self.quest_tracker.data
        self.quest_tracker.deactivate()
        self.inline_quests.cancel_preview()
        self.details_scroll.stop()
        self.details_transition.stop()
        self.dossier.stop_transition()
        for rows in (self.quest_tracker.rows, self.inline_quests.rows, self.in_game_quest.browser.rows):
            rows.stop_updates()
        for listing in (self.names, self.manual_search.result_list):
            listing.stop_scroll()
            listing.stop_accent()
        for objectives in (self.quest_tracker.objectives, self.inline_quests.objectives,
                           self.in_game_quest.browser.objectives, self.in_game_quest.objectives):
            objectives.scroller.stop()
        self.manual_search.hide()
        self.in_game_quest.hide()
        self.overlay.hide()
        for window in (self.manual_search.window, self.in_game_quest.window, self.overlay.window,
                       self.overlay.navigator, self.overlay.grip_window):
            window.destroy()
        if self.overlay.outline is not None:
            self.overlay.outline[0].destroy()
        self.mode_picker.popup.destroy()
        self.shell.destroy()
        skin.select(key)
        self.config["appearance"] = skin.key
        configure_theme(self.root)
        self.presented_boss = self.portrait_key = self.indicator_state = None
        self.indices = ()
        self.create_views("quests" if skin.key == "journal" else "creatures", quest_data)
        self.refresh_list()
        if selected in self.indices:
            self.names.select(selected)
        self.manual_search.query.set(manual_query)
        self.manual_search.set_quests_open(quests_open)
        self.manual_search.set_minimized(minimized)
        self.quest_tracker.query.set(quest_query)
        self.update_indicators()
        self.save_config()

    def build_ui(self, start_tab, quest_data=None):
        shell = self.shell = ttk.Frame(self.root)
        shell.pack(fill="both", expand=True)
        header = ttk.Frame(shell, style="Bar.TFrame", padding=(14, 6, 8, 6))
        header.pack(fill="x")
        if skin.key != "journal":
            logo = add_logo(header, size=53)
            brand = ttk.Label(header, text="SpiralOverlay", style="WindowBrand.TLabel")
            brand.pack(side="left")
            self.chrome.bind_drag(header, logo, brand)
        else:
            self.chrome.bind_drag(header)
        ttk.Button(header, text="×", width=3, style="Close.TButton", command=self.close).pack(side="right")
        self.maximize_button = ttk.Button(header, text="□", width=3, style="Window.TButton",
                                         command=self.chrome.toggle_maximize)
        self.maximize_button.pack(side="right")
        ttk.Button(header, text="−", width=3, style="Window.TButton",
                   command=self.root.iconify).pack(side="right")
        tk.Frame(header, height=26, width=1, bg=skin.border).pack(side="right", padx=8)
        ttk.Button(header, text="↗  Return to game", style="Game.TButton", command=self.return_to_game).pack(
            side="right", padx=(0, 8))
        self.appearance_button = ttk.Button(header, text=f"{skin.title}  ▾", style="Sync.TButton",
                                             command=self.choose_appearance)
        self.appearance_button.pack(side="right", padx=(0, 8))
        ttk.Button(header, text="⚙", width=3, style="Window.TButton", command=self.toggle_controls).pack(
            side="right", padx=(0, 8))
        tk.Frame(shell, bg=skin.border, height=1).pack(fill="x")

        workspace = ttk.Frame(shell)
        self.workspace = workspace
        journal_rail = None
        rail = None
        if skin.key != "astral":
            rail = tk.Frame(workspace, bg=skin.panel, width=222 if skin.key == "journal" else 62)
            rail.pack(side="left", fill="y")
            rail.pack_propagate(False)
            tk.Frame(workspace, bg=skin.border, width=1).pack(side="left", fill="y")
        if skin.key == "journal":
            journal_rail = rail
            masthead = tk.Frame(rail, bg=skin.panel, pady=18)
            masthead.pack(fill="x")
            mark = add_logo(masthead, size=64)
            mark.pack_forget()
            mark.pack()
            wordmark = tk.Label(masthead, text="SpiralOverlay", bg=skin.panel, fg=skin.text,
                                font=(skin.display_font, 18, "bold"), bd=0)
            wordmark.pack(pady=(6, 5))
            self.chrome.bind_drag(masthead, mark, wordmark)
            navigation = ttk.Frame(rail, style="Bar.TFrame", padding=(9, 6))
        else:
            navigation = ttk.Frame(shell, style="Bar.TFrame", padding=(12, 7))
        navigation.pack(fill="x")
        self.tabs = {}
        for name, title in (("creatures", "Creatures"), ("quests", "Quests")):
            image = navigation_photo(navigation, name, 22)
            button = ttk.Button(navigation, text=title, width=14, image=image, compound="left",
                                command=lambda name=name: self.show_tab(name))
            if journal_rail is not None:
                button.pack(fill="x", pady=(0, 6))
            else:
                button.pack(side="left", padx=(0, 9))
            self.tabs[name] = button
        if skin.key == "graphite":
            for symbol, action in (("⌂", lambda: self.show_tab("creatures")),
                                   ("▤", lambda: self.show_tab("quests")),
                                   ("☆", self.pin_selection), ("⚙", self.toggle_controls)):
                ttk.Button(rail, text=symbol, style="Window.TButton", width=3, command=action).pack(
                    fill="x", padx=9, pady=(9, 0))
        pages = ttk.Frame(workspace)
        pages.pack(side="left", fill="both", expand=True)
        pages.rowconfigure(0, weight=1)
        pages.columnconfigure(0, weight=1)
        work = self.creature_page = ttk.Frame(pages)
        work.grid(row=0, column=0, sticky="nsew")
        work.columnconfigure(0, minsize=302)
        work.columnconfigure(2, weight=1)
        work.rowconfigure(0, weight=1)

        def size_sidebar(event):
            width = max(205, min(352, round(event.width * (.30 if skin.key == "graphite" else .29))))
            if work.columnconfigure(0)["minsize"] != width:
                work.columnconfigure(0, minsize=width)

        work.bind("<Configure>", size_sidebar)
        if skin.key == "graphite":
            browser_panel = RoundedPanel(work)
            browser_panel.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=(13, 12))
            browser = browser_panel.content
            browser.configure(padx=12, pady=14)
        else:
            browser = tk.Frame(work, bg=skin.panel, padx=13, pady=16)
            browser.grid(row=0, column=0, sticky="nsew")
            tk.Frame(work, bg=skin.border, width=1).grid(row=0, column=1, sticky="ns")
        browser.columnconfigure(0, weight=1)
        browser.rowconfigure(4, weight=1)
        search = SearchBox(browser, self.query, placeholder="Find a creature" if skin.key == "graphite" else "Search creatures…")
        search.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        self.search_entry = search.entry
        self.search_entry.bind("<Return>", self.pin_first)
        ttk.Label(browser, textvariable=self.results_label, style="Results.TLabel").grid(
            row=3, column=0, sticky="sw", pady=(0, 5))
        self.names = BossList(browser)
        self.names.grid(row=4, column=0, sticky="nsew")
        attach_scrollbar(browser, self.names, row=4, column=1)
        self.names.bind("<<BossSelected>>", self.select_boss)
        self.names.bind("<Double-1>", self.pin_selection)
        self.names.bind("<Return>", self.pin_selection)
        paper = skin.key == "journal"
        detail_bg, detail_ink, detail_muted, detail_rule, detail_accent, detail_selection = (
            (PAPER, PAPER_INK, PAPER_MUTED, PAPER_RULE, PAPER_ACCENT, PAPER_SELECTION) if paper else
            (skin.panel, skin.text, skin.muted, skin.border, skin.accent, skin.selection)
        )
        dossier_panel = RoundedPanel(work, paper=paper)
        dossier_panel.grid(row=0, column=2, sticky="nsew", padx=(12, 12), pady=(13, 12))
        card = dossier_panel.content
        card.columnconfigure(0, weight=1)
        card.rowconfigure(3, weight=1)
        self.dossier = DossierHeader(card, paper=paper)
        self.dossier.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.battle_plan = BattlePlanPanel(card, self.select_battle_step)
        self.plan_enabled = False
        self.plan_extras = False

        def size_header(event):
            height = max(110, min(172 if paper else 270, event.height - 282))
            if int(self.dossier.cget("height")) != height:
                self.dossier.configure(height=height)

        card.bind("<Configure>", size_header)
        self.stat_tiles = tk.Frame(card, bg=detail_bg)
        self.stat_tiles.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(16, 6))
        self.cheat_header = tk.Frame(card, bg=detail_bg)
        self.cheat_header.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18, pady=(11, 0))
        tk.Label(self.cheat_header, text="Cheat mechanics", font=(skin.display_font, 18, "bold"),
                 bg=detail_bg, fg=detail_ink, bd=0).pack(side="left", padx=(0, 12))
        tk.Frame(self.cheat_header, height=1, bg=detail_rule).pack(side="left", fill="x", expand=True)
        self.details = tk.Text(card, wrap="word", width=26, height=5, font=(skin.font, 12),
                               padx=18, pady=8, bd=0, highlightthickness=0, bg=detail_bg, fg=detail_ink,
                               selectbackground=detail_selection, selectforeground=detail_ink, cursor="arrow")
        self.details.grid(row=3, column=0, sticky="nsew", pady=(0, 1))
        self.details_scroll = SmoothTextScroll(self.details)
        self.details_transition = DetailTransition(self.details, paper=paper)
        self.details_bar = attach_scrollbar(
            card, self.details, row=3, column=1, padx=(0, 7), pady=9,
            style="Paper.Vertical.TScrollbar" if paper else "Vertical.TScrollbar")
        self.details.tag_configure("meta", foreground=detail_muted, spacing3=9)
        self.details.tag_configure("section", foreground=detail_ink, font=(skin.display_font, 18, "bold"), spacing3=10)
        self.details.tag_configure("stat", font=(skin.font, 11, "bold"), foreground=detail_ink)
        self.details.tag_configure("value", foreground=detail_muted)
        self.details.tag_configure("bullet", foreground=detail_accent)
        self.details.tag_configure("cheat", foreground=detail_ink, lmargin2=18, spacing3=6)
        card_actions = ttk.Frame(card, style="Paper.TFrame" if paper else "Panel.TFrame", padding=(16, 8, 16, 17))
        card_actions.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.pin_button = ttk.Button(card_actions, text="Pin to overlay", width=22 if skin.key == "graphite" else 16,
                                     style="PaperPrimary.TButton" if paper else "Primary.TButton",
                                     image=glyph_photo(card_actions, "pin", 19, PAPER_INK if paper else skin.ink),
                                     compound="left",
                                     command=self.pin_selection)
        self.pin_button.pack(side="left", padx=(0, 7))
        detail_link = "PaperLink.TButton" if paper else "Link.TButton"
        self.unpin_button = ttk.Button(card_actions, text="Unpin", style=detail_link, command=self.unpin)
        self.wiki_button = ttk.Button(card_actions, text="Open source ↗", style=detail_link,
                                      command=self.open_wiki)
        self.wiki_button.pack(side="left")
        self.plan_option = ttk.Button(card_actions, text="Full mechanics", style="Link.TButton",
                                      command=self.toggle_battle_plan)

        shelf = self.controls_shelf = ttk.Frame(shell, style="Bar.TFrame")
        controls = ttk.Frame(shelf, style="Bar.TFrame", padding=(13, 8, 13, 3))
        ttk.Checkbutton(controls, text="In-game overlay", variable=self.overlay_enabled,
                        command=lambda: self.set_overlay_enabled(self.overlay_enabled.get())).pack(side="left")
        self.mode_picker = ModePicker(controls, self.root, self.automatic, self.change_mode)
        self.mode_picker.pack(side="left", padx=(8, 0))
        for label, command in (
            ("▣  Test screenshot", self.choose_image), ("⌖  Scan area", self.set_region),
        ):
            button = ttk.Button(controls, text=label, command=command)
            button.pack(side="right", padx=(7, 0))
        preferences = OverlayPreferences.from_config(self.config.get("overlay_preferences"))
        self.overlay_settings = OverlaySettings(shelf, preferences, self.schedule_overlay_save)
        settings_button = ttk.Button(controls, text="Overlay settings")
        settings_button.pack(side="right", padx=(7, 0))

        def toggle_settings():
            if self.overlay_settings.winfo_manager():
                self.overlay_settings.pack_forget()
                settings_button.configure(style="TButton")
            else:
                self.overlay_settings.pack(side="bottom", fill="x", after=controls)
                settings_button.configure(style="Game.TButton")

        settings_button.configure(command=toggle_settings)
        footer = ttk.Frame(shelf, style="Bar.TFrame", padding=(14, 2, 14, 7))
        footer.pack(side="bottom", fill="x")
        controls.pack(side="bottom", fill="x")
        workspace.pack(fill="both", expand=True)
        footer.columnconfigure(2, weight=1)
        self.connection_badge = ttk.Label(footer, style="PanelMuted.TLabel", text="○  Wizard101 not found")
        self.connection_badge.grid(row=0, column=0, sticky="w", padx=(0, 14))
        self.ocr_badge = ttk.Label(footer, style="PanelMuted.TLabel", text="○  OCR idle")
        self.ocr_badge.grid(row=0, column=1, sticky="w", padx=(0, 16))
        status = ttk.Label(footer, textvariable=self.status, style="PanelMuted.TLabel",
                           font=(skin.font, 9), wraplength=400)
        status.grid(row=0, column=2, sticky="w", padx=(0, 7))
        self.shortcut_hint = ttk.Label(footer, text="Ctrl+Shift+F8", style="PanelMuted.TLabel", font=(skin.font, 9))
        self.shortcut_hint.grid(row=0, column=3, sticky="e", padx=(0, 12))
        self.shortcut_hint.grid_remove()
        grip = tk.Label(footer, text="◢", bg=skin.panel, fg=skin.muted, cursor="size_nw_se", bd=0, padx=3)
        grip.grid(row=0, column=5, sticky="se", padx=(6, 0))
        self.chrome.bind_resize(grip)
        footer.bind("<Configure>", lambda event: status.configure(wraplength=max(105, event.width - 420)))
        self.quest_tracker = QuestTracker(pages, APP_FOLDER / "quests", self.config,
                                          self.schedule_overlay_save, self.find_quest_creature, self.quest_boss,
                                          world_parent=journal_rail, data=quest_data)
        self.quest_tracker.grid(row=0, column=0, sticky="nsew")
        self.quest_tracker.grid_remove()
        def show_quest_creature(target):
            self.find_quest_creature(target, in_game=True)

        self.in_game_quest = InGameQuest(self.root, self.quest_tracker, show_quest_creature, self.leave_manual_search)
        self.inline_quests = InGameQuestBrowser(
            self.manual_search.quest_host, self.quest_tracker, show_quest_creature,
            self.close_quests_from_search, self.manual_search.placement, compact=skin.key == "graphite",
        )
        self.inline_quests.pack(fill="both", expand=True)
        self.active_tab = None
        self.show_tab(start_tab)
        self.show_selection()

    def toggle_controls(self):
        if self.controls_shelf.winfo_manager():
            self.mode_picker.cancel()
            self.controls_shelf.pack_forget()
        else:
            self.controls_shelf.pack(side="bottom", fill="x", before=self.workspace)

    def select_battle_step(self, step):
        self.overlay.set_battle_step(step)

    def toggle_battle_plan(self):
        self.plan_extras = not self.plan_extras
        self.update_battle_view()

    def update_battle_view(self):
        show_steps = self.plan_enabled and not self.plan_extras
        if self.plan_enabled:
            self.plan_option.configure(text="Battle plan" if self.plan_extras else "Full mechanics")
            self.plan_option.pack(side="right")
        else:
            self.plan_option.pack_forget()
        if show_steps:
            for widget in (self.dossier, self.stat_tiles, self.cheat_header, self.details):
                widget.grid_remove()
            self.details_bar.grid_remove()
            self.battle_plan.grid(row=0, column=0, rowspan=4, columnspan=2, sticky="nsew")
        else:
            self.battle_plan.grid_remove()
            for widget in (self.dossier, self.stat_tiles, self.details):
                widget.grid()
            if self.presented_boss and self.presented_boss[0]:
                self.cheat_header.grid()
            if self.details.yview() != (0.0, 1.0):
                self.details_bar.grid()
            else:
                self.details_bar.grid_remove()

    def show_tab(self, name):
        if name == self.active_tab:
            return
        self.active_tab = name
        if name == "quests":
            self.creature_page.grid_remove()
            self.quest_tracker.grid()
            self.quest_tracker.activate()
        else:
            self.quest_tracker.deactivate()
            self.quest_tracker.grid_remove()
            self.creature_page.grid()
        for tab, button in self.tabs.items():
            button.configure(style="NavigationActive.TButton" if tab == name else "Navigation.TButton")
        self.tabs[name].focus_set()

    def focus_search(self, _):
        entry = self.quest_tracker.search.entry if self.active_tab == "quests" else self.search_entry
        entry.focus_set()
        return "break"

    def quest_boss(self, target):
        return name_key(target) in self.boss_catalog.aliases

    def find_quest_creature(self, target, *, in_game=False):
        if in_game and not self.automatic.get() and self.catalog is not None:
            key = name_key(target)
            index = next((index for index in self.catalog.search(target)
                          if key == name_key(self.catalog.bosses[index].name)), None)
            if index is not None:
                self.close_quests_from_search()
                self.in_game_quest.close_browser()
                self.choose_manual_creature(index)
                return
        self.show_tab("creatures")
        self.query.set(target)
        if in_game:
            self.root.deiconify()
            self.root.lift()
        self.search_entry.focus_set()

    def schedule_overlay_save(self):
        if self.overlay_save_job is not None:
            self.root.after_cancel(self.overlay_save_job)
        self.overlay_save_job = self.root.after(250, self.save_config)

    def save_config(self):
        if self.overlay_save_job is not None:
            self.root.after_cancel(self.overlay_save_job)
            self.overlay_save_job = None
        self.config["region"] = self.region
        self.config["overlay_enabled"] = self.overlay_enabled.get()
        self.config["automatic"] = self.automatic.get()
        self.config["appearance"] = skin.key
        self.config["overlay_preferences"] = asdict(self.overlay_settings.preferences())
        self.config["manual_panel_sizes"] = self.manual_search.sizes
        self.config["overlay_positions"] = {name: placement.relative for name, placement in self.panel_positions.items()
                                            if placement.relative is not None}
        try:
            APP_FOLDER.mkdir(exist_ok=True, parents=True)
            temp = CONFIG_FILE.with_suffix(".tmp")
            temp.write_text(json.dumps(self.config, ensure_ascii=False), encoding="utf-8")
            temp.replace(CONFIG_FILE)
        except OSError as error:
            self.status.set(f"Could not save settings. {error}")

    def set_overlay_enabled(self, enabled):
        self.overlay_enabled.set(enabled)
        if not enabled:
            if self.manual_search.active():
                self.leave_manual_search()
            self.manual_search.hide()
            self.overlay.hide()
            self.in_game_quest.hide()
        self.status.set("In-game overlay on." if enabled else "In-game overlay hidden.")
        self.save_config()

    def resize_overlay(self, width, height):
        if self.overlay_settings.resize_card(width, height):
            self.show_overlay(self.overlay.client, self.overlay.dpi,
                              manual=not self.automatic.get(), anchor=self.overlay.anchor)

    def change_mode(self):
        automatic = self.automatic.get()
        self.reset_detection()
        self.overlay.hide()
        if automatic:
            if self.manual_search.active():
                self.leave_manual_search()
            self.manual_search.hide()
            self.status.set("OCR boss detection is on.")
        else:
            self.status.set("Manual mode · Search from the overlay while Wizard101 is open.")
        self.save_config()

    def manual_query_changed(self):
        if self.manual_search_job is not None:
            self.root.after_cancel(self.manual_search_job)
            self.manual_search_job = None
        query = self.manual_search.query.get().strip()
        key = name_key(query)
        if len(key) >= 3 and (self.catalog is None or key not in self.catalog.aliases):
            self.manual_search_job = self.root.after(350, lambda: self.search_manual_wizard404(query))
        self.refresh_manual_search()

    def search_manual_wizard404(self, query):
        self.manual_search_job = None
        self.queue_mob(query, exact=False)
        self.refresh_manual_search()

    def refresh_manual_search(self):
        query = self.manual_search.query.get().strip()
        results = tuple((index, self.catalog.bosses[index])
                        for index in self.catalog.search(query)[:8]) if self.catalog else ()
        status = ""
        if query and not results:
            if len(name_key(query)) < 3:
                status = "Type at least three letters."
            elif self.manual_search_job is not None or (name_key(query), False) in self.mob_pending:
                status = "Searching for creatures…"
            else:
                status = "No creature matched."
        self.manual_search.set_results(results, status)

    def choose_manual_creature(self, index):
        if self.catalog is None or not 0 <= index < len(self.catalog.bosses):
            return
        self.manual_index = index
        self.overlay.reset_reading()
        self.manual_search.query.set("")
        self.queue_mob(self.catalog.bosses[index].name)
        self.leave_manual_search()

    def close_manual_creature(self):
        self.manual_index = None
        self.manual_search.query.set("")
        self.manual_search.show_close_card(False)
        self.overlay.hide()
        self.leave_manual_search()

    def leave_manual_search(self):
        if self.connected_game:
            focus_game_window(self.connected_game)
        return "break"

    def open_quests_from_search(self):
        if self.manual_search.quests_open:
            self.close_quests_from_search()
        else:
            self.in_game_quest.close_browser()
            self.in_game_quest.hide()
            self.overlay.hide()
            self.inline_quests.refresh()
            self.manual_search.set_quests_open(True)

    def close_quests_from_search(self):
        if self.manual_search.quests_open:
            self.inline_quests.cancel_preview()
            self.inline_quests.show_list()
            self.manual_search.set_quests_open(False)

    def return_to_game(self):
        hwnd = find_game_window()
        if not hwnd:
            self.status.set("Open Wizard101 to use the in-game overlay.")
            return
        self.set_overlay_enabled(True)
        if focus_game_window(hwnd):
            message = "In-game overlay on. Waiting for a duel." if self.automatic.get() else "Manual search in game."
            self.status.set(message)
        else:
            self.status.set("In-game overlay on. Click the Wizard101 window to return.")

    def check_overlay_hotkey(self, game_focused):
        if self.hotkey.available and not self.shortcut_hint.winfo_manager():
            self.shortcut_hint.grid()
        while not self.hotkey.presses.empty():
            action = self.hotkey.presses.get_nowait()
            if action == OVERLAY_HOTKEY_ID and (game_focused or self.root.focus_displayof() is not None):
                self.set_overlay_enabled(not self.overlay_enabled.get())
            elif game_focused and action in (OVERLAY_PAGE_UP, OVERLAY_PAGE_DOWN):
                self.overlay.page(-1 if action == OVERLAY_PAGE_UP else 1)

    def load_catalog(self, path, report=True):
        try:
            catalog = Catalog.load(path)
        except (OSError, ValueError) as error:
            if report:
                messagebox.showerror("Import catalog", str(error), parent=self.root)
            return False
        self.use_catalog(catalog, path, persist=report)
        return True

    def use_catalog(self, catalog, path, persist):
        self.codex = catalog
        self.loaded_path = path
        self.config["catalog"] = str(path.resolve())
        self.rebuild_catalog()
        self.status.set("Battle data ready.")
        if persist:
            self.save_config()

    def rebuild_catalog(self):
        old = self.catalog
        fallback_id = HAUNTED_MINION["id"]
        cached = self.mob_records.get(fallback_id, {})
        fallback = {**HAUNTED_MINION, **{key: value for key, value in cached.items() if value}}
        records = {**self.mob_records, fallback_id: fallback}
        bosses = combined_bosses(self.codex, records.values())
        positions = {(boss.name, boss.label): index for index, boss in enumerate(bosses)}
        pages = {page: index for index, boss in enumerate(bosses) if (page := mob_page(boss.wiki_url))}

        def new_index(index):
            if old is None or index is None:
                return None
            boss = old.bosses[index]
            return pages.get(mob_page(boss.wiki_url), positions.get((boss.name, boss.label)))

        def remap(groups):
            return [tuple(mapped for index in group if (mapped := new_index(index)) is not None)
                    for group in groups]

        selected = new_index(self.names.selected)
        self.pinned = new_index(self.pinned)
        self.manual_index = new_index(self.manual_index)
        if self.pinned is not None and not bosses[self.pinned].is_boss:
            self.pinned = None
        self.recent_groups = tuple(group for group in remap(self.recent_groups) if group)
        self.detection.confirmed = tuple(group for group in remap(self.detection.confirmed) if group)
        self.detection.counts = Counter({
            new: count for new, count in zip(remap(self.detection.counts),
                                              self.detection.counts.values()) if new
        })
        self.catalog = Catalog(bosses) if bosses else None
        self.boss_indices = tuple(index for index, boss in enumerate(bosses) if boss.is_boss)
        self.boss_catalog = Catalog(bosses[index] for index in self.boss_indices)
        self.refresh_manual_search()
        self.indices = ()
        self.names.show(())
        self.refresh_list()
        if selected in self.indices:
            self.names.select(selected)
        self.show_selection()

    def search_changed(self, *_):
        self.refresh_list()
        if self.search_timer is not None:
            self.root.after_cancel(self.search_timer)
            self.search_timer = None
        query = self.query.get().strip()
        if len(name_key(query)) >= 3:
            self.search_timer = self.root.after(450, lambda: self.search_mobs(query))

    def search_mobs(self, query):
        self.search_timer = None
        self.queue_mob(query, exact=False)

    def queue_mob(self, query, exact=True, refresh=False):
        key = (name_key(query), exact)
        now = time.monotonic()
        if (len(key[0]) < 3 or key in self.mob_pending or len(self.mob_pending) >= 8
                or (not refresh and self.mob_requested.get(key, 0) > now)):
            return
        self.mob_pending.add(key)
        self.mob_jobs.put((key, query))

    def read_mobs(self):
        retry_at = 0
        while (job := self.mob_jobs.get()) is not None:
            key, query = job
            if time.monotonic() < retry_at:
                self.mob_results.put((key, (), "Wizard404 rate limit."))
                continue
            try:
                self.mob_results.put((key, lookup(query, key[1]), ""))
            except HTTPError as error:
                if error.code == 429:
                    retry = error.headers.get("Retry-After", "") if error.headers else ""
                    retry_at = time.monotonic() + (int(retry) if retry.isdecimal() else 60)
                self.mob_results.put((key, (), str(error)))
            except (OSError, ValueError, HTTPException) as error:
                self.mob_results.put((key, (), str(error)))

    def consume_mobs(self):
        try:
            key, rows, error = self.mob_results.get_nowait()
        except queue.Empty:
            return
        self.mob_pending.discard(key)
        self.mob_requested[key] = time.monotonic() + (60 if error or not rows else 900)
        resolved_names = {name_key(row["name"]) for row in rows}
        if key[1] and len(resolved_names) == 1:
            self.mob_aliases[key[0]] = resolved_names.pop()
        if rows and any(self.mob_records.get(row["id"]) != row for row in rows):
            self.mob_records.update((row["id"], row) for row in rows)
            self.rebuild_catalog()
            try:
                APP_FOLDER.mkdir(parents=True, exist_ok=True)
                staged = MOB_CACHE.with_suffix(".tmp")
                staged.write_text(json.dumps(list(self.mob_records.values())[-500:], ensure_ascii=False),
                                  encoding="utf-8")
                staged.replace(MOB_CACHE)
            except OSError:
                self.status.set("Creature data loaded. The local cache could not be saved.")
        elif error and key[0] == name_key(self.query.get()):
            self.status.set("Online search is unavailable. Cached results are still searchable.")
        if rows and self.detection.sightings:
            self.refresh_opponents()
            self.recent_groups = self.combat_groups()
            self.refresh_list()
        self.refresh_manual_search()

    def download_catalog(self, *, on_startup=False):
        if self.download_pending:
            return
        self.download_pending = True
        self.status.set("Loading battle data…")

        def download():
            try:
                self.download_results.put((on_startup, fetch_codex(CODEX_CACHE), None))
            except (OSError, ValueError) as error:
                self.download_results.put((on_startup, None, str(error)))

        threading.Thread(target=download, daemon=True).start()

    def consume_download(self):
        try:
            on_startup, catalog, error = self.download_results.get_nowait()
        except queue.Empty:
            return
        self.download_pending = False
        if error:
            if self.codex is not None:
                self.status.set("Battle data is available from the local cache.")
            else:
                self.status.set("Boss mechanics are temporarily unavailable.")
        elif (on_startup and self.loaded_path not in (None, CODEX_CACHE, DEFAULT_CATALOG)):
            self.status.set("Battle data cache updated.")
        elif self.codex and self.codex.bosses == catalog.bosses:
            self.status.set("Battle data is up to date.")
        else:
            self.use_catalog(catalog, CODEX_CACHE, persist=True)

    def set_region(self):
        preview = self.last_game_frame
        if preview is None and (hwnd := find_game_window()):
            try:
                captured = ImageGrab.grab(window=hwnd)
                if captured.convert("L").getextrema()[1] > 12:
                    preview = captured
            except (OSError, ValueError):
                pass
        region = RegionDialog(self.root, self.region, valid_region, preview, DEFAULT_REGION).result
        if region is None:
            return
        self.region = region
        self.status.set("Scan area updated.")
        self.save_config()
        self.reset_detection()

    def choose_image(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Select a screenshot to test",
            filetypes=[("Image files", ("*.png", "*.jpg", "*.jpeg", "*.bmp", "*.webp"))],
        )
        if not path or self.scan_kind is not None:
            return
        try:
            with Image.open(path) as source:
                image = source.convert("RGB")
        except (OSError, ValueError) as error:
            messagebox.showerror("Screenshot test", str(error), parent=self.root)
            return
        self.submit(image, "image")
        self.status.set("Reading the selected screenshot…")

    def refresh_list(self, *_):
        query = self.query.get()
        if self.catalog is None:
            indices = ()
            label = "Find creatures" if query.strip() else "No cached data"
        elif query.strip():
            indices = self.catalog.search(query)
            label = "Search results" if indices else "Find creatures"
        elif self.recent_groups:
            indices = tuple(dict.fromkeys(index for group in self.recent_groups for index in group))
            label = "Detected bosses"
        else:
            indices = tuple(range(min(30, len(self.catalog.bosses))))
            label = "Browse creatures"
        self.results_label.set(label)
        if self.indices != indices:
            self.indices = indices
            self.names.show((index, self.catalog.bosses[index]) for index in indices)
            self.show_selection()

    def selected_index(self):
        return self.names.selected if self.names.selected is not None else self.pinned

    def select_boss(self, *_):
        self.show_selection()
        if self.catalog is not None and (index := self.selected_index()) is not None:
            self.queue_mob(self.catalog.bosses[index].name)

    @staticmethod
    def portrait_for(boss):
        if boss and (boss.portrait_url or mob_page(boss.wiki_url)):
            return boss.name, boss.portrait_url, boss.wiki_url
        return None

    def queue_portrait(self, boss):
        key = self.portrait_for(boss)
        if key == self.portrait_key:
            return
        self.portrait_key = key
        if key in self.portraits:
            self.portraits.move_to_end(key)
            self.dossier.show_portrait(self.portraits[key])
        else:
            self.request_portrait(key, replace_queued=True)

    def request_portrait(self, key, replace_queued=False):
        if (key is None or key in self.portraits_pending
                or self.portrait_retry_after.get(key, 0) > time.monotonic()):
            return
        if replace_queued:
            try:
                self.portraits_pending.discard(self.portrait_jobs.get_nowait())
            except queue.Empty:
                pass
        try:
            self.portrait_jobs.put_nowait(key)
        except queue.Full:
            return
        self.portraits_pending.add(key)

    def read_portraits(self):
        while (key := self.portrait_jobs.get()) is not None:
            try:
                image = load_portrait(APP_FOLDER / "portraits", *key)
            except (OSError, ValueError, HTTPException):
                image = None
            self.portrait_results.put((key, image))

    def consume_portraits(self):
        try:
            key, image = self.portrait_results.get_nowait()
        except queue.Empty:
            return
        self.portraits_pending.discard(key)
        if image is not None:
            self.portrait_retry_after.pop(key, None)
            self.portraits[key] = image
            self.portraits.move_to_end(key)
            if len(self.portraits) > 24:
                self.portraits.popitem(last=False)
        else:
            self.portrait_retry_after[key] = time.monotonic() + 60
        if key == self.portrait_key:
            self.dossier.show_portrait(image)

    def show_selection(self, *_):
        index = self.selected_index()
        boss = self.catalog.bosses[index] if self.catalog and index is not None else None
        manual = not self.automatic.get()
        self.pin_button.configure(text="Open in overlay" if manual else "Pin to overlay")
        self.pin_button.state(["!disabled"] if boss and (manual or boss.is_boss) else ["disabled"])
        if self.pinned is not None:
            self.unpin_button.pack(side="left", after=self.wiki_button)
        else:
            self.unpin_button.pack_forget()
        has_wiki = boss and boss.wiki_url.startswith(("https://", "http://"))
        self.wiki_button.state(["!disabled"] if has_wiki else ["disabled"])
        pinned = boss is not None and index == self.pinned
        presented = (boss, pinned, self.catalog is not None)
        if presented == self.presented_boss:
            return
        previous_boss = self.presented_boss[0] if self.presented_boss else None
        self.presented_boss = presented
        self.dossier.show(boss, pinned)
        self.queue_portrait(boss)
        stats = boss_stats(boss) if boss else ()
        for tile in self.stat_tiles.winfo_children():
            tile.destroy()
        for column in range(4):
            self.stat_tiles.columnconfigure(column, weight=0, uniform="")
        for column, (label, value) in enumerate(stats):
            self.stat_tiles.columnconfigure(column, weight=1, uniform="stats")
            icon = stat_label_icon(label) or (label.casefold() if label in ("HP", "Resist") else "boost")
            tile = StatTile(self.stat_tiles, label, value, icon, paper=self.dossier.paper)
            tile.configure(cursor="hand2")
            tile.bind("<Button-1>", lambda _: self.details.yview("full_stats"))
            tile.grid(row=0, column=column, sticky="nsew", padx=(0, 10))

        self.details_scroll.stop()
        self.details.config(state="normal")
        self.details.delete("1.0", "end")
        if boss is None:
            self.cheat_header.grid_remove()
            hint = "Search for a creature or choose a boss detected during a duel."
            self.details.insert("end", hint, "meta")
        else:
            self.cheat_header.grid()
            if boss.cheats:
                for cheat in boss.cheats:
                    self.details.insert("end", "•  ", ("bullet", "cheat"))
                    insert_cheat(self.details, cheat)
            else:
                self.details.insert("end", "No cheat mechanics documented.\n", "meta")
            if stats or boss.extra_stats:
                self.details.mark_set("full_stats", "end-1c")
                self.details.mark_gravity("full_stats", "left")
                self.details.insert("end", "\nFull battle stats\n", "section")
                for label, value in (*stats, *boss.extra_stats):
                    if icon := stat_label_icon(label):
                        accent = PAPER_ACCENT if self.dossier.paper else skin.accent
                        self.details.image_create("end", image=glyph_photo(self.details, icon, 18, accent),
                                                  align="center", padx=2)
                    self.details.insert("end", label + "  ", "stat")
                    insert_stat(self.details, value, "value")
        self.details.config(state="disabled")
        self.plan_enabled = skin.key != "journal" and bool(battle_steps(boss))
        if previous_boss != boss:
            self.plan_extras = False
            self.overlay.set_battle_step(0)
        self.battle_plan.show(boss if self.plan_enabled else None)
        self.update_battle_view()
        if previous_boss != boss:
            self.details_transition.show()

    def pin_first(self, *_):
        if self.indices:
            self.names.select(self.indices[0])
            self.pin_selection()

    def pin_selection(self, *_):
        index = self.selected_index()
        if self.catalog is None or index is None:
            return
        if not self.automatic.get():
            self.manual_index = index
            self.overlay.reset_reading()
            self.status.set(f"Opened in manual overlay · {self.catalog.bosses[index].label}")
        elif self.catalog.bosses[index].is_boss:
            self.pinned = index
            self.status.set(f"Pinned to overlay · {self.catalog.bosses[index].label}")
            self.show_selection()

    def unpin(self):
        self.pinned = None
        self.show_selection()
        self.status.set("Overlay card unpinned.")

    def open_wiki(self):
        index = self.selected_index()
        if self.catalog is not None and index is not None:
            url = self.catalog.bosses[index].wiki_url
            if url.startswith(("https://", "http://")):
                webbrowser.open(url)
                return
        self.status.set("No wiki link is available for this boss.")

    def reset_detection(self, clear_choices=True):
        self.generation += 1
        self.clear_duel()
        self.next_scan = 0
        if clear_choices:
            self.recent_groups = ()
            self.indices = ()
            self.names.show(())
        self.refresh_list()
        self.show_selection()

    def clear_duel(self):
        self.detection = Detection()
        self.last_combat = None
        self.missed_duel_scans = 0
        self.combat_opponents = ()

    def read_frames(self):
        reader = WindowsOCR()
        try:
            while (job := self.job.get()) is not None:
                generation, kind, image, region, detect_names, boss_catalog, captured_at, duel_active = job
                try:
                    targets = ()
                    if kind in ("game", "image"):
                        in_combat, lines, opponents = read_game_frame(
                            reader, image, region, kind == "image" or detect_names, bool(boss_catalog.bosses),
                            duel_active=duel_active, bosses_only=True)
                        if in_combat and (kind == "image" or detect_names) and boss_catalog.by_health:
                            groups = boss_catalog.matches(lines)
                            if not groups or any(len(group) > 1 for group in groups):
                                targets = read_target_panels(reader, image)
                        if kind == "image" and not in_combat:
                            bounds = (0, 0, *image.size)
                            lines = reader.read(image.crop(region_box(bounds, region)))
                    else:
                        in_combat = False
                        lines = reader.read(image)
                        opponents = ()
                    self.result.put((generation, kind, lines, in_combat, opponents, targets, captured_at, None))
                except (OSError, RuntimeError, ValueError, KeyError) as error:
                    self.result.put((generation, kind, [], False, (), (), captured_at, str(error)))
        finally:
            reader.close()

    def submit(self, image, kind):
        self.scan_kind = kind
        self.update_indicators()
        self.job.put((self.generation, kind, image, self.region, self.automatic.get(),
                      self.boss_catalog, time.monotonic(), kind == "game" and self.last_combat is not None))

    def consume_result(self, now):
        try:
            generation, kind, lines, in_combat, opponents, targets, captured_at, error = self.result.get_nowait()
        except queue.Empty:
            return
        self.scan_kind = None
        self.last_read_error = bool(error)
        if not error:
            self.last_read = (kind, time.strftime("%H:%M:%S"))
        if generation != self.generation:
            return
        if error:
            self.status.set(f"OCR error. {error}")
            self.next_scan = now + 8
            return
        if kind == "game" and not in_combat:
            self.missed_duel_scans += 1
            if self.last_combat is None:
                self.report_game_result("No duel detected in the last scan.")
            elif (self.missed_duel_scans >= DUEL_MISSES
                  and captured_at - self.last_combat >= COMBAT_GRACE_SECONDS):
                self.clear_duel()
                self.recent_groups = ()
                self.refresh_list()
                self.report_game_result("No duel detected in the last scan.")
            return
        groups = [tuple(self.boss_indices[index] for index in group)
                  for group in self.boss_catalog.matches(lines, targets=targets)]
        if in_combat:
            known = (self.catalog.bosses[group[0]].name for group in groups[:ENEMY_LIMIT])
            for name in tuple(dict.fromkeys((*known, *opponents)))[:ENEMY_LIMIT]:
                self.queue_mob(name)
        if kind == "game":
            if self.last_combat is None:
                self.overlay.reset_reading()
            self.last_combat = captured_at
            self.missed_duel_scans = 0
            self.detection.update(groups, opponents)
            if opponents:
                self.refresh_opponents()
            self.recent_groups = self.combat_groups()
            if self.pinned is not None:
                self.report_game_result("Duel detected · Showing pinned boss")
            elif names := self.combat_opponents or tuple(
                    self.catalog.bosses[group[0]].name for group in self.recent_groups[:ENEMY_LIMIT]):
                self.report_game_result(f"Duel detected · {', '.join(names)}")
            else:
                self.report_game_result("Duel detected · Looking for a boss.")
        if kind == "image":
            self.recent_groups = tuple(groups)
            self.query.set("")
            detected = ", ".join(self.catalog.bosses[group[0]].name for group in groups)
            if detected:
                prefix = "Duel detected" if in_combat else "Detected"
                self.status.set(f"{prefix} · {detected}")
            elif in_combat:
                self.status.set("Duel detected · No boss matched.")
            else:
                self.status.set("No duel or catalog match in this screenshot.")
        self.refresh_list()

    def report_game_result(self, message):
        if self.last_game_result != message:
            self.last_game_result = message
            self.status.set(message)

    def opponent_group(self, name):
        if not self.catalog:
            return ()
        key = name_key(name)
        return tuple(index for index in self.catalog.aliases.get(self.mob_aliases.get(key, key), ())
                     if self.catalog.bosses[index].is_boss)

    def refresh_opponents(self):
        names = (self.catalog.bosses[group[0]].name for name in self.detection.sightings
                 if (group := self.opponent_group(name)))
        self.combat_opponents = tuple(dict.fromkeys(names))[:ENEMY_LIMIT]

    def combat_groups(self):
        groups = dict.fromkeys((*self.detection.confirmed, *(
            group for name in self.combat_opponents if (group := self.opponent_group(name)))))
        singles = {group[0] for group in groups if len(group) == 1}
        return tuple(group for group in groups if len(group) == 1 or not singles.intersection(group))

    def show_overlay(self, client, dpi, *, manual=False, anchor=None):
        cards = ()
        if self.catalog:
            selected = self.manual_index if manual else self.pinned
            if selected is not None:
                groups = ((selected,),)
            else:
                groups = () if manual else self.combat_groups()
            ambiguous = {}
            for group in groups:
                for index in group:
                    if manual or self.catalog.bosses[index].is_boss:
                        ambiguous[index] = ambiguous.get(index, True) and len(group) > 1
            cards = tuple((self.catalog.bosses[index], multiple) for index, multiple in ambiguous.items())
        if not cards:
            self.overlay.hide()
            return
        portraits = []
        for boss, multiple in cards:
            key = self.portrait_for(boss) if not multiple else None
            portrait = self.portraits.get(key)
            if portrait is None:
                self.request_portrait(key)
            else:
                self.portraits.move_to_end(key)
            portraits.append(portrait)
        self.overlay.show(client, cards, dpi, portraits=tuple(portraits), page_shortcuts=self.hotkey.can_page,
                          preferences=self.overlay_settings.preferences(),
                          heading="CREATURE DETAILS" if manual else "DUEL DETECTED", anchor=anchor)

    def update_indicators(self):
        connection = ("✓  Wizard101 connected", skin.success) if self.connected_game else ("○  Wizard101 not found", skin.muted)
        names = {"game": "OCR", "image": "Screenshot"}
        if self.exclusive_game:
            ocr = ("Fullscreen · use On Borderless", skin.accent)
        elif self.scan_kind:
            ocr = (f"●  {names[self.scan_kind]} reading…", skin.accent)
        elif not self.automatic.get():
            ocr = ("Manual mode", skin.muted)
        elif self.last_read_error:
            ocr = ("!  OCR error", skin.error)
        elif self.last_read:
            kind, stamp = self.last_read
            ocr = (f"✓  {names[kind]} read {stamp}", skin.success)
        elif self.connected_game and not self.game_hwnd:
            ocr = ("○  OCR waiting for game focus", skin.muted)
        else:
            ocr = ("○  OCR idle", skin.muted)
        if self.indicator_state != (connection, ocr):
            self.connection_badge.configure(text=connection[0], foreground=connection[1])
            self.ocr_badge.configure(text=ocr[0], foreground=ocr[1])
            self.indicator_state = (connection, ocr)

    def poll(self):
        now = time.monotonic()
        self.consume_download()
        self.consume_mobs()
        self.consume_portraits()
        self.quest_tracker.poll()
        manual = not self.automatic.get()
        game = active_game()
        if game is not None:
            self.exclusive_game = exclusive_fullscreen()
        if game is None and (self.in_game_quest.active() or manual and self.manual_search.active()):
            game = game_geometry(self.connected_game)
        hwnd, client = game if game else (None, None)
        if hwnd or now >= self.next_window_check:
            connected = hwnd or find_game_window()
            if connected != self.connected_game:
                self.last_game_result = None
                if not connected:
                    self.exclusive_game = False
                self.reset_detection(clear_choices=self.connected_game is not None)
            self.connected_game = connected
            self.next_window_check = now + 1
        if hwnd != self.game_hwnd:
            self.game_hwnd = hwnd
            if hwnd:
                if self.last_combat is not None and now - self.last_combat >= COMBAT_GRACE_SECONDS:
                    self.reset_detection()
                self.next_scan = 0
        self.consume_result(now)
        self.check_overlay_hotkey(bool(hwnd))
        if self.exclusive_game:
            client = None
        resizing = self.overlay.resize_start is not None
        if client and not manual and not resizing and self.scan_kind is None and now >= self.next_scan:
            try:
                self.last_game_frame = capture(client, (0, 0, 100, 100), self.overlay.bounds,
                                               self.in_game_quest.capture_exclusion())
                self.submit(self.last_game_frame, "game")
            except OSError as error:
                self.status.set(f"Could not capture the game window. {error}")
            self.next_scan = now + SCAN_SECONDS
        if self.overlay_enabled.get() and client:
            dpi = USER32.GetDpiForWindow(hwnd) or 96
            minimized = manual and self.manual_search.minimized
            inline_quests_open = manual and self.manual_search.quests_open and not minimized
            if manual:
                self.manual_search.show_close_card(self.manual_index is not None)
                if inline_quests_open and self.manual_search.resize_start is None:
                    self.inline_quests.refresh()
                if self.manual_search.resize_start is None:
                    self.manual_search.show(client, dpi)
            else:
                self.manual_search.hide()
            anchor = self.manual_search.bounds
            if inline_quests_open or minimized:
                self.in_game_quest.hide()
                self.overlay.hide()
            else:
                self.in_game_quest.show(client, dpi)
                if manual or self.last_combat is not None:
                    if not resizing and self.manual_search.resize_start is None:
                        self.show_overlay(client, dpi, manual=manual, anchor=anchor)
                else:
                    self.overlay.hide()
        else:
            self.manual_search.hide()
            self.overlay.hide()
            self.in_game_quest.hide()
        self.update_indicators()
        self.root.after(POLL_MS, self.poll)

    def close(self):
        if self.overlay_save_job is not None:
            self.save_config()
        self.hotkey.close()
        self.job.put(None)
        self.mob_jobs.put(None)
        try:
            self.portrait_jobs.get_nowait()
        except queue.Empty:
            pass
        self.portrait_jobs.put_nowait(None)
        self.root.destroy()


if __name__ == "__main__":
    enable_per_monitor_dpi()
    set_taskbar_identity()
    root = tk.Tk()
    App(root)
    root.mainloop()
