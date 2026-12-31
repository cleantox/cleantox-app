"""Bitácoras diarias de máquinas y recorridos de vehículos."""
import base64
from datetime import date, datetime, time
from decimal import Decimal
import io
import json
import uuid
from zoneinfo import ZoneInfo
import streamlit as st
import ct_revision as revision
import ct_almacen as pruebas
from ct_planeacion import csv_seguro
from formato_fechas import visible, etiqueta

FUEL=['Vacío','¼','½','¾','Lleno']
LABELS={'date':'Fecha','responsible':'Responsable diario','driver_name':'Chofer','departure_time':'Hora de salida',
 'arrival_time':'Hora de llegada','departure_km':'Kilometraje de salida','arrival_km':'Kilometraje de llegada',
 'departure_fuel':'Gasolina de salida','arrival_fuel':'Gasolina de llegada','fuel_spend_cents':'Gasto de gasolina MXN',
 'note':'Observaciones de salida','arrival_note':'Observaciones de llegada'}

def hoy():return datetime.now(ZoneInfo('America/Mexico_City')).date()

def foto(entidad,equipo):
    with pruebas.conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_bitacora(%s,%s,%s) r',(revision.identidad(),entidad,equipo)).fetchone()['r']

def guardar(v):
    actor=revision.identidad();payload=json.dumps([actor,v],ensure_ascii=False,sort_keys=True)
    req=st.session_state.get('ctop__bit_solicitud')
    if not req or req['payload']!=payload:
        req={'id':str(uuid.uuid4()),'payload':payload};st.session_state['ctop__bit_solicitud']=req
    if 'resultado' in req:return req['resultado']
    from psycopg.types.json import Jsonb
    with pruebas.conectar(escritura=True) as cn:
        result=cn.execute('SELECT almacen_operativo.guardar_bitacora(%s,%s,%s,%s,%s,%s,%s,%s,%s) r',
            (actor,req['id'],v['entidad'],v['equipo'],v['registro'],v['accion'],Jsonb(v['esperado']),Jsonb(v['campos']),v['motivo'])).fetchone()['r']
    req['resultado']=result;st.session_state['ctop__bit_solicitud']=req
    return result

def error(e):
    if getattr(e,'sqlstate','') in ('42P01','3F000','42883'):st.error('Falta ejecutar 12-preparar-almacen-operativo.sql en Supabase.')
    else:pruebas.error_seguro(e)

def comprimir(archivo):
    from PIL import Image, ImageOps
    with Image.open(archivo) as original:
        if original.width*original.height>30000000:raise ValueError('Usa una imagen de menos de 30 megapíxeles.')
        img=ImageOps.exif_transpose(original);img.thumbnail((1280,1280));img=img.convert('RGB')
        for calidad in (82,70,55,40):
            salida=io.BytesIO();img.save(salida,format='JPEG',quality=calidad,optimize=True)
            data=salida.getvalue()
            if len(data)<=280000:return 'data:image/jpeg;base64,'+base64.b64encode(data).decode('ascii')
    raise ValueError('La foto sigue siendo grande; elige una imagen más pequeña.')

def bytes_foto(v):
    return base64.b64decode(v.split(',',1)[1],validate=True) if v else b''

def imagen(v,titulo):
    if not v:return
    try:st.image(bytes_foto(v),caption=titulo,width=320)
    except (ValueError,TypeError):st.warning('No se pudo mostrar esta foto histórica.')

def elegir_foto(lado,anterior,suf,edicion=False):
    if anterior:imagen(anterior,'Foto guardada de '+lado)
    modo=st.selectbox('Foto de '+lado,['Conservar','Reemplazar','Eliminar'] if edicion else ['Sin foto','Subir foto','Tomar foto'],key='ctop_bit_fotomodo'+lado+suf)
    if modo=='Eliminar':return ''
    archivo=None
    if modo in ('Subir foto','Reemplazar'):archivo=st.file_uploader('Imagen de '+lado,type=['jpg','jpeg','png','webp'],key='ctop_bit_foto'+lado+suf)
    elif modo=='Tomar foto':archivo=st.camera_input('Foto de '+lado,key='ctop_bit_camara'+lado+suf)
    if archivo:
        return comprimir(archivo)
    if modo in ('Subir foto','Tomar foto','Reemplazar'):raise ValueError('Agrega la foto o cambia la opción de foto.')
    return anterior or ''

