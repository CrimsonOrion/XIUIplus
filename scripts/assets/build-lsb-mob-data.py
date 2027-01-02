"""Pack LandSandBoat's mob data for the Retail profile's offline lookup.

Reads a LandSandBoat checkout (data/ecosystems.yaml, data/enums/*.yaml and data/zones/<zone>/mobs.yaml) and writes:

* assets/mobs/lsb_mobs.bin: the same XIM2 layout as phoenix_mobs.bin (see build-mob-data.py), one record per spawn.
* assets/mobs/lsb_mobs.meta: the LandSandBoat commit and counts.
* src/runtime/resources/lsb_spawn_data.hpp: spawn-slot placeholder and lottery relationships, like
  build-phoenix-data.py's spawn_slots for Phoenix.

Values come from the static YAML data (species, family and ecosystem attributes, then the template's and the spawn's
own), not from a running server, so anything a mob script sets at spawn is not included.

lsb-mob-corrections.json holds what retail does differently: zone id -> mob name -> behaviors to overwrite
(aggressive, links, true_detection). `--patch` applies it to the existing lsb_mobs.bin without a checkout.
"""

import argparse
import json
import re
import struct
from datetime import date
import sys
from copy import deepcopy
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is required: python -m pip install pyyaml")

ROOT = Path(__file__).resolve().parents[2]
CORRECTIONS = Path(__file__).with_name("lsb-mob-corrections.json")
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
RECORD = struct.Struct('<5I2Hh12h4h8b10b8B')  # build-mob-data.py's mob_record layout
ELEMENTS = ['fire', 'ice', 'wind', 'earth', 'thunder', 'water', 'light', 'dark']
ABSORB_MODS = ['fire_absorb', 'ice_absorb', 'wind_absorb', 'earth_absorb', 'ltng_absorb', 'water_absorb',
               'light_absorb', 'dark_absorb']
# headsup_dump.cpp's kSdtMods: slashing, piercing, impact, hand-to-hand, then the elements.
PHYSICAL = [('slashing', 'slash_sdt'), ('piercing', 'pierce_sdt'), ('blunt', 'impact_sdt'), ('h2h', 'hth_sdt')]
# headsup_dump.cpp's kStatusRankMods.
STATUS_RANKS = ['paralyze', 'bind', 'silence', 'slow', 'poison', 'light_sleep', 'dark_sleep', 'blind', 'stun', 'gravity']
# The server makes a mob with no listed job a WAR. That only means something for kinds of mob that have real jobs.
JOB_FAMILIES = {"aern", "antica", "bugbear", "demon", "dvergr", "fomor", "gigas", "goblin", "lamiae", "mamool_ja", "orc",
                "qiqirn", "quadav", "sahagin", "shadow", "tonberry", "troll", "velkk", "yagudo"}
# Temenos and Apollyon: many mobs are named for other jobs' armor, so a missing job is unknown.
UNKNOWN_JOB_ZONES = {37, 38}
# HeadsUp gen_mobdata.py MobFlag and Trait.
AGGRESSIVE, ALWAYS_AGGRO, NO_AGGRO, NOTORIOUS, CHARMABLE, LINK, TRUE_DETECTION, FOLLOWS = 1, 2, 4, 8, 16, 32, 64, 128
REGEN, REFRESH, REGAIN, SHADOWS, COUNTER = 1, 2, 4, 8, 16
CORRECTION_FLAGS = {'aggressive': AGGRESSIVE, 'links': LINK, 'true_detection': TRUE_DETECTION}
FLAGS_OFFSET = 78  # mob_record's flags byte
# build-mob-data.py's ADD_EFFECTS, stored as index + 1 (0 is none).
ADD_EFFECTS = ['Unknown', 'Fire Damage', 'Ice Damage', 'Wind Damage', 'Earth Damage', 'Thunder Damage', 'Water Damage',
    'Light Damage', 'Dark Damage', 'HP Drain', 'MP Drain', 'TP Drain', 'Poison', 'Paralysis', 'Blindness', 'Silence',
    'Slow', 'Stun', 'Bind', 'Weight', 'Sleep', 'Petrify', 'Plague', 'Curse I', 'Terror', 'Amnesia', 'Mute',
    'Attack Down', 'Defense Down', 'Evasion Down', 'Absorb Status']
