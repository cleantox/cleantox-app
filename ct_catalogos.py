"""Edición de fichas existentes, exclusivamente en almacen_operativo."""
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta
import json
from decimal import Decimal
import uuid
import streamlit as st
import ct_revision as revision

LABELS={'name':'Nombre','code':'Identificador','brand':'Marca','supplier':'Proveedor','location':'Ubicación','shelf':'Repisa','serial':'Número de serie','model':'Modelo','subbrand':'Submarca','tax_status':'Situación fiscal','verification_month':'Mes de verificación','verification_status':'Estado de verificación','initial_state':'Estado inicial','initial_note':'Observaciones iniciales','purchase_date':'Fecha de compra (AAAA-MM-DD; vacío si no aplica)','last_service':'Último servicio (AAAA-MM-DD)','next_service':'Próximo servicio (AAAA-MM-DD)'}

def guardar(entidad,registro,esperado,cambios,motivo):
    from ct_almacen import conectar
    from psycopg.types.json import Jsonb
    actor=revision.identidad()
    payload=json.dumps([actor,entidad,registro,esperado,cambios,motivo],sort_keys=True)
    key='ctop__catalogo_solicitud'
    req=st.session_state.get(key)
    if not req or req['payload']!=payload:
        req={'payload':payload,'id':str(uuid.uuid4())};st.session_state[key]=req
    with conectar(escritura=True) as cn:
        resultado=cn.execute('SELECT almacen_operativo.editar_ficha(%s,%s,%s,%s,%s,%s,%s) r',
            (actor,req['id'],entidad,registro,Jsonb(esperado),Jsonb(cambios),motivo)).fetchone()['r']
    st.session_state.pop(key,None)
    return resultado

