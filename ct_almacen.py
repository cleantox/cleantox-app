"""Movimientos en un esquema separado, sin acceso a los datos operativos."""
from __future__ import annotations
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta

import json
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from zoneinfo import ZoneInfo

import streamlit as st
import ct_revision as revision


@contextmanager
def conectar(escritura=False):
    revision.identidad()
    import psycopg
    from psycopg.rows import dict_row
    try:
        cfg=st.secrets['almacen_db']
        parametros={k:cfg[k] for k in ('host','port','dbname','user','password')}
    except (KeyError,FileNotFoundError):
        raise ValueError('Completa [almacen_db] en Secrets.') from None
    with psycopg.connect(**parametros,sslmode='require',connect_timeout=12,
                         application_name='cleantox_pruebas_movimientos',row_factory=dict_row,
                         prepare_threshold=None) as cn:
        cn.read_only=not escritura
        cn.isolation_level=psycopg.IsolationLevel.REPEATABLE_READ if not escritura else psycopg.IsolationLevel.READ_COMMITTED
        cn.execute("SET LOCAL statement_timeout='15s'")
        config=cn.execute('SELECT * FROM almacen_operativo._config WHERE id=1').fetchone()
        if not config or config['entorno']!='operativo' or config['origen_sha256']!=revision.ORIGEN_SHA256:
            raise ValueError('No se reconoció el entornos. No se modificó ningún dato.')
        if escritura and not config.get('habilitado'):
            raise ValueError('El almacén está en preparación. Las capturas todavía no están habilitadas.')
        yield cn


def datos_pruebas():
    with conectar() as cn:
        return {t:cn.execute(f'SELECT * FROM almacen_operativo."{t}"').fetchall() for t in revision.TABLAS}


def foto_movimiento(registro):
    with conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_movimiento(%s,%s) AS registro',
                          (revision.identidad(),registro)).fetchone()['registro']


def ejecutar(accion, valores):
    actor=revision.identidad()
    # UUID estable si se repite la misma operación tras un error de red.
    payload=json.dumps([actor,accion,valores],sort_keys=True,ensure_ascii=False)
    key='ctop__almacen_prueba_solicitud_'+accion
    anterior=st.session_state.get(key)
    if not anterior or anterior['payload']!=payload:
        anterior={'payload':payload,'id':str(uuid.uuid4())}
        st.session_state[key]=anterior
    if accion=='registrar' and anterior.get('resultado') is not None:
        return anterior['resultado']
    with conectar(escritura=True) as cn:
        if accion=='registrar':
            args=(actor,anterior['id'],valores['producto'],valores['tipo'],valores['fecha'],
                  valores['cantidad'],valores['nota'],valores['costo'])
            contexto=valores.get('servicio')
            if contexto:
                r=cn.execute('SELECT almacen_operativo.registrar_movimiento_servicio(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) r',args+(contexto['id'],contexto['referencia'])).fetchone()['r']
            else:
                r=cn.execute('SELECT almacen_operativo.registrar_movimiento(%s,%s,%s,%s,%s,%s,%s,%s) r',args).fetchone()['r']
        elif accion=='corregir':
            from psycopg.types.json import Jsonb
            args=(actor,anterior['id'],valores['registro'],Jsonb(valores['esperado']),valores['tipo'],
                  valores['fecha'],valores['cantidad'],valores['nota'],valores['motivo'])
            r=cn.execute('SELECT almacen_operativo.corregir_movimiento(%s,%s,%s,%s,%s,%s,%s,%s,%s) r',args).fetchone()['r']
        else:
            raise ValueError('Acción no disponible.')
    if accion=='registrar':
        anterior['resultado']=r
        st.session_state[key]=anterior
    else:
        st.session_state.pop(key,None)
    return r


def error_seguro(e):
    if isinstance(e,(PermissionError,ValueError)):
        st.error(_fechas_visible(str(e)));return
    primary=getattr(getattr(e,'diag',None),'message_primary','') or ''
    if primary.startswith('CT: '):
        st.error(_fechas_visible(primary[4:]));return
    codigo=getattr(e,'sqlstate','')
    if codigo in ('42P01','3F000','42883'):
        st.error(_fechas_visible('Falta ejecutar 12-preparar-almacen-operativo.sql en Supabase.'))
    elif codigo=='28P01':
        st.error(_fechas_visible('Revisa la contraseña de [almacen_db] en Secrets.'))
    elif codigo in ('40001','40P01'):
        st.error(_fechas_visible('Otro registro se guardó al mismo tiempo. Actualiza y vuelve a intentar.'))
    else:
        st.error(_fechas_visible('No se pudo completar la operación. Revisa la conexión y vuelve a intentar.'))


