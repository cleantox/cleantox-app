"""Insumos vinculados explícitamente a la ficha del servicio, sin API externa."""
from decimal import Decimal,ROUND_HALF_UP
import streamlit as st
import ct_almacen as almacen
import ct_revision as revision
from formato_fechas import visible


def error(e):
    if getattr(e,'sqlstate','') in ('42P01','3F000','42883'):st.error('Falta ejecutar 14-vincular-insumos-servicios.sql en Supabase.')
    else:almacen.error_seguro(e)


def consultar(servicio):
    actor=revision.identidad()
    with almacen.conectar() as cn:
        filas=cn.execute('''SELECT m.id,m.product_id,m.date,m.type,m.quantity,m.cost,m.note,
          p.name,p.code,p.unit,p.presentation,p.pack
          FROM almacen_operativo._servicios_movimientos v
          JOIN almacen_operativo.movements m ON m.id=v.movimiento
          JOIN almacen_operativo.products p ON p.id=m.product_id
          WHERE v.servicio=%s ORDER BY m.date,m.created,m.id''',(servicio,)).fetchall()
    return filas


def resumen(filas):
    total=Decimal('0');tabla=[]
    for m in filas:
        cantidad=Decimal(str(m['quantity']));costo=Decimal(str(m['cost']))
        importe=cantidad*costo
        if m['type']=='Salida':total+=importe
        elif m['type']=='Devolución':total-=importe
        if m['presentation']=='Botella':q=float(cantidad)/m['pack'];u='botellas'
        else:
            u,f=almacen.unidad(m);q=float(cantidad)/f
        tabla.append({'Fecha':m['date'],'Movimiento':m['type'],'Insumo':m['name'],
          'Código':m['code'],'Cantidad':q,'Unidad':u,'Costo registrado MXN':float(importe.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)),
          'Referencia':m['note']})
    return tabla,total.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)


def mostrar(s):
    try:revision.identidad()
    except PermissionError:return
    with st.expander('📦 Insumos y máquinas del servicio',expanded=True):
        try:filas=consultar(s.event_id)
        except Exception as e:
            error(e);return
        tabla,total=resumen(filas)
        if tabla:
            revision.tabla(tabla)
            neto={}
            for m in filas:
                u,f=('botellas',m['pack']) if m['presentation']=='Botella' else almacen.unidad(m)
                r=neto.setdefault(m['product_id'] if 'product_id' in m else m['code'],{'Insumo':m['name'],'Unidad':u,'Salió':0.,'Regresó':0.})
                r['Salió' if m['type']=='Salida' else 'Regresó']+=m['quantity']/f
            st.caption('Consumo por insumo: lo que salió menos lo que regresó.')
            revision.tabla([r|{'Consumo':r['Salió']-r['Regresó']} for r in neto.values()])
            st.metric('Costo registrado de insumos (salidas − devoluciones)',f'${total:,.2f}')
            if any(float(m['cost'])==0 for m in filas):st.warning('Hay movimientos sin costo registrado. El total no representa su costo completo.')
        else:st.info('Todavía no hay movimientos vinculados a este servicio.')
        st.caption('Los movimientos anteriores al traslado conservan su historial. No se asignan a un servicio automáticamente por su fecha o referencia.')
        if st.button('Registrar salida o devolución para este servicio',key='ctop_servicio_abrir_'+s.event_id):
            referencia=str(s.cliente)[:300] or 'Servicio'
            st.session_state['ctop_servicio_captura']={'id':s.event_id,'referencia':referencia}
            st.session_state['ctop_prueba_accion']='Nuevo movimiento'
            st.session_state['ctop_prueba_tipo']='Salida'
            st.session_state.pop('ctop__prueba_movimiento_guardado',None)
            st.session_state.pop('ctop__almacen_prueba_solicitud_registrar',None)
            st.query_params.pop('ver',None)
            st.query_params['vista']='almacen'
            st.rerun()
        equipos(s)


def foto_equipo(equipo):
    with almacen.conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_equipo_servicio(%s,%s) r',(revision.identidad(),equipo)).fetchone()['r']


