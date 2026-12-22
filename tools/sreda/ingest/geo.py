"""Places on the map of the sites: ETRS89-LAEA (EPSG:3035) from latitude and longitude, the frame of the outlines in
app/static (europe.json and bg-municipalities.json, built by tools/ikonomika from Eurostat GISCO), and the
municipality an epicentre falls in.

The projection is the Lambert azimuthal equal-area of the IOGP Guidance Note 7-2 on the GRS 80 ellipsoid. WGS 84
and ETRS89 differ by less than a metre here, far below what a seismic location is good for."""
import json
import math
import re
from functools import lru_cache
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / 'app' / 'static'

_A, _F = 6378137.0, 1 / 298.257222101
_E2 = _F * (2 - _F)
_E = math.sqrt(_E2)
_LAT0, _LON0, _FE, _FN = math.radians(52), math.radians(10), 4321000.0, 3210000.0


def _q(phi):
    s = math.sin(phi)
    return (1 - _E2) * (s / (1 - _E2 * s * s) - math.log((1 - _E * s) / (1 + _E * s)) / (2 * _E))


_QP = _q(math.pi / 2)
_RQ = _A * math.sqrt(_QP / 2)
_B0 = math.asin(_q(_LAT0) / _QP)
_D = _A * math.cos(_LAT0) / math.sqrt(1 - _E2 * math.sin(_LAT0) ** 2) / (_RQ * math.cos(_B0))


def project(lat, lon):
    """(X, Y) in metres of EPSG:3035."""
    beta = math.asin(_q(math.radians(lat)) / _QP)
    dl = math.radians(lon) - _LON0
    b = _RQ * math.sqrt(2 / (1 + math.sin(_B0) * math.sin(beta) + math.cos(_B0) * math.cos(beta) * math.cos(dl)))
    x = _FE + b * _D * math.cos(beta) * math.sin(dl)
    y = _FN + (b / _D) * (math.cos(_B0) * math.sin(beta) - math.sin(_B0) * math.cos(beta) * math.cos(dl))
    return x, y


@lru_cache(maxsize=None)
def outlines(name):
    return json.loads((STATIC / name).read_text(encoding='utf-8'))


def map_point(lat, lon):
    """(x, y) on the plane of the outlines, rounded to a hundredth of a unit (about 50 m)."""
    f = outlines('bg-municipalities.json')['frame']
    x, y = project(lat, lon)
    return round((x - f['x0']) * f['s'], 2), round((f['y1'] - y) * f['s'], 2)


def rings(path):
    """The rings of an SVG path of straight segments ("M x,y L x,y ... Z M ...")."""
    out = []
    for part in path.split('M'):
        n = [float(v) for v in re.findall(r'-?\d+(?:\.\d+)?', part)]
        if len(n) >= 6:
            out.append(list(zip(n[0::2], n[1::2])))
    return out


def inside(point, shape_rings):
    """Even-odd rule over all the rings of a shape, so a hole is outside."""
    x, y = point
    hit = False
    for ring in shape_rings:
        x0, y0 = ring[-1]
        for x1, y1 in ring:
            if (y1 > y) != (y0 > y) and x < (x0 - x1) * (y - y1) / (y0 - y1) + x1:
                hit = not hit
            x0, y0 = x1, y1
    return hit


@lru_cache(maxsize=None)
def _municipal_rings():
    return {eik: rings(s['d']) for eik, s in outlines('bg-municipalities.json')['shapes'].items()}


def municipality_of(lat, lon):
    """The ЕИК of the municipality the point falls in, or None outside Bulgaria. The outlines are simplified, so a
    point within about a kilometre of a border may go to the neighbour."""
    point = map_point(lat, lon)
    for eik, shape in _municipal_rings().items():
        if inside(point, shape):
            return eik
    return None
