"""Estado de resultados de CleanTox, mes por mes, a partir de FIN del año (FIN2026, FIN2027…; versión corregida, dic-2026).

- Ventas = columna "Total Ingreso" de +MES (fila 2), menos devoluciones a clientes (gastos cuyo concepto dice
  "reembolso" o "devolución").
- IVA: TODO lo cobrado lleva IVA, se pague en efectivo o por banco (regla de ley). Ventas netas = ventas / 1.16.
  Se separa cuánto de ese IVA viene del banco (se declara) y cuánto del efectivo (hoy no se declara: contingencia).
- Costo directo: mano de obra, tapetes, mármol, insumos + la parte del IMSS/ISN y de las prestaciones
  (aguinaldo y prima vacacional) que corresponde al personal operativo.
- Aguinaldo y prima vacacional se apartan cada mes (18 días de 365 = 4.93% de la nómina). El aguinaldo que se
  paga en diciembre no se vuelve a contar (ya se fue apartando).
- Compras de equipo y desarrollo de software (app) = inversión: va aparte, debajo de la utilidad de operación.
- Impuestos SAT: lo pagado en el mes − el IVA cobrado por banco del mes anterior (que es lo que se paga ese mes).
  Lo que queda es ISR, retenciones y recargos (si sale negativo, fue IVA a tu favor por tus facturas).
- Facturas Kibrit no son gasto (el dinero regresa en efectivo); su comisión sí (Oficina).
- El mes en curso (−MES vacía) es preliminar: gastos de Gastos del año + nómina semanal + cargos del banco.
"""
from __future__ import annotations

import re
import unicodedata

IVA = 0.16
PRESTACIONES = 18 / 365          # aguinaldo 15 días + prima vacacional 25% de 12 días
MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE",
         "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]

# Renglón del estado de resultados → categorías ("Campo") que lo forman (comparación sin acentos/mayúsculas)
COSTO_DIRECTO = {
    "Mano de obra": ["mano de obra"],
    "Tapetes (Felipe)": ["lavado de tapetes"],
    "Pulido de mármol": ["pulido de marmol"],
    "Insumos": ["insumos"],
    "IMSS y prestaciones (operativos)": [],
}
GASTOS_OPERACION = {
    "Nómina administrativa": ["nomina administrativos", "nomina administrativa"],
    "IMSS y prestaciones (administrativos)": [],
    "Marketing digital": ["mkt digital", "marketing digital"],
    "Camionetas, gasolina y viáticos": ["viaticos", "transporte", "reparacion camionetas",
                                         "gestiones vehiculares", "gasolina"],
    "Oficina y contador": ["gastos de oficina", "contador"],
    "Mantenimiento de equipo": ["mantenimiento de equipo"],
    "Extraordinarios": ["extraordinarios", "danos por trabajador"],
}
INVERSION = {"Equipo": ["adquisicion de equipo"], "Tecnología (apps, sistemas)": ["inversion en tecnologia"]}
CARGA_SOCIAL = ["carga social"]
AGUINALDO = ["aguinaldo"]
DEVOLUCIONES = ["devoluciones a clientes"]
FUERA = ["facturas", "prestamo", "traspaso"]   # no son gasto (préstamos a socias o a empleados: alguien te lo debe)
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
    """Categoría → (sección, renglón). Secciones: costo, operacion, inversion, carga, aguinaldo, devoluciones,
    directiva, impuestos, fuera."""
    c = _norm(categoria)
    for nombre, cats in COSTO_DIRECTO.items():
        if c in cats:
            return "costo", nombre
    for nombre, cats in GASTOS_OPERACION.items():
        if c in cats:
            return "operacion", nombre
    for nombre, cats in INVERSION.items():
        if c in cats:
            return "inversion", nombre
    if c in CARGA_SOCIAL:
        return "carga", "IMSS, INFONAVIT e ISN"
    if c in AGUINALDO:
        return "aguinaldo", "Aguinaldo pagado"
    if c in DEVOLUCIONES:
        return "devoluciones", "Devoluciones a clientes"
    if c in DIRECTIVA:
        return "directiva", "Nómina directiva"
    if c in IMPUESTOS:
        return "impuestos", "Impuestos SAT"
    if any(k in c for k in FUERA):
        return "fuera", "No es gasto"
    if c == _norm("Pagos por banco sin clasificar"):
        return "operacion", "Pagos por banco sin clasificar"
    return "operacion", "Otros gastos"


