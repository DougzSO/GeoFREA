"""Identity of the hydrological ensemble and the schema of the `hydrology_forcing` table."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "1.0"
PHASE = "hydrology_forcing"
TABLE_STEM = "hydrology_forcing"

# METHODOLOGY M-F4-03, L-270 (CWatM excluded), S-04 and S-05. These are the scientific constants of the phase, so they live in its code and
# an edit of them is an edit of the code fingerprint.
GHMS = ("h08", "miroc-integ-land", "watergap2-2e")
GCMS = ("gfdl-esm4", "ipsl-cm6a-lr", "mpi-esm1-2-hr", "mri-esm2-0", "ukesm1-0-ll")
SSPS = ("ssp126", "ssp370", "ssp585")
SOC = "2015soc"
VARIABLE = "dis"
HISTORICAL = "historical"
HIST_MANIFEST = "isimip3b_v2_2015soc_manifest.json"
FUT_MANIFEST = "isimip3b_v2_manifest.json"

# flag values of one cell of one member
FLAG_OK = "ok"
FLAG_NO_DATA = "no_data"  # every step of a window is missing (sea, no river water in the model)
FLAG_INCOMPLETE = (
    "incomplete"  # some, but not all, steps of a window are missing: no mean is formed
)
FLAG_REF_ZERO = "ref_zero"  # the reference mean is zero (or negative): the ratio is undefined
FLAGS = (FLAG_OK, FLAG_NO_DATA, FLAG_INCOMPLETE, FLAG_REF_ZERO)


@dataclass(frozen=True)
class Window:
    start: int
    end: int

    def __post_init__(self):
        if self.start > self.end:
            raise ValueError(f"window {self.start}-{self.end}: start after end")

    @property
    def n_years(self) -> int:
        return self.end - self.start + 1

    @property
    def n_months(self) -> int:
        return 12 * self.n_years


REFERENCE = Window(1995, 2014)
FUTURE = Window(2041, 2070)


class HydrologyForcingRow(BaseModel):
    """One cell of one member (GHM x GCM x SSP). `delta_dis` is dimensionless; the means are in m3 s-1."""

    model_config = ConfigDict(extra="forbid")

    country: str
    ghm: str
    gcm: str
    ssp: str
    lat: float
    lon: float
    dis_ref_m3s: float | None = None
    dis_fut_m3s: float | None = None
    delta_dis: float | None = None
    n_steps_ref: int
    n_steps_fut: int
    flag: str
    valid: bool
