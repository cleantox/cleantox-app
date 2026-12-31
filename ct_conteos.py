"""Conteos físicos en el esquema privados."""
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta
from datetime import date, datetime
from zoneinfo import ZoneInfo
import json
import uuid
import streamlit as st
import ct_revision as revision
import ct_almacen as pruebas


def foto(producto):
    with pruebas.conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_conteo(%s,%s) r',
                          (revision.identidad(),producto)).fetchone()['r']


def guardar(valores):
    actor=revision.identidad()
    payload=json.dumps([actor,valores],sort_keys=True,ensure_ascii=False)
    clave='ctop__conteo_solicitud'
    solicitud=st.session_state.get(clave)
    if not solicitud or solicitud['payload']!=payload:
        solicitud={'id':str(uuid.uuid4()),'payload':payload}
        st.session_state[clave]=solicitud
    if 'resultado' in solicitud:return solicitud['resultado']
    from psycopg.types.json import Jsonb
    with pruebas.conectar(escritura=True) as cn:
        r=cn.execute('SELECT almacen_operativo.registrar_conteo(%s,%s,%s,%s,%s,%s,%s) r',
                     (actor,solicitud['id'],valores['producto'],Jsonb(valores['esperado']),
                      valores['fecha'],valores['cantidad'],valores['motivo'])).fetchone()['r']
    solicitud['resultado']=r
    st.session_state[clave]=solicitud
    return r


def error(e):
    if getattr(e,'sqlstate','') in ('42P01','3F000','42883'):
        st.error(_fechas_visible('Falta ejecutar 12-preparar-almacen-operativo.sql en Supabase.'))
    else:pruebas.error_seguro(e)


def mostrar(datos):
    actor=revision.identidad()
    st.subheader('Conteo físico')
    guardado=st.session_state.get('ctop__conteo_guardado')
    if guardado and guardado['actor']==actor:
        st.success(_fechas_visible('Este conteo ya quedó guardado.'))
        st.write(_fechas_visible(guardado['resumen']))
        st.caption(_fechas_visible('El ajuste y su motivo se conservan en el historials.'))
        if st.button('Capturar otro conteo',type='primary'):
            for k in ('ctop__conteo_guardado','ctop__conteo_solicitud','ctop__conteo_edicion'):
                st.session_state.pop(k,None)
            st.rerun()
        return
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
    productos=sorted([p for p in datos['products'] if p['id'] not in ocultos],key=lambda p:revision.orden_nombre(p['name']))
    if not productos:st.info(_fechas_visible('No hay insumos activos.'));return
    catalogo={p['id']:p for p in productos}
    pid=st.selectbox('Insumo para contar',[p['id'] for p in productos],format_func=_fechas_etiqueta(lambda x:catalogo[x]['name']+' · '+catalogo[x]['code']),key='ctop_conteo_producto')
    if st.button('Abrir / actualizar conteo'):
        try:
            st.session_state['ctop__conteo_edicion']={'actor':actor,'producto':pid,'foto':foto(pid),'version':str(uuid.uuid4())}
            st.session_state.pop('ctop__conteo_solicitud',None)
        except Exception as e:error(e)
    ed=st.session_state.get('ctop__conteo_edicion')
    if not ed or ed['producto']!=pid or ed['actor']!=actor:return
    esperado=ed['foto'];p=esperado['product'];ms=esperado['movements']
    actual=sum(-m['quantity'] if m['type'] in ('Salida','Ajuste -') else m['quantity'] for m in ms)
    botella=p['presentation']=='Botella'
    u,factor=('botellas',float(p['pack'])) if botella else pruebas.unidad(p)
    st.write(_fechas_visible(f'Saldo registrado al abrir: **{actual/factor:g} {u}**.'))
    if p['counted']==0:st.info(_fechas_visible('Este insumo está pendiente de conteo inicial.'))
    ultima=max((date.fromisoformat(m['date']) for m in ms),default=None)
    if ultima:st.caption(_fechas_visible(f'Último movimiento: {ultima.isoformat()}. El conteo debe ser de esa fecha o posterior.'))
    suf=ed['version']
    n=st.number_input('Botellas físicas contadas' if botella else f'Cantidad física contada ({u})',min_value=0 if botella else 0.0,
                      value=0 if botella else 0.0,step=1 if botella else 0.1,key='ctop_conteo_qty'+suf)
    hoy=datetime.now(ZoneInfo('America/Mexico_City')).date()
    dia=st.date_input('Fecha del conteo',value=max(hoy,ultima) if ultima else hoy,key='ctop_conteo_dia'+suf, format="DD/MM/YYYY")
    motivo=st.text_area('Motivo del conteo',max_chars=500,key='ctop_conteo_motivo'+suf)
    diferencia=float(n)*factor-actual
    if p['counted']==0 and not ms:
        st.info(_fechas_visible(f'Se registrará la existencia inicial: {n:g} {u}.'))
    elif abs(diferencia)<=0.00001:
        st.info(_fechas_visible('El conteo coincide con el saldo. Se guardará la revisión sin crear un ajuste adicional.'))
    else:
        st.info(_fechas_visible(f"Se registrará un {'Ajuste +' if diferencia>0 else 'Ajuste -'} de {abs(diferencia)/factor:g} {u}. Existencia final: {n:g} {u}."))
    if botella:st.caption(_fechas_visible('El conteo verifica las botellas que ya existen. No es un rellenado y no modifica el granel.'))
    bloqueado=not motivo.strip() or (ultima is not None and dia<ultima)
    if ultima is not None and dia<ultima:st.warning(_fechas_visible('La fecha no puede ser anterior al último movimiento.'))
    if st.button('Guardar conteo',type='primary',disabled=bloqueado):
        try:
            guardar({'producto':pid,'esperado':esperado,'fecha':dia.isoformat(),
                     'cantidad':float(n) if botella else float(n)*factor,'motivo':motivo})
        except Exception as e:error(e)
        else:
            st.session_state['ctop__conteo_guardado']={'actor':actor,'resumen':f"{p['name']} · contado: {n:g} {u} · diferencia: {diferencia/factor:+g} {u}"}
            st.session_state.pop('ctop__conteo_edicion',None)
            st.rerun()
    with st.expander('Historial de conteos de este insumo'):
        try:
            with pruebas.conectar() as cn:
                filas=cn.execute('SELECT dia AS "Fecha",actor AS "Usuario",motivo AS "Motivo",antes AS "Antes",contado AS "Contado",diferencia AS "Diferencia",movimiento AS "Movimiento" FROM almacen_operativo._conteos_fisicos WHERE producto=%s ORDER BY creado DESC',(pid,)).fetchall()
            if filas:
                for fila in filas:
                    for campo in ('Antes','Contado','Diferencia'):fila[campo]/=factor
                st.caption(_fechas_visible(f'Cantidades en {u}. El historial muestra los valores al realizar cada conteo.'))
                revision.tabla(filas)
            else:st.caption(_fechas_visible('Todavía no hay conteos registrados con este formulario.'))
        except Exception as e:error(e)
