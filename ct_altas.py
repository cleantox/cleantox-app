"""Altas y cambios de estado; nunca elimina fichas ni movimientos."""
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta
import json
import uuid
import streamlit as st
import ct_revision as revision
from ct_catalogos import LABELS

GRUPOS={'Insumos':('product',None),'Máquinas':('asset','Máquina'),'Accesorios':('asset','Accesorio'),'Vehículos':('asset','Camioneta')}

def ejecutar(accion,valores):
    from ct_almacen import conectar
    from psycopg.types.json import Jsonb
    actor=revision.identidad()
    payload=json.dumps([actor,accion,valores],sort_keys=True)
    key='ctop__altas_peticion_'+accion
    r=st.session_state.get(key)
    if not r or r['payload']!=payload:
        r={'id':str(uuid.uuid4()),'payload':payload};st.session_state[key]=r
    with conectar(escritura=True) as cn:
        if accion=='crear':
            args=(actor,r['id'],valores['entidad'],Jsonb(valores['campos']),valores['motivo'])
            resultado=cn.execute('SELECT almacen_operativo.crear_ficha(%s,%s,%s,%s,%s) r',args).fetchone()['r']
        else:
            args=(actor,r['id'],valores['entidad'],valores['id'],Jsonb(valores['esperado']),valores['inactivo'],valores['motivo'])
            resultado=cn.execute('SELECT almacen_operativo.cambiar_estado_ficha(%s,%s,%s,%s,%s,%s,%s) r',args).fetchone()['r']
    # Mantener UUID con la misma ficha evita repetir un alta por otro clic.
    return resultado

def alta(datos):
    from ct_almacen import error_seguro,unidad
    revision.identidad()
    st.subheader('Alta de ficha')
    grupo=st.selectbox('Catálogo del alta',list(GRUPOS),key='ctop_alta_grupo')
    entidad,kind=GRUPOS[grupo]
    version=st.session_state.setdefault('ctop__alta_version',str(uuid.uuid4()))
    suf=version+grupo
    if st.button('Limpiar para otra alta'):
        st.session_state['ctop__alta_version']=str(uuid.uuid4())
        st.session_state.pop('ctop__altas_peticion_crear',None)
        st.rerun()
    campos={}
    llaves=['name','code','brand','supplier','location'] if entidad=='product' else ['name','code','brand','model','shelf','serial','purchase_date','initial_state','initial_note','last_service','next_service']
    if grupo=='Vehículos':llaves+=['subbrand','tax_status','verification_month','verification_status']
    for k in llaves:
        campos[k]=st.text_input(LABELS[k],value='Por verificar' if k=='initial_state' else '',max_chars=500 if k=='initial_note' else 300 if k=='name' else 80 if k=='code' else 100,key='ctop_alta_'+k+suf)
    bloqueado=False
    if entidad=='product':
        campos['category']=st.selectbox('Categoría',['Líquidos','Herramientas'],key='ctop_alta_categoria'+suf)
        unis=['ml','g'] if campos['category']=='Líquidos' else ['pieza','par','paquete','rollo','bolsa','g','kg']
        campos['unit']=st.selectbox('Unidad base',unis,key='ctop_alta_unidad'+suf+campos['category'])
        campos['presentation']=st.selectbox('Presentación',['Granel','Botella'],key='ctop_alta_presentacion'+suf) if campos['category']=='Líquidos' else ''
        u,f=unidad(campos)
        campos['minimum']=st.number_input('Mínimo ('+u+')',min_value=0.0,value=0.0,key='ctop_alta_min'+suf)*f
        campos['target']=st.number_input('Existencia mensual objetivo ('+u+')',min_value=0.0,value=0.0,key='ctop_alta_target'+suf)*f
        campos['pack']=st.number_input('Contenido por envase ('+campos['unit']+')',min_value=0.0001,value=500.0 if campos['presentation']=='Botella' else 1.0,key='ctop_alta_pack'+suf+campos['presentation']+campos['unit'])
        campos['cost']=st.number_input('Costo por '+u+' (MXN)',min_value=0.0,value=0.0,key='ctop_alta_cost'+suf)/f
        if campos['presentation']=='Botella':
            ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
            graneles=sorted([p for p in datos['products'] if p['presentation']=='Granel' and p['unit']==campos['unit'] and p['id'] not in ocultos],key=lambda x:revision.orden_nombre(x['name']))
            porid={p['id']:p for p in graneles}
            if porid:
                campos['bulk_product_id']=st.selectbox('Granel asociado',list(porid),format_func=_fechas_etiqueta(lambda x:porid[x]['name']+' · '+porid[x]['code']),key='ctop_alta_granel'+suf+campos['unit'])
            else:st.warning(_fechas_visible('Primero da de alta un granel compatible.'));bloqueado=True
        st.info(_fechas_visible('El insumo se crea con saldo cero. Registra después su Entrada en Nuevo movimiento. Las entradas de botellas descuentan del granel; las devoluciones solo suman botellas.'))
    else:
        campos['kind']=kind
        if kind=='Accesorio':
            campos['quantity']=st.number_input('Cantidad total',min_value=0,value=0,step=1,key='ctop_alta_qty'+suf)
            campos['repair_quantity']=st.number_input('Cantidad por reparar',min_value=0,value=0,step=1,key='ctop_alta_repair'+suf)
            ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='asset' and s['inactive']}
            grupos={}
            for m in sorted(datos['assets'],key=lambda x:revision.orden_nombre(x['name'])):
                if m['kind']!='Máquina' or m['id'] in ocultos:continue
                clave=tuple(m[k].strip().lower() for k in ['name','brand','model'])
                grupos.setdefault(clave,{'nombre':' · '.join(m[k] for k in ['name','brand','model'] if m[k]),'ids':[]})['ids'].append(m['id'])
            lista=list(grupos.values())
            if lista:
                i=st.selectbox('Grupo de máquinas asociado',range(len(lista)),format_func=_fechas_etiqueta(lambda x:lista[x]['nombre']),key='ctop_alta_maquinas'+suf)
                campos['machine_ids']=json.dumps(sorted(lista[i]['ids']),separators=(',',':'))
            else:st.warning(_fechas_visible('Primero da de alta una máquina.'));bloqueado=True
    motivo=st.text_area('Motivo del alta',max_chars=500,key='ctop_alta_motivo'+suf)
    if st.button('Crear ficha',type='primary',disabled=bloqueado or not campos['name'].strip() or not campos['code'].strip() or not motivo.strip()):
        try:ejecutar('crear',{'entidad':entidad,'campos':campos,'motivo':motivo})
        except Exception as e:error_seguro(e)
        else:
            st.success(_fechas_visible('Alta guardada. Para una ficha distinta usa Limpiar para otra alta.'))

