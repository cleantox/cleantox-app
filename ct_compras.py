"""Órdenes y recepción completa de compras."""
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta
from datetime import date,datetime
from decimal import Decimal,ROUND_HALF_UP
from zoneinfo import ZoneInfo
from html import escape
import json
import uuid
import streamlit as st
import ct_revision as revision
import ct_almacen as pruebas


def hoy():return datetime.now(ZoneInfo('America/Mexico_City')).date()


def importe(lineas):
    return sum((Decimal(str(l['quantity']))*Decimal(str(l['cost'])) for l in lineas),Decimal(0)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)


def foto(oid):
    with pruebas.conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_orden(%s,%s) r',(revision.identidad(),oid)).fetchone()['r']


def ejecutar(accion,valores):
    actor=revision.identidad()
    payload=json.dumps([actor,accion,valores],sort_keys=True,ensure_ascii=False)
    clave='ctop__compra_solicitud_'+accion
    req=st.session_state.get(clave)
    if not req or req['payload']!=payload:
        req={'id':str(uuid.uuid4()),'payload':payload};st.session_state[clave]=req
    if 'resultado' in req:return req['resultado']
    from psycopg.types.json import Jsonb
    with pruebas.conectar(escritura=True) as cn:
        if accion=='crear':
            args=(actor,req['id'],valores['proveedor'],valores['fecha'],valores['esperada'],valores['nota'],Jsonb(valores['lineas']))
            r=cn.execute('SELECT almacen_operativo.crear_orden(%s,%s,%s,%s,%s,%s,%s) r',args).fetchone()['r']
        elif accion=='estado':
            args=(actor,req['id'],valores['id'],Jsonb(valores['esperado']),valores['estado'],valores['motivo'])
            r=cn.execute('SELECT almacen_operativo.cambiar_orden(%s,%s,%s,%s,%s,%s) r',args).fetchone()['r']
        elif accion=='recibir':
            args=(actor,req['id'],valores['id'],Jsonb(valores['esperado']),valores['fecha'],valores['referencia'])
            r=cn.execute('SELECT almacen_operativo.recibir_orden(%s,%s,%s,%s,%s,%s) r',args).fetchone()['r']
        else:raise ValueError('Acción no disponible.')
    req['resultado']=r;st.session_state[clave]=req
    return r


def error(e):
    if getattr(e,'sqlstate','') in ('42P01','3F000','42883'):
        st.error(_fechas_visible('Falta ejecutar 12-preparar-almacen-operativo.sql en Supabase.'))
    else:pruebas.error_seguro(e)


def filas_visibles(lineas):
    filas=[]
    for l in lineas:
        u,f=pruebas.unidad({'unit':l['unit']})
        filas.append({'Identificador':l['product_code'],'Insumo':l['product_name'],'Marca':l['brand'],
                      'Cantidad':l['quantity']/f,'Unidad':u,'Costo unitario MXN':l['cost']*f,
                      'Importe MXN':float(importe([l]))})
    return filas


def documento(o,lineas):
    esc=lambda v:escape(str(_fechas_visible(v)),quote=True)
    tabla=''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in fila.values())+'</tr>' for fila in filas_visibles(lineas))
    cabecera=''.join('<th>'+esc(v)+'</th>' for v in ['Identificador','Insumo','Marca','Cantidad','Unidad','Costo unitario MXN','Importe MXN'])
    return f'''<!doctype html><html lang="es"><meta charset="utf-8"><title>{esc(o['number'])}</title>
<style>body{{font:14px Arial;margin:32px;color:#24332a}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:8px;text-align:left}}.aviso{{font-weight:bold;color:#a32b45}}</style>
<h1>CleanTox · Orden de compra</h1><p class="aviso">Orden de compra</p>
<h2>{esc(o['number'])}</h2><p>Proveedor: {esc(o['supplier'])}</p><p>Estado: {esc(o['status'])} · Fecha: {esc(o['date'])} · Entrega esperada: {esc(o['expected'] or 'Sin fecha')}</p>
<table><thead><tr>{cabecera}</tr></thead><tbody>{tabla}</tbody></table><p><strong>Total MXN: ${importe(lineas):,.2f}</strong></p>
<p>Observaciones: {esc(o['note'])}</p><p>Fecha de recepción: {esc(o['received_date'] or 'Pendiente')}</p></html>'''.encode('utf-8')


