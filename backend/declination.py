"""Magnetic declination: how far east of true north a compass needle points at a place and time, for turning a photo's
compass reading kept from magnetic north (EXIF GPSImgDirectionRef "M", as Pixels and other Android cameras write it)
into one from true north (heading.py). In California it's about 11° east, in New York 12° west, at Fontainebleau 2°
east.

From the World Magnetic Model (WMM2025, NOAA NCEI and the British Geological Survey; public domain): the main field as
spherical harmonics to degree 12, each coefficient with its change a year. The model is for 2025 to 2030, and is good
there to under a degree away from the magnetic poles; its yearly change is carried on in a straight line to YEARS
either side, which is how photos from before it are read (design.md, "Placing meshes together", says how far off that
was). A new model comes out every five years: COEFFICIENTS below is its WMM.COF, less its first and last lines, and
EPOCH its year.

    python3 declination.py LAT LNG [YEAR]
"""
from __future__ import annotations

import math
import time

EPOCH = 2025.0
YEARS = (2010.0, 2035.0)      # a time before or after these is read as the nearest of them
A, FLATTENING = 6378137.0, 1 / 298.257223563    # WGS 84
RADIUS = 6371200.0            # the sphere the coefficients are for, in metres
# n m g h and the yearly change of each, in nT
COEFFICIENTS = """
1 0 -29351.8 0.0 12.0 0.0
1 1 -1410.8 4545.4 9.7 -21.5
2 0 -2556.6 0.0 -11.6 0.0
2 1 2951.1 -3133.6 -5.2 -27.7
2 2 1649.3 -815.1 -8.0 -12.1
3 0 1361.0 0.0 -1.3 0.0
3 1 -2404.1 -56.6 -4.2 4.0
3 2 1243.8 237.5 0.4 -0.3
3 3 453.6 -549.5 -15.6 -4.1
4 0 895.0 0.0 -1.6 0.0
4 1 799.5 278.6 -2.4 -1.1
4 2 55.7 -133.9 -6.0 4.1
4 3 -281.1 212.0 5.6 1.6
4 4 12.1 -375.6 -7.0 -4.4
5 0 -233.2 0.0 0.6 0.0
5 1 368.9 45.4 1.4 -0.5
5 2 187.2 220.2 0.0 2.2
5 3 -138.7 -122.9 0.6 0.4
5 4 -142.0 43.0 2.2 1.7
5 5 20.9 106.1 0.9 1.9
6 0 64.4 0.0 -0.2 0.0
6 1 63.8 -18.4 -0.4 0.3
6 2 76.9 16.8 0.9 -1.6
6 3 -115.7 48.8 1.2 -0.4
6 4 -40.9 -59.8 -0.9 0.9
6 5 14.9 10.9 0.3 0.7
6 6 -60.7 72.7 0.9 0.9
7 0 79.5 0.0 -0.0 0.0
7 1 -77.0 -48.9 -0.1 0.6
7 2 -8.8 -14.4 -0.1 0.5
7 3 59.3 -1.0 0.5 -0.8
7 4 15.8 23.4 -0.1 0.0
7 5 2.5 -7.4 -0.8 -1.0
7 6 -11.1 -25.1 -0.8 0.6
7 7 14.2 -2.3 0.8 -0.2
8 0 23.2 0.0 -0.1 0.0
8 1 10.8 7.1 0.2 -0.2
8 2 -17.5 -12.6 0.0 0.5
8 3 2.0 11.4 0.5 -0.4
8 4 -21.7 -9.7 -0.1 0.4
8 5 16.9 12.7 0.3 -0.5
8 6 15.0 0.7 0.2 -0.6
8 7 -16.8 -5.2 -0.0 0.3
8 8 0.9 3.9 0.2 0.2
9 0 4.6 0.0 -0.0 0.0
9 1 7.8 -24.8 -0.1 -0.3
9 2 3.0 12.2 0.1 0.3
9 3 -0.2 8.3 0.3 -0.3
9 4 -2.5 -3.3 -0.3 0.3
9 5 -13.1 -5.2 0.0 0.2
9 6 2.4 7.2 0.3 -0.1
9 7 8.6 -0.6 -0.1 -0.2
9 8 -8.7 0.8 0.1 0.4
9 9 -12.9 10.0 -0.1 0.1
10 0 -1.3 0.0 0.1 0.0
10 1 -6.4 3.3 0.0 0.0
10 2 0.2 0.0 0.1 -0.0
10 3 2.0 2.4 0.1 -0.2
10 4 -1.0 5.3 -0.0 0.1
10 5 -0.6 -9.1 -0.3 -0.1
10 6 -0.9 0.4 0.0 0.1
10 7 1.5 -4.2 -0.1 0.0
10 8 0.9 -3.8 -0.1 -0.1
10 9 -2.7 0.9 -0.0 0.2
10 10 -3.9 -9.1 -0.0 -0.0
11 0 2.9 0.0 0.0 0.0
11 1 -1.5 0.0 -0.0 -0.0
11 2 -2.5 2.9 0.0 0.1
11 3 2.4 -0.6 0.0 -0.0
11 4 -0.6 0.2 0.0 0.1
11 5 -0.1 0.5 -0.1 -0.0
11 6 -0.6 -0.3 0.0 -0.0
11 7 -0.1 -1.2 -0.0 0.1
11 8 1.1 -1.7 -0.1 -0.0
11 9 -1.0 -2.9 -0.1 0.0
11 10 -0.2 -1.8 -0.1 0.0
11 11 2.6 -2.3 -0.1 0.0
12 0 -2.0 0.0 0.0 0.0
12 1 -0.2 -1.3 0.0 -0.0
12 2 0.3 0.7 -0.0 0.0
12 3 1.2 1.0 -0.0 -0.1
12 4 -1.3 -1.4 -0.0 0.1
12 5 0.6 -0.0 -0.0 -0.0
12 6 0.6 0.6 0.1 -0.0
12 7 0.5 -0.1 -0.0 -0.0
12 8 -0.1 0.8 0.0 0.0
12 9 -0.4 0.1 0.0 -0.0
12 10 -0.2 -1.0 -0.1 -0.0
12 11 -1.3 0.1 -0.0 0.0
12 12 -0.7 0.2 -0.1 -0.1
"""


