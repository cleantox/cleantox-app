"""
CleanTox · Servicios (versión web)

- Oficina (cuentas @cleantox.mx autorizadas): servicios, cobranza, aprobaciones, alertas, recompra.
- Coordinadora (link por WhatsApp): solo su servicio. Llegada/salida, fotos, extras, cobro y cierre.
- Cliente (link de comprobante): su comprobante de servicio.
"""

from __future__ import annotations
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta

import io
import json
import re
import threading
import urllib.parse
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import almacen
import almacen_revision
import ct_almacen
import calculos
import cobranza
import conciliacion
import nomina
import asistencia
import candados
import novedades
import dotacion
import enlaces
import global2026
import archivos
import google_api as g
import negocio
from agenda import agenda_semanal
import resultados
import flujo
import finanzas
import rutas
from firma import recuadro_firma
from parser_servicios import es_servicio, parsear_evento

TZ = ZoneInfo("America/Mexico_City")
st.set_page_config(page_title="CleanTox · Servicios", page_icon="icono.png", layout="wide")
st.markdown(
    _fechas_visible("<style>[data-testid='stDecoration'],.stAppDeployButton,[data-testid='stMainMenu'],"
    "[data-testid='stToolbarActions']{display:none!important}"
    "[data-testid='stHeader']{height:0;background:transparent;pointer-events:none}"
    "[data-testid='stHeader'] button,[data-testid='stHeader'] a{pointer-events:auto}"
    # botón para abrir el menú lateral: visible y con la palabra Menú
    "[data-testid='stExpandSidebarButton']{background:#fff!important;border:1px solid #d0d5d9!important;"
    "border-radius:10px!important;box-shadow:0 1px 4px rgba(0,0,0,.12);margin:8px 0 0 8px;height:42px;"
    "width:auto!important;padding:0 14px!important}"
    "[data-testid='stExpandSidebarButton'] > *{display:none!important}"
    "[data-testid='stExpandSidebarButton']::after{content:'☰  Menú';font:600 15px sans-serif;color:#202124;"
    "white-space:pre}"
    ".block-container,[data-testid='stMainBlockContainer']{padding-top:1rem!important}</style>"),
    unsafe_allow_html=True,
)


# ------------------------------------------------------------------ configuración

def cfg(nombre: str, default=None):
    try:
        return st.secrets[nombre]
    except Exception:
        return default


MODO_LOCAL = bool(cfg("MODO_LOCAL", False))
APP_URL = cfg("APP_URL", "http://localhost:8501")
CALENDAR_ID = cfg("CALENDAR_ID")
SHEET_ID = cfg("SHEET_ID")
SERVICIOS_SHEET_ID = cfg("SERVICIOS_SHEET_ID", "")
FOTOS_FOLDER_ID = cfg("FOTOS_FOLDER_ID", "")
CIERRES_FOLDER_ID = cfg("CIERRES_FOLDER_ID", "")
# FIN, Gastos (caja chica) y Nómina: un archivo por año (ver archivos.py). Los secretos viejos valen para 2026.
archivos.configurar(cfg)
# Cuentas que ya no reciben avisos ni aprueban (p. ej. personal de baja o ausente). Se quitan aunque sigan en los secrets.
INACTIVOS = {a.lower().strip() for a in cfg("CORREOS_INACTIVOS", ["rrhh@cleantox.mx"])}


def _activos(lista, respaldo="contacto@cleantox.mx") -> list[str]:
    lista = [lista] if isinstance(lista, str) else list(lista)
    return [a for a in lista if a.lower().strip() not in INACTIVOS] or [respaldo]


NOTIFICAR_A = _activos(cfg("NOTIFICAR_A", "contacto@cleantox.mx"))
ALERTAS_CALIFICACION = _activos(cfg("ALERTAS_CALIFICACION", ["contacto@cleantox.mx"]))
ADMINS = [a.lower().strip() for a in cfg("ADMINS", [])]
APROBADORES = [a.lower().strip() for a in _activos(cfg("APROBADORES", ["administracion@cleantox.mx",
                                                                       "contacto@cleantox.mx"]))]

# Roles de CleanTox Central. Dueñas (Linda y Rosy usan contacto@) ven todo: banco, nómina, utilidad y la hoja.
def _lista(nombre: str, defecto: list[str]) -> list[str]:
    return [a.lower().strip() for a in _activos(cfg(nombre, defecto), respaldo="") if a]
DUENAS = _lista("DUENAS", ["contacto@cleantox.mx"])
ADMINISTRACION = _lista("ADMINISTRACION", ["administracion@cleantox.mx"])
OPERACIONES = _lista("OPERACIONES", [])
# rrhh@ (Evelyn o quien entre en su lugar): no recibe avisos, pero sí entra a la app con pantallas limitadas
RRHH = [a.lower().strip() for a in cfg("RRHH", ["rrhh@cleantox.mx"])]
LIMITE_GASTO = float(cfg("LIMITE_GASTO_SIN_DUENA", 600))
# Quién puede corregir el MONTO de un gasto ya registrado (además de las dueñas). Linda, 30-dic-2026: Viri.
CORRIGEN_MONTOS = [a.lower().strip() for a in cfg("CORRIGEN_MONTOS", ["operaciones@cleantox.mx"])]     # gastos mayores los aprueba una dueña
# Categorías de gasto = las mismas de FIN del año (pestaña Datos, columna B, la lista de "Campo" en -MES).
# Se leen de ahí; si FIN no responde, se usa esta copia.
ALMACEN = almacen.desde_config(cfg)          # app de almacén de Mitzi; sin ALMACEN_API_KEY queda apagada
ALMACEN_APP_URL = cfg("ALMACEN_APP_URL", almacen.URL_APP)
CATEGORIAS_GASTO = ["Adquisición de equipo", "Aguinaldo", "Carga social", "Contador", "Daños por trabajador",
                    "Devoluciones a clientes",
                    "Extraordinarios", "Facturas", "Gastos de oficina", "Gestiones vehículares", "Impuestos",
                    "Insumos", "Inversión en tecnología", "Lavado de tapetes", "Mano de Obra",
                    "Mantenimiento de equipo", "Mkt Digital", "Nómina administrativos", "Nómina directiva",
                    "Préstamo a empleado", "Préstamo socias", "Pulido de mármol", "Reparación camionetas", "Transporte",
                    "Traspaso entre cuentas", "Viáticos"]

LINK_SECRET = cfg("LINK_SECRET")
RESENAS_URL = cfg("RESENAS_URL", "https://g.page/r/CRP6kdFQDYbWEBM/review")
PRIVACIDAD_URL = cfg("PRIVACIDAD_URL", "https://www.cleantox.mx/aviso-de-privacidad")
TERMINOS_URL = cfg("TERMINOS_URL", "https://www.cleantox.mx/terminos-condiciones")
TEXTO_LEGAL = ("Firmando este documento, acepto que el servicio se cumplió satisfactoriamente y se completó "
               "en su totalidad por lo que CleanTox quedará sin obligación y/o responsabilidad relacionada "
               "con el servicio aquí descrito.")
CARAS = negocio.CARAS
METODOS = ["Efectivo", "Transferencia", "Terminal"]

faltan = [n for n, v in {"CALENDAR_ID": CALENDAR_ID, "SHEET_ID": SHEET_ID, "LINK_SECRET": LINK_SECRET}.items() if not v]
if faltan:
    st.error(_fechas_visible("Falta configuración: " + ", ".join(faltan) + ". Revisa la GUIA (paso de secretos)."))
    st.stop()


def pesos(x: float | None) -> str:
    return "—" if x is None else f"${x:,.2f}"


def pesos0(x: float | None) -> str:
    return "—" if x is None else f"${x:,.0f}"


def pm(x: float | None) -> str:
    return pesos(x).replace("$", "\\$")


def md(texto) -> str:
    return str(texto or "").replace("$", "\\$")


def hoy() -> date:
    return datetime.now(TZ).date()


def fin_id(anio: int) -> str:
    return archivos.id_de("fin", anio)


def gastos_id(anio: int) -> str:
    return archivos.id_de("gastos", anio)


def nomina_id(anio: int) -> str:
    return archivos.id_de("nomina", anio)


def anio_vista() -> int:
    """Año que la dueña está viendo en Resultados / Dinero / Balance / Indicadores (por defecto, el actual)."""
    a = st.session_state.get("anio_vista") if st.session_state.get("_con_anio") else None
    return int(a) if a else hoy().year


def mes_vista() -> int:
    """Mes hasta donde se ve: el actual si es este año; diciembre si es un año pasado."""
    return hoy().month if anio_vista() == hoy().year else 12


def selector_anio() -> None:
    """En enero (y después) deja ver el año anterior completo. Solo aparece si hay más de un año."""
    opciones = archivos.anios("fin", 2026, hoy().year)
    if len(opciones) < 2:
        return
    if st.session_state.get("anio_vista") not in opciones:
        st.session_state["anio_vista"] = hoy().year
    st.sidebar.radio("Año", opciones, key="anio_vista", horizontal=True,
                     help="Para ver el cierre del año pasado. Agenda, cobranza y avisos siempre son de hoy.")


def ahora_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# ------------------------------------------------------------------ Google (cacheado)

_hilo = threading.local()
_PESTANAS: dict = {}


@st.cache_resource(show_spinner=False)
def _token() -> dict | None:
    try:
        return dict(st.secrets["google_token"])
    except Exception:
        return None


def google() -> g.Google:
    """Una conexión por hilo: las librerías de Google no aguantan que varias
    personas usen la misma conexión al mismo tiempo (eso tumbaba la app)."""
    cli = getattr(_hilo, "google", None)
    if cli is None:
        cli = g.Google(g.credenciales(_token()))
        cli._pestanas = _PESTANAS
        _hilo.google = cli
    return cli


@st.cache_data(ttl=120, max_entries=10, show_spinner="Leyendo calendario…")
def eventos_dia(dia: date) -> list[dict]:
    return google().eventos_del_dia(CALENDAR_ID, dia)


@st.cache_data(ttl=60, max_entries=60, show_spinner=False)
def evento(event_id: str) -> dict | None:
    return google().evento(CALENDAR_ID, event_id)


@st.cache_data(ttl=20, max_entries=20, show_spinner=False)
def tabla(nombre: str) -> list[dict]:
    if nombre == "Pagos":
        return google().leer_pagos(SHEET_ID)
    return google().leer_tabla(SHEET_ID, nombre)


@st.cache_data(ttl=300, show_spinner=False)
def personal() -> list[str]:
    filas = google().leer_tabla(SHEET_ID, "Personal")
    return sorted({f.get("Nombre", "").strip() for f in filas
                   if f.get("Nombre", "").strip() and not f.get("Nombre", "").startswith("(ejemplo)")
                   and str(f.get("Activo (SI/NO)", "SI")).strip().upper() != "NO"})


def operadores() -> list[str]:
    """Personal de campo: quita a quien tenga Puesto de administración (checa asistencia, pero no va a servicios)."""
    filas = google().leer_tabla(SHEET_ID, "Personal")
    admin = {f.get("Nombre", "").strip() for f in filas if "administra" in str(f.get("Puesto", "")).lower()}
    return [p for p in personal() if p not in admin]


@st.cache_data(ttl=300, show_spinner=False)
def telefonos_personal() -> dict[str, str]:
    """Nombre -> celular a 10 dígitos (columna 'Teléfono' de la pestaña Personal)."""
    res = {}
    for f in google().leer_tabla(SHEET_ID, "Personal"):
        nombre = str(f.get("Nombre", "")).strip()
        tel = re.sub(r"\D", "", str(f.get("Teléfono", "")))
        if tel.startswith("521") and len(tel) == 13:
            tel = tel[3:]
        elif tel.startswith("52") and len(tel) == 12:
            tel = tel[2:]
        if nombre and len(tel) == 10:
            res[nombre] = tel
    return res


def mensaje_coordinadora(coord: str, dia: date, servicio: str, hora: str, direccion: str,
                         equipo: list[str], camioneta: str, chofer: str, link: str) -> str:
    primer = coord.split()[0] if coord else ""
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    cuando = f"{'Mañana' if dia == hoy() + timedelta(days=1) else 'El'} {dias[dia.weekday()]} {dia.day}"
    lineas = [f"Hola {primer} 👋 {cuando} eres coordinadora en *{servicio}* a las *{hora}*."]
    if direccion:
        lineas.append(f"📍 {direccion}")
    lineas.append(f"👥 Equipo: {', '.join(equipo) if equipo else 'solo tú'}")
    if camioneta:
        lineas.append(f"🚐 Te lleva: {camioneta}" + (f" ({chofer})" if chofer else ""))
    lineas.append(f"Marca tu llegada y salida aquí: {link}")
    return "\n".join(lineas)


@st.cache_data(ttl=300, show_spinner=False)
def tareas_config() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for f in google().leer_tabla(SHEET_ID, "Tareas por servicio"):
        tipo, tarea = f.get("Tipo de servicio", "").strip(), f.get("Tarea (una por renglón)", "").strip()
        if tipo and tarea and not tarea.startswith("(ejemplo)"):
            out.setdefault(tipo.lower(), []).append(tarea)
    return out


@st.cache_data(ttl=300, show_spinner=False)
def extras_lista() -> list[dict]:
    out = []
    for f in google().leer_tabla(SHEET_ID, "Extras"):
        nombre = f.get("Extra", "").strip()
        precio = g.numero(f.get("Precio sin IVA"))
        if nombre and precio and not nombre.startswith("(ejemplo)"):
            out.append({"nombre": nombre, "precio": precio, "unidad": f.get("Unidad", "") or "pieza"})
    return out


@st.cache_data(ttl=3600, max_entries=1, show_spinner="Revisando historial de clientes…")
def recontactar() -> list[dict]:
    gg = google()
    h = []
    for a in archivos.anios("fin", 2026, hoy().year):      # FIN2026, FIN2027… (+ENERO … +DICIEMBRE)
        try:
            h += negocio.historial_fin(gg, fin_id(a))
        except Exception:
            pass
    h += negocio.historial_calendario(gg, CALENDAR_ID, hoy() - timedelta(days=760), hoy() + timedelta(days=1))
    prox = negocio.historial_calendario(gg, CALENDAR_ID, hoy() + timedelta(days=1), hoy() + timedelta(days=370))
    futuros = {x["tel"] for x in prox if x["tel"]}
    futuros_nombres = {negocio.clave_nombre(x["cliente"]) for x in prox}
    return negocio.clientes_a_recontactar(h, futuros, gg.leer_tabla(SHEET_ID, "Cierres"),
                                          gg.leer_tabla(SHEET_ID, "Recompra"), hoy(), futuros_nombres)


def refrescar():
    tabla.clear()


def fecha_servicio(s) -> date:
    return s.inicio.astimezone(TZ).date() if s.inicio else hoy()


def cuenta(s) -> dict:
    return calculos.estado_cuenta(s, g.pagos_de_evento(tabla("Pagos"), s.event_id),
                                  g.de_evento(tabla("Extras servicio"), s.event_id))


EV_PAGO_DIRECTO = "Pago directo a oficina"


def pago_directo(s) -> bool:
    return any(b.get("Event ID") == s.event_id and b.get("Evento") == EV_PAGO_DIRECTO for b in tabla("Bitacora"))


def anticipo_para_pago(s) -> float:
    """El anticipo del calendario se anota solo en el primer pago del servicio (para no sumarlo doble)."""
    ya = [p for p in tabla("Pagos") if p.get("Event ID") == s.event_id]
    return 0.0 if ya else float(s.anticipo or 0)


def principal_de(s):
    """Para un evento "(día 2)": el primer día del mismo servicio (mismo cliente, con precio, hasta 14 días antes)."""
    if not s.inicio:
        return None
    a = s.inicio.astimezone(TZ).date()
    evs = google().eventos(CALENDAR_ID, datetime.combine(a - timedelta(days=14), datetime.min.time(), TZ),
                           datetime.combine(a, datetime.min.time(), TZ))
    yo = cobranza.clave_cliente(s.cliente or "")
    cands = [x for x in (parsear_evento(e, "Servicios CleanTox") for e in evs if es_servicio(e))
             if x.event_id != s.event_id and not x.continuacion and x.base is not None
             and cobranza.clave_cliente(x.cliente or "") == yo]
    return max(cands, key=lambda x: x.inicio) if cands else None