def nueva(datos):
    actor=revision.identidad()
    semilla=st.session_state.pop('ctop__compra_precarga',None)
    if semilla and semilla['actor']==actor:
        producto=next((p for p in datos['products'] if p['id']==semilla['producto'] and p['presentation']!='Botella'),None)
        ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
        if producto and producto['id'] not in ocultos:
            suf=str(uuid.uuid4());st.session_state['ctop__compra_version']=suf
            st.session_state.pop('ctop__compra_creada',None);st.session_state.pop('ctop__compra_solicitud_crear',None)
            u,f=pruebas.unidad(producto)
            st.session_state['ctop_compra_proveedor'+suf]=semilla['proveedor']
            st.session_state['ctop_compra_insumos'+suf]=[producto['id']]
            st.session_state['ctop__compra_defaults']={'version':suf,'producto':producto['id'],'cantidad':float(semilla['cantidad']/f),'costo':float(semilla['costo']*f)}
            st.session_state['ctop_compra_nota'+suf]=semilla['nota']
            st.info(_fechas_visible('Propuesta del plan mensual. Revisa proveedor, cantidad y costo antes de crear el borrador.'))
        else:st.warning(_fechas_visible('El insumo del plan ya no está disponible para comprar. Revisa la ficha.'))
    resultado=st.session_state.get('ctop__compra_creada')
    if resultado and resultado['actor']==actor:
        st.success(_fechas_visible('Esta orden ya quedó creada como Borrador.'))
        st.write(_fechas_visible(resultado['numero']))
        st.caption(_fechas_visible('Crear la orden no cambia existencias. Consulta la orden para autorizarla y recibirla.'))
        if st.button('Crear otra orden',type='primary'):
            st.session_state.pop('ctop__compra_creada',None);st.session_state.pop('ctop__compra_solicitud_crear',None)
            st.session_state['ctop__compra_version']=str(uuid.uuid4());st.rerun()
        return
    suf=st.session_state.setdefault('ctop__compra_version',str(uuid.uuid4()))
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
    productos=sorted([p for p in datos['products'] if p['id'] not in ocultos and p['presentation']!='Botella'],key=lambda p:revision.orden_nombre(p['name']))
    if not productos:st.info(_fechas_visible('Agrega un insumo activo para crear la orden.'));return
    catalogo={p['id']:p for p in productos}
    proveedor=st.text_input('Proveedor',max_chars=100,key='ctop_compra_proveedor'+suf)
    dia=st.date_input('Fecha de la orden',value=hoy(),key='ctop_compra_fecha'+suf, format="DD/MM/YYYY")
    usar_fecha=st.checkbox('Capturar fecha esperada de entrega',key='ctop_compra_usar_fecha'+suf)
    esperada=st.date_input('Entrega esperada',value=dia,key='ctop_compra_esperada'+suf, format="DD/MM/YYYY") if usar_fecha else None
    seleccion=st.multiselect('Insumos de la compra',list(catalogo),format_func=_fechas_etiqueta(lambda x:catalogo[x]['name']+' · '+catalogo[x]['code']),max_selections=50,key='ctop_compra_insumos'+suf)
    st.caption(_fechas_visible('Las botellas se rellenan con granel. Compra el granel correspondiente y registra el rellenado por separado.'))
    lineas=[]
    for pid in seleccion:
        p=catalogo[pid];u,f=pruebas.unidad(p)
        defaults=st.session_state.get('ctop__compra_defaults',{})
        precargado=defaults.get('version')==suf and defaults.get('producto')==pid
        with st.container(border=True):
            st.write(_fechas_visible(f"**{p['name']} · {p['code']}**"))
            if p['unit'] in ('ml','g'):
                from ct_precios import capturar
                cantidad,costo_base=capturar(p,'ctop_oc_'+suf+pid,defaults['cantidad']*f if precargado else None)
            else:
                n=st.number_input(f'Cantidad ({u})',min_value=0.001,value=defaults['cantidad'] if precargado else 1.0,step=0.1,key='ctop_compra_qty'+suf+pid)
                costo=st.number_input(f'Costo por {u} (MXN)',min_value=0.0,value=defaults['costo'] if precargado else float(p['cost']*f),step=1.0,key='ctop_compra_costo'+suf+pid)
                cantidad,costo_base=float(n)*f,float(costo)/f
            lineas.append({'product_id':pid,'quantity':cantidad,'cost':costo_base,'unit':p['unit'],'expected':p})
    nota=st.text_area('Observaciones de la orden',max_chars=500,key='ctop_compra_nota'+suf)
    st.write(_fechas_visible(f'**Total estimado MXN: ${importe(lineas):,.2f}**'))
    st.caption(_fechas_visible('Captura costos con impuestos incluidos cuando corresponda. El total es la suma de cantidad por costo de cada insumo.'))
    invalida=esperada is not None and esperada<dia
    if invalida:st.warning(_fechas_visible('La entrega esperada no puede ser anterior a la orden.'))
    if st.button('Crear orden',type='primary',disabled=not proveedor.strip() or not lineas or invalida):
        try:r=ejecutar('crear',{'proveedor':proveedor,'fecha':dia.isoformat(),'esperada':esperada.isoformat() if esperada else '', 'nota':nota,'lineas':lineas})
        except Exception as e:error(e)
        else:
            st.session_state['ctop__compra_creada']={'actor':actor,'numero':r['numero'],'id':r['id']};st.rerun()