def _coefficients() -> list[tuple[int, int, float, float, float, float]]:
    out = []
    for line in COEFFICIENTS.strip().splitlines():
        n, m, g, h, dg, dh = line.split()
        out.append((int(n), int(m), float(g), float(h), float(dg), float(dh)))
    return out


_TABLE = _coefficients()
DEGREE = max(row[0] for row in _TABLE)


def year_of(t: float | None = None) -> float:
    """A time (Unix seconds, now if None) as a year with its fraction, near enough for a field that changes slowly."""
    return 1970.0 + (time.time() if t is None else t) / (365.2425 * 86400)


def field(lat: float, lng: float, year: float | None = None, alt_m: float = 0.0) -> tuple[float, float, float]:
    """The magnetic field at a place and time.

    Args:
        lat, lng: where, in degrees (WGS 84).
        year: when, as a year with its fraction (year_of()); now if None.
        alt_m: metres above the ellipsoid.

    Returns:
        Its strength northward, eastward and downward, in nT.
    """
    dt = min(max(year_of() if year is None else year, YEARS[0]), YEARS[1]) - EPOCH
    phi, lam = math.radians(lat), math.radians(lng)
    # the place from the Earth's centre: the model is of a sphere, and latitude on a map is from the ellipsoid's surface
    e2 = FLATTENING * (2 - FLATTENING)
    rc = A / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    p, z = (rc + alt_m) * math.cos(phi), (rc * (1 - e2) + alt_m) * math.sin(phi)
    r = math.hypot(p, z)
    centric = math.asin(z / r)
    ct, st = math.sin(centric), max(math.cos(centric), 1e-12)    # of the angle from the north pole
    # Schmidt semi-normalised Legendre functions of it, and how each changes with that angle
    P = [[0.0] * (DEGREE + 2) for _ in range(DEGREE + 1)]
    dP = [[0.0] * (DEGREE + 2) for _ in range(DEGREE + 1)]
    P[0][0] = 1.0
    for n in range(1, DEGREE + 1):
        k = 1.0 if n == 1 else math.sqrt((2 * n - 1) / (2 * n))
        P[n][n] = k * st * P[n - 1][n - 1]
        dP[n][n] = k * (st * dP[n - 1][n - 1] + ct * P[n - 1][n - 1])
        for m in range(n):
            a = math.sqrt(n * n - m * m)
            b = math.sqrt((n - 1) ** 2 - m * m) if n > 1 and m < n - 1 else 0.0
            before, dbefore = (P[n - 2][m], dP[n - 2][m]) if n > 1 else (0.0, 0.0)
            P[n][m] = ((2 * n - 1) * ct * P[n - 1][m] - b * before) / a
            dP[n][m] = ((2 * n - 1) * (ct * dP[n - 1][m] - st * P[n - 1][m]) - b * dbefore) / a
    north = east = down = 0.0
    for n, m, g, h, dg, dh in _TABLE:
        g, h = g + dt * dg, h + dt * dh
        c, s = math.cos(m * lam), math.sin(m * lam)
        far = (RADIUS / r) ** (n + 2)
        north += far * (g * c + h * s) * dP[n][m]
        east += far * m * (g * s - h * c) * P[n][m] / st
        down -= far * (n + 1) * (g * c + h * s) * P[n][m]
    # back from the sphere's north and down to the ellipsoid's
    turn = centric - phi
    return north * math.cos(turn) - down * math.sin(turn), east, north * math.sin(turn) + down * math.cos(turn)


def declination(lat: float, lng: float, year: float | None = None, alt_m: float = 0.0) -> float:
    """How far east of true north magnetic north is there and then, in degrees (west is negative): what to add to a
    bearing from magnetic north for one from true north."""
    north, east, _ = field(lat, lng, year, alt_m)
    return math.degrees(math.atan2(east, north))


if __name__ == "__main__":
    import sys
    where = [float(v) for v in sys.argv[1:4]]
    print(f"{declination(*where):+.2f}° (east of true north)")
