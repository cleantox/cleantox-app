"""Planeación mensual y reposición, sin cambios automáticos en existencias."""
from formato_fechas import visible as _fechas_visible, etiqueta as _fechas_etiqueta
from datetime import date,datetime
from decimal import Decimal,ROUND_HALF_UP,ROUND_CEILING
from zoneinfo import ZoneInfo
import csv
import io
import json
import uuid
import streamlit as st
import ct_revision as revision
import ct_almacen as pruebas


def dec(n):return Decimal(str(n))


def activos(datos):
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
    return sorted([p for p in datos['products'] if p['id'] not in ocultos],key=lambda p:revision.orden_nombre(p['name']))


def consumo(p,productos,movimientos,hoy):
    """Últimos tres meses cerrados con historial desde el primer día; regla original."""
    dia=date.fromisoformat(hoy) if isinstance(hoy,str) else hoy
    ids={p['id']}
    if p['presentation']=='Granel':ids.update(x['id'] for x in productos if x['bulk_product_id']==p['id'])
    filas=[m for m in movimientos if m['product_id'] in ids and m['date']<=dia.isoformat()]
    primero=min((m['date'] for m in filas),default=None)
    periodos=[]
    if primero:
        for offset in (3,2,1):
            yy,mm=divmod(dia.year*12+dia.month-1-offset,12)
            mes=f'{yy:04d}-{mm+1:02d}'
            if primero>mes+'-01':continue
            neto=sum((dec(m['quantity']) if m['type']=='Salida' else -dec(m['quantity']) if m['type']=='Devolución' else Decimal(0)
                      for m in filas if not m['transfer_id'] and m['date'].startswith(mes)),Decimal(0))
            periodos.append({'mes':mes,'consumo':max(Decimal(0),neto)})
    promedio=(sum((r['consumo'] for r in periodos),Decimal(0))/len(periodos)).quantize(Decimal('0.001'),rounding=ROUND_HALF_UP) if periodos else Decimal(0)
    return {'meses':len(periodos),'cantidad':promedio,'desde':periodos[0]['mes'] if periodos else '',
            'hasta':periodos[-1]['mes'] if periodos else '', 'detalle':periodos}


def calculo(plan):
    q=dec(plan['used'])+dec(plan['reserve_used']);pack=dec(plan['pack'])
    if pack<=0:raise ValueError('El contenido por envase debe ser mayor a cero.')
    envases=int((q/pack).to_integral_value(rounding=ROUND_CEILING))
    pedido=dec(envases)*pack
    return {'cantidad':q,'envases':envases,'pedido':pedido,
            'costo':(pedido*dec(plan['unit_cost'])).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP),
            'estado':'Urgente' if dec(plan['need'])-dec(plan['used'])<dec(plan['minimum']) else 'Suficiente'}


def tabla_mes(datos,mes):
    plans={r['product_id']:r for r in datos['monthly_plans'] if r['month']==mes}
    filas=[]
    for p in activos(datos):
        r=plans.get(p['id']);u,f=pruebas.unidad(p);fd=dec(f)
        fila={'Identificador':p['code'],'Insumo':p['name'],'Proveedor':p['supplier'],
              'Destino':'Rellenado interno' if p['presentation']=='Botella' else 'Compra',
              'Unidad':u,'Contenido por envase':float(dec(r['pack'] if r else p['pack'])/fd),
              'Costo por unidad MXN':float(dec(r['unit_cost'] if r else p['cost'])*fd),
              'Costo por envase MXN':float(dec(r['unit_cost'] if r else p['cost'])*dec(r['pack'] if r else p['pack'])),
              'Necesidad del mes':float(dec(r['need'])/fd) if r else None,
              'Uso del mes':float(dec(r['used'])/fd) if r else None,
              'Mínimo':float(dec(r['minimum'] if r else p['minimum'])/fd),
              'Uso stock adicional':float(dec(r['reserve_used'])/fd) if r else None,
              'Estado':'Sin captura','Cantidad a reponer':None,'Envases completos':None,'Cantidad redondeada':None,
              'Costo estimado MXN':None,'Observaciones':r['note'] if r else ''}
        if r:
            c=calculo(r);fila.update({'Estado':c['estado'],'Cantidad a reponer':float(c['cantidad']/fd),
              'Envases completos':c['envases'],'Cantidad redondeada':float(c['pedido']/fd),'Costo estimado MXN':float(c['costo'])})
        filas.append(fila)
    return filas


