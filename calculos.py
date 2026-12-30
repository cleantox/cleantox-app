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
RECARGO_CLIP = 0.04                       # lo que se le cobra de más al cliente por pagar con tarjeta
COMISION_CLIP = 0.036                     # lo que cobra Clip (+ IVA de la comisión)
BANCO = {"Transferencia"} | TARJETA       # cuentan como cobrados solo cuando se confirman
ANTICIPO_CONFIRMADO = "Anticipo confirmado"   # el depósito ES el anticipo del calendario: no se suma


def abono(monto: float, metodo: str) -> float:
    """Cuánto del precio sin IVA cubre un pago."""
    if metodo in SIN_IVA:
        return round(monto, 2)
    if metodo in TARJETA:
        return round(monto / (1 + TASA) / (1 + RECARGO_CLIP), 2)
    return round(monto / (1 + TASA), 2)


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
            abonado += abono(float(p["Monto"]), p.get("Método", ""))
    abonado = round(abonado, 2)
    en_espera = round(sum(abono(float(p["Monto"]), p.get("Método", "")) for p in pagos if por_confirmar(p)), 2)
    pendiente = round(max(base - abonado, 0.0), 2)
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
