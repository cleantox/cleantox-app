"""Flujo de efectivo y saldo de BanBajío a partir de la pestaña Movimientos (avisos del banco).

Cada cargo del banco tiene una "Categoría" en Movimientos. Aquí se decide qué es cada una:
- "Nómina": nómina por transferencia (semanal, aguinaldos, finiquitos).
- "Impuestos": SAT (pago referenciado); si el que cobra es IMSS / INFONAVIT / SIPARE, es carga social.
- "Préstamo socias", "Traspaso", "Kibrit"/"Facturas": NO son gasto (pagar una deuda, mover dinero entre
  cuentas propias o el circuito de facturas). Salen del banco, pero no van al estado de resultados.
- "Nómina directiva": lo que se pagan las socias (asimilados).
- Cualquier otro nombre de "Campo" de FIN2026 (Gastos de oficina, Contador, Carga social…) se usa tal cual.
- Vacío / "Sin categoría": pago sin clasificar (se avisa en rojo para que alguien lo clasifique).
"""
from __future__ import annotations

import re
import unicodedata

IVA = 0.16
NO_ES_GASTO = ("prestamo", "traspaso", "kibrit", "facturas")
SIN_CLASIFICAR = "Pagos por banco sin clasificar"

# Grupos para el flujo de efectivo (orden en pantalla)
GRUPOS = ["Nómina", "Proveedores y gastos", "Impuestos e IMSS", "Socias (sueldo y préstamos)",
          "Kibrit y traspasos", "Sin clasificar"]


def _norm(t) -> str:
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode()
    return " ".join(t.lower().split())


def clasificar_cargo(categoria, quien="") -> tuple[str, str]:
    """Cargo del banco → (tipo, categoría para el estado de resultados).
    tipo: "nomina" | "gasto" | "directiva" | "fuera" (no es gasto)."""
    c = _norm(categoria)
    if c == "nomina":
        return "nomina", "Nómina"
    if c == "nomina directiva":
        return "directiva", "Nómina directiva"
    if c == "impuestos":
        if re.search(r"imss|infonavit|sipare", str(quien or ""), re.I):
            return "gasto", "Carga social"
        return "gasto", "Impuestos"
    if any(k in c for k in NO_ES_GASTO):
        return "fuera", str(categoria).strip()
    if not c or c == "sin categoria":
        return "gasto", SIN_CLASIFICAR
    return "gasto", str(categoria).strip()


def grupo_de(tipo: str, cat: str) -> str:
    if tipo == "nomina":
        return "Nómina"
    if tipo == "directiva" or "prestamo" in _norm(cat):
        return "Socias (sueldo y préstamos)"
    if tipo == "fuera":
        return "Kibrit y traspasos"
    if cat == SIN_CLASIFICAR:
        return "Sin clasificar"
    if cat in ("Impuestos", "Carga social"):
        return "Impuestos e IMSS"
    return "Proveedores y gastos"


def resumen_banco(movs: list[dict], anio: int, mes: int, fecha_de, numero, no_es_cobro: str) -> dict:
    """Entradas y salidas de BanBajío del mes, agrupadas. `fecha_de` y `numero` leen las celdas de Movimientos."""
    cobros = otros = 0.0
    salidas = {k: 0.0 for k in GRUPOS}
    detalle: dict[str, float] = {}
    sin_clasificar, sin_leer = [], 0
    for m in movs:
        f = fecha_de(m.get("Fecha"))
        if not f or (f.year, f.month) != (anio, mes):
            continue
        if m.get("Estado") == "Formato no reconocido":
            sin_leer += 1
        x = abs(numero(m.get("Importe")))
        if m.get("Tipo") == "Abono":
            if m.get("Estado") == no_es_cobro or "otros ingresos" in _norm(m.get("Categoría")):
                otros += x
            else:
                cobros += x
        elif m.get("Tipo") == "Cargo":
            quien = m.get("Contraparte (quién paga / a quién se paga)") or ""
            tipo, cat = clasificar_cargo(m.get("Categoría"), quien)
            gr = grupo_de(tipo, cat)
            salidas[gr] += x
            detalle[cat] = detalle.get(cat, 0.0) + x
            if gr == "Sin clasificar":
                sin_clasificar.append({"Fecha": f.strftime("%d/%m/%Y"), "Importe": x, "A quién": quien,
                                       "Concepto": m.get("Concepto") or ""})
    entradas = cobros + otros
    total_sal = sum(salidas.values())
    return {"cobros": round(cobros, 2), "otros": round(otros, 2), "entradas": round(entradas, 2),
            "salidas": {k: round(v, 2) for k, v in salidas.items() if v},
            "salidas_total": round(total_sal, 2), "neto": round(entradas - total_sal, 2),
            "detalle": {k: round(v, 2) for k, v in sorted(detalle.items(), key=lambda kv: -kv[1])},
            "sin_clasificar": sin_clasificar, "sin_leer": sin_leer,
            "iva_cobrado": round(cobros * IVA / (1 + IVA), 2)}
