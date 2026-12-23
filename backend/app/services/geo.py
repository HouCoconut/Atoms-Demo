"""地理位置解析：经纬度反向地理编码（BigDataCloud，免费免 Key）+ IP 粗略定位（pconline → ipwho.is → ipinfo.io 兜底）。

均为公开 HTTP 服务、无需 API Key；结果在 Redis 缓存，正向流程里任何失败都只降级不抛错。
"""
from __future__ import annotations

import ipaddress
import json
import logging
from dataclasses import asdict, dataclass
from typing import Any

import httpx

from ..cache import client as redis_client
from ..config import get_settings

log = logging.getLogger("atoms.geo")

_REV_TTL = 24 * 3600
_IP_TTL = 12 * 3600
_TIMEOUT = httpx.Timeout(6.0, connect=3.0)
_UA = {"User-Agent": "Atoms-Demo/1.0 (geolocation)"}
_REV_URL = "https://api.bigdatacloud.net/data/reverse-geocode-client"


@dataclass(frozen=True)
class GeoInfo:
    lat: float | None = None
    lon: float | None = None
    country: str = ""
    province: str = ""
    city: str = ""
    district: str = ""
    label: str = ""
    source: str = ""  # gps | ip | coords

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------- 缓存 ----------------

def _key(kind: str, ident: str) -> str:
    return f"{get_settings().redis_prefix}geo:{kind}:{ident}"


async def _cache_get(key: str) -> dict | None:
    try:
        raw = await redis_client().get(key)
        return json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001 —— 缓存不可用不影响定位
        return None


async def _cache_set(key: str, value: dict, ttl: int) -> None:
    try:
        await redis_client().set(key, json.dumps(value, ensure_ascii=False), ex=ttl)
    except Exception:  # noqa: BLE001
        pass


# ---------------- 工具 ----------------

def valid_coords(lat: float, lon: float) -> bool:
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and not (lat == 0 and lon == 0)


def _norm_city(city: str) -> str:
    """ipwho.is 返回的「杭州」补全为「杭州市」；自治州（如「延边朝鲜族自治州」）与港澳台等保持不变。"""
    city = city.strip()
    if not city or city in ("香港", "澳门", "台湾"):
        return city
    if city.endswith(("市", "地区", "区", "县")):
        return city
    if city.endswith("州") and len(city) > 2:
        return city
    return city + "市"


def _compose_label(province: str, city: str) -> str:
    province, city = (province or "").strip(), (city or "").strip()
    if province and city:
        if city == province or city in province or province in city:
            return city if len(city) >= len(province) else province
        return f"{province}{city}"
    return city or province


def is_private_ip(ip: str | None) -> bool:
    if not ip:
        return True
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return True
    return bool(addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast)


# ---------------- 经纬度 → 城市 ----------------

async def reverse_geocode(lat: float, lon: float, source: str = "gps") -> GeoInfo:
    """经纬度反查城市；服务不可用时返回空 label 的降级结果（不抛错）。"""
    if not valid_coords(lat, lon):
        raise ValueError("经纬度超出范围")
    key = _key("rev", f"{lat:.3f}:{lon:.3f}")
    cached = await _cache_get(key)
    if cached:
        return GeoInfo(**{**cached, "lat": lat, "lon": lon, "source": source})

    info = GeoInfo(lat=lat, lon=lon, source="coords", label="")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True, headers=_UA) as client:
            resp = await client.get(
                _REV_URL,
                params={"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "localityLanguage": "zh"},
            )
            resp.raise_for_status()
            data = resp.json()
        province = str(data.get("principalSubdivision") or "").strip()
        city = str(data.get("city") or "").strip()
        district = str(data.get("locality") or "").strip()
        country = str(data.get("countryName") or "").strip()
        label = _compose_label(province, city) or district or country
        info = GeoInfo(
            lat=lat, lon=lon, country=country, province=province, city=city,
            district=district, label=label, source=source,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("reverse geocode failed (%s,%s): %s", lat, lon, exc)

    if info.label:
        stored = {k: v for k, v in info.to_dict().items() if k not in ("lat", "lon", "source")}
        await _cache_set(key, stored, _REV_TTL)
    return info


# ---------------- IP → 城市（浏览器定位不可用时的粗略兜底） ----------------

async def _pconline(ip: str) -> GeoInfo | None:
    """太平洋电脑网 IP 归属地（中文省市，GBK 编码；不返回经纬度）。"""
    params = {"json": "true"}
    if ip:
        params["ip"] = ip
    async with httpx.AsyncClient(timeout=_TIMEOUT, headers=_UA) as client:
        resp = await client.get("https://whois.pconline.com.cn/ipJson.jsp", params=params)
        resp.raise_for_status()
        data = json.loads(resp.content.decode("gbk", errors="replace"))
    if not isinstance(data, dict):
        return None
    province = str(data.get("pro") or "").strip()
    city = str(data.get("city") or "").strip()
    label = _compose_label(province, city)
    if not label:
        return None  # 海外 IP 常无省市（err=noprovince），交给后面的英文服务兜底
    return GeoInfo(province=province, city=city, country="中国" if province else "", label=label, source="ip")


async def _ipwho(ip: str) -> GeoInfo | None:
    url = f"https://ipwho.is/{ip}" if ip else "https://ipwho.is/"
    async with httpx.AsyncClient(timeout=_TIMEOUT, headers=_UA) as client:
        resp = await client.get(url, params={"lang": "zh-CN"})
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict) or not data.get("success"):
        return None
    province = str(data.get("region") or "").strip()
    city = _norm_city(str(data.get("city") or ""))
    label = _compose_label(province, city)
    if not label:
        return None
    return GeoInfo(
        lat=float(data["latitude"]) if data.get("latitude") is not None else None,
        lon=float(data["longitude"]) if data.get("longitude") is not None else None,
        country=str(data.get("country") or "").strip(),
        province=province,
        city=city,
        label=label,
        source="ip",
    )


async def _ipinfo(ip: str) -> GeoInfo | None:
    url = f"https://ipinfo.io/{ip}/json" if ip else "https://ipinfo.io/json"
    async with httpx.AsyncClient(timeout=_TIMEOUT, headers=_UA) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        return None
    city = str(data.get("city") or "").strip()
    region = str(data.get("region") or "").strip()
    country = str(data.get("country") or "").strip()
    label = ", ".join(x for x in (city, region, country) if x)
    if not label:
        return None
    lat = lon = None
    loc = str(data.get("loc") or "")
    if "," in loc:
        try:
            lat, lon = (float(x) for x in loc.split(",", 1))
        except ValueError:
            lat = lon = None
    return GeoInfo(lat=lat, lon=lon, country=country, province=region, city=city, label=label, source="ip")


async def locate_by_ip(ip: str | None = None) -> GeoInfo | None:
    """按 IP 估算城市；私有/本机 IP 时用服务端出口 IP。"""
    target = "" if is_private_ip(ip) else str(ip).strip()
    key = _key("ip", target or "self")
    cached = await _cache_get(key)
    if cached:
        return GeoInfo(**cached)
    info: GeoInfo | None = None
    for provider in (_pconline, _ipwho, _ipinfo):
        try:
            info = await provider(target)
        except Exception as exc:  # noqa: BLE001
            log.warning("ip locate via %s failed: %s", provider.__name__, exc)
            info = None
        if info is not None:
            await _cache_set(key, info.to_dict(), _IP_TTL)
            break
    return info
