"""
Candados del registro de pagos (dic-2026). Se usan en TODAS las puertas por donde entra un pago:
link de la coordinadora, ficha de la oficina, Cobranza y banco (automático o "es de este").

1. Duplicados: no se guarda si el servicio ya está liquidado, si ya hay un pago igual (±$1, no rechazado)
   o si el pago nuevo pasa el saldo. Aviso (no bloqueo) si el mismo cliente tiene un pago igual en otro
   evento en los últimos 15 días. Solo contacto@ autoriza la excepción, con motivo.
2. Anticipo una sola vez: un pago igual (±$1) al anticipo del calendario se guarda como
   "Anticipo confirmado" y no se suma. Se reconoce por el ID del evento (funciona aunque cambie la fecha).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

import calculos

TOLERANCIA = 1.0
DIAS_OTRO_EVENTO = 15
AUTORIZA = "contacto@cleantox.mx"


def _num(v) -> float:
    try:
        return float(str(v).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _cliente(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"^\s*(ent|lav|rec|pul|vap|post|pre|tap|limp?|san)\w*\s+", "", t)
    ruido = {"de", "del", "la", "las", "los", "y"}
    return " ".join([w for w in re.sub(r"[^a-z ]", " ", t).split() if len(w) > 2 and w not in ruido][:2])


def _fecha(p: dict) -> date | None:
    for k in ("Registrado", "Fecha registro", "Fecha servicio"):
        try:
            return date.fromisoformat(str(p.get(k) or "")[:10])
        except ValueError:
            continue
    return None


def puede_autorizar(usuario: str) -> bool:
    return str(usuario or "").strip().lower() == AUTORIZA


def anticipo_ya_confirmado(event_id: str, pagos_evento: list[dict]) -> bool:
    return any(p.get("Estado") == calculos.ANTICIPO_CONFIRMADO for p in pagos_evento
               if p.get("Event ID", event_id) == event_id)


def es_anticipo(s, monto: float, pagos_evento: list[dict]) -> bool:
    """El pago es el anticipo que ya trae el calendario (y todavía no se había confirmado)."""
    ant = float(getattr(s, "anticipo", 0) or 0)
    if not ant or abs(ant - monto) > TOLERANCIA:
        return False
    if anticipo_ya_confirmado(s.event_id, pagos_evento):
        return False
    # si alguien ya lo había registrado como pago normal, tampoco es "nuevo anticipo": es duplicado
    return not any(abs(_num(p.get("Monto")) - monto) <= TOLERANCIA for p in pagos_evento
                   if p.get("Estado") != "Rechazado")


def revisar(s, monto: float, metodo: str, pagos_evento: list[dict], pagos_todos: list[dict],
            ec: dict, hoy: date) -> dict:
    """
    No escribe nada. Devuelve:
      anticipo: True si debe guardarse como 'Anticipo confirmado' (no suma)
      bloqueo:  texto si NO se debe guardar (salvo excepción de contacto@)
      existente: el pago que ya está (para mostrarlo)
      avisos:   textos que no bloquean
    """
    out = {"anticipo": False, "bloqueo": None, "existente": None, "avisos": []}
    vivos = [p for p in pagos_evento if p.get("Estado") != "Rechazado"]
    if es_anticipo(s, monto, vivos):
        out["anticipo"] = True
        return out
    igual = next((p for p in vivos if abs(_num(p.get("Monto")) - monto) <= TOLERANCIA), None)
    if igual is None and getattr(s, "anticipo", 0) and abs(float(s.anticipo) - monto) <= TOLERANCIA:
        igual = {"ID": "anticipo del calendario", "Monto": s.anticipo, "Método": s.anticipo_metodo or "—",
                 "Estado": "ya anotado en el calendario", "Registró": "ventas"}
    if ec.get("liquidado"):
        out["bloqueo"] = "Este servicio ya está liquidado."
        out["existente"] = igual or (vivos[-1] if vivos else None)
    elif igual is not None:
        out["bloqueo"] = "Ya hay un pago igual registrado en este servicio."
        out["existente"] = igual
    elif ec.get("pendiente") is not None:
        nuevo = calculos.abono(monto, metodo)
        espera = ec.get("por_confirmar", 0) or 0
        if nuevo > (ec["pendiente"] - espera) + TOLERANCIA:
            out["bloqueo"] = ("El pago pasa lo que falta por cobrar"
                              + (" (contando lo que está por confirmar)" if espera else "") + ".")
            out["existente"] = vivos[-1] if vivos else None
    # aviso: mismo cliente, mismo monto, otro evento, últimos 15 días
    quien = _cliente(getattr(s, "cliente", "") or "")
    for p in pagos_todos:
        if (p.get("Event ID") == s.event_id or p.get("Estado") == "Rechazado"
                or abs(_num(p.get("Monto")) - monto) > TOLERANCIA or not quien
                or _cliente(p.get("Cliente", "")) != quien):
            continue
        f = _fecha(p)
        if f and hoy - timedelta(days=DIAS_OTRO_EVENTO) <= f <= hoy + timedelta(days=1):
            out["avisos"].append(f"{p.get('Cliente')} ya tiene un pago de ${_num(p.get('Monto')):,.2f} en otro servicio "
                                 f"({p.get('Fecha servicio')}, folio {p.get('ID')}, {p.get('Estado')}). "
                                 f"Revisa que no sea el mismo.")
    return out


def describir(p: dict | None) -> str:
    if not p:
        return ""
    return (f"${_num(p.get('Monto')):,.2f} · {p.get('Método', '')} · {p.get('Estado', '')} · "
            f"registró {p.get('Registró', p.get('Registrado', ''))} · folio {p.get('ID', '')}")


# ------------------------------------------------------------------ transferencias sin depósito

def dias_habiles_entre(a: date, b: date) -> int:
    """Días hábiles (lun-vie) que pasaron de a a b (sin contar a)."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def transferencias_atrasadas(pagos: list[dict], hoy: date, dias: int = 2) -> list[dict]:
    out = []
    for p in pagos:
        if p.get("Método") != "Transferencia" or not calculos.por_confirmar(p):
            continue
        f = _fecha(p)
        if f and dias_habiles_entre(f, hoy) >= dias:
            out.append(p)
    return out


# ------------------------------------------------------------------ Clip: depósitos que juntan varios clientes

def combinaciones_clip(deposito: float, pendientes: list[dict], tolerancia: float = TOLERANCIA,
                       maximo: int = 6) -> list[list[dict]]:
    """Grupos de pagos Clip pendientes cuya suma de netos da el depósito (±tolerancia). Hasta 'maximo' pagos."""
    from itertools import combinations
    items = [(p, _num(p.get("Neto Clip")) or calculos.neto_clip(_num(p.get("Monto")))) for p in pendientes]
    sols = []
    for k in range(1, min(maximo, len(items)) + 1):
        for combo in combinations(items, k):
            if abs(sum(n for _, n in combo) - deposito) <= tolerancia:
                sols.append([p for p, _ in combo])
                if len(sols) > 1:
                    return sols
    return sols


def repartir_ok(total: float, partes: list[float]) -> bool:
    return abs(round(sum(partes), 2) - round(total, 2)) <= 0.01 and all(x > 0 for x in partes)
