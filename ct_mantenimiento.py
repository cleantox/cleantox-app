"""Revisiones, servicios y mantenimiento de equipos."""
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta
from datetime import date,datetime
from zoneinfo import ZoneInfo
import json
import uuid
import streamlit as st
import ct_revision as revision
import ct_almacen as pruebas
from ct_planeacion import csv_seguro


def hoy():return datetime.now(ZoneInfo('America/Mexico_City')).date()


def foto(equipo,registro=''):
    with pruebas.conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_mantenimiento(%s,%s,%s) r',(revision.identidad(),equipo,registro)).fetchone()['r']


def guardar(v):
    actor=revision.identidad();payload=json.dumps([actor,v],sort_keys=True,ensure_ascii=False)
    req=st.session_state.get('ctop__mant_solicitud')
    if not req or req['payload']!=payload:
        req={'id':str(uuid.uuid4()),'payload':payload};st.session_state['ctop__mant_solicitud']=req
    if 'resultado' in req:return req['resultado']
    from psycopg.types.json import Jsonb
    with pruebas.conectar(escritura=True) as cn:
        r=cn.execute('SELECT almacen_operativo.guardar_mantenimiento(%s,%s,%s,%s,%s,%s,%s) r',
            (actor,req['id'],v['equipo'],v['registro'],Jsonb(v['esperado']),Jsonb(v['campos']),v['motivo'])).fetchone()['r']
    req['resultado']=r;st.session_state['ctop__mant_solicitud']=req
    return r


def error(e):
    if getattr(e,'sqlstate','') in ('42P01','3F000','42883'):st.error(_fechas_visible('Falta ejecutar 12-preparar-almacen-operativo.sql en Supabase.'))
    else:pruebas.error_seguro(e)


def es_mantenimiento(c):return c['maintenance']==1 or c['service_type'] in ('Mantenimiento','Servicio')


def resumen(datos,kind):
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='asset' and s['inactive']}
    filas=[];hoy_iso=hoy().isoformat()
    for a in sorted([a for a in datos['assets'] if a['kind']==kind and a['id'] not in ocultos],key=lambda a:revision.orden_nombre(a['name'])):
        # Un registro futuro no determina el estado actual del equipo.
        cs=sorted([c for c in datos['asset_checks'] if c['asset_id']==a['id'] and c['date']<=hoy_iso],key=lambda c:(c['date'],c['created'],c['id']),reverse=True)
        ultimo=next(iter(cs),None);mant=next((c for c in cs if es_mantenimiento(c)),None)
        ver=next((c for c in cs if c['service_type']=='Verificación'),None)
        proxima=mant['due'] if mant else a['next_service'] if kind=='Camioneta' else ''
        fila={'Equipo':a['name'],'Identificador':a['code'],'Estado':ultimo['state'] if ultimo else a['initial_state'] or 'Por verificar',
          'Última revisión':ultimo['date'] if ultimo else '',
          'Último mantenimiento':mant['date'] if mant else a['last_service'] if kind=='Camioneta' else '',
          'Próximo mantenimiento':proxima,
          'Mantenimiento pendiente':'Vencido' if proxima and proxima<hoy_iso else 'Hoy' if proxima==hoy_iso else 'Programado' if proxima else 'Sin fecha'}
        if kind=='Camioneta':
            fecha=ver['due'] if ver else a['verification_month']
            fila.update({'Última verificación':ver['date'] if ver else '', 'Próxima verificación':fecha,
                         'Resultado':ver['result'] if ver else a['verification_status'],'Vigencia':ver['expires'] if ver else ''})
        filas.append(fila)
    revision.tabla(filas)
    st.caption(_fechas_visible('El estado proviene del registro más reciente por fecha. Servicios y registros marcados con mantenimiento determinan la última y próxima fecha de mantenimiento. Las fechas iniciales de la ficha se usan cuando no hay historial.'))
    if not filas:st.info(_fechas_visible('No hay equipos activos en este catálogo.'))


