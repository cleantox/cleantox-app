"""Links firmados para coordinadoras: un link por servicio, vence al terminar el día del servicio."""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import date, datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Mexico_City")


def _firma(secreto: str, event_id: str, fecha: str) -> str:
    mac = hmac.new(secreto.encode(), f"{event_id}|{fecha}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode()[:24]


def crear_link(app_url: str, secreto: str, event_id: str, fecha: date) -> str:
    f = fecha.isoformat()
    q = urlencode({"s": event_id, "d": f, "k": _firma(secreto, event_id, f)})
    return f"{app_url.rstrip('/')}/?{q}"


def verificar(secreto: str, event_id: str, fecha: str, firma: str) -> tuple[bool, str]:
    if not (event_id and fecha and firma):
        return False, "Link incompleto."
    if not hmac.compare_digest(_firma(secreto, event_id, fecha), firma):
        return False, "Este link no es válido."
    try:
        dia = date.fromisoformat(fecha)
    except ValueError:
        return False, "Este link no es válido."
    if datetime.now(TZ).date() > dia:
        return False, "Este link ya venció. Pide uno nuevo a la oficina."
    return True, ""


# ---------------- comprobante para el cliente (no vence)

def crear_link_comprobante(app_url: str, secreto: str, event_id: str) -> str:
    q = urlencode({"c": event_id, "k": _firma(secreto, "comprobante", event_id)})
    return f"{app_url.rstrip('/')}/?{q}"


def verificar_comprobante(secreto: str, event_id: str, firma: str) -> bool:
    return bool(event_id and firma) and hmac.compare_digest(_firma(secreto, "comprobante", event_id), firma)


# ---------------- link personal para registrar gastos (choferes / personal). No vence:
# deja de servir en cuanto la persona se marca como inactiva en la pestaña Personal.
# El link solo lleva un código (sin el nombre) para que WhatsApp no lo corte por acentos o espacios.

def codigo_gastos(secreto: str, persona: str) -> str:
    return _firma(secreto, "gastos", persona.strip())[:16].replace("-", "x").replace("_", "y")


def crear_link_gastos(app_url: str, secreto: str, persona: str) -> str:
    return f"{app_url.rstrip('/')}/?g={codigo_gastos(secreto, persona)}"


def persona_de_codigo(secreto: str, codigo: str, personas: list[str]) -> str | None:
    codigo = (codigo or "").strip()
    for p in personas:
        if codigo and hmac.compare_digest(codigo_gastos(secreto, p), codigo):
            return p
    return None


# ---------------- link personal para checar entrada y salida (asistencia). No vence:
# deja de servir en cuanto la persona se marca como inactiva en la pestaña Personal.

def codigo_asistencia(secreto: str, persona: str) -> str:
    return _firma(secreto, "asistencia", persona.strip())[:16].replace("-", "x").replace("_", "y")


def crear_link_asistencia(app_url: str, secreto: str, persona: str) -> str:
    return f"{app_url.rstrip('/')}/?a={codigo_asistencia(secreto, persona)}"


def persona_de_codigo_asistencia(secreto: str, codigo: str, personas: list[str]) -> str | None:
    codigo = (codigo or "").strip()
    for p in personas:
        if codigo and hmac.compare_digest(codigo_asistencia(secreto, p), codigo):
            return p
    return None
