"""
Cuentas de cada servicio con la regla de CleanTox:

- Todo se lleva en PRECIO SIN IVA (base).
- Pago por transferencia / terminal: abona monto ÷ 1.16 (el cliente pagó IVA encima).
- Pago en efectivo: abona el monto completo (precio especial en efectivo).
- En TODOS los casos, para el contador: IVA a declarar = monto − monto ÷ 1.16 (criterio legal:
  todo cobro causa IVA, también el efectivo). La hoja Pagos trae aparte "IVA que se declara
  (práctica actual)", que solo cuenta banco y terminal (decisión de Linda, 22-dic-2026).
"""

from __future__ import annotations

TASA = 0.16
SIN_IVA = {"Efectivo"}
# Clip / tarjeta (TDC). "Terminal" es el nombre viejo: se trata igual (decisión de Linda, 29-dic-2026).
CLIP = "Clip"
TARJETA = {CLIP, "Terminal"}
RECARGO_CLIP = 0.0                        # con tarjeta se cobra lo mismo que por transferencia: SIN recargo
                                          # (Linda, 31-dic-2026). La comisión de Clip la absorbe CleanTox.
COMISION_CLIP = 0.036                     # lo que cobra Clip (+ IVA de la comisión)
BANCO = {"Transferencia"} | TARJETA       # cuentan como cobrados solo cuando se confirman
ANTICIPO_CONFIRMADO = "Anticipo confirmado"   # el depósito ES el anticipo del calendario: no se suma


def abono(monto: float, metodo: str, neto: float | None = None) -> float:
    """Cuánto del precio sin IVA cubre un pago.
    Tarjeta (Clip): solo cuenta lo que cayó a BanBajío (decisión de Linda, 29-dic-2026): el neto real
    de Clip si ya se anotó, o el neto estimado (monto − 3.6 % − IVA de la comisión), ÷ 1.16."""
    if metodo in SIN_IVA:
        return round(monto, 2)
    if metodo in TARJETA:
        return round((neto or neto_clip(monto)) / (1 + TASA), 2)
    return round(monto / (1 + TASA), 2)


def abono_pago(p: dict) -> float:
    """abono() de un renglón de Pagos (usa su 'Neto Clip' si lo tiene)."""
    try:
        neto = float(str(p.get("Neto Clip") or "").replace("$", "").replace(",", "") or 0) or None
    except ValueError:
        neto = None
    return abono(float(p["Monto"]), p.get("Método", p.get("Método de pago", "")), neto)


# Con tarjeta se cobra el precio con IVA y Clip se queda con ~4.18 % (3.6 % + IVA): esa diferencia es la
# comisión de Clip, no algo que deba la clienta. Hasta este margen la cuenta se da por liquidada.
MARGEN_CLIP = COMISION_CLIP * (1 + TASA) + 0.005


def margen_tarjeta(base: float) -> float:
    return round(base * MARGEN_CLIP + 0.5, 2)


def neto_clip(monto: float) -> float:
    """Lo que deposita Clip (aproximado): monto − 3.6 % − IVA de esa comisión. El real se ve en la cuenta Clip."""
    return round(monto * (1 - COMISION_CLIP * (1 + TASA)), 2)


def cuenta_como_cobrado(p: dict) -> bool:
    """Efectivo cuenta al reportarse; transferencia y tarjeta solo ya confirmadas (ligadas al banco / Clip)."""
    estado = p.get("Estado")
    if estado in ("Rechazado", ANTICIPO_CONFIRMADO):
        return False
    if p.get("Método", p.get("Método de pago")) in BANCO:
        return estado == "Confirmado"
    return True


def por_confirmar(p: dict) -> bool:
    return p.get("Método", p.get("Método de pago")) in BANCO and p.get("Estado") not in (
        "Confirmado", "Rechazado", ANTICIPO_CONFIRMADO)


def iva_a_declarar(monto: float) -> float:
    return round(monto - monto / (1 + TASA), 2)


def cobrar(base_pendiente: float, metodo: str) -> float:
    """Cuánto cobrar para liquidar, según cómo pague."""
    if metodo in SIN_IVA:
        return round(base_pendiente, 2)
    if metodo in TARJETA:
        return round(base_pendiente * (1 + TASA) * (1 + RECARGO_CLIP), 2)
    return round(base_pendiente * (1 + TASA), 2)


def estado_cuenta(s, pagos: list[dict], extras: list[dict]) -> dict:
    """
    s: Servicio (parser). pagos: filas de la hoja Pagos de ese evento (sin rechazados).
    extras: filas de 'Extras servicio' de ese evento.
    """
    extras_ok = sum(float(e.get("Importe sin IVA") or 0) for e in extras if e.get("Estado") == "Aprobado")
    extras_pend = sum(float(e.get("Importe sin IVA") or 0) for e in extras if e.get("Estado") == "Por aprobar")
    if s.base is None and not extras_ok:
        return {"base": None, "extras": extras_ok, "extras_por_aprobar": extras_pend, "abonado": 0.0, "por_confirmar": 0.0,
                "pendiente": None, "efectivo": None, "transferencia": None, "liquidado": False, "nada_hoy": False}
    base = round((s.base or 0) + extras_ok, 2)
    abonado = 0.0
    if s.anticipo:
        abonado += abono(s.anticipo, s.anticipo_metodo or "Transferencia")
    for p in pagos:
        if cuenta_como_cobrado(p):
            abonado += abono_pago(p)
    abonado = round(abonado, 2)
    en_espera = round(sum(abono_pago(p) for p in pagos if por_confirmar(p)), 2)
    pendiente = round(max(base - abonado, 0.0), 2)
    con_tarjeta = (s.anticipo and (s.anticipo_metodo or "") in TARJETA) or any(
        cuenta_como_cobrado(p) and p.get("Método", "") in TARJETA for p in pagos)
    if con_tarjeta and 0 < pendiente <= margen_tarjeta(base):
        pendiente = 0.0                    # diferencia por la comisión de Clip: no se cobra
    if s.liquidado_en_calendario:
        pendiente = 0.0
    nada_hoy = base == 0 and getattr(s, "cobro_en_entrega", 0) > 0
    return {
        "base": base, "extras": round(extras_ok, 2), "extras_por_aprobar": round(extras_pend, 2),
        "abonado": abonado, "pendiente": pendiente, "por_confirmar": en_espera,
        "efectivo": cobrar(pendiente, "Efectivo"), "transferencia": cobrar(pendiente, "Transferencia"),
        "liquidado": pendiente <= 0.5 and not nada_hoy,
        "nada_hoy": nada_hoy,
    }