ADD_EFFECT_ALIASES = {'Petrification': 'Petrify', 'Enamnesia': 'Amnesia'}
# HeadsUp compact.py: what a script's onAdditionalEffect adds, in the order looked for.
ADD_EFFECT_PATTERNS = (re.compile(r'xi\.mob\.ae\.([A-Z_]+)'), re.compile(r'effectId\s*=\s*xi\.effect\.([A-Z_]+)'),
                       re.compile(r'magicalElement\s*=\s*xi\.element\.([A-Z]+)'))
SCRIPT_IMMUNITY = re.compile(r'addImmunity\(\s*xi\.immunity\.([A-Z_]+)')
UPPER_WORDS = {'hp', 'mp', 'tp', 'ii', 'iii', 'iv', 'v', 'vi'}
LOWER_WORDS = {'of', 'the', 'and', 'a', 'an', 'in', 'on', 'to', 'for', 'with', 'from'}
PER_TEN_THOUSAND = 10000


def read_yaml(path):
    return yaml.load(path.read_text(encoding="utf-8-sig"), Loader=LOADER) or {}


def merge(base, override):
    """Nested maps merge key by key; lists and scalars replace what they override."""
    result = deepcopy(base) if base else {}
    for key, value in (override or {}).items():
        if value is None:
            continue
        result[key] = merge(result.get(key, {}), value) if isinstance(value, dict) else deepcopy(value)
    return result


def load_species(source):
    species = {}
    for ecosystem in read_yaml(source / "data/ecosystems.yaml")["ecosystems"].values():
        for family_name, family in ecosystem["families"].items():
            family_attributes = merge(ecosystem.get("attributes"), family.get("attributes"))
            for name, entry in family["species"].items():
                species[name] = merge(family_attributes, entry.get("attributes"))
                species[name]["family"] = family_name
    return species


def title(name):
    """compact.py's title: 'HP_DRAIN' as the game writes it, 'HP Drain'."""
    words = [w for w in name.lower().replace('_', ' ').split(' ') if w]
    return ' '.join(w.upper() if w in UPPER_WORDS else w if w in LOWER_WORDS and i else w.capitalize()
                    for i, w in enumerate(words))


class Scripts:
    """What each mob script adds that the YAML doesn't: immunities and the additional effect of its melee hits."""

    def __init__(self, source, immunity_bits):
        self.folders = {p.name.lower().replace('-', '_'): p for p in (source / "scripts/zones").glob("*")}
        self.immunity_bits, self.facts = immunity_bits, {}

    def facts_for(self, zone_folder, script):
        key = (zone_folder, script)
        if key not in self.facts:
            folder = self.folders.get(zone_folder)
            path = folder / "mobs" / f"{script}.lua" if folder else None
            text = path.read_text(encoding="utf-8-sig", errors="replace") if path and path.is_file() else ''
            immunity = 0
            for name in SCRIPT_IMMUNITY.findall(text):
                immunity |= self.immunity_bits.get(name.lower(), 0)
            effect = 0
            if 'onAdditionalEffect' in text or 'mobMod.ADD_EFFECT' in text:
                body = text.split('onAdditionalEffect', 1)[1] if 'onAdditionalEffect' in text else ''
                name = 'Unknown'
                for number, pattern in enumerate(ADD_EFFECT_PATTERNS):
                    found = pattern.search(body)
                    if found:
                        name = title(found.group(1)) + (' Damage' if number == len(ADD_EFFECT_PATTERNS) - 1 else '')
                        break
                name = ADD_EFFECT_ALIASES.get(name, name)
                effect = ADD_EFFECTS.index(name) + 1 if name in ADD_EFFECTS else 1
            self.facts[key] = (immunity, effect)
        return self.facts[key]


TRAIT_MODS = {'regen': REGEN, 'refresh': REFRESH, 'regain': REGAIN, 'counter': COUNTER}