def tabla_filas(rows,entidad,assets):
    resultado=[]
    for r in rows:
        a=assets.get(r['asset_id'],{})
        fila={'Fecha':r['date'],'Equipo':a.get('name',r.get('machine_name','')),'Identificador':a.get('code',r.get('machine_code',''))}
        if entidad=='machine_day':fila['Responsable diario']=r['responsible']
        else:
            fila.update({'Chofer':r['driver_name'],'Salida':r['departure_time'],'Llegada':r['arrival_time'] or 'Pendiente',
                'Km salida':r['departure_km'],'Km llegada':r['arrival_km'],
                'Recorrido km':r['arrival_km']-r['departure_km'] if r['arrival_km'] is not None else None,
                'Gasolina salida':FUEL[r['departure_fuel']],'Gasolina llegada':FUEL[r['arrival_fuel']] if r['arrival_fuel'] is not None else '',
                'Gasto gasolina MXN':r['fuel_spend_cents']/100 if r['fuel_spend_cents'] is not None else None,
                'Observaciones salida':r['note'],'Observaciones llegada':r['arrival_note'],
                'Foto salida':'Sí' if r['departure_photo'] else 'No','Foto llegada':'Sí' if r['arrival_photo'] else 'No'})
        fila.update({'Revisión':r['revision'],'Registro':r['id']});resultado.append(fila)
    return resultado

def auditoria(entidad,r):
    with pruebas.conectar() as cn:
        eventos=cn.execute('SELECT * FROM almacen_operativo._bitacora_eventos WHERE entidad=%s AND registro=%s ORDER BY creado DESC,id DESC',(entidad,r['id'])).fetchall()
        if entidad=='machine_day':
            viejos=cn.execute('SELECT * FROM almacen_operativo.machine_day_corrections WHERE record_id=%s ORDER BY created DESC,id DESC',(r['id'],)).fetchall()
        else:viejos=cn.execute("SELECT * FROM almacen_operativo.log_corrections WHERE entity='vehicle_day' AND record_id=%s ORDER BY created DESC,id DESC",(r['id'],)).fetchall()
    ids={e['id'] for e in eventos}
    for v in viejos:
        if v['id'] not in ids:eventos.append({'id':v['id'],'accion':'edit','actor':v['actor_label'],'motivo':v['reason'],'creado':v['created'],'antes':json.loads(v['before_json']),'despues':json.loads(v['after_json'])})
    eventos.sort(key=lambda e:(str(e['creado']),e['id']),reverse=True)
    with st.expander('Historial de creación y correcciones',expanded=True):
        if not eventos:st.info('Registro importado sin correcciones posteriores.');return
        e=eventos[st.selectbox('Evento de bitácora',range(len(eventos)),format_func=etiqueta(lambda i:str(eventos[i]['creado'])+' · '+{'create':'Crear','departure':'Salida','arrival':'Llegada','edit':'Corregir'}.get(eventos[i]['accion'],eventos[i]['accion'])+' · '+eventos[i]['actor']),key='ctop_bit_evento'+r['id'])]
        st.text(visible('Motivo: '+e['motivo']));st.text('Usuario: '+e['actor'])
        antes=e['antes'] or {};despues=e['despues'];filas=[]
        for k,label in LABELS.items():
            if k not in despues or (antes and antes.get(k)==despues.get(k)):continue
            def val(d):
                v=d.get(k)
                if v is None:return 'Sin dato'
                if k.endswith('_fuel'):return FUEL[v]
                if k=='fuel_spend_cents':return f'${v/100:,.2f}'
                return visible(str(v))
            filas.append({'Campo':label,'Antes':val(antes) if antes else 'Sin registro','Después':val(despues)})
        for lado in ('departure','arrival'):
            k=lado+'_photo'
            if k in despues and (not antes or antes.get(k)!=despues.get(k)):
                filas.append({'Campo':'Foto '+('salida' if lado=='departure' else 'llegada'),'Antes':'Sí' if antes.get(k) else 'No','Después':'Sí' if despues.get(k) else 'No'})
                if st.checkbox('Ver fotos anteriores y nuevas de '+('salida' if lado=='departure' else 'llegada'),key='ctop_bit_audit_foto'+lado+e['id']):
                    imagen(antes.get(k,''),'Antes');imagen(despues.get(k,''),'Después')
        if filas:st.table(filas)

