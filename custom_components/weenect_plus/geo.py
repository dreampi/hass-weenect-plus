"""Weenect geofence helpers: shape conversion, point-in-geofence and which geofence a collar is in."""

from __future__ import annotations

import math
from typing import Any

OUTSIDE = "outside"
NONE_SET = "none set"


def geofence(g: dict) -> dict:
    """A Weenect geofence as plain attributes: circle (centre + radius) or polygon (vertices)."""
    shape = g.get("shape") or {}
    out = {
        "id": g.get("id"),
        "name": g.get("name"),
        "type": g.get("zone_type"),
        "notifications": g.get("notifications", g.get("active")),
        "shape": shape.get("type") or "circle",
    }
    if shape.get("type") == "polygon":
        out["vertices"] = [[v.get("latitude"), v.get("longitude")] for v in shape.get("vertices") or []]
    else:
        centre = shape.get("center") or shape.get("centre") or g
        out["latitude"] = centre.get("latitude")
        out["longitude"] = centre.get("longitude")
        out["radius"] = shape.get("radius", g.get("distance", g.get("radius")))
    return out


def inside(fence: dict, lat: float, lon: float) -> bool:
    """Point-in-geofence: ray casting for polygons, distance for circles."""
    verts = fence.get("vertices")
    if verts and len(verts) >= 3:
        inside = False
        for i, (y1, x1) in enumerate(verts):
            y2, x2 = verts[i - 1]
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                inside = not inside
        return inside
    if fence.get("latitude") is None or not fence.get("radius"):
        return False
    dy = math.radians(lat - fence["latitude"]) * 6371000
    dx = math.radians(lon - fence["longitude"]) * 6371000 * math.cos(math.radians(lat))
    return math.hypot(dx, dy) <= fence["radius"]



def zone_of(tracker: dict[str, Any]) -> str | None:
    """The Weenect geofence name the collar is in, OUTSIDE, NONE_SET, or None when its position is unknown."""
    pos = (tracker.get("position") or [{}])[0]
    if name := pos.get("geofence_name"):
        return name
    fences = tracker.get("geofences") or []
    if not fences:
        return NONE_SET
    lat, lon = pos.get("latitude"), pos.get("longitude")
    if lat is None or lon is None:
        return None
    for g in fences:
        if inside(geofence(g), lat, lon):
            return g.get("name")
    return OUTSIDE
