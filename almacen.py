"""
Conexión con la app de almacén de Mitzi (Cloudflare Workers + D1).

El contrato está en el doc "Conexión app de servicios ↔ app de almacén (API)":
    PUT  /api/v1/servicios/{fecha}        servicios del día (esta app -> almacén)
    GET  /api/v1/salidas                  salidas / devoluciones / merma de insumos, con costo sin IVA
    GET  /api/v1/compras                  compras pagadas o canceladas
    GET  /api/v1/maquinas                 catálogo de máquinas y su mantenimiento
    GET  /api/v1/maquinas/movimientos     quién se llevó cada máquina y a qué servicio
    GET  /api/v1/ping                     prueba de conexión

Configuración (en los secretos de Streamlit y en STREAMLIT_SECRETS de GitHub, NUNCA en el código):
    ALMACEN_API_URL = "https://cleantox-inventario.mit-gaitan.workers.dev/api/v1"
    ALMACEN_API_KEY = "<la clave que da Mitzi>"
Sin clave, todo esto se apaga solo y la app sigue funcionando igual.

Privacidad: a almacén solo se manda nombre del cliente, tipo, m², baños, piezas y equipo.
Nunca teléfono, correo, dirección ni precios.
"""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

URL_APP = "https://cleantox-inventario.mit-gaitan.workers.dev/"
URL_API = URL_APP + "api/v1"
NOTA_COMPRA = "Compra almacén"          # marca en Notas del gasto: "Compra almacén OC-0042"
METODO_GASTO = {"efectivo": "Efectivo", "transferencia": "Transferencia", "tarjeta": "Tarjeta de la empresa"}


class ErrorAlmacen(Exception):
    pass


