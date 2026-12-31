"""Cálculos del tablero financiero de la dueña: proyección de dinero, balance simple, alertas y cierre de mes.
Todo es lógica pura (sin Streamlit ni Google) para poder probarlo."""
from __future__ import annotations

from datetime import date, timedelta

PRESTACIONES = 18 / 365


def viernes_siguiente(d: date) -> date:
    return d + timedelta(days=(4 - d.weekday()) % 7)


def semanas(desde: date, n: int = 6) -> list[tuple[date, date]]:
    """n semanas de viernes a jueves, empezando en el viernes de esta semana (o hoy si es viernes)."""
    v = viernes_siguiente(desde)
    if v > desde:                      # la semana en curso empieza hoy
        out = [(desde, v - timedelta(days=1))]
    else:
        out = []
    while len(out) < n:
        out.append((v, v + timedelta(days=6)))
        v += timedelta(days=7)
    return out[:n]


def fechas_pago_fijo(dia: int, a: date, b: date) -> list[date]:
    """Fechas entre a y b (incluidas) que caen en el día `dia` de cada mes (si el mes es corto, el último día)."""
    import calendar
    out, d = [], a.replace(day=1)
    while d <= b:
        ult = calendar.monthrange(d.year, d.month)[1]
        f = d.replace(day=min(max(int(dia), 1), ult))
        if a <= f <= b:
            out.append(f)
        d = (d + timedelta(days=32)).replace(day=1)
    return out


def proyeccion(hoy: date, saldo_hoy: float, cobros_por_fecha: dict, nomina_semanal: float,
               pagos_fijos: list[dict], n: int = 6) -> list[dict]:
    """Semana por semana: entra (cobros esperados de servicios agendados), sale (nómina de cada viernes + pagos
    fijos del mes en su día) y saldo al final de la semana."""
    filas, saldo = [], saldo_hoy
    for a, b in semanas(hoy, n):
        entra = sum(v for f, v in cobros_por_fecha.items() if a <= f <= b)
        detalle = []
        sale = 0.0
        if any(d.weekday() == 4 for d in (a + timedelta(days=i) for i in range((b - a).days + 1))):
            sale += nomina_semanal
            detalle.append(f"Nómina {nomina_semanal:,.0f}")
        for p in pagos_fijos:
            m = float(p.get("Monto") or 0)
            for _ in fechas_pago_fijo(int(p.get("Día del mes") or 1), a, b):
                sale += m
                detalle.append(f"{p.get('Concepto')} {m:,.0f}")
        saldo += entra - sale
        filas.append({"Semana": f"{a:%d/%m} – {b:%d/%m}", "Entra": round(entra, 2), "Sale": round(sale, 2),
                      "Saldo al final": round(saldo, 2), "Qué sale": ", ".join(detalle)})
    return filas


def pagos_fijos_sugeridos(estados: list[dict], iva_banco_mes: float, carga_social_mes: float) -> list[dict]:
    """Lista inicial de pagos fijos a partir de los últimos meses cerrados (Linda la edita y la guarda)."""
    ult = [e for e in estados if not e.get("preliminar")][-3:]
    n = len(ult) or 1
    prom = lambda f: round(sum(f(e) for e in ult) / n, -2)
    op = lambda k: (lambda e: e.get("operacion", {}).get(k, 0.0))
    return [
        {"Concepto": "SAT (IVA del mes; el ISR se suma aparte)", "Monto": round(iva_banco_mes, -2), "Día del mes": 17,
         "Grupo": "Impuestos", "Nota": "Estimado: pregunta a Janett el monto"},
        {"Concepto": "IMSS, INFONAVIT e ISN", "Monto": round(carga_social_mes, -2), "Día del mes": 17,
         "Grupo": "Impuestos", "Nota": "Igual que el mes pasado"},
        {"Concepto": "Nómina directiva (socias)", "Monto": prom(lambda e: e.get("directiva", 0.0)),
         "Día del mes": 16, "Grupo": "Socias", "Nota": "Promedio de los últimos meses"},
        {"Concepto": "Oficina, renta y contador", "Monto": prom(op("Oficina y contador")), "Día del mes": 8,
         "Grupo": "Gastos", "Nota": "Promedio"},
        {"Concepto": "Marketing digital", "Monto": prom(op("Marketing digital")), "Día del mes": 7,
         "Grupo": "Gastos", "Nota": "Promedio"},
        {"Concepto": "Camionetas, gasolina y viáticos", "Monto": prom(op("Camionetas, gasolina y viáticos")),
         "Día del mes": 15, "Grupo": "Gastos", "Nota": "Promedio (en realidad se reparte en el mes)"},
        {"Concepto": "Tapetes (Felipe) e insumos",
         "Monto": prom(lambda e: e.get("costo", {}).get("Tapetes (Felipe)", 0) + e.get("costo", {}).get("Insumos", 0)),
         "Día del mes": 15, "Grupo": "Gastos", "Nota": "Promedio"},
        {"Concepto": "Extraordinarios y mantenimiento",
         "Monto": prom(lambda e: op("Extraordinarios")(e) + op("Mantenimiento de equipo")(e)),
         "Día del mes": 20, "Grupo": "Gastos", "Nota": "Promedio"},
    ]


def provision_prestaciones(nomina_mensual: float, mes: int, aguinaldo_pagado_este_anio: bool) -> float:
    """Aguinaldo y prima vacacional acumulados que todavía no se pagan (estimado)."""
    if aguinaldo_pagado_este_anio:
        return 0.0
    return round(nomina_mensual * PRESTACIONES * mes, 2)


def balance(tiene: dict, debe: dict) -> dict:
    """tiene/debe = {concepto: monto o None (sin dato)}."""
    t = sum(v for v in tiene.values() if v)
    d = sum(v for v in debe.values() if v)
    faltan = [k for k, v in list(tiene.items()) + list(debe.items()) if v is None]
    return {"tiene": round(t, 2), "debe": round(d, 2), "patrimonio": round(t - d, 2), "faltan": faltan}


def checklist_cierre(fin_lleno: bool, ajuste_banco: float | None, sin_clasificar: int, caja_contada: bool,
                     tolerancia: float = 1000.0) -> list[tuple[str, bool, str]]:
    return [
        ("FIN2026: pestaña −MES llena", fin_lleno, "Copia todos los gastos del mes a −MES."),
        ("Avisos del banco cuadran con el estado de cuenta", ajuste_banco is not None and abs(ajuste_banco) <= tolerancia,
         "Diferencia: " + (f"${ajuste_banco:,.0f} (falta registrar algún movimiento en Movimientos)"
                           if ajuste_banco is not None else "captura el saldo del estado de cuenta en 🌐 Saldos iniciales")),
        ("Todos los cargos del banco clasificados", sin_clasificar == 0, f"{sin_clasificar} sin categoría"),
        ("Caja contada", caja_contada, "Registra un conteo de caja en 💰 Dinero → Efectivo."),
    ]


def presupuesto_vs_real(presupuesto: dict, real: dict) -> list[dict]:
    out = []
    for k in sorted(set(presupuesto) | set(real), key=lambda x: -(real.get(x, 0))):
        p, r = presupuesto.get(k), real.get(k, 0.0)
        out.append({"Renglón": k, "Presupuesto": p, "Real": round(r, 2),
                    "Diferencia": round(r - p, 2) if p else None,
                    "Estado": ("🔴 Se pasó" if p and r > p * 1.05 else "🟢 Bien" if p else "Sin presupuesto")})
    return out
