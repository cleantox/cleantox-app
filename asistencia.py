"""
Asistencia del personal (reemplaza FiscoClic).

- Cada persona de la pestaña "Personal" tiene un link propio (?a=código) que se le manda por WhatsApp.
  Al abrirlo, el teléfono da su ubicación y la persona toca "Entrada" o "Salida".
- La entrada se hace en la bodega: si la ubicación queda a más de RADIO_M metros, se guarda igual
  pero marcada "Revisar" (no se pierde la checada; la oficina decide).
- La salida se hace donde termine el servicio: se guarda la ubicación sin validar distancia.
- La oficina puede marcar a mano: Vino, Falta, Vacaciones, Incapacidad, Permiso, Descanso.
  Una marca manual del día manda sobre las checadas de ese día.
- La semana de pago va de viernes a jueves. Sábado y domingo no se trabaja.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime, timedelta

HOJA = "Asistencia"
COLUMNAS = ["ID", "Registrado", "Fecha", "Hora", "Persona", "Tipo", "Lat", "Lon", "Precisión (m)",
            "Distancia bodega (m)", "Válida", "Origen", "Notas", "Registró", "Pago del día"]
HOJA_CONFIG = "Configuración"
COLUMNAS_CONFIG = ["Clave", "Valor", "Actualizó", "Fecha"]

ENTRADA, SALIDA = "Entrada", "Salida"
MANUALES = ["Vino", "Falta", "Vacaciones", "Incapacidad", "Permiso", "Descanso"]
TODOS = "(Todos)"                     # para marcar un día festivo o de descanso a todo el personal
BORRAR = "Quitar marca"               # anula la marca manual del día (vuelve a mandar lo checado)
RADIO_M = 300                         # distancia máxima a la bodega para que la entrada cuente sola
VIGENCIA_UBICACION_S = 300            # una ubicación de hace más de 5 minutos ya no sirve para checar
DIAS_LABORALES = {0, 1, 2, 3, 4}      # lunes a viernes

# estados del día (lo que ve la oficina)
VINO, FALTA, SIN_SALIDA, REVISAR, PENDIENTE, NO_LABORAL = (
    "Vino", "Falta", "Sin salida", "Revisar", "Pendiente", "")
ICONO = {VINO: "✅", FALTA: "❌", SIN_SALIDA: "🟡", REVISAR: "⚠️", PENDIENTE: "·",
         "Vacaciones": "🏖️", "Incapacidad": "🩺", "Permiso": "📝", "Descanso": "💤"}


# ------------------------------------------------------------------ distancia y semana

def distancia_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def viernes_de(d: date) -> date:
    """Viernes con el que empieza la semana de pago (viernes a jueves) que contiene d."""
    return d - timedelta(days=(d.weekday() - 4) % 7)


def dias_semana(viernes: date) -> list[date]:
    return [viernes + timedelta(days=i) for i in range(7)]


def es_laboral(d: date) -> bool:
    return d.weekday() in DIAS_LABORALES


# ------------------------------------------------------------------ checar

def numero(v) -> float | None:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def ubicacion_vigente(lat, lon, t, ahora_ts: float) -> tuple[float, float] | None:
    """lat/lon/t vienen del link (los pone el navegador). Solo sirven si son de hace menos de 5 minutos."""
    la, lo, ts = numero(lat), numero(lon), numero(t)
    if la is None or lo is None or ts is None:
        return None
    if not (-90 <= la <= 90 and -180 <= lo <= 180):
        return None
    if abs(ahora_ts - ts / 1000.0) > VIGENCIA_UBICACION_S:
        return None
    return la, lo


def registro_checada(persona: str, tipo: str, momento: datetime, lat: float, lon: float,
                     precision: float | None, bodega: tuple[float, float] | None) -> dict:
    dist = round(distancia_m(lat, lon, *bodega)) if bodega else None
    if tipo == ENTRADA:
        valida = "Sí" if (dist is not None and dist <= RADIO_M) else ("Revisar" if bodega else "Sin bodega")
    else:
        valida = "Sí"
    return {"Fecha": momento.date().isoformat(), "Hora": momento.strftime("%H:%M"), "Persona": persona,
            "Tipo": tipo, "Lat": round(lat, 6), "Lon": round(lon, 6),
            "Precisión (m)": round(precision) if precision is not None else "",
            "Distancia bodega (m)": dist if dist is not None else "", "Válida": valida,
            "Origen": "Link", "Registró": persona}


def registro_manual(persona: str, dia: date, marca: str, quien: str, nota: str = "",
                    pago: float | None = None) -> dict:
    return {"Fecha": dia.isoformat(), "Hora": "", "Persona": persona, "Tipo": marca, "Válida": "Sí",
            "Origen": "Oficina", "Notas": nota, "Registró": quien, "Pago del día": pago if pago else ""}


def ya_checo(registros: list[dict], persona: str, dia: date, tipo: str) -> dict | None:
    f = dia.isoformat()
    for r in registros:
        if r.get("Persona") == persona and str(r.get("Fecha")) == f and r.get("Tipo") == tipo:
            return r
    return None


# ------------------------------------------------------------------ estado por día

def _por_persona_dia(registros: list[dict]) -> dict[tuple[str, str], list[dict]]:
    out = defaultdict(list)
    for r in registros:
        out[(str(r.get("Persona", "")).strip(), str(r.get("Fecha", "")).strip())].append(r)
    return out


def inicio_registro(registros: list[dict], hoy: date) -> date:
    """Primer día con checadas por link: antes de eso no se marcan faltas (no existía el checador)."""
    fechas = []
    for r in registros:
        if r.get("Origen") == "Link":
            try:
                fechas.append(date.fromisoformat(str(r.get("Fecha"))))
            except ValueError:
                pass
    return min(fechas) if fechas else hoy


def estado_dia(regs: list[dict], dia: date, hoy: date, desde: date | None = None) -> dict:
    """regs: renglones de UNA persona en UN día (en el orden en que se guardaron)."""
    manuales = [r for r in regs if r.get("Origen") == "Oficina"]
    if manuales:
        ultima = manuales[-1]                               # la última marca de la oficina manda
        if ultima.get("Tipo") != BORRAR:
            return {"estado": ultima.get("Tipo"), "entrada": "", "salida": "", "manual": True,
                    "nota": ultima.get("Notas", "")}
        regs = [r for r in regs if r.get("Origen") != "Oficina"]
    entradas = [r for r in regs if r.get("Tipo") == ENTRADA]
    salidas = [r for r in regs if r.get("Tipo") == SALIDA]
    ent = entradas[0] if entradas else None
    sal = salidas[-1] if salidas else None
    base = {"entrada": ent.get("Hora", "") if ent else "", "salida": sal.get("Hora", "") if sal else "",
            "manual": False, "nota": "",
            "dist": ent.get("Distancia bodega (m)", "") if ent else ""}
    if ent and str(ent.get("Válida")) != "Sí":
        return {**base, "estado": REVISAR}
    if ent and not sal:
        return {**base, "estado": SIN_SALIDA if dia < hoy else VINO}
    if ent or sal:
        return {**base, "estado": VINO}
    if not es_laboral(dia):
        return {**base, "estado": NO_LABORAL}
    if dia > hoy or (desde and dia < desde):
        return {**base, "estado": ""}
    if dia == hoy:
        return {**base, "estado": PENDIENTE}
    return {**base, "estado": FALTA}


def tabla_semana(registros: list[dict], personas: list[str], viernes: date, hoy: date) -> list[dict]:
    idx = _por_persona_dia(registros)
    desde = inicio_registro(registros, hoy)
    out = []
    for p in personas:
        dias = {}
        for d in dias_semana(viernes):
            dias[d] = estado_dia(idx.get((p, d.isoformat()), []), d, hoy, desde)
        trabajados = sum(1 for e in dias.values() if e["estado"] in (VINO, SIN_SALIDA))
        out.append({"persona": p, "dias": dias, "trabajados": trabajados,
                    "faltas": sum(1 for e in dias.values() if e["estado"] == FALTA),
                    "revisar": sum(1 for e in dias.values() if e["estado"] in (REVISAR, SIN_SALIDA))})
    return out


def resumen_dia(registros: list[dict], personas: list[str], dia: date, hoy: date) -> dict:
    idx = _por_persona_dia(registros)
    desde = inicio_registro(registros, hoy)
    grupos = defaultdict(list)
    for p in personas:
        e = estado_dia(idx.get((p, dia.isoformat()), []), dia, hoy, desde)
        grupos[e["estado"]].append((p, e))
    return grupos


def texto_resumen(registros: list[dict], personas: list[str], dia: date, hoy: date) -> str:
    g = resumen_dia(registros, personas, dia, hoy)
    lineas = [f"Asistencia {dia.strftime('%d/%m')}"]
    vinieron = g.get(VINO, []) + g.get(SIN_SALIDA, []) + g.get(REVISAR, [])
    lineas.append(f"Vinieron: {len(vinieron)} de {len(personas)}")
    sin = g.get(PENDIENTE, []) + g.get(FALTA, [])
    if sin:
        lineas.append("No checaron entrada: " + ", ".join(p for p, _ in sin))
    if g.get(SIN_SALIDA) or (dia == hoy and any(not e["salida"] for _, e in g.get(VINO, []))):
        sin_sal = [p for p, e in g.get(VINO, []) + g.get(SIN_SALIDA, []) if not e["salida"]]
        if sin_sal:
            lineas.append("Sin salida: " + ", ".join(sin_sal))
    if g.get(REVISAR):
        lineas.append("Entrada lejos de la bodega: " + ", ".join(
            f"{p} ({e.get('dist')} m)" for p, e in g[REVISAR]))
    for m in ("Vacaciones", "Incapacidad", "Permiso", "Descanso"):
        if g.get(m):
            lineas.append(f"{m}: " + ", ".join(p for p, _ in g[m]))
    return "\n".join(lineas)


# ------------------------------------------------------------------ configuración (bodega)

def bodega_de(config: list[dict]) -> tuple[float, float] | None:
    vals = {str(c.get("Clave")): c.get("Valor") for c in config}
    la, lo = numero(vals.get("Bodega lat")), numero(vals.get("Bodega lon"))
    return (la, lo) if la is not None and lo is not None else None


# ------------------------------------------------------------------ pasar a "Nomina AÑO"
# En Nomina 2026 / Nomina 2027 cada mes es una pestaña; cada semana es un bloque de columnas "Viernes N … Jueves N".
# Cada día trabajado lleva el sueldo del día; el día que no se paga queda vacío; sábado y domingo
# llevan "N/A" (o el sueldo, para quien cobra los 7 días: choferes y oficina).

MESES_NOMINA = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO",
                "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]
PAGADOS = {"Vacaciones"}                  # se pagan con el sueldo del día
SIN_SUELDO = {"Falta", "Permiso", "Descanso", FALTA}


def _sin_acentos(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "")) if unicodedata.category(c) != "Mn")


def _clave(t: str) -> list[str]:
    t = _sin_acentos(t).lower().replace("nómina", "").replace("nomina", "")
    return [w for w in t.replace(".", " ").split() if w]


def persona_de_renglon(nombre_nomina: str, personas: list[str]) -> str | None:
    """'Nómina Isabel Torres' -> 'Isabel Torres'; 'Nómina Jenny' -> 'Jenny Rodríguez' si es la única Jenny."""
    k = _clave(nombre_nomina)
    if not k:
        return None
    exactas = [p for p in personas if _clave(p) == k]
    if len(exactas) == 1:
        return exactas[0]
    contiene = [p for p in personas if set(k) <= set(_clave(p)) or set(_clave(p)) <= set(k)]
    return contiene[0] if len(contiene) == 1 else None


def _dinero(v) -> float | None:
    s = str(v or "").replace("$", "").replace(",", "").strip()
    try:
        x = float(s)
    except ValueError:
        return None
    return x if x > 0 else None


def bloques(filas: list[list]) -> tuple[int | None, list[int]]:
    """Índice del renglón de encabezados ('Empleado') y columnas donde empieza cada semana ('Viernes N')."""
    enc_i = next((i for i, f in enumerate(filas[:10]) if f and _sin_acentos(f[0]).strip().lower() == "empleado"),
                 None)
    if enc_i is None:
        return None, []
    enc = filas[enc_i]
    return enc_i, [j for j, c in enumerate(enc) if _sin_acentos(c).strip().lower().startswith("viernes")]


def _num_dia(texto: str) -> int | None:
    import re
    m = re.search(r"(\d+)", str(texto or ""))
    return int(m.group(1)) if m else None


def bloque_de(filas: list[list], viernes: date) -> int | None:
    enc_i, ini = bloques(filas)
    if enc_i is None:
        return None
    enc = filas[enc_i] + [""] * 10
    jueves = viernes + timedelta(days=6)
    for j in ini:
        if _num_dia(enc[j]) == viernes.day and _sin_acentos(enc[j + 6]).lower().startswith("jueves") \
                and _num_dia(enc[j + 6]) == jueves.day:
            return j
    return None


def sueldo_anterior(fila: list, columnas_previas: list[int], fila_mes_anterior: list | None = None,
                    columnas_mes_anterior: list[int] | None = None, semanas: int = 3) -> tuple[float | None, bool]:
    """Sueldo del día según lo pagado en las últimas semanas con pago (el monto más repetido de viernes y lunes
    a jueves; si empatan, el más reciente) y si esa persona cobra sábado y domingo (según la semana más reciente)."""
    fuentes = [(fila, list(reversed(columnas_previas)))]
    if fila_mes_anterior is not None and columnas_mes_anterior:
        fuentes.append((fila_mes_anterior, list(reversed(columnas_mes_anterior))))
    vals, fds, usadas = [], None, 0
    for f, cols in fuentes:
        f = list(f) + [""] * 200
        for j in cols:
            entre = [v for v in (_dinero(f[j + k]) for k in (0, 3, 4, 5, 6)) if v]
            if not entre:
                continue
            if fds is None:
                fds = bool(_dinero(f[j + 1]) or _dinero(f[j + 2]))
            vals.extend((v, usadas) for v in entre)
            usadas += 1
            if usadas >= semanas:
                break
        if usadas >= semanas:
            break
    if not vals:
        return None, False
    montos = [v for v, _ in vals]
    tarifa = max(set(montos), key=lambda m: (montos.count(m), -min(w for v, w in vals if v == m)))
    return round(tarifa, 2), bool(fds)


def plan_nomina(filas: list[list], viernes: date, registros: list[dict], personas: list[str], hoy: date,
                filas_mes_anterior: list[list] | None = None) -> dict:
    """Qué escribir en el bloque de la semana. No escribe nada: devuelve celdas y avisos."""
    j0 = bloque_de(filas, viernes)
    if j0 is None:
        return {"error": f"No encontré la semana del viernes {viernes:%d/%m} en la pestaña.", "celdas": [],
                "avisos": [], "resumen": []}
    enc_i, ini = bloques(filas)
    previas = [j for j in ini if j < j0]
    prev_idx = {}
    cols_prev_mes = []
    if filas_mes_anterior:
        e2, cols_prev_mes = bloques(filas_mes_anterior)
        if e2 is not None:
            for f in filas_mes_anterior[e2 + 1:]:
                if f and str(f[0]).strip():
                    prev_idx[str(f[0]).strip()] = f
    idx = _por_persona_dia(registros)
    desde = inicio_registro(registros, hoy)
    celdas, avisos, resumen = [], [], []
    for i in range(enc_i + 1, len(filas)):
        fila = list(filas[i]) + [""] * 200
        nombre = str(fila[0]).strip()
        if not nombre:
            continue
        persona = persona_de_renglon(nombre, personas)
        if not persona:
            avisos.append(f"{nombre}: no está en la pestaña Personal (no checa); se deja como está.")
            continue
        tarifa, fds = sueldo_anterior(fila, previas, prev_idx.get(nombre), cols_prev_mes)
        dias_pagados, total = 0, 0.0
        for k in range(7):
            d = viernes + timedelta(days=k)
            j = j0 + k
            actual = str(fila[j]).strip()
            if k in (1, 2):                                   # sábado y domingo: se respeta lo que ya hay
                if actual:
                    continue
                nuevo = tarifa if (fds and tarifa) else "N/A"
                if fds and d > hoy:
                    continue
                celdas.append({"fila": i, "col": j, "persona": persona, "dia": d, "valor": nuevo, "actual": actual,
                               "motivo": "Cobra fin de semana" if fds else "No se trabaja"})
                if fds and tarifa:
                    total += tarifa
                continue
            if d > hoy:
                continue
            regs = idx.get((persona, d.isoformat()), [])
            e = estado_dia(regs, d, hoy, desde)
            est = e["estado"]
            if est in ("", PENDIENTE) or (d == hoy and est == VINO and not e.get("salida") and not e.get("manual")):
                continue                                      # todavía no se sabe
            if est == VINO or est in PAGADOS:
                if not tarifa:
                    avisos.append(f"{persona}: no encontré su sueldo en semanas anteriores; {d:%d/%m} queda vacío.")
                    valor = ""
                else:
                    valor = tarifa
            elif est == "Incapacidad":
                monto = next((numero(r.get("Pago del día")) for r in reversed(regs)
                              if r.get("Origen") == "Oficina" and r.get("Tipo") == "Incapacidad"), None)
                if monto is None:
                    avisos.append(f"{persona}: incapacidad el {d:%d/%m} sin monto; dime cuánto y lo pongo.")
                    valor = ""
                else:
                    valor = monto
            elif est in (REVISAR, SIN_SALIDA):
                avisos.append(f"{persona}: {d:%d/%m} está por revisar ({est.lower()}); queda vacío hasta que lo revises.")
                valor = ""
            else:                                             # Falta, Permiso, Descanso
                valor = ""
            if valor != "":
                dias_pagados += 1
                total += float(valor)
            if str(valor) == actual or (valor == "" and not actual):
                continue
            if actual and _dinero(actual) is not None and valor != "" and abs(_dinero(actual) - float(valor)) < 0.01:
                continue
            celdas.append({"fila": i, "col": j, "persona": persona, "dia": d, "valor": valor, "actual": actual,
                           "motivo": est})
        resumen.append({"persona": persona, "renglon": nombre, "sueldo": tarifa, "dias": dias_pagados,
                        "total": round(total, 2)})
    sin_renglon = [p for p in personas if p not in {r["persona"] for r in resumen}]
    for p in sin_renglon:
        avisos.append(f"{p}: checa en la app pero no tiene renglón en la nómina de ese mes.")
    return {"error": "", "celdas": celdas, "avisos": avisos, "resumen": resumen}


def pestanas_con_anio(viernes: date) -> list[tuple[int, str]]:
    """Igual que pestanas_para, con el año del archivo (Nomina 2026, Nomina 2027…): [(año, "ENERO"), …]."""
    jueves = viernes + timedelta(days=6)
    out = [(jueves.year, MESES_NOMINA[jueves.month - 1])]
    if (viernes.year, MESES_NOMINA[viernes.month - 1]) not in out:
        out.append((viernes.year, MESES_NOMINA[viernes.month - 1]))
    return out


def mes_anterior(anio: int, mes: str) -> tuple[int, str]:
    """(2027, "ENERO") -> (2026, "DICIEMBRE"): el sueldo de la primera semana del año sale del archivo anterior."""
    i = MESES_NOMINA.index(mes)
    return (anio - 1, "DICIEMBRE") if i == 0 else (anio, MESES_NOMINA[i - 1])


def pestanas_para(viernes: date) -> list[str]:
    """La semana va en la pestaña del mes del jueves (día de corte); si no está ahí, en la del viernes."""
    jueves = viernes + timedelta(days=6)
    out = [MESES_NOMINA[jueves.month - 1]]
    if MESES_NOMINA[viernes.month - 1] not in out:
        out.append(MESES_NOMINA[viernes.month - 1])
    return out


# ------------------------------------------------------------------ solicitudes de vacaciones y permisos
# El trabajador las pide desde su link; la oficina las aprueba o rechaza en la pantalla de Asistencia.
# Al aprobar, se marca cada día hábil del periodo (Vacaciones = pagado; Permiso = sin sueldo).

HOJA_SOLICITUDES = "Solicitudes"
COLUMNAS_SOLICITUDES = ["ID", "Registrado", "Persona", "Tipo", "Desde", "Hasta", "Días", "Motivo", "Estado",
                        "Resolvió", "Fecha resolución", "Nota oficina"]
TIPOS_SOLICITUD = ["Vacaciones", "Permiso"]
PENDIENTE_SOL, APROBADA, RECHAZADA = "Pendiente", "Aprobada", "Rechazada"


def dias_habiles(desde: date, hasta: date) -> list[date]:
    if hasta < desde:
        desde, hasta = hasta, desde
    return [desde + timedelta(days=i) for i in range((hasta - desde).days + 1)
            if es_laboral(desde + timedelta(days=i))]


def nueva_solicitud(persona: str, tipo: str, desde: date, hasta: date, motivo: str) -> dict:
    return {"Persona": persona, "Tipo": tipo, "Desde": desde.isoformat(), "Hasta": hasta.isoformat(),
            "Días": len(dias_habiles(desde, hasta)), "Motivo": motivo.strip(), "Estado": PENDIENTE_SOL}


def marcas_de_solicitud(sol: dict, quien: str) -> list[dict]:
    desde, hasta = date.fromisoformat(str(sol["Desde"])), date.fromisoformat(str(sol["Hasta"]))
    return [registro_manual(sol["Persona"], d, sol["Tipo"], quien, f"Solicitud {sol.get('ID', '')} aprobada")
            for d in dias_habiles(desde, hasta)]


def solicitudes_de(solicitudes: list[dict], persona: str | None = None, estado: str | None = None) -> list[dict]:
    out = [s for s in solicitudes if (persona is None or str(s.get("Persona", "")).strip() == persona)
           and (estado is None or s.get("Estado") == estado)]
    return sorted(out, key=lambda s: str(s.get("Registrado", "")), reverse=True)