# Por concepto: casos que cambian de renglón aunque la categoría diga otra cosa
REGLAS_CONCEPTO = [
    (r"reembols|devoluci", "Devoluciones a clientes"),
    (r"\bmitzi\b|desarrollo de (la )?app|software", "Inversión en tecnología"),
]

# Para sugerir la categoría correcta (solo se muestra; no cambia nada)
SUGERENCIAS = [
    (r"google ads|manychat|marketing|lilach|instagram|facebook|dominio", "Mkt Digital"),
    (r"gasolin", "Viáticos"), (r"estacionamiento|parqu[ií]metro|parkimetro|caseta|\btag\b", "Viáticos"),
    (r"\buber\b|\bdidi\b|taxi", "Transporte"),
    (r"verificaci|placa|multa|tenencia|refrendo", "Gestiones vehículares"),
    (r"biela|llanta|refacci|rectificad|gr[uú]a|mec[aá]nic|bater[ií]a|balata|afinaci", "Reparación camionetas"),
    (r"gratificaci", "Nómina administrativos"),
    (r"ecogamex|fibras?\b|guantes?\b|bolsas? (de )?basura|fabuloso|vinagre|estopa|cloro|jalador|disco(?!.*camioneta)", "Insumos"),
    (r"felipe|lavado de tapete", "Lavado de tapetes"),
    (r"isidro|pulido de m|servicio de pulido", "Pulido de mármol"),
    (r"renta (de )?oficina|renta isla|telmex|\bcfe\b", "Gastos de oficina"),
]
EQUIPO = ("adquisicion de equipo", "mantenimiento de equipo")


def sugerir_categoria(concepto: str) -> str:
    for patron, cat in SUGERENCIAS:
        if re.search(patron, str(concepto or ""), re.I):
            return cat
    return ""


def categoria_efectiva(concepto: str, campo: str) -> str:
    for patron, cat in REGLAS_CONCEPTO:
        if re.search(patron, str(concepto or ""), re.I):
            return cat
    return campo


def gastos_por_categoria(filas_menos: list[list]) -> dict:
    """Renglones de −MES (desde la fila 4, columnas A..G) → {Campo: monto}."""
    out: dict[str, float] = {}
    for f in filas_menos:
        f = list(f) + [""] * 7
        monto = _num(f[3]) + _num(f[4]) + _num(f[5])
        if not monto:
            continue
        campo = categoria_efectiva(f[2], str(f[6]).strip() or "Sin categoría")
        out[campo] = out.get(campo, 0.0) + monto
    return out


def revisar_categorias(filas: list[dict]) -> list[dict]:
    """filas = [{"Fecha","Concepto","Categoría","Monto"}] → las que parecen tener la categoría equivocada."""
    out = []
    for f in filas:
        sug = sugerir_categoria(f.get("Concepto"))
        cat = str(f.get("Categoría") or "")
        if not sug or not cat:
            continue
        if _norm(cat) in EQUIPO and sug == "Insumos":      # refacciones de máquinas: está bien en equipo
            continue
        if renglon_de(sug)[1] != renglon_de(cat)[1] and _norm(sug) != _norm(cat):
            out.append({**f, "Sugerida": sug})
    return out