def load_job_traits(source, job_ids):
    """(job, level, trait bit) for the job traits that give a mob Regen, Refresh, Regain or Counter (data/traits.yaml)."""
    rows, found = [], set()
    for trait in read_yaml(source / "data/traits.yaml")["traits"].values():
        for job, levels in (trait.get("jobs") or {}).items():
            for rank, entry in levels.items():
                level = entry["level"] if isinstance(entry, dict) else entry
                for name, value in ((trait.get("ranks") or {}).get(rank) or {}).items():
                    if name in TRAIT_MODS and value > 0:
                        rows.append((job_ids[job], level, TRAIT_MODS[name]))
                        found.add(name)
    # No job trait gives Regain. Without the others the format has changed, and the snapshot would lose them unnoticed.
    missing = {'regen', 'refresh', 'counter'} - found
    if missing:
        sys.exit(f"data/traits.yaml: no job trait gives {', '.join(sorted(missing))}")
    return rows


def clamp(value, low, high):
    return max(low, min(high, int(round(value))))


def damage_taken(mods, magic_all):
    """compact.py's damage_taken: each kind's multiplier less 1, in ten-thousandths."""
    def ratio(name):
        return mods.get(name, 0) / PER_TEN_THOUSAND

    def kind(uncapped, capped, low=0.5, high=float('inf')):
        return max(1 + ratio(uncapped), 0.0) * min(max(1 + ratio(capped) + ratio('dmg'), low), high)

    physical, ranged = kind('udmgphys', 'dmgphys'), kind('udmgrange', 'dmgrange')
    breath = kind('udmgbreath', 'dmgbreath', high=1.5)
    magic = max(1 + ratio('udmgmagic') + magic_all / PER_TEN_THOUSAND, 0.0) * max(
        max(1 + ratio('dmgmagic') + ratio('dmg'), 0.5) + ratio('dmgmagic_ii'), 0.125)
    return [clamp((value - 1) * PER_TEN_THOUSAND, -32768, 32767) for value in (physical, magic, ranged, breath)]


def load_corrections():
    if not CORRECTIONS.exists():
        return {}
    return {zone: mobs for zone, mobs in json.loads(CORRECTIONS.read_text(encoding="utf-8")).items() if isinstance(mobs, dict)}


def corrected_flags(flags, correction):
    for key, value in correction.items():
        if key not in CORRECTION_FLAGS:
            sys.exit(f"{CORRECTIONS.name}: unknown behavior '{key}'")
        flags = flags | CORRECTION_FLAGS[key] if value else flags & ~CORRECTION_FLAGS[key]
    return flags


def check_matched(corrections, matched):
    for zone_id, mobs in corrections.items():
        for name in mobs:
            if (zone_id, name) not in matched:
                sys.exit(f"{CORRECTIONS.name}: no '{name}' in zone {zone_id}")


def patch(corrections):
    """Apply the corrections to the lsb_mobs.bin already in the tree."""
    path = ROOT / "assets/mobs/lsb_mobs.bin"
    data = bytearray(path.read_bytes())
    magic, count, stride, name_bytes = struct.unpack_from('<4s3I', data)
    if magic != b'XIM2' or stride != RECORD.size or 16 + count * stride + name_bytes != len(data):
        sys.exit("lsb_mobs.bin does not match mob_record")
    names = bytes(data[16 + count * stride:])
    changed, matched = 0, set()
    for index in range(count):
        offset = 16 + index * stride
        fields = RECORD.unpack_from(data, offset)
        name_offset, zone_id = fields[1], fields[5]
        zone = corrections.get(str(zone_id))
        if not zone:
            continue
        name = names[name_offset:names.index(b"\0", name_offset)].decode("utf-8")
        if name not in zone:
            continue
        matched.add((str(zone_id), name))
        flags = corrected_flags(data[offset + FLAGS_OFFSET], zone[name])
        if flags != data[offset + FLAGS_OFFSET]:
            data[offset + FLAGS_OFFSET] = flags
            changed += 1
    check_matched(corrections, matched)
    path.write_bytes(data)
    print(f"Corrections: {changed} records changed for {len(matched)} mobs")


