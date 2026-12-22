"""Read the GPS location and capture time that phones / GPS cameras store inside a photo (EXIF)."""
import io
from datetime import datetime

from PIL import Image

GPS_IFD, EXIF_IFD = 0x8825, 0x8769


def _deg(dms, ref):
    d, m, s = (float(x) for x in dms)
    value = d + m / 60.0 + s / 3600.0
    return -value if str(ref).upper() in ("S", "W") else value


def read_photo_meta(data: bytes) -> dict:
    """{'latitude', 'longitude', 'taken_at'}; each is None when the photo does not carry it."""
    out = {"latitude": None, "longitude": None, "taken_at": None}
    try:
        exif = Image.open(io.BytesIO(data)).getexif()
        gps = exif.get_ifd(GPS_IFD)
        if gps and 2 in gps and 4 in gps:
            lat, lon = _deg(gps[2], gps.get(1, "N")), _deg(gps[4], gps.get(3, "E"))
            if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
                out["latitude"], out["longitude"] = lat, lon
        sub = exif.get_ifd(EXIF_IFD)
        raw = sub.get(36867) or sub.get(36868) or exif.get(306)          # DateTimeOriginal / Digitized / DateTime
        if raw:
            when = datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S")
            tz = sub.get(36880)                                           # OffsetTimeOriginal, e.g. +05:30
            out["taken_at"] = (when.isoformat() + str(tz)) if tz else when.astimezone().isoformat()
    except Exception:
        pass                                                              # no / damaged EXIF: caller falls back to manual input
    return out