def estado(ventas: float, banbajio: float, gastos: dict, mes: str = "", preliminar: bool = False,
           iva_banco_anterior: float | None = None) -> dict:
    """Arma el estado de resultados de un periodo. `gastos` = {categoría: monto}."""
    sec: dict[str, dict[str, float]] = {k: {} for k in ("costo", "operacion", "inversion", "carga", "aguinaldo",
                                                        "devoluciones", "directiva", "impuestos", "fuera")}
    for cat, monto in gastos.items():
        s, r = renglon_de(cat)
        sec[s][r] = sec[s].get(r, 0.0) + monto
    devol = sum(sec["devoluciones"].values())
    ventas_n = ventas - devol
    iva_total = round(ventas_n * IVA / (1 + IVA), 2)
    iva_banco = round(banbajio * IVA / (1 + IVA), 2)
    iva_efectivo = round(max(0.0, iva_total - iva_banco), 2)
    netas = round(ventas_n - iva_total, 2)
    # IMSS e ISN + prestaciones: se reparten entre operativos (costo) y administrativos según la nómina
    mo = sec["costo"].get("Mano de obra", 0.0)
    adm = sec["operacion"].get("Nómina administrativa", 0.0)
    part_op = mo / (mo + adm) if (mo + adm) else 1.0
    carga = sum(sec["carga"].values())
    prest = (mo + adm) * PRESTACIONES
    if carga or prest:
        sec["costo"]["IMSS y prestaciones (operativos)"] = carga * part_op + mo * PRESTACIONES
        sec["operacion"]["IMSS y prestaciones (administrativos)"] = carga * (1 - part_op) + adm * PRESTACIONES
    costo = sum(sec["costo"].values())
    operacion = sum(sec["operacion"].values())
    inversion = sum(sec["inversion"].values())
    bruta = netas - costo
    util_op = bruta - operacion
    sat = sum(sec["impuestos"].values())
    base_iva = iva_banco if iva_banco_anterior is None else iva_banco_anterior
    imp_neto = sat - base_iva
    if preliminar and not sat:      # el SAT del mes se paga el siguiente: todavía no hay dato
        imp_neto = 0.0
    antes_dir = util_op - inversion - imp_neto
    directiva = sum(sec["directiva"].values())
    r2 = lambda d: {k: round(v, 2) for k, v in d.items()}
    return {
        "mes": mes, "preliminar": preliminar,
        "ventas_brutas": round(ventas, 2), "devoluciones": round(devol, 2), "ventas": round(ventas_n, 2),
        "iva": iva_total, "iva_banco": iva_banco, "iva_efectivo": iva_efectivo, "netas": netas,
        "costo": r2(sec["costo"]), "costo_total": round(costo, 2), "bruta": round(bruta, 2),
        "operacion": r2(sec["operacion"]), "operacion_total": round(operacion, 2), "util_operacion": round(util_op, 2),
        "inversion": r2(sec["inversion"]), "inversion_total": round(inversion, 2),
        "sat": round(sat, 2), "impuestos_netos": round(imp_neto, 2), "antes_directiva": round(antes_dir, 2),
        "directiva": round(directiva, 2), "dividendos": round(antes_dir - directiva, 2),
        "kibrit": round(sec["fuera"].get("No es gasto", 0.0), 2),
        "aguinaldo_pagado": round(sum(sec["aguinaldo"].values()), 2),
        "prestaciones_apartadas": round(prest, 2), "carga_social": round(carga, 2),
        "nomina_total": round(mo + adm, 2),
    }


def como_se_declara(e: dict) -> dict:
    """Mismo estado, pero sin restar el IVA del efectivo (como se declara hoy)."""
    x = dict(e)
    a = e.get("iva_efectivo", 0.0)
    for k in ("netas", "bruta", "util_operacion", "antes_directiva", "dividendos"):
        x[k] = round(e[k] + a, 2)
    x["iva"] = round(e["iva"] - a, 2)
    x["modo"] = "declara"
    return x


_DICTS = ("costo", "operacion", "inversion")
_NUMS = ("ventas_brutas", "devoluciones", "ventas", "iva", "iva_banco", "iva_efectivo", "netas", "costo_total", "bruta",
         "operacion_total", "util_operacion", "inversion_total", "sat", "impuestos_netos", "antes_directiva",
         "directiva", "dividendos", "kibrit", "aguinaldo_pagado", "prestaciones_apartadas", "carga_social",
         "nomina_total")


def sumar(estados: list[dict], nombre: str = "Acumulado") -> dict:
    """Suma varios estados (acumulado del año)."""
    out = {"mes": nombre, "preliminar": any(e["preliminar"] for e in estados)}
    for k in _NUMS:
        out[k] = round(sum(e.get(k, 0.0) for e in estados), 2)
    for d in _DICTS:
        acc: dict[str, float] = {}
        for e in estados:
            for k, v in e.get(d, {}).items():
                acc[k] = acc.get(k, 0.0) + v
        out[d] = {k: round(v, 2) for k, v in acc.items()}
    return out


