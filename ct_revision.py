"""Revisión de la migración de Almacén. Solo lectura; no sustituye la operación.
La identidad se obtiene de st.user, nunca de parámetros URL ni de un campo editable.
"""
from __future__ import annotations
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta

import json
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

PERMISOS = {
    'contacto@cleantox.mx': 'administrador',
    'operaciones@cleantox.mx': 'editor',
}
ORIGEN_SHA256 = 'a8641e31e1814b6aada7196e257c2d51d444f0ed109142c641c6ad8f71222cc9'
TABLAS = ('products', 'movements', 'assets', 'authorized_users', 'asset_checks',
          'purchase_orders', 'purchase_lines', 'monthly_plans', 'vehicle_days',
          'unit_conversion_0006', 'log_corrections', 'catalog_status', 'catalog_events',
          'machine_days', 'machine_day_corrections', 'inventory_data_corrections',
          'movement_corrections')


def permiso(correo: str) -> str:
    return PERMISOS.get(str(correo).strip().lower(), '')


def identidad() -> str:
    if not st.user.get('is_logged_in', False):
        raise PermissionError('Inicia sesión con tu cuenta autorizada.')
    correo = str(st.user.get('email') or '').strip().lower()
    # Algunos proveedores no incluyen email_verified; se rechaza un falso explícito.
    if st.user.get('email_verified') is False or not permiso(correo):
        raise PermissionError('Tu cuenta no tiene acceso a Almacén.')
    return correo


def orden_nombre(valor: str):
    texto = unicodedata.normalize('NFD', str(valor).casefold().replace('ñ', '\uffff'))
    texto = ''.join(c for c in texto if not unicodedata.combining(c)).replace('\uffff', 'n\uffff')
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r'(\d+)', texto))


def leer_copia() -> dict:
    """Una transacción coherente de solo lectura, sin conexiones compartidas ni caché global."""
    identidad()  # Verificar antes de leer Secrets o abrir una conexión.
    import psycopg
    from psycopg.rows import dict_row
    try:
        cfg = st.secrets['almacen_db']
        parametros = {k: cfg[k] for k in ('host', 'port', 'dbname', 'user', 'password')}
    except (KeyError, FileNotFoundError):
        raise ValueError('Falta completar la sección [almacen_db] en Secrets.') from None
    with psycopg.connect(**parametros, sslmode='require', connect_timeout=12,
                         row_factory=dict_row, application_name='cleantox_revision_almacen',
                         prepare_threshold=None) as conexion:
        conexion.read_only = True
        conexion.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conexion.execute("SET LOCAL statement_timeout='15s'")
        manifiesto = conexion.execute('SELECT * FROM almacen_traslado._importacion WHERE id=1').fetchone()
        if not manifiesto or manifiesto['sha256'] != ORIGEN_SHA256:
            raise ValueError('La copia importada no corresponde al respaldo revisado.')
        datos = {t: conexion.execute(f'SELECT * FROM almacen_traslado."{t}"').fetchall() for t in TABLAS}
        for t in TABLAS:
            if len(datos[t]) != manifiesto['conteos'].get(t):
                raise ValueError('Cambió la copia de preparación. Debemos revisarla antes de continuar.')
        # Huellas calculadas en PostgreSQL por el mismo procedimiento de la importación.
        from psycopg import sql
        for tabla, esperada in manifiesto['huellas'].items():
            if tabla not in (*TABLAS, '_triggers_origen', '_accesos_previstos'):
                raise ValueError('El manifiesto contiene una tabla desconocida.')
            consulta = sql.SQL("SELECT md5(COALESCE(string_agg(fila, E'\\n' ORDER BY fila COLLATE \"C\"),'')) AS huella FROM (SELECT row_to_json(t)::text AS fila FROM {}.{} t) s").format(sql.Identifier('almacen_traslado'), sql.Identifier(tabla))
            if conexion.execute(consulta).fetchone()['huella'] != esperada:
                raise ValueError('Cambió el contenido de la copia de preparación. No se modificó ningún dato.')
        datos['manifiesto'] = manifiesto
        return datos


def existencias(datos: dict) -> list[dict]:
    saldos = {}
    for m in datos['movements']:
        signo = -1 if m['type'] in ('Salida', 'Ajuste -') else 1
        saldos[m['product_id']] = saldos.get(m['product_id'], 0.0) + signo * m['quantity']
    ocultos = {s['record_id'] for s in datos['catalog_status'] if s['entity'] == 'product' and s['inactive']}
    por_id = {p['id']: p for p in datos['products']}
    filas = []
    for p in sorted(datos['products'], key=lambda x: orden_nombre(x['name'])):
        saldo = saldos.get(p['id'], 0.0)
        botella = p['presentation'] == 'Botella'
        factor = 1000 if p['unit'] in ('ml', 'g') else 1
        unidad = {'ml': 'L', 'g': 'kg'}.get(p['unit'], p['unit'])
        filas.append({
            'Identificador': p['code'], 'Insumo': p['name'], 'Categoría': p['category'],
            'Presentación': p['presentation'], 'Existencia': saldo / factor, 'Unidad': unidad,
            'Botellas': saldo / p['pack'] if botella and p['pack'] else None,
            'Contenido por botella': f"{p['pack']:g} {p['unit']}" if botella else '',
            'Granel asociado': por_id.get(p['bulk_product_id'], {}).get('name', ''),
            'Stock mínimo (unidad base)': p['minimum'], 'Existencia mensual (unidad base)': p['target'],
            'Unidad base': p['unit'], 'Marca': p['brand'], 'Proveedor': p['supplier'],
            'Estante / ubicación': p['location'], 'Oculto': p['id'] in ocultos,
        })
    return filas


