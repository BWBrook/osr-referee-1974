"""Structured rules bundle loader, integrity verifier, and table lookup helpers."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path
from typing import Any

_HD_RE = re.compile(r"^\s*(?:(0\.5|1/2)|(\d+)(?:\s*([+-])\s*(\d+))?)\s*$")
_DEFAULT_RULES_DIR = Path(__file__).resolve().parent.parent / "rules"


def parse_hd(hd: str | int | float, pip: int = 0) -> tuple[float, int]:
    """Parse a resolved Hit Dice value; reject ambiguous ranges such as '7-9'."""
    if isinstance(hd, (int, float)):
        if isinstance(hd, bool):
            raise ValueError("Boolean is not valid Hit Dice")
        if hd <= 0:
            raise ValueError(f"Hit Dice must be positive: {hd}")
        return float(hd), int(pip)
    raw = str(hd).strip()
    m = _HD_RE.match(raw)
    if not m:
        raise ValueError(f"Hit Dice must be resolved before lookup (got {hd!r})")
    if m.group(1):
        return 0.5, 0
    dice = int(m.group(2))
    parsed_pip = 0
    if m.group(3) and m.group(4):
        sign = 1 if m.group(3) == "+" else -1
        parsed_pip = sign * int(m.group(4))
    else:
        parsed_pip = int(pip)
    if dice <= 0:
        raise ValueError(f"Hit Dice count must be positive: {hd!r}")
    if parsed_pip < 0 and (dice != 1 or parsed_pip != -1):
        raise ValueError(f"Hit Dice looks like an unresolved range (got {hd!r})")
    return float(dice), parsed_pip


def _hd_band_index(dice: float, pip: int) -> int:
    """Return index into the 8 non-overlapping monster attack matrix bands."""
    if dice < 1.0 or (dice == 1.0 and pip <= 0):
        return 0  # Up to 1
    if dice == 1.0 and pip >= 1:
        return 1  # 1+1 (and higher 1-HD pips)
    if dice == 2.0 or (dice == 3.0 and pip <= 0):
        return 2  # 2 to 3
    if (dice == 3.0 and pip >= 1) or (dice == 4.0 and pip <= 0):
        return 3  # 3+1 to 4
    if (dice == 4.0 and pip >= 1) or dice == 5.0 or (dice == 6.0 and pip <= 0):
        return 4  # 4+1 to 6
    if (dice == 6.0 and pip >= 1) or dice in (7.0, 8.0):
        return 5  # 6+1 to 8
    if 9.0 <= dice <= 10.0:
        return 6  # 9 to 10
    return 7      # 11+


class Ruleset:
    """Loaded rules bundle with structural self-checks and pure lookup methods."""

    def __init__(
        self,
        root: Path,
        manifest: dict[str, Any],
        classes: dict[str, Any],
        combat: dict[str, Any],
        exploration: dict[str, Any],
        spells: dict[str, Any],
        monsters: dict[str, Any],
        dungeon_gen: dict[str, Any],
        oracles: dict[str, Any],
        content_hash: str,
    ) -> None:
        self.root = root
        self.manifest = manifest
        self.classes = classes
        self.combat = combat
        self.exploration = exploration
        self.spells = spells
        self.monsters = monsters
        self.dungeon_gen = dungeon_gen
        self.oracles = oracles
        self.content_hash = content_hash
        self.rule_ids = [r["id"] for r in manifest.get("rules", [])]

    @classmethod
    def load(cls, rules_dir: Path | str | None = None) -> "Ruleset":
        root = Path(rules_dir) if rules_dir is not None else _DEFAULT_RULES_DIR
        manifest_path = root / "ruleset.toml"
        manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))

        hasher = hashlib.sha256()
        hasher.update(manifest_path.read_bytes())

        loaded: dict[str, Any] = {}
        for rel in manifest["meta"]["data_files"]:
            path = root / rel
            raw = path.read_bytes()
            hasher.update(rel.encode("utf-8"))
            hasher.update(raw)
            loaded[rel] = json.loads(raw.decode("utf-8"))

        instance = cls(
            root=root,
            manifest=manifest,
            classes=loaded["classes.json"],
            combat=loaded["combat.json"],
            exploration=loaded["exploration.json"],
            spells=loaded["spells_l1_l3.json"],
            monsters=loaded["monsters_l1_l4.json"],
            dungeon_gen=loaded["dungeon_gen.json"],
            oracles=loaded["oracles.json"],
            content_hash=hasher.hexdigest(),
        )
        instance._verify_integrity()
        return instance

    def _verify_integrity(self) -> None:
        expected_ids = [f"R-{i:03d}" for i in range(1, 41)]
        if self.rule_ids != expected_ids:
            raise ValueError(f"Rule registry mismatch: expected R-001..R-040, got {len(self.rule_ids)} rules")

        cl7 = self.classes["classes"]["cleric"]["progression"][6]["spells"]
        if cl7[:2] != [2, 2]:
            raise ValueError(f"Cleric L7 progression fix violated: {cl7}")

        for tier, bounds in self.oracles["yes_no_d20"].items():
            covered = set()
            for bucket in ("no", "no_but", "yes_but", "yes"):
                lo, hi = bounds[bucket]
                for face in range(lo, hi + 1):
                    if face in covered:
                        raise ValueError(f"Oracle tier {tier} overlaps on d20={face}")
                    covered.add(face)
            if covered != set(range(1, 21)):
                raise ValueError(f"Oracle tier {tier} does not partition d20 (1..20)")

        for tier_str, ids in self.monsters["tier_tables"].items():
            for mid in ids:
                if mid not in self.monsters["monsters"]:
                    raise ValueError(f"Tier {tier_str} references unknown monster {mid!r}")

        for cls_name, levels in self.spells["spell_lists"].items():
            for lvl, sids in levels.items():
                for sid in sids:
                    if sid not in self.spells["spells"]:
                        raise ValueError(f"Spell list {cls_name} L{lvl} missing spell {sid!r}")

    def class_spec(self, char_class: str) -> dict[str, Any]:
        spec = self.classes["classes"].get(char_class)
        if spec is None:
            raise ValueError(f"Unknown character class: {char_class!r}")
        return spec

    def progression_row(self, char_class: str, level: int, elf_active_class: str | None = None) -> dict[str, Any]:
        spec = self.class_spec(char_class)
        if char_class == "elf":
            role = elf_active_class or "fighting_man"
            if role not in spec["dual_classes"]:
                raise ValueError(f"Invalid elf role {role!r}")
            capped = min(level, spec["level_caps"][role])
            base = self.class_spec(role)
            return base["progression"][capped - 1]
        if "base_class" in spec:
            capped = min(level, spec["level_cap"])
            base = self.class_spec(spec["base_class"])
            return base["progression"][capped - 1]
        rows = spec["progression"]
        return rows[min(level, len(rows)) - 1]

    def prime_req_xp_pct(self, score: int) -> int:
        for row in self.classes["ability_modifiers"]["prime_requisite_xp"]:
            if row["min"] <= score <= row["max"]:
                return int(row["pct"])
        return 0

    def con_hp_mod(self, con: int) -> int:
        for row in self.classes["ability_modifiers"]["constitution_hp_per_die"]:
            if row["min"] <= con <= row["max"]:
                return int(row["mod"])
        return 0

    def dex_missile_mod(self, dex: int) -> int:
        for row in self.classes["ability_modifiers"]["dexterity_missile"]:
            if row["min"] <= dex <= row["max"]:
                return int(row["mod"])
        return 0

    def charisma_stats(self, cha: int) -> tuple[int, int]:
        for row in self.classes["ability_modifiers"]["charisma_hirelings"]:
            if row["min"] <= cha <= row["max"]:
                return int(row["max_retainers"]), int(row["loyalty_mod"])
        return 4, 0

    def _lookup_attack_band(self, rows: list[dict[str, Any]], level: int, target_ac: int) -> int:
        clamped_ac = max(2, min(9, int(target_ac)))
        for row in rows:
            if row["min_level"] <= level <= row["max_level"]:
                return int(row["ac"][str(clamped_ac)])
        return int(rows[-1]["ac"][str(clamped_ac)])

    def char_attack(
        self,
        char_class: str,
        level: int,
        target_ac: int,
        elf_active_class: str | None = None,
    ) -> int:
        matrices = self.combat["attack_matrices"]
        if char_class == "elf":
            fm_lvl = min(level, 4)
            mu_lvl = min(level, 8)
            fm_tn = self._lookup_attack_band(matrices["fighting_man"], fm_lvl, target_ac)
            mu_tn = self._lookup_attack_band(matrices["magic_user"], mu_lvl, target_ac)
            return min(fm_tn, mu_tn)
        spec = self.class_spec(char_class)
        capped = min(level, spec.get("level_cap", level))
        table_name = spec["attack_table"]
        return self._lookup_attack_band(matrices[table_name], capped, target_ac)

    def monster_attack(self, hd: str | int | float, target_ac: int, pip: int = 0) -> int:
        dice, parsed_pip = parse_hd(hd, pip)
        idx = _hd_band_index(dice, parsed_pip)
        clamped_ac = max(2, min(9, int(target_ac)))
        return int(self.combat["attack_matrices"]["monster"][idx]["ac"][str(clamped_ac)])

    def _lookup_save_row(self, table_name: str, level: int) -> dict[str, int]:
        rows = self.classes["saving_throws"][table_name]
        for row in rows:
            if row["min_level"] <= level <= row["max_level"]:
                return {k: int(v) for k, v in row["targets"].items()}
        return {k: int(v) for k, v in rows[-1]["targets"].items()}

    def save_target(
        self,
        char_class: str,
        level: int,
        category: str,
        elf_active_class: str | None = None,
    ) -> int:
        if category not in self.classes["saving_throws"]["categories"]:
            raise ValueError(f"Unknown saving throw category: {category!r}")
        if char_class == "elf":
            fm = self._lookup_save_row("fighting_man", min(level, 4))[category]
            mu = self._lookup_save_row("magic_user", min(level, 8))[category]
            return min(fm, mu)
        spec = self.class_spec(char_class)
        table_name = spec["save_table"]
        capped = min(level, spec.get("level_cap", level))
        return self._lookup_save_row(table_name, capped)[category]

    def hazard_save(self, hazard_id: str) -> str:
        mapping = self.classes["hazard_save_map"]
        if hazard_id not in mapping:
            raise ValueError(f"Unknown hazard_id: {hazard_id!r}")
        return mapping[hazard_id]

    def turning_target(self, undead_type: str, cleric_level: int, alignment: str = "law") -> dict[str, Any]:
        if alignment.lower() != "law":
            return {"outcome": "no_effect", "min_2d6": None, "reason": "non_lawful_cleric"}
        key = undead_type.lower()
        table = self.combat["turning_undead"]
        if key not in table:
            raise ValueError(f"Unknown undead type for turning: {undead_type!r}")
        row = table[key]
        idx = max(0, min(len(row) - 1, cleric_level - 1))
        cell = row[idx]
        if cell == "N":
            return {"outcome": "no_effect", "min_2d6": None}
        if cell == "T":
            return {"outcome": "turn_auto", "min_2d6": None}
        if cell == "D":
            return {"outcome": "dispel_auto", "min_2d6": None}
        return {"outcome": "roll", "min_2d6": int(cell)}

    def weapon_vs_armor(
        self,
        weapon_id: str,
        armor_type: str,
        range_band: str | None = None,
        prone: bool = False,
    ) -> dict[str, Any]:
        if armor_type not in self.combat["armor_types"] and armor_type not in ("mount", "mount_barded"):
            raise ValueError(f"Unknown armor_type: {armor_type!r}")
        if range_band is not None:
            missile = self.combat["missile_weapons"].get(weapon_id)
            if missile is None:
                raise ValueError(f"Unknown missile weapon: {weapon_id!r}")
            band_idx = {"short": 0, "medium": 1, "long": 2}.get(range_band)
            if band_idx is None:
                raise ValueError(f"Invalid range_band: {range_band!r}")
            mod = missile["mods"][armor_type][band_idx]
            return {"modifier": mod, "blocked": mod is None, "weapon_class": None}
        melee = self.combat["melee_weapons"].get(weapon_id)
        if melee is None:
            raise ValueError(f"Unknown melee weapon: {weapon_id!r}")
        if prone and armor_type in melee.get("prone_zero_armors", []):
            mod = 0
        else:
            mod = int(melee["mods"][armor_type])
        return {"modifier": mod, "blocked": False, "weapon_class": int(melee["weapon_class"])}

    def encumbrance_band(self, coins: int) -> dict[str, Any]:
        bands = self.exploration["encumbrance_bands"]
        for band in bands:
            if coins <= band["max_cn"]:
                return {**band, "overloaded": False}
        return {**bands[-1], "overloaded": True}

    def monster(self, monster_id: str) -> dict[str, Any]:
        spec = self.monsters["monsters"].get(monster_id)
        if spec is None:
            raise ValueError(f"Unknown monster_id: {monster_id!r}")
        return spec

    def spell(self, spell_id: str) -> dict[str, Any]:
        spec = self.spells["spells"].get(spell_id)
        if spec is None:
            raise ValueError(f"Unknown spell_id: {spell_id!r}")
        return spec
