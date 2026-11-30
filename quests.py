import json
import queue
import threading
import time
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from catalog import display_text


WORLDS = {
    "Wizard City": "WizardCity", "Krokotopia": "Krokotopia", "Marleybone": "Marleybone",
    "MooShu": "MooShu", "Dragonspyre": "DragonSpire", "Celestia": "Celestia",
    "Zafaria": "Zafaria", "Avalon": "Avalon", "Azteca": "Azteca", "Khrysalis": "Khrysalis",
    "Polaris": "Polaris", "Mirage": "Mirage", "Empyrea": "Empyrea", "Karamelle": "Karamelle",
    "Lemuria": "Lemuria", "Novus": "Novus", "Wallaru": "Wallaru", "Selenopolis": "Selenopolis",
    "Darkmoor": "Darkmoor", "Ahmarra": "Ahmarra", "Grizzleheim": "Grizzleheim",
    "Wysteria": "Wysteria", "Aquila": "Aquila", "Catacombs": "Catacombs",
}
BASE = "https://www.wizard404.com"
MAX_BYTES = 16 * 1024 * 1024
WORLD_CACHE_SECONDS = 86400
DETAIL_CACHE_SECONDS = 7 * WORLD_CACHE_SECONDS
LOCAL_CATALOG = Path(__file__).with_name("quests.json")


@dataclass(frozen=True)
class Quest:
    id: str
    title: str
    number: int


@dataclass(frozen=True)
class Objective:
    action: str
    target: str
    location: str
    extra: str
    count: int
    combat: bool
    boss: bool

    @property
    def text(self):
        if self.action and self.target and self.target.casefold().startswith(self.action.casefold() + " "):
            return self.target
        target = f"{self.count} × {self.target}" if self.count > 1 and self.target else self.target
        return " ".join(part for part in (self.action, target) if part)


def fetch_text(url, accept):
    request = Request(url, headers={"Accept": accept, "User-Agent": "SpiralBossOverlay/0.6"})
    with urlopen(request, timeout=10) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Wizard404 response is too large.")
    return raw.decode("utf-8")


def parse_atlas(html, key):
    marker = "var WORLD_DETAIL_ALL = "
    _, found, script = html.partition(marker)
    if not found:
        raise ValueError("Wizard404 quest atlas data is missing.")
    packet, _ = json.JSONDecoder().raw_decode(script.lstrip())
    world = packet.get(key, {}) if isinstance(packet, dict) else {}
    nodes = world.get("nodes", []) if isinstance(world, dict) else []
    candidates = []
    seen = set()
    for row in nodes:
        if not isinstance(row, dict) or row.get("is_mainline") is not True:
            continue
        quest_id = str(row.get("id", ""))
        title = display_text(row.get("title"))
        if quest_id.isdecimal() and quest_id not in seen and title:
            seen.add(quest_id)
            candidates.append([quest_id, title])
    if not candidates:
        raise ValueError("Wizard404 has no ordered main quests for this world yet.")
    return candidates


def parse_objectives(packet):
    details = packet["data"]["quest"]["parsed_data"]
    goals = details.get("goals") or []
    if not isinstance(goals, list):
        raise ValueError("Invalid Wizard404 objectives.")
    objectives = []
    for goal in goals:
        if not isinstance(goal, dict):
            continue
        action = display_text(goal.get("goal_title"))
        target = display_text(goal.get("tally_text") or goal.get("persona_display_name"))
        location = display_text(goal.get("destination_zone_display_name") or goal.get("location_name"))
        location = location.rsplit("|", 1)[-1].strip()
        extra = display_text(goal.get("tally_text_extra"))
        count = goal.get("bounty_total") or goal.get("goal_total") or 0
        classification = str(goal.get("mob_type") or goal.get("enemy_type") or "").casefold()
        combat = action.casefold().startswith(("defeat", "fight", "battle", "beat", "kill"))
        if combat and not target and extra:
            target, extra = extra, ""
        boss = combat and ("boss" in classification or goal.get("is_boss") is True)
        if action or target:
            objectives.append([action, target, location, extra, count if type(count) is int else 0, combat, boss])
    return objectives


def fetch_world(key):
    html = fetch_text(f"{BASE}/quests/tree/{quote(key)}", "text/html")
    return parse_atlas(html, key)


def fetch_objectives(quest_id):
    return fetch_quest_details(quest_id)[0]


def fetch_quest_details(quest_id):
    packet = json.loads(fetch_text(f"{BASE}/api/v1/quests/{quest_id}", "application/json"))
    detail = packet["data"]["quest"]["parsed_data"]
    rewards = detail.get("rewards")
    experience = rewards.get("experience") if isinstance(rewards, dict) else None
    if type(experience) is not int:
        results = detail.get("end_results")
        if isinstance(results, list):
            experience = sum(row["experience"] for row in results
                             if isinstance(row, dict) and type(row.get("experience")) is int)
        else:
            experience = None
    return parse_objectives(packet), experience


