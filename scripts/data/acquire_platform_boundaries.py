"""Download the Natural Earth 50 m first-level boundaries (states and provinces) for the platform region outlines (V3-04, OQ-146, D5).

Public domain (naturalearthdata.com). The files go to `GEOFREA_DATA_DIR/raw/natural_earth/_global/` next to the country file, with the
URL, the access date and the sha256 of the zip in `manifest_admin1_<resolution>.json`. The platform uses them only to draw region outlines; no
result reads them. The resolutions are in `RESOLUTIONS`. Run: `python scripts/data/acquire_platform_boundaries.py`. Resumable: a file already there is kept.
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from datetime import UTC, datetime

import requests

from geofrea.core import paths

RESOLUTIONS = (
    "50m",
    "10m",
)  # the 50 m file has no first-level units for Portugal, so the 10 m file is read too


def fetch(resolution: str) -> int:
    url = f"https://naciscdn.org/naturalearth/{resolution}/cultural/ne_{resolution}_admin_1_states_provinces.zip"
    stem = f"ne_{resolution}_admin_1_states_provinces"
    dest = paths.fetched_raw("natural_earth", "_global")
    dest.mkdir(parents=True, exist_ok=True)
    shp = dest / f"{stem}.shp"
    if shp.is_file():
        print(f"{shp} already there")
        return 0
    archive = dest / f"{stem}.zip"
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    archive.write_bytes(response.content)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(dest)
    manifest = {
        "source": f"Natural Earth 1:{resolution} Admin 1 - States, Provinces (public domain)",
        "url": url,
        "downloaded_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "zip_sha256": hashlib.sha256(response.content).hexdigest(),
        "use": "region outlines of the public platform (V3-04); no result reads it",
    }
    (dest / f"manifest_admin1_{resolution}.json").write_text(
        json.dumps(manifest, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{len(response.content)} bytes -> {dest}")
    return 0


def main() -> int:
    return max(fetch(r) for r in RESOLUTIONS)


if __name__ == "__main__":
    sys.exit(main())
