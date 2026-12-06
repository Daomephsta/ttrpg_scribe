from dataclasses import dataclass
from typing import Any, Mapping, override

from ttrpg_scribe.pf2e_compendium.actor import statistics
from ttrpg_scribe.pf2e_compendium.actor.statistics import (StatisticBracket,
                                                           Table)


@dataclass
class Statistic[E]:
    table: Table[E]
    level: int
    bracket: StatisticBracket | None = None
    value_override: E | None = None

    def __init__(self, table: Table[E], level: int, value: StatisticBracket | E):
        self.table = table
        self.level = level
        match value:
            case StatisticBracket():
                self.bracket = value
                self.value_override = None
            case _:
                self.bracket = None
                self.value_override = value

    def resolve(self) -> E:
        if self.value_override is not None:
            return self.value_override
        if self.bracket is not None:
            return self.table[self.level, self.bracket]
        raise RuntimeError('Illegal state: bracket and override are both None')

    def update(self, value: StatisticBracket | E):
        match value:
            case StatisticBracket():
                self.bracket = value
            case int():
                self.value_override = value

    @override
    def __repr__(self) -> str:
        return f'Statistic(table=<Table {self.table.name}>, level={self.level}' +\
               f', value={self.bracket or self.value_override!r})'

class ActorBuilder:
    name: str
    level: int

    def terrible[E](self, table: Table[E]) -> E:
        return table[self.level, statistics.TERRIBLE]

    def low[E](self, table: Table[E]) -> E:
        return table[self.level, statistics.LOW]

    def moderate[E](self, table: Table[E]) -> E:
        return table[self.level, statistics.MODERATE]

    def high[E](self, table: Table[E]) -> E:
        return table[self.level, statistics.HIGH]

    def extreme[E](self, table: Table[E]) -> E:
        return table[self.level, statistics.EXTREME]

    def _update_append(self, kwargs: Mapping[str, Any]):
        for field, value in kwargs.items():
            current = getattr(self, field)
            match current, value:
                case list(), list():
                    current.extend(value)
                case dict(), dict():
                    current.update(value)
                case _:
                    raise TypeError(f"Can't update {field} by appending {type(value).__name__} to "
                                    f"{type(current).__name__}")
        return self

    def _update(self, updates: Mapping[str, Any]):
        for field, value in updates.items():
            current = getattr(self, field)
            if isinstance(current, Statistic):
                current.update(value)
            else:
                setattr(self, field, value)
        return self

    def _update_dict[K, V](self, statistics: dict[K, 'Statistic[V]'], values: dict[K, StatisticBracket | V], table=None):
            for key, value in values.items():
                if key in statistics:
                    statistics[key].update(value)
                elif table is not None:
                    statistics[key] = Statistic(table, self.level, value)