def campos_formulario(a,r,suf):
    r=r or {'service_type':'Revisión','date':hoy().isoformat(),'state':'Funciona','due':'','work':'','responsible':'','cost':0,'kilometers':None,'result':'','expires':'','maintenance':0,'note':''}
    tipos=['Revisión','Servicio','Mantenimiento']+(['Verificación'] if a['kind']=='Camioneta' else [])
    tipo=st.selectbox('Tipo de registro',tipos,index=tipos.index(r['service_type']) if r['service_type'] in tipos else 0,key='ctop_mant_tipo'+suf)
    fecha=st.date_input('Fecha del servicio / revisión',value=date.fromisoformat(r['date']),key='ctop_mant_fecha'+suf, format="DD/MM/YYYY")
    estado=st.selectbox('Estado del equipo',['Funciona','No funciona'],index=0 if r['state']=='Funciona' else 1,key='ctop_mant_estado'+suf)
    usar_due=st.checkbox('Capturar próxima fecha',value=bool(r['due']),key='ctop_mant_usar_due'+suf)
    due=st.date_input('Próxima verificación' if tipo=='Verificación' else 'Próximo mantenimiento',value=date.fromisoformat(r['due']) if r['due'] else fecha,key='ctop_mant_due'+suf, format="DD/MM/YYYY") if usar_due else None
    work=st.text_area('Trabajo realizado',value=r['work'],max_chars=1000,key='ctop_mant_work'+suf)
    responsible=st.text_input('Responsable o taller',value=r['responsible'],max_chars=100,key='ctop_mant_resp'+suf)
    costo=st.number_input('Costo (MXN)',min_value=0.0,value=float(r['cost']),step=1.0,key='ctop_mant_cost'+suf)
    km=None;result='';expires=None
    if a['kind']=='Camioneta':
        usar_km=st.checkbox('Capturar kilometraje',value=r['kilometers'] is not None,key='ctop_mant_usar_km'+suf)
        if usar_km:km=st.number_input('Kilometraje',min_value=0.0,value=float(r['kilometers'] or 0),step=1.0,key='ctop_mant_km'+suf)
        if tipo=='Verificación':
            result=st.text_input('Resultado de verificación',value=r['result'],max_chars=200,key='ctop_mant_result'+suf)
            usar_exp=st.checkbox('Capturar vigencia de verificación',value=bool(r['expires']),key='ctop_mant_usar_exp'+suf)
            if usar_exp:expires=st.date_input('Vigencia de verificación',value=date.fromisoformat(r['expires']) if r['expires'] else fecha,key='ctop_mant_exp'+suf, format="DD/MM/YYYY")
    if tipo=='Mantenimiento':
        maintenance=True;st.caption(_fechas_visible('Este registro queda marcado como mantenimiento realizado.'))
    else:maintenance=st.checkbox('Se realizó mantenimiento',value=r['maintenance']==1,key='ctop_mant_maint'+suf)
    note=st.text_area('Observaciones',value=r['note'],max_chars=500,key='ctop_mant_note'+suf)
    invalid=(due is not None and due<fecha) or (expires is not None and expires<fecha) or fecha>hoy()
    if fecha>hoy():st.warning(_fechas_visible('Registra el trabajo en la fecha en que se realizó. La próxima fecha puede ser futura.'))
    elif invalid:st.warning(_fechas_visible('Próxima fecha y vigencia no pueden ser anteriores al servicio.'))
    campos={'service_type':tipo,'date':fecha.isoformat(),'state':estado,'due':due.isoformat() if due else '',
      'work':work,'responsible':responsible,'cost':float(costo),'kilometers':float(km) if km is not None else None,
      'result':result,'expires':expires.isoformat() if expires else '', 'maintenance':1 if maintenance or tipo=='Mantenimiento' else 0,'note':note}
    return campos,invalid or not work.strip() or not responsible.strip()


def capturar(datos,kind):
    actor=revision.identidad();recibo=st.session_state.get('ctop__mant_guardado')
    if recibo and recibo['actor']==actor and recibo['kind']==kind:
        st.success(_fechas_visible('Este registro ya quedó guardado.'));st.write(_fechas_visible(recibo['resumen']))
        if st.button('Capturar otro registro',type='primary'):
            for k in ('ctop__mant_guardado','ctop__mant_edicion','ctop__mant_solicitud'):st.session_state.pop(k,None)
            st.rerun()
        return
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='asset' and s['inactive']}
    activos=sorted([a for a in datos['assets'] if a['kind']==kind and a['id'] not in ocultos],key=lambda a:revision.orden_nombre(a['name']))
    if not activos:st.info(_fechas_visible('Agrega o reactiva un equipo antes de registrar.'));return
    porid={a['id']:a for a in activos}
    aid=st.selectbox('Equipo',list(porid),format_func=_fechas_etiqueta(lambda x:porid[x]['name']+' · '+porid[x]['code']),key='ctop_mant_equipo'+kind)
    if st.button('Abrir nuevo registro'):
        try:
            st.session_state['ctop__mant_edicion']={'actor':actor,'equipo':aid,'registro':'','foto':foto(aid),'version':str(uuid.uuid4())}
            st.session_state.pop('ctop__mant_solicitud',None)
        except Exception as e:error(e)
    ed=st.session_state.get('ctop__mant_edicion')
    if not ed or ed['actor']!=actor or ed['equipo']!=aid or ed['registro']!='':return
    a=ed['foto']['asset'];campos,bloqueado=campos_formulario(a,None,ed['version'])
    if st.button('Guardar revisión',type='primary',disabled=bloqueado):
        try:guardar({'equipo':aid,'registro':'','esperado':ed['foto'],'campos':campos,'motivo':'Registro de '+campos['service_type'].lower()})
        except Exception as e:error(e)
        else:
            st.session_state['ctop__mant_guardado']={'actor':actor,'kind':kind,'resumen':a['name']+' · '+campos['service_type']+' · '+campos['state']}
            st.session_state.pop('ctop__mant_edicion',None);st.rerun()


