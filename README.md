# Spiral Boss Overlay

A Windows 10 and 11 companion for Wizard101. The overlay shows bosses and combines Wizard404 battle stats with Spiral Boss Codex cheat mechanics.

## Get started

1. To use the ready-made release, open **SpiralOverlay.exe** on 64-bit Windows 10 or 11. The executable includes its Python runtime and data and runs without a terminal window.
2. At startup the app refreshes Spiral Boss Codex in the background. [Wizard404](https://www.wizard404.com/api-docs) lookups run when you search for, select, or encounter an enemy. Recent Wizard404 results and the Codex catalog are cached under `%LOCALAPPDATA%\Wizard101BossOverlay`.
3. Run Wizard101 in windowed or borderless mode. Choose **OCR** to show boss cards during a duel. If the names in the arena are unclear, the app can match the name fragment and maximum HP from the game's 2D combat display to a boss in the catalog. Between rounds, the selected enemy's HP helps keep the card visible. After at least 16 seconds without either combat signal and three completed scans without a duel, the card closes.

Choose **Manual** to keep **Find a creature** in the upper-right corner of Wizard101, including outside combat. Type a creature name, then click a result or press **Enter** to open it. **Close card** clears the selected creature and keeps the search available. **×** hides the whole overlay. **Esc** or **Back to game** returns keyboard focus to Wizard101.

Use the theme menu in the title bar to switch between **Astral Gold**, **Quest Journal**, and **Graphite HUD**. The app remembers the selected theme. Click the gear to open the overlay controls and status.

The status footer shows **Wizard101 connected** when the game window is found, including while it is in the background. Click the game to start live scanning. **OCR reading** means the app is processing a captured frame. A check mark and time show the last completed read.

**Return to game** enables the overlay and brings the Wizard101 window forward. **In-game overlay** controls whether the overlay is shown in either mode. Press **Ctrl+Shift+F8** while playing to show or hide it. The shortcut appears in the footer when Windows registers it.

Drag the handle in the lower-left corner of the in-game creature card to resize it in either **Manual** or **OCR** mode. The outline previews the new size. Release the mouse to apply and save the width and height.

Click the gear, then **Overlay settings** to adjust **Scale** (75–150%), **Screen height** (8–90% of the game window), and **Navigation**. **Reset to defaults** restores automatic sizing and the original navigation mode.

**Smooth scroll** moves in small steps when you use the wheel. **Pages** advances a full page at a time and displays the page number.

The in-game card keeps the full battle mechanics and stats. For long encounters, use the wheel anywhere over the card, click **Prev** or **Next**, or press **Ctrl+Shift+Page Up / Page Down** when the shortcuts are available. To use the overlay with a fullscreen view, select **On Borderless** in the Wizard101 launcher under **Options → Fullscreen**. The app shows this setting in the footer when Windows reports exclusive fullscreen.


## Run and build from source

Use 64-bit Python 3.13 for Windows with Tcl/Tk installed. In the source folder, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe overlay.py
```

Build the single-file release from the same folder:

```powershell
.\.venv\Scripts\python.exe build_portable.py --boss-catalog bosses.json --output SpiralOverlay.exe
```

The build uses the Windows .NET Framework C# compiler. The executable unpacks its runtime to a
temporary directory and removes it after a normal exit. Settings and quest progress are stored
in the current Windows user's local app data.

## Find a creature

Search by name or choose a detected boss. In **Manual**, choose **Open in overlay** to open any creature. In **OCR**, choose **Pin to overlay** to show a boss during a duel. **Enter** opens or pins the first result according to the mode. When several variants share a name, select the correct one in the list. Select **Unpin** to return to automatic cards. Click a stat tile to jump to the full values in the scrollable details panel.

The details header and each enemy in the in-game overlay display a portrait when Wizard404 or Spiral Boss Codex provides one. The Spiral icon appears while a portrait is unavailable. Images download separately from live OCR and are cached locally for later visits. Colored school icons appear beside resistances and damage boosts.

The Headmaster has a step-by-step battle plan. In Astral Gold, use **Prev** and **Next** on the in-game card to advance the guide manually. Use **Details** to open the full mechanics.

## Track quests

Open **Quests** and choose a world. Numbers follow the main quest order in [Wizard404's Quest Atlas](https://www.wizard404.com/quests/tree). Search by title or number, hover over a row to see its objectives, and use its checkbox to record completion. You can also focus the list, move with the arrow keys, and press **Space** to check or uncheck a quest. Click a combat target in the preview to look up its creature card.

While playing in windowed or borderless mode, select **Quests** on the left side of the game or below the search field in **Find a creature**. In **Find a creature**, the same window expands to show the list. Pick a world, scroll its main quest list, and hover over a quest to see its objectives. Use **Pin quest** to keep its objectives in a compact card. The pinned card supports scrolling, marking the quest complete, and moving to the next incomplete quest.

Search the selected world by quest name or number from the desktop or in-game tracker. The preview and pinned quest show its XP reward when the source provides it. The completion bar and percentage count the whole main questline for the active wizard.

Drag the heading of the creature search, creature card, quest list, or pinned quest card to move it within the game window. SpiralOverlay remembers where you placed each panel.

Use **−** to collapse the Manual overlay to its Spiral logo. Drag the logo to move it, or click it to restore the previous view.

Checking a quest marks all earlier quests in that world complete. Unchecking a quest clears only that quest. Both views share the locally saved progress and pin for the active wizard. Use the **Character** menu in the main window to switch wizards.

If `quests.json` is next to `overlay.py`, the tracker reads it locally. Run `.venv\Scripts\python.exe download_quests.py` from the app folder to build or resume the catalog. The downloader records omissions in `unavailable` and uses the public API's rate limits.

## Scan area and screenshots

- **Scan area** uses the latest game frame as a preview. Drag a rectangle around enemy names and click **Save area**. **Load screenshot** accepts a saved game screenshot. **Reset** restores the default area. The duel detector continues to check the center independently.
- **Test screenshot** opens a saved PNG, JPG, BMP, or WebP image and reports duel detection and opponent matches. Use a screenshot of the game window itself for best results.

Windows OCR prefers English (United States) and falls back to an available recognition language. If Windows OCR reports a missing language, install the text recognition feature for English in Windows Settings. Screenshots are processed locally in memory.

Data sources are Wizard404 and Spiral Boss Codex, with mechanic descriptions from Codex and its contributors at Wizard101 Central Wiki.

The school, spell type, and combat stat icon sets include assets from [Wizard404's spells](https://www.wizard404.com/spells) and [stats](https://www.wizard404.com/tools/stats) pages. Some effect icons also come from [Final Bastion's spell-icon guide](https://finalbastion.com/wizard101-guides/wizard101-spell-icons/).
