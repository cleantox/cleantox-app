"""
Tareas automáticas (las corre GitHub Actions, sin que nadie abra la app):

    python tareas.py retrasos   -> cada 15 min: avisa si una coordinadora no ha marcado llegada
    python tareas.py reporte    -> lunes 8:00: llena la pestaña "Reporte semanal"
    python tareas.py nomina     -> copia "Nomina AÑO" a la pestaña Nómina de Central (también cada hora)
    python tareas.py conciliar  -> confirma pagos por transferencia contra los depósitos de BanBajío
                                   (también corre en cada vuelta de "retrasos")
    python tareas.py almacen    -> manda a almacén los servicios de hoy y mañana y trae sus compras a Gastos
                                   (también cada hora dentro de "retrasos"; sin ALMACEN_API_KEY no hace nada)

Lee la configuración del secreto STREAMLIT_SECRETS (el mismo texto que está en Streamlit).
"""

from __future__ import annotations

import os
import sys
import tomllib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import almacen
import archivos
import conciliacion
import google_api as g
import negocio
import nomina

TZ = ZoneInfo("America/Mexico_City")
# Archivos de cada año (FIN, Gastos, Nómina): archivos.py


def config() -> dict:
    texto = os.environ.get("STREAMLIT_SECRETS")
    if texto:
        return tomllib.loads(texto)
    with open(".streamlit/secrets.toml", "rb") as f:
        return tomllib.load(f)


def sincronizar_almacen(c: dict, gg, sheet: str, cal: str, ahora: datetime) -> None:
    """Servicios de hoy y mañana -> almacén; compras de almacén -> Gastos. Nunca tumba lo demás.
    Solo imprime conteos (el repositorio es público: nada de nombres de clientes en los registros)."""
    alm = almacen.desde_config(lambda k, d=None: c.get(k, d))
    if not alm.activo:
        return
    hoy = ahora.date()
    try:
        servicios = negocio.servicios_entre(gg, cal, hoy, hoy + timedelta(days=2))
        n = almacen.enviar_dias(alm, servicios, gg.leer_tabla(sheet, "Asignaciones"),
                                [hoy, hoy + timedelta(days=1)], TZ)
        print("Servicios mandados a almacén:", n)
    except Exception as e:
        print("Almacén (servicios) falló:", type(e).__name__)
    try:
        print("Compras de almacén:", almacen.importar_compras(alm, gg, sheet, hoy, g))
    except Exception as e:
        print("Almacén (compras) falló:", type(e).__name__)