def tabla(e: dict) -> list[tuple[str, float, str]]:
    """Renglones para mostrar: (concepto, monto, tipo) — tipo: detalle / subtotal / total."""
    filas = [("Ventas (con IVA)", e["ventas_brutas"], "detalle")]
    if e.get("devoluciones"):
        filas.append(("− Devoluciones a clientes", -e["devoluciones"], "detalle"))
    filas += [("− IVA (16% de todo lo cobrado)" if e.get("modo") != "declara" else "− IVA (solo lo cobrado por banco)",
               -e["iva"], "detalle"),
              ("Ventas netas", e["netas"], "total")]
    orden_c = list(COSTO_DIRECTO)
    for k in sorted(e["costo"], key=lambda x: orden_c.index(x) if x in orden_c else 99):
        filas.append(("   " + k, -e["costo"][k], "detalle"))
    filas += [("Costo directo", -e["costo_total"], "subtotal"), ("Utilidad bruta", e["bruta"], "total")]
    orden_o = list(GASTOS_OPERACION) + ["Otros gastos", "Pagos por banco sin clasificar"]
    for k in sorted(e["operacion"], key=lambda x: orden_o.index(x) if x in orden_o else 99):
        filas.append(("   " + k, -e["operacion"][k], "detalle"))
    filas += [("Gastos de operación", -e["operacion_total"], "subtotal"),
              ("Utilidad de operación", e["util_operacion"], "total")]
    for k, v in e.get("inversion", {}).items():
        filas.append(("   Inversión: " + k, -v, "detalle"))
    if e.get("inversion_total"):
        filas.append(("Inversiones", -e["inversion_total"], "subtotal"))
    filas += [("− Impuestos SAT (ISR y otros, sin el IVA)", -e["impuestos_netos"], "detalle"),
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
        filas = []
        for f in menos[2:]:
            f = list(f) + [""] * 7
            monto = _num(f[3]) + _num(f[4]) + _num(f[5])
            if monto:
                filas.append({"Fecha": f[1], "Concepto": f[2], "Categoría": str(f[6]).strip(), "Monto": monto})
        out[m] = {"ventas": ventas, "banbajio": banbajio, "gastos": gastos, "cerrado": bool(gastos), "filas": filas}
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
    i_con = next((i for i, h in enumerate(enc) if h == "concepto"), None)
    i_ate = next((i for i, h in enumerate(enc) if h.startswith("atendi")), None)
    fuentes: dict[str, float] = {}
    por_concepto: dict[str, list] = {}
    por_atendio: dict[str, list] = {}
    ventas = 0.0
    for f in filas[i_enc + 1:]:
        f = f + [""] * 25
        t = _num(f[i_tot]) if i_tot is not None else 0.0
        if t <= 0:
            continue
        ventas += t
        k = fuente_de(f[i_fue]) if i_fue is not None else "Sin dato"
        fuentes[k] = fuentes.get(k, 0.0) + t
        c = str(f[i_con]).strip().upper() if i_con is not None else ""
        c = TIPOS_SERVICIO.get(c, c) or "Sin dato"
        x = por_concepto.setdefault(c, [0.0, 0])
        x[0] += t
        x[1] += 1
        a = str(f[i_ate]).strip().upper() if i_ate is not None else ""
        y = por_atendio.setdefault(a or "Sin dato", [0.0, 0])
        y[0] += t
        y[1] += 1
    return {"servicios": servicios, "ventas": round(ventas, 2),
            "fuentes": {k: round(v, 2) for k, v in fuentes.items()},
            "por_concepto": por_concepto, "por_atendio": por_atendio}


TIPOS_SERVICIO = {"LAV": "Lavado de muebles (LAV)", "TAP": "Tapetes (TAP)", "LIMPINT": "Limpieza integral (LIMPINT)",
                  "POST": "Post-obra (POST)", "VAP": "Vapor (VAP)", "ASP": "Aspirado (ASP)", "TEFLON": "Teflón",
                  "PREMUD": "Pre-mudanza (PREMUD)", "PUL": "Pulido de mármol", "PULIDO": "Pulido de mármol"}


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
    fijos_op = sum(e["operacion_total"] + e.get("inversion_total", 0.0) + e["impuestos_netos"] for e in estados) / n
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
    "− IVA (16% de todo lo cobrado)": "El 16% que va incluido en TODO lo que cobras, también en efectivo. No es "
        "tuyo: es del SAT. La parte del efectivo hoy no se declara (ver aviso abajo).",
    "− Devoluciones a clientes": "Reembolsos a clientes: restan de la venta, no son gasto.",
    "IMSS y prestaciones (operativos)": "IMSS, INFONAVIT e ISN de quienes hacen los servicios + aguinaldo y prima "
        "vacacional apartados cada mes (18 días por año).",
    "IMSS y prestaciones (administrativos)": "Lo mismo, del personal de oficina.",
    "− IVA (solo lo cobrado por banco)": "Así se declara hoy: el efectivo sin IVA. Es la vista optimista; la de "
        "ley resta el IVA de todo.",
    "Mantenimiento de equipo": "Reparación y refacciones de máquinas.",
    "Inversiones": "Compras que duran años (máquinas, la app). Van aparte para que no parezca que el mes salió mal.",
    "− Impuestos SAT (ISR y otros, sin el IVA)": "Lo que pagaste al SAT menos el IVA del mes anterior (que es lo que "
        "se pagó). Lo que queda es ISR y retenciones. Negativo = IVA a tu favor por tus facturas.",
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