def mostrar(datos):
    from ct_almacen import error_seguro,unidad
    revision.identidad()
    grupo=st.selectbox('Catálogo',['Insumos','Máquinas','Accesorios','Vehículos'],key='ctop_catalogo_grupo')
    entidad='product' if grupo=='Insumos' else 'asset'
    origen=datos['products'] if entidad=='product' else datos['assets']
    kind={'Máquinas':'Máquina','Accesorios':'Accesorio','Vehículos':'Camioneta'}.get(grupo)
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']==entidad and s['inactive']}
    filas=sorted([x for x in origen if x['id'] not in ocultos and (entidad=='product' or x['kind']==kind)],key=lambda x:revision.orden_nombre(x['name']))
    if not filas:st.info(_fechas_visible('Sin fichas activas.'));return
    porid={x['id']:x for x in filas}
    rid=st.selectbox('Ficha que deseas editar',list(porid),format_func=_fechas_etiqueta(lambda x:porid[x]['name']+' · '+porid[x]['code']),key='ctop_catalogo_id_'+grupo)
    if st.button('Abrir ficha para editar'):
        st.session_state['ctop__catalogo_ficha']={'entidad':entidad,'id':rid,'antes':dict(porid[rid]),'version':str(uuid.uuid4())}
    ed=st.session_state.get('ctop__catalogo_ficha')
    if not ed or ed['id']!=rid or ed['entidad']!=entidad:return
    p=ed['antes'];suf=ed['version'];nuevo=dict(p)
    st.caption(_fechas_visible('Esta edición modifica la ficha. No cambia movimientos ni existencias de insumos.'))
    campos=['name','code','brand','supplier','location'] if entidad=='product' else ['name','code','brand','model','shelf','serial','purchase_date','initial_state','initial_note','last_service','next_service']
    if grupo=='Vehículos':campos+=['subbrand','tax_status','verification_month','verification_status']
    for k in campos:
        nuevo[k]=st.text_input(LABELS[k],value=p[k],max_chars=500 if k=='initial_note' else 300 if k=='name' else 80 if k=='code' else 100,key='ctop_cat_'+k+suf)
    if entidad=='product':
        tiene_historial=any(m['product_id']==rid for m in datos['movements']) or any(x['product_id']==rid for x in datos['purchase_lines']) or any(x['product_id']==rid for x in datos['monthly_plans'])
        cats=['Líquidos','Herramientas']
        nuevo['category']=st.selectbox('Categoría',cats,index=cats.index(p['category']),disabled=tiene_historial,key='ctop_cat_category'+suf)
        unidades=['ml','g'] if nuevo['category']=='Líquidos' else ['pieza','par','paquete','rollo','bolsa','g','kg']
        nuevo['unit']=st.selectbox('Unidad base',unidades,index=unidades.index(p['unit']) if p['unit'] in unidades else 0,disabled=tiene_historial,key='ctop_cat_unit'+suf)
        presentaciones=['','Granel','Botella'] if nuevo['category']=='Líquidos' else ['']
        nuevo['presentation']=st.selectbox('Presentación',presentaciones,index=presentaciones.index(p['presentation']) if p['presentation'] in presentaciones else 0,format_func=_fechas_etiqueta(lambda x:x or 'Sin presentación'),disabled=tiene_historial,key='ctop_cat_presentation'+suf)
        u,f=unidad(nuevo)
        for k,label in [('minimum','Mínimo'),('target','Existencia mensual objetivo')]:
            if k=='target':
                from ct_planeacion import consumo
                from datetime import datetime
                from zoneinfo import ZoneInfo
                sugerencia=consumo(p,datos['products'],datos['movements'],datetime.now(ZoneInfo('America/Mexico_City')).date())
                if sugerencia['meses']:
                    st.caption(_fechas_visible(f"Consumo promedio: {sugerencia['cantidad']/Decimal(str(f)):g} {u} por mes · {sugerencia['meses']} meses completos ({sugerencia['desde']} a {sugerencia['hasta']})."))
                    if st.button('Aplicar sugerencia al objetivo mensual',key='ctop_cat_sugerencia'+suf):
                        st.session_state['ctop_cat_target'+suf]=float(max(float(sugerencia['cantidad']),nuevo['minimum'])/f)
                    st.caption(_fechas_visible('Aplicar llena el campo y respeta el mínimo. El cambio solo se guarda con el motivo de edición y Guardar ficha.'))
                else:st.caption(_fechas_visible('Sin historial suficiente para sugerir el objetivo mensual: se requiere al menos un mes calendario completo registrado.'))
            clave='ctop_cat_'+k+suf
            if clave not in st.session_state:st.session_state[clave]=float(p[k]/f)
            numero=st.number_input(label+' ('+u+')',min_value=0.0,value=None,step=0.1,key=clave)
            if numero is None:
                st.warning(_fechas_visible('Completa el mínimo y el objetivo mensual antes de guardar.'));return
            nuevo[k]=numero*f
        nuevo['pack']=st.number_input('Contenido por envase ('+nuevo['unit']+')',min_value=0.0001,value=float(p['pack']),disabled=tiene_historial and p['presentation']=='Botella',key='ctop_cat_pack'+suf)
        nuevo['cost']=st.number_input('Costo por '+u+' (MXN)',min_value=0.0,value=float(p['cost']*f),key='ctop_cat_cost'+suf)/f
        if nuevo['presentation']=='Botella':
            fuentes={g['id']:g for g in datos['products'] if g['presentation']=='Granel' and g['unit']==nuevo['unit'] and g['id'] not in ocultos and g['id']!=rid}
            opciones=list(fuentes)
            if p['bulk_product_id'] and p['bulk_product_id'] not in opciones:opciones.append(p['bulk_product_id'])
            if opciones:
                nuevo['bulk_product_id']=st.selectbox('Insumo a granel asociado',opciones,index=opciones.index(p['bulk_product_id']) if p['bulk_product_id'] in opciones else 0,format_func=_fechas_etiqueta(lambda x:fuentes[x]['name'] if x in fuentes else 'Granel actual no disponible'),disabled=any(m['product_id']==rid and m['transfer_id'] for m in datos['movements']),key='ctop_cat_bulk'+suf)
        else:nuevo['bulk_product_id']=''
        if tiene_historial:st.info(_fechas_visible('La unidad y presentación se conservan por su historial. Para cambiar el contenido de una botella se necesita otra presentación y un reenvasado.'))
    elif grupo=='Accesorios':
        nuevo['quantity']=st.number_input('Cantidad total',min_value=0,value=int(p['quantity']),step=1,key='ctop_cat_qty'+suf)
        nuevo['repair_quantity']=st.number_input('Cantidad por reparar',min_value=0,value=int(p['repair_quantity']),step=1,key='ctop_cat_repair'+suf)
        inactivos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='asset' and s['inactive']}
        maquinas={a['id']:a for a in datos['assets'] if a['kind']=='Máquina' and a['id'] not in inactivos}
        prev=json.loads(p['machine_ids']) or ([p['machine_id']] if p['machine_id'] else [])
        opciones=list(dict.fromkeys(list(maquinas)+prev))
        elegidas=st.multiselect('Máquinas asociadas',opciones,default=prev,format_func=_fechas_etiqueta(lambda x:maquinas[x]['name']+' · '+maquinas[x]['code'] if x in maquinas else 'Máquina actual no disponible'),key='ctop_cat_machines'+suf)
        nuevo['machine_ids']=json.dumps(elegidas,separators=(',',':'),ensure_ascii=False)
        nuevo['machine_id']=''
        st.caption(_fechas_visible('Disponible = cantidad total menos cantidad por reparar.'))
    motivo=st.text_area('Motivo de la edición de ficha',max_chars=500,key='ctop_cat_reason'+suf)
    cambios={k:v for k,v in nuevo.items() if v!=p[k]}
    if cambios:
        revision.tabla([{'Campo':LABELS.get(k,k),'Antes':p[k],'Después':v} for k,v in cambios.items()])
    if st.button('Guardar ficha',disabled=not cambios or not motivo.strip(),type='primary'):
        try:guardar(entidad,rid,p,cambios,motivo)
        except Exception as e:error_seguro(e)
        else:
            st.session_state.pop('ctop__catalogo_ficha',None)
            st.session_state['ctop__prueba_flash']='Ficha guardada con historial, en Almacén.'
            st.rerun()

    try:
        from ct_almacen import conectar
        with conectar() as cn:
            historial=cn.execute('SELECT creado,actor,motivo FROM almacen_operativo._catalogo_ediciones WHERE entidad=%s AND registro=%s ORDER BY creado DESC',(entidad,rid)).fetchall()
        if historial:
            with st.expander('Historial de ediciones de esta ficha'):
                revision.tabla(historial)
    except Exception as e:
        error_seguro(e)