def pago_repetido(s, monto: float, metodo: str) -> bool:
    """¿Ya hay un pago igual (mismo servicio, monto y método) registrado en los últimos 15 minutos?"""
    limite = datetime.now(TZ) - timedelta(minutes=15)
    for p in g.pagos_de_evento(tabla("Pagos"), s.event_id):
        try:
            cuando = datetime.strptime(str(p.get("Registrado", ""))[:16], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        except ValueError:
            continue
        if abs(float(p["Monto"]) - float(monto)) < 0.01 and p.get("Método") == metodo and cuando >= limite:
            return True
    return False

# =================================================================== candados de pagos (29-dic-2026)

METODOS_COBRO = ["Efectivo", "Transferencia", calculos.CLIP]
ETIQUETA_METODO = {"Efectivo": "Efectivo", "Transferencia": "Transferencia", calculos.CLIP: "Clip (tarjeta)"}


def chequeo_pago(s, monto: float, metodo: str) -> dict:
    pagos = tabla("Pagos")
    return candados.revisar(s, monto, metodo, g.pagos_de_evento(pagos, s.event_id), pagos, cuenta(s), hoy())


def intentar_pago(key: str, s, monto: float, metodo: str, guardar, extra: dict | None = None) -> str:
    """Pasa el pago por los candados. guardar(monto, metodo, anticipo: bool, autorizo: str, extra) lo escribe.
    Si hay bloqueo o aviso, lo deja pendiente en pantalla (panel_candado) y NO guarda."""
    r = chequeo_pago(s, monto, metodo)
    if r["anticipo"]:
        guardar(monto, metodo, True, "", extra or {})
        return "anticipo"
    if r["bloqueo"] or r["avisos"]:
        st.session_state[f"cand_{key}"] = {"monto": monto, "metodo": metodo, "r": r, "extra": extra or {}}
        return "pendiente"
    guardar(monto, metodo, False, "", extra or {})
    return "ok"


def panel_candado(key: str, usuario: str, guardar) -> None:
    """Muestra por qué no se guardó un pago; contacto@ puede autorizar la excepción con motivo."""
    pend = st.session_state.get(f"cand_{key}")
    if not pend:
        return
    r = pend["r"]
    if r["bloqueo"]:
        st.error(_fechas_visible(f"🔒 No se guardó: {r['bloqueo']}"))
        if r["existente"]:
            st.caption(_fechas_visible(md("Pago que ya está: " + candados.describir(r["existente"]))))
    for a in r["avisos"]:
        st.warning(_fechas_visible(md(a)))
    c1, c2 = st.columns(2)
    if r["bloqueo"]:
        if candados.puede_autorizar(usuario):
            motivo = st.text_input("Motivo de la excepción (obligatorio)", key=f"mot_{key}")
            if c1.button("Autorizar y guardar", key=f"aut_{key}", type="primary") and motivo.strip():
                guardar(pend["monto"], pend["metodo"], False, f"{usuario} · {motivo.strip()}", pend["extra"])
                st.session_state.pop(f"cand_{key}", None)
                refrescar(); st.rerun()
        else:
            st.caption(_fechas_visible("Si de verdad es otro pago, avisa a la oficina: solo contacto@ puede autorizarlo."))
    elif c1.button("Sí, es otro pago: guardar", key=f"sig_{key}", type="primary"):
        guardar(pend["monto"], pend["metodo"], False, "", pend["extra"])
        st.session_state.pop(f"cand_{key}", None)
        refrescar(); st.rerun()
    if c2.button("Cancelar", key=f"can_{key}"):
        st.session_state.pop(f"cand_{key}", None)
        st.rerun()


def depositos_libres_banco(monto: float | None = None, dias: int = 20) -> list[dict]:
    """Depósitos de BanBajío sin ligar; si se da monto, primero los que coinciden (±$1)."""
    if conciliacion.HOJA_MOV not in google().pestanas(SHEET_ID):
        return []
    libres = conciliacion.depositos_libres(tabla(conciliacion.HOJA_MOV), hoy(), dias=dias)
    if monto:
        libres.sort(key=lambda m: abs(g.numero(m.get("Importe")) - monto))
    return libres


def etiqueta_deposito(m: dict) -> str:
    return (f"{pesos(g.numero(m.get('Importe')))} · {m.get('Fecha')} · {m.get(conciliacion.COL_CONTRA, '')} · "
            f"{m.get('Concepto', '')}")[:110]


def ligar_deposito(m: dict, etiqueta: str) -> None:
    google().actualizar(SHEET_ID, conciliacion.HOJA_MOV, m["_fila"],
                        {conciliacion.COL_CLIENTE: etiqueta, "Estado": "Conciliado"})


def nota_anticipo(s) -> str:
    return f"Es el anticipo del calendario ({pesos(s.anticipo)} {s.anticipo_metodo or ''}); no se suma otra vez."


def guardar_oficina(s, usuario: str):
    """Función para guardar un pago desde la oficina (ficha o Cobranza), ya revisado por los candados.
    Efectivo: confirmado. Transferencia: confirmada solo si se eligió el depósito; si no, 'Por confirmar'.
    Clip: confirmado si se anotó el neto que depositó Clip; si no, 'Por confirmar'."""
    def guardar(monto, metodo, es_anticipo, autorizo, extra):
        dep = extra.get("deposito")
        neto = extra.get("neto")
        if es_anticipo:
            estado = g.ANTICIPO_CONFIRMADO
        elif metodo == "Efectivo" or (metodo == "Transferencia" and dep) or (metodo in calculos.TARJETA and neto):
            estado = g.CONFIRMADO
        else:
            estado = g.POR_CONFIRMAR
        notas = " ".join(x for x in ((nota_anticipo(s) if es_anticipo else ""), extra.get("notas", "")) if x)
        pid = google().agregar_pago(
            SHEET_ID, fecha_servicio=fecha_servicio(s).isoformat(), event_id=s.event_id, cliente=s.cliente,
            monto=monto, metodo=metodo, referencia=extra.get("ref", "") or (str(dep.get("Clave de rastreo", "")) if dep else ""),
            registro=usuario, estado=estado, notas=notas, anticipo=anticipo_para_pago(s), autorizo=autorizo,
            neto_clip=neto or (calculos.neto_clip(monto) if metodo in calculos.TARJETA else None),
            grupo=extra.get("grupo", ""))
        if dep and not extra.get("no_ligar"):
            ligar_deposito(dep, f"{s.cliente} · {fecha_servicio(s)} · " + ("anticipo" if es_anticipo else f"pago {pid}")
                           + (f" · grupo {extra['grupo']}" if extra.get("grupo") else ""))
        return pid
    return guardar


def repartir_pago(servs: list, usuario: str, key: str, deposito: dict | None = None) -> None:
    """Un pago (o un depósito) que cubre varios servicios del mismo cliente. La suma debe ser igual al pago."""
    falta = {x.event_id: max((cuenta(x)["pendiente"] or 0) - (cuenta(x).get("por_confirmar") or 0), 0.0)
             for x in servs}
    with st.form(f"f_{key}"):
        if deposito:
            total = g.numero(deposito.get("Importe"))
            metodo = "Transferencia"
            st.markdown(_fechas_visible(f"Depósito de **{pesos(total)}**: ¿cuánto va a cada servicio?"))
            dep = deposito
        else:
            c1, c2 = st.columns(2)
            total = c1.number_input("Pago total", min_value=0.0, step=50.0, key=f"tot_{key}")
            metodo = c2.selectbox("Método", METODOS_COBRO, format_func=ETIQUETA_METODO.get, key=f"met_{key}")
            dep = None
            if metodo == "Transferencia":
                dep = st.selectbox("Depósito de BanBajío", [None] + depositos_libres_banco(total),
                                   format_func=lambda m: "(todavía no llega: queda por confirmar)" if m is None
                                   else etiqueta_deposito(m), key=f"dep_{key}")
        partes = {}
        for x in servs:
            partes[x.event_id] = st.number_input(
                f"{fecha_servicio(x):%d/%m} · {x.tipo_servicio} (falta {pesos(calculos.cobrar(falta[x.event_id], metodo))})",
                min_value=0.0, step=50.0, key=f"p_{key}_{x.event_id}")
        motivo = st.text_input("Motivo de la excepción (solo contacto@, si algún servicio queda bloqueado)",
                               key=f"mot_{key}") if candados.puede_autorizar(usuario) else ""
        enviar = st.form_submit_button("Repartir y guardar", type="primary", width="stretch")
    if not enviar:
        return
    usadas = {e: v for e, v in partes.items() if v > 0}
    if not usadas or not candados.repartir_ok(total, list(usadas.values())):
        st.error(_fechas_visible(f"La suma de lo repartido ({pesos(sum(usadas.values()))}) tiene que ser igual al pago "
                                 f"({pesos(total)})."))
        return
    if dep is not None and abs(g.numero(dep.get("Importe")) - total) > 1:
        st.error(_fechas_visible("El depósito elegido no es del mismo monto que el pago total."))
        return
    pagos = tabla("Pagos")
    revisiones = {e: candados.revisar(next(x for x in servs if x.event_id == e), v, metodo,
                                      g.pagos_de_evento(pagos, e), pagos, cuenta(next(x for x in servs if x.event_id == e)),
                                      hoy()) for e, v in usadas.items()}
    bloqueos = {e: r for e, r in revisiones.items() if r["bloqueo"]}
    if bloqueos and not (candados.puede_autorizar(usuario) and motivo.strip()):
        for e, r in bloqueos.items():
            x = next(y for y in servs if y.event_id == e)
            st.error(_fechas_visible(md(f"🔒 {fecha_servicio(x):%d/%m} · {x.tipo_servicio}: {r['bloqueo']} "
                                        + candados.describir(r["existente"]))))
        st.caption(_fechas_visible("No se guardó nada." + ("" if candados.puede_autorizar(usuario) else
                                                           " Solo contacto@ puede autorizar la excepción.")))
        return
    import uuid
    grupo = uuid.uuid4().hex[:6].upper()
    ids = []
    for e, v in usadas.items():
        x = next(y for y in servs if y.event_id == e)
        aut = f"{usuario} · {motivo.strip()}" if e in bloqueos else ""
        ids.append(guardar_oficina(x, usuario)(v, metodo, revisiones[e]["anticipo"], aut,
                                               {"deposito": dep, "no_ligar": True, "grupo": grupo,
                                                "notas": f"Pago repartido {pesos(total)} (grupo {grupo})"}))
    if dep is not None:
        x0 = servs[0]
        ligar_deposito(dep, f"{x0.cliente} · grupo {grupo} · pagos {', '.join(ids)}")
    refrescar()
    st.session_state["aviso_rep"] = f"Pago de {pesos(total)} repartido en {len(ids)} servicios (grupo {grupo})."
    st.rerun()


def formulario_pago_oficina(s, usuario: str, key: str) -> None:
    ec = cuenta(s)
    falta = max((ec["pendiente"] or 0) - (ec.get("por_confirmar") or 0), 0.0)
    metodo = st.radio("Método", METODOS_COBRO, horizontal=True, key=f"m_{key}", format_func=ETIQUETA_METODO.get)
    sugerido = calculos.cobrar(falta, metodo)
    dep, neto = None, None
    with st.form(f"f_{key}"):
        monto = st.number_input("Monto", min_value=0.0, value=float(sugerido), step=100.0)
        if metodo == "Transferencia":
            libres = depositos_libres_banco(monto or sugerido)
            opciones = [None] + libres
            dep = st.selectbox("Depósito de BanBajío", opciones, format_func=lambda m: "(todavía no llega: queda por "
                               "confirmar)" if m is None else etiqueta_deposito(m), key=f"dep_{key}")
        elif metodo == calculos.CLIP:
            neto = st.number_input("Neto que depositó Clip (de la cuenta Clip; vacío = por confirmar)",
                                   min_value=0.0, step=10.0, value=0.0) or None
        ref = st.text_input("Referencia / folio (opcional)")
        enviar = st.form_submit_button("Registrar", width="stretch")
    guardar = guardar_oficina(s, usuario)
    if enviar:
        if monto <= 0:
            st.error(_fechas_visible("El monto debe ser mayor a cero."))
        elif dep is not None and abs(g.numero(dep.get("Importe")) - monto) > 1:
            st.error(_fechas_visible("El depósito elegido no es del mismo monto. Si un depósito paga varios servicios, "
                                     "usa 'Repartir pago' en Cobranza."))
        else:
            if intentar_pago(key, s, monto, metodo, lambda *a: guardar(*a),
                             {"deposito": dep, "neto": neto, "ref": ref.strip()}) != "pendiente":
                refrescar(); st.rerun()
    panel_candado(key, usuario, lambda *a: guardar(*a))


def cierre_de(s) -> dict | None:
    c = g.de_evento(tabla("Cierres"), s.event_id)
    return c[0] if c else None


def hb(s) -> dict:
    return negocio.horas_bitacora(tabla("Bitacora"), s.event_id)


def hhmm(d) -> str:
    return d.astimezone(TZ).strftime("%H:%M") if d else "—"


def carpeta_fotos(s, sub: str) -> str:
    gg = google()
    raiz = FOTOS_FOLDER_ID or gg.carpeta("FOTOS SERVICIOS")
    return gg.carpeta(sub, gg.carpeta(_nombre_carpeta(s), raiz))


def _nombre_carpeta(s) -> str:
    return f"{fecha_servicio(s).isoformat()} · {s.cliente} · {s.tipo_servicio.split(' · ')[0]}"


@st.cache_data(ttl=120, max_entries=100, show_spinner=False)
def fotos_guardadas(event_id: str, nombre_carpeta: str, sub: str) -> int:
    """Cuántas fotos ya hay en Drive para este servicio (sin crear carpetas)."""
    gg = google()
    raiz = FOTOS_FOLDER_ID or gg.buscar_carpeta("FOTOS SERVICIOS")
    if not raiz:
        return 0
    serv = gg.buscar_carpeta(nombre_carpeta, raiz)
    sub_id = gg.buscar_carpeta(sub, serv) if serv else None
    return gg.contar_archivos(sub_id) if sub_id else 0


def coordinadora_de(s) -> str:
    """Quién es la coordinadora: la que marcó llegada o la que puso Ian en el plan."""
    h = hb(s)
    if h.get("coordinadora"):
        return h["coordinadora"]
    a = g.de_evento(tabla("Asignaciones"), s.event_id)
    return a[0].get("Coordinadora", "") if a else ""


CAMPOS_CIERRE = ["pendientes", "metros", "banos", "amueblado", "cristales", "otros", "operadores",
                 "satis", "trato", "agendar", "comentarios", "nombre_firma"]


def guardar_borrador(event_id: str) -> None:
    """Se llama cada vez que la coordinadora cambia algo del cierre: queda guardado en la hoja."""
    datos = {k: st.session_state.get(k) for k in CAMPOS_CIERRE}
    datos.update({k: v for k, v in st.session_state.items() if str(k).startswith("tarea_")})
    texto = json.dumps(datos, ensure_ascii=False, default=str)
    try:
        gg = google()
        previo = g.de_evento(tabla("Borradores cierre"), event_id)
        if previo:
            gg.actualizar(SHEET_ID, "Borradores cierre", previo[0]["_fila"],
                          {"Datos": texto, "Actualizado": ahora_iso()})
        else:
            gg.agregar(SHEET_ID, "Borradores cierre", {"Event ID": event_id, "Datos": texto,
                                                       "Actualizado": ahora_iso()})
        refrescar()
    except Exception:
        pass


def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(ch for ch in t if unicodedata.category(ch) != "Mn").strip()


def tareas_de(s) -> list[str]:
    """Tareas de la pestaña 'Tareas por servicio'. Acepta variantes como
    'Desinfección y limpieza a vapor en baños': se incluyen si el evento menciona 'baño'."""
    cfgt = tareas_config()
    desc = _norm(s.descripcion + " " + s.titulo_original)
    out = []
    for tipo in s.tipo_servicio.split(" · "):
        base = _norm(tipo)
        exactas, variantes = [], []
        for clave, tareas in cfgt.items():
            k = _norm(clave)
            if k == base:
                exactas += tareas
            elif k.startswith(base + " en "):
                variantes.append((k[len(base) + 4:], tareas))
        elegidas = [t for (lugar, ts) in variantes if lugar[:4] and lugar[:4] in desc for t in ts]
        out += exactas + (elegidas or [t for _, ts in variantes for t in ts])
    return out or [c.texto for c in s.conceptos]


def wa(tel: str, texto: str) -> str:
    t = negocio.tel10(tel)
    return (f"https://wa.me/52{t}?text=" if t else "https://wa.me/?text=") + urllib.parse.quote(texto)


# =================================================================== COORDINADORA

def vista_coordinadora(qp) -> None:
    ok, motivo = enlaces.verificar(LINK_SECRET, qp.get("s", ""), qp.get("d", ""), qp.get("k", ""))
    st.image("logo.png", width=170)
    if not ok:
        st.error(_fechas_visible(motivo))
        st.stop()
    ev = evento(qp["s"])
    if not ev:
        st.error(_fechas_visible("Este servicio ya no existe o fue cancelado. Comunícate con la oficina."))
        st.stop()

    gg = google()
    s = parsear_evento(ev, "Servicios CleanTox")
    aviso = st.session_state.pop("aviso", None)
    if aviso:
        st.success(_fechas_visible(aviso))

    hora = s.inicio.astimezone(TZ).strftime("%d/%m/%Y · %H:%M") if s.inicio else ""
    st.title(md(s.cliente))
    st.caption(_fechas_visible(md(f"{hora} · {s.tipo_servicio}")))
    if s.direccion:
        st.markdown(_fechas_visible(f"📍 **{md(s.direccion)}**"))
        st.link_button("Abrir en Google Maps", "https://www.google.com/maps/search/?api=1&query="
                       + urllib.parse.quote(s.direccion), width="stretch")
    if s.no_fotos:
        st.error(_fechas_visible("🚫 Este cliente NO autoriza fotos. No tomes ninguna foto."))
    if s.paga_efectivo:
        st.info(_fechas_visible("💵 El cliente pagará en efectivo."))

    # ---------------- quién eres
    st.subheader("1 · ¿Quién eres?")
    nombres = operadores()
    if "quien" not in st.session_state:
        previa = coordinadora_de(s)
        if previa and (previa in nombres or not nombres):
            st.session_state["quien"] = previa
    if nombres:
        quien = st.selectbox("Tu nombre", nombres, index=None, placeholder="Elige tu nombre", key="quien")
    else:
        quien = st.text_input("Tu nombre", key="quien")
    if not quien:
        st.info(_fechas_visible("Elige tu nombre para continuar."))
        st.stop()

    # ---------------- llegada
    horas = hb(s)
    st.subheader("2 · Llegada")
    if horas["llegada"]:
        st.success(_fechas_visible(f"📍 Llegada registrada a las {hhmm(horas['llegada'])} por {horas['coordinadora']}"))
    elif st.button("📍 Ya llegué", type="primary", width="stretch"):
        gg.agregar(SHEET_ID, "Bitacora", {"Event ID": s.event_id, "Fecha servicio": fecha_servicio(s).isoformat(),
                                          "Cliente": s.cliente, "Evento": "Llegada", "Hora": ahora_iso(),
                                          "Coordinadora": quien, "Hora programada": hhmm(s.inicio)})
        refrescar()
        st.session_state["aviso"] = "Llegada registrada."
        st.rerun()

    # ---------------- qué se hace
    st.subheader("3 · Qué se hace")
    for c in s.conceptos:
        st.markdown(_fechas_visible(f"- {md(c.texto)}"))
    if not s.conceptos:
        st.caption(_fechas_visible("Sin detalle en el evento. Confirma con la oficina."))

    # ---------------- piezas (lavado / tapetes): ajustar cantidades
    if any(t in s.tipo_servicio for t in ("Lavado de tapicería", "Entrega de tapete")):
        ajustar_piezas(s, quien, hora)

    # ---------------- fotos
    if not s.no_fotos:
        fotos(s, "Antes", "4 · Fotos de antes")

    # ---------------- extras
    st.subheader("5 · Trabajos extra")
    extras_ev = g.de_evento(tabla("Extras servicio"), s.event_id)
    for e in extras_ev:
        icono = {"Aprobado": "✔", "Por aprobar": "⏳", "Rechazado": "✖"}.get(e.get("Estado"), "")
        st.caption(_fechas_visible(md(f"{icono} {e.get('Concepto')} × {e.get('Cantidad')} = "
                      f"{pesos(g.numero(e.get('Importe sin IVA')))} + IVA · {e.get('Estado')}")))
    with st.expander("➕ Agregar trabajo extra"):
        lista = extras_lista()
        opciones = [f"{x['nombre']} · {pesos(x['precio'])} por {x['unidad']}" for x in lista] + ["Otro (no está en la lista)"]
        elegido = st.selectbox("Trabajo", opciones, index=None, placeholder="Busca o elige", key="extra_sel")
        cant = st.number_input("Cantidad (piezas o m²)", min_value=0.5, value=1.0, step=0.5, key="extra_cant")
        es_otro = elegido == opciones[-1]
        desc = st.text_input("Describe el trabajo", key="extra_desc") if es_otro else ""
        precio_otro = st.number_input("Precio acordado SIN IVA", min_value=0.0, step=50.0,
                                      key="extra_precio") if es_otro else 0.0
        if es_otro:
            st.caption(_fechas_visible("Los trabajos que no están en la lista los aprueba la oficina antes de cobrarse."))
        if st.button("Agregar", key="extra_btn"):
            if not elegido or (es_otro and (not desc.strip() or precio_otro <= 0)):
                st.error(_fechas_visible("Completa el trabajo y el precio."))
            else:
                if es_otro:
                    concepto, precio, tipo, estado = desc.strip(), precio_otro, "Otro", "Por aprobar"
                else:
                    x = lista[opciones.index(elegido)]
                    concepto, precio, tipo, estado = x["nombre"], x["precio"], "Lista", "Aprobado"
                gg.agregar(SHEET_ID, "Extras servicio", {
                    "Event ID": s.event_id, "Fecha servicio": fecha_servicio(s).isoformat(), "Cliente": s.cliente,
                    "Concepto": concepto, "Cantidad": cant, "Precio sin IVA": precio,
                    "Importe sin IVA": round(precio * cant, 2), "Tipo": tipo, "Estado": estado, "Registró": quien})
                if estado == "Por aprobar":
                    try:
                        gg.enviar_correo(APROBADORES, f"⏳ Extra por aprobar – {s.cliente}",
                                         f"{quien} agregó un trabajo extra que no está en la lista:\n\n"
                                         f"{concepto} × {cant} a {pesos(precio)} sin IVA\n"
                                         f"Cliente: {s.cliente} · {hora}\n\nAprúebalo en: {APP_URL}\n")
                    except Exception:
                        pass
                refrescar()
                st.session_state["aviso"] = "Trabajo extra agregado."
                st.rerun()

    if not s.no_fotos:
        fotos(s, "Después", "6 · Fotos de después")

    # ---------------- cobro
    st.subheader("7 · Cobro")
    s_dia = s
    if s.continuacion:                   # "(día 2)": se cobra con la cuenta del primer día
        principal = principal_de(s)
        if principal:
            st.caption(_fechas_visible(f"Este es un día más del servicio del {fecha_servicio(principal):%d/%m}: "
                                       f"el cobro es el mismo para todos los días."))
            s = principal
        else:
            st.warning(_fechas_visible("Este evento dice 'día 2' pero no encontré el primer día del servicio. "
                                       "Avisa a la oficina antes de cobrar."))
    ec = cuenta(s)
    ya_pagos = g.pagos_de_evento(tabla("Pagos"), s.event_id)
    for p in ya_pagos:
        icono = {g.CONFIRMADO: "✅", g.RECHAZADO: "✖"}.get(p.get("Estado"), "⏳")
        if p.get("Método") in calculos.TARJETA and calculos.por_confirmar(p):
            st.caption(_fechas_visible(md(f"{icono} Ya registrado: pago con tarjeta · por confirmar con Clip · "
                                          f"folio {p.get('ID')}")))
        else:
            st.caption(_fechas_visible(md(f"{icono} Ya registrado: {pesos(g.numero(p.get('Monto')))} · {p.get('Método')} · "
                          f"{p.get('Estado')} · folio {p.get('ID')}")))
    directo = pago_directo(s)
    if directo and not ec["liquidado"]:
        st.info(_fechas_visible("💬 Marcado: el cliente paga directo a la oficina. La oficina lo confirma con el banco; "
                "no tienes que cobrar."))
    falta = max((ec["pendiente"] or 0) - (ec.get("por_confirmar") or 0), 0.0) if ec["pendiente"] is not None else None
    if ec["pendiente"] is None:
        st.warning(_fechas_visible("El calendario no trae el monto de este servicio. No registres el cobro todavía: "
                                   "avisa a la oficina para que pongan el precio."))
        if st.button("📣 Avisar a la oficina", key="sin_precio", width="stretch"):
            try:
                gg.enviar_correo(NOTIFICAR_A, f"💲 Servicio sin precio – {s.cliente}",
                                 f"{quien} está en el servicio de {s.cliente} ({s.tipo_servicio} · {hora}) y el "
                                 f"calendario no trae el precio. Ponlo en el evento para que pueda cobrar.\n\n{APP_URL}\n")
                st.success(_fechas_visible("Listo, la oficina ya sabe. Espera a que pongan el precio."))
            except Exception:
                st.error(_fechas_visible("No se pudo mandar el aviso. Llama a la oficina."))
    elif ec["nada_hoy"]:
        st.info(_fechas_visible(f"🚚 Hoy solo se recoge el tapete. No cobres nada: se cobra el día de la entrega "
                f"({pesos(s.cobro_en_entrega)} + IVA)."))
    elif ec["liquidado"]:
        st.success(_fechas_visible("✅ Este servicio ya está pagado. No cobres nada."))
    elif falta <= 0.5:
        st.success(_fechas_visible("✅ Ya está pagado: hay una transferencia o pago con tarjeta que la oficina está "
                                   "confirmando con el banco. No cobres otra vez."))
    else:
        if ec.get("por_confirmar"):
            st.caption(_fechas_visible("Hay un pago por transferencia o tarjeta que la oficina está confirmando; ya se "
                                       "descontó de lo que cobras."))
        if s.cobro_en_entrega:
            st.caption(_fechas_visible(f"El tapete ({pesos(s.cobro_en_entrega)} + IVA) NO se cobra hoy: se cobra en la entrega."))
        if ec["extras_por_aprobar"] > 0:
            st.caption(_fechas_visible(f"Hay {pesos(ec['extras_por_aprobar'])} + IVA en extras esperando aprobación (aún no se suman)."))
        elif ec["extras_por_aprobar"] < 0:
            st.caption(_fechas_visible(f"Hay piezas quitadas por {pesos(-ec['extras_por_aprobar'])} + IVA esperando aprobación "
                       f"(el saldo todavía no baja)."))
        st.info(_fechas_visible(f"🏦 Si paga por **transferencia** son **{pesos(calculos.cobrar(falta, 'Transferencia'))}** "
                                f"(IVA incluido)."))
        metodo = st.radio("¿Cómo va a pagar?", METODOS_COBRO, horizontal=True, key="metodo_cobro",
                          format_func=ETIQUETA_METODO.get)
        sugerido = calculos.cobrar(falta, metodo)
        st.metric(f"Cobra · {ETIQUETA_METODO[metodo]}", pesos(sugerido))
        if metodo == calculos.CLIP:
            st.caption(_fechas_visible("Con tarjeta se cobra lo mismo que por transferencia. La oficina lo confirma "
                                       "cuando Clip deposita en el banco."))
        elif metodo == "Transferencia":
            st.caption(_fechas_visible("El monto de la transferencia no se cambia. La oficina la confirma con el banco."))

        def guardar_coord(monto, metodo, es_anticipo, autorizo, extra):
            pid = gg.agregar_pago(
                SHEET_ID, fecha_servicio=fecha_servicio(s).isoformat(), event_id=s.event_id, cliente=s.cliente,
                monto=monto, metodo=metodo, referencia="", registro=quien,
                estado=g.ANTICIPO_CONFIRMADO if es_anticipo else g.REPORTADO,
                notas=(nota_anticipo(s) + " " if es_anticipo else "") + extra.get("notas", ""),
                anticipo=anticipo_para_pago(s), autorizo=autorizo,
                neto_clip=calculos.neto_clip(monto) if metodo in calculos.TARJETA else None)
            tarjeta = metodo in calculos.TARJETA
            cuerpo = (f"{quien} reportó un pago.\n\nCliente: {s.cliente}\nServicio: {s.tipo_servicio} · {hora}\n"
                      + (f"Pago con tarjeta: por confirmar con el depósito de Clip (debió cobrar {pesos(monto)})\n"
                         if tarjeta else f"Monto: {pesos(monto)} ({ETIQUETA_METODO.get(metodo, metodo)})\n"))
            if metodo == "Efectivo":
                cuerpo += f"Queda por cobrar: {pesos(max(falta - calculos.abono(monto, metodo), 0))}\n"
            else:
                cuerpo += "Por confirmar con el banco / Clip.\n"
            cuerpo += f"Notas: {extra.get('notas') or '—'}\nFolio: {pid}\n\nRevísalo en: {APP_URL}\n"
            try:
                gg.enviar_correo(NOTIFICAR_A, (f"💳 Pago con tarjeta (por confirmar con Clip) – {s.cliente}" if tarjeta
                                              else f"💵 {ETIQUETA_METODO.get(metodo, metodo)} reportado {pesos(monto)} – "
                                                   f"{s.cliente}"), cuerpo)
            except Exception:
                pass
            refrescar()
            st.session_state["n_cobro"] = st.session_state.get("n_cobro", 0) + 1     # formulario limpio
            st.session_state["aviso"] = ((f"Pago con tarjeta registrado. Folio {pid}. La oficina lo confirma cuando "
                                          "Clip deposite." if tarjeta else f"Pago de {pesos(monto)} registrado. Folio {pid}.")
                                         + ("" if metodo == "Efectivo" or tarjeta else " La oficina lo confirma con el banco."))

        with st.form(f"cobro_{st.session_state.get('n_cobro', 0)}_{metodo}"):
            if metodo == "Efectivo":
                monto = st.number_input("¿Cuánto te pagó en efectivo?", min_value=0.0, step=50.0, value=float(sugerido))
                motivo = st.text_input("Si cobraste otra cantidad, ¿por qué?",
                                       help="Obligatorio si el monto no es el que marca la app.")
            else:                                    # transferencia y tarjeta: el monto lo pone la app, no se edita
                monto, motivo = sugerido, ""
                st.markdown(_fechas_visible(f"Monto: **{pesos(sugerido)}**"))
            notas = st.text_input("Notas (opcional)")
            seguro = st.checkbox("Confirmo que recibí este pago" if metodo == "Efectivo"
                                 else "Confirmo que el cliente hizo el pago por este monto")
            enviar = st.form_submit_button("Registrar pago", type="primary", width="stretch")
        if enviar:
            if monto <= 0 or not seguro:
                st.error(_fechas_visible("Pon el monto y marca la casilla para confirmar."))
            elif abs(monto - sugerido) > 1 and not motivo.strip():
                st.error(_fechas_visible(f"Cobraste otra cantidad que {pesos(sugerido)}: escribe el motivo."))
            else:
                texto = " · ".join(x for x in (
                    f"Cobró otra cantidad (app decía {pesos(sugerido)}): {motivo.strip()}" if abs(monto - sugerido) > 1 else "",
                    notas.strip()) if x)
                if intentar_pago("coord", s, monto, metodo, guardar_coord, {"notas": texto}) != "pendiente":
                    st.rerun()
        panel_candado("coord", quien, guardar_coord)

    if not ec["liquidado"] and not ec["nada_hoy"] and not directo:
        with st.expander("💬 El cliente ya pagó o va a pagar directo a la oficina"):
            st.caption(_fechas_visible("Úsalo si el cliente dice que transfirió o que le paga a la oficina. No necesitas saber "
                       "el monto: la oficina lo confirma con el banco."))
            if st.button("Sí, pagó / paga directo a la oficina", key="pago_directo", width="stretch"):
                gg.agregar(SHEET_ID, "Bitacora", {
                    "Event ID": s.event_id, "Fecha servicio": fecha_servicio(s).isoformat(), "Cliente": s.cliente,
                    "Evento": EV_PAGO_DIRECTO, "Hora": ahora_iso(), "Coordinadora": quien,
                    "Hora programada": hhmm(s.fin)})
                refrescar()
                st.session_state["aviso"] = "Listo: la oficina confirmará el pago con el banco."
                st.rerun()

    s = s_dia                            # de aquí en adelante, el evento de hoy

    # ---------------- cierre
    st.subheader("8 · Terminar y cierre con el cliente")
    cierre = cierre_de(s)
    if cierre:
        st.success(_fechas_visible(f"✅ Cierre guardado. Firmó: {cierre.get('Nombre de quien firma')} · "
                   f"Satisfacción {cierre.get('Satisfacción')}"))
        return
    if not horas["llegada"]:
        st.info(_fechas_visible("Primero registra tu llegada (paso 2)."))
        return
    if not horas["salida"]:
        # Candado: no se termina un servicio con saldo por cobrar si no hay ningún pago registrado
        falta_pago = not ya_pagos and not directo and not ec["nada_hoy"] and not ec["liquidado"]
        if not falta_pago:
            if st.button("🏁 Terminamos el servicio", width="stretch"):
                gg.agregar(SHEET_ID, "Bitacora", {"Event ID": s.event_id, "Fecha servicio": fecha_servicio(s).isoformat(),
                                                  "Cliente": s.cliente, "Evento": "Salida", "Hora": ahora_iso(),
                                                  "Coordinadora": quien, "Hora programada": hhmm(s.fin)})
                refrescar()
                st.session_state["aviso"] = "Salida registrada. Ahora haz el cierre con el cliente."
                st.rerun()
            st.caption(_fechas_visible("Registra la salida al terminar y luego haz el cierre con el cliente."))
            return
        st.warning(_fechas_visible("🔒 No puedes terminar el servicio: no hay ningún pago registrado. "
                   "Registra el pago en el paso 7."))
        with st.expander("El cliente no pagó hoy: terminar con motivo"):
            st.caption(_fechas_visible("Úsalo solo si el cliente no pagó en el servicio (por ejemplo, transfiere mañana). "
                       "La oficina recibe el aviso y queda como pendiente de cobro."))
            motivo = st.text_area("¿Por qué no se cobró y cuándo va a pagar?", key="motivo_sin_pago")
            if st.button("🏁 Terminar sin cobro", key="fin_sin_pago", width="stretch"):
                if len(motivo.strip()) < 10:
                    st.error(_fechas_visible("Escribe el motivo completo (por qué no pagó y cuándo va a pagar)."))
                else:
                    gg.agregar(SHEET_ID, "Bitacora", {
                        "Event ID": s.event_id, "Fecha servicio": fecha_servicio(s).isoformat(),
                        "Cliente": s.cliente, "Evento": "Salida sin pago", "Hora": ahora_iso(),
                        "Coordinadora": quien, "Hora programada": hhmm(s.fin), "Notas": motivo.strip()})
                    try:
                        gg.enviar_correo(NOTIFICAR_A, f"🔒 Servicio terminado SIN pago – {s.cliente}",
                                         f"{quien} terminó el servicio sin registrar pago.\n\n"
                                         f"Cliente: {s.cliente}\nServicio: {s.tipo_servicio} · {hora}\n"
                                         f"Por cobrar: {pesos(ec['efectivo']) if ec['pendiente'] else 'sin monto en el calendario'}"
                                         f"\nMotivo: {motivo.strip()}\n\nRevísalo en: {APP_URL}\n")
                    except Exception:
                        pass
                    refrescar()
                    st.session_state["aviso"] = "Salida registrada sin cobro. La oficina dará seguimiento al pago."
                    st.rerun()
        return
    st.caption(_fechas_visible(f"🏁 Salida registrada a las {hhmm(horas['salida'])}"))
    formulario_cierre(s, quien, ec)


def ajustar_piezas(s, quien: str, hora: str) -> None:
    piezas = [c for c in s.conceptos if c.monto_unitario is not None
              and not (s.cobro_en_entrega and re.search(r"tapete|alfombra", c.texto, re.I))]
    if not piezas:
        return
    ajustes = [e for e in g.de_evento(tabla("Extras servicio"), s.event_id)
               if e.get("Tipo") == "Ajuste" and e.get("Estado") != "Rechazado"]
    with st.expander("🧮 Piezas: ¿se lavó todo lo cotizado?"):
        st.caption(_fechas_visible("Corrige la cantidad si el cliente agregó o quitó piezas. Si quitas piezas, la oficina "
                   "lo tiene que aprobar antes de bajar el cobro."))
        nuevos = {}
        for i, c in enumerate(piezas):
            ya = sum(g.numero(e.get("Cantidad")) for e in ajustes if e.get("Concepto") == c.texto)
            actual = c.cantidad + ya
            nuevos[i] = (c, actual, st.number_input(f"{c.texto} · cotizado {c.cantidad} · {pesos(c.monto_unitario)} c/u",
                                                     min_value=0.0, value=float(actual), step=1.0, key=f"pz_{i}"))
        if st.button("Guardar cantidades", key="pz_guardar"):
            gg = google()
            hubo = False
            for c, actual, nuevo in nuevos.values():
                delta = round(nuevo - actual, 2)
                if not delta:
                    continue
                hubo = True
                estado = "Aprobado" if delta > 0 else "Por aprobar"
                gg.agregar(SHEET_ID, "Extras servicio", {
                    "Event ID": s.event_id, "Fecha servicio": fecha_servicio(s).isoformat(), "Cliente": s.cliente,
                    "Concepto": c.texto, "Cantidad": delta, "Precio sin IVA": c.monto_unitario,
                    "Importe sin IVA": round(delta * c.monto_unitario, 2), "Tipo": "Ajuste", "Estado": estado,
                    "Registró": quien})
                if delta < 0:
                    try:
                        gg.enviar_correo(APROBADORES, f"⏳ Piezas quitadas por aprobar – {s.cliente}",
                                         f"{quien} bajó la cantidad de '{c.texto}' en {abs(delta):g} "
                                         f"({pesos(abs(delta) * c.monto_unitario)} sin IVA menos).\n"
                                         f"Cliente: {s.cliente} · {hora}\n\nAprueba o rechaza en: {APP_URL}\n")
                    except Exception:
                        pass
            if hubo:
                refrescar()
                st.session_state["aviso"] = "Cantidades guardadas."
                st.rerun()


def reducir_foto(f) -> tuple[bytes, str, str]:
    """Baja la foto a máx. 2000 px (sigue viéndose bien para redes) para no llenar la memoria."""
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else "jpg"
    try:
        from PIL import Image, ImageOps
        img = ImageOps.exif_transpose(Image.open(f))
        img.thumbnail((2000, 2000))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=85, optimize=True)
        img.close()
        return buf.getvalue(), "jpg", "image/jpeg"
    except Exception:
        return f.getvalue(), ext, f.type or "image/jpeg"


def fotos(s, sub: str, titulo: str) -> None:
    st.subheader(titulo)
    try:
        ya = fotos_guardadas(s.event_id, _nombre_carpeta(s), sub)
    except Exception:
        ya = 0
    if ya:
        st.success(_fechas_visible(f"✅ {ya} foto(s) de {sub.lower()} ya guardadas. Puedes agregar más."))
    kver = f"fotos_ver_{sub}"
    archivos = st.file_uploader(f"Toma o elige fotos ({sub.lower()}) · se guardan solas",
                                type=["jpg", "jpeg", "png", "heic", "webp"],
                                accept_multiple_files=True, key=f"fotos_{sub}_{st.session_state.get(kver, 0)}")
    if archivos:
        gg = google()
        with st.spinner(f"Guardando {len(archivos)} foto(s)…"):
            carpeta = carpeta_fotos(s, sub)
            n = gg.contar_archivos(carpeta)
            for i, f in enumerate(archivos, start=1):
                datos, ext, mime = reducir_foto(f)
                gg.subir(carpeta, f"{s.cliente} - {sub.lower()} - {n + i:02d}.{ext}", datos, mime)
                del datos
        fotos_guardadas.clear()
        st.session_state[kver] = st.session_state.get(kver, 0) + 1   # vacía el selector
        st.session_state["aviso"] = f"{len(archivos)} foto(s) de {sub.lower()} guardadas."
        st.rerun()


def formulario_cierre(s, quien: str, ec: dict) -> None:
    gg = google()
    tareas = tareas_de(s)
    # Recupera lo que ya había llenado (si salió del link y volvió a entrar)
    if not st.session_state.get("_borrador_cargado"):
        b = g.de_evento(tabla("Borradores cierre"), s.event_id)
        datos = {}
        if b:
            try:
                datos = json.loads(b[0].get("Datos") or "{}")
            except ValueError:
                datos = {}
        asignados = [x.strip() for a in g.de_evento(tabla("Asignaciones"), s.event_id)
                     for x in str(a.get("Personal", "")).split(",") if x.strip()]
        defaults = {"metros": s.metros, "banos": s.banos,
                    "operadores": asignados or ([quien] if quien in operadores() else [])}
        for k in CAMPOS_CIERRE:
            v = datos.get(k, defaults.get(k))
            if k == "operadores":
                v = [x for x in (v or []) if x in operadores()]
            if v is not None:
                st.session_state[k] = v
        for i, _ in enumerate(tareas):
            st.session_state[f"tarea_{i}"] = bool(datos.get(f"tarea_{i}", True))
        st.session_state["_borrador_cargado"] = True
        if datos:
            st.info(_fechas_visible("Recuperamos lo que ya habías llenado del cierre."))
    guarda = {"on_change": guardar_borrador, "args": (s.event_id,)}

    st.markdown(_fechas_visible("**Parte de la coordinadora**"))
    hechas = [t for i, t in enumerate(tareas) if st.checkbox(t, key=f"tarea_{i}", **guarda)]
    pendientes = st.text_area("¿Quedó algo pendiente?", key="pendientes", **guarda)
    c1, c2 = st.columns(2)
    metros = c1.text_input("Metros cuadrados", key="metros", **guarda)
    banos = c2.text_input("Baños", key="banos", **guarda)
    amueblado = c1.radio("Amueblado", ["Sí", "No"], horizontal=True, index=None, key="amueblado", **guarda)
    cristales = c2.text_input("Cristales", key="cristales", **guarda)
    otros = st.text_input("Otros", key="otros", **guarda)
    operadores_sel = st.multiselect("Operadores que fueron", operadores(), key="operadores", **guarda)

    st.divider()
    st.markdown(_fechas_visible("**Parte del cliente** — pásale el celular al cliente"))
    st.markdown(_fechas_visible(f"Servicio: **{md(s.tipo_servicio)}**  \nTotal del servicio: **{pm(ec['base'])} + IVA**  \n"
                f"Pendiente: **{pm(ec['efectivo'])}** en efectivo o **{pm(ec['transferencia'])}** con transferencia"))
    satis = st.radio("¿Qué tan satisfecho(a) queda con el servicio?", CARAS, horizontal=True, index=None, key="satis", **guarda)
    trato = st.radio("El trato del operador fue:", CARAS, horizontal=True, index=None, key="trato", **guarda)
    agendar = st.radio("¿Le gustaría agendar de nuevo en…?", list(negocio.INTERVALOS), horizontal=True,
                       index=None, key="agendar", **guarda)
    comentarios = st.text_area("Comentarios", key="comentarios", **guarda)
    nombre = st.text_input("Su nombre", key="nombre_firma", **guarda)
    st.caption(_fechas_visible(TEXTO_LEGAL))
    st.markdown(_fechas_visible(f"[Aviso de privacidad]({PRIVACIDAD_URL}) · [Términos y condiciones]({TERMINOS_URL})"))
    st.markdown(_fechas_visible("**Firme aquí con el dedo** y luego toque *Usar esta firma*"))
    png = recuadro_firma("firma_cliente")

    if st.button("Guardar cierre", type="primary", width="stretch"):
        faltan = [n for n, v in {"satisfacción": satis, "trato": trato, "nombre": nombre.strip(), "firma": png}.items()
                  if not v]
        if faltan:
            st.error(_fechas_visible("Falta: " + ", ".join(faltan) + "."))
            return
        with st.spinner("Guardando…"):
            raiz = CIERRES_FOLDER_ID or gg.carpeta("CIERRES CleanTox")
            fid = gg.subir(gg.carpeta(fecha_servicio(s).strftime("%Y-%m"), raiz),
                           f"{fecha_servicio(s).isoformat()} {s.cliente} - firma.png", png, "image/png")
            gg.agregar(SHEET_ID, "Cierres", {
                "Event ID": s.event_id, "Fecha servicio": fecha_servicio(s).isoformat(), "Cliente": s.cliente,
                "Teléfono": s.telefono, "Tipo de servicio": s.tipo_servicio, "Metros": metros, "Baños": banos,
                "Amueblado": amueblado or "", "Cristales": cristales, "Otros": otros,
                "Tareas hechas": " | ".join(hechas),
                "Tareas pendientes": " | ".join([t for t in tareas if t not in hechas] + ([pendientes] if pendientes else [])),
                "Operadores": ", ".join(operadores_sel), "Coordinadora": quien, "Satisfacción": satis, "Trato": trato,
                "Agendar de nuevo": agendar or "", "Comentarios": comentarios, "Nombre de quien firma": nombre.strip(),
                "Firma (archivo)": fid, "Total sin IVA": ec["base"], "Pendiente sin IVA": ec["pendiente"]})
            if satis != CARAS[0] or trato != CARAS[0]:
                try:
                    gg.enviar_correo(ALERTAS_CALIFICACION, f"⚠️ Calificación baja – {s.cliente}",
                                     f"Cliente: {s.cliente} ({s.telefono})\nServicio: {s.tipo_servicio} · "
                                     f"{fecha_servicio(s):%d/%m/%Y}\nSatisfacción: {satis}   Trato: {trato}\n"
                                     f"Comentarios: {comentarios or '—'}\nCoordinadora: {quien}\n"
                                     f"Operadores: {', '.join(operadores_sel)}\n\nLlámale hoy. App: {APP_URL}\n")
                except Exception:
                    pass
        refrescar()
        st.session_state["aviso"] = "¡Cierre guardado! Gracias."
        st.balloons()
        st.rerun()


# =================================================================== COMPROBANTE (cliente)

def vista_comprobante(qp) -> None:
    st.image("logo.png", width=200)
    if not enlaces.verificar_comprobante(LINK_SECRET, qp.get("c", ""), qp.get("k", "")):
        st.error(_fechas_visible("Este enlace no es válido."))
        st.stop()
    ev = evento(qp["c"])
    if not ev:
        st.error(_fechas_visible("No encontramos este servicio. Escríbanos al 56 2169 1600."))
        st.stop()
    s = parsear_evento(ev)
    c = cierre_de(s)
    ec = cuenta(s)
    st.title("Comprobante de servicio")
    st.markdown(_fechas_visible(f"**{md(s.cliente)}**  \n{fecha_servicio(s):%d/%m/%Y} · {md(s.tipo_servicio)}  \n{md(s.direccion)}"))
    if c:
        st.subheader("Trabajos realizados")
        for t in [x for x in c.get("Tareas hechas", "").split(" | ") if x]:
            st.markdown(_fechas_visible(f"- {md(t)}"))
    extras_ok = [e for e in g.de_evento(tabla("Extras servicio"), s.event_id) if e.get("Estado") == "Aprobado"]
    if extras_ok:
        st.subheader("Trabajos adicionales")
        for e in extras_ok:
            n = g.numero(e.get("Cantidad"))
            st.markdown(_fechas_visible(f"- {'Menos: ' if n < 0 else ''}{md(e.get('Concepto'))} × {abs(n):g}"))
    st.subheader("Pagos")
    pagado = sum(p["Monto"] for p in g.pagos_de_evento(tabla("Pagos"), s.event_id)) + (s.anticipo or 0)
    st.markdown(_fechas_visible(f"Pagado: **{pm(pagado)}**"))
    if ec["liquidado"]:
        st.success(_fechas_visible("✅ Servicio liquidado"))
    elif ec["pendiente"] is not None:
        st.markdown(_fechas_visible(f"Saldo pendiente: **{pm(ec['transferencia'])}**"))
    if c:
        st.subheader("Conformidad")
        st.markdown(_fechas_visible(f"Satisfacción: {c.get('Satisfacción')} · Trato: {c.get('Trato')}  \n"
                    f"Comentarios: {md(c.get('Comentarios') or '—')}  \nFirmó: **{md(c.get('Nombre de quien firma'))}**"))
        try:
            st.image(google().descargar(c.get("Firma (archivo)")), width=260)
        except Exception:
            pass
        st.caption(_fechas_visible(TEXTO_LEGAL))
    st.markdown(_fechas_visible(f"[Aviso de privacidad]({PRIVACIDAD_URL}) · [Términos y condiciones]({TERMINOS_URL})"))
    st.caption(_fechas_visible("CleanTox · Servicios de limpieza profunda · WhatsApp 56 2169 1600"))


# =================================================================== OFICINA

def usuario_oficina() -> str:
    if MODO_LOCAL:
        return "local"
    if not st.user.get("is_logged_in", False):
        st.image("logo.png", width=260)
        st.title("Servicios")
        st.write(_fechas_visible("Acceso para la oficina con tu cuenta **@cleantox.mx**."))
        if st.button("Iniciar sesión con Google", type="primary"):
            st.login()
        st.stop()
    correo = (st.user.get("email") or "").lower()
    if correo not in ADMINS and not ROL_EXPLICITO(correo) and not almacen_revision.permiso(correo):
        st.error(_fechas_visible(f"La cuenta {correo} no tiene acceso."))
        if st.button("Cerrar sesión"):
            st.logout()
        st.stop()
    return correo


def puede_aprobar(usuario: str) -> bool:
    return MODO_LOCAL or usuario in APROBADORES


def ROL_EXPLICITO(usuario: str) -> str:
    if usuario in DUENAS:
        return "dueña"
    if usuario in ADMINISTRACION:
        return "administración"
    if usuario in OPERACIONES:
        return "operaciones"
    if usuario in RRHH:
        return "rrhh"
    return ""


def rol(usuario: str) -> str:
    """dueña / administración / operaciones. Quien está en ADMINS sin rol se trata como administración."""
    if MODO_LOCAL:
        return st.session_state.get("rol_prueba", "dueña")
    return ROL_EXPLICITO(usuario) or ("administración" if usuario in ADMINS else "almacen")


def es_duena(usuario: str) -> bool:
    return rol(usuario) == "dueña"


# Pantallas que ve cada rol (orden = orden en el menú)
PANTALLAS = {
    "dueña": {"📅 Agenda": None, "🏠 Tablero": "tablero", "📈 Resultados": "resultados", "💰 Dinero": "dinero",
              "📒 Balance": "balance", "🎯 Indicadores": "indicadores", "📊 Resumen del mes": "resumen",
              "🚐 Plan": "plan", "💳 Cobranza": "cobranza", "🧾 Gastos": "gastos", "📞 Recompra": "recompra",
              "🕒 Asistencia": "asistencia"},
    # Sin encargado de operaciones (Ian ya no está), administración también arma el plan de mañana.
    "administración": {"📅 Agenda": None, "🚐 Plan de mañana": "plan", "💰 Cobranza": "cobranza",
                       "🧾 Gastos": "gastos", "📞 Recompra": "recompra", "🕒 Asistencia": "asistencia"},
    "operaciones": {"📅 Agenda": None, "🚐 Plan de mañana": "plan", "🧾 Gastos": "gastos"},
    # rrhh: registra gastos pero no aprueba; ve cobranza y recompra; no ve la hoja Central
    "rrhh": {"📅 Agenda": None, "🚐 Plan de mañana": "plan", "💰 Cobranza": "cobranza",
             "🧾 Gastos": "gastos", "📞 Recompra": "recompra"},
}


DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


@st.cache_data(ttl=120, max_entries=8, show_spinner="Leyendo agenda…")
def eventos_semana(lunes: date) -> list[dict]:
    a = datetime.combine(lunes, datetime.min.time(), tzinfo=TZ)
    return google().eventos(CALENDAR_ID, a, a + timedelta(days=7))


def servicios_semana(lunes: date) -> list:
    out = [parsear_evento(ev, "Servicios CleanTox") for ev in eventos_semana(lunes) if es_servicio(ev)]
    return sorted(out, key=lambda s: s.inicio or datetime.max.replace(tzinfo=TZ))