def saldo(datos,pid):
    return sum((-m['quantity'] if m['type'] in ('Salida','Ajuste -') else m['quantity'])
               for m in datos['movements'] if m['product_id']==pid)


def unidad(p):
    if p['unit']=='ml':return 'L',1000.0
    if p['unit']=='g':return 'kg',1000.0
    return p['unit'],1.0


def nuevo(datos):
    actor=revision.identidad()
    guardado=st.session_state.get('ctop__prueba_movimiento_guardado')
    if guardado and guardado['actor']==actor:
        st.success(_fechas_visible('Este movimiento ya quedó guardado.'))
        st.write(_fechas_visible(guardado['resumen']))
        st.caption(_fechas_visible('Para registrar otro movimiento, inicia una captura nueva con el botón de abajo.'))
        if st.button('Capturar otro movimiento',type='primary'):
            st.session_state.pop('ctop__prueba_movimiento_guardado',None)
            st.session_state.pop('ctop__almacen_prueba_solicitud_registrar',None)
            st.rerun()
        return
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
    productos=sorted([p for p in datos['products'] if p['id'] not in ocultos and p['counted']==1],key=lambda p:revision.orden_nombre(p['name']))
    if not productos:
        st.info(_fechas_visible('No hay insumos activos con conteo inicial.'));return
    catalogo={p['id']:p for p in datos['products']}
    pid=st.selectbox('Insumo',[p['id'] for p in productos],format_func=_fechas_etiqueta(lambda x:catalogo[x]['name']+' · '+catalogo[x]['code']),key='ctop_prueba_producto')
    p=catalogo[pid]
    contexto=st.session_state.get('ctop_servicio_captura')
    if contexto:
        st.info('Servicio vinculado: '+contexto['referencia'])
        if st.button('Quitar vínculo con este servicio'):
            st.session_state.pop('ctop_servicio_captura',None);st.rerun()
    tipo=st.selectbox('Movimiento',['Salida','Devolución'] if contexto else ['Entrada','Salida','Devolución'],key='ctop_prueba_tipo')
    if contexto and tipo=='Devolución':st.caption('Registra solo la cantidad que regresa utilizable y vuelve al inventario. No puede superar lo que salió para este servicio.')
    botella=p['presentation']=='Botella'
    u,factor=unidad(p)
    actual=saldo(datos,pid)
    if botella:
        st.write(_fechas_visible(f"Existencia: **{actual/p['pack']:g} botellas de {p['pack']:g} {p['unit']}**."))
        n=st.number_input('Número de botellas',min_value=1,step=1,value=None if 'ctop_prueba_cantidad_botellas' in st.session_state else 1,key='ctop_prueba_cantidad_botellas')
        q=n*p['pack']
    else:
        st.write(_fechas_visible(f'Existencia: **{actual/factor:g} {u}**.'))
        if tipo=='Entrada' and p['unit'] in ('ml','g'):
            from ct_precios import capturar
            q,costo_envase=capturar(p,'ctop_mov_'+pid)
            n=q/factor
        else:
            n=st.number_input(f'Cantidad ({u})',min_value=0.001,step=0.1,value=None if 'ctop_prueba_cantidad_base' in st.session_state else 1.0,key='ctop_prueba_cantidad_base')
            q=n*factor
    fecha=st.date_input('Fecha',value=datetime.now(ZoneInfo('America/Mexico_City')).date(),key='ctop_prueba_fecha', format="DD/MM/YYYY")
    nota=st.text_input('Motivo o referencia',value=None if 'ctop_prueba_nota' in st.session_state else '',max_chars=500,key='ctop_prueba_nota')
    costo=0.0
    bloqueado=False
    if botella and tipo=='Entrada':
        g=catalogo.get(p['bulk_product_id'])
        if not g or g['presentation']!='Granel' or g['unit']!=p['unit'] or g['id'] in ocultos:
            st.warning(_fechas_visible('La botella necesita un granel activo y compatible.'));bloqueado=True
        else:
            granel=saldo(datos,g['id']);gu,gf=unidad(g)
            st.info(_fechas_visible(f"Se descontarán {q/gf:g} {gu} de {g['name']} y se sumarán {n} botellas. Granel después: {(granel-q)/gf:g} {gu}."))
            bloqueado=granel+0.00001<q
            if bloqueado:st.warning(_fechas_visible('No hay suficiente granel en el saldo.'))
    elif botella and tipo=='Devolución':
        st.info(_fechas_visible(f'Se sumarán {n} botellas. El granel no cambia.'))
    elif tipo=='Salida':
        st.caption(_fechas_visible(f'Existencia después: {(actual-q)/p["pack"]:g} botellas.' if botella else f'Existencia después: {(actual-q)/factor:g} {u}.'))
        bloqueado=actual+0.00001<q
    if tipo=='Entrada' and not botella and p['unit'] in ('ml','g'):
        costo=costo_envase
    elif tipo=='Entrada' and not botella:
        precio=st.number_input(f'Costo por {u} (MXN)',min_value=0.0,value=float(p['cost']*factor),step=1.0,key='ctop_prueba_costo')
        costo=precio/factor
    if st.button('Guardar movimiento',type='primary',disabled=bloqueado or not nota.strip()):
        try:
            resultado=ejecutar('registrar',{'producto':pid,'tipo':tipo,'fecha':fecha.isoformat(),'cantidad':float(n) if botella else q,'nota':nota,'costo':costo,**({'servicio':contexto} if contexto else {})})
        except Exception as e:error_seguro(e)
        else:
            st.session_state['ctop__prueba_movimiento_guardado']={
                'actor':actor,'id':resultado.get('id',''),
                'resumen':f"{p['name']} · {tipo} · {n:g} botellas" if botella else f"{p['name']} · {tipo} · {n:g} {u}"
            }
            st.session_state['ctop__prueba_flash']='Movimiento guardado en Almacén.'
            st.rerun()