def csv_seguro(filas):
    salida=io.StringIO(newline='')
    def celda(v):
        v=_fechas_visible(v)
        if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):return "'"+v
        return v
    if filas:
        w=csv.writer(salida);w.writerow(filas[0].keys())
        for r in filas:w.writerow([celda(x) for x in r.values()])
    return salida.getvalue().encode('utf-8-sig')


def foto(pid,mes):
    with pruebas.conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_plan(%s,%s,%s) r',(revision.identidad(),pid,mes)).fetchone()['r']


def guardar(valores):
    actor=revision.identidad();payload=json.dumps([actor,valores],sort_keys=True,ensure_ascii=False)
    req=st.session_state.get('ctop__plan_solicitud')
    if not req or req['payload']!=payload:
        req={'id':str(uuid.uuid4()),'payload':payload};st.session_state['ctop__plan_solicitud']=req
    if 'resultado' in req:return req['resultado']
    from psycopg.types.json import Jsonb
    with pruebas.conectar(escritura=True) as cn:
        r=cn.execute('SELECT almacen_operativo.guardar_plan(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) r',
            (actor,req['id'],valores['producto'],valores['mes'],Jsonb(valores['esperado']),valores['necesidad'],
             valores['usado'],valores['reserva'],valores['nota'],valores['motivo'])).fetchone()['r']
    req['resultado']=r;st.session_state['ctop__plan_solicitud']=req
    return r


def error(e):
    if getattr(e,'sqlstate','') in ('42P01','3F000','42883'):
        st.error(_fechas_visible('Falta ejecutar 12-preparar-almacen-operativo.sql en Supabase.'))
    else:pruebas.error_seguro(e)


def resumen(datos,mes):
    filas=tabla_mes(datos,mes)
    revision.tabla(filas)
    st.download_button('Descargar plan mensual (CSV)',data=csv_seguro(filas),file_name='cleantox-plan-almacen-'+mes+'.csv',mime='text/csv')
    st.caption(_fechas_visible('Estado urgente si necesidad del mes − uso del mes es menor que el mínimo. Reposición = uso del mes + uso de stock adicional. Pedido redondeado hacia arriba a envases completos.'))
    st.info(_fechas_visible('Las botellas son rellenado interno. No sumes su costo al del granel para estimar compras; solo el granel y las herramientas generan órdenes de compra.'))
    opciones=activos(datos);porid={p['id']:p for p in opciones}
    planes={r['product_id']:r for r in datos['monthly_plans'] if r['month']==mes}
    elegibles=[p['id'] for p in opciones if p['presentation']!='Botella' and p['counted']==1 and p['id'] in planes and calculo(planes[p['id']])['envases']>0]
    if elegibles:
        pid=st.selectbox('Insumo del plan para preparar una compra',elegibles,format_func=_fechas_etiqueta(lambda x:porid[x]['name']+' · '+porid[x]['code']),key='ctop_plan_a_compra')
        if st.button('Preparar borrador desde este plan'):
            p=porid[pid];r=planes[pid];c=calculo(r)
            st.session_state['ctop__compra_precarga']={'actor':revision.identidad(),'producto':pid,'cantidad':float(c['pedido']),
                'costo':r['unit_cost'],'proveedor':p['supplier'],'nota':'Planeación '+mes}
            st.success(_fechas_visible('Propuesta lista. En Acción selecciona Compras → Nueva orden; revisa cantidades y proveedor antes de crearla.'))
            st.caption(_fechas_visible('Este botón solo prepara el formulario. No crea una orden ni cambia existencias.'))