def lunes_de(d: date) -> date:
    return d - timedelta(days=d.weekday())


def ir(**cambios) -> None:
    for k, v in cambios.items():
        if v is None:
            st.query_params.pop(k, None)
        else:
            st.query_params[k] = v
    st.rerun()


def corto(nombre: str) -> str:
    p = nombre.split()
    n = 2
    while n < len(p) and p[n - 1].lower() in ("de", "del", "la", "las", "los", "y"):
        n += 1
    return " ".join(p[:n]) if p else nombre


def estado_chip(s, ec: dict, retraso: bool, sabado: bool) -> tuple[str, str]:
    if sabado:
        return "reag", "🔁 por reagendar"
    if retraso:
        return "tarde", ("Sin llegada · " + pesos0(ec["pendiente"]) if ec["pendiente"] else "sin llegada")
    if ec["nada_hoy"]:
        return "ent", "🚚 en entrega"
    if ec["pendiente"] is None:
        return ("dir", "💬 paga a oficina") if pago_directo(s) else ("nada", "sin monto · preguntar")
    if ec["liquidado"]:
        return "liq", "✅ liquidado"
    if pago_directo(s):
        return "dir", "💬 paga a oficina"
    return "pend", "Falta " + pesos0(ec["pendiente"])


def vista_oficina() -> None:
    usuario = usuario_oficina()
    qp = st.query_params
    mi_rol = rol(usuario)
    pantallas = dict(PANTALLAS.get(mi_rol, {}))
    acceso_almacen = almacen_revision.permiso(usuario) if not MODO_LOCAL else ""
    if acceso_almacen:
        pantallas["📦 Almacén"] = "almacen"

    nuevas = 0
    if mi_rol not in ("operaciones", "almacen") and qp.get("vista") != "almacen":
        nuevas = contar_novedades(usuario)
        pantallas = {**pantallas, "🔔 Novedades": "novedades"}
    vista = qp.get("vista")
    if vista not in pantallas.values():          # pantalla que su rol no ve -> agenda
        vista = "almacen" if mi_rol == "almacen" else None

    # En el celular el menú lateral se abre con "☰ Menú" (arriba a la izquierda); hay que dejarle espacio
    st.markdown(_fechas_visible("<style>@media (max-width:768px){.block-container,[data-testid='stMainBlockContainer']"
                "{padding-top:4rem!important}}</style>"), unsafe_allow_html=True)
    if st.session_state.pop("_cerrar_menu", False):     # en el celular, cerrar el menú tras elegir pantalla
        n = st.session_state["_n_menu"] = st.session_state.get("_n_menu", 0) + 1   # distinto cada vez
        js = ("if(window.innerWidth<=768){const b=document.querySelector(\"[data-testid='stSidebarCollapseButton'] "
              "button\")||document.querySelector(\"[data-testid='stSidebarCollapseButton']\");if(b)b.click();}")
        st.html(f"<script>/*{n}*/" + js + "</script>", unsafe_allow_javascript=True)

    with st.sidebar:
        st.image("logo.png", width=150)
        st.caption(_fechas_visible(f"{usuario} · {mi_rol}"))
        if MODO_LOCAL:
            st.selectbox("Probar como", list(PANTALLAS), key="rol_prueba")
        for nombre, v in pantallas.items():
            etiqueta = f"{nombre} ({nuevas})" if v == "novedades" and nuevas else nombre
            activa = v == vista
            if st.button(etiqueta, width="stretch", key=f"side_{v}",
                         type="primary" if activa and not qp.get("ver") else "secondary"):
                st.session_state["_cerrar_menu"] = True
                ir(vista=v, ver=None)
        st.divider()
        if st.button("🔄 Recargar datos", width="stretch"):
            st.cache_data.clear()
            st.rerun()
        if es_duena(usuario):
            st.link_button("Abrir hoja CleanTox Central", f"https://docs.google.com/spreadsheets/d/{SHEET_ID}",
                           width="stretch")
            if st.button("💼 Actualizar nómina en Central", width="stretch"):
                with st.spinner("Leyendo la nómina…"):
                    n = nomina.actualizar(google(), nomina.archivos_recientes(archivos, hoy()), SHEET_ID)
                st.success(_fechas_visible(f"Listo: {n} renglones en la pestaña 'Nómina'."))
            if ALMACEN.activo and st.button("📦 Traer compras de almacén", width="stretch"):
                try:
                    with st.spinner("Revisando compras de almacén…"):
                        r = almacen.importar_compras(ALMACEN, google(), SHEET_ID, hoy(), g)
                    refrescar()
                    st.success(_fechas_visible(f"Gastos nuevos: {r['nuevos']} · ligados a uno que ya estaba: {r['ligar']} · "
                               f"cancelados: {r['cancelar']}"))
                except almacen.ErrorAlmacen as e:
                    st.error(_fechas_visible(str(e)))
            if st.button("🔌 Probar conexión con almacén", width="stretch"):
                if not ALMACEN.activo:
                    st.info(_fechas_visible("Falta poner ALMACEN_API_KEY en los secretos de la app (te la da Mitzi)."))
                else:
                    try:
                        ALMACEN.ping()
                        st.success(_fechas_visible("✅ Conectada con la app de almacén."))
                    except almacen.ErrorAlmacen as e:
                        st.error(_fechas_visible(str(e)))
            if st.button("📊 Actualizar reporte semanal", width="stretch"):
                with st.spinner("Armando reporte…"):
                    actualizar_reporte()
                st.success(_fechas_visible("Listo: pestaña 'Reporte semanal'."))
        if not MODO_LOCAL and st.button("Cerrar sesión", width="stretch"):
            st.logout()

    if not qp.get("ver"):
        if nuevas and vista != "novedades":
            if st.button(f"🔔 Tienes {nuevas} novedad{'es' if nuevas != 1 else ''} sin ver", type="tertiary"):
                ir(vista="novedades", ver=None)

    if acceso_almacen and (mi_rol == "almacen" or vista == "almacen"):
        ct_almacen.mostrar()
        return
    st.session_state["_con_anio"] = vista in ("global", "dinero", "resultados", "indicadores") and es_duena(usuario)
    if st.session_state["_con_anio"]:
        selector_anio()
    if qp.get("ver"):
        ficha(qp["ver"], usuario)
    elif vista == "recompra":
        vista_recompra(usuario)
    elif vista == "plan":
        vista_plan(usuario)
    elif vista == "cobranza":
        vista_cobranza(usuario)
    elif vista == "novedades":
        vista_novedades(usuario)
    elif vista in ("global", "dinero") and es_duena(usuario):
        vista_dinero(usuario)
    elif vista == "tablero" and es_duena(usuario):
        vista_tablero(usuario)
    elif vista == "balance" and es_duena(usuario):
        vista_balance(usuario)
    elif vista == "resultados" and es_duena(usuario):
        vista_resultados(usuario)
    elif vista == "indicadores" and es_duena(usuario):
        vista_indicadores(usuario)
    elif vista == "resumen" and es_duena(usuario):
        vista_resumen(usuario)
    elif vista == "gastos":
        vista_gastos(usuario)
    elif vista == "asistencia":
        vista_asistencia(usuario)
    else:
        vista_agenda(usuario)


# ------------------------------------------------------------------ plan de mañana (Ian)

CAMIONETAS = ["Avanza", "Hyundai 1", "Hyundai 2"]


