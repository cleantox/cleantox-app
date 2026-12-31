"""
Cuentas por cobrar de CleanTox Central (sin pantalla: la usa la app y se puede probar sola).

Para cada cliente del mes:
  Venta   = precio SIN IVA de sus servicios en el calendario + extras aprobados
  Cobrado = lo que ya abonó (sin IVA): anticipo del calendario + pagos de la app + cobros externos
  Saldo   = Venta − Cobrado

- Las recolecciones de tapete no se cobran ese día (la venta va en la entrega).
- Los eventos de "cobro pendiente" / "PAG" son visitas para cobrar algo anterior: no son venta nueva.
- Sábado NO se trabaja: un servicio en sábado es uno reagendado sin fecha. No cuenta como venta ni se
  cobra. Si el cliente ya pagó algo de ese servicio, sale aparte en por_reagendar() como dinero
  recibido por adelantado (no como "pagó de más"). Al darle fecha nueva, el anticipo se anota en el
  evento nuevo como siempre y el evento del sábado se borra.
- Excepción: un sábado CON anticipo en el calendario es penalización: el anticipo es ingreso (venta = anticipo)
  y no se cobra nada más. Sin anticipo, el sábado no cuenta. Pagos de la app ligados a un sábado (cliente que
  pagó por adelantado un servicio sin fecha) salen en por_reagendar().
- "Cobros externos" = dinero que entró fuera de la app (transferencia que llegó directo,
  pagos cargados del FIN2026 de meses anteriores, correcciones de la oficina).
"""

from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict
from types import SimpleNamespace

from zoneinfo import ZoneInfo

import calculos

TZ = ZoneInfo("America/Mexico_City")

TOLERANCIA = 50.0          # diferencias menores a $50 se consideran al corriente


def _sin_acentos(t: str) -> str:
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode()


def clave_cliente(nombre: str) -> str:
    """Agrupa al mismo cliente aunque el título cambie ('POSTyENT Marisna mendoza' = 'Marisna mendoza')."""
    t = _sin_acentos(nombre)
    t = re.sub(r"^\s*[A-Z]{2,}(?:y[A-Z]{2,})+\s+", "", t)          # códigos pegados: LAVyREC, POSTyENT
    t = re.sub(r"[^a-zA-Z ]", " ", t).lower()
    ruido = {"de", "del", "la", "las", "los", "puntual", "int", "arq", "por", "instagram", "cliente"}
    palabras = [w for w in t.split() if len(w) > 2 and w not in ruido]
    return " ".join(palabras[:2])


def es_cobranza(s) -> bool:
    t = (s.titulo_original or "").lower()
    return "PAG" in s.codigos or "cobro" in t or "insumos" in t or "revisi" in t


def es_recoleccion(s) -> bool:
    return s.tipo_servicio == "Recoger tapete"


def venta_de(s, extras: list[dict]) -> float | None:
    """Precio sin IVA que cuenta como venta de este evento (None = el calendario no trae precio)."""
    if es_recoleccion(s) or es_cobranza(s) or getattr(s, "continuacion", False):
        return 0.0                       # la continuación ("día 2") ya está en el precio del primer día
    extras_ok = sum(float(e.get("Importe sin IVA") or 0) for e in extras if e.get("Estado") == "Aprobado")
    if s.base is None:
        return round(extras_ok, 2) if extras_ok else None
    return round(s.base + extras_ok, 2)


def abonado_de(s, pagos: list[dict], externos: list[dict]) -> float:
    total = 0.0
    if s.anticipo:
        total += calculos.abono(s.anticipo, s.anticipo_metodo or "Transferencia")
    for p in pagos:
        if calculos.cuenta_como_cobrado(p):
            total += calculos.abono_pago(p)
    for x in externos:
        total += _num(x.get("Abono sin IVA"))
    return round(total, 2)