def main(modo: str) -> None:
    c = config()
    archivos.configurar(c.get)
    gg = g.Google(g.credenciales(c.get("google_token")))
    sheet, cal = c["SHEET_ID"], c["CALENDAR_ID"]
    ahora = datetime.now(TZ)

    if modo == "retrasos":
        hoy = ahora.date()
        servicios = negocio.servicios_entre(gg, cal, hoy, hoy + timedelta(days=1))
        bitacora = gg.leer_tabla(sheet, "Bitacora")
        enviadas = {(a.get("Event ID"), a.get("Tipo")) for a in gg.leer_tabla(sheet, "Alertas enviadas")}
        para = [x for x in c.get("ALERTAS_RETRASO", ["contacto@cleantox.mx"]) if x.lower() != "rrhh@cleantox.mx"] \
            or ["contacto@cleantox.mx"]
        for s in negocio.retrasados(servicios, bitacora, ahora):
            if (s.event_id, "retraso") in enviadas:
                continue
            gg.enviar_correo(para, f"⏰ Sin llegada registrada – {s.cliente}",
                             f"El servicio de {s.cliente} ({s.tipo_servicio}) estaba programado a las "
                             f"{s.inicio.astimezone(TZ):%H:%M} y la coordinadora no ha marcado su llegada.\n\n"
                             f"Dirección: {s.direccion}\nApp: {c.get('APP_URL', '')}\n")
            gg.agregar(sheet, "Alertas enviadas", {"Event ID": s.event_id, "Tipo": "retraso",
                                                   "Fecha": ahora.strftime("%Y-%m-%d %H:%M")})
            print("Alerta de retraso enviada")
        try:
            ventana = negocio.servicios_entre(gg, cal, hoy - timedelta(days=40), hoy + timedelta(days=31))
            print("Pagos conciliados con BanBajío:", conciliacion.conciliar(gg, sheet, ventana, hoy))
        except Exception as e:                       # la conciliación nunca debe tumbar las alertas
            print("Conciliación falló:", type(e).__name__)
        try:                                         # transferencias sin depósito después de 2 días hábiles
            import candados
            atrasadas = [p for p in candados.transferencias_atrasadas(gg.leer_pagos(sheet), hoy)
                         if (p.get("ID"), "transferencia sin depósito") not in enviadas]
            for p in atrasadas:
                gg.enviar_correo(["contacto@cleantox.mx"], f"🏦 Transferencia sin depósito – {p.get('Cliente', '')}",
                                 f"La transferencia de ${p['Monto']:,.2f} de {p.get('Cliente', '')} (servicio "
                                 f"{p.get('Fecha servicio', '')}, registró {p.get('Registró', '')}, folio {p.get('ID')}) "
                                 f"lleva 2 días hábiles sin aparecer en BanBajío. No cuenta como cobrada.\n\n"
                                 f"Pide el comprobante al cliente. App: {c.get('APP_URL', '')}\n")
                gg.agregar(sheet, "Alertas enviadas", {"Event ID": p.get("ID"), "Tipo": "transferencia sin depósito",
                                                       "Fecha": ahora.strftime("%Y-%m-%d %H:%M")})
            if atrasadas:
                print("Avisos de transferencia sin depósito:", len(atrasadas))
        except Exception as e:
            print("Aviso de transferencias falló:", type(e).__name__)
        if ahora.minute < 15:                        # una vez por hora
            try:
                print("Renglones de nómina:", nomina.actualizar(gg, nomina.archivos_recientes(archivos, ahora.date()), sheet))
            except Exception as e:
                print("Nómina falló:", type(e).__name__)
            sincronizar_almacen(c, gg, sheet, cal, ahora)

    elif modo == "almacen":
        sincronizar_almacen(c, gg, sheet, cal, ahora)

    elif modo == "nomina":
        print("Renglones de nómina:", nomina.actualizar(gg, nomina.archivos_recientes(archivos, ahora.date()), sheet))

    elif modo == "conciliar":
        hoy = ahora.date()
        ventana = negocio.servicios_entre(gg, cal, hoy - timedelta(days=40), hoy + timedelta(days=31))
        print("Pagos conciliados con BanBajío:", conciliacion.conciliar(gg, sheet, ventana, hoy))

    elif modo == "reporte":
        lunes = ahora.date() - timedelta(days=ahora.weekday() + 7)
        servicios = negocio.servicios_entre(gg, cal, lunes, lunes + timedelta(days=7))
        hist = []
        for a in archivos.anios("fin", 2026, ahora.year):
            try:
                hist += negocio.historial_fin(gg, archivos.id_de("fin", a))
            except Exception as e:
                print("FIN", a, "falló:", type(e).__name__)
        hist += negocio.historial_calendario(gg, cal, ahora.date() - timedelta(days=760), ahora.date() + timedelta(days=1))
        prox = negocio.historial_calendario(gg, cal, ahora.date() + timedelta(days=1), ahora.date() + timedelta(days=370))
        recon = negocio.clientes_a_recontactar(hist, {x["tel"] for x in prox if x["tel"]}, gg.leer_tabla(sheet, "Cierres"),
                                               gg.leer_tabla(sheet, "Recompra"), ahora.date(),
                                               {negocio.clave_nombre(x["cliente"]) for x in prox})
        filas = negocio.reporte_semanal(servicios, gg.leer_pagos(sheet), gg.leer_tabla(sheet, "Extras servicio"),
                                        gg.leer_tabla(sheet, "Bitacora"), gg.leer_tabla(sheet, "Cierres"),
                                        recon, lunes)
        gg.escribir_pestana(sheet, "Reporte semanal", filas)
        print("Reporte semanal actualizado")
    else:
        raise SystemExit("Uso: python tareas.py retrasos|reporte|conciliar|nomina")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
