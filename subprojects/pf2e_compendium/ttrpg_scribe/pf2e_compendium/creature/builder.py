from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Self, TypedDict, Unpack

from ttrpg_scribe.pf2e_compendium.actions import Action
from ttrpg_scribe.pf2e_compendium.actor import ActionsContainer
from ttrpg_scribe.pf2e_compendium.actor.builder import ActorBuilder, Statistic
from ttrpg_scribe.pf2e_compendium.actor.statistics import (MODERATE,
                                                           StatisticBracket)
from ttrpg_scribe.pf2e_compendium.creature import (IWR, Abilities, PF2Creature,
                                                   Saves, Sense, Skill,
                                                   Spellcasting, ValuedIWR)
from ttrpg_scribe.pf2e_compendium.creature.statistics import (
    ARMOUR_CLASS, ATTRIBUTE_MODIFIERS, HIT_POINTS, PERCEPTION, RESISTANCES,
    SAVING_THROWS, WEAKNESSES)


@dataclass(eq=False, match_args=False)
class CreatureBuilder(ActorBuilder):
    size: str
    rarity: str
    traits: list[str]
    perception: Statistic[int]
    initiative_source: str
    languages: list[str]
    senses: list[Sense]
    skills: dict[str, Skill]
    inventory: dict[str, int]
    abilities: Abilities[Statistic[int]]
    ac: Statistic[int]
    saves: Saves[Statistic[int]]
    max_hp: Statistic[int]
    immunities: list[str]
    resistances: dict[str, Statistic[int]]
    weaknesses: dict[str, Statistic[int]]
    speeds: dict[str, int]
    actions: ActionsContainer
    spellcasting: list[Spellcasting]

    type Template = Callable[[Self], Any]

    def __init__(self, name: str, level: int, init_template: Template):
        self.name = name
        self.level = level
        self.rarity = 'common'
        self.size = 'medium'
        self.traits = []
        self.perception = Statistic(PERCEPTION, level, MODERATE)
        self.initiative_source = 'perception'
        self.languages = []
        self.senses = []
        self.skills = {}
        self.inventory = {}
        self.abilities = {
            'str': Statistic(ATTRIBUTE_MODIFIERS, level, MODERATE),
            'dex': Statistic(ATTRIBUTE_MODIFIERS, level, MODERATE),
            'con': Statistic(ATTRIBUTE_MODIFIERS, level, MODERATE),
            'int': Statistic(ATTRIBUTE_MODIFIERS, level, MODERATE),
            'wis': Statistic(ATTRIBUTE_MODIFIERS, level, MODERATE),
            'cha': Statistic(ATTRIBUTE_MODIFIERS, level, MODERATE)
        }
        self.ac = Statistic(ARMOUR_CLASS, level, MODERATE)
        self.saves = {
            'fortitude': Statistic(SAVING_THROWS, level, MODERATE),
            'reflex': Statistic(SAVING_THROWS, level, MODERATE),
            'will': Statistic(SAVING_THROWS, level, MODERATE)
        }
        self.max_hp = Statistic(HIT_POINTS, level, MODERATE)
        self.immunities = []
        self.resistances = {}
        self.weaknesses = {}
        self.speeds = {'walk': 25}
        self.actions = ActionsContainer()
        self.spellcasting = []
        self.apply(init_template)

    def apply(self, *templates: Template):
        for template in templates:
            template(self)
        return self

    class _UpdateAppendArgs(TypedDict, total=False):
        traits: list[str]
        languages: list[str]
        senses: list[Sense]
        skills: list[Skill]
        inventory: dict[str, int]
        immunities: list[str]
        speeds: dict[str, int]
        actions: list[Action]
        spellcasting: list[Spellcasting]

    def update_append(self, **kwargs: Unpack['CreatureBuilder._UpdateAppendArgs']):
        for skill in kwargs.pop('skills', []):
            self.skills[skill.name] = skill
        for action in kwargs.pop('actions', []):
            self.actions.add(action)
        return self._update_append(kwargs)

    class _UpdateArgs(TypedDict, total=False):
        name: str
        level: int
        size: str
        rarity: str
        traits: list[str]
        perception: StatisticBracket | int
        initiative_source: str
        languages: list[str]
        senses: list[Sense]
        skills: list[Skill]
        inventory: dict[str, int]
        abilities: Abilities[StatisticBracket | int]
        ac: StatisticBracket | int
        saves: Saves[StatisticBracket | int]
        max_hp: StatisticBracket | int
        immunities: list[str]
        resistances: dict[str, StatisticBracket | int]
        weaknesses: dict[str, StatisticBracket | int]
        speeds: dict[str, int]
        actions: list[Action]
        spellcasting: list[Spellcasting]

    def update(self, **kwargs: Unpack['CreatureBuilder._UpdateArgs']):
        for skill in kwargs.pop('skills', []):
            self.skills[skill.name] = skill
        self._update_dict(self.abilities, kwargs.pop('abilities', {}))
        self._update_dict(self.saves, kwargs.pop('saves', {}))
        self._update_dict(self.resistances, kwargs.pop('resistances', {}), RESISTANCES)
        self._update_dict(self.weaknesses, kwargs.pop('weaknesses', {}), WEAKNESSES)
        if 'actions' in kwargs:
            self.actions = ActionsContainer(kwargs.pop('actions'))
        return self._update(kwargs)

    def build(self) -> PF2Creature:
        return PF2Creature(
            name=self.name,
            level=self.level,
            rarity=self.rarity,
            size=self.size,
            traits=self.traits,
            perception=self.perception.resolve(),
            initiative_source=self.initiative_source,
            languages=self.languages,
            senses=self.senses,
            skills=self.skills,
            inventory=self.inventory,
            abilities={k: v.resolve() for k, v in self.abilities.items()},
            ac=self.ac.resolve(),
            saves={k: v.resolve() for k, v in self.saves.items()},
            max_hp=self.max_hp.resolve(),
            immunities={type: IWR(type) for type in self.immunities},
            resistances={k: ValuedIWR(k, v.resolve()) for k, v in self.resistances.items()},
            weaknesses={k: ValuedIWR(k, v.resolve()) for k, v in self.weaknesses.items()},
            speeds=self.speeds,
            actions=self.actions,
            spellcasting=self.spellcasting
        )
