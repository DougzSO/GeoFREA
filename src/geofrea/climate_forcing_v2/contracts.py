"""Identity of a v2 climate member and the schema of the factor table."""

from __future__ import annotations

import re
from dataclasses import dataclass

from geofrea.climate_acquisition.catalogue import DEFAULT_VARIANT_LABEL, VARIANT_LABEL

SCHEMA_VERSION = 1
FACTOR_COLUMNS = ("member", "model", "ensemble", "ssp", "window", "lat", "lon", "delta_rsds", "delta_wind", "dT")
_ID = re.compile(r"^v2_(?P<model>[a-z0-9-]+)_(?P<ens>r\d+i\d+p\d+f\d+)_(?P<ssp>ssp\d{3})_(?P<a>\d{4})_(?P<b>\d{4})$")


@dataclass(frozen=True)
class Window:
    start: int
    end: int

    def __post_init__(self):
        if self.start > self.end:
            raise ValueError(f"window {self.start}-{self.end}: start after end")

    @property
    def years(self) -> range:
        return range(self.start, self.end + 1)

    def overlaps(self, other: Window) -> bool:
        return self.start <= other.end and other.start <= self.end


@dataclass(frozen=True)
class MemberKey:
    """(model, ensemble member, scenario, window). The ensemble label is part of the identity: two members of one model never collide."""

    model: str
    ssp: str
    window: Window
    ensemble: str = ""

    def __post_init__(self):
        if not self.ensemble:
            object.__setattr__(self, "ensemble", VARIANT_LABEL.get(self.model, DEFAULT_VARIANT_LABEL))

    @property
    def id(self) -> str:
        return f"v2_{self.model}_{self.ensemble}_{self.ssp}_{self.window.start}_{self.window.end}"

    @classmethod
    def parse(cls, text: str) -> MemberKey:
        m = _ID.match(text)
        if not m:
            raise ValueError(f"not a v2 member id: {text!r}")
        return cls(m["model"], m["ssp"], Window(int(m["a"]), int(m["b"])), m["ens"])