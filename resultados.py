"""Estado de resultados de CleanTox (2026), mes por mes, a partir de FIN2026.

- Ventas = columna "Total Ingreso" de +MES (fila 2).
- IVA cobrado = 16/116 de lo que cayó a BanBajío (anticipo + liquidación BanBajío). Lo cobrado en efectivo
  y en cuentas Kibrit no lleva IVA (dato de Linda, 17-dic-2026).
- Gastos = renglones de −MES por "Campo" (efectivo + Bankaool/Inbursa + BanBajío).
- Las facturas Kibrit no son gasto (el dinero regresa en efectivo); su comisión sí (va en Gastos de oficina).
- Impuestos SAT: lo pagado al SAT incluye el IVA. Como el IVA ya se quitó de las ventas, el renglón
  "Impuestos" muestra SAT pagado − IVA cobrado (si sale negativo es IVA acreditable a tu favor).
- El mes en curso (−MES vacía) es preliminar: gastos de Gastos 2026 + nómina semanal + cargos del banco.
"""
from __future__ import annotations

import unicodedata

IVA = 0.16
MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE",
         "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]

# Renglón del estado de resultados → categorías ("Campo") que lo forman (comparación sin acentos/mayúsculas)
COSTO_DIRECTO = {
    "Mano de obra": ["mano de obra"],
    "Tapetes (Felipe)": ["lavado de tapetes"],
    "Pulido de mármol": ["pulido de marmol"],
    "Insumos": ["insumos"],
}
GASTOS_OPERACION = {
    "Nómina administrativa": ["nomina administrativos", "nomina administrativa"],
    "Aguinaldos": ["aguinaldo"],
    "IMSS, INFONAVIT e ISN": ["carga social"],
    "Marketing digital": ["mkt digital", "marketing digital"],
    "Camionetas, gasolina y viáticos": ["viaticos", "transporte", "reparacion camionetas",
                                         "gestiones vehiculares", "gasolina"],
    "Oficina y contador": ["gastos de oficina", "contador"],
    "Equipo (compra y mantenimiento)": ["adquisicion de equipo", "mantenimiento de equipo"],
    "Extraordinarios": ["extraordinarios"],
}
FUERA = ["facturas"]                       # Kibrit: no es gasto
DIRECTIVA = ["nomina directiva"]
IMPUESTOS = ["impuestos"]


def _norm(t) -> str:
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode()
    return " ".join(t.lower().split())