def formulario(snap,entidad,r,accion,suf):
    campos={};invalid=False;r=r or {}
    if entidad=='machine_day':
        campos['date']=st.date_input('Fecha de bitácora',value=date.fromisoformat(r['date']) if r else hoy(),format='DD/MM/YYYY',key='ctop_bit_dia'+suf).isoformat()
        campos['responsible']=st.text_input('Responsable diario',value=r.get('responsible',''),max_chars=120,key='ctop_bit_resp'+suf).strip()
        invalid=not campos['responsible']
    else:
        llegada=accion=='arrival';cerrado=bool(r.get('arrival_time'))
        if not llegada:
            campos['date']=st.date_input('Fecha del recorrido',value=date.fromisoformat(r['date']) if r else hoy(),format='DD/MM/YYYY',key='ctop_bit_dia'+suf).isoformat()
            campos['driver_name']=st.text_input('Nombre del chofer',value=r.get('driver_name',''),max_chars=120,key='ctop_bit_chofer'+suf).strip()
            invalid=not campos['driver_name'] and not (accion=='edit' and not r.get('driver_name'))
        else:st.caption(visible('La llegada corresponde a la salida del '+r['date']+'. La bitácora es diaria.'))
        lados=['arrival'] if llegada else ['departure','arrival'] if cerrado else ['departure']
        try:
            for lado in lados:
                label='salida' if lado=='departure' else 'llegada';st.subheader(label.capitalize())
                defecto=time.fromisoformat(r[lado+'_time']) if r.get(lado+'_time') else time(8,0) if lado=='departure' else time(18,0)
                campos[lado+'_time']=st.time_input('Hora de '+label,value=defecto,step=60,key='ctop_bit_hora'+lado+suf).strftime('%H:%M')
                campos[lado+'_km']=st.number_input('Kilometraje de '+label,min_value=0.0,max_value=100000000.0,value=float(r.get(lado+'_km') if r.get(lado+'_km') is not None else r.get('departure_km',0)),step=1.0,key='ctop_bit_km'+lado+suf)
                campos[lado+'_fuel']=st.selectbox('Gasolina de '+label,list(range(5)),index=r.get(lado+'_fuel') or 0,format_func=lambda i:FUEL[i],key='ctop_bit_fuel'+lado+suf)
                nk='note' if lado=='departure' else 'arrival_note'
                campos[nk]=st.text_area('Observaciones de '+label,value=r.get(nk,''),max_chars=2000,key='ctop_bit_nota'+lado+suf)
                campos[lado+'_photo']=elegir_foto(label,r.get(lado+'_photo',''),suf,accion=='edit')
            if llegada or cerrado:
                desconocido=accion=='edit' and r.get('fuel_spend_cents') is None
                capturar=st.checkbox('Capturar gasto de gasolina',value=not desconocido,key='ctop_bit_gastosi'+suf)
                campos['fuel_spend_cents']=None
                if capturar:
                    mxn=st.number_input('Gasto de gasolina (MXN)',min_value=0.0,max_value=21474836.47,value=(r.get('fuel_spend_cents') or 0)/100,step=1.0,format='%.2f',key='ctop_bit_gasto'+suf)
                    campos['fuel_spend_cents']=int(Decimal(str(mxn)).quantize(Decimal('.01'))*100)
            dp=campos.get('departure_time',r.get('departure_time'));dk=campos.get('departure_km',r.get('departure_km'))
            if campos.get('arrival_time') and (campos['arrival_time']<dp or campos['arrival_km']<dk):
                st.warning('La hora y kilometraje de llegada no pueden ser menores a la salida.');invalid=True
        except Exception as e:
            st.error(str(e) if isinstance(e,ValueError) else 'No se pudo procesar la foto. Usa otra imagen.');invalid=True
    motivo=st.text_input('Motivo de la corrección' if accion=='edit' else 'Motivo o referencia',value='' if accion=='edit' else 'Registro diario',max_chars=500,key='ctop_bit_motivo'+suf).strip()
    if st.button('Guardar bitácora',type='primary',disabled=invalid or not motivo,key='ctop_bit_guardar'+suf):
        v={'entidad':entidad,'equipo':snap['asset']['id'],'registro':r.get('id',''),'accion':accion,'esperado':snap,'campos':campos,'motivo':motivo}
        try:res=guardar(v)
        except Exception as e:error(e)
        else:
            st.session_state['ctop__bit_guardado']={'actor':revision.identidad(),'entidad':entidad,'id':res['id']};st.session_state.pop('ctop__bit_abierto',None);st.rerun()

