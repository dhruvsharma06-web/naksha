"""Rent and resale estimates with a range, from comparable listings (PRD F8.1).

Two methods, chosen by how many comparable listings there are:

- ``regression`` (at least ``MIN_REGRESSION`` listings): least squares on the log of the price,
  ln(price) = b0 + b1 ln(carpet area) + b2 bedrooms + b3 bathrooms. A feature that does not vary
  across the listings is left out, and the result says so. The range is an 80% prediction
  interval: middle x exp(+/- t x se), with se = s sqrt(1 + x'(X'X)^-1 x) and t from Student's t
  for the residual degrees of freedom.
- ``price_per_m2`` (``MIN_COMPARABLES`` to ``MIN_REGRESSION - 1`` listings): the median price per
  square metre times the design's carpet area; the range runs from the lowest to the highest
  price per square metre among the listings. Bedrooms and bathrooms are not used.

Fewer than ``MIN_COMPARABLES`` listings gives no estimate, with the reason. Pure Python: no
numpy, the matrices are at most 4 x 4.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any

from agents.valuation.features import DesignFeatures
from agents.valuation.listings import Listing, same_locality

MIN_COMPARABLES = 3
MIN_REGRESSION = 8
INTERVAL = 0.80
# Student's t, 0.90 quantile (two-sided 80%), by degrees of freedom. Between rows the smaller df
# is used, which gives the wider (safer) range.
T_90 = (
    (1, 3.078),
    (2, 1.886),
    (3, 1.638),
    (4, 1.533),
    (5, 1.476),
    (6, 1.440),
    (7, 1.415),
    (8, 1.397),
    (9, 1.383),
    (10, 1.372),
    (12, 1.356),
    (15, 1.341),
    (20, 1.325),
    (30, 1.310),
    (60, 1.296),
    (120, 1.289),
)
FEATURES = ("log_area", "bedrooms", "bathrooms")
FEATURE_NAMES = {"log_area": "carpet area", "bedrooms": "bedrooms", "bathrooms": "bathrooms"}


class NoEstimate(ValueError):
    """Too few comparable listings for an estimate."""


def t_quantile(df: int) -> float:
    value = T_90[0][1]
    for d, t in T_90:
        if df >= d:
            value = t
    return value


def _row(f: DesignFeatures | Listing, names: tuple[str, ...]) -> list[float]:
    values = {
        "log_area": math.log(f.carpet_area_m2),
        "bedrooms": float(f.bedrooms),
        "bathrooms": float(f.bathrooms),
    }
    return [1.0, *(values[n] for n in names)]


def _inverse(m: list[list[float]]) -> list[list[float]]:
    """Gauss-Jordan inverse with partial pivoting. Raises ZeroDivisionError when singular."""
    n = len(m)
    a = [[*row, *(1.0 if i == j else 0.0 for j in range(n))] for i, row in enumerate(m)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            raise ZeroDivisionError("singular matrix")
        a[col], a[pivot] = a[pivot], a[col]
        p = a[col][col]
        a[col] = [v / p for v in a[col]]
        for r in range(n):
            if r != col and a[r][col] != 0.0:
                factor = a[r][col]
                a[r] = [v - factor * w for v, w in zip(a[r], a[col], strict=True)]
    return [row[n:] for row in a]


def _quad(x: list[float], m: list[list[float]]) -> float:
    return sum(x[i] * m[i][j] * x[j] for i in range(len(x)) for j in range(len(x)))


@dataclass
class Fit:
    kind: str
    method: str
    listings: list[Listing]
    names: tuple[str, ...] = ()
    coef: list[float] = field(default_factory=list)
    xtx_inv: list[list[float]] = field(default_factory=list)
    s: float = 0.0
    df: int = 0
    r2: float | None = None
    left_out: list[str] = field(default_factory=list)
    ppm2: list[float] = field(default_factory=list)

    def predict(self, f: DesignFeatures) -> dict[str, float]:
        """``{middle_inr, low_inr, high_inr}`` for one design."""
        if self.method == "regression":
            x = _row(f, self.names)
            mean = sum(b * v for b, v in zip(self.coef, x, strict=True))
            half = t_quantile(self.df) * self.s * math.sqrt(1 + _quad(x, self.xtx_inv))
            return _range(math.exp(mean), math.exp(mean - half), math.exp(mean + half))
        area = f.carpet_area_m2
        return _range(
            statistics.median(self.ppm2) * area, min(self.ppm2) * area, max(self.ppm2) * area
        )

    def change(self, base: DesignFeatures, new: DesignFeatures) -> dict[str, float]:
        """Change in value from ``base`` to ``new`` with its 80% range."""
        if self.method == "regression":
            x0, x1 = _row(base, self.names), _row(new, self.names)
            mid0 = math.exp(sum(b * v for b, v in zip(self.coef, x0, strict=True)))
            d = [b - a for a, b in zip(x0, x1, strict=True)]
            delta = sum(b * v for b, v in zip(self.coef, d, strict=True))
            half = t_quantile(self.df) * self.s * math.sqrt(_quad(d, self.xtx_inv))
            return _range(
                mid0 * (math.exp(delta) - 1),
                mid0 * (math.exp(delta - half) - 1),
                mid0 * (math.exp(delta + half) - 1),
            )
        extra = new.carpet_area_m2 - base.carpet_area_m2
        ends = sorted((min(self.ppm2) * extra, max(self.ppm2) * extra))
        return _range(statistics.median(self.ppm2) * extra, ends[0], ends[1])


def _range(middle: float, low: float, high: float) -> dict[str, float]:
    return {"middle_inr": round(middle), "low_inr": round(low), "high_inr": round(high)}


def comparables(listings: list[Listing], kind: str, locality: str | None) -> list[Listing]:
    return [
        x
        for x in listings
        if x.kind == kind and (locality is None or same_locality(x.locality, locality))
    ]


def fit(listings: list[Listing], kind: str, locality: str | None) -> Fit:
    """Fit the method that the number of comparable listings allows. Raises NoEstimate."""
    comps = comparables(listings, kind, locality)
    where = f" in {locality}" if locality else ""
    if len(comps) < MIN_COMPARABLES:
        raise NoEstimate(
            f"{len(comps)} {kind} listing(s){where}; at least {MIN_COMPARABLES} are needed"
        )
    ppm2 = [x.price_inr / x.carpet_area_m2 for x in comps]
    if len(comps) < MIN_REGRESSION:
        return Fit(kind=kind, method="price_per_m2", listings=comps, ppm2=ppm2)

    rows = {n: [_row(x, (n,))[1] for x in comps] for n in FEATURES}
    names = tuple(n for n in FEATURES if max(rows[n]) - min(rows[n]) > 1e-9)
    left_out = [FEATURE_NAMES[n] for n in FEATURES if n not in names]
    x = [_row(c, names) for c in comps]
    y = [math.log(c.price_inr) for c in comps]
    p = len(names) + 1
    try:
        xtx_inv = _inverse([[sum(r[i] * r[j] for r in x) for j in range(p)] for i in range(p)])
    except ZeroDivisionError:
        return Fit(kind=kind, method="price_per_m2", listings=comps, ppm2=ppm2)
    xty = [sum(r[i] * v for r, v in zip(x, y, strict=True)) for i in range(p)]
    coef = [sum(xtx_inv[i][j] * xty[j] for j in range(p)) for i in range(p)]
    fitted = [sum(b * v for b, v in zip(coef, r, strict=True)) for r in x]
    sse = sum((a - b) ** 2 for a, b in zip(y, fitted, strict=True))
    mean_y = sum(y) / len(y)
    sst = sum((v - mean_y) ** 2 for v in y)
    df = len(comps) - p
    return Fit(
        kind=kind,
        method="regression",
        listings=comps,
        names=names,
        coef=coef,
        xtx_inv=xtx_inv,
        s=math.sqrt(sse / df),
        df=df,
        r2=round(1 - sse / sst, 3) if sst > 0 else None,
        left_out=left_out,
        ppm2=ppm2,
    )


def basis(f: Fit) -> dict[str, Any]:
    """The data an estimate rests on, for the response (PRD: "with its data source")."""
    areas = [x.carpet_area_m2 for x in f.listings]
    return {
        "listings": len(f.listings),
        "listing_ids": [x.id for x in f.listings],
        "sources": sorted({x.source for x in f.listings}),
        "localities": sorted({x.locality for x in f.listings}),
        "area_range_m2": [min(areas), max(areas)],
    }


def estimate(
    listings: list[Listing], kind: str, locality: str | None, design: DesignFeatures
) -> dict[str, Any]:
    """One estimate (rent per month or sale price) with its range, method and data, or why not."""
    try:
        f = fit(listings, kind, locality)
    except NoEstimate as exc:
        return {"kind": kind, "available": False, "reason": str(exc)}
    notes = []
    lo, hi = min(x.carpet_area_m2 for x in f.listings), max(x.carpet_area_m2 for x in f.listings)
    if not lo <= design.carpet_area_m2 <= hi:
        notes.append(
            f"The design's carpet area ({design.carpet_area_m2:g} m2) is outside the listed areas "
            f"({lo:g} to {hi:g} m2), so the range is less reliable."
        )
    if f.left_out:
        notes.append(
            "Not estimated because it does not vary across the listings: "
            + ", ".join(f.left_out)
            + "."
        )
    if f.method == "price_per_m2":
        notes.append(
            f"Fewer than {MIN_REGRESSION} listings: price per m2 only; bedrooms and bathrooms "
            "are not used."
        )
    return {
        "kind": kind,
        "available": True,
        "method": f.method,
        "interval": INTERVAL if f.method == "regression" else None,
        **f.predict(design),
        "r2": f.r2,
        "basis": basis(f),
        "notes": notes,
    }