def editar(datos):
    productos={p['id']:p for p in datos['products']}
    filas=sorted(datos['movements'],key=lambda m:(m['date'],m['created'],m['id']),reverse=True)
    if not filas:st.info(_fechas_visible('Sin movimientos.'));return
    por_id={m['id']:m for m in filas}
    def etiqueta(mid):
        m=por_id[mid];p=productos[m['product_id']]
        return f"{m['date']} · {p['name']} · {m['type']} · {m['quantity']:g} {p['unit']} · {mid[:8]}"
    mid=st.selectbox('Movimiento que deseas corregir',[m['id'] for m in filas],format_func=_fechas_etiqueta(etiqueta),key='ctop_prueba_editar_id')
    if st.button('Abrir / actualizar edición'):
        try:
            st.session_state['ctop__prueba_edicion']={'id':mid,'foto':foto_movimiento(mid)}
            st.session_state['ctop__prueba_edicion_numero']=st.session_state.get('ctop__prueba_edicion_numero',0)+1
        except Exception as e:error_seguro(e)
    ed=st.session_state.get('ctop__prueba_edicion')
    if not ed or ed['id']!=mid:return
    foto=ed['foto'];ms=foto['movements'];m=next(r for r in ms if r['id']==mid)
    if any(p['inactive'] for p in foto['products']):st.warning(_fechas_visible('No se corrigen insumos ocultos.'));return
    if any(r['id'].startswith('recepcion-') for r in ms):st.warning(_fechas_visible('Esta entrada pertenece a una orden de compra.'));return
    refill=bool(m['transfer_id'])
    if refill:
        incoming=next((r for r in ms if r['type']=='Entrada'),None)
        outgoing=next((r for r in ms if r['type']=='Salida'),None)
        if len(ms)!=2 or not incoming or not outgoing:
            st.warning(_fechas_visible('Este rellenado requiere revisión.'));return
        m=incoming
    p=productos[m['product_id']];botella=p['presentation']=='Botella';u,factor=unidad(p)
    if refill:tipos=['Rellenado']
    elif m['type'] in ('Entrada','Salida','Devolución'):tipos=['Entrada','Salida','Devolución']
    else:tipos=[m['type']]
    suf=str(st.session_state.get('ctop__prueba_edicion_numero',0))
    tipo=st.selectbox('Tipo corregido',tipos,index=0 if refill else tipos.index(m['type']),disabled=len(tipos)==1,key='ctop_prueba_edit_tipo'+suf)
    cantidad=float(m['quantity']/p['pack'] if botella else m['quantity']/factor)
    n=st.number_input('Botellas corregidas' if botella else f'Cantidad corregida ({u})',min_value=0.001,value=cantidad,step=1.0 if botella else 0.1,key='ctop_prueba_edit_qty'+suf)
    fecha=st.date_input('Fecha corregida',value=date.fromisoformat(m['date']),key='ctop_prueba_edit_dia'+suf, format="DD/MM/YYYY")
    nota=st.text_input('Referencia corregida',value='Corrección',max_chars=500,key='ctop_prueba_edit_nota'+suf)
    motivo=st.text_area('Motivo de la corrección',max_chars=500,key='ctop_prueba_edit_motivo'+suf)
    if refill:
        st.info(_fechas_visible('Se corregirán juntos el descuento del granel y la entrada de botellas.'))
    elif botella and tipo=='Entrada' and m['type']!='Entrada':
        st.warning(_fechas_visible('Una entrada nueva de botellas requiere descontar granel. Usa Nuevo movimiento; aquí no se convertirá a una entrada sin pareja.'))
    elif m['type']=='Salida' and tipo=='Devolución':
        st.info(_fechas_visible('La corrección quitará el descuento anterior y sumará la devolución, sin duplicar el registro.'))
    if st.button('Guardar corrección',disabled=not motivo.strip()):
        try:
            ejecutar('corregir',{'registro':mid,'esperado':foto,'tipo':tipo,'fecha':fecha.isoformat(),
                                'cantidad':float(n) if botella else float(n)*factor,'nota':nota,'motivo':motivo})
        except Exception as e:error_seguro(e)
        else:
            st.session_state.pop('ctop__prueba_edicion',None)
            st.session_state['ctop__prueba_flash']='Corrección guardada con historial, en Almacén.'
            st.rerun()
    correcciones=[]
    for r in datos['movement_corrections']:
        try:
            if any(x['id']==mid for x in json.loads(r['before_json'])):
                correcciones.append({'Fecha':r['created'],'Usuario':r['actor_label'],'Motivo':r['reason']})
        except (TypeError,ValueError,KeyError):pass
    if correcciones:
        with st.expander('Historial de correcciones de este movimiento'):
            revision.tabla(correcciones)


