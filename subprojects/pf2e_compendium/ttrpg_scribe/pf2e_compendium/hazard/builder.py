from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Self, TypedDict, Unpack

from ttrpg_scribe.pf2e_compendium.actions import Action
from ttrpg_scribe.pf2e_compendium.actor import (ActionsContainer,
                                                DetailedValue, Saves)
from ttrpg_scribe.pf2e_compendium.actor.builder import ActorBuilder, Statistic
from ttrpg_scribe.pf2e_compendium.actor.statistics import (MODERATE,
                                                           StatisticBracket)
from ttrpg_scribe.pf2e_compendium.hazard import PF2Hazard
from ttrpg_scribe.pf2e_compendium.hazard.statistics import (ARMOUR_CLASS,
                                                            HARDNESS,
                                                            HIT_POINTS,
                                                            SAVING_THROWS,
                                                            STEALTH_DC,
                                                            STEALTH_MODIFIER)


@dataclass(eq=False, match_args=False)
class HazardBuilder(ActorBuilder):
    rarity: str
    traits: list[str]
    is_complex: bool
    stealth: Statistic[int]
    disable: str
    saves: Saves[Statistic[int]]
    ac: Statistic[int]
    hardness: Statistic[int]
    max_hp: Statistic[int]
    routine: str
    actions: ActionsContainer
    reset: str
    description: str

    type Template = Callable[[Self], Any]

    @classmethod
    def complex(cls, name: str, level: int, init_template: Template):
        return cls(name, level, True, init_template)

    @classmethod
    def simple(cls, name: str, level: int, init_template: Template):
        return cls(name, level, False, init_template)

    def __init__(self, name: str, level: int, is_complex: bool, init_template: Template):
        self.name = name
        self.level = level
        self.rarity = 'common'
        self.traits = []
        self.is_complex = is_complex
        self.stealth = Statistic(STEALTH_MODIFIER if is_complex else STEALTH_DC, level, MODERATE)
        self.disable = ''
        self.saves = {
            'fortitude': Statistic(SAVING_THROWS, level, MODERATE),
            'reflex': Statistic(SAVING_THROWS, level, MODERATE),
            # No Will by default
        }
        self.ac = Statistic(ARMOUR_CLASS, level, MODERATE)
        self.hardness = Statistic(HARDNESS, level, MODERATE)
        self.max_hp = Statistic(HIT_POINTS, level, MODERATE)
        self.routine = ''
        self.actions = ActionsContainer()
        self.reset = ''
        self.description = ''
        self.apply(init_template)

    def apply(self, *templates: Template):
        for template in templates:
            template(self)
        return self

    class _UpdateAppendArgs(TypedDict, total=False):
        traits: list[str]
        actions: list[Action]

    def update_append(self, **kwargs: Unpack['HazardBuilder._UpdateAppendArgs']):
        for action in kwargs.pop('actions', []):
            self.actions.add(action)
        return self._update_append(kwargs)

    class _UpdateArgs(TypedDict, total=False):
        name: str
        level: int
        rarity: str
        traits: list[str]
        stealth: StatisticBracket | int
        disable: str
        saves: Saves[StatisticBracket | int]
        ac: StatisticBracket | int
        hardness: StatisticBracket | int 
        max_hp: StatisticBracket | int
        routine: str
        actions: list[Action]
        reset: str
        description: str

    def update(self, **kwargs: Unpack['HazardBuilder._UpdateArgs']):
        self._update_dict(self.saves, kwargs.pop('saves', {}), SAVING_THROWS)
        if 'actions' in kwargs:
            self.actions = ActionsContainer(kwargs.pop('actions'))
        return self._update(kwargs)

    def build(self) -> PF2Hazard:
        return PF2Hazard(
            name=self.name,
            level=self.level,
            rarity=self.rarity,
            traits=self.traits,
            complex=self.is_complex,
            stealth=DetailedValue(self.stealth.resolve(), ''),
            disable=self.disable,
            saves={k: v.resolve() for k, v in self.saves.items()},
            ac=self.ac.resolve(),
            hardness=self.hardness.resolve(),
            max_hp=self.max_hp.resolve(),
            routine=self.routine,
            actions=self.actions,
            reset=self.reset,
            description=self.description
        )
