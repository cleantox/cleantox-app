"""
Global 2026: cuánto hay en efectivo y en BanBajío, con todo el año.

Fuentes (FIN2026 = archivo de Linda):
- Meses cerrados: ingresos de +MES (fila 2: Anticipo Efe J, Anticipo BanBajío K, Bankaol L, Liq. efectivo M,
  Liq. BanBajío N) y gastos de −MES (fila 2: Efectivo D, Inbursa/Bankaol E, BanBajío F). Los retiros de socias
  y el IVA pagado ya vienen dentro de −MES.
- Mes corriente (su −MES todavía está vacía: Linda la llena al cierre): ingresos de +MES igual; gastos =
  efectivo: salidas de Gastos 2026 (pestaña del mes) + nómina en efectivo de Nomina 2026;
  banco: todos los cargos de BanBajío del mes (pestaña Movimientos de Central; ya incluyen la nómina por
  transferencia y los retiros de socias).
- Efectivo por color en +MES (columnas J y M): verde o morado = ya en manos de Linda; rojo = lo tiene Evelyn;
  sin color = cobrado pero sin confirmar.
- Kibrit (facturas): Linda transfiere desde BanBajío (renglón de −MES con Campo "Facturas", columna BanBajío)
  y Kibrit le regresa el dinero en efectivo menos su comisión (columna Bankaool de −MES). Por eso esos
  renglones NO son gasto: son traspaso banco → efectivo. El banco ya los tiene como salida; aquí se suman como
  entrada de efectivo, y la comisión se resta del efectivo.
- Ingresos en la columna Bankaol de +MES se cuentan como efectivo (regresan por el mismo circuito).
- Meses sin colores (enero y febrero) se toman como efectivo ya en manos de Linda.
"""

from __future__ import annotations

MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE",
         "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]
# 1-ene-2026. Efectivo = cierre de FIN2025: "Flujo de efectivo" a noviembre $786,064.49 + diciembre −$13,255.10
# (ingresos efectivo $502,385.50 + Bankaol $16,082.02 + regreso Kibrit $72,000 − gastos efectivo e Inbursa
# $603,722.62) − dividendos pagados en efectivo en diciembre $550,000 ($275,000 por socia) = $222,809.39.
# BanBajío = dato de Linda. Se pueden cambiar en la pestaña "Saldos iniciales" de Central.
SALDO_INICIAL = {"efectivo": 222_809.39, "banbajio": 20_889.01}
HOJA_SALDOS = "Saldos iniciales"


def _anio_de(texto: str) -> int | None:
    import re
    m = re.search(r"\b(20\d\d)\b", str(texto or ""))
    return int(m.group(1)) if m else None


def saldos_de_tabla(filas: list[dict], anio: int = 2026, inicial: dict | None = None) -> dict:
    """Pestaña "Saldos iniciales" (Cuenta | Monto | Nota).

    2026: los renglones sin año ("Efectivo", "BanBajío", "BanBajío cierre NOVIEMBRE") o con "2026".
    Otros años: solo los renglones con ese año ("Efectivo inicial 2027", "BanBajío cierre ENERO 2027").
    El "BanBajío cierre DICIEMBRE" del año anterior queda en "cierre_anterior" (sirve para cuadrar enero).
    `inicial` = saldos por defecto de ese año (los renglones capturados mandan sobre ellos)."""
    out = dict(SALDO_INICIAL) if anio == 2026 else {}      # otros años: lo pone quien llama (ver la app)
    out.update(inicial or {})
    cierres = {}
    for f in filas:
        cuenta = _norm(f.get("Cuenta"))
        a = _anio_de(cuenta) or 2026
        if "bajio" in cuenta and "cierre" in cuenta:      # "BanBajío cierre NOVIEMBRE" = estado de cuenta
            mes = next((m for m in MESES if _norm(m) in cuenta), None)
            if mes and a == anio:
                cierres[mes] = _num(f.get("Monto"))
            elif mes == "DICIEMBRE" and a == anio - 1:
                out["cierre_anterior"] = _num(f.get("Monto"))
            continue
        if a != anio:
            continue
        if "efectivo" in cuenta:
            out["efectivo"] = _num(f.get("Monto"))
        elif "bajio" in cuenta:
            out["banbajio"] = _num(f.get("Monto"))
    if cierres:
        out["cierres_banbajio"] = cierres
    return out


