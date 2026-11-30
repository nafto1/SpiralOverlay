import json
import re
from dataclasses import replace
from difflib import SequenceMatcher
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from catalog import Boss, display_text, name_key, readable_stat


API = "https://www.wizard404.com/api/v1/mobs"
SCHOOLS = ("fire", "ice", "storm", "myth", "life", "death", "balance", "sun", "moon", "star", "shadow")
LIMIT = 2 * 1024 * 1024
# A verified fallback for the rank label on the Haunted Minion encounter.
HAUNTED_MINION = {
    "id": "35092", "name": "Haunted Minion", "school": "Balance",
    "world": "Wizard City", "rank": "1", "health": "135",
    "portrait": "https://assets.wizard404.com/787971/Data/GameData/_Shared/WorldData/GUI/"
                "NpcPortraits/Art_Portrait_Golem_Wood_B_MOB.dds.webp",
}
ENCOUNTER_ALIASES = {
    ("haunted", 1, "elite"): HAUNTED_MINION["name"],
    ("haunted min", 1, "elite"): HAUNTED_MINION["name"],
    ("haunted mini", 1, "elite"): HAUNTED_MINION["name"],
    ("haunted minio", 1, "elite"): HAUNTED_MINION["name"],
}


def resolve_ranked_name(name, rank, enemy_type):
    return ENCOUNTER_ALIASES.get((name_key(name), rank, enemy_type), name)


def request_data(endpoint, **parameters):
    url = API + endpoint
    if parameters:
        url += "?" + urlencode(parameters)
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "SpiralBossOverlay/0.5"})
    with urlopen(request, timeout=7) as response:
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("Wizard404 response is too large.")
    packet = json.loads(raw)
    if not isinstance(packet, (dict, list)):
        raise ValueError("Invalid Wizard404 response.")
    if isinstance(packet, dict) and packet.get("success") is False:
        raise ValueError("Wizard404 returned an error.")
    return packet.get("data", packet) if isinstance(packet, dict) else packet


def rows_in(payload):
    if isinstance(payload, list):
        return [effective_row(row) for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []
    for container in ("mobs", "mob", "results", "items", "rows", "data", "records", "entries"):
        if container in payload:
            return rows_in(payload[container])
    if any(key in payload for key in ("name", "display_name", "displayName", "template_id", "templateId",
                                       "parsed_data", "promoted_template_id")):
        return [effective_row(payload)]
    return [dict(value, template_id=key) for key, value in payload.items()
            if str(key).isdigit() and isinstance(value, dict)]


def effective_row(row):
    parsed = row.get("parsed_data")
    return {**parsed, **row} if isinstance(parsed, dict) else row


def field(row, *names):
    fields = {str(key).casefold().replace("_", ""): value for key, value in row.items()}
    return next((value for name in names
                 if (value := fields.get(name.casefold().replace("_", ""))) not in (None, "", [], {})), "")


def template_id(row):
    value = field(row, "template_id", "promoted_template_id", "id", "mob_id")
    return str(value) if str(value).isdecimal() else ""


def label(value):
    if isinstance(value, dict):
        return display_text(field(value, "name", "label", "text", "display_name"))
    if isinstance(value, list):
        return " / ".join(text for item in value if (text := label(item)))
    return display_text(value) if isinstance(value, str) else ""


def search_matches(rows, query, exact):
    target = name_key(query)
    matching = {}
    for row in rows:
        name = label(field(row, "name", "display_name", "promoted_display_name", "label", "mob_name"))
        key = name_key(name)
        if (key == target or (not exact and target in key)) and (identity := template_id(row)):
            matching.setdefault(identity, row)
        if len(matching) >= 12:
            break
    return matching


def ocr_matches(rows, query):
    target = name_key(query)
    if len(target) < 6:
        return {}
    candidates = {}
    for row in rows:
        key = name_key(label(field(row, "name", "display_name", "promoted_display_name", "label", "mob_name")))
        identity = template_id(row)
        if not key or not identity:
            continue
        ratio = SequenceMatcher(None, target, key, autojunk=False).ratio()
        if ratio >= .82:
            score, matches = candidates.setdefault(key, (ratio, {}))
            if len(matches) < 12:
                matches.setdefault(identity, row)
    ranked = sorted(candidates.values(), key=lambda entry: -entry[0])
    if not ranked or ranked[0][0] < .89 or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < .05):
        return {}
    return ranked[0][1]