def _num(x) -> float:
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x or "").replace("$", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


def renglon_de(categoria: str) -> tuple[str, str]:
    """Categoría → (sección, renglón). Secciones: costo, operacion, directiva, impuestos, fuera, otros."""
    c = _norm(categoria)
    for nombre, cats in COSTO_DIRECTO.items():
        if c in cats:
            return "costo", nombre
    for nombre, cats in GASTOS_OPERACION.items():
        if c in cats:
            return "operacion", nombre
    if c in DIRECTIVA:
        return "directiva", "Nómina directiva"
    if c in IMPUESTOS:
        return "impuestos", "Impuestos SAT"
    if c in FUERA:
        return "fuera", "Facturas Kibrit"
    return "operacion", "Otros gastos"


def gastos_por_categoria(filas_menos: list[list]) -> dict:
    """Renglones de −MES (desde la fila 4, columnas A..G) → {Campo: monto}."""
    out: dict[str, float] = {}
    for f in filas_menos:
        f = list(f) + [""] * 7
        monto = _num(f[3]) + _num(f[4]) + _num(f[5])
        if not monto:
            continue
        campo = str(f[6]).strip() or "Sin categoría"
        out[campo] = out.get(campo, 0.0) + monto
    return out


def estado(ventas: float, banbajio: float, gastos: dict, mes: str = "", preliminar: bool = False) -> dict:
    """Arma el estado de resultados de un periodo. `gastos` = {categoría: monto}."""
    iva = round(banbajio * IVA / (1 + IVA), 2)
    netas = round(ventas - iva, 2)
    sec: dict[str, dict[str, float]] = {"costo": {}, "operacion": {}, "directiva": {}, "impuestos": {}, "fuera": {}}
    for cat, monto in gastos.items():
        s, r = renglon_de(cat)
        sec[s][r] = sec[s].get(r, 0.0) + monto
    costo = sum(sec["costo"].values())
    operacion = sum(sec["operacion"].values())
    bruta = netas - costo
    util_op = bruta - operacion
    sat = sum(sec["impuestos"].values())
    imp_neto = sat - iva
    if preliminar and not sat:      # el SAT del mes se paga el siguiente: todavía no hay dato
        imp_neto = 0.0
    antes_dir = util_op - imp_neto
    directiva = sum(sec["directiva"].values())
    return {
        "mes": mes, "preliminar": preliminar,
        "ventas": round(ventas, 2), "iva": iva, "netas": netas,
        "costo": sec["costo"], "costo_total": round(costo, 2), "bruta": round(bruta, 2),
        "operacion": sec["operacion"], "operacion_total": round(operacion, 2), "util_operacion": round(util_op, 2),
        "sat": round(sat, 2), "impuestos_netos": round(imp_neto, 2), "antes_directiva": round(antes_dir, 2),
        "directiva": round(directiva, 2), "dividendos": round(antes_dir - directiva, 2),
        "kibrit": round(sum(sec["fuera"].values()), 2),
    }


def sumar(estados: list[dict], nombre: str = "Acumulado") -> dict:
    """Suma varios estados (acumulado del año)."""
    ventas = sum(e["ventas"] for e in estados)
    gastos: dict[str, float] = {}
    for e in estados:
        for d, sec in ((e["costo"], "costo"), (e["operacion"], "operacion")):
            for k, v in d.items():
                gastos[(sec, k)] = gastos.get((sec, k), 0.0) + v
    out = {
        "mes": nombre, "preliminar": any(e["preliminar"] for e in estados),
        "ventas": round(ventas, 2), "iva": round(sum(e["iva"] for e in estados), 2),
        "netas": round(sum(e["netas"] for e in estados), 2),
        "costo": {k: round(v, 2) for (s, k), v in gastos.items() if s == "costo"},
        "operacion": {k: round(v, 2) for (s, k), v in gastos.items() if s == "operacion"},
    }
    for k in ("costo_total", "bruta", "operacion_total", "util_operacion", "sat", "impuestos_netos",
              "antes_directiva", "directiva", "dividendos", "kibrit"):
        out[k] = round(sum(e[k] for e in estados), 2)
    return out


def tabla(e: dict) -> list[tuple[str, float, str]]:
    """Renglones para mostrar: (concepto, monto, tipo) — tipo: titulo / detalle / total."""
    filas = [("Ventas (con IVA)", e["ventas"], "detalle"),
             ("− IVA cobrado (lo que cayó a BanBajío)", -e["iva"], "detalle"),
             ("Ventas netas", e["netas"], "total")]
    orden_c = list(COSTO_DIRECTO)
    for k in sorted(e["costo"], key=lambda x: orden_c.index(x) if x in orden_c else 99):
        filas.append(("   " + k, -e["costo"][k], "detalle"))
    filas += [("Costo directo", -e["costo_total"], "subtotal"), ("Utilidad bruta", e["bruta"], "total")]
    orden_o = list(GASTOS_OPERACION) + ["Otros gastos", "Pagos por banco sin clasificar"]
    for k in sorted(e["operacion"], key=lambda x: orden_o.index(x) if x in orden_o else 99):
        filas.append(("   " + k, -e["operacion"][k], "detalle"))
    filas += [("Gastos de operación", -e["operacion_total"], "subtotal"),
              ("Utilidad de operación", e["util_operacion"], "total"),
              ("− Impuestos SAT (pagado al SAT − IVA cobrado)", -e["impuestos_netos"], "detalle"),
              ("Utilidad antes de nómina directiva", e["antes_directiva"], "total"),
              ("− Nómina directiva", -e["directiva"], "detalle"),
              ("Utilidad para dividendos", e["dividendos"], "total")]
    return filas


def leer_fin(gg, fin_id: str, hasta_mes: int) -> dict:
    """{mes: {"ventas", "banbajio", "gastos": {cat: monto}, "cerrado": bool}} en 1 llamada a Google."""
    tabs = gg.pestanas(fin_id)
    nombres = [m for m in MESES[:hasta_mes] if f"+{m}" in tabs]
    rangos, idx = [], {}
    for m in nombres:
        idx[("+", m)] = len(rangos)
        rangos.append(f"'+{m}'!A2:R3")
        if f"-{m}" in tabs:
            idx[("-", m)] = len(rangos)
            rangos.append(f"'-{m}'!A2:G1000")
    datos = gg.valores_varios(fin_id, rangos) if rangos else []
    out = {}
    for m in nombres:
        mas = (list(datos[idx[("+", m)]]) + [[], []])[:2]
        fila2, enc = list(mas[0]) + [""] * 20, [_norm(h) for h in mas[1]]
        i_total = next((i for i, h in enumerate(enc) if h.startswith("total")), None)
        ventas = _num(fila2[i_total]) if i_total is not None else 0.0
        banbajio = sum(_num(fila2[i]) for i, h in enumerate(enc) if "bajio" in h)
        menos = datos[idx[("-", m)]] if ("-", m) in idx else []
        gastos = gastos_por_categoria(menos[2:]) if len(menos) > 2 else {}
        out[m] = {"ventas": ventas, "banbajio": banbajio, "gastos": gastos, "cerrado": bool(gastos)}
    return out
