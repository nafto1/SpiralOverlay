import json
import os
import re
import tempfile
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen


CODEX_SOURCE = "https://w101helpersite.vercel.app/"
CODEX_DATA_URLS = (
    CODEX_SOURCE + "data/bosses.json",
    "https://raw.githubusercontent.com/Ian4448/spiral-boss-codex/main/site/data/bosses.json",
)
MAX_CODEX_BYTES = 24 * 1024 * 1024
WORD = re.compile(r"[^\W_]+", re.UNICODE)
SCHOOL_TOKEN = re.compile(r"\[\s*([a-z]+)\s*\]", re.IGNORECASE)


def name_key(value):
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(WORD.findall(plain.replace("’", "").replace("'", "")))


def display_text(value):
    if value is None or value == "":
        return ""
    if isinstance(value, list):
        return ", ".join(text for item in value if (text := display_text(item)))
    if isinstance(value, dict):
        return ", ".join(
            f"{key} {text}" for key, item in value.items() if (text := display_text(item))
        )
    return str(value)


def readable_stat(value):
    text = display_text(value)
    text = re.sub(r"\]\s*\[", "], [", text)
    text = SCHOOL_TOKEN.sub(lambda match: match[1].capitalize(), text)
    return re.sub(r"\s+", " ", text).strip()


@dataclass(frozen=True)
class Boss:
    name: str
    label: str
    world: str
    school: str
    health: str
    resist: str
    boost: str
    cheats: tuple
    wiki_url: str
    outgoing_boost: str = ""
    portrait_url: str = ""
    is_boss: bool = True
    extra_stats: tuple = ()

    @classmethod
    def from_record(cls, record):
        name = record.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("The catalog contains a boss without a name.")
        page_title = record.get("pageTitle")
        if isinstance(page_title, str) and page_title.strip():
            title = page_title.removeprefix("Creature:").replace("_", " ").strip()
        else:
            title = name
        stats = {}
        for field in ("battleStats", "stats"):
            if isinstance(values := record.get(field), dict):
                stats.update((str(key).casefold(), value) for key, value in values.items())
        cheats = record.get("cheats")
        if isinstance(cheats, str):
            cheats = [cheats]
        if not isinstance(cheats, list):
            cheats = []
        portrait = record.get("portraitUrl") or record.get("portrait") or record.get("imageUrl") or (
            record.get("localImage") or record.get("imageLocal") or record.get("image") or record.get("img")
        )
        if isinstance(portrait, dict):
            portrait = portrait.get("local") or portrait.get("url") or portrait.get("src")
        creature_type = set(name_key(display_text(
            record.get("mobType") or record.get("mob_type") or record.get("type"))).split())
        is_boss = "boss" in creature_type or not creature_type.intersection(("minion", "mob", "elite", "normal"))
        return cls(
            name.strip(), title or name, display_text(record.get("world")),
            display_text(record.get("school")), display_text(record.get("health")),
            readable_stat(stats.get("resist", record.get("resist"))),
            readable_stat(stats.get("incomingboost", stats.get("boost", record.get("boost")))),
            tuple(cheat.strip() for cheat in cheats if isinstance(cheat, str) and cheat.strip()),
            record.get("wikiUrl") if isinstance(record.get("wikiUrl"), str) else "",
            readable_stat(stats.get("outgoingboost")),
            portrait if isinstance(portrait, str) else "",
            is_boss,
        )

    @property
    def choice(self):
        return f"{self.label}  ·  {self.world}" if self.world else self.label