def mostrar(datos):
    st.subheader('Bitácoras diarias')
    entidad=st.radio('Tipo de bitácora',['Máquinas','Vehículos'],horizontal=True,key='ctop_bit_tipo');entidad='machine_day' if entidad=='Máquinas' else 'vehicle_day'
    kind='Máquina' if entidad=='machine_day' else 'Camioneta'
    opciones=['Consultar / corregir','Nuevo registro'] if entidad=='machine_day' else ['Consultar / corregir','Registrar salida','Registrar llegada']
    modo=st.radio('Acción de bitácora',opciones,horizontal=True,key='ctop_bit_modo'+entidad)
    recibo=st.session_state.get('ctop__bit_guardado')
    if recibo and recibo['actor']==revision.identidad() and recibo['entidad']==entidad:
        st.success('Esta bitácora ya quedó guardada.');st.caption('Registro: '+recibo['id'])
        if st.button('Continuar con las bitácoras',key='ctop_bit_continuar'+entidad):
            st.session_state.pop('ctop__bit_guardado',None);st.session_state.pop('ctop__bit_solicitud',None);st.rerun()
        return
    assets={a['id']:a for a in datos['assets'] if a['kind']==kind}
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='asset' and s['inactive']}
    ids=sorted([i for i in assets if modo in ('Consultar / corregir','Registrar llegada') or i not in ocultos],key=lambda i:revision.orden_nombre(assets[i]['name']))
    if not ids:st.info('Primero crea una ficha del equipo en Altas de catálogos.');return
    aid=st.selectbox('Equipo de bitácora',ids,format_func=lambda i:assets[i]['name']+' · '+assets[i]['code'],key='ctop_bit_equipo'+entidad+modo)
    rows=sorted([r for r in datos['machine_days' if entidad=='machine_day' else 'vehicle_days'] if r['asset_id']==aid],key=lambda r:(r['date'],r.get('departure_time',''),r['created'],r['id']),reverse=True)
    registro='';accion='create' if entidad=='machine_day' else 'departure'
    if modo=='Consultar / corregir':
        desde=st.date_input('Desde (opcional)',value=None,format='DD/MM/YYYY',key='ctop_bit_desde'+entidad)
        hasta=st.date_input('Hasta (opcional)',value=None,format='DD/MM/YYYY',key='ctop_bit_hasta'+entidad)
        rows=[r for r in rows if (not desde or r['date']>=desde.isoformat()) and (not hasta or r['date']<=hasta.isoformat())]
        filas=tabla_filas(rows,entidad,assets);revision.tabla(filas)
        if filas:st.download_button('Descargar bitácoras (CSV)',data=csv_seguro(filas),file_name='cleantox-bitacoras-almacen.csv',mime='text/csv')
        if not rows:return
        porid={r['id']:r for r in rows}
        registro=st.selectbox('Registro de bitácora',list(porid),format_func=etiqueta(lambda i:porid[i]['date']+' · '+porid[i].get('responsible',porid[i].get('driver_name',''))+' · '+i[:20]),key='ctop_bit_registro'+entidad)
        accion='edit'
    elif modo=='Registrar llegada':
        rows=[r for r in rows if r['arrival_time'] is None]
        if not rows:st.info('Este vehículo no tiene una salida pendiente.');return
        porid={r['id']:r for r in rows}
        registro=st.selectbox('Salida pendiente',list(porid),format_func=etiqueta(lambda i:porid[i]['date']+' · '+porid[i]['departure_time']+' · '+porid[i]['driver_name']),key='ctop_bit_pendiente')
        accion='arrival'
    llave=[entidad,aid,registro,accion]
    if st.button('Abrir / actualizar bitácora',key='ctop_bit_abrir'+entidad):
        try:snap=foto(entidad,aid)
        except Exception as e:error(e)
        else:st.session_state['ctop__bit_abierto']={'llave':llave,'snap':snap,'version':str(uuid.uuid4())};st.session_state.pop('ctop__bit_solicitud',None)
    abierto=st.session_state.get('ctop__bit_abierto')
    if not abierto or abierto['llave']!=llave:return
    snap=abierto['snap'];r=next((r for r in snap['rows'] if r['id']==registro),None)
    if registro and not r:st.warning('El registro ya no está disponible; actualiza la bitácora.');return
    if r:
        if entidad=='vehicle_day':imagen(r['departure_photo'],'Foto actual de salida');imagen(r['arrival_photo'],'Foto actual de llegada')
        try:auditoria(entidad,r)
        except Exception as e:error(e);return
    st.subheader('Corregir bitácora' if accion=='edit' else 'Capturar bitácora')
    formulario(snap,entidad,r,accion,abierto['version'])
