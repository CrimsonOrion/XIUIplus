# Phoenix mob snapshot

`phoenix_mobs.bin` is built from [HeadsUp](https://github.com/Tanyrus/headsup/tree/161ad60f7d0ed10fd5b71a6889bd777a43d5dc7b), commit `161ad60f7d0ed10fd5b71a6889bd777a43d5dc7b`, using its `data/phoenix_mobs.tsv` and `data/phoenix_mob_info.tsv`. That dump pins Phoenix commit `11c6ee57720a8c6fd79c0fd46ff38ea8e074bf5e`, generated October 16, 2026: 64,702 mobs across 216 zones.

HeadsUp and Phoenix distribute this data under GPL-3.0-or-later; the accompanying license is retained. Original TSV, server dump tooling and provenance are available at the pinned HeadsUp repository. This snapshot describes that server build, not current hidden live-server values.

Regenerate from those TSVs:

```powershell
python scripts/assets/build-mob-data.py path/to/phoenix_mobs.tsv path/to/phoenix_mob_info.tsv assets/mobs/phoenix_mobs.bin
```

## LandSandBoat snapshot (Retail)

`lsb_mobs.bin` (resource 707) and `src/runtime/resources/lsb_spawn_data.hpp` serve the **Retail** combat rules; Horizon and Phoenix keep the Phoenix snapshot. They are built from [LandSandBoat](https://github.com/LandSandBoat/server) commit `85959e5055373153a6ab436b5d9605e993e39b78` (January 2, 2027; see `lsb_mobs.meta`): 80,191 mobs across 248 zones, in the same layout. LandSandBoat is an emulator, so its values approximate retail rather than reproduce hidden live values; it does carry retail's re-levelled zones and entity IDs, which a 75-cap server does not (Gusgen Mines' server ID 17580185 is a level 87-89 Madfly here, a level 30-34 Wight in Phoenix's).

The builder reads the YAML data directly instead of a running server: species, family and ecosystem attributes, then each template's and spawn's own; `data/traits.yaml` for the job traits mobs learn by level; and each mob script's `addImmunity` calls, additional effect and `phList` placeholders. What a script changes only at spawn time beyond those is not included. The server treats a mob with no listed job as a WAR; the builder keeps that only for kinds of mob that have real jobs (beastmen, demons, fomors and similar) and leaves the others without a job. Placeholder and lottery relationships come from the zones' `slots`, as for Phoenix. LandSandBoat distributes this data under GPL-3.0-or-later.

```powershell
python scripts/assets/build-lsb-mob-data.py path/to/LandSandBoat <commit>
```

## Binary layout

Binary layout: `XIM2`, record count, record stride and name-table byte count (little-endian 32-bit fields); sorted 84-byte records; deduplicated UTF-8 zero-terminated names. Damage adjustments and the physical, magic, ranged and breath damage-taken changes use `1 + value / 10000`; elemental absorbs are bits, and elemental/status resistance ranks and explicit immunities remain separate. Records also carry main/sub job, Regen/Refresh/Regain/Shadows/Counter traits and the additional effect, packed by the builder's fixed effect list. Family, exact live levels and respawn deadlines are unavailable and are not invented.

The Target spawn display supplements the finalized records with the effective Phoenix spawn-slot relationships in [assets/phoenix](../phoenix/README.md). Multiple NM candidates, source chances and base cooldowns remain distinct from an observed personal respawn timer.

Target information uses the installed client's native element and status artwork. The four physical-damage images in `icons` are the original Slashing, Piercing, Impact and H2H assets used by Lua XIUI's Mob Info, credited to ThornyFFXI/MobDB under the retained MIT license. `scripts/assets/build-icon-atlases.py` packs these into the embedded, padded `physical.bgra` atlas. Resources 704–705 contain the art/license; no external icon installation is needed. Light/Dark Sleep share the native Sleep icon with distinct native element badges. Provenance stays in these documents and notices, without a HUD footer.

The same original MobDB pack supplies PassiveNQ/HQ, AggroNQ/HQ, Link, Sight, TrueSight, Sound, Scent, Magic, JA and Blood. The builder packs these into `detection.bgra` (resource 706), sharing the retained MIT notice. HQ indicates notorious monsters; true sound reuses Sound artwork as in the Lua reference. Native dataset flags decide which cells appear. The row has no Detects heading and keeps readable fallback names for missing art.