def guardar_equipo(v):
    import json,uuid
    from psycopg.types.json import Jsonb
    actor=revision.identidad();payload=json.dumps([actor,v],sort_keys=True,ensure_ascii=False)
    req=st.session_state.get('ctop_servicio_equipo_solicitud')
    if not req or req['payload']!=payload:
        req={'id':str(uuid.uuid4()),'payload':payload};st.session_state['ctop_servicio_equipo_solicitud']=req
    if 'resultado' in req:return req['resultado']
    with almacen.conectar(escritura=True) as cn:
        r=cn.execute('SELECT almacen_operativo.guardar_equipo_servicio(%s,%s,%s,%s,%s,%s,%s,%s,%s) r',
          (actor,req['id'],v['servicio'],v['referencia'],v['equipo'],v['registro'],v['accion'],Jsonb(v['esperado']),Jsonb(v['campos']))).fetchone()['r']
    req['resultado']=r;return r


def equipos(s):
    import uuid
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from ct_bitacoras import elegir_foto,imagen
    referencia=str(s.cliente)[:300] or 'Servicio'
    st.subheader('Máquinas: salida y regreso')
    try:
        with almacen.conectar() as cn:
            maquinas=cn.execute("SELECT a.* FROM almacen_operativo.assets a LEFT JOIN almacen_operativo.catalog_status c ON c.entity='asset' AND c.record_id=a.id WHERE a.kind='Máquina' AND coalesce(c.inactive,0)=0 ORDER BY a.name,a.code").fetchall()
            filas=cn.execute('SELECT e.*,a.name,a.code FROM almacen_operativo._servicios_equipos e JOIN almacen_operativo.assets a ON a.id=e.equipo WHERE e.servicio=%s ORDER BY salida_fecha,salida_hora,id',(s.event_id,)).fetchall()
    except Exception as e:error(e);return
    if filas:
        revision.tabla([{'Máquina':r['name'],'Código':r['code'],'Salida':r['salida_fecha']+' '+r['salida_hora'],'Se la llevó':r['salida_persona'],
            'Estado de salida':r['salida_estado'],'Observaciones de salida':r['salida_nota'],
            'Regreso':r['regreso_fecha']+' '+r['regreso_hora'] if r['regreso_fecha'] else 'Pendiente',
            'Entregó':r['regreso_persona'] or '', 'Estado de regreso':r['regreso_estado'] or '', 'Observaciones de regreso':r['regreso_nota'] or ''} for r in filas])
        for r in filas:
            if r['salida_foto'] or r['regreso_foto']:
                with st.expander('Fotos · '+r['name']+' · '+visible(r['salida_fecha'])):
                    imagen(r['salida_foto'],'Estado de salida');imagen(r['regreso_foto'],'Estado de regreso')
    else:st.info('Todavía no hay salidas de máquinas vinculadas a este servicio.')
    recibo=st.session_state.get('ctop_servicio_equipo_recibo')
    if recibo and recibo['actor']==revision.identidad() and recibo['servicio']==s.event_id:
        st.success(recibo['accion']+' de máquina guardado en el historial del servicio.')
        if st.button('Capturar otro movimiento de máquina'):
            for k in ('ctop_servicio_equipo_recibo','ctop_servicio_equipo_edicion','ctop_servicio_equipo_solicitud'):st.session_state.pop(k,None)
            st.rerun()
        return
    accion=st.radio('Movimiento de máquina',['Salida','Regreso'],horizontal=True,key='ctop_servicio_equipo_accion_'+s.event_id)
    pendientes=[r for r in filas if not r['regreso_fecha']]
    if accion=='Salida':
        porid={m['id']:m for m in maquinas}
        if not porid:st.info('No hay máquinas activas.');return
        aid=st.selectbox('Máquina que sale',list(porid),format_func=lambda i:porid[i]['name']+' · '+porid[i]['code'],key='ctop_servicio_equipo_salida_'+s.event_id)
        registro=''
    else:
        porid={r['id']:r for r in pendientes}
        if not porid:st.info('Todas las máquinas de este servicio ya tienen regreso, o aún no se ha registrado su salida.');return
        registro=st.selectbox('Salida pendiente de regreso',list(porid),format_func=lambda i:porid[i]['name']+' · '+visible(porid[i]['salida_fecha'])+' '+porid[i]['salida_hora'],key='ctop_servicio_equipo_regreso_'+s.event_id)
        aid=porid[registro]['equipo']
    if st.button('Preparar '+accion.lower()+' de máquina'):
        try:
            foto=foto_equipo(aid)
            st.session_state['ctop_servicio_equipo_edicion']={'servicio':s.event_id,'equipo':aid,'registro':registro,'accion':accion,'esperado':foto,'version':str(uuid.uuid4())}
            st.session_state.pop('ctop_servicio_equipo_solicitud',None)
        except Exception as e:almacen.error_seguro(e)
    ed=st.session_state.get('ctop_servicio_equipo_edicion')
    if not ed or any(ed[k]!=v for k,v in [('servicio',s.event_id),('equipo',aid),('registro',registro),('accion',accion)]):return
    clave='ctop_srvmaq_'+ed['version'];ahora=datetime.now(ZoneInfo('America/Mexico_City'))
    dia=st.date_input('Fecha de '+accion.lower(),value=ahora.date(),format='DD/MM/YYYY',key=clave+'dia')
    hora=st.time_input('Hora de '+accion.lower(),value=ahora.time().replace(second=0,microsecond=0),key=clave+'hora')
    persona=st.text_input('Quién se la lleva' if accion=='Salida' else 'Quién la entrega',max_chars=100,key=clave+'persona')
    estado=st.selectbox('Estado de la máquina',['Funciona','Funciona con fallas','No funciona'],key=clave+'estado')
    nota=st.text_area('Observaciones de '+accion.lower(),max_chars=1000,key=clave+'nota')
    try:foto=elegir_foto(accion.lower(),'',clave)
    except ValueError as e:st.warning(str(e));return
    if accion=='Regreso' and estado!='Funciona':st.warning('La máquina quedará pendiente de revisión o mantenimiento antes de registrar otra salida.')
    if st.button('Guardar '+accion.lower()+' de máquina',disabled=not persona.strip() or not nota.strip(),type='primary'):
        try:
            guardar_equipo({k:ed[k] for k in ('servicio','equipo','registro','accion','esperado')}|{'referencia':referencia,
              'campos':{'fecha':dia.isoformat(),'hora':hora.strftime('%H:%M'),'persona':persona,'estado':estado,'nota':nota,'foto':foto}})
        except Exception as e:almacen.error_seguro(e)
        else:
            st.session_state['ctop_servicio_equipo_recibo']={'actor':revision.identidad(),'servicio':s.event_id,'accion':accion};st.rerun()