def capturar(datos,mes):
    actor=revision.identidad();guardado=st.session_state.get('ctop__plan_guardado')
    if guardado and guardado['actor']==actor and guardado['mes']==mes:
        st.success(_fechas_visible('Este plan mensual ya quedó guardado.'))
        st.write(_fechas_visible(guardado['nombre']+' · '+mes))
        if st.button('Capturar / editar otro plan',type='primary'):
            for k in ('ctop__plan_guardado','ctop__plan_edicion','ctop__plan_solicitud'):st.session_state.pop(k,None)
            st.rerun()
        return
    ps=activos(datos);porid={p['id']:p for p in ps}
    if not ps:st.info(_fechas_visible('No hay insumos activos.'));return
    pid=st.selectbox('Insumo del plan',[p['id'] for p in ps],format_func=_fechas_etiqueta(lambda x:porid[x]['name']+' · '+porid[x]['code']),key='ctop_plan_producto')
    if st.button('Abrir / actualizar captura mensual'):
        try:
            st.session_state['ctop__plan_edicion']={'actor':actor,'producto':pid,'mes':mes,'foto':foto(pid,mes),'version':str(uuid.uuid4())}
            st.session_state.pop('ctop__plan_solicitud',None)
        except Exception as e:error(e)
    ed=st.session_state.get('ctop__plan_edicion')
    if not ed or ed['actor']!=actor or ed['producto']!=pid or ed['mes']!=mes:return
    snap=ed['foto'];p=snap['product'];r=snap['plan'];suf=ed['version'];u,f=pruebas.unidad(p)
    if p['presentation']=='Botella':st.info(_fechas_visible('Esta captura planea el rellenado interno de botellas; no permite comprarlas al proveedor.'))
    if r:st.caption(_fechas_visible('Esta captura ya existe. Guardar conservará el valor anterior en el historial y tomará el costo, contenido por envase y mínimo actuales de la ficha.'))
    need=st.number_input(f'Necesidad del mes ({u})',min_value=0.0,value=float(r['need']/f) if r else 0.0,step=0.1,key='ctop_plan_need'+suf)
    used=st.number_input(f'Uso del mes ({u})',min_value=0.0,value=float(r['used']/f) if r else 0.0,step=0.1,key='ctop_plan_used'+suf)
    reserve=st.number_input(f'Uso de stock adicional ({u})',min_value=0.0,value=float(r['reserve_used']/f) if r else 0.0,step=0.1,key='ctop_plan_reserve'+suf)
    nota=st.text_area('Observaciones del plan',value=r['note'] if r else '',max_chars=500,key='ctop_plan_nota'+suf)
    motivo=st.text_area('Motivo de la captura o edición',max_chars=500,key='ctop_plan_motivo'+suf)
    propuesto={'need':float(dec(need)*dec(f)),'used':float(dec(used)*dec(f)),'reserve_used':float(dec(reserve)*dec(f)),
               'pack':p['pack'],'unit_cost':p['cost'],'minimum':p['minimum']}
    try:c=calculo(propuesto)
    except ValueError as e:st.error(_fechas_visible(str(e)));return
    st.info(_fechas_visible(f"{c['estado']} · Reponer: {c['cantidad']/dec(f):g} {u} · {c['envases']} envases completos · Pedido: {c['pedido']/dec(f):g} {u} · Costo estimado: ${c['costo']:,.2f} MXN."))
    st.caption(_fechas_visible('El uso capturado es para planeación; no registra salidas de inventario.'))
    if st.button('Guardar plan',type='primary',disabled=not motivo.strip()):
        try:guardar({'producto':pid,'mes':mes,'esperado':snap,'necesidad':propuesto['need'],'usado':propuesto['used'],
                     'reserva':propuesto['reserve_used'],'nota':nota,'motivo':motivo})
        except Exception as e:error(e)
        else:
            st.session_state['ctop__plan_guardado']={'actor':actor,'mes':mes,'nombre':p['name']}
            st.session_state.pop('ctop__plan_edicion',None);st.rerun()
    with st.expander('Historial de este plan mensual'):
        try:
            with pruebas.conectar() as cn:
                filas=cn.execute('SELECT creado AS "Fecha",actor AS "Usuario",motivo AS "Motivo",antes,despues FROM almacen_operativo._plan_ediciones WHERE producto=%s AND mes=%s ORDER BY creado DESC,id',(pid,mes)).fetchall()
            detalle=[]
            for row in filas:
                old=row['antes'].get('plan');new=row['despues']['plan']
                detalle.append({'Fecha':row['Fecha'],'Usuario':row['Usuario'],'Motivo':row['Motivo'],
                   'Necesidad anterior':old['need']/f if old else None,'Necesidad nueva':new['need']/f,
                   'Uso anterior':old['used']/f if old else None,'Uso nuevo':new['used']/f,
                   'Stock adicional anterior':old['reserve_used']/f if old else None,'Stock adicional nuevo':new['reserve_used']/f,
                   'Mínimo anterior':old['minimum']/f if old else None,'Mínimo nuevo':new['minimum']/f,
                   'Contenido anterior':old['pack']/f if old else None,'Contenido nuevo':new['pack']/f,
                   'Costo unitario anterior MXN':old['unit_cost']*f if old else None,'Costo unitario nuevo MXN':new['unit_cost']*f,
                   'Observaciones anteriores':old['note'] if old else '', 'Observaciones nuevas':new['note']})
            if detalle:revision.tabla(detalle);st.caption(_fechas_visible(f'Cantidades en {u}.'))
            else:st.caption(_fechas_visible('Todavía no hay capturas de este mes.'))
        except Exception as e:error(e)


