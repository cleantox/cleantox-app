"""
Campanita 🔔: arma la lista de movimientos recientes a partir de las pestañas que la app ya llena
(no guarda nada nuevo, salvo hasta dónde vio cada usuario en "Novedades vistas").
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

HOJA_VISTAS = "Novedades vistas"
DIAS = 3


def _num(v) -> float:
    try:
        return float(str(v).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _p(x: float) -> str:
    return f"${x:,.0f}"


def _dt(v, tz) -> datetime | None:
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            d = datetime.strptime(s[:25] if "T" in s else s[:16], fmt)
            return d if d.tzinfo else d.replace(tzinfo=tz)
        except ValueError:
            continue
    try:
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=tz)
    except ValueError:
        return None


def _mov_dt(m: dict, tz) -> datetime | None:
    meses = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
             "sep": 9, "oct": 10, "nov": 11, "dic": 12}
    f = re.match(r"(\d{1,2})[-/ ]([a-z]{3})[a-z]*[-/ ](\d{4})", str(m.get("Fecha", "")).strip().lower())
    if not f or f.group(2) not in meses:
        return None
    h = re.match(r"(\d{1,2}):(\d{2})", str(m.get("Hora", "")))
    hh, mm = (int(h.group(1)), int(h.group(2))) if h else (12, 0)
    return datetime(int(f.group(3)), meses[f.group(2)], int(f.group(1)), hh, mm, tzinfo=tz)


def armar(tablas: dict, ahora: datetime, rol: str) -> list[dict]:
    """tablas: {'Pagos', 'Bitacora', 'Cierres', 'Extras servicio', 'Gastos', 'Movimientos'} -> filas.
    Devuelve [{cuando, icono, texto, event_id, importante}] del más nuevo al más viejo."""
    tz = ahora.tzinfo
    desde = ahora - timedelta(days=DIAS)
    out = []

    def add(cuando, icono, texto, event_id="", importante=False):
        if cuando and cuando >= desde:
            out.append({"cuando": cuando, "icono": icono, "texto": texto, "event_id": event_id,
                        "importante": importante})

    for p in tablas.get("Pagos", []):
        cuando = _dt(p.get("Registrado"), tz)
        quien = p.get("Registró", "")
        monto = _p(_num(p.get("Monto")))
        if quien == "BanBajío automático":
            add(cuando, "🏦", f"Depósito aplicado: {monto} de {p.get('Cliente', '')}", p.get("Event ID", ""))
        else:
            add(cuando, "💵", f"{quien} registró {monto} ({p.get('Método', '')}) de {p.get('Cliente', '')}",
                p.get("Event ID", ""), importante=p.get("Estado") != "Confirmado")
        conf = _dt(p.get("Fecha confirmación"), tz)
        if conf and p.get("Confirmó") == "BanBajío automático" and quien != "BanBajío automático":
            add(conf, "✅", f"El banco confirmó {monto} de {p.get('Cliente', '')}", p.get("Event ID", ""))

    for b in tablas.get("Bitacora", []):
        cuando = _dt(b.get("Hora"), tz) or _dt(b.get("Registrado"), tz)
        ev, cli, coord = b.get("Evento", ""), b.get("Cliente", ""), b.get("Coordinadora", "")
        if ev == "Llegada":
            add(cuando, "📍", f"{coord} llegó con {cli}", b.get("Event ID", ""))
        elif ev == "Salida":
            add(cuando, "🏁", f"{coord} terminó con {cli}", b.get("Event ID", ""))
        elif ev == "Salida sin pago":
            add(cuando, "🔒", f"{coord} terminó con {cli} SIN cobro: {b.get('Notas', '')}", b.get("Event ID", ""), True)
        elif ev == "Pago directo a oficina":
            add(cuando, "💬", f"{coord}: {cli} paga directo a la oficina", b.get("Event ID", ""), True)

    for c in tablas.get("Cierres", []):
        sat = str(c.get("Satisfacción", ""))
        baja = bool(re.match(r"^[1-3]\b", sat.strip()))
        add(_dt(c.get("Registrado"), tz), "✍️",
            f"Cierre firmado: {c.get('Cliente', '')} · satisfacción {sat or '—'}", c.get("Event ID", ""), baja)

    for e in tablas.get("Extras servicio", []):
        add(_dt(e.get("Registrado"), tz), "➕",
            f"{e.get('Registró', '')} agregó {e.get('Concepto', '')} en {e.get('Cliente', '')} ({e.get('Estado', '')})",
            e.get("Event ID", ""), e.get("Estado") == "Por aprobar")

    for g in tablas.get("Gastos", []):
        monto = _num(g.get("Monto"))
        add(_dt(g.get("Registrado"), tz), "🧾",
            f"{g.get('Registró', '')} registró gasto {_p(monto)} · {g.get('Concepto', '')} ({g.get('Estado', '')})",
            "", g.get("Estado") in ("Por aprobar", "Falta ticket") and rol == "dueña" and monto > 600)

    if rol in ("dueña", "administración"):
        for m in tablas.get("Movimientos", []):
            if m.get("Tipo") != "Abono":
                continue
            ligado = str(m.get("Servicio / cliente", "") or "").strip()
            add(_mov_dt(m, tz), "🏦",
                f"Depósito {_p(_num(m.get('Importe')))} de {m.get('Contraparte (quién paga / a quién se paga)', '')}"
                + (f" → {ligado.split(' · ')[0]}" if ligado else " · sin identificar"),
                "", not ligado)

    if rol in ("dueña", "administración"):
        fin = (ahora.date().replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        faltan = (fin - ahora.date()).days
        pend = [g for g in tablas.get("Gastos", []) if g.get("Factura") == "Por facturar"
                and g.get("Estado") != "Rechazado"]
        if pend and faltan <= 5:
            total = sum(_num(g.get("Monto")) for g in pend)
            add(ahora.replace(hour=8, minute=0, second=0, microsecond=0), "🧾",
                f"{len(pend)} tickets por facturar ({_p(total)}) · el mes cierra en {faltan} días", "", True)

    out.sort(key=lambda x: x["cuando"], reverse=True)
    return out[:150]


def visto_hasta(vistas: list[dict], usuario: str, tz) -> tuple[datetime | None, int | None]:
    for v in vistas:
        if v.get("Usuario") == usuario:
            return _dt(v.get("Visto hasta"), tz), v.get("_fila")
    return None, None