def siguiente_dia_laboral(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() == 5:          # sábado no se trabaja
        d += timedelta(days=1)
    return d


@st.cache_data(ttl=300, show_spinner=False)
def tecnicos_lavado() -> set[str]:
    filas = google().leer_tabla(SHEET_ID, "Personal")
    return {f.get("Nombre", "").strip() for f in filas
            if "lavado" in str(f.get("Puesto", "")).lower() and f.get("Nombre", "").strip()
            and str(f.get("Activo (SI/NO)", "SI")).strip().upper() != "NO"}


def choferes() -> list[str]:
    filas = google().leer_tabla(SHEET_ID, "Personal")
    ch = sorted({f.get("Nombre", "").strip() for f in filas
                 if "chofer" in str(f.get("Puesto", "")).lower() and f.get("Nombre", "").strip()
                 and str(f.get("Activo (SI/NO)", "SI")).strip().upper() != "NO"})
    return ch or operadores()


def etiqueta(s) -> str:
    """'LAV y REC Luz María Arce' / 'PRE Edith Zariñana 140m²' como lo escribe Ian."""
    t = re.sub(r"^[^\wÁÉÍÓÚÑáéíóúñ]+", "", s.titulo_original or "").replace("\n", " ")
    t = re.sub(r"[✅️⭐]", "", t)
    primera = (s.cliente.split() or [""])[0]
    i = t.find(primera) if primera else -1
    codigo = re.sub(r"[\s,;/\-]+$", "", t[:i]).strip() if i > 0 else " ".join(s.codigos)
    metros = ""
    if s.metros and not codigo.upper().startswith(("LAV", "ENT", "REC", "TAP")):
        metros = f" {s.metros.replace(' ', '')}m²"
    return f"{codigo} {s.cliente}{metros}".strip()


def maps_lugar(direccion: str) -> str:
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(direccion)


def maps_ruta(direcciones: list[str]) -> str:
    dirs = [d for d in direcciones if d][:10]
    if not dirs:
        return ""
    q = {"api": "1", "travelmode": "driving", "destination": dirs[-1]}
    if len(dirs) > 1:
        q["waypoints"] = "|".join(dirs[:-1])
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(q)


def bloque_copiar(titulo: str, texto: str, key: str) -> None:
    st.markdown(_fechas_visible(f"**{titulo}**"))
    st.code(texto, language=None, wrap_lines=True)
    st.link_button("Abrir en WhatsApp", "https://wa.me/?text=" + urllib.parse.quote(texto), width="stretch")


CUPO_DEFECTO = {"Avanza": 6, "Hyundai 1": 9, "Hyundai 2": 9}
CODIGOS_TAPETE = {"ENT", "REC", "TAP", "ENTTAP", "RECTAP", "RECOLECCION", "RECOLECCIÓN"}


def es_tapete(s) -> bool:
    return bool(s.codigos) and s.codigos[0].upper() in CODIGOS_TAPETE


def es_lavado(s) -> bool:
    return bool(s.codigos) and s.codigos[0].upper().startswith(("LAV", "ASP", "VAP", "TEF", "SAN"))


def ubicar(direcciones: list[str]) -> dict[str, tuple[float, float] | None]:
    """Coordenadas de cada dirección; usa lo ya guardado en 'Ubicaciones' y busca lo que falte."""
    guardadas = {f.get("Dirección", ""): f for f in tabla("Ubicaciones")}
    res, nuevas = {}, []
    for d in direcciones:
        f = guardadas.get(d)
        c = (g.numero(f["Lat"]), g.numero(f["Lon"])) if f and f.get("Lat") not in ("", None) else None
        if c and rutas.en_zona(c):
            res[d] = c
        elif f and f.get("Fuente") == rutas.FALLO:
            res[d] = None                      # ya se intentó con la versión actual y no se encontró
        else:
            nuevas.append(d)                   # nueva, fuera de zona o falló con la versión anterior
    if nuevas:
        gg = google()
        barra = st.progress(0.0, text="Ubicando direcciones en el mapa…")
        for i, d in enumerate(nuevas, 1):
            c, fuente = rutas.geocodificar(d)
            res[d] = c
            try:
                datos_u = {"Dirección": d, "Lat": c[0] if c else "", "Lon": c[1] if c else "", "Fuente": fuente}
                previo = guardadas.get(d)
                if previo:
                    gg.actualizar(SHEET_ID, "Ubicaciones", previo["_fila"], datos_u)
                else:
                    gg.agregar(SHEET_ID, "Ubicaciones", datos_u)
            except Exception:
                pass
            barra.progress(i / len(nuevas), text=f"Ubicando direcciones… {i}/{len(nuevas)}")
        barra.empty()
        refrescar()
    return res


def vista_plan(usuario: str) -> None:
    try:
        por_defecto = date.fromisoformat(st.query_params.get("dia", "")) if st.query_params.get("dia") \
            else siguiente_dia_laboral(hoy())
    except ValueError:
        por_defecto = siguiente_dia_laboral(hoy())
    st.subheader("🚐 Plan de mañana")
    dia = st.date_input("Día", value=por_defecto, format="DD/MM/YYYY")
    if dia.weekday() == 5:
        st.info(_fechas_visible("Es sábado: no se trabaja. Los servicios de sábado son reagendados."))
    servicios = [parsear_evento(ev, "Servicios CleanTox") for ev in eventos_dia(dia) if es_servicio(ev)]
    servicios = [s for s in servicios if "PAG" not in s.codigos]
    servicios.sort(key=lambda s: s.inicio or datetime.max.replace(tzinfo=TZ))
    if not servicios:
        st.info(_fechas_visible("No hay servicios ese día en el calendario."))
        return

    guardadas = {a.get("Event ID"): a for a in tabla("Asignaciones")}
    gente = operadores()
    st.caption(_fechas_visible(f"{DIAS[dia.weekday()]} {dia.day} {MESES[dia.month - 1]} · {len(servicios)} servicios. "
               "En cada servicio elige primero a la **coordinadora** y después al resto."))

    hist = dotacion.historial(tabla("Asignaciones"), tabla("Cierres"), tabla("Bitacora"))
    plan = []
    for s in servicios:
        a = guardadas.get(s.event_id, {})
        kp = f"pl_p_{s.event_id}"
        if kp not in st.session_state:
            st.session_state[kp] = [x.strip() for x in str(a.get("Personal", "")).split(",") if x.strip() in gente]
        with st.container(border=True):
            st.markdown(_fechas_visible(md(f"**{hhmm(s.inicio)} · {etiqueta(s)}**")))
            if s.direccion:
                st.caption(_fechas_visible(md(f"📍 {s.direccion}")))
            if not es_tapete(s):
                rec = dotacion.recomendar(hist, s.tipo_servicio, s.metros, s.banos)
                datos_s = " · ".join(x for x in (f"{s.metros} m²" if s.metros else "",
                                                 f"{s.banos} baños" if s.banos else "") if x)
                st.caption(_fechas_visible(md((f"📐 {datos_s} — " if datos_s else "") +
                              dotacion.texto(rec, s.tipo_servicio, s.metros, s.banos))))
            personas = st.multiselect("Personal", gente, key=kp, placeholder="Coordinadora y equipo")
        plan.append({"s": s, "personas": personas, "cam": None, "parada": None})

    # --- Rutas: por camioneta, el chofer y las paradas en el orden en que se tocan
    st.markdown(_fechas_visible("#### 🗺️ Rutas"))
    st.caption(_fechas_visible("En cada camioneta toca los servicios **en el orden de la ruta**: el primero que toques es la "
               "1ª parada, el segundo la 2ª, etc. Para cambiar el orden, quita el servicio (✕) y vuelve a agregarlo."))
    por_id = {p["s"].event_id: p for p in plan}
    nombre_parada = lambda eid: f"{hhmm(por_id[eid]['s'].inicio)} {etiqueta(por_id[eid]['s'])}"

    activas = st.multiselect("Camionetas que salen", CAMIONETAS, default=CAMIONETAS, key=f"pl_act_{dia}")
    with st.expander("Cupo de cada camioneta (personas sin contar al chofer)"):
        cupo = {c: int(st.number_input(c, 1, 15, CUPO_DEFECTO.get(c, 9), key=f"pl_cupo_{c}")) for c in CAMIONETAS}
    if st.button("✨ Sugerir rutas", width="stretch",
                 help="Reparte los servicios (sin tapetes) por zona y turno. Después puedes ajustar a mano."):
        candidatos = [p["s"] for p in plan if not es_tapete(p["s"])]
        coords = ubicar(sorted({s.direccion for s in candidatos if s.direccion}) + [rutas.BODEGA_DIRECCION])
        base = coords.get(rutas.BODEGA_DIRECCION) or rutas.BODEGA_RESPALDO
        datos = []
        for s in candidatos:
            n = len(st.session_state.get(f"pl_p_{s.event_id}", []))
            ini = s.inicio.astimezone(TZ) if s.inicio else None
            datos.append({"id": s.event_id, "pos": coords.get(s.direccion), "nombre": s.cliente,
                          "hora": ini.hour * 60 + ini.minute if ini else 9 * 60,
                          "personas": n or (1 if es_lavado(s) else
                                            (dotacion.recomendar(hist, s.tipo_servicio, s.metros, s.banos)
                                             or {"personas": 3})["personas"])})
        sug, avisos = rutas.sugerir(datos, activas, cupo, base)
        st.session_state["pl_sugerencia"] = {"dia": dia.isoformat(), "rutas": sug, "avisos": avisos}
        st.rerun()
    sug = st.session_state.get("pl_sugerencia")
    if sug and sug.get("dia") == dia.isoformat():
        if sug.get("rutas") is not None:
            for cam in CAMIONETAS:
                st.session_state[f"pl_r_{dia}_{cam}"] = list(sug["rutas"].get(cam, []))
            sug["rutas"] = None              # ya se aplicó; los avisos se quedan visibles
        with st.expander("✨ Rutas sugeridas: revisa y ajusta", expanded=True):
            st.caption(_fechas_visible("Personal sin asignar se calculó como 1 persona en lavados y 3 en limpiezas. "
                       "Las entregas y recolecciones de tapete no se incluyeron: agrégalas a mano si van en ruta."))
            for a in sug["avisos"]:
                st.markdown(_fechas_visible(md(f"- {a}")))
    for cam in CAMIONETAS:
        kr = f"pl_r_{dia}_{cam}"
        if kr not in st.session_state:
            mias = [a for a in guardadas.values() if a.get("Camioneta") == cam and a.get("Event ID") in por_id]
            mias.sort(key=lambda a: (g.numero(a.get("Parada")) or 99,
                                     por_id[a["Event ID"]]["s"].inicio or datetime.max.replace(tzinfo=TZ)))
            st.session_state[kr] = [a["Event ID"] for a in mias]
    elegidos_en = {cam: list(st.session_state.get(f"pl_r_{dia}_{cam}", [])) for cam in CAMIONETAS}
    chofer_de = {}
    for cam in CAMIONETAS:
        if cam not in activas:
            st.session_state[f"pl_r_{dia}_{cam}"] = []
            continue
        otros = {e for c, lst in elegidos_en.items() if c != cam for e in lst}
        opciones = [e for e in por_id if e not in otros]
        kr = f"pl_r_{dia}_{cam}"
        st.session_state[kr] = [e for e in st.session_state.get(kr, []) if e in opciones]
        with st.container(border=True):
            kch = f"pl_ch_{dia}_{cam}"
            if kch not in st.session_state:
                prev = next((a.get("Chofer") for a in guardadas.values()
                             if a.get("Camioneta") == cam and a.get("Fecha servicio") == dia.isoformat()), "")
                st.session_state[kch] = prev if prev in ([""] + choferes()) else ""
            c1, c2 = st.columns([1, 2], vertical_alignment="center")
            c1.markdown(f"**🚐 {cam}**")
            chofer_de[cam] = c2.selectbox("Chofer", [""] + choferes(), key=kch, label_visibility="collapsed",
                                          format_func=lambda x: x or "— sin chofer —")
            ruta = st.multiselect("Paradas en orden", opciones, key=kr, format_func=_fechas_etiqueta(nombre_parada),
                                  placeholder="Toca la 1ª parada, luego la 2ª…")
            if ruta:
                st.caption(_fechas_visible("  \n".join(md(f"**{n}ª** · {nombre_parada(e)}") for n, e in enumerate(ruta, 1))))
            for n, e in enumerate(ruta, 1):
                por_id[e]["cam"], por_id[e]["parada"] = cam, n
    sin_ruta = [p["s"].cliente for p in plan if not p["cam"]]
    if sin_ruta:
        st.caption(_fechas_visible(md("Sin camioneta: " + ", ".join(sin_ruta))))

    # avisos
    cuenta: dict[str, list[str]] = {}
    for p in plan:
        for x in p["personas"]:
            cuenta.setdefault(x, []).append(p["s"].cliente)
    tipo_de = {p["s"].cliente: es_lavado(p["s"]) for p in plan}
    tecnicos = tecnicos_lavado()
    # Solo los técnicos de lavado (Puesto con "lavado" en Personal) hacen más de un servicio al día,
    # y solo lavados (hasta 3). Cualquier otra persona en 2 servicios es un error.
    dobles = {k: v for k, v in cuenta.items() if len(v) > 1 and (
        k not in tecnicos or not all(tipo_de.get(c) for c in v) or len(v) > 3)}
    if dobles:
        st.warning(_fechas_visible("Revisa: estas personas quedaron en más de un servicio. Solo los técnicos de lavado "
                   f"({', '.join(sorted(tecnicos)) or 'ninguno en Personal'}) pueden hacer varios, y solo lavados "
                   "(máximo 3): " + "; ".join(f"{k} ({', '.join(v)})" for k, v in dobles.items())))
    sin = [p["s"].cliente for p in plan if not p["personas"] and (p["s"].codigos[:1] or [""])[0] not in ("ENT", "REC", "TAP", "ENTTAP")]
    st.caption(_fechas_visible(f"👥 {len(cuenta)} personas asignadas · sin personal: {', '.join(sin) or 'ninguno'}"))

    if st.button("💾 Guardar plan", type="primary", width="stretch"):
        gg = google()
        with st.spinner("Guardando…"):
            gg.asegurar_tabla(SHEET_ID, "Asignaciones")       # agrega columnas nuevas (Tipo, Metros…)
            for p in plan:
                s = p["s"]
                datos = {"Fecha servicio": dia.isoformat(), "Event ID": s.event_id, "Cliente": s.cliente,
                         "Servicio": etiqueta(s), "Personal": ", ".join(p["personas"]),
                         "Coordinadora": p["personas"][0] if p["personas"] else "",
                         "Camioneta": p["cam"] or "", "Chofer": chofer_de.get(p["cam"] or "", ""),
                         "Parada": p["parada"] or "",
                         "Tipo": dotacion.tipo_base(s.tipo_servicio), "Metros": s.metros, "Baños": s.banos,
                         "Personas": len(p["personas"]),
                         "Registró": usuario, "Registrado": datetime.now(TZ).strftime("%Y-%m-%d %H:%M")}
                previo = guardadas.get(s.event_id)
                if previo:
                    gg.actualizar(SHEET_ID, "Asignaciones", previo["_fila"],
                                  {k: v for k, v in datos.items() if k != "Event ID"})
                else:
                    gg.agregar(SHEET_ID, "Asignaciones", datos)
        refrescar()
        st.success(_fechas_visible("Plan guardado."))
        aviso = mandar_dia_a_almacen(dia)
        if aviso:
            st.caption(_fechas_visible(aviso))

    st.divider()
    st.markdown(_fechas_visible("#### Mensajes para copiar"))
    # 1) equipo
    equipo = "\n\n".join(f"{etiqueta(p['s'])}\n\n" + "\n".join(p["personas"])
                          for p in plan if p["personas"])
    if equipo:
        bloque_copiar("1 · Equipo por servicio (grupo de operaciones)", equipo, "eq")
    # 2) camionetas
    lineas = []
    for cam in CAMIONETAS:
        mios = sorted([p for p in plan if p["cam"] == cam], key=lambda p: p["parada"])
        if not mios:
            continue
        lineas.append(f"🚐 *{cam}*" + (f" – {chofer_de[cam]}" if chofer_de.get(cam) else ""))
        for p in mios:
            lineas.append(f"{p['parada']}) {hhmm(p['s'].inicio)} {etiqueta(p['s'])}: {', '.join(p['personas']) or '—'}")
        lineas.append("")
    if lineas:
        bloque_copiar("2 · Equipo en cada camioneta", "\n".join(lineas).strip(), "cam")
    # 3) ruta de cada chofer
    for cam in CAMIONETAS:
        mios = sorted([p for p in plan if p["cam"] == cam], key=lambda p: p["parada"])
        if not mios:
            continue
        txt = [f"Ruta {cam} – {DIAS[dia.weekday()]} {dia.day} {MESES[dia.month - 1]}", ""]
        for n, p in enumerate(mios, 1):
            s = p["s"]
            txt.append(f"{n}ª parada · {hhmm(s.inicio)} {etiqueta(s)}")
            if s.direccion:
                txt.append(f"📍 {s.direccion}")
                txt.append(maps_lugar(s.direccion))
            if p["personas"]:
                txt.append(f"👥 {', '.join(p['personas'])}")
            txt.append("")
        ruta = maps_ruta([p["s"].direccion for p in mios])
        if ruta and len(mios) > 1:
            txt.append(f"🗺️ Ruta completa: {ruta}")
        bloque_copiar(f"3 · Ruta para el chofer de {cam}" + (f" ({chofer_de[cam]})" if chofer_de.get(cam) else ""),
                      "\n".join(txt).strip(), f"ruta_{cam}")
    # 4) mensaje a cada coordinadora (un toque: abre WhatsApp con el mensaje escrito)
    con_coord = [p for p in plan if p["personas"]]
    if con_coord:
        st.markdown(_fechas_visible("**4 · Mensaje a cada coordinadora**"))
        st.caption(_fechas_visible("Abre esta pantalla en el celular de operaciones. Cada botón abre el chat de la coordinadora "
                   "con su mensaje listo: solo toca enviar."))
        tels = telefonos_personal()
        for p in con_coord:
            s, coord = p["s"], p["personas"][0]
            link = enlaces.crear_link(APP_URL, LINK_SECRET, s.event_id, dia)
            texto = mensaje_coordinadora(coord, dia, etiqueta(s), hhmm(s.inicio), s.direccion,
                                         p["personas"][1:], p["cam"] or "", chofer_de.get(p["cam"] or "", ""), link)
            tel = tels.get(coord.strip())
            if tel:
                st.link_button(f"📲 Enviar a {coord.strip()} · {hhmm(s.inicio)} {s.cliente}",
                               f"https://wa.me/52{tel}?text=" + urllib.parse.quote(texto), width="stretch")
            else:
                st.warning(_fechas_visible(f"Falta el teléfono de {coord.strip()} en la pestaña Personal (columna Teléfono)."))
                st.link_button(f"📲 Elegir chat para {coord.strip()} · {s.cliente}",
                               "https://wa.me/?text=" + urllib.parse.quote(texto), width="stretch")


def vista_agenda(usuario: str) -> None:
    try:
        lunes = date.fromisoformat(st.query_params.get("sem", "")) if st.query_params.get("sem") else lunes_de(hoy())
    except ValueError:
        lunes = lunes_de(hoy())
    lunes = lunes_de(lunes)
    domingo = lunes + timedelta(days=6)

    servicios = servicios_semana(lunes)
    bit = tabla("Bitacora")
    ahora = datetime.now(TZ)
    tardes = {s.event_id for s in negocio.retrasados([s for s in servicios if fecha_servicio(s) == hoy()], bit, ahora)}

    titulo = (f"{lunes.day} {MESES[lunes.month - 1]} – {domingo.day} {MESES[domingo.month - 1]}"
              if lunes.month != domingo.month else f"{lunes.day} – {domingo.day} {MESES[lunes.month - 1]}")
    titulo += f" {domingo.year}"

    dias, venta, por_cobrar, n_trab = [], 0.0, 0.0, 0
    for i in range(7):
        d = lunes + timedelta(days=i)
        del_dia = [s for s in servicios if fecha_servicio(s) == d]
        sabado = d.weekday() == 5
        evs, liq_dia, pc_dia = [], 0, 0.0
        for s in del_dia:
            ec = cuenta(s)
            clase, monto = estado_chip(s, ec, s.event_id in tardes, sabado)
            horas = negocio.horas_bitacora(bit, s.event_id)
            firmo = bool(cierre_de(s))
            marcas = ("📍" if horas["llegada"] else "") + ("✍️" if firmo else "")
            pasos = " · ".join(x for x in (
                "✓ llegó" if horas["llegada"] else "", "🏁 terminó" if horas["salida"] else "",
                "✍️ firmó" if firmo else "") if x) or ("" if fecha_servicio(s) > hoy() else "sin llegada todavía")
            tipo = s.tipo_servicio.split(" · ")[0]
            tipo = "" if tipo.lower().startswith("sin código") else tipo
            evs.append({"id": s.event_id, "hora": hhmm(s.inicio), "cliente": corto(s.cliente),
                        "cliente_largo": s.cliente, "tipo": tipo, "monto": monto, "clase": clase,
                        "marcas": marcas, "pasos": pasos})
            if not sabado:
                venta += ec["base"] or 0
                por_cobrar += ec["pendiente"] or 0
                n_trab += 1
            if not ec["nada_hoy"]:
                liq_dia += 1 if ec["liquidado"] else 0
                pc_dia += ec["pendiente"] or 0
        dias.append({"nombre": DIAS[i] + (" · reag." if sabado else ""), "corto": DIAS[i], "num": d.day,
                     "resumen": (f"{len(del_dia)} serv." if del_dia else ""), "hoy": d == hoy(),
                     "sabado": sabado, "eventos": evs,
                     "totales": {"servicios": len(del_dia), "liquidados": liq_dia, "por_cobrar": pesos0(pc_dia)}})

    abierto, nav = agenda_semanal(dias, titulo, key=f"agenda_{lunes.isoformat()}")
    if abierto:
        ir(ver=abierto)
    if nav == "prev":
        ir(sem=(lunes - timedelta(days=7)).isoformat())
    elif nav == "next":
        ir(sem=(lunes + timedelta(days=7)).isoformat())
    elif nav == "hoy" and lunes != lunes_de(hoy()):
        ir(sem=None)

    avisos_oficina(usuario, tardes, servicios)

    if not es_duena(usuario):
        return
    with st.expander(f"Totales de la semana · {n_trab} servicios"):
        a, b = st.columns(2)
        a.metric("Venta (sin IVA)", pesos(venta))
        b.metric("Por cobrar (sin IVA)", pesos(por_cobrar))
        st.caption(_fechas_visible("No incluye los servicios del sábado (reagendados)."))


def avisos_oficina(usuario: str, tardes: set, servicios: list) -> None:
    gg = google()
    pend = [p for p in tabla("Pagos") if p.get("Estado") in (g.REPORTADO, g.POR_CONFIRMAR)]
    por_aprobar = [e for e in tabla("Extras servicio") if e.get("Estado") == "Por aprobar"]
    hace7 = (hoy() - timedelta(days=7)).isoformat()
    bajas = [c for c in tabla("Cierres") if c.get("Fecha servicio", "") >= hace7
             and (c.get("Satisfacción") != CARAS[0] or c.get("Trato") != CARAS[0])]

    hace14 = (hoy() - timedelta(days=14)).isoformat()
    pagados = {p.get("Event ID") for p in tabla("Pagos") if p.get("Estado") != g.RECHAZADO}
    sin_pago = [b for b in tabla("Bitacora") if b.get("Evento") == "Salida sin pago"
                and b.get("Fecha servicio", "") >= hace14 and b.get("Event ID") not in pagados]
    if sin_pago:
        with st.expander(f"🔒 Terminados sin pago ({len(sin_pago)})", expanded=True):
            st.caption(_fechas_visible("Se quitan de aquí en cuanto se registra un pago del servicio (en su ficha → Cobro)."))
            for b in sin_pago:
                st.markdown(_fechas_visible(md(f"**{b.get('Cliente')}** · {b.get('Fecha servicio')} · {b.get('Coordinadora')}  \n"
                               f"_{b.get('Notas') or 'sin motivo'}_")))
                if st.button("Abrir ficha", key=f"sp_{b.get('ID')}"):
                    ir(ver=b.get("Event ID"))

    if rol(usuario) in ("dueña", "administración", "rrhh"):
        no_llegan = candados.transferencias_atrasadas(tabla("Pagos"), hoy())
        movs = tabla(conciliacion.HOJA_MOV) if no_llegan else []
        quiza = conciliacion.posibles(no_llegan, movs) if no_llegan else {}
        if no_llegan:
            with st.expander(f"🏦 Transferencias que no han llegado al banco ({len(no_llegan)}) · "
                             f"{pesos(g.sumar(no_llegan))}", expanded=True):
                st.caption(_fechas_visible("Llevan 2 días hábiles o más sin depósito en BanBajío. No cuentan como cobradas. "
                           "Pide el comprobante al cliente y revisa que la cuenta destino sea la de CleanTox."))
                for p in no_llegan:
                    st.markdown(_fechas_visible(md(f":red[**{pesos(p['Monto'])}**] {p.get('Cliente', '')} · servicio "
                                   f"{p.get('Fecha servicio', '')} · reportó {p.get('Registró', '')} "
                                   f"el {str(p.get('Registrado', ''))[:10]}")))
                    for m in quiza.get(p.get("ID"), []):
                        st.caption(_fechas_visible(md(f"¿Será este depósito? {m.get('Fecha')} · {m.get('Importe')} de "
                                      f"{m.get(conciliacion.COL_CONTRA, '')} · {m.get('Concepto', '')}. "
                                      f"Si sí, confírmalo en 'Pagos por confirmar'.")))
                    if st.button("Abrir ficha", key=f"nl_{p.get('ID')}"):
                        ir(ver=p.get("Event ID"))
                if st.button("🔄 Revisar banco ahora", key="conciliar_ya"):
                    n = conciliacion.conciliar(google(), SHEET_ID, servicios_ventana(), hoy())
                    refrescar()
                    st.session_state["aviso_conc"] = f"{n} pago(s) confirmados con BanBajío."
                    st.rerun()
    aviso_c = st.session_state.pop("aviso_conc", None)
    if aviso_c:
        st.success(_fechas_visible(aviso_c))
    if rol(usuario) in ("dueña", "administración", "rrhh"):
        depositos_sin_identificar(usuario)
        pagos_directos_pendientes()

    sin_llegada = [s for s in servicios if s.event_id in tardes]
    if sin_llegada:
        with st.expander(f"⏰ Sin llegada registrada hoy ({len(sin_llegada)})"):
            for s in sin_llegada:
                st.markdown(_fechas_visible(md(f"**{hhmm(s.inicio)}** {s.cliente}")))

    if pend:
        with st.expander(f"💵 Pagos por confirmar ({len(pend)}) · {pesos(g.sumar(pend))}"):
            for p in pend:
                st.markdown(_fechas_visible(md(f"**{pesos(p['Monto'])}** {p.get('Método', '')} · {p.get('Cliente', '')} · "
                               f"{p.get('Registró', '')} · {p.get('Registrado', '')}"
                               + (f" · _{p['Notas']}_" if p.get("Notas") else ""))))
                confirmar_pago(p, usuario)

    if por_aprobar:
        with st.expander(f"⏳ Extras por aprobar ({len(por_aprobar)})"):
            for e in por_aprobar:
                lista_aprobacion(e, usuario)

    if bajas:
        with st.expander(f"⚠️ Calificaciones bajas, 7 días ({len(bajas)})"):
            for c in bajas:
                st.markdown(_fechas_visible(md(f"**{c.get('Cliente')}** {c.get('Fecha servicio')} · Satisfacción {c.get('Satisfacción')}"
                               f" · Trato {c.get('Trato')} · {c.get('Comentarios') or ''} · Tel {c.get('Teléfono')}")))


def confirmar_pago(p: dict, usuario: str) -> None:
    """Efectivo: se confirma con un clic. Transferencia: solo ligándola a un depósito de BanBajío (o contacto@ sin
    depósito, con motivo). Clip: anotando el neto que depositó Clip (se ve en la cuenta Clip)."""
    gg = google()
    pid, metodo, monto = p.get("ID"), p.get("Método"), g.numero(p.get("Monto"))
    c1, c2 = st.columns(2)
    if metodo == "Transferencia":
        libres = depositos_libres_banco(monto)
        dep = st.selectbox("Depósito", [None] + libres, key=f"cdep_{pid}",
                           format_func=lambda m: "Elige el depósito de BanBajío" if m is None else etiqueta_deposito(m))
        if c1.button("Confirmar con este depósito", key=f"ok_{pid}", width="stretch", disabled=dep is None):
            gg.cambiar_estado(SHEET_ID, p["_fila"], g.CONFIRMADO, usuario)
            ligar_deposito(dep, f"{p.get('Cliente', '')} · {p.get('Fecha servicio', '')} · pago {pid}")
            refrescar(); st.rerun()
        if candados.puede_autorizar(usuario):
            motivo = st.text_input("Confirmar sin depósito: motivo (otra cuenta, depósito sin nombre…)", key=f"sd_{pid}")
            if st.button("Confirmar sin depósito", key=f"oksd_{pid}") and motivo.strip():
                gg.cambiar_estado(SHEET_ID, p["_fila"], g.CONFIRMADO, usuario)
                gg.actualizar(SHEET_ID, "Pagos", p["_fila"], {"Autorizó excepción": f"{usuario} · sin depósito: {motivo.strip()}"})
                refrescar(); st.rerun()
    elif metodo in calculos.TARJETA:
        neto = st.number_input("Neto que depositó Clip (de la cuenta Clip)", min_value=0.0, step=10.0,
                               value=float(g.numero(p.get("Neto Clip")) or calculos.neto_clip(monto)), key=f"neto_{pid}")
        if c1.button("Confirmar con Clip", key=f"ok_{pid}", width="stretch"):
            gg.cambiar_estado(SHEET_ID, p["_fila"], g.CONFIRMADO, usuario)
            gg.actualizar(SHEET_ID, "Pagos", p["_fila"], {"Neto Clip": round(neto, 2)})
            refrescar(); st.rerun()
    elif c1.button("Confirmar", key=f"ok_{pid}", width="stretch"):
        gg.cambiar_estado(SHEET_ID, p["_fila"], g.CONFIRMADO, usuario); refrescar(); st.rerun()
    if c2.button("Rechazar", key=f"no_{pid}", width="stretch"):
        gg.cambiar_estado(SHEET_ID, p["_fila"], g.RECHAZADO, usuario); refrescar(); st.rerun()


def lista_aprobacion(e: dict, usuario: str) -> None:
    quitar = g.numero(e.get("Cantidad")) < 0
    st.markdown(_fechas_visible(md(f"{'➖ Quitar ' if quitar else ''}**{e.get('Concepto')}** × {abs(g.numero(e.get('Cantidad'))):g} = "
                   f"{'−' if quitar else ''}{pesos(abs(g.numero(e.get('Importe sin IVA'))))} + IVA · {e.get('Cliente')} · "
                   f"{e.get('Registró')}")))
    if puede_aprobar(usuario):
        c1, c2 = st.columns(2)
        for col, est, k in ((c1, "Aprobado", "ap"), (c2, "Rechazado", "re")):
            if col.button("Aprobar" if k == "ap" else "Rechazar", key=f"{k}_{e['ID']}", width="stretch"):
                google().actualizar(SHEET_ID, "Extras servicio", e["_fila"], {
                    "Estado": est, "Aprobó": usuario, "Fecha aprobación": datetime.now(TZ).strftime("%Y-%m-%d %H:%M")})
                refrescar(); st.rerun()
    else:
        st.caption(_fechas_visible("Aprueban rrhh o administración"))


def vista_recompra(usuario: str) -> None:
    gg = google()
    st.subheader("📞 Clientes para recontactar")
    lista = recontactar()
    st.caption(_fechas_visible(f"{len(lista)} cliente(s) cumplieron su plazo sin nuevo servicio. Los más antiguos primero."))
    for r in lista[:80]:
        with st.container(border=True):
            st.markdown(_fechas_visible(md(f"**{r['cliente']}** · {r['tel']}  \núltimo servicio: {r['ultimo']:%d/%m/%Y} "
                           f"({r['tipo']}) · hace {r.get('pasaron', r['meses'])} meses")))
            primer = (r["cliente"].split() or [""])[0]
            texto = ("Hola, buen día! Le saluda CleanTox 💚 Espero se encuentre muy bien. Hace tiempo realizamos "
                     "su último servicio de limpieza ¿Le gustaría agendar nuevamente? Con gusto le comparto "
                     "disponibilidad para los próximos días")
            c1, c2 = st.columns(2)
            c1.link_button("WhatsApp", wa(r["tel"], texto), width="stretch")
            if c2.button("Contactado", key=f"rc_{r['tel']}", width="stretch"):
                gg.agregar(SHEET_ID, "Recompra", {"Teléfono": r["tel"], "Cliente": r["cliente"],
                                                  "Contactado": datetime.now(TZ).strftime("%Y-%m-%d"), "Por": usuario})
                recontactar.clear(); st.rerun()


def ficha(event_id: str, usuario: str) -> None:
    if st.button("← Agenda"):
        ir(ver=None)
    ev = evento(event_id)
    if not ev:
        st.error(_fechas_visible("Este servicio ya no existe o fue cancelado."))
        return
    s = parsear_evento(ev, "Servicios CleanTox")
    ec = cuenta(s)
    horas = hb(s)
    cierre = cierre_de(s)
    pendiente = ec["pendiente"]
    sabado = fecha_servicio(s).weekday() == 5
    estado = ("🔁 Reagendado (sin fecha)" if sabado else "🚚 Recolección: se cobra en la entrega" if ec["nada_hoy"] else
              "🟢 Liquidado" if ec["liquidado"] else "⚪ Sin monto" if pendiente is None
              else f"🟠 Falta {pm(pendiente)} + IVA")

    st.subheader(md(s.cliente))
    st.caption(_fechas_visible(md(f"{DIAS[fecha_servicio(s).weekday()]} {fecha_servicio(s):%d/%m} · {hhmm(s.inicio)}–{hhmm(s.fin)} · "
                  f"{s.tipo_servicio}") + f"  \n{estado}" + ("  ·  🚫 sin fotos" if s.no_fotos else "")))

    t1, t2, t3, t4 = st.tabs(["Datos", "Cobro", "Coordinadora", "Cierre"])

    with t1:
        if s.direccion:
            st.markdown(_fechas_visible(f"📍 {md(s.direccion)}"))
            st.link_button("Abrir en Google Maps", "https://www.google.com/maps/search/?api=1&query="
                           + urllib.parse.quote(s.direccion), width="stretch")
        if s.telefono:
            st.markdown(_fechas_visible(f"📞 {s.telefono}" + (f"  ·  ✉️ {s.email}" if s.email else "")))
            c1, c2 = st.columns(2)
            c1.link_button("Llamar", f"tel:+52{negocio.tel10(s.telefono)}", width="stretch")
            c2.link_button("WhatsApp", wa(s.telefono, ""), width="stretch")
        if s.origen:
            st.caption(_fechas_visible(f"Origen: {md(s.origen)}"))
        if s.conceptos:
            st.dataframe(_fechas_visible(pd.DataFrame([{
                "Concepto": c.texto,
                "Cant.": str(c.cantidad) if c.monto_unitario is not None else "",
                "Importe": pesos(c.importe) if c.importe is not None else "",
            } for c in s.conceptos])), hide_index=True, width="stretch")
        for a in s.alertas:
            st.warning(_fechas_visible(md(a)), icon="⚠️")
        if s.link_calendar:
            st.link_button("Abrir en Google Calendar", s.link_calendar, width="stretch")

        seccion_almacen_servicio(s)
    with t2:
        if s.continuacion:
            principal = principal_de(s)
            st.info(_fechas_visible("Este evento es un día más de otro servicio ('día 2'): no tiene precio propio. "
                                    + (f"Los pagos se registran en la ficha del {fecha_servicio(principal):%d/%m}."
                                       if principal else "No encontré el primer día: revisa el título en el calendario.")))
            if principal and st.button("Abrir la ficha del primer día", key=f"pri_{s.event_id}"):
                ir(ver=principal.event_id)
        st.markdown(_fechas_visible(f"**Precio sin IVA:** {pm(s.base)}  \n<small>{md(s.base_fuente)}</small>"), unsafe_allow_html=True)
        if ec["extras"] or ec["extras_por_aprobar"]:
            st.markdown(_fechas_visible(f"Extras aprobados: {pm(ec['extras'])}" +
                        (f" · por aprobar: {pm(ec['extras_por_aprobar'])}" if ec["extras_por_aprobar"] else "")))
        if s.cobro_en_entrega:
            st.markdown(_fechas_visible(f"🚚 Tapete por cobrar en la entrega: {pm(s.cobro_en_entrega)} + IVA"))
        st.markdown(_fechas_visible(f"Anticipo: {pm(s.anticipo)} {md(s.anticipo_metodo or '(sin forma de pago)')}"))
        for p in g.pagos_de_evento(tabla("Pagos"), s.event_id):
            icono = "✔" if p.get("Estado") == g.CONFIRMADO else "⏳"
            st.caption(_fechas_visible(md(f"{icono} {pesos(p['Monto'])} · {p.get('Método', '')} · {p.get('Estado', '')} · "
                          f"{p.get('Registró', '')}")))
        if pendiente:
            a, b = st.columns(2)
            a.metric("Falta en efectivo", pesos(ec["efectivo"]))
            b.metric("Falta con transferencia", pesos(ec["transferencia"]))
            with st.expander("💵 Registrar pago recibido", expanded=bool(st.session_state.get(f"cand_of_{s.event_id}"))):
                formulario_pago_oficina(s, usuario, f"of_{s.event_id}")
        elif ec["liquidado"]:
            st.success(_fechas_visible("✅ Liquidado"))
        for e in [x for x in g.de_evento(tabla("Extras servicio"), s.event_id) if x.get("Estado") == "Por aprobar"]:
            lista_aprobacion(e, usuario)

    with t3:
        st.markdown(_fechas_visible(f"📍 Llegada: **{hhmm(horas['llegada'])}** · 🏁 Salida: **{hhmm(horas['salida'])}**"
                    + (f"  \nCoordinadora: **{md(horas['coordinadora'])}**" if horas["coordinadora"] else "")))
        link = enlaces.crear_link(APP_URL, LINK_SECRET, s.event_id, fecha_servicio(s))
        texto = (f"Servicio CleanTox {hhmm(s.inicio)} – {s.cliente}. "
                 f"Aquí ves la dirección, lo que se hace y cuánto cobrar: {link}")
        st.link_button("📲 Mandar link por WhatsApp", wa("", texto), width="stretch")
        st.caption(_fechas_visible("¿WhatsApp Web en otro navegador? Copia el mensaje con 📋:"))
        st.code(texto, language=None, wrap_lines=True)

    with t4:
        if not cierre:
            st.info(_fechas_visible("Todavía no hay cierre con el cliente."))
        else:
            st.markdown(_fechas_visible(md(f"Firmó **{cierre.get('Nombre de quien firma')}**  \nSatisfacción {cierre.get('Satisfacción')}"
                           f" · Trato {cierre.get('Trato')} · Agendar: {cierre.get('Agendar de nuevo') or '—'}")))
            if cierre.get("Comentarios"):
                st.caption(_fechas_visible(md(cierre["Comentarios"])))
            if cierre.get("Tareas pendientes"):
                st.warning(_fechas_visible(md("Pendiente: " + cierre["Tareas pendientes"])))
            link = enlaces.crear_link_comprobante(APP_URL, LINK_SECRET, s.event_id)
            primer = (s.cliente.split() or [""])[0]
            texto = (f"Hola {primer}, gracias por confiar en CleanTox 💚. Aquí está el comprobante de su "
                     f"servicio del {fecha_servicio(s):%d/%m/%Y}: {link}")
            if cierre.get("Satisfacción") == CARAS[0]:
                texto += (f"\n\n¿Nos ayudaría con una reseña? {RESENAS_URL}\nComo agradecimiento tiene 10% de "
                          f"descuento en su próximo servicio (aplican restricciones).")
            st.link_button("📄 Mandar comprobante por WhatsApp", wa(s.telefono, texto), width="stretch")
            st.code(texto, language=None, wrap_lines=True)


# =================================================================== banco ↔ servicios

@st.cache_data(ttl=300, max_entries=2, show_spinner=False)
def _eventos_ventana(a: date, b: date) -> list[dict]:
    return google().eventos(CALENDAR_ID, datetime.combine(a, datetime.min.time(), TZ),
                            datetime.combine(b, datetime.min.time(), TZ))


def servicios_ventana() -> list:
    a, b = hoy() - timedelta(days=40), hoy() + timedelta(days=31)
    return [parsear_evento(ev, "Servicios CleanTox") for ev in _eventos_ventana(a, b) if es_servicio(ev)]


def depositos_sin_identificar(usuario: str) -> None:
    """Depósitos de BanBajío que no se pudieron ligar solos (pagó otra persona / empresa)."""
    if conciliacion.HOJA_MOV not in google().pestanas(SHEET_ID):
        return
    libres = conciliacion.depositos_libres(tabla(conciliacion.HOJA_MOV), hoy(), dias=15)
    if not libres:
        return
    servs = servicios_ventana()
    with st.expander(f"🏦 Depósitos sin identificar ({len(libres)}) · ¿de qué cliente son?"):
        st.caption(_fechas_visible("Llegaron al banco pero no tienen el nombre de un cliente del calendario. Revisa el comprobante "
                   "en WhatsApp y elige el servicio. Si no es de un cliente (préstamo, devolución…), márcalo."))
        for m in libres:
            mid = str(m.get(conciliacion.COL_ID) or m["_fila"])
            monto = g.numero(m.get("Importe"))
            st.markdown(_fechas_visible(md(f"**{pesos(monto)}** · {m.get('Fecha')} · de **{m.get(conciliacion.COL_CONTRA, '')}**"
                           f" · {m.get('Concepto', '')}")))
            nombre, por_monto = conciliacion.candidatos(m, servs, lambda s: cuenta(s)["pendiente"])
            sugeridos = {s.event_id: s for s in (por_monto + nombre)}
            otros = {s.event_id: s for s in servs if s.event_id not in sugeridos
                     and (cuenta(s)["pendiente"] or 0) > 0 and fecha_servicio(s) <= hoy() + timedelta(days=30)}
            opciones = list(sugeridos) + sorted(otros, key=lambda e: fecha_servicio(otros[e]), reverse=True)
            todos = {**sugeridos, **otros}
            if not opciones:
                st.caption(_fechas_visible("No hay servicios con saldo pendiente en esas fechas."))
            a, b = st.columns([3, 1])
            eid = a.selectbox("Servicio", opciones, key=f"dep_s_{mid}", label_visibility="collapsed",
                              format_func=lambda e: ("⭐ " if e in sugeridos else "") +
                              f"{fecha_servicio(todos[e]):%d/%m} · {todos[e].cliente} · falta "
                              f"{pesos(calculos.cobrar(cuenta(todos[e])['pendiente'] or 0, 'Transferencia'))}")
            if opciones:
                s = todos[eid]
                guardar = guardar_oficina(s, usuario)
                extra = {"deposito": m, "notas": f"Depósito BanBajío {m.get('Fecha')} de {m.get(conciliacion.COL_CONTRA, '')}"}
                if b.button("Es de este", key=f"dep_ok_{mid}", width="stretch"):
                    if intentar_pago(f"dep_{mid}", s, monto, "Transferencia", lambda *a: guardar(*a), extra) != "pendiente":
                        refrescar(); st.rerun()
                panel_candado(f"dep_{mid}", usuario, lambda *a: guardar(*a))
                mismos = [x for x in servs if cobranza.clave_cliente(x.cliente or "") == cobranza.clave_cliente(s.cliente or "")]
                if len(mismos) > 1 and st.toggle("Este depósito paga varios servicios de este cliente", key=f"dep_rep_{mid}"):
                    repartir_pago(sorted(mismos, key=fecha_servicio), usuario, f"deprep_{mid}", deposito=m)
            if st.button("No es de un cliente", key=f"dep_no_{mid}"):
                google().actualizar(SHEET_ID, conciliacion.HOJA_MOV, m["_fila"],
                                    {"Estado": conciliacion.NO_ES_COBRO, "Notas": f"Marcado por {usuario}"})
                refrescar(); st.rerun()
            st.divider()


def pagos_directos_pendientes() -> None:
    """La coordinadora dijo 'pagó directo a la oficina' hace más de 24 h y no ha llegado nada."""
    limite = datetime.now(TZ) - timedelta(hours=24)
    pend = []
    for b in tabla("Bitacora"):
        if b.get("Evento") != EV_PAGO_DIRECTO:
            continue
        try:
            cuando = datetime.fromisoformat(str(b.get("Hora")))
        except ValueError:
            continue
        if cuando > limite:
            continue
        pagos = [p for p in g.pagos_de_evento(tabla("Pagos"), b.get("Event ID")) if p.get("Estado") != g.RECHAZADO]
        if not pagos:
            pend.append(b)
    if not pend:
        return
    with st.expander(f"💬 Dijeron que pagaron directo y no ha llegado ({len(pend)})", expanded=True):
        st.caption(_fechas_visible("La coordinadora marcó que el cliente paga directo a la oficina hace más de 24 h y no hay "
                   "depósito ni pago registrado. Revisa WhatsApp o mándale recordatorio al cliente (desde Cobranza)."))
        for b in pend:
            a, c = st.columns([4, 1])
            a.markdown(md(f":red[**{b.get('Cliente')}**] · servicio {b.get('Fecha servicio')} · "
                          f"marcó {b.get('Coordinadora')}"))
            if c.button("Ficha", key=f"pd_{b.get('Event ID')}"):
                ir(ver=b.get("Event ID"))


# =================================================================== CleanTox Central: cobranza

@st.cache_data(ttl=300, max_entries=6, show_spinner="Leyendo servicios del mes…")
def eventos_mes(anio: int, mes: int) -> list[dict]:
    a = datetime(anio, mes, 1, tzinfo=TZ)
    b = datetime(anio + (mes == 12), mes % 12 + 1, 1, tzinfo=TZ)
    return google().eventos(CALENDAR_ID, a, b)


def anticipos_futuros() -> list[dict]:
    """Dinero ya recibido (anticipo del calendario + pagos registrados) de servicios de mañana en adelante,
    de este mes y el siguiente. No es venta todavía: pasa a venta el día que se hace el servicio."""
    h = hoy()
    sig = (h.replace(day=1) + timedelta(days=32)).replace(day=1)
    eventos = eventos_mes(h.year, h.month) + eventos_mes(sig.year, sig.month)
    pagos = tabla("Pagos")
    out = []
    for ev in eventos:
        if not es_servicio(ev):
            continue
        s = parsear_evento(ev, "Servicios CleanTox")
        if fecha_servicio(s) <= h:
            continue
        monto = (s.anticipo or 0) + sum(p["Monto"] for p in g.pagos_de_evento(pagos, s.event_id))
        if monto > 0:
            out.append({"cliente": s.cliente or s.titulo_original, "fecha": fecha_servicio(s),
                        "tipo": s.tipo_servicio, "monto": round(monto, 2)})
    return sorted(out, key=lambda x: x["fecha"])


def mostrar_anticipos_futuros() -> None:
    fut = anticipos_futuros()
    if not fut:
        return
    total = sum(x["monto"] for x in fut)
    with st.expander(f"⏳ Anticipos de servicios por venir: {pesos(total)} ({len(fut)} servicios)"):
        st.caption(_fechas_visible("Dinero que ya entró por servicios de mañana en adelante. No cuenta como venta todavía: "
                   "pasa a la venta el día del servicio. Si el cliente cancela, no es venta (salvo penalización)."))
        for x in fut:
            st.markdown(_fechas_visible(md(f"{x['fecha']:%d/%m} · **{x['cliente']}** · {x['tipo']} · {pesos(x['monto'])}")))


def vista_cobranza(usuario: str) -> None:
    aviso_rep = st.session_state.pop("aviso_rep", None)
    if aviso_rep:
        st.success(_fechas_visible(aviso_rep))
    st.subheader("💰 Cobranza")
    meses = []
    d = hoy().replace(day=1)
    for _ in range(6):
        meses.append(d)
        d = (d - timedelta(days=1)).replace(day=1)
    mes = st.selectbox("Mes", meses, format_func=_fechas_etiqueta(lambda m: f"{MESES[m.month - 1]} {m.year}"),
                       label_visibility="collapsed")
    servicios = [parsear_evento(ev, "Servicios CleanTox") for ev in eventos_mes(mes.year, mes.month)
                 if es_servicio(ev)]
    hechos = [s for s in servicios if fecha_servicio(s) <= hoy()]      # lo que ya se debió cobrar
    clientes = cobranza.por_cliente(hechos, tabla("Pagos"), tabla("Extras servicio"), tabla("Cobros externos"))
    r = cobranza.resumen(clientes)

    c1, c2, c3 = st.columns(3)
    c1.metric("Vendido (sin IVA)", pesos(r["venta"]))
    c2.metric("Cobrado (sin IVA)", pesos(r["cobrado"]))
    c3.metric("Por cobrar", pesos(r["por_cobrar"]), f"{r['clientes_deben']} clientes", delta_color="off")
    if r["de_mas"] or r["sin_precio"]:
        st.caption(_fechas_visible(f"Cobrado de más que el calendario: {pesos(r['de_mas'])} · "
                   f"Servicios sin precio: {r['sin_precio']} → corrige el precio en el calendario."))
    sabados = [s for s in servicios if cobranza.es_sabado(s) and not cobranza.cuenta_como_venta(s)]
    faltan = len([s for s in servicios if fecha_servicio(s) > hoy() and not cobranza.es_sabado(s)])
    if faltan:
        st.caption(_fechas_visible(f"Faltan {faltan} servicios por hacer este mes (no cuentan todavía)."))
    if mes == hoy().replace(day=1):
        mostrar_anticipos_futuros()
    adelantado = cobranza.por_reagendar(servicios, tabla("Pagos"), tabla("Cobros externos"))
    if sabados:
        st.caption(_fechas_visible(f"No cuentan {len(sabados)} servicios de sábado (reagendados, ese día no se trabaja). "
                   "Los sábados con anticipo sí cuentan: el anticipo queda como penalización."))
    if adelantado:
        with st.expander(f"💵 Pagados por adelantado, por reagendar ({len(adelantado)})"):
            st.caption(_fechas_visible("Pagos ligados a un servicio en sábado (sin fecha nueva). No es pago de más: al darle fecha, "
                       "anota el pago como anticipo en el evento nuevo y borra el del sábado."))
            for x in adelantado:
                partes = [f"pagado {pesos(x['pagado'])}" if x["pagado"] else "",
                          f"anticipo en calendario {pesos(x['anticipo_calendario'])}" if x["anticipo_calendario"] else ""]
                st.markdown(_fechas_visible(md(f"**{x['cliente']}** · {x['tipo']} · " + " · ".join(p for p in partes if p))))

    filtro = st.segmented_control("Ver", ["Por revisar", "Todos"], default="Por revisar",
                                  label_visibility="collapsed")
    icono = {"Debe": "🔴", "Sin precio en calendario": "⚪", "Pagó de más": "🟡",
             "Diferencia de IVA": "🟠", "Al corriente": "🟢"}
    for i, c in enumerate(clientes):
        if filtro != "Todos" and c["estado"] == "Al corriente":
            continue
        cifra = f" · {pesos(abs(c['saldo']))}" if c["estado"] != "Al corriente" else ""
        with st.expander(f"{icono[c['estado']]} {c['cliente']} · {c['estado']}{cifra}"):
            st.caption(_fechas_visible(f"Vendido {pesos(c['venta'])} · Cobrado {pesos(c['cobrado'])} (sin IVA)"))
            for sv in c["servicios"]:
                a, b = st.columns([4, 1])
                a.markdown(md(f"{sv['fecha'][8:]}/{sv['fecha'][5:7]} · {sv['tipo']} · venta {pesos(sv['venta'])}"
                              f" · cobrado {pesos(sv['cobrado'])}" + (f" · _{sv['nota']}_" if sv["nota"] else "")))
                if b.button("Ficha", key=f"cb_f_{sv['event_id']}"):
                    ir(ver=sv["event_id"], vista=None)
            if c["estado"] == "Debe":
                st.markdown(_fechas_visible(md(f"Para liquidar: **{pesos(calculos.cobrar(c['saldo'], 'Efectivo'))}** en efectivo "
                               f"o **{pesos(calculos.cobrar(c['saldo'], 'Transferencia'))}** por transferencia.")))
                if c["telefono"]:
                    primer = (c["cliente"].split() or [""])[0]
                    texto = (f"Hola {primer}, le escribimos de CleanTox 💚. Según nuestro registro queda pendiente "
                             f"{pesos(calculos.cobrar(c['saldo'], 'Transferencia'))} (IVA incluido) de su servicio. "
                             f"¿Nos podría ayudar a confirmar su pago? ¡Muchas gracias!")
                    st.link_button("Recordar pago por WhatsApp", wa(c["telefono"], texto))
            por_id = {x.event_id: x for x in servicios}
            ids = [sv["event_id"] for sv in c["servicios"] if sv["event_id"] in por_id]
            if ids:
                st.markdown(_fechas_visible("**Registrar un cobro que ya entró** (banco, WhatsApp, efectivo en oficina)"))
                nombres = {sv["event_id"]: f"{sv['fecha']} · {sv['tipo']}" for sv in c["servicios"]}
                eid = st.selectbox("Servicio", ids, key=f"cb_s_{i}", format_func=_fechas_etiqueta(nombres.get))
                formulario_pago_oficina(por_id[eid], usuario, f"cb_{i}_{eid}")
                if len(ids) > 1 and st.toggle("Repartir un pago entre varios servicios", key=f"rep_t_{i}"):
                    repartir_pago([por_id[e] for e in ids], usuario, f"rep_{i}")


# =================================================================== campanita 🔔

def lista_novedades(usuario: str) -> list[dict]:
    hojas = google().pestanas(SHEET_ID)
    tablas = {t: tabla(t) for t in ("Pagos", "Bitacora", "Cierres", "Extras servicio", "Gastos")}
    if conciliacion.HOJA_MOV in hojas:
        tablas["Movimientos"] = tabla(conciliacion.HOJA_MOV)
    return novedades.armar(tablas, datetime.now(TZ), rol(usuario))


def contar_novedades(usuario: str) -> int:
    try:
        visto, _ = novedades.visto_hasta(tabla(novedades.HOJA_VISTAS), usuario, TZ)
        return sum(1 for n in lista_novedades(usuario) if visto is None or n["cuando"] > visto)
    except Exception:
        return 0


def vista_novedades(usuario: str) -> None:
    st.subheader("🔔 Novedades")
    visto, fila = novedades.visto_hasta(tabla(novedades.HOJA_VISTAS), usuario, TZ)
    lista = lista_novedades(usuario)
    nuevas = [n for n in lista if visto is None or n["cuando"] > visto]
    a, b = st.columns([3, 2])
    a.caption(f"Últimos {novedades.DIAS} días · {len(nuevas)} sin ver")
    if b.button("✓ Marcar todo como visto", width="stretch", disabled=not nuevas):
        ahora = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
        if fila:
            google().actualizar(SHEET_ID, novedades.HOJA_VISTAS, fila, {"Visto hasta": ahora})
        else:
            google().agregar(SHEET_ID, novedades.HOJA_VISTAS, {"Usuario": usuario, "Visto hasta": ahora})
        refrescar(); st.rerun()
    solo = st.toggle("Solo lo importante", value=False)
    if not lista:
        st.caption(_fechas_visible("Sin movimientos en los últimos días."))
    dia_previo = None
    for i, n in enumerate(lista):
        if solo and not n["importante"]:
            continue
        dia = n["cuando"].date()
        if dia != dia_previo:
            st.markdown(_fechas_visible(f"**{'Hoy' if dia == hoy() else 'Ayer' if dia == hoy() - timedelta(days=1) else f'{dia:%d/%m}'}**"))
            dia_previo = dia
        nueva = visto is None or n["cuando"] > visto
        texto = f"{n['icono']} {n['cuando']:%H:%M} · {n['texto']}"
        c1, c2 = st.columns([5, 1])
        c1.markdown(md((":red[●] " if n["importante"] and nueva else "🔵 " if nueva else "") + texto))
        if n["event_id"] and c2.button("Ver", key=f"nov_{i}"):
            ir(ver=n["event_id"], vista=None)


# =================================================================== CleanTox Central: resumen (solo dueñas)

MESES_LARGO = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE",
               "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]


@st.cache_data(ttl=900, max_entries=6, show_spinner=False)
def caja_del_mes(anio: int, mes: int) -> tuple[float, dict]:
    """Salidas de efectivo del mes en Gastos del año (pestaña del mes). Devuelve (total, por categoría)."""
    gg = google()
    if not archivos.hay("gastos", anio):
        return 0.0, {}
    gid = gastos_id(anio)
    pestana = next((p for p in gg.pestanas(gid) if p.strip().upper() == MESES_LARGO[mes - 1]), None)
    if not pestana:
        return 0.0, {}
    total, cats = 0.0, {}
    for r in gg.valores(gid, f"'{pestana}'!A3:F1000"):
        r = list(r) + [""] * 6
        if str(r[3]).strip().upper() != "SALIDA":
            continue
        m = g.numero(r[4])
        total += m
        c = resultados.categoria_efectiva(r[1], str(r[2]).strip() or "Sin categoría")
        cats[c] = cats.get(c, 0) + m
    return round(total, 2), cats


@st.cache_data(ttl=3600, max_entries=6, show_spinner=False)
def nomina_del_mes(anio: int, mes: int) -> dict:
    gg = google()
    vacio = {"total": 0.0, "transfer": 0.0, "efectivo": 0.0, "semanas": 0}
    if not archivos.hay("nomina", anio):
        return vacio
    nid = nomina_id(anio)
    pestana = next((p for p in gg.pestanas(nid) if p.strip().upper() == MESES_LARGO[mes - 1]), None)
    if not pestana:
        return vacio
    rs = nomina.semanas_de_pestana(gg.valores(nid, f"'{pestana}'!A1:CZ80"), MESES_LARGO[mes - 1], anio, hoy())
    return {"total": round(sum(r["Total nómina"] for r in rs), 2),
            "transfer": round(sum(r["Transferencia"] for r in rs), 2),
            "efectivo": round(sum(r["Efectivo entregado"] for r in rs), 2),
            "semanas": len({r["Semana"] for r in rs}),
            "sin_entregado": sorted({r["Semana"] for r in rs if r.get("Entregado vacío")})}


def banco_del_mes(anio: int, mes: int) -> dict:
    movs = tabla(conciliacion.HOJA_MOV) if conciliacion.HOJA_MOV in google().pestanas(SHEET_ID) else []
    entradas, salidas, cats, otros = 0.0, 0.0, {}, {}
    for m in movs:
        f = conciliacion._fecha_mov(m.get("Fecha"))
        if not f or (f.year, f.month) != (anio, mes):
            continue
        x = g.numero(m.get("Importe"))
        if m.get("Tipo") == "Abono" and m.get("Estado") != conciliacion.NO_ES_COBRO:
            entradas += x
        elif m.get("Tipo") == "Cargo":
            tipo, c = flujo.clasificar_cargo(m.get("Categoría"), m.get("Contraparte (quién paga / a quién se paga)"))
            if tipo == "nomina":
                continue                      # la nómina se cuenta aparte, completa
            if tipo in ("fuera", "directiva") or c == "Impuestos":
                otros[c] = otros.get(c, 0) + abs(x)     # no es gasto de operación
                continue
            salidas += abs(x)
            cats[c] = cats.get(c, 0) + abs(x)
    return {"entradas": round(entradas, 2), "salidas": round(salidas, 2), "cats": cats, "otros": otros}


# =================================================================== Global 2026 (efectivo y banco del año)

def movimientos_sin_leer(anio: int, mes: int) -> int:
    """Avisos del banco de ese mes que el lector no pudo leer (no tienen importe)."""
    movs = tabla(conciliacion.HOJA_MOV) if conciliacion.HOJA_MOV in google().pestanas(SHEET_ID) else []
    n = 0
    for m in movs:
        f = conciliacion._fecha_mov(m.get("Fecha"))
        if f and (f.year, f.month) == (anio, mes) and m.get("Estado") == "Formato no reconocido":
            n += 1
    return n


def abonos_banco_mes(anio: int, mes: int) -> float:
    """Todo lo que entró a BanBajío en el mes según los avisos del banco (cobros y cualquier otro depósito)."""
    movs = tabla(conciliacion.HOJA_MOV) if conciliacion.HOJA_MOV in google().pestanas(SHEET_ID) else []
    total = 0.0
    for m in movs:
        f = conciliacion._fecha_mov(m.get("Fecha"))
        if f and (f.year, f.month) == (anio, mes) and m.get("Tipo") == "Abono":
            total += g.numero(m.get("Importe"))
    return round(total, 2)


def cargos_banco_mes(anio: int, mes: int) -> float:
    """Todos los cargos BanBajío del mes (incluye nómina por transferencia y retiros de socias)."""
    movs = tabla(conciliacion.HOJA_MOV) if conciliacion.HOJA_MOV in google().pestanas(SHEET_ID) else []
    total = 0.0
    for m in movs:
        f = conciliacion._fecha_mov(m.get("Fecha"))
        if f and (f.year, f.month) == (anio, mes) and m.get("Tipo") == "Cargo":
            total += abs(g.numero(m.get("Importe")))
    return round(total, 2)


def gastos_preliminares(anio: int, mes: int) -> dict:
    """Gastos del mes en curso por categoría (todavía no está en −MES): Gastos del año (efectivo), nómina
    semanal (mano de obra completa) y cargos del banco."""
    _, caja = caja_del_mes(anio, mes)
    gastos = dict(caja)
    nom = nomina_del_mes(anio, mes)
    gastos["Mano de Obra"] = gastos.get("Mano de Obra", 0.0) + nom["total"]
    movs = tabla(conciliacion.HOJA_MOV) if conciliacion.HOJA_MOV in google().pestanas(SHEET_ID) else []
    nomina_banco = 0.0
    for m in movs:
        f = conciliacion._fecha_mov(m.get("Fecha"))
        if not f or (f.year, f.month) != (anio, mes) or m.get("Tipo") != "Cargo":
            continue
        x = abs(g.numero(m.get("Importe")))
        tipo, cat = flujo.clasificar_cargo(m.get("Categoría"), m.get("Contraparte (quién paga / a quién se paga)"))
        if tipo == "nomina":
            nomina_banco += x
        elif tipo == "fuera":          # préstamos de socias, traspasos, Kibrit: no son gasto
            continue
        else:                          # gasto o nómina directiva (resultados lo pone en su renglón)
            gastos[cat] = gastos.get(cat, 0.0) + x
    # la parte por transferencia de la nómina semanal ya está en "Mano de Obra"; lo demás (aguinaldos,
    # quincenas administrativas) va a nómina administrativa
    extra = max(0.0, nomina_banco - nom["transfer"])
    if extra:
        gastos["Nómina administrativos"] = gastos.get("Nómina administrativos", 0.0) + extra
    return {k: round(v, 2) for k, v in gastos.items() if v}


@st.cache_data(ttl=3600, show_spinner=False)
def datos_resultados(anio: int, mes_actual: int, _dia: str) -> dict:
    fin = resultados.leer_fin(google(), fin_id(anio), mes_actual)
    estados, filas, iva_ant = [], {}, None
    if archivos.hay("fin", anio - 1) and anio > 2026:      # el IVA que se paga en enero es el de diciembre pasado
        try:
            dic = resultados.leer_fin(google(), fin_id(anio - 1), 12).get("DICIEMBRE")
            if dic:
                iva_ant = round(dic["banbajio"] * resultados.IVA / (1 + resultados.IVA), 2)
        except Exception:
            pass
    for n, mes in enumerate(resultados.MESES[:mes_actual], start=1):
        d = fin.get(mes)
        if not d:
            continue
        if d["cerrado"]:
            estados.append(resultados.estado(d["ventas"], d["banbajio"], d["gastos"], mes,
                                             iva_banco_anterior=iva_ant))
            filas[mes] = d["filas"]
        elif n == mes_actual:
            estados.append(resultados.estado(d["ventas"], d["banbajio"], gastos_preliminares(anio, n), mes,
                                             preliminar=True, iva_banco_anterior=iva_ant))
            filas[mes] = filas_preliminares(anio, n)
        iva_ant = round(d["banbajio"] * resultados.IVA / (1 + resultados.IVA), 2)
    return {"estados": estados, "filas": filas, "calculado": datetime.now(TZ).strftime("%d/%m/%Y %H:%M")}


def filas_preliminares(anio: int, mes: int) -> list[dict]:
    """Renglones de Gastos del año, del mes (para revisar categorías)."""
    gg = google()
    if not archivos.hay("gastos", anio):
        return []
    gid = gastos_id(anio)
    pestana = next((p for p in gg.pestanas(gid) if p.strip().upper() == MESES_LARGO[mes - 1]), None)
    if not pestana:
        return []
    out = []
    for r in gg.valores(gid, f"'{pestana}'!A3:F1000"):
        r = list(r) + [""] * 6
        if str(r[3]).strip().upper() == "SALIDA" and g.numero(r[4]):
            out.append({"Fecha": r[0], "Concepto": r[1], "Categoría": str(r[2]).strip(), "Monto": g.numero(r[4])})
    return out


def vista_resultados(usuario: str) -> None:
    st.header(f"📈 Estado de resultados {anio_vista()}")
    vista_estado(usuario)


@st.cache_data(ttl=600, show_spinner=False)
def saldos_de_fin(anio: int) -> dict:
    """Saldos al 1-ene que Linda pone en FIN del año (pestaña Datos: G4 BanBajío, G5 efectivo). 2027 en adelante."""
    out = {}
    try:
        v = google().valores(fin_id(anio), "Datos!G4:G5")
    except Exception:
        return out
    for clave, fila in zip(("banbajio", "efectivo"), list(v) + [[], []]):
        if fila and str(fila[0]).strip() not in ("", "-"):
            out[clave] = g.numero(fila[0])
    return out


def _saldos_iniciales(anio: int | None = None, completo: bool = False) -> dict:
    """Saldos al 1-ene del año y cierres del estado de cuenta capturados (pestaña "Saldos iniciales" de Central).
    2026: lo de siempre. 2027 en adelante, en este orden: renglón "Efectivo inicial 2027" / "BanBajío inicial 2027"
    en Saldos iniciales → FIN2027 Datos G4/G5 → BanBajío: cierre de diciembre del año pasado → lo que calcula la app
    al 31-dic del año pasado (solo con completo=True)."""
    anio = anio or anio_vista()
    filas = tabla(global2026.HOJA_SALDOS) if global2026.HOJA_SALDOS in google().pestanas(SHEET_ID) else []
    if anio == 2026:
        s = global2026.saldos_de_tabla(filas, 2026)
        s["origen"] = "1-ene-2026 (cierre de FIN2025)"
        return s
    de_fin = saldos_de_fin(anio)
    s = global2026.saldos_de_tabla(filas, anio, de_fin)
    origen = []
    if "banbajio" not in s and s.get("cierre_anterior") is not None:
        s["banbajio"] = s["cierre_anterior"]
        origen.append(f"BanBajío = estado de cuenta al 31-dic-{anio - 1}")
    if completo and ("efectivo" not in s or "banbajio" not in s):
        try:
            prev = datos_global(anio - 1, 12, hoy().isoformat())
            for k in ("efectivo", "banbajio"):
                if k not in s:
                    s[k] = prev[k]
                    origen.append(f"{'efectivo' if k == 'efectivo' else 'BanBajío'} = cálculo de la app al 31-dic-{anio - 1}")
        except Exception:
            pass
    if de_fin:
        origen.insert(0, f"FIN{anio} (Datos)")
    s.setdefault("efectivo", 0.0)
    s.setdefault("banbajio", 0.0)
    s["origen"] = f"1-ene-{anio}" + (": " + "; ".join(origen) if origen else "")
    return s


@st.cache_data(ttl=600, show_spinner=False)
def datos_banco(anio: int, mes: int, _dia: str) -> dict:
    movs = tabla(conciliacion.HOJA_MOV) if conciliacion.HOJA_MOV in google().pestanas(SHEET_ID) else []
    r = flujo.resumen_banco(movs, anio, mes, conciliacion._fecha_mov, g.numero, conciliacion.NO_ES_COBRO)
    saldos = _saldos_iniciales(anio)
    cierres = saldos.get("cierres_banbajio") or {}
    anterior = global2026.MESES[mes - 2] if mes > 1 else None
    if anterior and anterior in cierres:
        r["saldo_inicio"], r["saldo_inicio_de"] = cierres[anterior], f"estado de cuenta al cierre de {anterior.lower()}"
    elif mes == 1 and saldos.get("cierre_anterior") is not None:
        r["saldo_inicio"], r["saldo_inicio_de"] = saldos["cierre_anterior"], f"estado de cuenta al 31-dic-{anio - 1}"
    elif mes == 1:
        r["saldo_inicio"], r["saldo_inicio_de"] = saldos["banbajio"], "saldo inicial del año"
    else:
        r["saldo_inicio"], r["saldo_inicio_de"] = None, ""
    r["calculado"] = datetime.now(TZ).strftime("%d/%m/%Y %H:%M")
    return r


def _boton_actualizar(clave: str, *limpiar) -> None:
    if st.button("🔄 Actualizar", key=clave):
        try:
            google()._pestanas.clear()
        except Exception:
            pass
        for f in limpiar:
            f.clear()
        refrescar()


def cargar_global() -> dict | None:
    try:
        with st.spinner("Sumando entradas y salidas del año…"):
            return datos_global(anio_vista(), mes_vista(), hoy().isoformat())
    except Exception as e:
        st.error(_fechas_visible(f"No se pudo leer FIN{anio_vista()} ({type(e).__name__}). Espera 1 minuto y toca 🔄."))
        return None


def ajustes_banco(r: dict) -> dict:
    """{MES: diferencia entre el estado de cuenta y lo que dice FIN} para meses con cierre del banco capturado."""
    out, prev = {}, r.get("saldo_inicial", {}).get("banbajio", 0.0)
    for f in r.get("filas", []):
        mes = f["Mes"].split(" ")[0].upper()
        if f.get("BanBajío según") == "estado de cuenta":
            out[mes] = round(f["BanBajío acumulado"] - (prev + f["Queda BanBajío"]), 2)
        prev = f["BanBajío acumulado"]
    return out


@st.cache_data(ttl=600, show_spinner=False)
def conciliacion_banco(anio: int, _dia: str) -> dict:
    """{MES: diferencia} = estado de cuenta al cierre − (cierre del mes anterior + avisos del banco del mes).
    Solo meses con los dos cierres capturados y con avisos en Movimientos. Cerca de 0 = no falta ningún movimiento."""
    movs = tabla(conciliacion.HOJA_MOV) if conciliacion.HOJA_MOV in google().pestanas(SHEET_ID) else []
    saldos = _saldos_iniciales(anio)
    cierres = dict(saldos.get("cierres_banbajio") or {})
    if saldos.get("cierre_anterior") is not None:
        cierres["_ANTERIOR"] = saldos["cierre_anterior"]
    netos: dict[int, float] = {}
    for m in movs:
        f = conciliacion._fecha_mov(m.get("Fecha"))
        if not f or f.year != anio or m.get("Tipo") not in ("Abono", "Cargo"):
            continue
        x = abs(g.numero(m.get("Importe")))
        netos[f.month] = netos.get(f.month, 0.0) + (x if m.get("Tipo") == "Abono" else -x)
    out = {}
    for n, neto in netos.items():
        mes, ant = global2026.MESES[n - 1], (global2026.MESES[n - 2] if n > 1 else "_ANTERIOR")
        if mes in cierres and ant in cierres:
            out[mes] = round(cierres[mes] - (cierres[ant] + neto), 2)
    return out


def ajuste_banco_de(mes: str, anio: int | None = None) -> float | None:
    try:
        return conciliacion_banco(anio or anio_vista(), hoy().isoformat()).get(mes.upper())
    except Exception:
        return None


@st.cache_data(ttl=600, show_spinner=False)
def datos_cobranza_meses(anio: int, mes: int, n: int, _dia: str) -> dict:
    """Por cobrar (sin IVA) de los últimos n meses y cobros esperados de servicios futuros (6 semanas)."""
    por_cobrar, deudores = 0.0, []
    pagos, extras, externos = tabla("Pagos"), tabla("Extras servicio"), tabla("Cobros externos")
    d = date(anio, mes, 1)
    for _ in range(n):
        servicios = [parsear_evento(ev, "Servicios CleanTox") for ev in eventos_mes(d.year, d.month) if es_servicio(ev)]
        hechos = [x for x in servicios if fecha_servicio(x) <= hoy() and cobranza.cuenta_como_venta(x)]
        cli = cobranza.por_cliente(hechos, pagos, extras, externos)
        for c in cli:
            if c["estado"] == "Debe":
                por_cobrar += c["saldo"]
                deudores.append({"Mes": MESES_LARGO[d.month - 1].title(), "Cliente": c["cliente"], "Debe (sin IVA)": c["saldo"]})
        d = (d - timedelta(days=1)).replace(day=1)
    # servicios futuros: lo que falta por cobrar de cada uno, en su fecha
    futuros: dict[date, float] = {}
    fin_ = hoy() + timedelta(days=45)
    d = hoy().replace(day=1)
    while d <= fin_:
        for ev in eventos_mes(d.year, d.month):
            if not es_servicio(ev):
                continue
            x = parsear_evento(ev, "Servicios CleanTox")
            f = fecha_servicio(x)
            if not (hoy() < f <= fin_) or not cobranza.cuenta_como_venta(x):
                continue
            pagado = (x.anticipo or 0) + sum(p["Monto"] for p in g.pagos_de_evento(pagos, x.event_id))
            falta = max(0.0, (x.base or 0) - pagado)
            if falta:
                futuros[f] = futuros.get(f, 0.0) + falta
        d = (d + timedelta(days=32)).replace(day=1)
    return {"por_cobrar": round(por_cobrar, 2), "deudores": deudores, "futuros": futuros}


def factor_iva_cobro(estados: list[dict]) -> float:
    """Cuánto IVA se cobra en promedio sobre el precio sin IVA (solo lo que paga por banco lleva IVA hoy)."""
    v = sum(e.get("ventas", 0) for e in estados)
    b = sum(e.get("iva_banco", 0) for e in estados) / (resultados.IVA / (1 + resultados.IVA)) if v else 0
    return 1 + resultados.IVA * (b / v) if v else 1.16


def nomina_semanal_promedio() -> float:
    n = nomina_del_mes(hoy().year, hoy().month)
    if not n["semanas"]:
        a = (hoy().replace(day=1) - timedelta(days=1))
        n = nomina_del_mes(a.year, a.month)
    return round(n["total"] / n["semanas"], 2) if n["semanas"] else 0.0


def vista_dinero(usuario: str) -> None:
    st.header("💰 Dinero")
    vista = st.radio("Ver", ["💸 Flujo de efectivo", "🏦 Banco", "💵 Efectivo", "🔮 Próximas 6 semanas"],
                     horizontal=True, label_visibility="collapsed", key="dinero_vista")
    if vista.startswith("💸"):
        vista_flujo(usuario)
    elif vista.startswith("🏦"):
        vista_banco(usuario)
    elif vista.startswith("💵"):
        vista_efectivo(usuario)
    else:
        vista_proyeccion(usuario)


def vista_efectivo(usuario: str) -> None:
    vista_global(usuario)
    st.subheader("🧮 Conteo de caja")
    st.caption(_fechas_visible("Cuenta el efectivo (caja y lo que tengas tú) y regístralo. La app lo compara contra lo que dice "
               "el sistema. Hazlo cada viernes: así una diferencia se detecta a tiempo."))
    conteos = tabla_opcional("Conteos de caja")
    try:
        sistema = datos_global(hoy().year, hoy().month, hoy().isoformat())["efectivo"]
    except Exception:
        sistema = 0.0
    a, b = st.columns(2)
    monto = a.number_input("Efectivo contado hoy", min_value=0.0, step=100.0, format="%.2f", key="conteo_monto")
    nota = b.text_input("Nota (dónde está, quién lo tiene)", key="conteo_nota")
    if st.button("Guardar conteo", type="primary", key="conteo_btn", disabled=not monto):
        gg = google()
        gg.asegurar_tabla(SHEET_ID, "Conteos de caja")
        gg.agregar(SHEET_ID, "Conteos de caja", {
            "Fecha": hoy().isoformat(), "Contó": usuario, "Monto contado": round(monto, 2),
            "Según sistema": round(sistema, 2), "Diferencia": round(monto - sistema, 2), "Nota": nota})
        refrescar()
        st.success(_fechas_visible(f"Guardado. Diferencia contra el sistema: {pesos(monto - sistema)}."))
    if conteos:
        df = pd.DataFrame(conteos)[["Fecha", "Contó", "Monto contado", "Según sistema", "Diferencia", "Nota"]]
        for c in ("Monto contado", "Según sistema", "Diferencia"):
            df[c] = df[c].map(g.numero)
        st.dataframe(_fechas_visible(df.iloc[::-1]), hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="$%.2f")
                                    for c in ("Monto contado", "Según sistema", "Diferencia")})