def reposicion(datos):
    hoy=datetime.now(ZoneInfo('America/Mexico_City')).date();filas=[]
    for p in activos(datos):
        u,f=pruebas.unidad(p);fd=dec(f)
        saldo=dec(pruebas.saldo(datos,p['id']));estimado=consumo(p,datos['products'],datos['movements'],hoy)
        valido=p['counted']==1;reponer=valido and saldo<=dec(p['minimum'])
        objetivo=dec(p['target']);pack=dec(p['pack'])
        n=int((max(Decimal(0),objetivo-saldo)/pack).to_integral_value(rounding=ROUND_CEILING)) if reponer and pack>0 else 0
        filas.append({'Identificador':p['code'],'Insumo':p['name'],'Destino':'Rellenado interno' if p['presentation']=='Botella' else 'Compra',
              'Unidad':u,'Existencia':float(saldo/fd) if valido else None,'Mínimo':float(dec(p['minimum'])/fd),'Objetivo mensual':float(objetivo/fd),
              'Estado':'Pendiente de conteo' if not valido else 'Reponer' if reponer else 'Suficiente',
              'Envases sugeridos':n if valido else None,'Meses completos':estimado['meses'],
              'Consumo promedio mensual':float(estimado['cantidad']/fd) if estimado['meses'] else None,
              'Periodo de consumo':estimado['desde']+' a '+estimado['hasta'] if estimado['meses'] else 'Sin historial suficiente'})
    revision.tabla(filas)
    st.download_button('Descargar reposición (CSV)',data=csv_seguro(filas),file_name='cleantox-reposicion-almacen.csv',mime='text/csv')
    st.caption(_fechas_visible('Reposición por saldo: si existencia ≤ mínimo, redondea los envases necesarios para llegar al objetivo mensual de la ficha. Este cálculo es independiente del plan mensual capturado.'))
    st.caption(_fechas_visible('Promedio histórico: hasta tres meses calendario cerrados con historial desde el primer día. Salidas menos devoluciones, con mínimo cero por mes. Excluye rellenados internos, entradas y ajustes. Para granel incluye el consumo de sus botellas asociadas, incluso si ahora están ocultas.'))
    st.info(_fechas_visible('Si no hay meses completos, no se estima consumo. Para cambiar el objetivo mensual usa Editar catálogos y revisa la sugerencia antes de guardar.'))


def mostrar(datos):
    revision.identidad();st.subheader('Planeación mensual')
    st.caption(_fechas_visible('Planear no cambia existencias. Las compras se revisan y autorizan por separado.'))
    modo=st.radio('Planeación',['Resumen mensual','Capturar / editar','Reposición y consumo'],horizontal=True,key='ctop_plan_modo')
    if modo=='Reposición y consumo':reposicion(datos);return
    dia=st.date_input('Mes de planeación (elige cualquier día del mes)',value=datetime.now(ZoneInfo('America/Mexico_City')).date(),min_value=date(1900,1,1),max_value=date(2100,12,31),key='ctop_plan_fecha', format="DD/MM/YYYY")
    mes=dia.strftime('%Y-%m');st.write(_fechas_visible('**Mes: '+mes+'**'))
    if modo=='Resumen mensual':resumen(datos,mes)
    else:capturar(datos,mes)
