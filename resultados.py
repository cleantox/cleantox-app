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
    s = str(x or "").replace("$", "").replace(" ", "").strip()
    if "," in s and (s.rfind(",") > s.rfind(".")) and len(s) - s.rfind(",") <= 3:
        s = s.replace(".", "").replace(",", ".")     # formato 3.900,00 (hoja en español)
    else:
        s = s.replace(",", "")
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


# ============================================================ Indicadores de ventas

FUENTES = ["Instagram / redes", "Google / internet", "Cliente que ya conocía", "Recomendación", "Otro", "Sin dato"]


def fuente_de(v) -> str:
    v = _norm(v)
    if not v or v in ("n/d", "nd", "-"):
        return "Sin dato"
    if v == "internet /ig" or any(k in v for k in ("instagram", "redes", "facebook", "tiktok")) or v in ("ig", "fb"):
        return "Instagram / redes"
    if "google" in v or "internet" in v or "pagina" in v or "web" in v:
        return "Google / internet"
    if "cliente" in v or "recompra" in v:
        return "Cliente que ya conocía"
    if "recomend" in v:
        return "Recomendación"
    return "Otro"


def resumen_ventas(filas: list[list]) -> dict:
    """Pestaña +MES completa (desde la fila 1) → servicios, ventas, ventas por fuente."""
    filas = [list(f) for f in filas]
    servicios = _num((filas[0] + [""])[0]) if filas else 0.0
    i_enc = next((i for i, f in enumerate(filas[:5]) if any(_norm(x) == "fecha" for x in f)), None)
    if i_enc is None:
        return {"servicios": servicios, "ventas": 0.0, "fuentes": {}}
    enc = [_norm(h) for h in filas[i_enc]]
    i_tot = next((i for i, h in enumerate(enc) if h.startswith("total")), None)
    i_fue = next((i for i, h in enumerate(enc) if "recomend" in h), None)
    fuentes: dict[str, float] = {}
    ventas = 0.0
    for f in filas[i_enc + 1:]:
        f = f + [""] * 25
        t = _num(f[i_tot]) if i_tot is not None else 0.0
        if t <= 0:
            continue
        ventas += t
        k = fuente_de(f[i_fue]) if i_fue is not None else "Sin dato"
        fuentes[k] = fuentes.get(k, 0.0) + t
    return {"servicios": servicios, "ventas": round(ventas, 2),
            "fuentes": {k: round(v, 2) for k, v in fuentes.items()}}


def leer_ventas(gg, fin_id: str, hasta_mes: int) -> dict:
    """{mes: resumen_ventas} leyendo las pestañas +MES de un archivo FIN (una sola llamada)."""
    tabs = gg.pestanas(fin_id)
    nombres = [m for m in MESES[:hasta_mes] if f"+{m}" in tabs]
    datos = gg.valores_varios(fin_id, [f"'+{m}'!A1:T1500" for m in nombres]) if nombres else []
    return {m: resumen_ventas(d) for m, d in zip(nombres, datos)}


def punto_equilibrio(estados: list[dict]) -> dict:
    """Con los meses cerrados que se le den: gastos fijos al mes (operación + impuestos netos + nómina
    directiva) entre el margen bruto → ventas (con IVA) que se necesitan al mes para quedar en cero."""
    if not estados:
        return {}
    n = len(estados)
    netas = sum(e["netas"] for e in estados)
    ventas = sum(e["ventas"] for e in estados)
    margen = sum(e["bruta"] for e in estados) / netas if netas else 0.0
    fijos_op = sum(e["operacion_total"] + e["impuestos_netos"] for e in estados) / n
    directiva = sum(e["directiva"] for e in estados) / n
    factor_iva = ventas / netas if netas else 1.0
    def ventas_para(utilidad_mensual: float) -> float:
        return round((fijos_op + directiva + utilidad_mensual) / margen * factor_iva, 2) if margen else 0.0
    return {"meses": n, "margen_bruto": round(margen * 100, 1), "fijos_operacion": round(fijos_op, 2),
            "directiva": round(directiva, 2), "equilibrio": ventas_para(0.0), "ventas_para": ventas_para,
            "venta_promedio": round(ventas / n, 2)}


# ============================================================ Explicaciones (para quien no es administradora)

EXPLICA = {
    "Ventas (con IVA)": "Todo lo que cobraste por servicios en el periodo, tal como lo pagó el cliente.",
    "− IVA cobrado (lo que cayó a BanBajío)": "El 16% que va incluido en lo que te pagaron a BanBajío. No es tuyo: "
        "es del SAT, tú solo lo cobras y lo entregas.",
    "Ventas netas": "Lo que de verdad es de CleanTox después de quitar el IVA. Es la base para todos los porcentajes.",
    "Mano de obra": "Nómina del personal que hace los servicios (limpieza, choferes en servicio).",
    "Tapetes (Felipe)": "Lo que le pagas a Felipe por lavar tapetes.",
    "Pulido de mármol": "Lo que le pagas a Isidro u otros por pulido de mármol.",
    "Insumos": "Productos de limpieza y material que se gasta en cada servicio.",
    "Costo directo": "Lo que cuesta HACER los servicios. Si no hubiera servicios, no lo gastarías.",
    "Utilidad bruta": "Lo que te deja cada peso vendido después de pagar el costo de hacer el servicio. "
        "Mientras más alto el %, mejor está cobrado el servicio.",
    "Nómina administrativa": "Sueldos de quienes no hacen servicios: administración, ventas, coordinación.",
    "Aguinaldos": "Aguinaldo pagado al personal.",
    "IMSS, INFONAVIT e ISN": "Seguro social, vivienda e impuesto sobre nómina que pagas por tener empleados.",
    "Marketing digital": "Agencia de redes, Google Ads y publicidad en internet.",
    "Camionetas, gasolina y viáticos": "Gasolina, casetas, estacionamientos, taxis, reparaciones y trámites de "
        "las camionetas.",
    "Oficina y contador": "Renta, servicios, papelería, comisiones bancarias y honorarios del contador.",
    "Equipo (compra y mantenimiento)": "Máquinas, aspiradoras y su reparación.",
    "Extraordinarios": "Gastos que no son de todos los meses (regalos, fiestas, imprevistos).",
    "Otros gastos": "Gastos con una categoría que no reconocí. Conviene revisarlos y ponerles categoría.",
    "Pagos por banco sin clasificar": "Cargos de BanBajío de este mes que aún no tienen categoría.",
    "Gastos de operación": "Lo que cuesta TENER abierto el negocio, haya muchos o pocos servicios.",
    "Utilidad de operación": "Lo que gana el negocio antes de impuestos y de pagarles a ustedes dos. "
        "Es la mejor medida de si el negocio es sano.",
    "− Impuestos SAT (pagado al SAT − IVA cobrado)": "Lo que pagaste al SAT menos el IVA que cobraste. Si sale a tu "
        "favor (número positivo) es porque tus gastos con factura te dieron IVA para restar.",
    "Utilidad antes de nómina directiva": "Lo que queda para ustedes como socias, ya con impuestos pagados.",
    "− Nómina directiva": "El sueldo de Linda y Rosy.",
    "Utilidad para dividendos": "Lo que realmente sobra después de todo. Es lo único que se puede repartir como "
        "dividendo sin sacar dinero de ahorros. Si es negativo, ese mes el negocio no alcanzó.",
}


def explica(concepto: str) -> str:
    return EXPLICA.get(concepto.strip(), "")