def vista_proyeccion(usuario: str) -> None:
    st.caption(_fechas_visible("Cuánto dinero vas a tener cada semana: lo de hoy + lo que falta cobrar de los servicios agendados "
               "− nómina de cada viernes − pagos fijos del mes. Sirve para ver con tiempo si viene una semana apretada."))
    r = cargar_resultados()
    gl = cargar_global()
    if not r or not gl:
        return
    try:
        cob = datos_cobranza_meses(hoy().year, hoy().month, 1, hoy().isoformat())
        b = datos_banco(hoy().year, hoy().month, hoy().isoformat())
    except Exception as e:
        st.error(_fechas_visible(f"No se pudo leer el calendario o el banco ({type(e).__name__}). Intenta con 🔄."))
        return
    ult = [x for x in r["estados"] if not x["preliminar"]][-3:]
    factor = factor_iva_cobro(ult)
    cobros = {f: v * factor for f, v in cob["futuros"].items()}
    prom_sem = (sum(x["ventas_brutas"] for x in ult) / len(ult) * 12 / 52) if ult else 0.0
    modo = st.radio("Entradas", [f"Agendado o venta promedio ({pesos0(prom_sem)}/semana), lo que sea mayor",
                                 "Solo lo que ya está agendado"], horizontal=True, key="proy_modo")
    if modo.startswith("Agendado"):
        for a_, b2 in finanzas.semanas(hoy(), 6):
            dias = (b2 - a_).days + 1
            ag = sum(v for f, v in cobros.items() if a_ <= f <= b2)
            esperado = prom_sem * dias / 7
            if esperado > ag:
                cobros[b2] = cobros.get(b2, 0.0) + (esperado - ag)
    nom = nomina_semanal_promedio()
    guardados = [f for f in tabla_opcional("Pagos fijos") if str(f.get("Concepto") or "").strip()]
    carga = b["detalle"].get("Carga social", 0.0) or next(
        (x["carga_social"] for x in reversed(r["estados"]) if x.get("carga_social")), 0.0)
    fijos = guardados or finanzas.pagos_fijos_sugeridos(r["estados"], b["iva_cobrado"], carga)
    saldo = gl["efectivo"] + gl["banbajio"]
    filas = finanzas.proyeccion(hoy(), saldo, cobros, nom, fijos)
    c1, c2, c3 = st.columns(3)
    c1.metric("Hoy (banco + efectivo)", pesos0(saldo))
    minimo = min(filas, key=lambda x: x["Saldo al final"])
    c2.metric("Semana más apretada", pesos0(minimo["Saldo al final"]), minimo["Semana"], delta_color="off")
    c3.metric("Nómina por semana", pesos0(nom))
    if minimo["Saldo al final"] < nom:
        st.error(_fechas_visible(f"🔴 En la semana {minimo['Semana']} el dinero quedaría por debajo de una nómina. Adelanta cobros, "
                 "pide anticipos o mueve algún pago."))
    st.dataframe(_fechas_visible(pd.DataFrame(filas)), hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="$%.0f") for c in ("Entra", "Sale", "Saldo al final")})
    st.caption(_fechas_visible(f"\"Entra\" = lo que falta cobrar de los servicios del calendario, con IVA donde aplica (×{factor:.3f}); "
               "si lo agendado es menos que una semana normal, se completa con la venta promedio de los últimos 3 meses. "
               "No incluye lo que ya te deben de servicios pasados."))
    with st.expander("✏️ Pagos fijos del mes" + ("" if guardados else " (sugeridos: revísalos y guarda)")):
        st.caption(_fechas_visible("Lo que pagas cada mes y en qué día. Los sugeridos salen del promedio de los últimos 3 meses."))
        df = pd.DataFrame(fijos)[["Concepto", "Monto", "Día del mes", "Grupo", "Nota"]]
        df["Monto"] = df["Monto"].map(g.numero)
        df["Día del mes"] = df["Día del mes"].map(lambda x: int(g.numero(x) or 1))
        ed = st.data_editor(df, hide_index=True, width="stretch", num_rows="dynamic", key="fijos_ed",
                            column_config={"Monto": st.column_config.NumberColumn(format="$%.0f"),
                                           "Día del mes": st.column_config.NumberColumn(min_value=1, max_value=31)})
        if st.button("Guardar pagos fijos", key="fijos_btn"):
            gg = google()
            gg.asegurar_tabla(SHEET_ID, "Pagos fijos")
            for f in tabla_opcional("Pagos fijos")[::-1]:
                gg.actualizar(SHEET_ID, "Pagos fijos", f["_fila"], {"Concepto": "", "Monto": "", "Día del mes": "",
                                                                     "Grupo": "", "Nota": ""})
            filas_g = [x for x in ed.to_dict("records") if str(x.get("Concepto") or "").strip()]
            actuales = tabla_opcional("Pagos fijos")
            for i, x in enumerate(filas_g):
                d = {"Concepto": x["Concepto"], "Monto": round(float(x["Monto"] or 0), 2),
                     "Día del mes": int(x["Día del mes"] or 1), "Grupo": x.get("Grupo") or "", "Nota": x.get("Nota") or ""}
                if i < len(actuales):
                    gg.actualizar(SHEET_ID, "Pagos fijos", actuales[i]["_fila"], d)
                else:
                    gg.agregar(SHEET_ID, "Pagos fijos", d)
            refrescar()
            st.success(_fechas_visible("Pagos fijos guardados."))


def datos_panorama() -> dict | None:
    """Junta lo que necesitan el Tablero y el Balance (todo con caché)."""
    r, gl = cargar_resultados(), cargar_global()
    if not r or not gl:
        return None
    try:
        b = datos_banco(hoy().year, hoy().month, hoy().isoformat())
        cob = datos_cobranza_meses(hoy().year, hoy().month, 3, hoy().isoformat())
        fut = anticipos_futuros()
    except Exception as e:
        st.error(_fechas_visible(f"No se pudo leer el calendario o el banco ({type(e).__name__}). Intenta con 🔄."))
        return None
    cerrados = [x for x in r["estados"] if not x["preliminar"]]
    factor = factor_iva_cobro(cerrados[-3:])
    carga = b["detalle"].get("Carga social", 0.0) or next(
        (x["carga_social"] for x in reversed(r["estados"]) if x.get("carga_social")), 0.0)
    en_curso = next((x for x in r["estados"] if x["preliminar"]), None)
    nom_mes = (en_curso or (cerrados[-1] if cerrados else {})).get("nomina_total", 0.0)
    pagado_ag = bool(en_curso and hoy().month == 12 and (en_curso.get("aguinaldo_pagado") or 0) > 0) or (
        hoy().month == 12 and hoy().day > 20)
    manual = {str(f.get("Concepto")): f for f in tabla_opcional("Balance manual")}
    num_o_none = lambda k: (g.numero(manual[k].get("Monto")) if k in manual and str(manual[k].get("Monto")).strip() != ""
                            else None)
    banco = gl["banbajio"] if b.get("saldo_inicio") is None else round(b["saldo_inicio"] + b["neto"], 2)
    comprometido = {
        "IVA de este mes (se paga el 17 del próximo)": b["iva_cobrado"],
        "IMSS, INFONAVIT e ISN del mes": carga,
        "Próxima nómina (viernes)": nomina_semanal_promedio(),
        "Aguinaldo y prima vacacional acumulados": finanzas.provision_prestaciones(nom_mes, hoy().month, pagado_ag),
    }
    return {"r": r, "gl": gl, "b": b, "cob": cob, "fut": fut, "factor": factor, "banco": banco,
            "efectivo": gl["efectivo"], "comprometido": comprometido, "manual": manual, "num_o_none": num_o_none,
            "cerrados": cerrados, "en_curso": en_curso}


def vista_balance(usuario: str) -> None:
    st.header("📒 Balance")
    st.caption(_fechas_visible("Lo que tiene la empresa − lo que debe = lo que vale (patrimonio). Si el patrimonio crece mes con "
               "mes, el negocio está construyendo algo, aunque un mes salga bajo."))
    d = datos_panorama()
    if not d:
        return
    nn = d["num_o_none"]
    tiene = {"BanBajío": d["banco"], "Efectivo": d["efectivo"],
             "Clientes que deben (últimos 3 meses)": round(d["cob"]["por_cobrar"] * d["factor"], 2),
             "Equipo y camionetas (valor hoy)": nn("Equipo y camionetas"), "Otros (depósitos, Bankaool…)": nn("Otros activos")}
    debe = dict(d["comprometido"])
    debe.pop("Próxima nómina (viernes)", None)          # la semana en curso no se debe todavía
    debe["Anticipos de clientes (servicios por hacer)"] = round(sum(x["monto"] for x in d["fut"]), 2)
    debe["Préstamos de socias a la empresa"] = nn("Préstamos de socias")
    debe["Otras deudas (proveedores, tarjetas)"] = nn("Otras deudas")
    bal = finanzas.balance(tiene, debe)
    c1, c2, c3 = st.columns(3)
    c1.metric("Tiene", pesos0(bal["tiene"]))
    c2.metric("Debe", pesos0(bal["debe"]))
    c3.metric("Patrimonio", pesos0(bal["patrimonio"]))
    if bal["faltan"]:
        st.warning(_fechas_visible("Sin dato todavía: " + ", ".join(bal["faltan"]) + ". Llénalos abajo para que el balance sea completo."))
    a, b = st.columns(2)
    a.markdown("**Lo que tiene**")
    a.dataframe(_fechas_visible(pd.DataFrame([{"Concepto": k, "Monto": v} for k, v in tiene.items()])), hide_index=True,
                width="stretch", column_config={"Monto": st.column_config.NumberColumn(format="$%.0f")})
    b.markdown("**Lo que debe**")
    b.dataframe(_fechas_visible(pd.DataFrame([{"Concepto": k, "Monto": v} for k, v in debe.items()])), hide_index=True,
                width="stretch", column_config={"Monto": st.column_config.NumberColumn(format="$%.0f")})
    iva_ef = sum(x.get("iva_efectivo", 0) for x in d["cerrados"])
    if iva_ef:
        st.warning(_fechas_visible(f"⚖️ No incluido arriba: IVA de lo cobrado en efectivo en el año ≈ {pesos0(iva_ef)}. Si el SAT lo "
                   "reclamara, sería una deuda más (con recargos y multas). Revísalo con Janett."))
    st.caption(_fechas_visible("Clientes que deben: con IVA donde aplica. Aguinaldo acumulado: estimado con 18 días por año de la "
               "nómina del mes. IVA del mes: 16% de lo cobrado por banco, antes de restar el IVA de tus facturas."))
    with st.expander("✏️ Datos que solo tú sabes"):
        campos = [("Préstamos de socias", "¿Cuánto les debe hoy la empresa a ti y a Rosy por préstamos? (0 si nada)"),
                  ("Equipo y camionetas", "¿Cuánto valdrían hoy las camionetas y máquinas si las vendieras?"),
                  ("Otras deudas", "Proveedores por pagar, tarjetas, créditos"),
                  ("Otros activos", "Bankaool, depósitos en garantía, otros")]
        vals, notas = {}, {}
        for k, ayuda in campos:
            x, y = st.columns([1, 2])
            actual = nn(k)
            vals[k] = x.number_input(k, value=float(actual or 0.0), step=1000.0, format="%.2f", help=ayuda, key=f"bal_{k}")
            notas[k] = y.text_input("Nota", value=str(d["manual"].get(k, {}).get("Nota") or ""), key=f"baln_{k}")
        if st.button("Guardar", type="primary", key="bal_guardar"):
            ahora = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
            guardar_filas("Balance manual", [{"Concepto": k, "Monto": round(vals[k], 2), "Nota": notas[k],
                                              "Actualizó": usuario, "Fecha": ahora} for k, _ in campos], "Concepto")
            st.success(_fechas_visible("Guardado."))
            st.rerun()


def vista_tablero(usuario: str) -> None:
    st.header("🏠 Tablero")
    a, b = st.columns([3, 1])
    a.caption(_fechas_visible("Todo lo importante en una pantalla. El detalle está en 💰 Dinero, 📈 Resultados y 📒 Balance."))
    if b.button("🔄 Actualizar", width="stretch", key="tab_act"):
        try:
            google()._pestanas.clear()
        except Exception:
            pass
        for f in (datos_resultados, datos_global, datos_banco, datos_cobranza_meses, caja_del_mes, nomina_del_mes,
                  conciliacion_banco):
            f.clear()
        refrescar()
    d = datos_panorama()
    if not d:
        return
    r, b_ = d["r"], d["b"]
    dinero = d["banco"] + d["efectivo"]
    comp = sum(d["comprometido"].values())
    libre = dinero - comp
    st.subheader("💵 Dinero")
    c1, c2, c3 = st.columns(3)
    c1.metric("Hay hoy (banco + efectivo)", pesos0(dinero), f"banco {pesos0(d['banco'])} · efectivo {pesos0(d['efectivo'])}",
              delta_color="off")
    c2.metric("Ya está comprometido", pesos0(comp), help="\n".join(f"{k}: {pesos0(v)}" for k, v in d["comprometido"].items()))
    c3.metric("Dinero libre", pesos0(libre), delta_color="normal" if libre >= 0 else "inverse",
              delta="disponible" if libre >= 0 else "faltaría")
    with st.expander("¿Qué está comprometido?"):
        for k, v in d["comprometido"].items():
            st.markdown(_fechas_visible(f"- {k}: **{pesos0(v)}**"))
        st.caption(_fechas_visible("Estimados. El ISR del mes va aparte (pregúntale a Janett)."))

    st.subheader("📈 Ventas y ganancia")
    pe = resultados.punto_equilibrio([resultados.como_se_declara(x) for x in d["cerrados"][-3:]])
    en_curso = d["en_curso"]
    c1, c2, c3 = st.columns(3)
    if en_curso and pe:
        dias = calendar_dias(hoy().year, hoy().month)
        esperado = pe["equilibrio"] * hoy().day / dias
        c1.metric(f"Venta de {en_curso['mes'].lower()} (con IVA)", pesos0(en_curso["ventas_brutas"]),
                  f"{en_curso['ventas_brutas'] / pe['equilibrio'] * 100:.0f}% del mínimo", delta_color="off")
        c1.progress(min(en_curso["ventas_brutas"] / pe["equilibrio"], 1.0) if pe["equilibrio"] else 0.0,
                    text=f"Mínimo para no perder: {pesos0(pe['equilibrio'])}")
        if en_curso["ventas_brutas"] < esperado:
            c1.caption(_fechas_visible(f"Vas abajo del ritmo: al día {hoy().day} deberías llevar {pesos0(esperado)}."))
    acum = resultados.sumar(d["cerrados"]) if d["cerrados"] else None
    if acum:
        mo = acum["util_operacion"] / acum["netas"] * 100 if acum["netas"] else 0
        c2.metric("Margen de operación del año", f"{mo:.1f}%", pesos0(acum["util_operacion"]), delta_color="off",
                  help="Lo que gana la operación antes de impuestos y del sueldo de ustedes, contra ventas netas (con ley de IVA).")
        decl = resultados.como_se_declara(acum)
        c3.metric("Para dividendos en el año", pesos0(decl["dividendos"]),
                  f"con IVA de ley: {pesos0(acum['dividendos'])}", delta_color="off",
                  help="Arriba: como se declara hoy (efectivo sin IVA). Abajo: si todo pagara IVA, como marca la ley.")
    c1, c2, c3 = st.columns(3)
    c1.metric("Clientes que deben (3 meses)", pesos0(d["cob"]["por_cobrar"] * d["factor"]),
              f"{len(d['cob']['deudores'])} clientes", delta_color="off")
    c2.metric("Anticipos de servicios por venir", pesos0(sum(x["monto"] for x in d["fut"])), f"{len(d['fut'])} servicios",
              delta_color="off")
    if pe:
        c3.metric("Venta mínima al mes", pesos0(pe["equilibrio"]), f"promedio real {pesos0(pe['venta_promedio'])}",
                  delta_color="off", help="Con los últimos 3 meses cerrados, como se declara hoy el IVA.")

    # ---- Alertas
    st.subheader("🚦 Pendientes")
    alertas = []
    if b_["sin_clasificar"]:
        alertas.append(("🔴", f"{len(b_['sin_clasificar'])} cargo(s) del banco sin categoría", "💰 Dinero → Banco"))
    if b_.get("sin_leer"):
        alertas.append(("🔴", f"{b_['sin_leer']} aviso(s) del banco que no se pudieron leer", "Movimientos en Central"))
    pagos = tabla("Pagos")
    por_conf = [p for p in pagos if p.get("Estado") in ("Reportado por coordinadora", "Por confirmar")]
    if por_conf:
        alertas.append(("🟠", f"{len(por_conf)} pago(s) por confirmar", "💳 Cobranza"))
    gl = d["gl"]
    if gl.get("efectivo_evelyn"):
        alertas.append(("🔴", f"Efectivo en rojo (lo tiene otra persona): {pesos0(gl['efectivo_evelyn'])}", f"FIN{hoy().year}"))
    if gl.get("efectivo_sin_confirmar"):
        alertas.append(("🟠", f"Efectivo cobrado sin confirmar (sin color en FIN): {pesos0(gl['efectivo_sin_confirmar'])}",
                        f"FIN{hoy().year}"))
    ajustes = dict(conciliacion_banco(hoy().year, hoy().isoformat()))
    if hoy().month == 1:                       # en enero también diciembre del año pasado
        try:
            dic = conciliacion_banco(hoy().year - 1, hoy().isoformat()).get("DICIEMBRE")
            if dic is not None:
                ajustes[f"DICIEMBRE {hoy().year - 1}"] = dic
        except Exception:
            pass
    for mes, aj in ajustes.items():
        if abs(aj) > 1000:
            alertas.append(("🟠", f"{mes.capitalize()}: los avisos del banco no cuadran con el estado de cuenta por "
                                  f"{pesos0(aj)} (falta registrar algún movimiento)", "Movimientos en Central"))
    conteos = sorted([f for f in (conciliacion._fecha_mov(x.get("Fecha")) for x in tabla_opcional("Conteos de caja")) if f])
    if not conteos or (hoy() - conteos[-1]).days > 7:
        alertas.append(("🟠", "Caja sin contar en los últimos 7 días" if conteos else "Nunca se ha registrado un conteo de caja",
                        "💰 Dinero → Efectivo"))
    for f_ in (hoy().replace(day=1) - timedelta(days=1), hoy()):
        try:
            faltan = nomina_del_mes(f_.year, f_.month).get("sin_entregado") or []
        except Exception:
            faltan = []
        for sem in faltan:
            alertas.append(("🟠", f"Nómina {global2026.MESES[f_.month - 1].lower()}, semana {sem}: falta anotar "
                                  "\"Entregado\" (la app usó \"Efectivo a entregar\")", archivos.nombre("nomina", f_.year)))
    ant = hoy().replace(day=1) - timedelta(days=1)
    mes_ant = global2026.MESES[ant.month - 1]
    clave = mes_ant if ant.year == 2026 else f"{mes_ant} {ant.year}"
    if clave not in {str(f.get("Mes")).upper().strip() for f in tabla_opcional("Cierres de mes")}:
        alertas.append(("🟠", f"{mes_ant.capitalize()} {ant.year} no está cerrado", "📈 Resultados → Cierre"))
    pres = {str(f.get("Renglón")): g.numero(f.get("Monto mensual")) for f in tabla_opcional("Presupuesto")
            if g.numero(f.get("Monto mensual"))}
    if en_curso and pres:
        pasados = [k for k, v in (en_curso["costo"] | en_curso["operacion"]).items() if pres.get(k) and v > pres[k] * 1.05]
        if pasados:
            alertas.append(("🟠", "Se pasó el presupuesto en: " + ", ".join(pasados), "📈 Resultados → Presupuesto"))
    elif not pres:
        alertas.append(("⚪", "Todavía no hay presupuesto mensual", "📈 Resultados → Presupuesto"))
    mal = sum(len(resultados.revisar_categorias(fs)) for m, fs in r.get("filas", {}).items()
              if m in global2026.MESES[max(0, hoy().month - 2):hoy().month])
    if mal:
        alertas.append(("⚪", f"{mal} gasto(s) que parecen tener la categoría equivocada (este mes y el pasado)",
                        "📈 Resultados"))
    if "Préstamos de socias" not in d["manual"]:
        alertas.append(("⚪", "Falta el monto de préstamos de socias", "📒 Balance"))
    if not alertas:
        st.success(_fechas_visible("✅ Todo en orden."))
    for icono, texto, donde in alertas:
        st.markdown(_fechas_visible(f"{icono} {texto} — *{donde}*"))
    st.caption(_fechas_visible(f"Calculado {r['calculado']}. Los montos son estimados con FIN{hoy().year}, el banco, "
               f"Gastos {hoy().year} y el calendario."))


