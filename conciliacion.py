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
METODOS_BANCO = {"Transferencia", "Terminal"}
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
            and p.get("Estado") not in ("Confirmado", "Rechazado") and _num(p.get("Monto")) > 0]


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


def conciliar(gg, sheet_id: str) -> int:
    """Confirma en la hoja los pares seguros. Devuelve cuántos pagos confirmó."""
    if HOJA_MOV not in gg.pestanas(sheet_id):
        return 0
    pagos = gg.leer_pagos(sheet_id)
    movs = gg.leer_tabla(sheet_id, HOJA_MOV)
    pares = emparejar(pagos, movs)
    for p, m in pares:
        gg.cambiar_estado(sheet_id, p["_fila"], "Confirmado", QUIEN)
        gg.actualizar(sheet_id, HOJA_MOV, m["_fila"], {
            COL_CLIENTE: f"{p.get('Cliente', '')} · {p.get('Fecha servicio', '')} · pago {p.get('ID', '')}",
            "Estado": "Conciliado"})
    return len(pares)
