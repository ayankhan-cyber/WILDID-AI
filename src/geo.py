import math

import config


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


def alert_level(distance_km, red=None, yellow=None):
    red = config.RED_ALERT_DISTANCE_KM if red is None else red
    yellow = config.YELLOW_ALERT_DISTANCE_KM if yellow is None else yellow
    if distance_km is None:
        return "UNKNOWN"
    return "RED" if distance_km <= red else "YELLOW" if distance_km <= yellow else "GREEN"


def villages_in_range(camera, villages, max_km=None):
    max_km = config.YELLOW_ALERT_DISTANCE_KM if max_km is None else max_km
    """Villages within max_km of the camera, nearest first: [(village, distance_km, level)]."""
    if camera.get("latitude") is None or camera.get("longitude") is None:
        return []
    out = []
    for v in villages:
        if v.get("latitude") is None or v.get("longitude") is None:
            continue
        d = haversine_km(camera["latitude"], camera["longitude"], v["latitude"], v["longitude"])
        if d <= max_km:
            out.append((v, d, alert_level(d)))
    return sorted(out, key=lambda t: t[1])