def vista_banco(usuario: str) -> None:
    hoy_ = datetime.now(TZ)
    anio, n_mes = anio_vista(), mes_vista()
    _boton_actualizar("banco_act", datos_banco)
    try:
        r = datos_banco(anio, n_mes, hoy_.strftime("%Y-%m-%d"))
    except Exception as e:
        st.error(_fechas_visible(f"No se pudo leer Movimientos ({type(e).__name__}). Intenta de nuevo con 🔄."))
        return
    mes = global2026.MESES[n_mes - 1].lower()
    if anio != hoy_.year:
        st.info(_fechas_visible(f"Estás viendo {mes} {anio}."))
    if r["saldo_inicio"] is None:
        ejemplo = "BanBajío cierre NOVIEMBRE" + ("" if anio == 2026 else f" {anio}")
        st.warning(_fechas_visible("Falta el saldo del estado de cuenta del mes pasado. Agrégalo en la pestaña "
                   f"\"Saldos iniciales\" de Central (Cuenta: \"{ejemplo}\")."))
        saldo = None
    else:
        saldo = round(r["saldo_inicio"] + r["neto"], 2)
    c1, c2, c3 = st.columns(3)
    c1.metric("🏦 Hay en BanBajío (estimado)", pesos0(saldo) if saldo is not None else "—")
    c2.metric("Entró este mes", pesos0(r["entradas"]))
    c3.metric("Salió este mes", pesos0(r["salidas_total"]))
    if r["sin_leer"]:
        st.warning(_fechas_visible(f"⚠️ {r['sin_leer']} aviso(s) del banco de este mes no se pudieron leer: el saldo "
                   "puede no ser exacto (Movimientos, Estado \"Formato no reconocido\")."))
    st.markdown(_fechas_visible(
        f"**Cómo se calcula:** {pesos(r['saldo_inicio'] or 0)} ({r['saldo_inicio_de']}) + entradas "
        f"{pesos(r['entradas'])} − salidas {pesos(r['salidas_total'])} = **{pesos(saldo or 0)}**. "
        "Sale de los avisos de BanBajío; compáralo con tu app del banco."))
    st.info(_fechas_visible(
        f"💡 **No todo es tuyo:** de lo que cobraste por banco en {mes}, ≈{pesos0(r['iva_cobrado'])} es IVA que se paga "
        "al SAT el próximo mes (antes de restar el IVA de tus gastos con factura). El ISR va aparte. Pregúntale a "
        "Janett el monto exacto."))
    filas = [{"Concepto": "Cobros de clientes", "Entra": r["cobros"], "Sale": 0.0}]
    if r["otros"]:
        filas.append({"Concepto": "Otros depósitos (Amazon, etc.)", "Entra": r["otros"], "Sale": 0.0})
    for k, v in r["salidas"].items():
        filas.append({"Concepto": k, "Entra": 0.0, "Sale": v})
    st.subheader(_fechas_visible(f"Movimientos de {mes}"))
    st.dataframe(_fechas_visible(pd.DataFrame(filas)), hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="$%.2f") for c in ("Entra", "Sale")})
    with st.expander("Detalle de las salidas por categoría"):
        st.dataframe(_fechas_visible(pd.DataFrame([{"Categoría": k, "Monto": v} for k, v in r["detalle"].items()])),
                     hide_index=True, width="stretch",
                     column_config={"Monto": st.column_config.NumberColumn(format="$%.2f")})
    if r["sin_clasificar"]:
        st.error(_fechas_visible(f"🔴 {len(r['sin_clasificar'])} cargo(s) sin clasificar. Ponles categoría en la pestaña "
                 "Movimientos de Central (columna Categoría) para que el estado de resultados salga bien."))
        st.dataframe(_fechas_visible(pd.DataFrame(r["sin_clasificar"])), hide_index=True, width="stretch",
                     column_config={"Importe": st.column_config.NumberColumn(format="$%.2f")})
    st.caption(_fechas_visible(f"Calculado {r['calculado']}."))


def vista_flujo(usuario: str) -> None:
    hoy_ = datetime.now(TZ)
    anio, n_mes = anio_vista(), mes_vista()
    _boton_actualizar("flujo_act", datos_global, datos_banco, caja_del_mes, nomina_del_mes)
    try:
        with st.spinner("Sumando entradas y salidas del año…"):
            r = datos_global(anio, n_mes, hoy_.date().isoformat())
            b = datos_banco(anio, n_mes, hoy_.strftime("%Y-%m-%d"))
    except Exception as e:
        st.error(_fechas_visible(f"No se pudo leer FIN{anio} / Movimientos ({type(e).__name__}). Espera 1 minuto y toca 🔄."))
        return
    st.caption(_fechas_visible("Flujo de efectivo = cuánto dinero entró y salió de verdad (no lo que ganaste). "
               "Por eso puede haber dinero aunque el estado de resultados salga en negativo, y al revés."))
    c1, c2, c3 = st.columns(3)
    c1.metric("💵 Efectivo (estimado)", pesos0(r["efectivo"]))
    c2.metric("🏦 BanBajío (estimado)", pesos0(r["banbajio"]))
    c3.metric("Total", pesos0(r["efectivo"] + r["banbajio"]))
    filas = []
    ef0 = r["saldo_inicial"]["efectivo"]
    ba0 = r["saldo_inicial"]["banbajio"]
    for f in r["filas"]:
        entra = f["Ingresos efectivo"] + f["Regreso Kibrit"] + f["Ingresos BanBajío"]
        sale = f["Gastos efectivo"] + f["Gastos BanBajío"]
        inicio = ef0 + ba0
        fin_ = f["Efectivo acumulado"] + f["BanBajío acumulado"]
        ajuste = round(fin_ - (inicio + entra - sale), 2)
        filas.append({"Mes": f["Mes"], "Había al empezar": inicio, "Entró": entra, "Salió": sale,
                      "Diferencia FIN vs banco": ajuste, "Hay al terminar": fin_, "Efectivo": f["Efectivo acumulado"], "BanBajío": f["BanBajío acumulado"]})
        ef0, ba0 = f["Efectivo acumulado"], f["BanBajío acumulado"]
    st.subheader("Mes por mes")
    st.dataframe(_fechas_visible(pd.DataFrame(filas)), hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="$%.0f")
                                for c in ("Había al empezar", "Entró", "Salió", "Diferencia FIN vs banco", "Hay al terminar",
                                          "Efectivo", "BanBajío")})
    st.caption(_fechas_visible("\"Entró\" incluye el efectivo que regresa de Kibrit; \"Salió\" incluye la transferencia a "
               "Kibrit, los impuestos y lo que se pagan las socias. \"Diferencia FIN vs banco\" = lo que de verdad quedó en "
               f"BanBajío (estado de cuenta) contra lo que diría FIN{anio}. Es normal que no sea cero: FIN anota cada pago en el "
               "mes del SERVICIO y el banco en el día que llega (anticipos de servicios del mes siguiente, pagos atrasados), "
               "y FIN no registra préstamos de socias ni depósitos de Amazon."))
    mes = global2026.MESES[n_mes - 1].lower()
    st.subheader(_fechas_visible(f"¿A dónde se fue el dinero del banco en {mes}?"))
    filas = [{"Concepto": k, "Monto": v} for k, v in b["salidas"].items()]
    st.dataframe(_fechas_visible(pd.DataFrame(filas)), hide_index=True, width="stretch",
                 column_config={"Monto": st.column_config.NumberColumn(format="$%.2f")})
    if b["sin_clasificar"]:
        st.error(_fechas_visible(f"🔴 {len(b['sin_clasificar'])} cargo(s) del banco sin clasificar: revísalos en "
                 "🏦 Cuánto hay en el banco."))
    st.caption(_fechas_visible(f"El efectivo es un cálculo con FIN{anio} y Gastos {anio}: compáralo con tu conteo de caja. Los "
               "saldos iniciales se cambian en 💵 Efectivo y los cierres del banco en la pestaña \"Saldos iniciales\"."))


def tabla_opcional(nombre: str) -> list[dict]:
    return tabla(nombre) if nombre in google().pestanas(SHEET_ID) else []


def guardar_filas(nombre: str, filas: list[dict], clave: str) -> None:
    """Escribe/actualiza renglones de una pestaña de Central por su columna clave."""
    gg = google()
    gg.asegurar_tabla(SHEET_ID, nombre)
    actuales = {str(f.get(clave)): f for f in tabla(nombre)}
    for d in filas:
        k = str(d.get(clave))
        if k in actuales:
            gg.actualizar(SHEET_ID, nombre, actuales[k]["_fila"], d)
        else:
            gg.agregar(SHEET_ID, nombre, d)
    refrescar()


def _tabla_html(filas: list, base: float) -> str:
    html = ['<table style="width:100%;border-collapse:collapse;font-size:0.95rem">']
    for c, m, tipo in filas:
        fuerte = tipo in ("total", "subtotal")
        fondo = "background:#f3efe6;" if tipo == "total" else ""
        p = f"{m / base * 100:.1f}%" if base else ""
        color = "color:#b42318;" if m < 0 and fuerte else ""
        html.append(f'<tr style="{fondo}border-top:1px solid #e5e5e5">'
                    f'<td style="padding:6px 4px;{"font-weight:700;" if fuerte else ""}">{c.strip()}'
                    f'<div style="font-size:0.78rem;color:#6b6b6b;font-weight:400;line-height:1.25">'
                    f'{resultados.explica(c)}</div></td>'
                    f'<td style="padding:6px 4px;text-align:right;white-space:nowrap;vertical-align:top;'
                    f'{"font-weight:700;" if fuerte else ""}{color}">{pesos0(m)}</td>'
                    f'<td style="padding:6px 4px;text-align:right;color:#6b6b6b;vertical-align:top">{p}</td></tr>')
    html.append("</table>")
    return "".join(html)


def cargar_resultados() -> dict | None:
    hoy_ = datetime.now(TZ)
    anio = anio_vista()
    try:
        with st.spinner(f"Leyendo FIN{anio}…"):
            return datos_resultados(anio, mes_vista(), hoy_.strftime("%Y-%m-%d"))
    except Exception as e:
        estado_http = getattr(getattr(e, "resp", None), "status", "")
        st.error(_fechas_visible(f"No se pudo leer FIN{anio} ({type(e).__name__} {estado_http}). Intenta de nuevo con 🔄."))
        return None


def vista_estado(usuario: str) -> None:
    anio = anio_vista()
    st.caption(_fechas_visible("Ventas − IVA − costo directo − gastos de operación − inversiones − impuestos − nómina directiva = "
               f"lo que queda para dividendos. Sale de FIN{anio}; el mes en curso es preliminar."))
    a, b = st.columns([3, 1])
    if b.button("🔄 Actualizar", width="stretch", key="res_act"):
        try:
            google()._pestanas.clear()
        except Exception:
            pass
        datos_resultados.clear()
    r = cargar_resultados()
    if not r:
        return
    estados = r["estados"]
    if not estados:
        st.info(_fechas_visible(f"Todavía no hay meses en FIN{anio}."))
        return
    nombres = [e["mes"].capitalize() + (" (preliminar)" if e["preliminar"] else "") for e in estados]
    cerrados = [e for e in estados if not e["preliminar"]]
    opciones = nombres + ["Año acumulado (meses cerrados)"]
    defecto = len(cerrados) - 1 if cerrados else 0
    eleccion = a.selectbox("Periodo", opciones, index=defecto)
    modo = st.radio("IVA del efectivo", ["Como marca la ley (todo lleva IVA)", "Como se declara hoy (efectivo sin IVA)"],
                    horizontal=True, key="res_modo_iva")
    if eleccion.startswith("Año"):
        e = resultados.sumar(cerrados, "Acumulado")
        mes_sel = None
    else:
        e = estados[nombres.index(eleccion)]
        mes_sel = e["mes"]
    e_ley = e
    if modo.startswith("Como se declara"):
        e = resultados.como_se_declara(e)
    if e["preliminar"]:
        st.warning(_fechas_visible(f"Mes en curso: los gastos salen de Gastos {anio}, la nómina semanal y los cargos del banco. "
                   "Se vuelve definitivo cuando copias los gastos a −" + e["mes"] + "."))

    c1, c2, c3, c4 = st.columns(4)
    pct = (lambda x: f"{x / e['netas'] * 100:.1f}%") if e["netas"] else (lambda x: "—")
    c1.metric("Ventas netas", pesos0(e["netas"]), help=resultados.explica("Ventas netas"))
    c2.metric("Utilidad bruta", pesos0(e["bruta"]), pct(e["bruta"]), delta_color="off",
              help=resultados.explica("Utilidad bruta"))
    c3.metric("Utilidad de operación", pesos0(e["util_operacion"]), pct(e["util_operacion"]), delta_color="off",
              help=resultados.explica("Utilidad de operación"))
    c4.metric("Para dividendos", pesos0(e["dividendos"]), pct(e["dividendos"]), delta_color="off",
              help=resultados.explica("Utilidad para dividendos"))

    st.markdown(_fechas_visible(_tabla_html(resultados.tabla(e), e["netas"])), unsafe_allow_html=True)
    st.caption(_fechas_visible("El % es contra ventas netas: de cada $100 que son de CleanTox, cuántos se van en ese concepto."))
    if e_ley.get("iva_efectivo"):
        st.warning(_fechas_visible(f"⚖️ IVA de lo cobrado en efectivo: {pesos0(e_ley['iva_efectivo'])}. Por ley todo servicio "
                   "lleva IVA aunque se pague en efectivo; hoy esa parte no se declara. Es una posible deuda con el SAT "
                   "(contingencia). Revísalo con Janett."))
    notas = []
    if e.get("prestaciones_apartadas"):
        notas.append(f"aguinaldo y prima vacacional apartados {pesos0(e['prestaciones_apartadas'])} (4.9% de la nómina)")
    if e.get("aguinaldo_pagado"):
        notas.append(f"aguinaldo pagado {pesos0(e['aguinaldo_pagado'])} (no se vuelve a restar: ya se fue apartando)")
    if e.get("kibrit"):
        notas.append(f"Kibrit, préstamos y traspasos {pesos0(e['kibrit'])} (no son gasto)")
    if notas:
        st.caption(_fechas_visible("Incluye: " + "; ".join(notas) + "."))

    # ---- Presupuesto contra real
    pres = {str(f.get("Renglón")): g.numero(f.get("Monto mensual")) for f in tabla_opcional("Presupuesto")
            if g.numero(f.get("Monto mensual"))}
    real = dict(e["costo"]) | dict(e["operacion"])
    meses_div = len(cerrados) if mes_sel is None else 1
    with st.expander("🎯 Presupuesto contra real" + (" (se pasó en algo)" if any(
            pres.get(k) and v > pres[k] * meses_div * 1.05 for k, v in real.items()) else "")):
        if pres:
            filas = finanzas.presupuesto_vs_real({k: v * meses_div for k, v in pres.items()}, real)
            st.dataframe(_fechas_visible(pd.DataFrame(filas)), hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="$%.0f")
                                        for c in ("Presupuesto", "Real", "Diferencia")})
        else:
            st.caption(_fechas_visible("Todavía no hay presupuesto. Abajo te propongo uno con el promedio de los últimos 3 meses."))
        ult = cerrados[-3:]
        prom = {}
        for x in ult:
            for k, v in (x["costo"] | x["operacion"]).items():
                prom[k] = prom.get(k, 0) + v / len(ult)
        base = pd.DataFrame([{"Renglón": k, "Monto mensual": float(pres.get(k, round(v, -2)))}
                             for k, v in sorted(prom.items(), key=lambda kv: -kv[1])])
        st.caption(_fechas_visible("Escribe cuánto quieres gastar al mes en cada renglón y guarda."))
        editado = st.data_editor(base, hide_index=True, width="stretch", key="pres_ed",
                                 column_config={"Monto mensual": st.column_config.NumberColumn(format="$%.0f")})
        if st.button("Guardar presupuesto", key="pres_guardar"):
            ahora = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
            guardar_filas("Presupuesto", [{"Renglón": f["Renglón"], "Monto mensual": round(float(f["Monto mensual"] or 0), 2),
                                           "Actualizó": usuario, "Fecha": ahora} for f in editado.to_dict("records")],
                          "Renglón")
            st.success(_fechas_visible("Presupuesto guardado."))

    # ---- Gastos que parecen mal clasificados
    filas_rev = []
    for m, fs in r.get("filas", {}).items():
        if mes_sel is None or m == mes_sel:
            filas_rev += [dict(x, Mes=m.capitalize()) for x in resultados.revisar_categorias(fs)]
    if filas_rev:
        with st.expander(f"🔎 {len(filas_rev)} gasto(s) que parecen tener la categoría equivocada"):
            st.caption(_fechas_visible(f"Por el concepto, parecen ir en otra categoría. Corrígelos en FIN{anio} (−MES, columna Campo) "
                       f"o en Gastos {anio} si el mes no ha cerrado. La app no cambia nada sola."))
            st.dataframe(_fechas_visible(pd.DataFrame(filas_rev)[["Mes", "Fecha", "Concepto", "Monto", "Categoría", "Sugerida"]]),
                         hide_index=True, width="stretch",
                         column_config={"Monto": st.column_config.NumberColumn(format="$%.2f")})

    if anio == hoy().year:
        seccion_cierre_mes(usuario, estados)

    st.subheader("Mes por mes")
    st.caption(_fechas_visible("Margen bruto = cuánto te deja cada $100 vendidos después de pagar el costo de hacer el servicio. "
               "Para dividendos = lo que sobró ese mes después de todo, incluido el sueldo de ustedes."))
    vista = [resultados.como_se_declara(x) if modo.startswith("Como se declara") else x for x in estados]
    st.dataframe(_fechas_visible(pd.DataFrame([{
        "Mes": n, "Ventas": x["ventas"], "Ventas netas": x["netas"], "Utilidad bruta": x["bruta"],
        "Margen bruto": (x["bruta"] / x["netas"] * 100) if x["netas"] else 0,
        "Gastos operación": x["operacion_total"], "Utilidad operación": x["util_operacion"],
        "Inversiones": x["inversion_total"], "Nómina directiva": x["directiva"], "Para dividendos": x["dividendos"]}
        for n, x in zip(nombres, vista)])
        .style.format({c: "${:,.0f}" for c in ["Ventas", "Ventas netas", "Utilidad bruta", "Gastos operación",
                                                 "Utilidad operación", "Inversiones", "Nómina directiva",
                                                 "Para dividendos"]}
                      | {"Margen bruto": "{:.1f}%"})),
        hide_index=True, width="stretch")
    st.caption(_fechas_visible(f"Calculado {r['calculado']}."))


def seccion_cierre_mes(usuario: str, estados: list[dict]) -> None:
    """Candado de cierre del mes pasado: se palomea y se registra en la pestaña "Cierres de mes"."""
    hoy_ = datetime.now(TZ)
    ant = hoy_.date().replace(day=1) - timedelta(days=1)          # último día del mes pasado
    a_ant, n_ant = ant.year, ant.month
    mes_ant = global2026.MESES[n_ant - 1]
    clave = mes_ant if a_ant == 2026 else f"{mes_ant} {a_ant}"     # 2026 se guardó sin año
    cierres = {str(f.get("Mes")).upper().strip(): f for f in tabla_opcional("Cierres de mes")}
    if clave in cierres:
        c = cierres[clave]
        st.success(_fechas_visible(f"🔒 {mes_ant.capitalize()} {a_ant} cerrado por {c.get('Cerró')} el {c.get('Fecha')}."))
        return
    if a_ant != hoy_.year:                 # en enero se cierra diciembre del año pasado
        try:
            estados = datos_resultados(a_ant, 12, hoy_.strftime("%Y-%m-%d"))["estados"]
        except Exception:
            estados = []
    e = next((x for x in estados if x["mes"] == mes_ant), None)
    try:
        b = datos_banco(a_ant, n_ant, hoy_.strftime("%Y-%m-%d"))
        sin_clas = len(b["sin_clasificar"])
    except Exception:
        sin_clas = -1
    ajuste = ajuste_banco_de(mes_ant, a_ant)
    conteos = [conciliacion._fecha_mov(f.get("Fecha")) for f in tabla_opcional("Conteos de caja")]
    ini = date(a_ant, n_ant, 25)
    caja_ok = any(f and ini <= f <= hoy_.date() for f in conteos)
    lista = finanzas.checklist_cierre(bool(e and not e["preliminar"]), ajuste, max(sin_clas, 0), caja_ok)
    with st.expander(f"🔓 Cierre de {mes_ant.lower()}: " + ("listo para cerrar" if all(x[1] for x in lista)
                                                         else f"faltan {sum(not x[1] for x in lista)} paso(s)")):
        for nombre, ok, ayuda in lista:
            st.markdown(_fechas_visible(f"{'✅' if ok else '⬜'} **{nombre}**" + ("" if ok else f" — {ayuda}")))
        nota = st.text_input("Nota (si cierras con algo pendiente, explica por qué)", key="cierre_nota")
        todo = all(x[1] for x in lista)
        if st.button(f"🔒 Cerrar {mes_ant.lower()}", key="cierre_btn", disabled=not (todo or nota.strip())):
            guardar_filas("Cierres de mes", [{
                "Mes": clave, "Cerró": usuario, "Fecha": hoy_.strftime("%Y-%m-%d %H:%M"),
                "FIN lleno": "Sí" if lista[0][1] else "No", "Banco cuadra": "Sí" if lista[1][1] else "No",
                "Cargos clasificados": "Sí" if lista[2][1] else "No", "Caja contada": "Sí" if lista[3][1] else "No",
                "Nota": nota}], "Mes")
            st.rerun()

@st.cache_data(ttl=3600, show_spinner=False)
def datos_indicadores(anio: int, mes_actual: int, _dia: str) -> dict:
    v26 = resultados.leer_ventas(google(), fin_id(anio), mes_actual)          # año que se ve
    v25 = resultados.leer_ventas(google(), fin_id(anio - 1), 12) if archivos.hay("fin", anio - 1) else {}   # año anterior
    return {"v26": v26, "v25": v25, "calculado": datetime.now(TZ).strftime("%d/%m/%Y %H:%M")}


def vista_indicadores(usuario: str) -> None:
    st.header("🎯 Indicadores de ventas")
    a, b = st.columns([3, 1])
    if b.button("🔄 Actualizar", width="stretch", key="ind_act"):
        try:
            google()._pestanas.clear()
        except Exception:
            pass
        datos_indicadores.clear()
        datos_resultados.clear()
    hoy = datetime.now(TZ)
    A, P = anio_vista(), anio_vista() - 1
    n_mes = mes_vista()
    try:
        with st.spinner(f"Leyendo FIN{A} y FIN{P}…"):
            d = datos_indicadores(A, n_mes, hoy.strftime("%Y-%m-%d"))
            r = datos_resultados(A, n_mes, hoy.strftime("%Y-%m-%d"))
    except Exception as e:
        estado_http = getattr(getattr(e, "resp", None), "status", "")
        st.error(_fechas_visible(f"No se pudo leer FIN ({type(e).__name__} {estado_http}). Intenta de nuevo con 🔄."))
        return
    v26, v25 = d["v26"], d["v25"]
    estados = {e["mes"]: e for e in r["estados"]}
    cerrados = [e for e in r["estados"] if not e["preliminar"]]
    meses_c = [e["mes"] for e in cerrados]

    # ---- Año contra año (mismos meses cerrados)
    def tot(v, meses, k):
        return sum(v.get(m, {}).get(k, 0) for m in meses)
    s25, s26 = tot(v25, meses_c, "servicios"), tot(v26, meses_c, "servicios")
    ve25, ve26 = tot(v25, meses_c, "ventas"), tot(v26, meses_c, "ventas")
    t25, t26 = (ve25 / s25 if s25 else 0), (ve26 / s26 if s26 else 0)
    var = lambda x, y: f"{(y / x - 1) * 100:+.1f}% vs {P}" if x else None
    st.subheader(f"Año contra año ({meses_c[0].capitalize()}–{meses_c[-1].capitalize()})" if meses_c else "Año contra año")
    c1, c2, c3 = st.columns(3)
    c1.metric(f"Ventas {A}", pesos0(ve26), var(ve25, ve26))
    c1.caption(f"Todo lo cobrado por servicios, comparado con los mismos meses de {P}.")
    c2.metric(f"Servicios {A}", f"{s26:,.0f}", var(s25, s26))
    c2.caption("Cuántos servicios se hicieron.")
    c3.metric(f"Ticket promedio {A}", pesos0(t26), var(t25, t26))
    c3.caption("Lo que paga en promedio un cliente por servicio (ventas ÷ servicios).")

    filas = []
    for m in resultados.MESES[:n_mes]:
        x26, x25 = v26.get(m, {}), v25.get(m, {})
        e = estados.get(m)
        mo = sum((e or {}).get("costo", {}).get(k, 0) for k in ("Mano de obra", "Tapetes (Felipe)", "Pulido de mármol"))
        filas.append({"Mes": m.capitalize() + (" (en curso)" if e and e["preliminar"] else ""),
                      f"Servicios {P}": x25.get("servicios", 0), f"Servicios {A}": x26.get("servicios", 0),
                      f"Ticket {P}": (x25.get("ventas", 0) / x25["servicios"]) if x25.get("servicios") else 0,
                      f"Ticket {A}": (x26.get("ventas", 0) / x26["servicios"]) if x26.get("servicios") else 0,
                      f"Ventas {P}": x25.get("ventas", 0), f"Ventas {A}": x26.get("ventas", 0),
                      "Mano de obra por servicio": (mo / x26["servicios"]) if x26.get("servicios") and e else 0})
    st.caption(_fechas_visible("Mano de obra por servicio = lo que pagas de nómina operativa, tapetes y mármol ÷ número de servicios. "
               "Si sube mientras el ticket no sube, cada servicio te deja menos."))
    st.dataframe(_fechas_visible(pd.DataFrame(filas).style.format(
        {f"Servicios {P}": "{:,.0f}", f"Servicios {A}": "{:,.0f}", f"Ticket {P}": "${:,.0f}", f"Ticket {A}": "${:,.0f}",
         f"Ventas {P}": "${:,.0f}", f"Ventas {A}": "${:,.0f}", "Mano de obra por servicio": "${:,.0f}"})),
        hide_index=True, width="stretch")

    # ---- Punto de equilibrio
    st.subheader("⚖️ Punto de equilibrio")
    st.caption(_fechas_visible("Es lo mínimo que necesitas vender al mes para pagar TODO (servicios, sueldos, renta, impuestos y "
               "el sueldo de ustedes) sin ganar ni perder. Abajo de esa cifra el negocio pierde ese mes."))
    ult = [resultados.como_se_declara(x) for x in cerrados[-3:]]
    pe = resultados.punto_equilibrio(ult)
    if pe:
        st.caption(_fechas_visible(f"Con los últimos {pe['meses']} meses cerrados: margen bruto {pe['margen_bruto']}%, gastos de "
                   f"operación e impuestos {pesos0(pe['fijos_operacion'])} al mes y nómina directiva "
                   f"{pesos0(pe['directiva'])} al mes."))
        e1, e2 = st.columns(2)
        e1.metric("Venta mínima al mes (quedar en $0)", pesos0(pe["equilibrio"]))
        e1.caption("Con IVA, igual que como cobras.")
        e2.metric("Venta promedio de esos meses", pesos0(pe["venta_promedio"]),
                  f"{pesos0(pe['venta_promedio'] - pe['equilibrio'])} vs mínimo")
        meta = st.number_input("¿Cuánto quieren repartir de dividendos al año (las dos socias)?", min_value=0.0,
                               value=550000.0, step=50000.0, format="%.0f")
        st.metric("Venta necesaria al mes para esa meta", pesos0(pe["ventas_para"](meta / 12)))
        st.caption(_fechas_visible("Lo que tendrías que vender cada mes para pagar todo y además juntar esos dividendos en el año."))
        en_curso = next((e for e in r["estados"] if e["preliminar"]), None)
        if en_curso and A == hoy.year:
            dias = calendar_dias(hoy.year, hoy.month)
            avance = en_curso["ventas"] / pe["equilibrio"] * 100 if pe["equilibrio"] else 0
            st.progress(min(avance / 100, 1.0),
                        text=f"{en_curso['mes'].capitalize()}: llevas {pesos0(en_curso['ventas'])} "
                             f"({avance:.0f}% del mínimo) al día {hoy.day} de {dias}")

    # ---- Por tipo de servicio y por quién atendió
    st.subheader(f"🧽 Qué vende más ({A}, meses cerrados)")
    conc, ate = {}, {}
    for mes_k, m in v26.items():
        if mes_k not in meses_c:          # solo meses cerrados, para comparar contra el costo del proveedor
            continue
        for k, (t, n) in m.get("por_concepto", {}).items():
            x = conc.setdefault(k, [0.0, 0]); x[0] += t; x[1] += n
        for k, (t, n) in m.get("por_atendio", {}).items():
            x = ate.setdefault(k, [0.0, 0]); x[0] += t; x[1] += n
    if conc:
        tot_v = sum(t for t, _ in conc.values()) or 1
        acum = resultados.sumar(cerrados) if cerrados else {"costo": {}}
        costo_prov = {"Tapetes (TAP)": acum["costo"].get("Tapetes (Felipe)", 0.0),
                      "Pulido de mármol": acum["costo"].get("Pulido de mármol", 0.0)}
        filas_c = []
        for k, (t, n) in sorted(conc.items(), key=lambda kv: -kv[1][0]):
            fila = {"Servicio": k, "Ventas": t, "% de la venta": t / tot_v * 100, "Servicios": n,
                    "Ticket promedio": t / n if n else 0}
            if k in costo_prov:
                neto = t / 1.16
                fila["Lo que queda tras pagar al proveedor"] = neto - costo_prov[k]
            filas_c.append(fila)
        st.caption(_fechas_visible(f"Por la columna Concepto de FIN{A}. En tapetes y pulido se resta lo que se le paga al proveedor "
                   "(Felipe / Isidro) para ver cuánto le queda a CleanTox (sin IVA, antes de camioneta y oficina)."))
        st.dataframe(_fechas_visible(pd.DataFrame(filas_c).style.format(
            {"Ventas": "${:,.0f}", "% de la venta": "{:.1f}%", "Servicios": "{:,.0f}", "Ticket promedio": "${:,.0f}",
             "Lo que queda tras pagar al proveedor": "${:,.0f}"}, na_rep="")), hide_index=True, width="stretch")
    if ate:
        st.caption(_fechas_visible(f"Por quién atendió al cliente (columna Atendió de FIN{A})."))
        st.dataframe(_fechas_visible(pd.DataFrame([{"Atendió": k, "Ventas": t, "Servicios": n, "Ticket promedio": t / n if n else 0}
                                                   for k, (t, n) in sorted(ate.items(), key=lambda kv: -kv[1][0])])
                                     .style.format({"Ventas": "${:,.0f}", "Servicios": "{:,.0f}", "Ticket promedio": "${:,.0f}"})),
                     hide_index=True, width="stretch")

    # ---- Fuente de los clientes y marketing
    st.subheader(f"📣 De dónde vienen las ventas ({A})")
    st.caption(_fechas_visible(f"Cuánto se vendió a clientes según cómo llegaron (columna Recomendación de FIN{A}). "
               "\"Venta digital por $1 de marketing\" = lo que vendieron Instagram y Google ÷ lo que pagaste de "
               "marketing ese mes. Si es menor a $5, el marketing está caro para lo que trae."))
    ff = []
    for m in resultados.MESES[:n_mes]:
        x = v26.get(m)
        if not x:
            continue
        fu, tot_m = x["fuentes"], x["ventas"] or 1
        e = estados.get(m)
        mkt = (e or {}).get("operacion", {}).get("Marketing digital", 0)
        digital = fu.get("Instagram / redes", 0) + fu.get("Google / internet", 0)
        fila = {"Mes": m.capitalize()}
        for k in resultados.FUENTES:
            fila[k] = fu.get(k, 0)
        fila["% sin dato"] = fu.get("Sin dato", 0) / tot_m * 100
        fila["Marketing gastado"] = mkt
        fila["Venta digital por $1 de marketing"] = (digital / mkt) if mkt else 0
        ff.append(fila)
    if ff:
        fmt = {k: "${:,.0f}" for k in resultados.FUENTES + ["Marketing gastado"]}
        fmt |= {"% sin dato": "{:.0f}%", "Venta digital por $1 de marketing": "${:,.2f}"}
        st.dataframe(_fechas_visible(pd.DataFrame(ff).style.format(fmt)), hide_index=True, width="stretch")
        sin = sum(f["Sin dato"] for f in ff) / max(sum(v26[m]["ventas"] for m in v26), 1) * 100
        if sin > 10:
            st.warning(_fechas_visible(f"⚠️ {sin:.0f}% de la venta del año no tiene anotado cómo llegó el cliente (columna "
                       f"Recomendación en FIN{A}). Sin ese dato no se puede medir el marketing."))
    st.caption(_fechas_visible(f"Calculado {d['calculado']}. Servicios y ventas de FIN{P} y FIN{A} (+MES)." + (
               " La fuente en 2025 solo existe de septiembre a diciembre." if P == 2025 else "")))