def record(spawn_id, zone_id, name_offset, template, spawn, species, enums, placeholder_of, script_facts, correction):
    attributes = merge(species[template["species"]], template.get("attributes"))
    attributes = merge(attributes, spawn.get("attributes"))
    behaviors = attributes.get("behaviors") or {}
    resists = attributes.get("resists") or {}
    mods = attributes.get("mods") or {}
    mob_mods = attributes.get("mob_mods") or {}

    detects = 0
    for flag in attributes.get("detects") or []:
        detects |= enums["detects"].get(flag, 0)

    script_immunity, add_effect = script_facts
    immunity = int(mob_mods.get("immunity", 0)) | script_immunity
    for status in resists.get("immune_status") or []:
        immunity |= enums["immunity"].get(status, 0)

    flags = 0
    if behaviors.get("aggressive"):
        flags |= AGGRESSIVE
    if mob_mods.get("always_aggro"):
        flags |= ALWAYS_AGGRO
    if "notorious" in (template.get("type") or []):
        flags |= NOTORIOUS
    # Notorious monsters can't be charmed whatever their family allows.
    if attributes.get("charmable") and not flags & NOTORIOUS:
        flags |= CHARMABLE
    if behaviors.get("links") and not mob_mods.get("no_link"):
        flags |= LINK
    if behaviors.get("true_detection"):
        flags |= TRUE_DETECTION
    if "follow" in (template.get("roam") or []):
        flags |= FOLLOWS
    flags = corrected_flags(flags, correction)

    physical = resists.get("dmg_physical") or {}
    sdt = [physical.get(key, 0) + mods.get(mod, 0) for key, mod in PHYSICAL]
    sdt += [mods.get(element + "_sdt", 0) for element in ELEMENTS]
    element_ranks = [(resists.get("rank_element") or {}).get(e, 0) + mods.get(e + "_res_rank", 0) for e in ELEMENTS]
    status_ranks = [(resists.get("rank_status") or {}).get(s, 0) + mods.get(s + "_res_rank", 0) for s in STATUS_RANKS]

    traits = 0
    for bit, names in ((REGEN, ['regen']), (REFRESH, ['refresh']), (REGAIN, ['regain']),
                       (SHADOWS, ['blink', 'utsusemi']), (COUNTER, ['counter'])):
        if any(mods.get(name, 0) > 0 for name in names):
            traits |= bit
    absorbs = sum(1 << bit for bit, mod in enumerate(ABSORB_MODS) if mods.get(mod, 0) >= 100)

    jobs = attributes.get("jobs")
    if not jobs:
        known = attributes["family"] in JOB_FAMILIES or spawn.get("template", "").lower().endswith("_war")
        jobs = ["war"] if known and zone_id not in UNKNOWN_JOB_ZONES else ["none"]
    main = enums["job"].get(jobs[0], 0)
    sub = enums["job"].get(jobs[1], 0) if len(jobs) > 1 else main
    level = spawn.get("level") or [0, 0]
    # Mobs learn their main job's traits like players do, by level.
    for job, trait_level, bit in enums["job_traits"]:
        if job == main and level[0] and trait_level <= level[0]:
            traits |= bit
    respawn = int((attributes.get("spawn") or {}).get("respawn", 0))
    if not add_effect and mob_mods.get("add_effect"):
        add_effect = 1

    return RECORD.pack(spawn_id, name_offset, respawn, placeholder_of, immunity, zone_id, detects,
                       clamp(mob_mods.get("exp_level_mod", 0), -32768, 32767),
                       *(clamp(v, -32768, 32767) for v in sdt),
                       *damage_taken(mods, (resists.get("dmg_magic") or {}).get("all", 0)),
                       *(clamp(v, -128, 127) for v in element_ranks), *(clamp(v, -128, 127) for v in status_ranks),
                       clamp(level[0], 0, 255), clamp(level[1], 0, 255), flags, main, sub, traits, add_effect, absorbs)


def spawn_relations(slots):
    """build-phoenix-data.py's spawn_slots: (member, target, chance, cooldown, placeholder) for every slot."""
    edges = set()
    for group in slots or []:
        members = group.get("members") or {}
        candidates = [(int(key), value or {}) for key, value in members.items() if isinstance(key, int)]
        normal = [key for key, value in candidates if not value.get("chance", 0)]
        for target, value in candidates:
            chance = int(value.get("chance", 0))
            if chance <= 0:
                continue
            cooldown = int(value.get("cooldown", 0))
            edges.add((target, target, chance, cooldown, False))
            for placeholder in normal:
                edges.add((placeholder, target, chance, cooldown, True))
    return edges