class Almacen:
    def __init__(self, url: str, clave: str, timeout: float = 15):
        self.url = (url or URL_API).rstrip("/")
        self.clave = clave or ""
        self.timeout = timeout

    @property
    def activo(self) -> bool:
        return bool(self.clave)

    def _pedir(self, metodo: str, ruta: str, params: dict | None = None, cuerpo: dict | None = None) -> dict:
        if not self.activo:
            raise ErrorAlmacen("Falta ALMACEN_API_KEY en los secretos.")
        url = self.url + ruta + ("?" + urllib.parse.urlencode(params) if params else "")
        datos = json.dumps(cuerpo, ensure_ascii=False).encode() if cuerpo is not None else None
        req = urllib.request.Request(url, data=datos, method=metodo, headers={
            "Authorization": f"Bearer {self.clave}", "Accept": "application/json",
            **({"Content-Type": "application/json; charset=utf-8"} if datos else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                txt = r.read().decode() or "{}"
        except urllib.error.HTTPError as e:
            detalle = ""
            try:
                detalle = json.loads(e.read().decode()).get("error", "")
            except Exception:
                pass
            if e.code == 401:
                raise ErrorAlmacen("La clave de almacén no es válida (401).") from None
            raise ErrorAlmacen(f"Almacén respondió {e.code}{': ' + detalle if detalle else ''}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise ErrorAlmacen(f"No se pudo conectar con almacén ({type(e).__name__}).") from None
        try:
            return json.loads(txt)
        except ValueError:
            raise ErrorAlmacen("Almacén no respondió JSON.") from None

    # --- llamadas
    def ping(self) -> dict:
        return self._pedir("GET", "/ping")

    def enviar_dia(self, fecha: date, servicios: list[dict]) -> dict:
        cuerpo = {"fecha": fecha.isoformat(), "enviado": datetime.now().astimezone().isoformat(timespec="seconds"),
                  "servicios": servicios}
        return self._pedir("PUT", f"/servicios/{fecha.isoformat()}", cuerpo=cuerpo)

    def _rango(self, ruta: str, clave: str, desde: date, hasta: date) -> list[dict]:
        filas, d = [], desde
        while d <= hasta:                                   # el contrato limita a 92 días por consulta
            h = min(hasta, d + timedelta(days=91))
            filas += self._pedir("GET", ruta, {"desde": d.isoformat(), "hasta": h.isoformat()}).get(clave, [])
            d = h + timedelta(days=1)
        return filas

    def salidas(self, desde: date, hasta: date) -> list[dict]:
        return self._rango("/salidas", "movimientos", desde, hasta)

    def compras(self, desde: date, hasta: date) -> list[dict]:
        return self._rango("/compras", "compras", desde, hasta)

    def maquinas(self) -> list[dict]:
        return self._pedir("GET", "/maquinas").get("maquinas", [])

    def movimientos_maquinas(self, desde: date, hasta: date) -> list[dict]:
        return self._rango("/maquinas/movimientos", "movimientos", desde, hasta)


def desde_config(get) -> Almacen:
    """`get(nombre, default)` lee los secretos (st.secrets o el TOML de GitHub)."""
    return Almacen(get("ALMACEN_API_URL", URL_API), get("ALMACEN_API_KEY", ""))


# ------------------------------------------------------------------ servicios -> almacén

def _piezas(s) -> list[str]:
    """Para lavados: las piezas del evento ('Sillón L', '2 Puff'), sin precios."""
    if "LAV" not in " ".join(getattr(s, "codigos", []) or []).upper() and "LAV" not in str(s.tipo_servicio).upper():
        return []
    out = []
    for c in getattr(s, "conceptos", []) or []:
        if getattr(c, "monto_unitario", None) is None:     # solo piezas cotizadas (nunca direcciones ni notas)
            continue
        if re.search(r"(?i)calle|col\.|colonia|depto|interior|torre|piso|c\.?p\.?|@|\+?\d{8,}", c.texto):
            continue
        t = re.sub(r"\$\s*[\d,]+(?:\.\d+)?", "", c.texto)
        t = re.sub(r"(?i)\b(m[aá]s\s+iva|c/u|sub\s*total|total|anticipo|pendiente|restan)\b.*", "", t).strip(" :-·")
        t = re.sub(r"(?i)\+?\s*iva\b", "", t).strip(" :-·.+")
        if re.search(r"[A-Za-zÁÉÍÓÚáéíóúñÑ]{3,}", t) and len(t) <= 60:
            out.append(t)
    return out[:20]


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def servicio_para_almacen(s, asignacion: dict | None, hora: str, tipo: str) -> dict:
    a = asignacion or {}
    equipo = [x.strip() for x in str(a.get("Personal", "")).split(",") if x.strip()]
    metros, banos = _num(getattr(s, "metros", "")), _num(getattr(s, "banos", ""))
    return {
        "id": s.event_id,
        "hora": hora,
        "tipo": tipo,
        "cliente": s.cliente,
        "metros": metros,
        "banos": int(banos) if banos is not None else None,
        "piezas": _piezas(s),
        "personas": len(equipo) or None,
        "equipo": equipo,
        "coordinadora": equipo[0] if equipo else "",
        "camioneta": str(a.get("Camioneta", "") or ""),
        "chofer": str(a.get("Chofer", "") or ""),
    }


def enviar_dias(alm: Almacen, servicios: list, asignaciones: list[dict], dias: list[date], tz) -> int:
    """Manda a almacén la lista completa de cada día (reemplaza la anterior: lo cancelado desaparece)."""
    por_id = {a.get("Event ID"): a for a in asignaciones}
    n = 0
    for d in dias:
        del_dia = [s for s in servicios if s.inicio and s.inicio.astimezone(tz).date() == d]
        lista = [servicio_para_almacen(s, por_id.get(s.event_id), s.inicio.astimezone(tz).strftime("%H:%M"),
                                       (getattr(s, "codigos", None) or [s.tipo_servicio])[0])
                 for s in sorted(del_dia, key=lambda x: x.inicio)]
        alm.enviar_dia(d, lista)
        n += len(lista)
    return n


# ------------------------------------------------------------------ insumos: costo por servicio

def costo_por_servicio(movs: list[dict]) -> dict[str, float]:
    """Salidas − devoluciones por servicio (la merma no se carga a ningún servicio)."""
    out: dict[str, float] = {}
    for m in movs:
        sid = m.get("servicio_id")
        if not sid:
            continue
        costo = float(m.get("costo_total") or 0) or float(m.get("costo_unitario") or 0) * float(m.get("cantidad") or 0)
        tipo = str(m.get("tipo", "")).lower()
        if tipo == "salida":
            out[sid] = out.get(sid, 0) + costo
        elif tipo == "devolucion":
            out[sid] = out.get(sid, 0) - costo
    return {k: round(v, 2) for k, v in out.items()}


def resumen_insumos(movs: list[dict], tipo_de: dict[str, str]) -> dict:
    """Total del mes, merma y costo promedio por tipo de servicio (solo servicios con salidas)."""
    por = costo_por_servicio(movs)
    merma = sum(float(m.get("costo_total") or 0) for m in movs if str(m.get("tipo", "")).lower() == "merma")
    sin_servicio = sum(float(m.get("costo_total") or 0) for m in movs
                       if str(m.get("tipo", "")).lower() == "salida" and not m.get("servicio_id"))
    tipos: dict[str, list[float]] = {}
    for sid, c in por.items():
        tipos.setdefault(tipo_de.get(sid, "Otro"), []).append(c)
    filas = sorted(({"Tipo": t, "Servicios": len(v), "Costo total": round(sum(v), 2),
                     "Promedio por servicio": round(sum(v) / len(v), 2)} for t, v in tipos.items()),
                   key=lambda f: -f["Costo total"])
    return {"total": round(sum(por.values()), 2), "merma": round(merma, 2), "sin_servicio": round(sin_servicio, 2),
            "por_tipo": filas, "por_servicio": por}


# ------------------------------------------------------------------ compras -> Gastos

def _sin_acentos(t: str) -> str:
    return unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()


def _fecha(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def compras_a_gastos(compras: list[dict], gastos: list[dict], fact_pendiente: str, fact_hecha: str, fact_no: str,
                     estado_pendiente: str, estado_sin_ticket: str, estado_rechazado: str) -> dict:
    """Decide qué hacer con cada compra de almacén:
    - nuevos:   gastos a crear (compra pagada que no está en Gastos)
    - ligar:    (fila del gasto, nota) cuando el chofer ya registró ese mismo gasto (monto ±1, ±3 días, misma persona)
    - cancelar: (fila del gasto, nota) compra cancelada cuyo gasto todavía no se aprobaba
    """
    ya = {}
    for x in gastos:
        for cid in re.findall(re.escape(NOTA_COMPRA) + r" ([\w\-]+)", str(x.get("Notas", ""))):
            ya[cid] = x
    nuevos, ligar, cancelar = [], [], []
    usados = {id(x) for x in ya.values()}
    for c in compras:
        cid = str(c.get("id", "")).strip()
        if not cid:
            continue
        estado = _sin_acentos(c.get("estado"))
        if estado == "cancelada":
            x = ya.get(cid)
            if x and x.get("Estado") in (estado_pendiente, estado_sin_ticket):
                cancelar.append((x["_fila"], f"{NOTA_COMPRA} {cid} cancelada en almacén"))
            continue
        if estado != "pagada" or cid in ya:
            continue
        total, f = float(c.get("total") or 0), _fecha(c.get("fecha"))
        if not total or not f:
            continue
        quien = _sin_acentos(c.get("pago"))
        mismo = next((x for x in gastos if id(x) not in usados
                      and abs(float(_num(x.get("Monto")) or 0) - total) <= 1
                      and (_fecha(x.get("Fecha")) and abs((_fecha(x.get("Fecha")) - f).days) <= 3)
                      and (not quien or quien.split()[0] in _sin_acentos(x.get("Registró")))), None)
        if mismo:
            usados.add(id(mismo))
            nota = (str(mismo.get("Notas", "")) + " · " if mismo.get("Notas") else "") + f"{NOTA_COMPRA} {cid}"
            ligar.append((mismo["_fila"], nota))
            continue
        fact = _sin_acentos(c.get("factura"))
        ticket = str(c.get("ticket_url", "") or "")
        nuevos.append({
            "Fecha": f.isoformat(), "Registró": c.get("pago") or "Almacén",
            "Concepto": " · ".join(x for x in (str(c.get("proveedor", "")).strip(), str(c.get("detalle", "")).strip()) if x)[:200],
            "Categoría": c.get("categoria") or "", "Monto": round(total, 2),
            "Método": METODO_GASTO.get(_sin_acentos(c.get("metodo_pago")), str(c.get("metodo_pago") or "")),
            "Ticket": ticket, "Estado": estado_pendiente if ticket else estado_sin_ticket,
            "Notas": f"{NOTA_COMPRA} {cid}" + (f" · aprobó {c['aprobo']}" if c.get("aprobo") else ""),
            "Factura": fact_no if fact == "no" else (fact_hecha if fact == "si" and c.get("folio_fiscal") else fact_pendiente),
            "Folio fiscal": c.get("folio_fiscal") or "",
        })
    return {"nuevos": nuevos, "ligar": ligar, "cancelar": cancelar}


def importar_compras(alm: Almacen, gg, sheet_id: str, hoy: date, constantes) -> dict:
    """Trae compras de los últimos 40 días y las pasa a Gastos (tareas.py y el botón de la dueña)."""
    g = constantes
    gg.asegurar_tabla(sheet_id, "Gastos")
    plan = compras_a_gastos(alm.compras(hoy - timedelta(days=40), hoy), gg.leer_tabla(sheet_id, "Gastos"),
                            g.FACT_PENDIENTE, g.FACT_HECHA, g.FACT_NO, g.GASTO_PENDIENTE, g.GASTO_SIN_TICKET,
                            g.GASTO_RECHAZADO)
    for fila in plan["nuevos"]:
        gg.agregar(sheet_id, "Gastos", fila)
    for fila, nota in plan["ligar"]:
        gg.actualizar(sheet_id, "Gastos", fila, {"Notas": nota})
    for fila, nota in plan["cancelar"]:
        gg.actualizar(sheet_id, "Gastos", fila, {"Estado": g.GASTO_RECHAZADO, "Notas": nota})
    return {k: len(v) for k, v in plan.items()}


# ------------------------------------------------------------------ máquinas

def alertas_maquinas(maquinas: list[dict], movs: list[dict], hoy: date) -> list[str]:
    nombre = {m.get("id"): m.get("nombre") or m.get("id") for m in maquinas}
    out = []
    for m in movs:
        sal = _fecha(m.get("salida"))
        if not m.get("regreso") and sal and sal < hoy:
            dias = (hoy - sal).days
            out.append(f"🛠️ {nombre.get(m.get('maquina_id'), m.get('maquina_id'))} no ha regresado a bodega "
                       f"({dias} día{'s' if dias != 1 else ''}; la llevó {m.get('persona') or 'sin nombre'})")
    for m in maquinas:
        prox = _fecha(m.get("proximo_mantenimiento"))
        if prox and prox <= hoy and m.get("estado") not in ("baja", "venta", "mantenimiento"):
            out.append(f"🔧 {m.get('nombre')}: mantenimiento vencido desde el {prox:%d/%m/%Y}")
    return out


def de_servicio(movs: list[dict], event_id: str) -> list[dict]:
    return [m for m in movs if m.get("servicio_id") == event_id]