def calendar_dias(anio: int, mes: int) -> int:
    import calendar
    return calendar.monthrange(anio, mes)[1]


@st.cache_data(ttl=3600, show_spinner=False)
def datos_global(anio: int, mes_actual: int, _dia: str) -> dict:
    def gastos_corriente(n: int) -> dict:
        caja, _ = caja_del_mes(anio, n)
        nom = nomina_del_mes(anio, n)
        return {"efectivo": round(caja + nom["efectivo"], 2), "banbajio": cargos_banco_mes(anio, n),
                "bankaool": 0.0, "ingreso_banbajio": abonos_banco_mes(anio, n),
                "detalle": {"caja": caja, "nomina_efectivo": nom["efectivo"], "semanas": nom["semanas"],
                            "sin_leer": movimientos_sin_leer(anio, n)}}
    detalle = {}

    def gc(n: int) -> dict:
        d = gastos_corriente(n)
        detalle[n] = d.pop("detalle")
        return d
    saldos = _saldos_iniciales(anio, completo=True)
    r = global2026.leer(google(), fin_id(anio), mes_actual, gc, saldos, anio=anio)
    r["saldo_inicial"] = saldos
    r["detalle_corriente"] = detalle
    r["calculado"] = datetime.now(TZ).strftime("%d/%m/%Y %H:%M")
    return r


def vista_global(usuario: str) -> None:
    anio = anio_vista()
    st.subheader(f"🌐 Global {anio}")
    a, b = st.columns([3, 1])
    a.caption("Cuánto hay en efectivo y en BanBajío con todo el año: saldo inicial + ingresos − gastos.")
    if b.button("🔄 Actualizar ahora", width="stretch"):
        try:
            google()._pestanas.clear()
        except Exception:
            pass
        datos_global.clear()
        caja_del_mes.clear()
        nomina_del_mes.clear()
        refrescar()
    try:
        with st.spinner("Sumando ingresos y gastos de todo el año…"):
            r = datos_global(anio, mes_vista(), hoy().isoformat())
    except Exception as e:
        estado = getattr(getattr(e, "resp", None), "status", "")
        detalle = f" {estado}" if estado else ""
        if str(estado) == "429":
            st.error(_fechas_visible("Google pidió esperar: se hicieron demasiadas lecturas en un minuto. Espera 1 minuto y toca 🔄."))
        else:
            st.error(_fechas_visible(f"No se pudo leer FIN{anio} ({type(e).__name__}{detalle}). Intenta de nuevo con 🔄."))
        return
    sin_leer = sum(d.get("sin_leer", 0) for d in r.get("detalle_corriente", {}).values())
    if sin_leer:
        st.warning(_fechas_visible(f"⚠️ Hay {sin_leer} aviso(s) de BanBajío de este mes que no se pudieron leer: el saldo de "
                   "BanBajío puede no ser exacto. Revisa la pestaña Movimientos (Estado: Formato no reconocido)."))
    c1, c2 = st.columns(2)
    c1.metric("💵 Efectivo", pesos0(r["efectivo"]))
    c2.metric("🏦 BanBajío", pesos0(r["banbajio"]))
    c1, c2, c3 = st.columns(3)
    c1.metric("En tus manos (verde/morado)", pesos0(r["efectivo_en_manos"]))
    c2.metric("Rojo", pesos0(r["efectivo_evelyn"]))
    c3.metric("Cobrado sin confirmar (sin color)", pesos0(r["efectivo_sin_confirmar"]))
    si = r.get("saldo_inicial", global2026.SALDO_INICIAL)
    st.caption(_fechas_visible(f"Saldo inicial {si.get('origen', f'1-ene-{anio}')}: efectivo {pesos(si['efectivo'])} · "
               f"BanBajío {pesos(si['banbajio'])}. Calculado {r['calculado']}. Es un cálculo con FIN{anio}: compáralo "
               "con el estado de cuenta y con el conteo de caja."))
    with st.expander(f"✏️ Cambiar saldo inicial {anio}"):
        if anio == 2026:
            st.caption(_fechas_visible("Efectivo: cierre de FIN2025 (Flujo de efectivo a noviembre $786,064.49 + diciembre "
                       "−$13,255.10 − dividendos en efectivo $550,000 = $222,809.39). Si al 1-ene contaste otra "
                       "cantidad, ajústalo aquí."))
            nombres = ("Efectivo", "BanBajío")
        else:
            st.caption(_fechas_visible(f"Lo más exacto: el efectivo que contaste el 31-dic-{anio - 1} y el saldo del estado de "
                       f"cuenta de BanBajío al 31-dic-{anio - 1}. También puedes ponerlos en FIN{anio}, pestaña Datos "
                       "(G4 y G5). Lo que guardes aquí manda."))
            nombres = (f"Efectivo inicial {anio}", f"BanBajío inicial {anio}")
        a, b = st.columns(2)
        efe = a.number_input(f"Efectivo al 1-ene-{anio}", value=float(si["efectivo"]), step=1000.0, format="%.2f",
                             key=f"saldo_efe_{anio}")
        ban = b.number_input(f"BanBajío al 1-ene-{anio}", value=float(si["banbajio"]), step=1000.0, format="%.2f",
                             key=f"saldo_ban_{anio}")
        nota = st.text_input("Nota (de dónde sale el dato)", key="saldo_nota")
        if st.button("Guardar saldo inicial", type="primary"):
            gg = google()
            gg.asegurar_tabla(SHEET_ID, global2026.HOJA_SALDOS)
            ahora = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
            filas = {str(f.get("Cuenta")): f for f in tabla(global2026.HOJA_SALDOS)} \
                if global2026.HOJA_SALDOS in gg.pestanas(SHEET_ID) else {}
            for cuenta, monto in zip(nombres, (efe, ban)):
                datos = {"Cuenta": cuenta, "Monto": round(monto, 2), "Nota": nota, "Actualizó": usuario,
                         "Fecha": ahora}
                if cuenta in filas:
                    gg.actualizar(SHEET_ID, global2026.HOJA_SALDOS, filas[cuenta]["_fila"], datos)
                else:
                    gg.agregar(SHEET_ID, global2026.HOJA_SALDOS, datos)
            datos_global.clear()
            refrescar()
            st.rerun()
    for n, d in r.get("detalle_corriente", {}).items():
        st.info(_fechas_visible(f"**{global2026.MESES[n - 1].capitalize()} ({'en curso' if anio == hoy().year else 'sin cerrar'}):** su pestaña −{global2026.MESES[n - 1]} "
                f"todavía está vacía, así que los gastos son estimados: efectivo = Gastos {anio} "
                f"{pesos(d['caja'])} + nómina en efectivo {pesos(d['nomina_efectivo'])} ({d['semanas']} semanas); "
                "BanBajío = todos los cargos del banco del mes (incluye nómina por transferencia y retiros)."))
    cols = ["Ingresos efectivo", "Regreso Kibrit", "Gastos efectivo", "Queda efectivo", "Ingresos BanBajío",
            "Gastos BanBajío", "Queda BanBajío", "Efectivo acumulado", "BanBajío acumulado"]
    st.dataframe(_fechas_visible(pd.DataFrame(r["filas"])), hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="$%.0f") for c in cols})
    st.caption(_fechas_visible("Regreso Kibrit = transferencias de BanBajío por facturas (Campo \"Facturas\" en −MES) que regresan "
               "en efectivo: salen del banco y entran al efectivo. La comisión (columna Bankaool) se resta del efectivo. "
               "En el mes en curso, si ya hiciste una transferencia a Kibrit, el efectivo que regresa se verá hasta que "
               "llenes −MES."))


# =================================================================== almacén (app de Mitzi)

@st.cache_data(ttl=600, show_spinner=False)
def almacen_salidas(desde: date, hasta: date) -> tuple[list[dict], str]:
    if not ALMACEN.activo:
        return [], ""
    try:
        return ALMACEN.salidas(desde, hasta), ""
    except almacen.ErrorAlmacen as e:
        return [], str(e)


@st.cache_data(ttl=600, show_spinner=False)
def almacen_maquinas(desde: date, hasta: date) -> tuple[list[dict], list[dict], str]:
    if not ALMACEN.activo:
        return [], [], ""
    try:
        return ALMACEN.maquinas(), ALMACEN.movimientos_maquinas(desde, hasta), ""
    except almacen.ErrorAlmacen as e:
        return [], [], str(e)


def mandar_dia_a_almacen(dia: date) -> str:
    if not ALMACEN.activo:
        return ""
    try:
        servicios = [parsear_evento(ev, "Servicios CleanTox") for ev in eventos_dia(dia) if es_servicio(ev)]
        n = almacen.enviar_dias(ALMACEN, servicios, google().leer_tabla(SHEET_ID, "Asignaciones"), [dia], TZ)
        return f"📦 Almacén ya tiene los {n} servicios del {dia:%d/%m}."
    except almacen.ErrorAlmacen as e:
        return f"⚠️ No se pudo mandar a almacén: {e}"


def seccion_almacen_servicio(s) -> None:
    """En la ficha (oficina): insumos y máquinas que salieron para este servicio."""
    if not ALMACEN.activo:
        return
    d = fecha_servicio(s)
    movs, err = almacen_salidas(d - timedelta(days=3), d + timedelta(days=3))
    maqs, mmovs, err2 = almacen_maquinas(d - timedelta(days=3), d + timedelta(days=3))
    mios, mmios = almacen.de_servicio(movs, s.event_id), almacen.de_servicio(mmovs, s.event_id)
    with st.expander(f"📦 Insumos y máquinas ({len(mios)} movimientos, {len(mmios)} máquinas)"):
        if err or err2:
            st.warning(_fechas_visible(err or err2))
        if mios:
            costo = almacen.costo_por_servicio(mios).get(s.event_id, 0)
            st.dataframe(_fechas_visible(pd.DataFrame([{"Tipo": m.get("tipo"), "Insumo": m.get("insumo"),
                                        "Presentación": m.get("presentacion"), "Cantidad": m.get("cantidad"),
                                        "Costo": m.get("costo_total")} for m in mios])),
                         hide_index=True, width="stretch",
                         column_config={"Costo": st.column_config.NumberColumn(format="$%.2f")})
            st.caption(_fechas_visible(f"Costo de insumos del servicio (salidas − devoluciones, sin IVA): {pesos(costo)}"))
        else:
            st.caption(_fechas_visible("Almacén no ha registrado insumos para este servicio."))
        nombre = {m.get("id"): m.get("nombre") for m in maqs}
        for m in mmios:
            st.markdown(_fechas_visible(md(f"🛠️ {nombre.get(m.get('maquina_id'), m.get('maquina_id'))} · {m.get('persona') or ''}"
                           f" · {'regresó' if m.get('regreso') else '**no ha regresado**'}")))


def resumen_almacen(mes: date, servicios: list) -> None:
    """Resumen de la dueña: costo de insumos del mes y avisos de máquinas."""
    if not ALMACEN.activo:
        return
    fin = (mes.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    movs, err = almacen_salidas(mes, min(fin, hoy()))
    maqs, mmovs, err2 = almacen_maquinas(hoy() - timedelta(days=30), hoy())
    avisos = almacen.alertas_maquinas(maqs, mmovs, hoy())
    with st.expander(f"📦 Insumos y máquinas (almacén){' · ' + str(len(avisos)) + ' avisos' if avisos else ''}"):
        if err or err2:
            st.warning(_fechas_visible(err or err2))
        r = almacen.resumen_insumos(movs, {s.event_id: dotacion.tipo_base(s.tipo_servicio) for s in servicios})
        a, b = st.columns(2)
        a.metric("Insumos usados en servicios", pesos0(r["total"]), f"{len(r['por_servicio'])} servicios",
                 delta_color="off")
        b.metric("Merma y salidas sin servicio", pesos0(r["merma"] + r["sin_servicio"]), delta_color="off")
        if r["por_tipo"]:
            st.dataframe(_fechas_visible(pd.DataFrame(r["por_tipo"])), hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="$%.0f")
                                        for c in ("Costo total", "Promedio por servicio")})
        st.caption(_fechas_visible("Costo sin IVA de lo que salió de bodega. Es informativo: la compra de esos insumos ya está "
                   "en Gastos, así que no se resta otra vez del resultado."))
        for x in avisos:
            st.warning(_fechas_visible(x))


def vista_resumen(usuario: str) -> None:
    st.subheader("📊 Resumen del mes")
    meses, d = [], hoy().replace(day=1)
    for _ in range(6):
        meses.append(d)
        d = (d - timedelta(days=1)).replace(day=1)
    mes = st.selectbox("Mes", meses, format_func=_fechas_etiqueta(lambda m: f"{MESES_LARGO[m.month - 1].title()} {m.year}"),
                       label_visibility="collapsed")
    with st.spinner("Sumando venta, gastos y nómina del mes…"):
        servicios = [parsear_evento(ev, "Servicios CleanTox") for ev in eventos_mes(mes.year, mes.month)
                     if es_servicio(ev)]
        caja_del_mes(mes.year, mes.month)
        nomina_del_mes(mes.year, mes.month)
    servicios = [s for s in servicios if cobranza.cuenta_como_venta(s)]   # sábado = por reagendar (salvo penalización)
    hechos = [s for s in servicios if fecha_servicio(s) <= hoy()]
    cli = cobranza.por_cliente(hechos, tabla("Pagos"), tabla("Extras servicio"), tabla("Cobros externos"))
    r = cobranza.resumen(cli)
    agendado = cobranza.resumen(cobranza.por_cliente(servicios, [], tabla("Extras servicio"), []))["venta"]
    efectivo, cats_ef = caja_del_mes(mes.year, mes.month)
    banco = banco_del_mes(mes.year, mes.month)
    nom = nomina_del_mes(mes.year, mes.month)
    no_op = {c: v for c, v in cats_ef.items() if resultados.renglon_de(c)[0] in ("directiva", "fuera", "impuestos")}
    efectivo = round(efectivo - sum(no_op.values()), 2)
    cats_ef = {c: v for c, v in cats_ef.items() if c not in no_op}
    banco.setdefault("otros", {})
    for c, v in no_op.items():
        banco["otros"][f"{c} (efectivo)"] = v
    gastos = efectivo + banco["salidas"]

    a, b = st.columns(2)
    a.metric("Venta (sin IVA)", pesos0(r["venta"]), f"{len(hechos)} servicios hechos", delta_color="off")
    b.metric("Cobrado (sin IVA)", pesos0(r["cobrado"]), f"falta {pesos0(r['por_cobrar'])}", delta_color="off")
    a, b = st.columns(2)
    a.metric("Gastos de operación", pesos0(gastos), f"efectivo {pesos0(efectivo)} · banco {pesos0(banco['salidas'])}",
             delta_color="off")
    b.metric("Nómina", pesos0(nom["total"]), f"{nom['semanas']} semanas", delta_color="off")
    st.caption(_fechas_visible("La ganancia del mes está en 📈 Resultados y el dinero disponible en 💰 Dinero. Aquí solo va la "
               "operación del mes."))
    if agendado > r["venta"]:
        st.caption(_fechas_visible(f"Con lo que falta por hacer este mes, la venta agendada es {pesos0(agendado)}."))
    if mes == hoy().replace(day=1):
        mostrar_anticipos_futuros()
    st.caption(_fechas_visible(f"La venta es por servicio hecho (sin IVA); los gastos salen de Gastos {mes.year} (efectivo) y de los "
               "cargos de BanBajío de operación (sin nómina, impuestos, sueldo de socias, préstamos ni Kibrit)."))

    with st.expander("Gastos por categoría"):
        todas = dict(cats_ef)
        for c, v in banco["cats"].items():
            todas[f"{c} (banco)"] = v
        if todas:
            st.dataframe(_fechas_visible(pd.DataFrame(sorted(todas.items(), key=lambda t: -t[1]), columns=["Categoría", "Monto"])),
                         hide_index=True, width="stretch",
                         column_config={"Monto": st.column_config.NumberColumn(format="$%.0f")})
        else:
            st.caption(_fechas_visible("Sin gastos registrados en este mes."))
    with st.expander("Banco del mes"):
        a, b = st.columns(2)
        a.metric("Depósitos", pesos0(banco["entradas"]))
        b.metric("Cargos de operación", pesos0(banco["salidas"]))
        if banco.get("otros"):
            st.caption(_fechas_visible("Salieron también (no son gasto de operación): " + ", ".join(
                f"{k} {pesos0(v)}" for k, v in banco["otros"].items()) + "."))
        st.caption(_fechas_visible("Los depósitos incluyen IVA; la venta de arriba no. Sin nómina (va abajo)."))
    with st.expander("Nómina del mes"):
        a, b = st.columns(2)
        a.metric("Por transferencia", pesos0(nom["transfer"]))
        b.metric("En efectivo", pesos0(nom["efectivo"]))
    resumen_almacen(mes, hechos)


# =================================================================== CleanTox Central: gastos

@st.cache_data(ttl=3600, show_spinner=False)
def categorias_gasto() -> list[str]:
    try:
        filas = google().valores(fin_id(hoy().year), "Datos!B4:B40")
        lista = [f[0].strip() for f in filas if f and str(f[0]).strip()]
        return lista or CATEGORIAS_GASTO
    except Exception:
        return CATEGORIAS_GASTO


def subir_ticket(foto, fecha: date, quien: str, concepto: str) -> str:
    gg = google()
    datos, ext, mime = reducir_foto(foto)
    carpeta = gg.carpeta(fecha.strftime("%Y-%m"), gg.carpeta("TICKETS GASTOS"))
    fid = gg.subir(carpeta, f"{fecha.isoformat()} {quien} {concepto[:30]}.{ext}", datos, mime)
    return f"https://drive.google.com/file/d/{fid}/view"


def agregar_ticket_despues(x: dict, clave: str) -> None:
    """Para gastos guardados sin foto: subir el ticket después. Al subirlo pasa a 'Por aprobar'."""
    foto = st.file_uploader("📎 Subir foto del ticket", type=["jpg", "jpeg", "png", "heic", "webp"],
                            key=f"tk_{clave}_{x['ID']}")
    if foto is not None and st.button("Guardar ticket", key=f"tkb_{clave}_{x['ID']}", type="primary"):
        try:
            f = date.fromisoformat(str(x.get("Fecha"))[:10])
        except ValueError:
            f = hoy()
        link = subir_ticket(foto, f, x.get("Registró", ""), x.get("Concepto", ""))
        google().actualizar(SHEET_ID, "Gastos", x["_fila"], {"Ticket": link, "Estado": g.GASTO_PENDIENTE})
        monto = g.numero(x.get("Monto"))
        if monto > LIMITE_GASTO:
            try:
                google().enviar_correo(DUENAS, f"🧾 Gasto de {pesos(monto)} por aprobar – {x.get('Registró', '')}",
                                       f"{x.get('Registró', '')} subió el ticket de {x.get('Concepto', '')} "
                                       f"por {pesos(monto)}.\nTicket: {link}\nApruébalo en la app → Gastos.")
            except Exception:
                pass
        refrescar()
        st.session_state["aviso_gasto"] = "Ticket guardado ✅"
        st.rerun()


def proveedores_sin_factura() -> list[str]:
    nombres = [f.get("Nombre", "").strip() for f in tabla("Proveedores sin factura") if f.get("Nombre", "").strip()]
    return nombres or ["Lilach", "Mijal"]


def proveedor_sin_factura(concepto: str) -> bool:
    c = cobranza._sin_acentos(concepto).lower()
    return any(cobranza._sin_acentos(n).lower() in c for n in proveedores_sin_factura())