def descripcion(r):
    if not r:return 'Sin registro'
    labels={'date':'Fecha','service_type':'Tipo','state':'Estado','work':'Trabajo','responsible':'Responsable / taller',
            'cost':'Costo MXN','kilometers':'Kilometraje','maintenance':'Se realizó mantenimiento','due':'Próxima fecha',
            'result':'Resultado de verificación','expires':'Vigencia','note':'Observaciones'}
    return '\n'.join(label+': '+('Sí' if r.get(k)==1 else 'No') if k=='maintenance' else label+': '+str(r.get(k) if r.get(k) is not None else 'Sin dato')
                     for k,label in labels.items())


CAMPOS_HISTORIAL={'date':'Fecha del servicio / revisión','service_type':'Tipo de registro','state':'Estado',
 'work':'Trabajo realizado','responsible':'Responsable o taller','cost':'Costo MXN','kilometers':'Kilometraje',
 'maintenance':'Se realizó mantenimiento','due':'Próxima fecha','result':'Resultado de verificación',
 'expires':'Vigencia de verificación','note':'Observaciones'}


def valor_historial(campo,valor):
    if valor is None or valor=='':return 'Sin dato'
    if campo=='maintenance':return 'Sí' if valor==1 else 'No'
    if campo=='cost':
        n=float(valor)
        return f'${n:,.2f}' if round(n,2)==n else '$'+str(valor)
    return str(valor)


def filas_cambio(antes,despues):
    filas=[]
    for campo,label in CAMPOS_HISTORIAL.items():
        viejo=antes.get(campo) if antes else None;nuevo=despues.get(campo)
        if antes is not None and viejo==nuevo:continue
        filas.append({'Campo':label,'Antes':valor_historial(campo,viejo) if antes else 'Sin registro',
                      'Después':valor_historial(campo,nuevo)})
    return filas


def mostrar_eventos(cambios,registro):
    if not cambios:
        st.caption(_fechas_visible('Este registro no tiene correcciones guardadas.'));return
    elegida=st.selectbox('Evento del historial',list(range(len(cambios))),
        format_func=_fechas_etiqueta(lambda i:f"{cambios[i]['Acción']} · {cambios[i]['Fecha']} · {cambios[i]['Motivo']}"),
        key='ctop_mant_evento_'+registro)
    ev=cambios[elegida]
    st.text(_fechas_visible('Usuario: '+str(ev['Usuario'])))
    st.text(_fechas_visible('Motivo: '+str(ev['Motivo'])))
    st.text(_fechas_visible('Fecha del cambio: '+str(ev['Fecha'])))
    # Tabla estática: envuelve textos completos y no requiere abrir celdas.
    filas=filas_cambio(ev['antes'],ev['despues'])
    if filas:st.table(_fechas_visible(filas))
    else:st.caption(_fechas_visible('No hay diferencias en los campos visibles de este evento.'))