def canonical_stat(stats, keyword, *, percent=True):
    values = []
    for key, amount in stats.items():
        name = str(key).casefold().replace("_", "")
        if not name.startswith("canonical") or type(amount) not in (int, float) or not amount:
            continue
        school_and_stat = name.removeprefix("canonical")
        school = next((part for part in (*SCHOOLS, "universal", "all", "global")
                       if school_and_stat.startswith(part)), "")
        if not school:
            continue
        stat = school_and_stat[len(school):]
        if stat == "reducedamage":
            if keyword == "boost" and amount < 0:
                amount = -amount
            elif keyword != "resist" or amount < 0:
                continue
        elif keyword == "outgoing":
            if stat not in ("adddamage", "damage", "damagepercent", "outgoingdamage", "outgoingboost"):
                continue
        elif keyword == "boost":
            if stat not in ("boost", "incomingboost", "incomingdamageboost"):
                continue
        elif keyword not in stat:
            continue
        suffix = "%" if percent else ""
        school_label = school.capitalize() if school in SCHOOLS else "All schools"
        values.append(f"{amount:g}{suffix} {school_label}")
    return " · ".join(dict.fromkeys(values))


def extra_combat_stats(row, combat, stats):
    extras = {}
    mastery = [school.capitalize() for school in SCHOOLS if stats.get(f"Canonical{school.capitalize()}Mastery")]
    if mastery:
        extras["Mastery"] = ", ".join(mastery)
    for label, keyword, percent in (
        ("Accuracy", "accuracy", True),
        ("Critical rating", "criticalhit", False),
        ("Block rating", "block", False),
        ("Pierce", "armorpiercing", True),
        ("Pip conversion", "pipconversion", False),
    ):
        if value := canonical_stat(stats, keyword, percent=percent):
            extras[label] = value
    for label, key, suffix in (
        ("Power pip chance", "CanonicalPowerPip", "%"),
        ("Shadow rating", "CanonicalShadowPipRating", ""),
        ("Max shadow pips", "max_shadow_pips", ""),
    ):
        value = stats.get(key, field(combat, key) or field(row, key))
        if type(value) in (int, float):
            extras[label] = f"{value:g}{suffix}"
    basic = field(combat, "starting_pips") or field(row, "starting_pips")
    power = field(combat, "starting_power_pips") or field(row, "starting_power_pips")
    if basic or power:
        extras["Starting pips"] = f"{basic or 0} normal · {power or 0} power"
    return extras


def convert(row, combat):
    name = label(field(row, "name", "display_name", "promoted_display_name", "label", "mob_name"))
    identity = template_id(row)
    school = label(field(row, "schools", "school", "school_names", "school_name", "primary_school"))
    if not school:
        school = label(field(combat, "schools", "school", "school_names", "school_name", "primary_school"))
    world = label(field(row, "world", "world_name", "worldName", "worlds"))
    effects = row.get("all_effects")
    parsed_stats = effects.get("stats") if isinstance(effects, dict) else row.get("stats")
    stats = dict(parsed_stats) if isinstance(parsed_stats, dict) else {}
    if isinstance(combat.get("stats"), dict):
        stats.update(combat["stats"])
    health = field(combat, "health", "hp", "max_health", "maxHealth")
    health = health or field(row, "health", "hp", "max_health", "maxHealth")
    resist = canonical_stat(stats, "resist") or field(combat, "resist", "resists", "resistance")
    resist = resist or field(row, "resist", "resists", "resistance")
    boost = canonical_stat(stats, "boost") or field(combat, "boost", "boosts", "incoming_boost")
    boost = boost or field(row, "boost", "boosts", "incoming_boost")
    outgoing = canonical_stat(stats, "outgoing") or field(combat, "outgoing_boost", "damage")
    outgoing = outgoing or field(row, "outgoing_boost", "damage")
    rank = field(row, "rank", "level")
    mob_type = field(combat, "mob_type") or field(row, "mob_type")
    is_boss = name_key(display_text(mob_type)) == "boss" if mob_type else row.get("boss_mob") is True
    portrait = field(row, "portrait_url", "portrait", "image_url", "image", "icon_url", "icon")
    if isinstance(portrait, dict):
        portrait = field(portrait, "url", "src")
    return {
        "id": identity, "name": name, "world": world, "school": school, "health": display_text(health),
        "rank": display_text(rank), "resist": readable_stat(resist), "boost": readable_stat(boost),
        "outgoing_boost": readable_stat(outgoing), "extra_stats": extra_combat_stats(row, combat, stats),
        "portrait": portrait if isinstance(portrait, str) else "",
        "is_boss": is_boss,
    }


