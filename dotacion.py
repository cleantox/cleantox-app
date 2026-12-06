"""
Cuánta gente mandar a cada servicio, aprendiendo del historial de CleanTox.

Cada servicio que ya se hizo deja un registro con: tipo, metros, baños, cuántas personas fueron
(lo mayor entre lo que se asignó en el Plan de mañana y los "Operadores que fueron" del cierre)
y cuántas horas tardaron (llegada → salida de la Bitácora).

Para un servicio nuevo se buscan servicios PARECIDOS (mismo tipo, metros ±35 %, baños ±1) y se
recomienda la cantidad de personas que más se usó, mostrando en cuántos casos se basa y cuánto tardaron.
Con menos de 3 casos parecidos no se inventa: se dice que todavía no hay historial suficiente.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from statistics import median

MIN_CASOS = 3
TOLERANCIA_M2 = 0.35


def _f(v) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", str(v or ""))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", "."))
    except ValueError:
        return None


def tipo_base(t: str) -> str:
    return str(t or "").split(" · ")[0].strip()


def _nombres(txt: str) -> set[str]:
    return {x.strip() for x in str(txt or "").split(",") if x.strip()}


def _horas(bitacora: list[dict], event_id: str) -> float | None:
    lleg = sal = None
    for b in bitacora:
        if b.get("Event ID") != event_id:
            continue
        try:
            h = datetime.fromisoformat(str(b.get("Hora")))
        except ValueError:
            continue
        if b.get("Evento") == "Llegada" and lleg is None:
            lleg = h
        elif b.get("Evento") in ("Salida", "Salida sin pago") and sal is None:
            sal = h
    if lleg and sal and sal > lleg:
        horas = (sal - lleg).total_seconds() / 3600
        return round(horas, 1) if 0.3 <= horas <= 14 else None
    return None


def _tipo_de_etiqueta(etiqueta: str) -> str:
    """Planes guardados antes de dic-2026: el tipo sale de la etiqueta ('POST Regina 110m²')."""
    if not etiqueta:
        return ""
    from parser_servicios import parsear_evento
    s = parsear_evento({"summary": etiqueta, "description": "",
                        "start": {"dateTime": "2026-01-01T10:00:00-06:00"}})
    return s.tipo_servicio if s.codigos else ""


def _m2_de_etiqueta(etiqueta: str) -> float | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*m²", str(etiqueta or ""))
    return float(m.group(1).replace(",", ".")) if m else None


def historial(asignaciones: list[dict], cierres: list[dict], bitacora: list[dict]) -> list[dict]:
    """Un registro por servicio ya hecho (con cierre o con plan guardado y datos de metros/tipo)."""
    asig = {a.get("Event ID"): a for a in asignaciones if a.get("Event ID")}
    cie = {c.get("Event ID"): c for c in cierres if c.get("Event ID")}
    out = []
    for eid in set(asig) | set(cie):
        a, c = asig.get(eid, {}), cie.get(eid, {})
        n_plan, n_cierre = len(_nombres(a.get("Personal"))), len(_nombres(c.get("Operadores")))
        # Antes de dic-2026 el cierre solo traía a la coordinadora: un "1" del cierre sin plan no es confiable
        personas = max(n_plan, n_cierre) if (n_plan or n_cierre > 1) else 0
        tipo = tipo_base(c.get("Tipo de servicio") or a.get("Tipo") or _tipo_de_etiqueta(a.get("Servicio", "")))
        if not personas or not tipo:
            continue
        out.append({"event_id": eid, "fecha": c.get("Fecha servicio") or a.get("Fecha servicio", ""),
                    "cliente": c.get("Cliente") or a.get("Cliente", ""), "tipo": tipo,
                    "metros": _f(c.get("Metros")) or _f(a.get("Metros")) or _m2_de_etiqueta(a.get("Servicio", "")),
                    "banos": _f(c.get("Baños")) or _f(a.get("Baños")),
                    "personas": personas, "horas": _horas(bitacora, eid)})
    return out


def parecidos(hist: list[dict], tipo: str, metros, banos) -> list[dict]:
    tipo, m, b = tipo_base(tipo), _f(metros), _f(banos)
    out = []
    for h in hist:
        if h["tipo"] != tipo:
            continue
        if m and h["metros"] and abs(h["metros"] - m) > max(m * TOLERANCIA_M2, 25):
            continue
        if m and not h["metros"]:
            continue
        if b is not None and h["banos"] is not None and abs(h["banos"] - b) > 1:
            continue
        out.append(h)
    return out


def recomendar(hist: list[dict], tipo: str, metros, banos) -> dict | None:
    """{'personas', 'casos', 'horas', 'rango_m2'} o None si no hay suficientes casos parecidos."""
    ps = parecidos(hist, tipo, metros, banos)
    if len(ps) < MIN_CASOS:
        return None
    conteo = Counter(h["personas"] for h in ps)
    personas = sorted(conteo.items(), key=lambda t: (-t[1], -t[0]))[0][0]   # la más usada (empate: la mayor)
    horas = [h["horas"] for h in ps if h["horas"] and h["personas"] == personas]
    ms = [h["metros"] for h in ps if h["metros"]]
    return {"personas": personas, "casos": len(ps),
            "horas": round(median(horas), 1) if horas else None,
            "rango_m2": (int(min(ms)), int(max(ms))) if ms else None,
            "distribucion": dict(sorted(conteo.items()))}


def texto(rec: dict | None, tipo: str, metros, banos) -> str:
    if rec is None:
        extra = " (pon metros y baños en el calendario para que aprenda mejor)" if not _f(metros) else ""
        return f"👥 Aún no hay {MIN_CASOS} servicios parecidos para recomendar{extra}."
    rango = f" de {rec['rango_m2'][0]}–{rec['rango_m2'][1]} m²" if rec["rango_m2"] else ""
    horas = f", tardaron ~{rec['horas']:g} h" if rec["horas"] else ""
    otras = ", ".join(f"{k} pers. ×{v}" for k, v in rec["distribucion"].items())
    return (f"👥 Sugerido: **{rec['personas']} personas** · según {rec['casos']} {tipo_base(tipo).lower()}"
            f"{rango}{horas} ({otras})")
