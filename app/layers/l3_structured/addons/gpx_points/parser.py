# app/layers/l3_structured/addons/gpx_points/parser.py
"""
GPXのトラックポイントをそのまま取り出す。

滞在のような解釈はここでは行わない。時刻と座標を持つ点を
時刻順に並べて返すだけにする。
"""

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

_GPX_NAMESPACES = {
    "http://www.topografix.com/GPX/1/0",
    "http://www.topografix.com/GPX/1/1",
}


@dataclass
class TrackPoint:
    latitude: float
    longitude: float
    time: datetime


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _namespace_of(tag: str) -> Optional[str]:
    if tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return None


def _parse_time(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def extract_track_points(file_bytes: bytes) -> list[TrackPoint]:
    """
    GPXバイト列から trkpt を取り出し、時刻順に並べて返す。
    座標または時刻のない点は、位置として使えないため除外する。
    GPXでない場合は ValueError。
    """
    try:
        root = ET.fromstring(file_bytes)
    except ET.ParseError as exc:
        raise ValueError("生バイナリからXMLへのパースに失敗しました。") from exc

    if _local_name(root.tag) != "gpx" or _namespace_of(root.tag) not in _GPX_NAMESPACES:
        raise ValueError(f"Not a GPX document: root={root.tag}")

    points: list[TrackPoint] = []
    for elem in root.iter():
        if _local_name(elem.tag) != "trkpt":
            continue
        try:
            lat = float(elem.get("lat"))
            lon = float(elem.get("lon"))
        except (TypeError, ValueError):
            continue
        point_time: Optional[datetime] = None
        for child in elem:
            if _local_name(child.tag) == "time":
                point_time = _parse_time(child.text)
                break
        if point_time is None:
            continue
        points.append(TrackPoint(latitude=lat, longitude=lon, time=point_time))

    points.sort(key=lambda p: p.time)
    return points