VERDE, MORADO, ROJO = (0.0, 1.0, 0.0), (0.6, 0.0, 1.0), (1.0, 0.0, 0.0)


def _num(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v or "").replace("$", "").replace(",", "").strip()
    if t in ("", "-"):
        return 0.0
    try:
        return float(t)
    except ValueError:
        return 0.0


def _cerca(a: tuple, b: tuple) -> bool:
    return len(a) == 3 and all(abs(x - y) <= 0.15 for x, y in zip(a, b))


def color_de(rgb: tuple) -> str:
    if _cerca(rgb, VERDE) or _cerca(rgb, MORADO):
        return "manos"
    if _cerca(rgb, ROJO):
        return "evelyn"
    return "sin_confirmar"


def efectivo_por_color(filas: list[list[tuple]]) -> dict:
    """filas = celdas J..M de +MES (J = anticipo efectivo, M = liquidación efectivo)."""
    out = {"manos": 0.0, "evelyn": 0.0, "sin_confirmar": 0.0}
    for f in filas:
        for i in (0, 3):
            if i < len(f):
                monto = _num(f[i][0])
                if monto:
                    out[color_de(f[i][1])] += monto
    return {k: round(v, 2) for k, v in out.items()}


def _norm(t) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower().strip()


def columnas_ingreso(encabezado: list) -> dict:
    """Índices de las columnas de cobro en +MES, por nombre (enero las tiene recorridas)."""
    e = [_norm(c) for c in encabezado]

    def busca(*claves):
        return next((i for i, c in enumerate(e) if all(k in c for k in claves)), None)
    return {"ant_efe": busca("anticipo", "efe"), "ant_ban": busca("anticipo", "baj"), "bankaool": busca("bankao"),
            "liq_efe": busca("liq", "efectivo"), "liq_ban": busca("liq", "baj")}


def ingresos_de_fila2(fila2: list, cols: dict | None = None) -> dict:
    cols = cols or {"ant_efe": 9, "ant_ban": 10, "bankaool": 11, "liq_efe": 12, "liq_ban": 13}
    f = list(fila2) + [""] * 20

    def v(k):
        return _num(f[cols[k]]) if cols.get(k) is not None else 0.0
    return {"efectivo": round(v("ant_efe") + v("liq_efe"), 2), "banbajio": round(v("ant_ban") + v("liq_ban"), 2),
            "bankaool": round(v("bankaool"), 2)}


def gastos_de_fila2(fila2: list) -> dict:
    f = list(fila2) + [""] * 6
    return {"efectivo": round(_num(f[3]), 2), "bankaool": round(_num(f[4]), 2), "banbajio": round(_num(f[5]), 2)}


def traspaso_kibrit(filas_menos: list) -> float:
    """Suma de la columna BanBajío de −MES en renglones con Campo "Facturas" (filas = columnas C..G)."""
    total = 0.0
    for f in filas_menos:
        f = list(f) + [""] * 5
        if "factura" in _norm(f[4]):
            total += _num(f[3])
    return round(total, 2)