def historial(datos,kind):
    actor=revision.identidad();catalogo={a['id']:a for a in datos['assets'] if a['kind']==kind}
    opciones=sorted(catalogo,key=lambda i:revision.orden_nombre(catalogo[i]['name']))
    aid=st.selectbox('Equipo del historial',['']+opciones,format_func=_fechas_etiqueta(lambda x:catalogo[x]['name']+' · '+catalogo[x]['code'] if x else 'Todos (incluye ocultos)'),key='ctop_mant_hist_equipo'+kind)
    filtrar=st.checkbox('Filtrar por fechas',key='ctop_mant_filtrar'+kind)
    desde=hasta=None
    if filtrar:
        desde=st.date_input('Desde',value=hoy().replace(day=1),key='ctop_mant_desde'+kind, format="DD/MM/YYYY")
        hasta=st.date_input('Hasta',value=hoy(),key='ctop_mant_hasta'+kind, format="DD/MM/YYYY")
        if desde>hasta:st.warning(_fechas_visible('Desde no puede ser posterior a Hasta.'));return
    rows=sorted([c for c in datos['asset_checks'] if c['asset_id'] in catalogo and (not aid or c['asset_id']==aid) and (desde is None or c['date']>=desde.isoformat()) and (hasta is None or c['date']<=hasta.isoformat())],key=lambda c:(c['date'],c['created'],c['id']),reverse=True)
    filas=[]
    for c in rows:
        a=catalogo[c['asset_id']]
        filas.append({'Fecha':c['date'],'Equipo':a['name'],'Identificador':a['code'],'Tipo':c['service_type'],'Estado':c['state'],
          'Trabajo':c['work'],'Responsable / taller':c['responsible'],'Costo MXN':c['cost'],'Kilometraje':c['kilometers'],
          'Resultado verificación':c['result'],'Vigencia':c['expires'],'Próxima fecha':c['due'],'Observaciones':c['note'],'Revisión':c['revision']})
    revision.tabla(filas)
    st.download_button('Descargar historial (CSV)',data=csv_seguro(filas),file_name='cleantox-mantenimiento-almacen-'+kind+'.csv',mime='text/csv')
    if not rows:st.info(_fechas_visible('Sin registros para estos filtros.'));return
    porid={c['id']:c for c in rows}
    cid=st.selectbox('Registro para consultar o corregir',list(porid),format_func=_fechas_etiqueta(lambda x:porid[x]['date']+' · '+catalogo[porid[x]['asset_id']]['code']+' · '+porid[x]['service_type']+' · '+x[:16]),key='ctop_mant_hist_id'+kind)
    if st.button('Abrir registro e historial'):
        try:
            aid_reg=porid[cid]['asset_id']
            st.session_state['ctop__mant_correccion']={'actor':actor,'equipo':aid_reg,'registro':cid,'foto':foto(aid_reg,cid),'version':str(uuid.uuid4())}
        except Exception as e:error(e)
    ed=st.session_state.get('ctop__mant_correccion')
    if not ed or ed['actor']!=actor or ed['registro']!=cid:return
    snap=ed['foto'];a=snap['asset'];r=snap['record']
    with st.expander('Historial de creación y correcciones',expanded=True):
        try:
            with pruebas.conectar() as cn:
                eventos=cn.execute('SELECT creado AS "Fecha",actor AS "Usuario",accion AS "Acción",motivo AS "Motivo",antes,despues FROM almacen_operativo._mantenimiento_eventos WHERE registro=%s ORDER BY creado DESC,id',(cid,)).fetchall()
                anteriores=cn.execute("SELECT created,actor_label,reason,before_json,after_json FROM almacen_operativo.log_corrections WHERE entity='asset_check' AND record_id=%s ORDER BY created DESC,id",(cid,)).fetchall()
            cambios=[];vistos=set()
            for ev in eventos:
                old=ev['antes']['record'];new=ev['despues']['record']
                cambios.append({'Fecha':ev['Fecha'],'Usuario':ev['Usuario'],'Acción':ev['Acción'],'Motivo':ev['Motivo'],
                  'antes':old,'despues':new})
                if old:vistos.add((old['revision'],new['revision']))
            for ev in anteriores:
                old=json.loads(ev['before_json']);new=json.loads(ev['after_json'])
                if (old.get('revision'),new.get('revision')) not in vistos:
                    cambios.append({'Fecha':ev['created'],'Usuario':ev['actor_label'],'Acción':'Corregir','Motivo':ev['reason'],'antes':old,'despues':new})
            mostrar_eventos(cambios,cid)
        except Exception as e:error(e)
    if snap['status'] and snap['status']['inactive']:
        st.info(_fechas_visible('Este equipo está oculto. Su historial se conserva; reactívalo para corregir.'));return
    st.subheader('Corregir registro')
    campos,bloqueado=campos_formulario(a,r,ed['version'])
    motivo=st.text_area('Motivo de la corrección',max_chars=500,key='ctop_mant_razon'+ed['version'])
    if st.button('Guardar corrección de revisión',type='primary',disabled=bloqueado or not motivo.strip()):
        try:guardar({'equipo':a['id'],'registro':cid,'esperado':snap,'campos':campos,'motivo':motivo})
        except Exception as e:error(e)
        else:
            st.session_state.pop('ctop__mant_correccion',None)
            st.session_state['ctop__prueba_flash']='Corrección de revisión guardada con historial, solo.';st.rerun()


def mostrar(datos):
    revision.identidad();st.subheader('Mantenimiento y revisiones')
    grupo=st.radio('Equipos',['Máquinas','Vehículos'],horizontal=True,key='ctop_mant_grupo');kind='Máquina' if grupo=='Máquinas' else 'Camioneta'
    modo=st.radio('Mantenimiento',['Resumen de equipos','Nuevo registro','Historial / corregir'],horizontal=True,key='ctop_mant_modo')
    st.caption(_fechas_visible('Servicios y revisiones realizados. Los recorridos y bitácoras diarias se registran por separado.'))
    if modo=='Resumen de equipos':resumen(datos,kind)
    elif modo=='Nuevo registro':capturar(datos,kind)
    else:historial(datos,kind)
