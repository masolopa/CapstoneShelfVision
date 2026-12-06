"""Validación de las regiones dibujadas para un análisis."""

import math

from fastapi import HTTPException


def validate_polygons(opts):
    def polygon(points):
        if not isinstance(points, list) or not 3 <= len(points) <= 100:
            raise HTTPException(422, "Cada polígono necesita entre 3 y 100 vértices.")
        for p in points:
            if not isinstance(p, list) or len(p) != 2 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in p):
                raise HTTPException(422, "Las coordenadas deben estar entre 0 y 1.")
        if len({tuple(p) for p in points}) != len(points):
            raise HTTPException(422, "El polígono tiene vértices repetidos.")
        area = sum(points[i][0]*points[(i+1) % len(points)][1]-points[(i+1) % len(points)][0]*points[i][1] for i in range(len(points)))
        if abs(area) < 1e-8:
            raise HTTPException(422, "El polígono no tiene área evaluable.")
        def orient(a,b,c):
            return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
        def on_segment(a,b,c):
            return abs(orient(a,b,c)) < 1e-10 and min(a[0],b[0]) <= c[0] <= max(a[0],b[0]) and min(a[1],b[1]) <= c[1] <= max(a[1],b[1])
        def intersect(a,b,c,d):
            x,y,z,w=orient(a,b,c),orient(a,b,d),orient(c,d,a),orient(c,d,b)
            return x*y < 0 and z*w < 0 or on_segment(a,b,c) or on_segment(a,b,d) or on_segment(c,d,a) or on_segment(c,d,b)
        for i in range(len(points)):
            for j in range(i+1, len(points)):
                if j == i+1 or i == 0 and j == len(points)-1:
                    continue
                if intersect(points[i], points[(i+1) % len(points)], points[j], points[(j+1) % len(points)]):
                    raise HTTPException(422, "El polígono se cruza consigo mismo.")
    if opts.get("roi") is not None:
        polygon(opts["roi"])
    for key in ("exclusions", "structural"):
        values = opts.get(key) or []
        if not isinstance(values, list) or len(values) > 32:
            raise HTTPException(422, "Demasiadas zonas dibujadas.")
        for points in values:
            polygon(points)