def tabla(filas: list[dict]) -> None:
    if filas:
        st.dataframe(_fechas_visible(pd.DataFrame(filas)), hide_index=True, use_container_width=True)
    else:
        st.info(_fechas_visible('Sin registros en este respaldo.'))


def mostrar() -> None:
    st.title('Almacén · revisión de migración')
    try:
        correo = identidad()
    except PermissionError as e:
        st.error(_fechas_visible(str(e)))
        return
    st.caption(_fechas_visible(f'{correo} · {permiso(correo)}'))
    st.info(_fechas_visible('Copia del 17 de diciembre de 2026, solo para revisión. Continúa registrando movimientos en el almacén actual hasta que terminemos el traslado.'))
    try:
        with st.spinner('Comprobando conexión y datos…'):
            datos = leer_copia()
    except ValueError as e:
        st.error(_fechas_visible(str(e)))
        return
    except Exception as e:
        # No imprimir DSN, excepciones de conexión ni Secrets en la interfaz o los logs.
        codigo = getattr(e, 'sqlstate', '')
        mensaje = {
            '28P01': 'La contraseña de la base de datos no fue aceptada. Revísala en Secrets.',
            '3F000': 'No se encontró la copia de preparación en este proyecto.',
            '42P01': 'Falta ejecutar el archivo de preparación de datos en este proyecto.',
            '42501': 'La conexión no tiene permiso para leer la copia de preparación.',
        }.get(codigo, 'No se pudo conectar. Revisa host, puerto, usuario y contraseña en [almacen_db].')
        st.error(_fechas_visible(mensaje))
        return
    st.success(_fechas_visible('Conexión correcta. Los datos coinciden con el respaldo importado.'))
    cols = st.columns(4)
    for col, label, value in zip(cols, ['Insumos', 'Movimientos', 'Máquinas', 'Accesorios'],
        [len(datos['products']), len(datos['movements']),
         sum(a['kind'] == 'Máquina' for a in datos['assets']),
         sum(a['kind'] == 'Accesorio' for a in datos['assets'])]):
        col.metric(label, value)
    seccion = st.selectbox('Consultar', ['Insumos', 'Movimientos', 'Máquinas', 'Accesorios', 'Vehículos', 'Verificación'], key='ctop_almacen_revision_seccion')
    if seccion == 'Insumos':
        categoria = st.selectbox('Categoría', ['Todas', 'Líquidos', 'Herramientas'], key='ctop_almacen_revision_categoria')
        texto = st.text_input('Buscar insumo o identificador', key='ctop_almacen_revision_buscar').strip().casefold()
        ocultos = st.checkbox('Mostrar también insumos ocultos', key='ctop_almacen_revision_ocultos')
        filas = [p for p in existencias(datos) if (categoria == 'Todas' or p['Categoría'] == categoria)
                 and (ocultos or not p['Oculto']) and (not texto or texto in (p['Insumo']+' '+p['Identificador']).casefold())]
        tabla(filas)
    elif seccion == 'Movimientos':
        productos = {p['id']: p for p in datos['products']}
        filas = []
        for m in sorted(datos['movements'], key=lambda x: (x['date'], x['created'], x['id']), reverse=True):
            p = productos[m['product_id']]
            filas.append({'Fecha': m['date'], 'Tipo': m['type'], 'Identificador': p['code'], 'Insumo': p['name'],
                          'Cantidad (unidad base)': m['quantity'], 'Unidad base': p['unit'], 'Referencia': m['note'],
                          'Revisión': m['revision'], 'Movimiento ID': m['id']})
        tabla(filas)
    elif seccion in ('Máquinas', 'Accesorios', 'Vehículos'):
        tipo = {'Máquinas': 'Máquina', 'Accesorios': 'Accesorio', 'Vehículos': 'Camioneta'}[seccion]
        maquinas = {a['id']: a['name']+' · '+a['code'] for a in datos['assets'] if a['kind'] == 'Máquina'}
        filas = []
        for a in sorted(datos['assets'], key=lambda x: orden_nombre(x['name'])):
            if a['kind'] != tipo:
                continue
            fila = {'Identificador': a['code'], 'Nombre': a['name'], 'Marca': a['brand'], 'Modelo': a['model'],
                    'Estante': a['shelf'], 'Estado inicial': a['initial_state']}
            if tipo == 'Accesorio':
                try: ids = json.loads(a['machine_ids'])
                except (TypeError, ValueError): ids = []
                if not ids and a['machine_id']: ids = [a['machine_id']]
                fila.update({'Total': a['quantity'], 'Por arreglar': a['repair_quantity'],
                             'Disponibles': a['quantity'] - a['repair_quantity'],
                             'Máquinas asociadas': ', '.join(maquinas.get(i, i) for i in ids)})
            else:
                fila.update({'Número de serie': a['serial'], 'Último servicio': a['last_service'], 'Próximo servicio': a['next_service']})
            filas.append(fila)
        tabla(filas)
    else:
        st.write(_fechas_visible('Comprobación de las 17 tablas del respaldo:'))
        tabla([{'Tabla': t, 'Registros importados': len(datos[t])} for t in TABLAS])
        st.caption(_fechas_visible('La copia conserva los usuarios y sus identificadores históricos. Esos registros no otorgan acceso a esta pantalla; se aplican los dos correos autorizados para la nueva app.'))
        if permiso(correo) == 'administrador':
            st.code(datos['manifiesto']['sha256'], language=None)
