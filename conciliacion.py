"""
Conciliación BanBajío ↔ pagos por transferencia (sin pantalla; la usan la app y tareas.py).

- Lee la pestaña "Movimientos" (la llena el Apps Script LectorBanBajio con los avisos del banco).
- Para cada pago de la app por Transferencia/Terminal que no esté confirmado ni rechazado,
  busca un depósito con el MISMO monto (±$1) entre 7 días antes y 5 días después de que se registró.
- Solo confirma solo ("BanBajío automático") si el nombre del cliente aparece en quién depositó o en el
  concepto. Si el monto coincide pero el nombre no, queda como "posible" para que la oficina lo revise
  (hay montos muy comunes, como $1,682 de un tapete, y otra persona puede pagar por el cliente).
- Un depósito se usa una sola vez.
- Pagos por transferencia sin depósito después de 48 h = "no ha llegado" (aviso en rojo en la app).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta

HOJA_MOV = "Movimientos"
QUIEN = "BanBajío automático"
METODOS_BANCO = {"Transferencia"}          # Clip/Terminal se concilia aparte (depósitos de PAYCLIP con netos)
ESPERA = timedelta(hours=48)

COL_CONTRA = "Contraparte (quién paga / a quién se paga)"
COL_CLIENTE = "Servicio / cliente"
COL_ID = "ID correo"


def _num(v) -> float:
    try:
        return float(str(v).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _txt(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", " ", t)


def _palabras(nombre: str) -> set[str]:
    ruido = {"de", "del", "la", "las", "los", "y", "por", "instagram", "pago", "servicio", "limpieza"}
    return {w for w in _txt(nombre).split() if len(w) > 3 and w not in ruido}


def _fecha_mov(v) -> date | None:
    s = str(v or "").strip().lower()
    meses = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
             "sep": 9, "oct": 10, "nov": 11, "dic": 12, "jan": 1, "apr": 4, "aug": 8, "dec": 12}
    m = re.match(r"(\d{1,2})[-/ ]([a-z]{3})[a-z]*[-/ ](\d{4})", s)
    if m and m.group(2) in meses:
        return date(int(m.group(3)), meses[m.group(2)], int(m.group(1)))
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            pass
    return None


def _fecha_pago(p: dict) -> date | None:
    for k in ("Registrado", "Fecha registro", "Fecha servicio"):
        v = str(p.get(k) or "")[:10]
        try:
            return date.fromisoformat(v)
        except ValueError:
            continue
    return None


def pagos_banco_pendientes(pagos: list[dict]) -> list[dict]:
    return [p for p in pagos if p.get("Método") in METODOS_BANCO
            and p.get("Estado") not in ("Confirmado", "Rechazado", "Anticipo confirmado") and _num(p.get("Monto")) > 0]


def emparejar(pagos: list[dict], movimientos: list[dict]) -> list[tuple[dict, dict]]:
    """Devuelve [(pago, movimiento)] seguros. No escribe nada."""
    libres = [m for m in movimientos if m.get("Tipo") == "Abono"
              and not str(m.get(COL_CLIENTE) or "").strip() and m.get("Estado") != "Conciliado"]
    usados: set[str] = set()
    pares = []
    for p in sorted(pagos_banco_pendientes(pagos), key=lambda p: str(p.get("Registrado"))):
        monto, cuando = _num(p.get("Monto")), _fecha_pago(p)
        if not cuando:
            continue
        candidatos = []
        for m in libres:
            mid = str(m.get(COL_ID) or m.get("_fila"))
            f = _fecha_mov(m.get("Fecha"))
            if mid in usados or f is None or abs(_num(m.get("Importe")) - monto) > 1:
                continue
            if not (cuando - timedelta(days=7) <= f <= cuando + timedelta(days=5)):
                continue
            texto = _txt(f"{m.get(COL_CONTRA, '')} {m.get('Concepto', '')}")
            pegado = texto.replace(" ", "")          # BanBajío a veces junta el nombre: JUANCARLOSGARCIA
            nombre_ok = any(w in pegado for w in _palabras(p.get("Cliente", "")))
            candidatos.append((nombre_ok, m, mid))
        con_nombre = [c for c in candidatos if c[0]]
        if len(con_nombre) == 1:
            usados.add(con_nombre[0][2])
            pares.append((p, con_nombre[0][1]))
    return pares


def posibles(pagos: list[dict], movimientos: list[dict]) -> dict[str, list[dict]]:
    """Pago (ID) -> depósitos con el mismo monto y fecha cercana pero otro nombre (para revisar a mano)."""
    seguros = {p.get("ID") for p, _ in emparejar(pagos, movimientos)}
    out: dict[str, list[dict]] = {}
    for p in pagos_banco_pendientes(pagos):
        if p.get("ID") in seguros or not _fecha_pago(p):
            continue
        cuando = _fecha_pago(p)
        for m in movimientos:
            f = _fecha_mov(m.get("Fecha"))
            if (m.get("Tipo") == "Abono" and m.get("Estado") != "Conciliado" and f
                    and abs(_num(m.get("Importe")) - _num(p.get("Monto"))) <= 1
                    and cuando - timedelta(days=7) <= f <= cuando + timedelta(days=5)):
                out.setdefault(p.get("ID"), []).append(m)
    return out


def sin_llegar(pagos: list[dict], ahora: datetime) -> list[dict]:
    """Transferencias reportadas hace más de 48 h que siguen sin confirmarse."""
    out = []
    for p in pagos_banco_pendientes(pagos):
        try:
            reg = datetime.strptime(str(p.get("Registrado"))[:16], "%Y-%m-%d %H:%M").replace(tzinfo=ahora.tzinfo)
        except ValueError:
            continue
        if ahora - reg > ESPERA:
            out.append(p)
    return out


def conciliar(gg, sheet_id: str, servicios: list | None = None, hoy: date | None = None) -> int:
    """1) Confirma pagos que reportaron las coordinadoras. 2) Si se pasan servicios, registra los
    depósitos que llegaron directo al banco a nombre del cliente. Devuelve cuántos movimientos ligó."""
    if HOJA_MOV not in gg.pestanas(sheet_id):
        return 0
    n = _confirmar_reportados(gg, sheet_id)
    n += conciliar_clip(gg, sheet_id)
    if servicios:
        n += aplicar_depositos(gg, sheet_id, servicios, hoy or date.today())
    return n


def _confirmar_reportados(gg, sheet_id: str) -> int:
    pagos = gg.leer_pagos(sheet_id)
    movs = gg.leer_tabla(sheet_id, HOJA_MOV)
    pares = emparejar(pagos, movs)
    for p, m in pares:
        gg.cambiar_estado(sheet_id, p["_fila"], "Confirmado", QUIEN)
        gg.actualizar(sheet_id, HOJA_MOV, m["_fila"], {
            COL_CLIENTE: f"{p.get('Cliente', '')} · {p.get('Fecha servicio', '')} · pago {p.get('ID', '')}",
            "Estado": "Conciliado"})
    return len(pares)


# =============================================================================================
# Depósitos que llegan directo al banco (el cliente transfirió y la coordinadora no registró nada)

DIAS_ATRAS = 10      # un depósito puede ser de un servicio de hasta 10 días antes…
DIAS_ADELANTE = 30   # …o un anticipo de un servicio de hasta 30 días después
NO_ES_COBRO = "No es cobro de cliente"


def coincide_nombre(cliente: str, texto: str) -> bool:
    """El nombre del cliente aparece en quién depositó / concepto. Con 2+ palabras pide 2 coincidencias."""
    pegado = _txt(texto).replace(" ", "")
    ws = _palabras(cliente)
    hits = [w for w in ws if w in pegado]
    return bool(ws) and len(hits) >= (2 if len(ws) >= 2 else 1)


def depositos_libres(movimientos: list[dict], hoy: date, dias: int = 20) -> list[dict]:
    out = []
    for m in movimientos:
        f = _fecha_mov(m.get("Fecha"))
        if (m.get("Tipo") == "Abono" and m.get("Estado") not in ("Conciliado", NO_ES_COBRO)
                and not str(m.get(COL_CLIENTE) or "").strip() and f and f >= hoy - timedelta(days=dias)
                and _num(m.get("Importe")) > 0):
            out.append(m)
    return out


def _fecha_s(s) -> date | None:
    return s.inicio.date() if getattr(s, "inicio", None) else None


def candidatos(m: dict, servicios: list, pendiente_de) -> tuple[list, list]:
    """(por nombre, por monto) — servicios en la ventana de fechas que podrían ser de este depósito."""
    f = _fecha_mov(m.get("Fecha"))
    texto = f"{m.get(COL_CONTRA, '')} {m.get('Concepto', '')}"
    monto = _num(m.get("Importe"))
    en_ventana = [s for s in servicios if _fecha_s(s)
                  and f - timedelta(days=DIAS_ATRAS) <= _fecha_s(s) <= f + timedelta(days=DIAS_ADELANTE)]
    por_nombre = [s for s in en_ventana if coincide_nombre(s.cliente or "", texto)]
    import calculos
    por_monto = []
    for s in en_ventana:
        p = pendiente_de(s)
        if p and abs(calculos.cobrar(p, "Transferencia") - monto) <= 1:
            por_monto.append(s)
    return por_nombre, por_monto


def es_el_anticipo(s, monto: float, pagos_s: list[dict], anticipo_ya_ligado: bool = False) -> bool:
    """El depósito es el anticipo que ya está anotado en el calendario (no hay que sumarlo otra vez).
    Antes exigía que el servicio no tuviera pagos; pero si el coordinador ya reportó la liquidación,
    el depósito del anticipo se sumaba como pago nuevo (doble). Ahora basta con que el monto sea el del
    anticipo, que ningún pago de la app tenga ese mismo monto y que no se haya ligado ya otro depósito
    como anticipo de este servicio."""
    if not s.anticipo or abs(float(s.anticipo) - monto) > 1 or anticipo_ya_ligado:
        return False
    return not any(abs(_num(p.get("Monto", p.get("Monto liquidación"))) - monto) <= 1 for p in pagos_s)


def aplicar_depositos(gg, sheet_id: str, servicios: list, hoy: date) -> int:
    """Liga depósitos de BanBajío a servicios por NOMBRE y registra el pago como Confirmado."""
    import calculos
    if HOJA_MOV not in gg.pestanas(sheet_id):
        return 0
    movs = gg.leer_tabla(sheet_id, HOJA_MOV)
    pagos = gg.leer_pagos(sheet_id)
    extras = gg.leer_tabla(sheet_id, "Extras servicio")

    def pagos_de(s):
        return [p for p in pagos if p.get("Event ID") == s.event_id and p.get("Estado") != "Rechazado"]

    import candados
    ligados = {str(m.get(COL_CLIENTE, "")) for m in movs if "· anticipo" in str(m.get(COL_CLIENTE, ""))}

    def ant_ligado(s):
        """El anticipo ya se confirmó: por ID del evento (renglón 'Anticipo confirmado' en Pagos) o, en los
        viejos, por la etiqueta 'cliente · fecha · anticipo' del depósito."""
        if candados.anticipo_ya_confirmado(s.event_id, pagos_de(s)):
            return True
        if not _fecha_s(s):
            return False
        f = _fecha_s(s).isoformat()
        return any(x.startswith(f"{s.cliente} · {f} · anticipo") for x in ligados)

    def ec_de(s):
        return calculos.estado_cuenta(s, pagos_de(s), [e for e in extras if e.get("Event ID") == s.event_id])

    def pendiente_de(s):
        ec = ec_de(s)
        return None if ec["nada_hoy"] else ec["pendiente"]

    def es_ant(s, monto):
        return (bool(s.anticipo) and abs(float(s.anticipo) - monto) <= 1 and not ant_ligado(s)
                and not any(abs(_num(p.get("Monto")) - monto) <= 1 for p in pagos_de(s)))

    n = 0
    for m in depositos_libres(movs, hoy):
        monto = _num(m.get("Importe"))
        por_nombre, _ = candidatos(m, servicios, pendiente_de)
        con_saldo = [s for s in por_nombre if (pendiente_de(s) or 0) > 0 or es_ant(s, monto)]
        if len(con_saldo) > 1:     # varios servicios del mismo cliente: el que cuadre con el monto
            exactos = [s for s in con_saldo if abs(calculos.cobrar(pendiente_de(s) or 0, "Transferencia") - monto) <= 1
                       or es_ant(s, monto)]
            con_saldo = exactos if len(exactos) == 1 else []
        if len(con_saldo) != 1:
            continue
        s = con_saldo[0]
        f = _fecha_s(s).isoformat()
        r = candados.revisar(s, monto, "Transferencia", pagos_de(s), pagos, ec_de(s), hoy)
        if ant_ligado(s) and abs(float(s.anticipo or 0) - monto) <= 1:
            r = {**r, "anticipo": False, "bloqueo": r["bloqueo"] or "El anticipo ya estaba confirmado."}
        if r["anticipo"]:
            pid = gg.agregar_pago(sheet_id, fecha_servicio=f, event_id=s.event_id, cliente=s.cliente,
                                  monto=monto, metodo="Transferencia", referencia=str(m.get("Clave de rastreo", "")),
                                  registro=QUIEN, estado="Anticipo confirmado",
                                  notas=f"Es el anticipo del calendario; no se suma. Depósito {m.get('Fecha')} de "
                                        f"{m.get(COL_CONTRA, '')}")
            pagos.append({"Event ID": s.event_id, "Monto": monto, "Método": "Transferencia",
                          "Estado": "Anticipo confirmado", "ID": pid})
            etiqueta = f"{s.cliente} · {f} · anticipo (ya estaba en el calendario) · {pid}"
            gg.actualizar(sheet_id, HOJA_MOV, m["_fila"], {COL_CLIENTE: etiqueta, "Estado": "Conciliado"})
            ligados.add(etiqueta)
            n += 1
            continue
        if r["bloqueo"] or r["avisos"]:
            # no se guarda solo: se queda en "Depósitos sin identificar" para que la oficina decida
            motivo = r["bloqueo"] or "mismo monto en otro servicio del cliente"
            if f"Candado: {motivo}" not in str(m.get("Notas", "")):
                gg.actualizar(sheet_id, HOJA_MOV, m["_fila"], {"Notas": f"Candado: {motivo} ({s.cliente} {f})"})
            continue
        pid = gg.agregar_pago(sheet_id, fecha_servicio=f, event_id=s.event_id, cliente=s.cliente,
                              monto=monto, metodo="Transferencia", referencia=str(m.get("Clave de rastreo", "")),
                              registro=QUIEN, estado="Confirmado",
                              notas=f"Depósito BanBajío {m.get('Fecha')} de {m.get(COL_CONTRA, '')}",
                              anticipo=0.0 if pagos_de(s) else float(s.anticipo or 0))
        pagos.append({"Event ID": s.event_id, "Monto": monto, "Método": "Transferencia", "Estado": "Confirmado",
                      "ID": pid, "Cliente": s.cliente, "Fecha servicio": f})
        gg.actualizar(sheet_id, HOJA_MOV, m["_fila"], {
            COL_CLIENTE: f"{s.cliente} · {f} · pago {pid}", "Estado": "Conciliado"})
        n += 1
    return n


# =============================================================================================
# Clip: un depósito de PAYCLIP junta varios cobros con tarjeta y llega ya sin la comisión.

def es_clip(m: dict) -> bool:
    return "clip" in _txt(f"{m.get(COL_CONTRA, '')} {m.get('Concepto', '')}")


def conciliar_clip(gg, sheet_id: str, dias: int = 5) -> int:
    """Confirma pagos Clip pendientes cuando la suma de sus netos (±$1) da exactamente un depósito de PAYCLIP.
    Si hay más de una combinación posible, no adivina: se queda para la oficina."""
    import calculos
    import candados
    if HOJA_MOV not in gg.pestanas(sheet_id):
        return 0
    movs = gg.leer_tabla(sheet_id, HOJA_MOV)
    pagos = gg.leer_pagos(sheet_id)
    pend = [p for p in pagos if p.get("Método") in calculos.TARJETA and calculos.por_confirmar(p)]
    n = 0
    for m in movs:
        if m.get("Tipo") != "Abono" or m.get("Estado") == "Conciliado" or str(m.get(COL_CLIENTE) or "").strip() \
                or not es_clip(m):
            continue
        f = _fecha_mov(m.get("Fecha"))
        if not f:
            continue
        ventana = [p for p in pend if _fecha_pago(p) and f - timedelta(days=dias) <= _fecha_pago(p) <= f]
        sols = candados.combinaciones_clip(_num(m.get("Importe")), ventana)
        if len(sols) != 1:
            continue
        ids = []
        deposito = _num(m.get("Importe"))
        for p in sols[0]:
            gg.cambiar_estado(sheet_id, p["_fila"], "Confirmado", QUIEN)
            if len(sols[0]) == 1:                     # un solo cobro: su neto real es el depósito
                gg.actualizar(sheet_id, "Pagos", p["_fila"], {"Neto Clip": round(deposito, 2)})
            ids.append(str(p.get("ID")))
            pend.remove(p)
        gg.actualizar(sheet_id, HOJA_MOV, m["_fila"], {COL_CLIENTE: f"Clip · pagos {', '.join(ids)}",
                                                      "Estado": "Conciliado"})
        n += 1
    return n