def fin_de_mes(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def guardar_gasto(quien: str, fecha: date, concepto: str, categoria: str, monto: float, metodo: str,
                  camioneta: str, foto, notas: str = "", sin_factura: bool = False) -> None:
    gg = google()
    ticket = subir_ticket(foto, fecha, quien, concepto) if foto is not None else ""
    factura = g.FACT_NO if (sin_factura or proveedor_sin_factura(concepto)) else g.FACT_PENDIENTE
    gg.agregar(SHEET_ID, "Gastos", {
        "Fecha": fecha.isoformat(), "Registró": quien, "Concepto": concepto, "Categoría": categoria,
        "Monto": round(monto, 2), "Método": metodo, "Camioneta": camioneta, "Ticket": ticket,
        "Estado": g.GASTO_PENDIENTE if ticket else g.GASTO_SIN_TICKET, "Notas": notas, "Factura": factura})
    if monto > LIMITE_GASTO and ticket:
        try:
            gg.enviar_correo(DUENAS, f"🧾 Gasto de {pesos(monto)} por aprobar – {quien}",
                             f"{quien} registró {concepto} ({categoria}) por {pesos(monto)} el {fecha:%d/%m/%Y}.\n"
                             f"Ticket: {ticket or 'sin foto'}\nApruébalo en la app → Gastos.")
        except Exception:
            pass
    refrescar()


def formulario_gasto(quien: str, clave: str) -> None:
    with st.form(f"gasto_{clave}", clear_on_submit=True):
        c1, c2 = st.columns(2)
        fecha = c1.date_input("Fecha", value=hoy(), max_value=hoy(), format="DD/MM/YYYY")
        monto = c2.number_input("Monto ($)", min_value=0.0, step=10.0)
        concepto = st.text_input("¿Qué se compró o pagó?", placeholder="Ej. gasolina Hyundai 1, caseta México-Toluca")
        c3, c4 = st.columns(2)
        categoria = c3.selectbox("Categoría", categorias_gasto())
        metodo = c4.selectbox("Cómo se pagó", ["Efectivo", "Tarjeta de la empresa", "Transferencia"])
        camioneta = st.selectbox("Camioneta (si aplica)", ["—"] + CAMIONETAS)
        foto = st.file_uploader("Foto del ticket (si no la tienes ahorita, la subes después)", type=["jpg", "jpeg", "png", "heic", "webp"])
        sin_fact = st.checkbox("Este proveedor no da factura (Lilach, Mijal…)")
        if st.form_submit_button("Guardar gasto", type="primary", width="stretch"):
            if monto <= 0 or len(concepto.strip()) < 3:
                st.error(_fechas_visible("Pon el monto y qué se compró."))
            else:
                guardar_gasto(quien, fecha, concepto.strip(), categoria, monto, metodo,
                              "" if camioneta == "—" else camioneta, foto, sin_factura=sin_fact)
                st.session_state["aviso_gasto"] = ("Gasto guardado ✅" + (
                    " · lo tiene que aprobar Linda o Rosy" if monto > LIMITE_GASTO else "")) if foto is not None \
                    else "Gasto guardado ⚠️ sin ticket: súbelo abajo (📎) cuando lo tengas. Sin ticket no se aprueba."
                st.rerun()


def copiar_a_caja(x: dict) -> str:
    """Al aprobar un gasto EN EFECTIVO, lo agrega como SALIDA en Gastos del año del gasto (pestaña del mes) con su
    fórmula de SALDO. Los de tarjeta o transferencia no tocan la caja (salen del banco)."""
    if re.search(r"Copiado a Gastos 20\d\d", str(x.get("Notas", ""))):
        return "Ya estaba en Gastos (caja chica)"
    if x.get("Método") != "Efectivo":
        return "No va a la caja chica (no fue en efectivo)"
    archivo = "Gastos"
    try:
        f = date.fromisoformat(str(x.get("Fecha"))[:10])
        archivo = archivos.nombre("gastos", f.year)
        gid = gastos_id(f.year)
        gg = google()
        mes = MESES_LARGO[f.month - 1]
        pestana = next((p for p in gg.pestanas(gid) if p.strip().upper() == mes), None)
        if not pestana:
            return f"⚠️ No se copió a {archivo}: no existe la pestaña {mes}"
        filas = gg.valores(gid, f"'{pestana}'!A1:K1000")
        ultima = max((i + 1 for i, r in enumerate(filas) if any(str(c).strip() for c in r[:5])), default=2)
        n = ultima + 1
        quien = x.get("Registró", "")
        if f.year <= 2026:
            saldo = f"=J{n - 1}-E{n}"
        else:      # misma fórmula que trae la plantilla 2027 (saldo = último saldo ± este renglón)
            saldo = (f'=IF(E{n}="","",LOOKUP(2,1/(J$3:J{n - 1}<>""),J$3:J{n - 1})'
                     f'+IF(LEFT(UPPER(TRIM(D{n})),7)="ENTRADA",E{n},-E{n}))')
        gg.escribir_fila(gid, f"'{pestana}'!A{n}:K{n}", [
            f"{f.day}/{f.month}/{f.year}", x.get("Concepto", ""), x.get("Categoría", ""), "SALIDA",
            g.numero(x.get("Monto")), "Efectivo", "", "", "", saldo,
            f"App CleanTox · {quien} · ticket: {x.get('Ticket', '')}"])
        return f"Copiado a {archivo} ({pestana.strip()}, fila {n})"
    except Exception as e:                              # nunca bloquear la aprobación
        return f"⚠️ No se copió a {archivo} ({type(e).__name__})"


def _copiado_en_caja(x: dict):
    """(id del archivo, nombre, pestaña, fila) si el gasto se copió a Gastos AÑO; si no, None."""
    m = re.search(r"Copiado a Gastos (20\d\d) \((.+?), fila (\d+)\)", str(x.get("Notas", "")))
    if not m:
        return None
    anio = int(m.group(1))
    return gastos_id(anio), archivos.nombre("gastos", anio), m.group(2), int(m.group(3))


def por_facturar(gastos: list[dict]) -> list[dict]:
    return [x for x in gastos if x.get("Factura") == g.FACT_PENDIENTE and x.get("Estado") != g.GASTO_RECHAZADO]


def seccion_por_facturar(usuario: str, gastos: list[dict]) -> None:
    pend = por_facturar(gastos)
    if not pend:
        return
    hoy_ = hoy()
    urgentes = [x for x in pend if str(x.get("Fecha", ""))[:7] == hoy_.strftime("%Y-%m")
                and (fin_de_mes(hoy_) - hoy_).days <= 5]
    vencidos = [x for x in pend if str(x.get("Fecha", ""))[:7] < hoy_.strftime("%Y-%m")]
    titulo = f"🧾 Tickets por facturar ({len(pend)}) · {pesos0(sum(g.numero(x.get('Monto')) for x in pend))}"
    with st.expander(titulo, expanded=bool(urgentes or vencidos)):
        if urgentes:
            st.warning(_fechas_visible(f"Faltan {(fin_de_mes(hoy_) - hoy_).days} días para que cierre el mes: muchos comercios ya no "
                       "facturan tickets de un mes anterior."))
        if vencidos:
            st.error(_fechas_visible(f"{len(vencidos)} tickets son de meses anteriores: revisa si el comercio todavía los factura."))
        st.caption(_fechas_visible("Factúralos en el portal de cada comercio (o pásale las fotos a Claude para que te ayude). "
                   "Cuando llegue la factura, márcala aquí con su folio fiscal. Si el comercio no factura, "
                   "márcalo como 'Sin factura'."))
        carpeta = google().carpeta(hoy_.strftime("%Y-%m"), google().carpeta("TICKETS GASTOS"))
        st.link_button("📂 Carpeta con los tickets del mes", f"https://drive.google.com/drive/folders/{carpeta}")
        for x in sorted(pend, key=lambda x: str(x.get("Fecha"))):
            with st.container(border=True):
                st.markdown(_fechas_visible(md(f"**{pesos0(g.numero(x.get('Monto')))}** · {x.get('Concepto')} · {x.get('Fecha')} "
                               f"· {x.get('Método')} · {x.get('Registró')}")))
                a, b, c = st.columns([2, 1, 1])
                if x.get("Ticket"):
                    a.link_button("Ver ticket", x["Ticket"])
                else:
                    a.caption("📎 falta foto")
                folio = a.text_input("Folio fiscal (UUID)", key=f"uuid_{x['ID']}", label_visibility="collapsed",
                                     placeholder="Folio fiscal (opcional)")
                if b.button("✅ Facturado", key=f"fac_{x['ID']}", width="stretch"):
                    google().actualizar(SHEET_ID, "Gastos", x["_fila"],
                                        {"Factura": g.FACT_HECHA, "Folio fiscal": folio.strip()})
                    refrescar(); st.rerun()
                if c.button("Sin factura", key=f"nof_{x['ID']}", width="stretch"):
                    google().actualizar(SHEET_ID, "Gastos", x["_fila"], {"Factura": g.FACT_NO})
                    refrescar(); st.rerun()


def cambiar_categoria_gasto(x: dict, nueva: str, usuario: str) -> str:
    """Cambia la categoría en Central y, si el gasto se copió a la caja chica (Gastos AÑO), también ahí.
    Antes de tocar la caja comprueba que ese renglón sea el mismo gasto (mismo monto)."""
    anterior = x.get("Categoría") or "sin categoría"
    cuando = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
    aviso = "Categoría cambiada en la app."
    caja = None
    try:
        caja = _copiado_en_caja(x)
    except Exception as e:
        aviso += f" ⚠️ No se encontró el archivo de caja ({e}): cámbiala ahí a mano."
    if caja:
        gid, archivo, pestana, n = caja
        try:
            gg = google()
            real = next((p for p in gg.pestanas(gid) if p.strip().upper() == pestana.strip().upper()), None)
            fila = (gg.valores(gid, f"'{real}'!A{n}:E{n}") or [[]])[0] if real else []
            if real and len(fila) >= 5 and abs(g.numero(fila[4]) - g.numero(x.get("Monto"))) <= 1:
                gg.escribir_fila(gid, f"'{real}'!C{n}:C{n}", [nueva])
                aviso += f" También en {archivo} ({pestana}, fila {n})."
            else:
                aviso += (f" ⚠️ En {archivo} ({pestana}, fila {n}) el renglón ya no coincide con este gasto: "
                          "cámbiala ahí a mano.")
        except Exception as e:
            aviso += f" ⚠️ No se pudo cambiar en {archivo} ({type(e).__name__}): cámbiala ahí a mano."
    nota = str(x.get("Notas", ""))
    nota = (nota + " · " if nota else "") + f"Categoría: {anterior} → {nueva} ({usuario.split('@')[0]}, {cuando})"
    google().actualizar(SHEET_ID, "Gastos", x["_fila"], {"Categoría": nueva, "Notas": nota})
    return aviso


def seccion_cambiar_categoria(gastos: list[dict], usuario: str) -> None:
    """Solo dueñas: cambiar la categoría de cualquier gasto no rechazado (aprobado o no)."""
    vivos = sorted([x for x in gastos if x.get("Estado") != g.GASTO_RECHAZADO and x.get("ID")],
                   key=lambda x: str(x.get("Fecha", "")), reverse=True)[:300]
    if not vivos:
        return
    with st.expander("✏️ Cambiar la categoría de un gasto"):
        busca = st.text_input("Buscar", key="cat_buscar", placeholder="Concepto, persona o monto")
        if busca.strip():
            b = busca.strip().lower()
            vivos = [x for x in vivos if b in f"{x.get('Concepto')} {x.get('Registró')} {x.get('Monto')}".lower()]
        if not vivos:
            st.caption(_fechas_visible("No hay gastos con esa búsqueda."))
            return
        etiqueta = {x["ID"]: f"{x.get('Fecha')} · {pesos(g.numero(x.get('Monto')))} · {x.get('Concepto')} · "
                             f"{x.get('Categoría') or 'sin categoría'} · {x.get('Estado')}" for x in vivos}
        gid = st.selectbox("Gasto", list(etiqueta), format_func=_fechas_etiqueta(lambda i: etiqueta[i]), key="cat_gasto")
        x = next(v for v in vivos if v["ID"] == gid)
        cats = categorias_gasto()
        actual = x.get("Categoría")
        nueva = st.selectbox("Nueva categoría", cats, index=cats.index(actual) if actual in cats else 0,
                             key=f"cat_nueva_{gid}")
        if st.button("Guardar categoría", key=f"cat_ok_{gid}", type="primary", disabled=nueva == actual):
            st.session_state["aviso_gasto"] = cambiar_categoria_gasto(x, nueva, usuario)
            refrescar(); st.rerun()


def puede_corregir_monto(usuario: str) -> bool:
    return MODO_LOCAL or es_duena(usuario) or usuario.lower().strip() in CORRIGEN_MONTOS


def corregir_monto_gasto(x: dict, nuevo: float, motivo: str, usuario: str) -> str:
    """Cambia el monto en Central y, si el gasto se copió a la caja chica (Gastos AÑO), también ahí
    (solo si ese renglón todavía tiene el monto anterior, para no pisar otro gasto)."""
    anterior = g.numero(x.get("Monto"))
    cuando = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
    aviso = f"Monto corregido: {pesos(anterior)} → {pesos(nuevo)}."
    caja = None
    try:
        caja = _copiado_en_caja(x)
    except Exception as e:
        aviso += f" ⚠️ No se encontró el archivo de caja ({e}): corrígelo ahí a mano."
    if caja:
        gid, archivo, pestana, n = caja
        try:
            gg = google()
            real = next((p for p in gg.pestanas(gid) if p.strip().upper() == pestana.strip().upper()), None)
            fila = (gg.valores(gid, f"'{real}'!A{n}:E{n}") or [[]])[0] if real else []
            if real and len(fila) >= 5 and abs(g.numero(fila[4]) - anterior) <= 0.5:
                gg.escribir_fila(gid, f"'{real}'!E{n}:E{n}", [round(nuevo, 2)])
                aviso += f" También en {archivo} ({pestana}, fila {n})."
            else:
                aviso += (f" ⚠️ En {archivo} ({pestana}, fila {n}) el renglón ya no coincide con este gasto: "
                          "corrígelo ahí a mano.")
        except Exception as e:
            aviso += f" ⚠️ No se pudo corregir en {archivo} ({type(e).__name__}): corrígelo ahí a mano."
    nota = str(x.get("Notas", ""))
    nota = (nota + " · " if nota else "") + (f"Monto: {pesos(anterior)} → {pesos(nuevo)} "
                                             f"({usuario.split('@')[0]}, {cuando}): {motivo}")
    google().actualizar(SHEET_ID, "Gastos", x["_fila"], {"Monto": round(nuevo, 2), "Notas": nota})
    return aviso


def seccion_corregir_monto(gastos: list[dict], usuario: str) -> None:
    """Corregir el monto de un gasto mal capturado. Pide motivo y deja la historia en Notas."""
    vivos = sorted([x for x in gastos if x.get("Estado") != g.GASTO_RECHAZADO and x.get("ID")],
                   key=lambda x: str(x.get("Fecha", "")), reverse=True)[:300]
    if not vivos:
        return
    with st.expander("✏️ Corregir el monto de un gasto"):
        busca = st.text_input("Buscar", key="mon_buscar", placeholder="Concepto, persona o monto")
        if busca.strip():
            b = busca.strip().lower()
            vivos = [x for x in vivos if b in f"{x.get('Concepto')} {x.get('Registró')} {x.get('Monto')}".lower()]
        if not vivos:
            st.caption(_fechas_visible("No hay gastos con esa búsqueda."))
            return
        etiqueta = {x["ID"]: f"{x.get('Fecha')} · {pesos(g.numero(x.get('Monto')))} · {x.get('Concepto')} · "
                             f"{x.get('Registró')} · {x.get('Estado')}" for x in vivos}
        gid = st.selectbox("Gasto", list(etiqueta), format_func=_fechas_etiqueta(lambda i: etiqueta[i]), key="mon_gasto")
        x = next(v for v in vivos if v["ID"] == gid)
        if x.get("Ticket"):
            st.link_button("Ver ticket", x["Ticket"])
        actual = g.numero(x.get("Monto"))
        nuevo = st.number_input("Monto correcto", min_value=0.0, value=float(actual), step=1.0, format="%.2f",
                                key=f"mon_nuevo_{gid}")
        motivo = st.text_input("Motivo", key=f"mon_motivo_{gid}", placeholder="Ej. faltó un cero, el ticket dice otra cosa")
        listo = abs(nuevo - actual) > 0.004 and motivo.strip() and nuevo > 0
        if st.button("Guardar monto", key=f"mon_ok_{gid}", type="primary", disabled=not listo):
            st.session_state["aviso_gasto"] = corregir_monto_gasto(x, nuevo, motivo.strip(), usuario)
            refrescar(); st.rerun()


def puede_aprobar_gasto(usuario: str, gasto: dict) -> bool:
    r = rol(usuario)
    if r == "dueña":
        return True
    return (r == "administración" and g.numero(gasto.get("Monto")) <= LIMITE_GASTO
            and gasto.get("Registró") != usuario)


def vista_gastos(usuario: str) -> None:
    st.subheader("🧾 Gastos")
    aviso = st.session_state.pop("aviso_gasto", None)
    if aviso:
        st.success(_fechas_visible(aviso))
    gastos = tabla("Gastos")
    pend = [x for x in gastos if x.get("Estado") == g.GASTO_PENDIENTE]
    if pend and rol(usuario) in ("dueña", "administración"):
        st.markdown(_fechas_visible(f"**Por aprobar ({len(pend)})**"))
        for x in pend:
            with st.container(border=True):
                st.markdown(_fechas_visible(md(f"**{pesos(g.numero(x.get('Monto')))}** · {x.get('Concepto')} · {x.get('Categoría')}  \n"
                               f"{x.get('Registró')} · {x.get('Fecha')} · {x.get('Método')}"
                               + (f" · {x.get('Camioneta')}" if x.get("Camioneta") else ""))))
                if x.get("Ticket"):
                    st.link_button("Ver ticket", x["Ticket"])
                else:
                    st.caption(_fechas_visible("⚠️ Sin foto de ticket"))
                if puede_aprobar_gasto(usuario, x):
                    a, b = st.columns(2)
                    cambio = None
                    if a.button("Aprobar", key=f"ga_{x['ID']}", width="stretch"):
                        cambio = g.GASTO_APROBADO
                    if b.button("Rechazar", key=f"gr_{x['ID']}", width="stretch"):
                        cambio = g.GASTO_RECHAZADO
                    if cambio:
                        nota = x.get("Notas", "")
                        if cambio == g.GASTO_APROBADO:
                            nota = (nota + " · " if nota else "") + copiar_a_caja(x)
                        google().actualizar(SHEET_ID, "Gastos", x["_fila"], {
                            "Estado": cambio, "Aprobó": usuario, "Notas": nota,
                            "Fecha aprobación": datetime.now(TZ).strftime("%Y-%m-%d %H:%M")})
                        refrescar(); st.rerun()
                elif g.numero(x.get("Monto")) > LIMITE_GASTO:
                    st.caption(_fechas_visible(f"Más de {pesos(LIMITE_GASTO)}: lo aprueba Linda o Rosy."))
                else:
                    st.caption(_fechas_visible("Lo registraste tú: lo aprueba otra persona."))

    sin_tk = [x for x in gastos if x.get("Estado") == g.GASTO_SIN_TICKET]
    if sin_tk:
        st.markdown(_fechas_visible(f"**Faltan tickets ({len(sin_tk)})**"))
        for x in sin_tk:
            with st.container(border=True):
                st.markdown(_fechas_visible(md(f"**{pesos(g.numero(x.get('Monto')))}** · {x.get('Concepto')} · {x.get('Registró')} "
                               f"· {x.get('Fecha')}")))
                agregar_ticket_despues(x, "of")

    if rol(usuario) in ("dueña", "administración"):
        seccion_por_facturar(usuario, gastos)
    if rol(usuario) == "dueña":
        seccion_cambiar_categoria(gastos, usuario)
    if puede_corregir_monto(usuario):
        seccion_corregir_monto(gastos, usuario)

    with st.expander("➕ Registrar un gasto", expanded=not pend):
        formulario_gasto(usuario, "oficina")

    mes = hoy().strftime("%Y-%m")
    del_mes = [x for x in gastos if str(x.get("Fecha", "")).startswith(mes) and x.get("Estado") != g.GASTO_RECHAZADO]
    if del_mes:
        st.markdown(_fechas_visible(f"**Este mes:** {pesos(sum(g.numero(x.get('Monto')) for x in del_mes))}"))
        por_cat: dict[str, float] = {}
        for x in del_mes:
            por_cat[x.get("Categoría") or "Sin categoría"] = por_cat.get(x.get("Categoría") or "Sin categoría", 0) + g.numero(x.get("Monto"))
        st.dataframe(_fechas_visible(pd.DataFrame(sorted(por_cat.items(), key=lambda t: -t[1]), columns=["Categoría", "Monto"])),
                     hide_index=True, width="stretch",
                     column_config={"Monto": st.column_config.NumberColumn(format="$%.2f")})

    if rol(usuario) in ("dueña", "administración"):
        with st.expander("🔗 Links para que choferes y personal registren sus gastos"):
            st.caption(_fechas_visible("Cada persona tiene su propio link (no vence). Si alguien se va, márcalo como inactivo "
                       "en la pestaña Personal y su link deja de funcionar."))
            tels = telefonos_personal()
            for nombre in personal():
                link = enlaces.crear_link_gastos(APP_URL, LINK_SECRET, nombre)
                a, b = st.columns([3, 1])
                a.markdown(md(f"**{nombre}**"))
                texto = (f"Hola {nombre.split()[0]} 👋 Este es tu link para registrar los gastos que hagas "
                         f"(gasolina, casetas, insumos…). Siempre sube la foto del ticket: {link}")
                if nombre in tels:
                    b.link_button("WhatsApp", wa(tels[nombre], texto))
                else:
                    b.caption("sin teléfono")


def vista_gastos_personal(qp) -> None:
    st.image("logo.png", width=170)
    persona = enlaces.persona_de_codigo(LINK_SECRET, qp.get("g", ""), personal())
    if not persona:
        st.error(_fechas_visible("Este link no es válido. Pide uno nuevo a la oficina."))
        st.stop()
    st.title("Mis gastos")
    st.caption(_fechas_visible(md(persona)))
    aviso = st.session_state.pop("aviso_gasto", None)
    if aviso:
        st.success(_fechas_visible(aviso))
    formulario_gasto(persona, "personal")
    mios = [x for x in tabla("Gastos") if x.get("Registró") == persona][-10:]
    if mios:
        st.markdown(_fechas_visible("**Últimos que registraste**"))
        icono = {g.GASTO_APROBADO: "✅", g.GASTO_RECHAZADO: "✖", g.GASTO_SIN_TICKET: "📎"}
        for x in reversed(mios):
            st.markdown(_fechas_visible(md(f"{icono.get(x.get('Estado'), '⏳')} {x.get('Fecha')} · {pesos(g.numero(x.get('Monto')))}"
                           f" · {x.get('Concepto')}" + (" · **falta ticket**" if x.get("Estado") == g.GASTO_SIN_TICKET
                                                        else ""))))
            if x.get("Estado") == g.GASTO_SIN_TICKET:
                agregar_ticket_despues(x, "per")


# =================================================================== ASISTENCIA (reemplaza FiscoClic)

def pedir_ubicacion() -> None:
    """Pide la ubicación al teléfono y recarga la página con lat/lon/acc/t en el link (o geo=errN)."""
    js = ("(function(){function go(o){const u=new URL(window.location.href);"
          "['lat','lon','acc','t','geo'].forEach(function(k){u.searchParams.delete(k);});"
          "for(const k in o){u.searchParams.set(k,o[k]);}window.location.replace(u.toString());}"
          "if(!navigator.geolocation){go({geo:'no'});return;}"
          "navigator.geolocation.getCurrentPosition(function(p){go({lat:p.coords.latitude.toFixed(6),"
          "lon:p.coords.longitude.toFixed(6),acc:Math.round(p.coords.accuracy),t:Date.now()});},"
          "function(e){go({geo:'err'+e.code});},{enableHighAccuracy:true,timeout:20000,maximumAge:0});})();")
    st.html("<script>" + js + "</script>", unsafe_allow_javascript=True)


GEO_ERROR = {
    "err1": "No diste permiso de ubicación. Cuando el teléfono pregunte, elige **Permitir**. Si ya dijiste que no: "
            "en iPhone ve a Ajustes → Privacidad → Localización y actívala para el navegador; en Android toca el "
            "candado junto a la dirección de la página → Permisos → Ubicación → Permitir.",
    "err2": "El teléfono no pudo saber dónde estás. Prende la ubicación (GPS) y vuelve a intentar.",
    "err3": "Tardó mucho en encontrar tu ubicación. Sal a un lugar abierto o junto a una ventana y vuelve a intentar.",
    "no": "Este navegador no da la ubicación. Abre el link en Chrome o Safari.",
}
LIMPIAR_GEO = dict(lat=None, lon=None, acc=None, t=None, geo=None)


def config_app() -> list[dict]:
    return tabla(asistencia.HOJA_CONFIG)


def guardar_config(clave: str, valor, usuario: str) -> None:
    gg = google()
    previo = next((c for c in config_app() if str(c.get("Clave")) == clave), None)
    datos = {"Valor": valor, "Actualizó": usuario, "Fecha": ahora_iso()}
    if previo:
        gg.actualizar(SHEET_ID, asistencia.HOJA_CONFIG, previo["_fila"], datos)
    else:
        gg.agregar(SHEET_ID, asistencia.HOJA_CONFIG, {"Clave": clave, **datos})


def seccion_solicitudes(persona: str) -> None:
    """En el link personal: pedir vacaciones o permiso y ver cómo van sus solicitudes."""
    aviso = st.session_state.pop("aviso_solicitud", None)
    if aviso:
        st.success(_fechas_visible(aviso))
    mias = asistencia.solicitudes_de(tabla(asistencia.HOJA_SOLICITUDES), persona)
    with st.expander("🏖️ Pedir vacaciones o permiso"):
        with st.form(f"solicitud_{st.session_state.get('n_solicitud', 0)}"):
            tipo = st.radio("¿Qué necesitas?", asistencia.TIPOS_SOLICITUD, horizontal=True,
                            help="Vacaciones se pagan. Permiso es sin sueldo.")
            h = hoy()
            c1, c2 = st.columns(2)
            desde = c1.date_input("Desde", value=h + timedelta(days=1), min_value=h, format="DD/MM/YYYY")
            hasta = c2.date_input("Hasta", value=h + timedelta(days=1), min_value=h, format="DD/MM/YYYY")
            motivo = st.text_area("Motivo", max_chars=300, placeholder="Ej. cita médica, asunto familiar…")
            if st.form_submit_button("Enviar solicitud", type="primary", width="stretch"):
                dias = asistencia.dias_habiles(desde, hasta)
                if hasta < desde:
                    st.error(_fechas_visible("La fecha 'Hasta' no puede ser antes de 'Desde'."))
                elif not dias:
                    st.error(_fechas_visible("Esas fechas son sábado o domingo; no se trabaja."))
                elif tipo == "Permiso" and not motivo.strip():
                    st.error(_fechas_visible("Escribe el motivo del permiso."))
                else:
                    datos = asistencia.nueva_solicitud(persona, tipo, desde, hasta, motivo)
                    sid = google().agregar(SHEET_ID, asistencia.HOJA_SOLICITUDES, datos)
                    try:
                        google().enviar_correo(
                            NOTIFICAR_A, f"🏖️ {persona} pide {tipo.lower()} ({len(dias)} día{'s' * (len(dias) != 1)})",
                            f"{persona} pidió {tipo.lower()}.\n\nDel {desde:%d/%m/%Y} al {hasta:%d/%m/%Y} "
                            f"({len(dias)} día{'s' * (len(dias) != 1)} hábil{'es' * (len(dias) != 1)})\n"
                            f"Motivo: {motivo.strip() or '—'}\nFolio: {sid}\n\n"
                            f"Apruébala o recházala en la app, pantalla Asistencia: {APP_URL}\n")
                    except Exception:
                        pass
                    refrescar()
                    st.session_state["n_solicitud"] = st.session_state.get("n_solicitud", 0) + 1   # limpia el formulario
                    st.session_state["aviso_solicitud"] = (f"Solicitud enviada: {tipo.lower()} del {desde:%d/%m} al "
                                                           f"{hasta:%d/%m}. Te avisamos cuando la revise la oficina.")
                    st.rerun()
        if mias:
            st.caption(_fechas_visible("Tus solicitudes:"))
            for x in mias[:6]:
                icono = {"Aprobada": "✅", "Rechazada": "❌"}.get(x.get("Estado"), "⏳")
                nota = f" · {x.get('Nota oficina')}" if x.get("Nota oficina") else ""
                st.caption(_fechas_visible(f"{icono} {x.get('Tipo')} {x.get('Desde')} a {x.get('Hasta')} · "
                                           f"{x.get('Estado')}{nota}"))


def vista_checador(qp) -> None:
    st.image("logo.png", width=170)
    persona = enlaces.persona_de_codigo_asistencia(LINK_SECRET, qp.get("a", ""), personal())
    if not persona:
        st.error(_fechas_visible("Este link no es válido. Pide uno nuevo a la oficina."))
        st.stop()
    ahora = datetime.now(TZ)
    st.title("Checador")
    st.markdown(_fechas_visible(md(f"**{persona}** · {DIAS[ahora.weekday()]} {ahora:%d/%m} · {ahora:%H:%M}")))
    aviso = st.session_state.pop("aviso_checada", None)
    if aviso:
        st.success(_fechas_visible(aviso))

    regs = tabla(asistencia.HOJA)
    de_hoy = [r for r in regs if r.get("Persona") == persona and str(r.get("Fecha")) == ahora.date().isoformat()
              and r.get("Origen") == "Link"]
    for r in de_hoy:
        st.caption(_fechas_visible(f"{'🟢' if r.get('Tipo') == asistencia.ENTRADA else '🔴'} {r.get('Tipo')} "
                                   f"{r.get('Hora')}" + (" · lejos de la bodega, la oficina lo revisa"
                                                         if r.get("Válida") == "Revisar" else "")))

    seccion_solicitudes(persona)

    if qp.get("listo") == "1":
        if st.button("Checar otra vez", width="stretch"):
            ir(listo=None, **LIMPIAR_GEO)
        st.stop()

    geo = qp.get("geo")
    if geo:
        st.error(_fechas_visible(GEO_ERROR.get(geo, "No se pudo obtener tu ubicación.")))
        if st.button("🔄 Intentar de nuevo", type="primary", width="stretch"):
            ir(**LIMPIAR_GEO)
        st.stop()
    ub = asistencia.ubicacion_vigente(qp.get("lat"), qp.get("lon"), qp.get("t"), ahora.timestamp())
    if not ub:
        st.info(_fechas_visible("📍 Buscando tu ubicación… acepta cuando el teléfono te lo pida."))
        pedir_ubicacion()
        st.stop()

    lat, lon = ub
    precision = asistencia.numero(qp.get("acc"))
    bodega = asistencia.bodega_de(config_app())
    texto = f"📍 Ubicación lista" + (f" (±{precision:.0f} m)" if precision is not None else "")
    if bodega:
        texto += f" · estás a {asistencia.distancia_m(lat, lon, *bodega):,.0f} m de la bodega"
    st.caption(_fechas_visible(texto))

    ent = asistencia.ya_checo(regs, persona, ahora.date(), asistencia.ENTRADA)

    def checar(tipo: str) -> None:
        datos = asistencia.registro_checada(persona, tipo, datetime.now(TZ), lat, lon, precision, bodega)
        google().agregar(SHEET_ID, asistencia.HOJA, datos)
        refrescar()
        extra = " (lejos de la bodega: la oficina lo revisa)" if datos["Válida"] == "Revisar" else ""
        st.session_state["aviso_checada"] = f"✅ {tipo} registrada a las {datos['Hora']}{extra}"
        ir(listo="1", **LIMPIAR_GEO)

    c1, c2 = st.columns(2)
    if c1.button("🟢 Entrada", type="primary", width="stretch", disabled=bool(ent)):
        checar(asistencia.ENTRADA)
    if ent:
        c1.caption(_fechas_visible(f"Ya checaste entrada a las {ent.get('Hora')}"))
    if c2.button("🔴 Salida", width="stretch"):
        checar(asistencia.SALIDA)
    st.caption(_fechas_visible("Entrada: al llegar a la bodega. Salida: al terminar tu último servicio, donde estés."))


def vista_asistencia(usuario: str) -> None:
    qp = st.query_params
    st.title("🕒 Asistencia")
    h = hoy()
    try:
        vie = asistencia.viernes_de(date.fromisoformat(qp.get("sem_a", "")))
    except ValueError:
        vie = asistencia.viernes_de(h)
    a, b, c = st.columns([1, 3, 1])
    if a.button("← Semana anterior", width="stretch"):
        ir(sem_a=(vie - timedelta(days=7)).isoformat())
    b.markdown(_fechas_visible(f"**Semana de pago:** viernes {vie:%d/%m} a jueves {vie + timedelta(days=6):%d/%m}"))
    if c.button("Semana siguiente →", width="stretch", disabled=vie >= asistencia.viernes_de(h)):
        ir(sem_a=(vie + timedelta(days=7)).isoformat())

    personas = personal()
    regs = tabla(asistencia.HOJA)
    if vie == asistencia.viernes_de(h):
        st.info(_fechas_visible(md(asistencia.texto_resumen(regs, personas, h, h)).replace("\n", "  \n")))

    semana = asistencia.tabla_semana(regs, personas, vie, h)
    fechas_con_algo = {str(r.get("Fecha")) for r in regs}
    dias = [d for d in asistencia.dias_semana(vie) if asistencia.es_laboral(d) or d.isoformat() in fechas_con_algo]
    filas = []
    for x in semana:
        f = {"Persona": x["persona"]}
        for d in dias:
            e = x["dias"][d]
            celda = asistencia.ICONO.get(e["estado"], e["estado"])
            if e.get("entrada") or e.get("salida"):
                celda += f" {e.get('entrada') or '—'}–{e.get('salida') or '—'}"
            elif e["estado"] and e["estado"] not in (asistencia.FALTA, asistencia.PENDIENTE):
                celda += f" {e['estado']}"
            f[f"{DIAS[d.weekday()]} {d.day}"] = celda
        f["Días"] = x["trabajados"]
        f["Faltas"] = x["faltas"]
        filas.append(f)
    st.dataframe(filas, hide_index=True, width="stretch")
    st.caption(_fechas_visible("✅ vino · ❌ faltó · 🟡 sin salida · ⚠️ entrada lejos de la bodega · · aún no checa · "
                               "🏖️ vacaciones · 🩺 incapacidad · 📝 permiso · 💤 descanso. "
                               "Los días cuentan ✅ y 🟡; ⚠️ cuenta cuando lo aceptas."))

    pendientes = asistencia.solicitudes_de(tabla(asistencia.HOJA_SOLICITUDES), estado=asistencia.PENDIENTE_SOL)
    if pendientes:
        st.subheader(f"📨 Solicitudes por aprobar ({len(pendientes)})")
        for x in pendientes:
            a, b, c = st.columns([4, 1, 1])
            a.markdown(_fechas_visible(md(
                f"**{x.get('Persona')}** · {x.get('Tipo')} del {x.get('Desde')} al {x.get('Hasta')} "
                f"({x.get('Días')} día{'s' if str(x.get('Días')) != '1' else ''}) · {x.get('Motivo') or 'sin motivo'}")))
            if b.button("Aprobar", key=f"apr_{x.get('ID')}", type="primary"):
                gg = google()
                for m in asistencia.marcas_de_solicitud(x, usuario):
                    gg.agregar(SHEET_ID, asistencia.HOJA, m)
                gg.actualizar(SHEET_ID, asistencia.HOJA_SOLICITUDES, x["_fila"],
                              {"Estado": asistencia.APROBADA, "Resolvió": usuario, "Fecha resolución": ahora_iso()})
                refrescar(); st.rerun()
            if c.button("Rechazar", key=f"rech_{x.get('ID')}"):
                st.session_state["rechazando"] = x.get("ID")
            if st.session_state.get("rechazando") == x.get("ID"):
                nota = st.text_input("Motivo del rechazo (lo ve el trabajador)", key=f"nota_{x.get('ID')}")
                if st.button("Confirmar rechazo", key=f"crech_{x.get('ID')}"):
                    google().actualizar(SHEET_ID, asistencia.HOJA_SOLICITUDES, x["_fila"],
                                        {"Estado": asistencia.RECHAZADA, "Resolvió": usuario,
                                         "Fecha resolución": ahora_iso(), "Nota oficina": nota.strip()})
                    st.session_state.pop("rechazando", None)
                    refrescar(); st.rerun()

    # por revisar: entrada lejos de la bodega o sin salida (no cuentan para la nómina hasta que los aceptes)
    por_revisar = [(x["persona"], d, e) for x in semana for d, e in x["dias"].items()
                   if e["estado"] in (asistencia.REVISAR, asistencia.SIN_SALIDA)]
    if por_revisar:
        st.subheader("⚠️ Por revisar")
        st.caption(_fechas_visible("No se pasan a la nómina hasta que los aceptes."))
        for p, d, e in por_revisar:
            a, b, c = st.columns([4, 1, 1])
            if e["estado"] == asistencia.REVISAR:
                r = asistencia.ya_checo(regs, p, d, asistencia.ENTRADA) or {}
                mapa = f"https://maps.google.com/?q={r.get('Lat')},{r.get('Lon')}"
                motivo = f"entrada {e.get('entrada')} a {e.get('dist')} m de la bodega · [ver en mapa]({mapa})"
            else:
                motivo = f"entrada {e.get('entrada')}, no checó salida"
            a.markdown(_fechas_visible(md(f"**{p}** · {DIAS[d.weekday()]} {d:%d/%m} · {motivo}")))
            if b.button("Aceptar", key=f"ok_{p}_{d}"):
                google().agregar(SHEET_ID, asistencia.HOJA, asistencia.registro_manual(
                    p, d, "Vino", usuario, f"Aceptado: {e['estado'].lower()}"))
                refrescar(); st.rerun()
            if c.button("Falta", key=f"no_{p}_{d}"):
                google().agregar(SHEET_ID, asistencia.HOJA, asistencia.registro_manual(
                    p, d, "Falta", usuario, f"No aceptado: {e['estado'].lower()}"))
                refrescar(); st.rerun()

    with st.expander("✍️ Marcar a mano (falta, vacaciones, permiso…)"):
        with st.form("marca_asistencia", clear_on_submit=True):
            p = st.selectbox("Persona", [asistencia.TODOS] + personas,
                             help="(Todos) sirve para días festivos o de descanso para todo el personal.")
            d = st.selectbox("Día", asistencia.dias_semana(vie),
                             format_func=lambda x: f"{DIAS[x.weekday()]} {x:%d/%m}",
                             index=min(max((h - vie).days, 0), 6))
            m = st.selectbox("Marca", asistencia.MANUALES + [asistencia.BORRAR],
                             help="'Quitar marca' borra lo que se marcó a mano ese día y vuelve a contar las checadas.")
            nota = st.text_input("Nota (opcional)")
            pago = st.number_input("Pago del día (solo incapacidad)", min_value=0.0, step=50.0,
                                   help="Lo que corresponde pagar ese día de incapacidad. Vacaciones se pagan con el "
                                        "sueldo normal; falta, permiso y descanso van sin sueldo.")
            if st.form_submit_button("Guardar", type="primary"):
                for quien in (personas if p == asistencia.TODOS else [p]):
                    google().agregar(SHEET_ID, asistencia.HOJA, asistencia.registro_manual(
                        quien, d, m, usuario, nota, pago if m == "Incapacidad" else None))
                refrescar()
                st.rerun()

    with st.expander("📋 Detalle de checadas de la semana"):
        dias_iso = {d.isoformat() for d in asistencia.dias_semana(vie)}
        detalle = [{k: str(r.get(k, "")) for k in ("Fecha", "Hora", "Persona", "Tipo", "Distancia bodega (m)", "Válida",
                                              "Origen", "Notas", "Registró")}
                   for r in regs if str(r.get("Fecha")) in dias_iso]
        if detalle:
            st.dataframe(_fechas_visible(detalle), hide_index=True, width="stretch")
        else:
            st.caption("Sin checadas esta semana.")

    if es_duena(usuario):
        with st.expander("💼 Pasar los días a la nómina"):
            st.caption(_fechas_visible(
                "Pone el sueldo del día (el que les has pagado las últimas semanas) en cada día que vino o tuvo "
                "vacaciones; incapacidad con el monto que pusiste; falta, permiso, descanso y lo que está por "
                "revisar quedan vacíos. Sábado y domingo: N/A, o el sueldo para quien cobra los 7 días. "
                "Solo escribe días ya pasados (y hoy si ya checó salida). Primero te enseña qué va a cambiar."))
            clave = f"plan_nom_{vie.isoformat()}"
            if st.button("Revisar qué se va a escribir"):
                with st.spinner("Leyendo la nómina…"):
                    gg = google()
                    plan, pestana, nid = None, "", ""
                    for anio_p, pest in asistencia.pestanas_con_anio(vie):
                        if not archivos.hay("nomina", anio_p):
                            continue
                        try:
                            filas = gg.valores(nomina_id(anio_p), f"'{pest}'!A1:EZ80")
                        except Exception:
                            continue
                        anio_a, mes_ant = asistencia.mes_anterior(anio_p, pest)   # enero: diciembre del año pasado
                        try:
                            filas_ant = gg.valores(nomina_id(anio_a), f"'{mes_ant}'!A1:EZ80")
                        except Exception:
                            filas_ant = None
                        plan = asistencia.plan_nomina(filas, vie, regs, personas, h, filas_ant)
                        pestana, nid = f"{pest} ({archivos.nombre('nomina', anio_p)})", nomina_id(anio_p)
                        if not plan["error"]:
                            break
                    st.session_state[clave] = (plan, pestana, nid)
            plan, pestana, nid = (tuple(st.session_state.get(clave) or (None, "")) + ("", ""))[:3]
            if plan:
                if plan["error"]:
                    st.error(_fechas_visible(plan["error"] + " Revisa que la semana ya esté armada en la nómina del mes."))
                else:
                    st.markdown(_fechas_visible(f"Pestaña **{pestana}**"))
                    st.dataframe([{"Persona": r["persona"], "Sueldo del día": pesos(r["sueldo"]),
                                   "Días pagados (lun–vie)": r["dias"], "Suma días": pesos(r["total"])}
                                  for r in plan["resumen"]], hide_index=True, width="stretch")
                    for a in plan["avisos"]:
                        st.warning(_fechas_visible(md(a)))
                    cambios = plan["celdas"]
                    if not cambios:
                        st.success(_fechas_visible("No hay nada que cambiar: la nómina ya coincide."))
                    else:
                        st.dataframe(_fechas_visible([{
                            "Persona": c["persona"], "Día": f"{DIAS[c['dia'].weekday()]} {c['dia']:%d/%m}",
                            "Ahora": c["actual"] or "(vacío)",
                            "Queda": pesos(c["valor"]) if isinstance(c["valor"], (int, float)) else (c["valor"] or "(vacío)"),
                            "Por qué": c["motivo"]} for c in cambios]), hide_index=True, width="stretch")
                        if any(c["actual"] for c in cambios):
                            st.warning(_fechas_visible("Ojo: algunas celdas ya tenían algo y se van a reemplazar "
                                                       "(columna 'Ahora')."))
                        if st.button(f"✍️ Escribir {len(cambios)} celdas en la nómina", type="primary"):
                            hoja = pestana.split(" (")[0]
                            google().escribir_celdas(nid, [
                                (f"'{hoja}'!{g._letra(c['col'])}{c['fila'] + 1}", c["valor"]) for c in cambios])
                            st.session_state.pop(clave, None)
                            st.success(_fechas_visible(f"Listo: {len(cambios)} celdas escritas en {pestana}."))

        with st.expander("📍 Ubicación de la bodega"):
            bodega = asistencia.bodega_de(config_app())
            if bodega:
                st.markdown(_fechas_visible(f"Guardada: {bodega[0]:.6f}, {bodega[1]:.6f} · "
                                            f"[ver en mapa](https://maps.google.com/?q={bodega[0]},{bodega[1]}) · "
                                            f"la entrada cuenta si está a menos de {asistencia.RADIO_M} m"))
            else:
                st.warning(_fechas_visible("Falta guardar la ubicación de la bodega. Sin ella las entradas quedan "
                                           "como 'Sin bodega' y no se puede validar la distancia."))
            ub = asistencia.ubicacion_vigente(qp.get("lat"), qp.get("lon"), qp.get("t"),
                                              datetime.now(TZ).timestamp()) if qp.get("bod") else None
            if qp.get("bod") and not ub and not qp.get("geo"):
                st.info(_fechas_visible("📍 Buscando tu ubicación…"))
                pedir_ubicacion()
            elif qp.get("bod") and qp.get("geo"):
                st.error(_fechas_visible(GEO_ERROR.get(qp.get("geo"), "No se pudo obtener la ubicación.")))
            if ub:
                st.markdown(_fechas_visible(f"Tu ubicación: {ub[0]:.6f}, {ub[1]:.6f} "
                                            f"(±{asistencia.numero(qp.get('acc')) or 0:.0f} m)"))
                if st.button("Guardar como ubicación de la bodega", type="primary"):
                    guardar_config("Bodega lat", ub[0], usuario)
                    guardar_config("Bodega lon", ub[1], usuario)
                    refrescar()
                    ir(bod=None, **LIMPIAR_GEO)
            elif not qp.get("bod"):
                if st.button("📍 Usar mi ubicación (estando en la bodega)"):
                    ir(bod="1", **LIMPIAR_GEO)
            coords = st.text_input("O pega las coordenadas de Google Maps", placeholder="19.4326, -99.1332")
            if st.button("Guardar coordenadas") and coords:
                partes = [asistencia.numero(x) for x in coords.split(",")]
                if len(partes) == 2 and None not in partes:
                    guardar_config("Bodega lat", partes[0], usuario)
                    guardar_config("Bodega lon", partes[1], usuario)
                    refrescar()
                    st.rerun()
                else:
                    st.error(_fechas_visible("Escríbelas así: 19.4326, -99.1332"))

    with st.expander("🔗 Links para checar (mándalos por WhatsApp)"):
        st.caption(_fechas_visible("Cada persona tiene su propio link (no vence). Que lo guarden en su teléfono. Si "
                                   "alguien se va, márcalo como inactivo en la pestaña Personal y su link deja de "
                                   "funcionar."))
        tels = telefonos_personal()
        for nombre in personas:
            link = enlaces.crear_link_asistencia(APP_URL, LINK_SECRET, nombre)
            a, b = st.columns([3, 1])
            a.markdown(md(f"**{nombre}**"))
            texto = (f"Hola {nombre.split()[0]} 👋 Desde hoy checas tu entrada y salida con este link (ya no en "
                     f"FiscoClic). Guárdalo. Entrada: al llegar a la bodega. Salida: al terminar tu último "
                     f"servicio. El teléfono te va a pedir tu ubicación, dale Permitir: {link}")
            if nombre in tels:
                b.link_button("WhatsApp", wa(tels[nombre], texto))
            else:
                b.caption("sin teléfono")


def actualizar_reporte() -> None:
    gg = google()
    lunes = hoy() - timedelta(days=hoy().weekday() + 7)       # semana pasada
    servicios = negocio.servicios_entre(gg, CALENDAR_ID, lunes, lunes + timedelta(days=7))
    filas = negocio.reporte_semanal(servicios, tabla("Pagos"), tabla("Extras servicio"), tabla("Bitacora"),
                                    tabla("Cierres"), recontactar(), lunes)
    gg.escribir_pestana(SHEET_ID, "Reporte semanal", filas)


# =================================================================== router

qp = st.query_params
if "s" in qp:
    vista_coordinadora(qp)
elif "g" in qp:
    vista_gastos_personal(qp)
elif "c" in qp:
    vista_comprobante(qp)
elif "a" in qp:
    vista_checador(qp)
else:
    vista_oficina()
