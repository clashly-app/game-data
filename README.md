# Game data of Clash of Clans

The numbers the game itself uses (health, damage, ranges, times, prices), saved by version.

| Folder | Content |
|---|---|
| `<version>/tables/` | The game's tables as readable CSV. The highest version is the newest one here |
| `<version>/fingerprint.json` | The game's own list of all its files with SHA-1 checksums; its `sha` is the ID of this build |
| `<version>/CHANGES.md` | What changed against an older version (its first line says which) |

This project is not affiliated with or endorsed by Supercell. The data belongs to Supercell. The [MIT licence](LICENSE) covers `update.py` and the
other files written for this repository, not the data in the version folders.

## Which file answers which question

All in `<version>/tables/logic/`. Names in code style are columns.

| Question | File |
|---|---|
| Building: health, damage, range, size | `buildings.csv`: `Hitpoints`, `DPS`, `AttackRange`, `Width` |
| Town Hall weapon and other weapons on buildings | `weapons.csv` |
| Extra levels (supercharge) of a building | `mini_levels.csv` |
| Crafted defenses | `seasonal_defense.csv` (seasons) -> `seasonal_defense_archetypes.csv` (each defense) -> `seasonal_defense_modules.csv` (its levels) and `special_abilities.csv` (range, damage) |
| Trap: damage, trigger, radius | `traps.csv`: `Damage`, `TriggerRadius`, `DamageRadius` |
| Troop or siege machine: health, damage, speed, housing space | `characters.csv` |
| Squad: who is in it and how many | `squads.csv` |
| Hero health, damage, speed | `heroes.csv` |
| Hero equipment | `character_items.csv` |
| Pets | `pets.csv` |
| Guardians | `guardians.csv` -> `CharacterDatas` names their row in `characters.csv` |
| What an ability does | `special_abilities.csv` |
| Spell: radius, damage, duration, number of hits | `spells.csv`: `Radius`, `Damage`, `NumberOfHits`, `TimeBetweenHitsMS` |
| How a shot flies: speed, longest flight, does it follow its target | `projectiles.csv`: `Speed`, `MaxTravelTime`, `DontTrackTarget` |
| How many of a building or trap a Town Hall may have | `townhall_levels.csv`: one row per Town Hall, one column per building |
| League modifiers (weaker attackers, stronger defenses) | `battle_modifiers.csv`; `league_tiers.csv` and `war_leagues.csv` say in `BattleModifier` which league uses which |
| Rules for all battles | `globals.csv` |
| The name a player sees | `../localization/texts.csv`: look up the `TID` |

The name in a table is not always the name on the screen: `TID_HASTE` is the Rage Spell. When unsure, look up the `TID`.

## How to read a table

- Line 1 holds the column names, **line 2 the types** (`String`, `int`, `boolean`). Data starts at line 3.
- **A blank name** means: one more level of the unit above.
- **A blank cell** has the value of **the row above it**, not that of level 1. Example: `Projectile` of the Wizard in `characters.csv`
  is `..._Projectile` at level 1, `..._Projectile_lvl4` at levels 8 to 12 and blank at 13 to 15. Those still shoot the level 4 one.
  The filling stops at the next name. If no row above has a value, the unit does not have that property.
- Exceptions: in `townhall_levels.csv` every row has a name, and a blank is the number of the Town Hall below (`Cannon` is 7 at Town
  Hall 11 and blank up to 19). In `battle_modifiers.csv` each row is a rule of its own, and a blank means "not for these".
  Prices and times to upgrade are blank at the last level because there is no next one.
- **The first row is not always level 1.** Super troops start at the level the player sees, in `VisualLevel` (Super Barbarian: 5).
- **Units:** distances in hundredths of a tile (`AttackRange` 450 = 4.5 tiles), times in milliseconds (`AttackSpeed` 850 = one hit every
  0.85 s), speeds in hundredths of a tile per second. Columns that end in `D`, `H`, `M`, `S` are days, hours, minutes, seconds. A few
  columns differ, such as `ActivationRadius` in `guardians.csv` (20); compare with other rows before you trust a unit.
- `DPS` is damage per second. One hit is `DPS` x `AttackSpeed` / 1000. A negative value heals. `Permil` means thousandths.
- Several values in one cell are separated by `;`.
- A few tables have no real header (`csv/animations.csv`, `csv/skin_cameras.csv`, `logic/upgrade_tasks.csv`). They do not matter for battles.
- **One unit is spread over many tables.** Follow the names: `heroes.csv` (`SpecialAbilities`) -> `character_items.csv` (equipment: the hero in
  `AllowedCharacters`, what it does in `MainAbilities` at the level in `MainAbilityLevels`; it also adds health and damage) ->
  `special_abilities.csv` (`Projectile`, `CastSpell`, `SpawnedTroop` in `characters.csv`) -> `projectiles.csv` (`HitSpell`) -> `spells.csv`.
- **A limit can sit in another table.** The Dark Orb has `PenetratingExtraRange` 12000 (120 tiles) in `special_abilities.csv`, but `Speed` 1250 and
  `MaxTravelTime` 1250 in `projectiles.csv` stop it after about 16. Read all filled columns of every row on the way.

## How to get new data

The daily job does this by itself. By hand, with Python 3.14 or later and curl:

    python3 update.py                         # get the newest version, if it is not here yet (about a minute)
    python3 update.py --fingerprint SHA       # get a certain build of the game
    python3 update.py --diff 19.32.5 19.32.20 # compare two versions

Then read `<version>/CHANGES.md`. Tables that matter for battles come first. A line reads `table | name and levels | column | old -> new`.
"columns added" often means a new rule. Lists without levels (prices, missions) are compared by position, so one line put in the middle shows
up as many changes. The game also loads balance changes without a new app, so a new version can come at any time.

### Where it comes from

All files come from Supercell's own server, `https://game-assets.clashofclans.com/<build ID>/<file>`, and are checked against its `fingerprint.json`.
Only the build ID (the fingerprint, 40 characters) comes from others: the public reports of
[NotAmti](https://github.com/NotAmti/Clash-of-Clans-Datamine/tree/main/reports), with the Android app package on apkpure.net as backup, which misses
later balance changes. `update.py` asks both and takes the highest version. If both fail, open the newest report in a browser, copy the ID at its top and use
`--fingerprint`. If the server answers 403, there is no such build. If "the game changed its layout" appears, compare the file names in
`fingerprint.json` with `WANTED` in `update.py`; if tables are unreadable, look at `unpack`.

## The daily job

`.github/workflows/daily.yml` runs `update.py` every day at 05:23 UTC, or by hand under Actions > Daily update, and commits a new version to `main`.
If one of the two sources gives no usable answer, the run shows a warning; if both fail, it fails.