def seleccionar_servicio(cargar):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from types import SimpleNamespace
    st.subheader('Servicios: salidas, devoluciones y máquinas')
    try:
        with almacen.conectar() as cn:
            pendientes=cn.execute('SELECT e.referencia,e.salida_fecha,e.salida_hora,e.salida_persona,a.name,a.code FROM almacen_operativo._servicios_equipos e JOIN almacen_operativo.assets a ON a.id=e.equipo WHERE e.regreso_fecha IS NULL ORDER BY e.salida_fecha,e.salida_hora').fetchall()
        if pendientes:
            with st.expander('Máquinas pendientes de regreso · '+str(len(pendientes)),expanded=True):
                revision.tabla([{'Servicio':r['referencia'],'Máquina':r['name'],'Código':r['code'],'Fecha de salida':r['salida_fecha'],'Hora':r['salida_hora'],'Responsable':r['salida_persona']} for r in pendientes])
    except Exception as e:error(e);return
    dia=st.date_input('Fecha del servicio',value=datetime.now(ZoneInfo('America/Mexico_City')).date(),format='DD/MM/YYYY',key='ctop_servicios_fecha')
    if cargar is None:st.warning('Actualiza app.py para consultar los servicios de Agenda.');return
    try:servicios=cargar(dia)
    except Exception:st.error('No se pudieron consultar los servicios de Agenda. Actualiza y vuelve a intentar.');return
    porid={s['id']:s for s in servicios}
    if not porid:st.info('No hay servicios para esta fecha.');return
    sid=st.selectbox('Servicio',list(porid),format_func=lambda i:porid[i]['hora']+' · '+porid[i]['cliente'],key='ctop_servicios_seleccion_'+dia.isoformat())
    s=porid[sid]
    mostrar(SimpleNamespace(event_id=sid,cliente=s['cliente']))