def _num(v) -> float:
    try:
        return float(str(v).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def es_sabado(s) -> bool:
    return bool(s.inicio) and s.inicio.astimezone(TZ).weekday() == 5


def es_penalizacion(s) -> bool:
    """Sábado (no se trabaja) con anticipo en el calendario: el cliente canceló o reagendó y el anticipo
    se queda como penalización, así que SÍ es ingreso. Sin anticipo, el sábado no cuenta.
    Si el evento dice "reagendar/reagendado", el anticipo NO es penalización: pasa al nuevo servicio."""
    return es_sabado(s) and bool(s.anticipo) and not es_reagendado(s)


def es_reagendado(s) -> bool:
    return "reagend" in f"{getattr(s, 'titulo_original', '')} {getattr(s, 'descripcion', '')}".lower()


def es_visita_sin_cobro(s) -> bool:
    """DET / DETALLES al inicio del título = regreso a corregir detalles de un servicio ya cobrado: no se cobra
    (Linda, 30-dic-2026)."""
    return bool(re.match(r"\s*(det|detalles)\b", str(getattr(s, "titulo_original", "") or ""), re.I))


def cuenta_como_venta(s) -> bool:
    if es_visita_sin_cobro(s):
        return False
    return not es_sabado(s) or es_penalizacion(s)


def estado(venta: float, cobrado: float, sin_precio: bool) -> str:
    saldo = venta - cobrado
    if sin_precio and cobrado == 0:
        return "Sin precio en calendario"
    if saldo > TOLERANCIA:
        return "Debe"
    if saldo < -TOLERANCIA:
        # ¿la diferencia es justo el IVA? (cobraron precio con IVA en efectivo, o el pago se anotó mal)
        if venta and abs(-saldo - venta * calculos.TASA) <= max(venta * 0.03, 30):
            return "Diferencia de IVA"
        return "Pagó de más"
    return "Al corriente"


def por_cliente(servicios: list, pagos: list[dict], extras: list[dict], externos: list[dict]) -> list[dict]:
    """servicios: objetos Servicio del periodo. pagos: hoja Pagos (se ignoran los rechazados)."""
    pagos = [p for p in pagos if p.get("Estado") != "Rechazado"]
    grupos: "OrderedDict[str, dict]" = OrderedDict()
    for s in sorted(servicios, key=lambda s: s.inicio.isoformat() if s.inicio else ""):
        k = clave_cliente(s.cliente or s.titulo_original)
        g = grupos.setdefault(k, {"cliente": s.cliente, "telefono": "", "servicios": [], "venta": 0.0,
                                  "cobrado": 0.0, "sin_precio": False, "event_ids": []})
        if s.telefono and not g["telefono"]:
            g["telefono"] = s.telefono
        ext_s = [e for e in extras if e.get("Event ID") == s.event_id]
        pag_s = [p for p in pagos if p.get("Event ID") == s.event_id]
        xt_s = [x for x in externos if x.get("Event ID") == s.event_id]
        if es_visita_sin_cobro(s):          # DET / DETALLES: regreso a corregir, no se cobra
            v = 0.0
            ab = abonado_de(s, pag_s, xt_s)
        elif es_penalizacion(s):            # sábado con anticipo: el anticipo es la venta (penalización)
            ab = abonado_de(s, [], [])
            v = ab
        elif es_sabado(s):                  # reagendado sin fecha: ni venta ni cobro (ver por_reagendar)
            continue
        else:
            v = venta_de(s, ext_s)
            if v is None:
                g["sin_precio"] = True
                v = 0.0
            ab = abonado_de(s, pag_s, xt_s)
        if s.liquidado_en_calendario and ab < v:
            ab = v
        con_tarjeta = (s.anticipo and (s.anticipo_metodo or "") in calculos.TARJETA) or any(
            calculos.cuenta_como_cobrado(p) and p.get("Método", "") in calculos.TARJETA for p in pag_s)
        if con_tarjeta and 0 < v - ab <= calculos.margen_tarjeta(v):
            ab = v                          # diferencia por la comisión de Clip
        g["venta"] += v
        g["cobrado"] += ab
        g["event_ids"].append(s.event_id)
        g["servicios"].append({"event_id": s.event_id,
                               "fecha": s.inicio.date().isoformat() if s.inicio else "",
                               "tipo": s.tipo_servicio, "venta": v, "cobrado": ab,
                               "nota": "detalles (sin cobro)" if es_visita_sin_cobro(s)
                               else "penalización (sábado)" if es_penalizacion(s)
                               else "recolección (se cobra al entregar)" if es_recoleccion(s)
                               else "visita de cobro" if es_cobranza(s) else ""})
    out = []
    for g in grupos.values():
        if not g["servicios"]:              # solo tenía servicios de sábado sin dinero: no se muestra
            continue
        g["venta"] = round(g["venta"], 2)
        g["cobrado"] = round(g["cobrado"], 2)
        g["saldo"] = round(g["venta"] - g["cobrado"], 2)
        g["estado"] = estado(g["venta"], g["cobrado"], g["sin_precio"])
        out.append(g)
    orden = {"Debe": 0, "Sin precio en calendario": 1, "Pagó de más": 2, "Diferencia de IVA": 3, "Al corriente": 4}
    out.sort(key=lambda g: (orden[g["estado"]], -abs(g["saldo"])))
    return out


def por_reagendar(servicios: list, pagos: list[dict], externos: list[dict]) -> list[dict]:
    """Servicios en sábado (reagendados sin fecha) por los que ya entró dinero: es dinero por adelantado."""
    pagos = [p for p in pagos if p.get("Estado") != "Rechazado"]
    out = []
    for s in servicios:
        if not es_sabado(s):
            continue
        pag_s = [p for p in pagos if p.get("Event ID") == s.event_id]
        xt_s = [x for x in externos if x.get("Event ID") == s.event_id]
        ab = abonado_de(SimpleNamespace(anticipo=0), pag_s, xt_s)
        anticipo = 0.0                      # el anticipo de un sábado ya cuenta como penalización
        if ab or anticipo:
            out.append({"cliente": s.cliente, "event_id": s.event_id, "tipo": s.tipo_servicio,
                        "pagado": round(ab, 2), "anticipo_calendario": round(anticipo, 2)})
    return out


def resumen(clientes: list[dict]) -> dict:
    return {
        "venta": round(sum(c["venta"] for c in clientes), 2),
        "cobrado": round(sum(c["cobrado"] for c in clientes), 2),
        "por_cobrar": round(sum(c["saldo"] for c in clientes if c["estado"] == "Debe"), 2),
        "clientes_deben": sum(1 for c in clientes if c["estado"] == "Debe"),
        "de_mas": round(-sum(c["saldo"] for c in clientes if c["estado"] == "Pagó de más"), 2),
        "sin_precio": sum(1 for c in clientes if c["estado"] == "Sin precio en calendario"),
    }
