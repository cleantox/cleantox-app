"""
Nómina para CleanTox Central (etapa A): lee el archivo "Nomina AÑO" (una pestaña por mes, una
columna-bloque por semana de viernes a jueves) y arma la pestaña "Nómina" de CleanTox Central:

- un renglón por persona y semana: días, percepciones, descuentos, neto, transferencia, efectivo;
- un resumen por semana con el cargo de nómina de BanBajío (pestaña Movimientos) para cuadrar la
  parte por transferencia.

Nomina 2026 / Nomina 2027 se siguen llenando igual; esto solo lee. Las fórmulas del archivo no se tocan.
"""

from __future__ import annotations

import re

MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO",
         "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]
HOJA = "Nómina"


def _num(v) -> float:
    s = str(v or "").replace("$", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip().lower()


def _jueves(texto: str, mes: str, anio: int | None):
    """Fecha del jueves de la semana ("Jueves 24" en la pestaña DICIEMBRE de 2026 -> 2026-12-24)."""
    from datetime import date
    m = re.search(r"(\d+)", str(texto or ""))
    if not (m and anio and mes.upper() in MESES):
        return None
    try:
        return date(anio, MESES.index(mes.upper()) + 1, int(m.group(1)))
    except ValueError:
        return None


def semanas_de_pestana(filas: list[list], mes: str, anio: int | None = None, hoy=None) -> list[dict]:
    """filas: valores crudos de la pestaña (A1:…). Devuelve renglones por persona y semana.
    Con anio y hoy: si una semana ya se pagó (el viernes después de su jueves) y "Entregado" está vacío,
    se toma "Efectivo a entregar" (ya trae restados descuentos y retención) y se marca "Entregado vacío"."""
    enc_i = next((i for i, f in enumerate(filas[:8]) if f and _norm(f[0]) == "empleado"), None)
    if enc_i is None:
        return []
    enc = [_norm(c) for c in filas[enc_i]]
    # "Total Nomina" (o solo "Total", como en la 1ª semana de diciembre) seguido de "Menos %"
    totales = [j for j, c in enumerate(enc)
               if c in ("total nomina", "total") and j + 1 < len(enc) and enc[j + 1].startswith("menos")]
    out = []
    for t in totales:
        if t < 12:
            continue
        dias_cols = list(range(t - 12, t - 5))
        semana = f"{filas[enc_i][dias_cols[0]]} – {filas[enc_i][dias_cols[-1]]}".replace("\n", " ")
        from datetime import timedelta
        jue = _jueves(filas[enc_i][dias_cols[-1]], mes, anio)
        pagada = bool(jue and hoy and hoy >= jue + timedelta(days=1))      # se paga el viernes

        def c(fila, j):
            return fila[j] if j < len(fila) else ""

        for fila in filas[enc_i + 1:]:
            nombre = str(c(fila, 0)).strip()
            if not nombre.lower().startswith("n"):          # "Nómina Fulana" / "Nomina Fulano"
                continue
            total = _num(c(fila, t))
            if total == 0 and _num(c(fila, t + 4)) == 0:
                continue
            nombre = re.sub(r"^n[oó]mina\s+", "", nombre, flags=re.I).strip()
            entregado = _num(c(fila, t + 4))
            vacio = False
            if not str(c(fila, t + 4)).strip() and pagada:
                a_entregar = _num(c(fila, t + 5))
                if a_entregar > 0:
                    entregado, vacio = a_entregar, True
            dias = sum(1 for j in dias_cols if _num(c(fila, j)) > 0)
            out.append({
                "Mes": mes.title(), "Semana": semana, "Empleado": nombre, "Días": dias,
                "Coordinación": _num(c(fila, t - 5)), "Horas extra": _num(c(fila, t - 4)),
                "Otros": _num(c(fila, t - 3)), "Descuentos": _num(c(fila, t - 2)),
                "Retención": _num(c(fila, t - 1)), "Total nómina": total,
                "Neto": _num(c(fila, t + 1)), "Transferencia": _num(c(fila, t + 2)),
                "Efectivo entregado": entregado, "Entregado vacío": vacio,
                "Comentarios": str(c(fila, t + 6)).strip(),
            })
    return out


def cargos_nomina_banco(movimientos: list[dict]) -> list[float]:
    """Importes (positivos) de los avisos de BanBajío que son nómina."""
    out = []
    for m in movimientos:
        texto = f"{m.get('Categoría', '')} {m.get('Operación', '')} {m.get('Hora', '')}".lower()
        if "nómina" in texto or "nomina" in texto:
            x = abs(_num(m.get("Importe")))
            if x:
                out.append(x)
    return out


def armar(renglones: list[dict], movimientos: list[dict]) -> list[list]:
    """Filas para escribir en la pestaña Nómina (resumen arriba, detalle abajo)."""
    cargos = cargos_nomina_banco(movimientos)
    resumen: dict[tuple, dict] = {}
    for r in renglones:
        k = (r["Mes"], r["Semana"])
        s = resumen.setdefault(k, {"personas": 0, "total": 0.0, "transfer": 0.0, "efectivo": 0.0})
        s["personas"] += 1
        s["total"] += r["Total nómina"]
        s["transfer"] += r["Transferencia"]
        s["efectivo"] += r["Efectivo entregado"]
    filas = [["RESUMEN POR SEMANA (se actualiza solo desde el archivo de nómina del año; no editar aquí)"],
             ["Mes", "Semana", "Personas", "Total nómina", "Por transferencia", "Efectivo entregado",
              "Cargo en BanBajío"]]
    for (mes, sem), s in resumen.items():
        cuadra = any(abs(x - s["transfer"]) <= 1 for x in cargos)
        filas.append([mes, sem, s["personas"], round(s["total"], 2), round(s["transfer"], 2),
                      round(s["efectivo"], 2),
                      "✅ cuadra" if cuadra else ("❌ no aparece en el banco" if s["transfer"] else "—")])
    filas += [[], ["DETALLE POR PERSONA"]]
    cols = ["Mes", "Semana", "Empleado", "Días", "Coordinación", "Horas extra", "Otros", "Descuentos",
            "Retención", "Total nómina", "Neto", "Transferencia", "Efectivo entregado", "Comentarios"]
    filas.append(cols)
    filas += [[r[c] for c in cols] for r in renglones]
    return filas


def archivos_recientes(archivos, hoy) -> list[tuple[int, str]]:
    """[(año, id)] de los archivos de nómina a leer: el del año en curso y, en enero y febrero, también el
    del año anterior (para que no desaparezca diciembre de la pestaña Nómina de Central)."""
    anios = [hoy.year - 1, hoy.year] if hoy.month <= 2 else [hoy.year]
    return [(a, archivos.id_de("nomina", a)) for a in anios if archivos.hay("nomina", a)]


def actualizar(gg, nomina_ids, central_id: str, meses: list[str] | None = None) -> int:
    """Lee las pestañas de meses de Nomina AÑO y reescribe la pestaña Nómina de Central.
    nomina_ids = id de un archivo, o [(año, id), …] para leer varios años (el mes lleva el año)."""
    lista = [(None, nomina_ids)] if isinstance(nomina_ids, str) else list(nomina_ids)
    renglones = []
    for anio, nid in lista:
        pestanas = gg.pestanas(nid)
        for mes in MESES:
            if meses and mes not in meses:
                continue
            real = next((p for p in pestanas if p.strip().upper() == mes), None)
            if not real:
                continue
            rs = semanas_de_pestana(gg.valores(nid, f"'{real}'!A1:CZ80"), mes)
            if anio:
                for r in rs:
                    r["Mes"] = f"{r['Mes']} {anio}"
            renglones += rs
    movs = gg.leer_tabla(central_id, "Movimientos") if "Movimientos" in gg.pestanas(central_id) else []
    gg.escribir_pestana(central_id, HOJA, armar(renglones, movs))
    return len(renglones)