class QuestData:
    """Fetch quest data in the background and retain the last good copy."""

    def __init__(self, folder):
        self.folder = folder
        self.data = {"world": {}, "objectives": {}, "experience": {}}
        self.catalog = {"world": {}, "objectives": {}, "experience": {}}
        self.catalog_mtime = None
        self.next_catalog_check = 0
        self.pending = set()
        self.updated = {}
        self.errors = {}
        self.retry_at = {}
        self.throttled_until = 0
        self.results = queue.SimpleQueue()

    def read(self, kind, key):
        if key in self.catalog[kind] and (kind != "objectives" or key in self.catalog["experience"]):
            return self.catalog[kind][key]
        cache = self.data[kind]
        if key not in cache:
            path = self.folder / f"{kind}-{key}.json"
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if kind == "objectives" and isinstance(payload, dict):
                    value = payload.get("experience")
                    self.data["experience"][key] = value if type(value) is int and value >= 0 else None
                    rows = payload["objectives"]
                else:
                    rows = payload
                rows = self.decode(kind, rows)
                self.updated[kind, key] = path.stat().st_mtime
            except (OSError, ValueError, TypeError, KeyError):
                rows = None
            cache[key] = rows
        return self.catalog[kind].get(key, cache[key])

    def check_local_catalog(self):
        now = time.monotonic()
        if now < self.next_catalog_check:
            return set()
        self.next_catalog_check = now + 3
        try:
            stamp = LOCAL_CATALOG.stat().st_mtime_ns
            if self.catalog_mtime == stamp:
                return set()
            packet = json.loads(LOCAL_CATALOG.read_text(encoding="utf-8"))
            if packet.get("schema") != 1:
                return set()
            catalog = {
                kind: {key: self.decode(kind, rows) for key, rows in packet[section].items()}
                for kind, section in (("world", "worlds"), ("objectives", "objectives"))
            }
            rewards = packet.get("experience", {})
            catalog["experience"] = {key: value for key, value in rewards.items()
                                     if value is None or type(value) is int and value >= 0}
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return set()
        changed = {(kind, key) for kind, entries in catalog.items()
                   for key in entries.keys() | self.catalog[kind].keys()
                   if entries.get(key) != self.catalog[kind].get(key)}
        self.catalog = catalog
        self.catalog_mtime = stamp
        return changed

    def experience(self, quest_id):
        return self.catalog["experience"].get(quest_id, self.data["experience"].get(quest_id))

    @staticmethod
    def decode(kind, rows):
        if not isinstance(rows, list):
            raise ValueError("Invalid quest cache.")
        if kind == "world":
            if not rows or any(
                not isinstance(row, list) or len(row) != 2 or not isinstance(row[0], str)
                or not row[0].isdecimal() or not isinstance(row[1], str) for row in rows
            ):
                raise ValueError("Invalid quest index.")
            return tuple(Quest(row[0], row[1], number) for number, row in enumerate(rows, 1))
        if any(
            not isinstance(row, list) or len(row) != 7 or any(not isinstance(value, str) for value in row[:4])
            or type(row[4]) is not int or any(type(value) is not bool for value in row[5:]) for row in rows
        ):
            raise ValueError("Invalid cached objectives.")
        return tuple(Objective(*row) for row in rows)

    def request(self, kind, key):
        request = kind, key
        self.check_local_catalog()
        if key in self.catalog[kind] and (kind != "objectives" or key in self.catalog["experience"]):
            return
        cached = self.read(kind, key)
        needs_reward = kind == "objectives" and key not in self.data["experience"]
        lifetime = WORLD_CACHE_SECONDS if kind == "world" else DETAIL_CACHE_SECONDS
        now = time.monotonic()
        if (request in self.pending or now < self.throttled_until
                or sum(job[0] == kind for job in self.pending) >= 2):
            return
        if (now < self.retry_at.get(request, 0)
                or not needs_reward and cached is not None and time.time() - self.updated.get(request, 0) < lifetime):
            return
        self.pending.add(request)
        threading.Thread(target=self.load, args=request, daemon=True).start()

    def load(self, kind, key):
        rows, error, retry = None, "", 0
        experience = None
        try:
            if kind == "world":
                raw = payload = fetch_world(key)
            else:
                raw, experience = fetch_quest_details(key)
                payload = {"objectives": raw, "experience": experience}
            rows = self.decode(kind, raw)
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{kind}-{key}.json"
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            temp.replace(path)
        except HTTPError as exc:
            if exc.code == 429:
                delay = exc.headers.get("Retry-After", "") if exc.headers else ""
                retry = int(delay) if delay.isdecimal() else 60
                error = "Quest data is temporarily busy. Try again shortly."
            else:
                error = "Online quest data is unavailable."
        except (OSError, ValueError, TypeError, KeyError, HTTPException):
            error = "Online quest data is unavailable." if rows is None else "Quest data could not be cached."
        self.results.put((kind, key, rows, error, retry, experience))

    def consume(self, *, check_catalog):
        changes = self.check_local_catalog() if check_catalog else set()
        while not self.results.empty():
            kind, key, rows, error, retry, experience = self.results.get_nowait()
            request = kind, key
            self.pending.discard(request)
            self.retry_at[request] = time.monotonic() + (max(30, retry) if error else 0)
            if retry:
                self.throttled_until = max(self.throttled_until, time.monotonic() + retry)
            self.errors[request] = error
            if rows is not None:
                self.data[kind][key] = rows
                self.updated[request] = time.time()
                if kind == "objectives":
                    self.data["experience"][key] = experience
                    changes.add(("experience", key))
            changes.add(request)
        return changes