def estado(datos):
    from ct_almacen import conectar,error_seguro
    actor=revision.identidad()
    st.subheader('Ocultar o reactivar fichas')
    grupo=st.selectbox('Catálogo del cambio de estado',list(GRUPOS),key='ctop_estado_grupo')
    entidad,kind=GRUPOS[grupo]
    modo=st.radio('Acción de estado',['Ocultar','Reactivar'],horizontal=True,key='ctop_estado_modo')
    inactivo=1 if modo=='Ocultar' else 0
    estados={s['record_id']:s for s in datos['catalog_status'] if s['entity']==entidad}
    origen=datos['products'] if entidad=='product' else datos['assets']
    fichas=sorted([x for x in origen if (entidad=='product' or x['kind']==kind) and estados.get(x['id'],{}).get('inactive',0)!=inactivo],key=lambda x:revision.orden_nombre(x['name']))
    porid={x['id']:x for x in fichas}
    if not porid:st.info(_fechas_visible('No hay fichas para esta acción.'));return
    rid=st.selectbox('Ficha',list(porid),format_func=_fechas_etiqueta(lambda x:porid[x]['name']+' · '+porid[x]['code']),key='ctop_estado_id'+grupo+modo)
    if st.button('Revisar cambio de estado'):
        try:
            with conectar() as cn:
                foto=cn.execute('SELECT almacen_operativo.ver_estado_ficha(%s,%s,%s) f',(actor,entidad,rid)).fetchone()['f']
            st.session_state['ctop__estado_ficha']={'id':rid,'entidad':entidad,'inactivo':inactivo,'foto':foto,'version':str(uuid.uuid4())}
        except Exception as e:error_seguro(e)
    ed=st.session_state.get('ctop__estado_ficha')
    if not ed or (ed['id'],ed['entidad'],ed['inactivo'])!=(rid,entidad,inactivo):return
    st.info(_fechas_visible('Ocultar conserva la ficha y todo su historial. Los insumos deben tener saldo cero y no tener órdenes abiertas. Se revisarán también las asociaciones y llegadas pendientes.'))
    motivo=st.text_area('Motivo del cambio de estado',max_chars=500,key='ctop_estado_motivo'+ed['version'])
    if st.button(modo+' ficha',type='primary',disabled=not motivo.strip()):
        try:ejecutar('estado',{'entidad':entidad,'id':rid,'esperado':ed['foto'],'inactivo':inactivo,'motivo':motivo})
        except Exception as e:error_seguro(e)
        else:
            st.session_state.pop('ctop__estado_ficha',None)
            st.session_state['ctop__prueba_flash']='Estado cambiado. Se conservó todo el historial.'
            st.rerun()
    historial=[{'Fecha':e['created'],'Acción':'Ocultar' if e['inactive'] else 'Reactivar','Motivo':e['reason'],'Usuario':e['actor_label']} for e in datos['catalog_events'] if e['entity']==entidad and e['record_id']==rid]
    if historial:
        with st.expander('Historial de cambios de estado'):revision.tabla(historial)
