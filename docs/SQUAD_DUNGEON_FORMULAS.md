# Squad Dungeon stat formulas

Each member's Damage, HP, Gather, Craft and Explore in a Squad Dungeon. The squad's power is the
sum over living members. Round down once, at the end.

## Shared terms

```
S        = floor((Power + Precision + Evasion + Hull + Unassigned stat points) / 4)
Setup(a) = (1 + Dungeon Setup boost / 100) × (1 + Dungeon Setup tier / 100) × (1 + Technology dungeon boost / 100)
PvP(a)   = 1 + (activity tiles % + Dungeon tiles %) / 100
```

## Equations

```
Damage  = (S + Weapon) × (1 + (Weapon boost + Precision boost) / 100) × Dragon × Setup(Battling) × PvP(Battling)
HP      = (S + Shield) × (1 + (Evasion boost + Hull boost) / 100) × Clones × Dragon × Setup(Battling) × PvP(Battling)
Gather  = (Laser + Probes) × (1 + (Rare drop + Common drop) / 100) × Droids × Dog × Setup(Gathering) × PvP(Gathering)
Craft   = Crafting level × (1 + Gear sum / 1000) × (1 + Craftron / 1000) × Cat × Setup(Crafting) × PvP(Crafting) × (1 + 3 × Forge level / 100)
Explore = (Engine + Sensors) × (1 + 2 × Voyager boost / 100) × Owl × Setup(Exploring) × PvP(Exploring)
```

Solo Dungeons use the same equations without PvP and Forge.

## Terms

| Term | Meaning |
| --- | --- |
| Power, Precision, Evasion, Hull | Your ship's stat points. Unassigned stat points count too. |
| Weapon, Shield, Laser, Probes, Engine, Sensors | The equipped part's item value. |
| Gear sum | All six part values added together. |
| Weapon / Precision / Evasion / Hull boost | Battling Technology boosts, in %. |
| Rare drop, Common drop | Gathering Technology base drop boosts, in %. |
| Voyager boost | Technology Voyager reward boost, in %. |
| Technology dungeon boost | Technology Dungeon battle / gather / craft / explore boost for that activity, in %. |
| Dungeon Setup boost, tier | The two % values set for that activity on the Dungeons page. |
| Clones, Droids | How many you own. |
| Dragon, Dog, Cat, Owl | 1 + pet level / 100 if that pet is in a pet slot, otherwise 1. |
| Craftron | Craftron 3000 level × (1 + tier / 100) × (1 + Technology module efficiency / 100). |
| Activity tiles % | Your squadron's PvP Battlefield tiles for that activity. Battling covers Damage and HP. |
| Dungeon tiles % | Your squadron's PvP Battlefield Dungeon tiles (Global Dungeon Boost). Counts for every stat. |
| Forge level | Your squadron's Forge building level. Craft only. |

Checked against the game's Squadron info, December 2026.