ID_ENTRY = re.compile(r"^\s*([A-Z0-9_]+)\s*=\s*(.+?),?\s*(?:--.*)?$")
FIRST_ID = re.compile(r"^GetFirstID\('([^']+)'\)\s*(?:([+-])\s*(\d+))?$")
TABLE_OF_IDS = re.compile(r"^GetTableOfIDs\('([^']+)'\)\s*(?:\[(\d+)\])?$")
PH_ENTRY = re.compile(r"^\s*\[\s*([^\]]+?(?:\[\d+\])?)\s*\]\s*=\s*([^,]+?)\s*,")
ID_REFERENCE = re.compile(r"^(?:ID\.mob\.([A-Z0-9_]+)(?:\[(\d+)\])?|(\d+))\s*(?:([+-])\s*(\d+))?$")


def mob_ids(ids_lua, spawn_ids):
    """The numbers of a zone's IDs.lua `mob` table: plain numbers, GetFirstID and GetTableOfIDs (lists)."""
    ids, inside = {}, False
    for line in ids_lua.splitlines():
        if re.match(r"^\s*mob\s*=", line):
            inside = True
            continue
        if inside and re.match(r"^\s{4}\},?\s*$", line):
            break
        match = ID_ENTRY.match(line) if inside else None
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value.isdigit():
            ids[key] = int(value)
        elif first := FIRST_ID.match(value):
            found = spawn_ids.get(first.group(1))
            if found:
                offset = int(first.group(3) or 0) * (-1 if first.group(2) == '-' else 1)
                ids[key] = found[0] + offset
        elif table := TABLE_OF_IDS.match(value):
            found = spawn_ids.get(table.group(1))
            if found:
                ids[key] = found[int(table.group(2)) - 1] if table.group(2) and int(table.group(2)) <= len(found) else (
                    None if table.group(2) else found)
    return ids


def resolve(reference, ids):
    match = ID_REFERENCE.match(reference.strip())
    if not match:
        return None
    name, index, number, sign, offset = match.groups()
    value = int(number) if number else ids.get(name)
    if isinstance(value, list):
        value = value[int(index) - 1] if index and int(index) <= len(value) else None
    elif index:
        value = None
    if value is None:
        return None
    return value + int(offset or 0) * (-1 if sign == '-' else 1)


def script_placeholders(source, zone_folder, spawn_ids):
    """Placeholder -> NM from the zone's NM scripts' entity.phList (the NMs not yet moved to mobs.yaml slots)."""
    folder = next((p for p in (source / "scripts/zones").glob("*") if p.name.lower().replace('-', '_') == zone_folder), None)
    if folder is None or not (folder / "IDs.lua").exists():
        return {}
    ids = mob_ids((folder / "IDs.lua").read_text(encoding="utf-8-sig", errors="replace"), spawn_ids)
    result = {}
    for script in sorted((folder / "mobs").glob("*.lua")):
        text = script.read_text(encoding="utf-8-sig", errors="replace")
        if "phList" not in text:
            continue
        body = text.split("phList", 1)[1].split("}", 1)[0]
        for line in body.splitlines():
            entry = PH_ENTRY.match(line)
            if entry:
                placeholder, nm = resolve(entry.group(1), ids), resolve(entry.group(2), ids)
                if placeholder and nm and placeholder != nm:
                    result.setdefault(placeholder, nm)
    return result


def display_name(template_key, template):
    return template.get("display_name", template_key).replace("_", " ")