def mostrar(servicios_del_dia=None):
    try:revision.identidad()
    except PermissionError as e:st.error(_fechas_visible(str(e)));return
    if st.query_params.get('producto'):
        from urllib.parse import urlencode
        st.session_state['ctop__qr_enlace']='https://cleantox-servicios.streamlit.app/?'+urlencode({'producto':st.query_params['producto'],'porcion':st.query_params.get('porcion','0')})
        pass
        for k in ('producto','porcion'):st.query_params.pop(k,None)
    st.title('Almacén')
    try:
        with conectar() as cn:
            habilitado=bool(cn.execute('SELECT habilitado FROM almacen_operativo._config WHERE id=1').fetchone()['habilitado'])
    except Exception as e:error_seguro(e);return
    if not habilitado:st.info('Revisión de datos reales. Las capturas están deshabilitadas hasta terminar el traslado.')
    if st.session_state.get('ctop__prueba_flash'):
        st.success(_fechas_visible(st.session_state.pop('ctop__prueba_flash')))
    try:
        with st.spinner('Leyendo datos…'):datos=datos_pruebas()
    except Exception as e:error_seguro(e);return
    import ct_qr as almacen_qr
    almacen_qr.preparar_navegacion(datos)
    acciones=['Nuevo movimiento','Editar movimiento','Conteo físico','Compras','Servicios: salidas y regresos','Planeación mensual','Mantenimiento y revisiones','Bitácoras diarias','Resumen y reportes','Lector QR y etiquetas','Importar catálogos','Existencias','Editar catálogos','Altas de catálogos','Ocultar / reactivar']
    if not habilitado:acciones=['Existencias','Resumen y reportes','Lector QR y etiquetas']
    if st.session_state.get('ctop_prueba_accion') not in acciones:st.session_state['ctop_prueba_accion']=acciones[0]
    accion=st.selectbox('Acción',acciones,key='ctop_prueba_accion')
    if accion=='Nuevo movimiento':nuevo(datos)
    elif accion=='Editar movimiento':editar(datos)
    elif accion=='Conteo físico':
        import ct_conteos as almacen_conteos
        almacen_conteos.mostrar(datos)
    elif accion=='Compras':
        import ct_compras as almacen_compras
        almacen_compras.mostrar(datos)
    elif accion=='Servicios: salidas y regresos':
        import ct_servicios
        ct_servicios.seleccionar_servicio(servicios_del_dia)
    elif accion=='Planeación mensual':
        import ct_planeacion as almacen_planeacion
        almacen_planeacion.mostrar(datos)
    elif accion=='Mantenimiento y revisiones':
        import ct_mantenimiento as almacen_mantenimiento
        almacen_mantenimiento.mostrar(datos)
    elif accion=='Bitácoras diarias':
        import ct_bitacoras as almacen_bitacoras
        almacen_bitacoras.mostrar(datos)
    elif accion=='Resumen y reportes':
        import ct_reportes as almacen_reportes
        almacen_reportes.mostrar(datos)
    elif accion=='Lector QR y etiquetas':
        almacen_qr.mostrar(datos,permitir_capturas=habilitado)
    elif accion=='Importar catálogos':
        import ct_importacion as almacen_importacion
        almacen_importacion.mostrar(datos)
    elif accion=='Editar catálogos':
        import ct_catalogos as almacen_catalogos
        almacen_catalogos.mostrar(datos)
    elif accion in ('Altas de catálogos','Ocultar / reactivar'):
        import ct_altas as almacen_altas
        if accion=='Altas de catálogos':almacen_altas.alta(datos)
        else:almacen_altas.estado(datos)
    else:revision.tabla(revision.existencias(datos))