def consultar(datos):
    actor=revision.identidad()
    orders=sorted(datos['purchase_orders'],key=lambda o:(o['date'],o['created'],o['id']),reverse=True)
    if not orders:st.info(_fechas_visible('Todavía no hay órdenes.'));return
    filtro=st.selectbox('Estado de las órdenes',['Todos','Borrador','Enviada','Recibida','Cancelada'],key='ctop_compra_filtro')
    orders=[o for o in orders if filtro=='Todos' or o['status']==filtro]
    if not orders:st.info(_fechas_visible('No hay órdenes con ese estado.'));return
    catalogo={o['id']:o for o in orders}
    oid=st.selectbox('Orden',list(catalogo),format_func=_fechas_etiqueta(lambda x:catalogo[x]['number']+' · '+catalogo[x]['supplier']+' · '+catalogo[x]['status']),key='ctop_compra_orden')
    if st.button('Abrir / actualizar orden'):
        try:
            st.session_state['ctop__compra_abierta']={'actor':actor,'id':oid,'foto':foto(oid),'version':str(uuid.uuid4())}
        except Exception as e:error(e)
    ed=st.session_state.get('ctop__compra_abierta')
    if not ed or ed['actor']!=actor or ed['id']!=oid:return
    snap=ed['foto'];o=snap['order'];ls=snap['lines'];suf=ed['version']
    st.write(_fechas_visible(f"**{o['number']} · {o['status']}**"))
    st.write(_fechas_visible(f"Proveedor: {o['supplier']} · Fecha: {o['date']} · Entrega esperada: {o['expected'] or 'Sin fecha'}"))
    revision.tabla(filas_visibles(ls));st.write(_fechas_visible(f'**Total MXN: ${importe(ls):,.2f}**'))
    if o['note']:st.write(_fechas_visible(o['note']))
    st.download_button('Descargar orden para imprimir',data=documento(o,ls),file_name=o['number']+'-almacen.html',mime='text/html',key='ctop_compra_doc'+suf)
    st.caption(_fechas_visible('Abre el archivo descargado en tu navegador y usa Imprimir.'))
    if o['status']=='Recibida':st.success(_fechas_visible(f"Orden recibida el {o['received_date']}. Sus entradas ya están registradas."))
    elif o['status']=='Cancelada':st.info(_fechas_visible('Orden cancelada. No se registran entradas.'))
    else:
        admin=revision.permiso(actor)=='administrador'
        if admin:
            opciones=['Autorizar y marcar Enviada','Cancelar orden'] if o['status']=='Borrador' else ['Registrar recepción completa','Cancelar orden']
        else:opciones=['Registrar recepción completa'] if o['status']=='Enviada' else []
        if not opciones:st.info(_fechas_visible('El administrador debe autorizar esta orden para poder recibirla.'))
        else:
            accion=st.selectbox('Qué deseas hacer',opciones,key='ctop_compra_transicion'+suf)
            if accion=='Registrar recepción completa':
                st.warning(_fechas_visible('Confirma solo si recibiste todos los renglones completos y no los registraste antes como entradas manuales. Si la entrega está incompleta, conserva la orden abierta hasta aclararla con el administrador.'))
                dia=st.date_input('Fecha de recepción',value=max(hoy(),date.fromisoformat(o['date'])),key='ctop_compra_recfecha'+suf, format="DD/MM/YYYY")
                ref=st.text_input('Factura o referencia de recepción',max_chars=500,key='ctop_compra_referencia'+suf)
                confirmar=st.checkbox('Recibí la compra completa y no la registré como entrada manual',key='ctop_compra_confirmar'+suf)
                if st.button('Recibir compra',type='primary',disabled=not confirmar or not ref.strip() or dia<date.fromisoformat(o['date'])):
                    try:ejecutar('recibir',{'id':oid,'esperado':snap,'fecha':dia.isoformat(),'referencia':ref})
                    except Exception as e:error(e)
                    else:
                        st.session_state.pop('ctop__compra_abierta',None)
                        st.session_state['ctop__prueba_flash']='Recepción completa guardada. Cada insumo tiene una sola entrada de esta orden.';st.rerun()
            else:
                motivo=st.text_area('Motivo de la autorización o cancelación',max_chars=500,key='ctop_compra_motivo'+suf)
                if st.button('Confirmar cambio',type='primary',disabled=not motivo.strip()):
                    try:ejecutar('estado',{'id':oid,'esperado':snap,'estado':'Cancelada' if accion=='Cancelar orden' else 'Enviada','motivo':motivo})
                    except Exception as e:error(e)
                    else:
                        st.session_state.pop('ctop__compra_abierta',None)
                        st.session_state['ctop__prueba_flash']='Estado de la orden actualizado.';st.rerun()
    with st.expander('Historial de esta orden'):
        try:
            with pruebas.conectar() as cn:
                filas=cn.execute('SELECT creado AS "Fecha",actor AS "Usuario",accion AS "Acción",referencia AS "Referencia o motivo" FROM almacen_operativo._orden_eventos WHERE orden=%s ORDER BY creado,id',(oid,)).fetchall()
            if filas:revision.tabla(filas)
            else:st.caption(_fechas_visible('No hay eventos nuevos para esta orden.'))
        except Exception as e:error(e)


def mostrar(datos):
    revision.identidad();st.subheader('Compras')
    modo=st.radio('Compras',['Nueva orden','Consultar / recibir'],horizontal=True,key='ctop_compra_modo')
    if modo=='Nueva orden':nueva(datos)
    else:consultar(datos)