def lookup(query, exact):
    try:
        data = request_data("/search", q=query, search=query)
    except HTTPError as error:
        if error.code not in (400, 404, 422):
            raise
        data = []
    rows = rows_in(data)
    matched = search_matches(rows, query, exact)
    if not matched and exact:
        matched = ocr_matches(rows, query)
    if not matched:
        matched = search_matches(rows_in(request_data("", search=query)), query, exact)
    if not matched:
        return ()
    try:
        stats = rows_in(request_data("/combat-stats", ids=",".join(matched)))
    except HTTPError as error:
        if error.code not in (400, 404):
            raise
        stats = ()
    by_id = {template_id(row): row for row in stats}
    records = []
    for position, (identity, row) in enumerate(matched.items()):
        combat = by_id.get(identity, {})
        record = convert(row, combat)
        if position < 3 and (not record["health"] or not record["school"]):
            try:
                detail = next(iter(rows_in(request_data(f"/{identity}/preview"))), {})
                record = convert({**detail, **row}, combat)
            except HTTPError as error:
                if error.code not in (400, 404):
                    raise
        records.append(record)
    return tuple(records)


def build_mob(record):
    name = record["name"]
    rank = record.get("rank", "")
    description = " · ".join(part for part in (record.get("world"), f"Rank {rank}" if rank else "") if part)
    extra = record.get("extra_stats")
    extra_stats = tuple((key, value) for key, value in extra.items()
                        if isinstance(key, str) and isinstance(value, str)) if isinstance(extra, dict) else ()
    return Boss(name, name, description, record.get("school", ""), record.get("health", ""),
                record.get("resist", ""), record.get("boost", ""), (),
                f"https://www.wizard404.com/mob/{record['id']}", portrait_url=record.get("portrait", ""),
                outgoing_boost=record.get("outgoing_boost", ""), is_boss=record.get("is_boss") is True,
                extra_stats=extra_stats)


def combined_bosses(codex, records):
    bosses = list(codex.bosses) if codex else []
    codex_indexes = {}
    for index, boss in enumerate(bosses):
        codex_indexes.setdefault(name_key(boss.name), []).append(index)
    by_name = {}
    for record in records:
        by_name.setdefault(name_key(record["name"]), []).append(record)
    for name, variants in by_name.items():
        candidates = codex_indexes.get(name, ())
        matched = {}
        if len(candidates) == 1:
            old = bosses[candidates[0]]
            school = set(name_key(old.school).split())
            compatible = [row for row in variants if school.intersection(name_key(row.get("school", "")).split())]
            if len(compatible) == 1:
                matched[compatible[0]["id"]] = candidates[0]
            elif len(variants) == 1 and (not school or not variants[0].get("school")):
                matched[variants[0]["id"]] = candidates[0]
        for record in variants:
            mob = build_mob(record)
            if (index := matched.get(record["id"])) is not None:
                old = bosses[index]
                bosses[index] = replace(old, world=old.world or mob.world, school=mob.school or old.school,
                                        health=mob.health or old.health, resist=mob.resist or old.resist,
                                        boost=mob.boost or old.boost, outgoing_boost=mob.outgoing_boost or old.outgoing_boost,
                                        extra_stats=mob.extra_stats or old.extra_stats, wiki_url=mob.wiki_url,
                                        portrait_url=mob.portrait_url or old.portrait_url)
            else:
                if len(variants) > 1:
                    parts = [part for part in (mob.school, mob.world, f"#{record['id']}") if part]
                    mob = replace(mob, label=f"{mob.name} ({' · '.join(parts)})")
                bosses.append(mob)
    return bosses