def build(source, commit):
    species = load_species(source)
    enums = {name: read_yaml(source / f"data/enums/{name}.yaml")["values"]
             for name in ("zone", "job", "detects", "immunity")}
    enums["job_traits"] = load_job_traits(source, enums["job"])
    corrections, matched = load_corrections(), set()
    rows, edges, zones, script_links = {}, set(), 0, [0]
    scripts = Scripts(source, enums["immunity"])
    names, offsets = bytearray(), {}
    for enum_name, zone_id in sorted(enums["zone"].items(), key=lambda entry: entry[1]):
        path = source / "data/zones" / enum_name / "mobs.yaml"
        if not path.exists():
            continue
        document = read_yaml(path)
        templates = document.get("templates") or {}
        spawns = document.get("spawns") or {}
        zone_edges = spawn_relations(document.get("slots"))
        edges |= zone_edges
        placeholder_of = {}
        for member, target, _, _, placeholder in sorted(zone_edges):
            if placeholder:
                placeholder_of.setdefault(member, target)
        spawn_ids = {}
        for spawn_id, spawn in sorted(spawns.items()):
            if spawn.get("template"):
                spawn_ids.setdefault(spawn["template"], []).append(int(spawn_id))
        for member, target in script_placeholders(source, enum_name, spawn_ids).items():
            template = templates.get((spawns.get(member) or {}).get("template"), {})
            # An NM listed against another NM (one can't spawn while the other is up) is not a placeholder.
            if member in spawns and "notorious" not in (template.get("type") or []):
                placeholder_of.setdefault(member, target)
                script_links[0] += 1
        if spawns:
            zones += 1
        for spawn_id, spawn in spawns.items():
            template_key = spawn.get("template")
            if not template_key or template_key not in templates:
                continue
            name = display_name(template_key, templates[template_key])
            if name in corrections.get(str(zone_id), {}):
                matched.add((str(zone_id), name))
            if name not in offsets:
                offsets[name] = len(names)
                names.extend(name.encode("utf-8") + b"\0")
            rows[int(spawn_id)] = record(int(spawn_id), zone_id, offsets[name], templates[template_key], spawn,
                                         species, enums, placeholder_of.get(int(spawn_id), 0),
                                         scripts.facts_for(enum_name, spawn.get("script") or template_key),
                                         corrections.get(str(zone_id), {}).get(name, {}))

    check_matched(corrections, matched)
    data = b"".join(rows[key] for key in sorted(rows))
    count = len(rows)
    (ROOT / "assets/mobs/lsb_mobs.bin").write_bytes(struct.pack('<4s3I', b'XIM2', count, RECORD.size, len(names)) + data + names)
    (ROOT / "assets/mobs/lsb_mobs.meta").write_text(
        f"lsb_commit\t{commit}\nmobs\t{count}\nzones\t{zones}\nspawnRelations\t{len(edges)}\n", encoding="utf-8", newline="\n")

    lines = [f'        {{{m}u, {t}u, {c}, {cd}u, {str(p).lower()}}},' for m, t, c, cd, p in sorted(edges)]
    header = ('#pragma once\n\n// Generated by scripts/assets/build-lsb-mob-data.py from LandSandBoat ' + commit + '.\n'
              '#include "phoenix_spawn_data.hpp"\n\n#include <array>\n\nnamespace xiui::resources\n{\n'
              f'    inline constexpr const char* lsb_mob_data_source = "LandSandBoat {commit[:7]} ({date.today().isoformat()})";\n'
              f'    inline constexpr std::array<phoenix_spawn_relation, {len(lines)}> lsb_spawn_relations{{{{\n'
              + "\n".join(lines) + '\n    }};\n}\n')
    (ROOT / "src/runtime/resources/lsb_spawn_data.hpp").write_text(header, encoding="utf-8", newline="\n")
    print(f"LandSandBoat {commit[:10]}: {count} mobs in {zones} zones, {RECORD.size}-byte records, "
          f"{len(names)} name bytes, {len(edges)} spawn relationships, {script_links[0]} script placeholders")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path, nargs="?", help="LandSandBoat checkout (needs data/)")
    parser.add_argument("commit", nargs="?", help="the checkout's commit hash, recorded in the outputs")
    parser.add_argument("--patch", action="store_true", help="apply lsb-mob-corrections.json to the existing lsb_mobs.bin")
    arguments = parser.parse_args()
    if RECORD.size != 84:
        sys.exit("record layout does not match mob_record")
    if arguments.patch:
        patch(load_corrections())
    elif arguments.source is None or arguments.commit is None:
        parser.error("give the LandSandBoat checkout and its commit, or --patch")
    else:
        build(arguments.source, arguments.commit)


if __name__ == "__main__":
    main()