def calcular(meses: list[dict], saldo_inicial: dict | None = None) -> dict:
    """meses = [{"mes", "ingresos", "gastos", "traspaso" (Kibrit), "estimado", "color"}, ...]"""
    s0 = dict(saldo_inicial or SALDO_INICIAL)
    efe, ban = s0["efectivo"], s0["banbajio"]
    filas = []
    for m in meses:
        i, g, k = m["ingresos"], m["gastos"], m.get("traspaso", 0.0)
        entra_efe = i["efectivo"] + i["bankaool"] + k
        sale_efe = g["efectivo"] + g["bankaool"]
        efe += entra_efe - sale_efe
        ban += i["banbajio"] - g["banbajio"]
        cierre = (s0.get("cierres_banbajio") or {}).get(m["mes"])
        if cierre is not None:          # mes con estado de cuenta: manda el banco
            ban = cierre
        filas.append({"Mes": m["mes"].capitalize() + (" (preliminar)" if m.get("estimado") else ""),
                      "Ingresos efectivo": i["efectivo"] + i["bankaool"], "Regreso Kibrit": k,
                      "Gastos efectivo": sale_efe, "Queda efectivo": round(entra_efe - sale_efe, 2),
                      "Ingresos BanBajío": i["banbajio"], "Gastos BanBajío": g["banbajio"],
                      "Queda BanBajío": round(i["banbajio"] - g["banbajio"], 2),
                      "Efectivo acumulado": round(efe, 2), "BanBajío acumulado": round(ban, 2),
                      "BanBajío según": "estado de cuenta" if cierre is not None else "cálculo"})
    color = {"manos": 0.0, "evelyn": 0.0, "sin_confirmar": 0.0}
    for m in meses:
        for c in color:
            color[c] += (m.get("color") or {}).get(c, 0.0)
    pendiente = round(color["evelyn"] + color["sin_confirmar"], 2)
    return {"filas": filas, "efectivo": round(efe, 2), "banbajio": round(ban, 2),
            "efectivo_evelyn": round(color["evelyn"], 2), "efectivo_sin_confirmar": round(color["sin_confirmar"], 2),
            "efectivo_en_manos": round(efe - pendiente, 2)}


def _col_letra(i: int) -> str:
    return chr(ord("A") + i)


def leer(gg, fin_id: str, hasta_mes: int, gastos_mes_corriente, saldo_inicial: dict | None = None,
         anio: int = 2026) -> dict:
    """Lee FIN del año de enero a `hasta_mes`. `gastos_mes_corriente(n_mes)` da {"efectivo","banbajio","bankaool"}
    para un mes cuya −MES todavía está vacía. Todas las lecturas van en 2 llamadas a Google (para no topar el
    límite de lecturas por minuto)."""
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
    mas = {m: (list(datos[idx[("+", m)]]) + [[], []])[:2] for m in nombres}
    menos = {m: datos[idx[("-", m)]] for m in nombres if ("-", m) in idx}
    cols = {m: columnas_ingreso(mas[m][1]) for m in nombres}
    rangos_color = []
    for m in nombres:
        for k in ("ant_efe", "liq_efe"):
            if cols[m].get(k) is not None:
                letra = _col_letra(cols[m][k])
                rangos_color.append(f"'+{m}'!{letra}4:{letra}700")
    celdas = gg.celdas_con_color(fin_id, rangos_color) if rangos_color else {}
    meses = []
    for n, mes in enumerate(MESES[:hasta_mes], start=1):
        if mes not in nombres:
            continue
        ing = ingresos_de_fila2(mas[mes][0], cols[mes])
        filas_menos = menos.get(mes, [])
        gas = gastos_de_fila2(filas_menos[0]) if filas_menos else {"efectivo": 0.0, "banbajio": 0.0, "bankaool": 0.0}
        estimado = not any(gas.values())
        traspaso = 0.0
        if estimado:     # mes en curso: el banco manda (lo que de verdad entró y salió de BanBajío)
            gas = dict(gastos_mes_corriente(n))
            if "ingreso_banbajio" in gas:
                ing = dict(ing, banbajio=round(float(gas.pop("ingreso_banbajio")), 2))
        else:   # renglones desde la fila 4, columnas C..G
            traspaso = traspaso_kibrit([list(f)[2:7] for f in filas_menos[2:]])
        # colores: las dos columnas de efectivo de ese mes vienen como una sola columna cada una
        vacia = ("", ())
        filas_color = [[fila[0], vacia, vacia, vacia] for fila in celdas.get(f"+{mes}", []) if fila]
        color = efectivo_por_color(filas_color)
        if anio == 2026 and not color["manos"] and not color["evelyn"]:   # ene y feb 2026 sin colores: en manos
            color = {"manos": color["sin_confirmar"], "evelyn": 0.0, "sin_confirmar": 0.0}
        meses.append({"mes": mes, "ingresos": ing, "gastos": gas, "traspaso": traspaso, "estimado": estimado,
                      "color": color})
    return calcular(meses, saldo_inicial)