class Catalog:
    def __init__(self, bosses):
        self.bosses = tuple(bosses)
        aliases = defaultdict(set)
        for index, boss in enumerate(self.bosses):
            for text in {boss.name, boss.label}:
                for alias in {text, re.sub(r"\s*\([^()]+\)\s*$", "", text)}:
                    if key := name_key(alias):
                        aliases[key].add(index)
        self.aliases = {key: tuple(sorted(indices)) for key, indices in aliases.items()}
        self.word_counts = sorted({len(key.split()) for key in self.aliases}, reverse=True)
        self.by_word_count = defaultdict(list)
        self.by_health = defaultdict(list)
        for key in self.aliases:
            if len(key) >= 6:
                self.by_word_count[len(key.split())].append(key)
        for index, boss in enumerate(self.bosses):
            health = str(boss.health).strip()
            if re.fullmatch(r"\d+(?:[ ,.\u00a0]\d{3})*(?:\s+hp)?", health, re.IGNORECASE):
                maximum = int(re.sub(r"\D", "", health))
                self.by_health[maximum].append((name_key(boss.name), index))

    @classmethod
    def load(cls, path):
        return cls.from_json(Path(path).read_bytes())

    @classmethod
    def from_json(cls, raw):
        payload = json.loads(raw.decode("utf-8-sig"))
        if isinstance(payload, dict):
            payload = payload.get("bosses", payload.get("data"))
        if not isinstance(payload, list) or not payload or not all(isinstance(item, dict) for item in payload):
            raise ValueError("Select the bosses.json file from Spiral Boss Codex.")
        return cls(Boss.from_record(item) for item in payload)

    def matches(self, lines, *, targets=()):
        found = self.match_targets(targets)
        for line in lines:
            words = name_key(line).split()
            if not words:
                continue
            line_matches = []
            start = 0
            while start < len(words):
                for count in self.word_counts:
                    end = start + count
                    if end > len(words):
                        continue
                    key = " ".join(words[start:end])
                    if key in self.aliases and (len(key) >= 5 or count == len(words)):
                        line_matches.append(self.aliases[key])
                        start = end
                        break
                else:
                    start += 1
            if not line_matches:
                key = " ".join(words)
                close = self._close_match(key, len(words))
                if close:
                    line_matches.append(close)
            found.extend(line_matches)
        groups = list(dict.fromkeys(found))
        singles = {group[0] for group in groups if len(group) == 1}
        return [group for group in groups if len(group) == 1 or not singles.intersection(group)]

    def match_targets(self, targets):
        found = []
        for fragment, maximum in targets:
            prefix = name_key(fragment)
            if len(prefix.replace(" ", "")) < 6:
                continue
            candidates = [index for name, index in self.by_health.get(maximum, ())
                          if name.startswith(prefix)]
            if len(candidates) == 1:
                found.append((candidates[0],))
        return found

    def _close_match(self, text, word_count):
        if len(text) < 6:
            return ()
        scores = {}
        for key in self.by_word_count[word_count]:
            if abs(len(key) - len(text)) > 2:
                continue
            matcher = SequenceMatcher(None, text, key, autojunk=False)
            if matcher.quick_ratio() >= 0.82:
                ratio = matcher.ratio()
                if ratio >= 0.82:
                    group = self.aliases[key]
                    scores[group] = max(scores.get(group, 0), ratio)
        ranked = sorted(scores, key=scores.__getitem__, reverse=True)
        if not ranked or scores[ranked[0]] < 0.90:
            return ()
        if len(ranked) > 1 and scores[ranked[0]] - scores[ranked[1]] < 0.05:
            candidates = (group for group in ranked if scores[ranked[0]] - scores[group] < 0.05)
            return tuple(sorted({index for group in candidates for index in group}))
        return ranked[0]

    def search(self, query):
        query = name_key(query)
        if not query:
            return ()
        exact = self.aliases.get(query, ())
        partial = (
            index for index, boss in enumerate(self.bosses)
            if index not in exact and query in name_key(boss.choice)
        )
        return (*exact, *partial)[:30]


def fetch_codex(destination):
    errors = []
    headers = {"Accept": "application/json", "User-Agent": "Wizard101BossOverlay/0.2"}
    for url in CODEX_DATA_URLS:
        try:
            with urlopen(Request(url, headers=headers), timeout=15) as response:
                raw = response.read(MAX_CODEX_BYTES + 1)
            if len(raw) > MAX_CODEX_BYTES:
                raise ValueError("The downloaded catalog is too large.")
            catalog = Catalog.from_json(raw)
        except (OSError, HTTPException, ValueError) as error:
            errors.append(str(error))
        else:
            break
    else:
        raise OSError("Could not download the catalog from Spiral Boss Codex or GitHub. " + " / ".join(errors))

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as staged:
        temp = Path(staged.name)
    try:
        temp.write_bytes(raw)
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)
    return catalog
