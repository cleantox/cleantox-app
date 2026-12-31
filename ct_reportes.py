"""Resumen, reportes y exportaciones. Todas las operaciones son de solo lectura."""
from collections import defaultdict
from datetime import date,datetime
from decimal import Decimal
import io
import json
import re
import zipfile
from zoneinfo import ZoneInfo
import streamlit as st
import ct_revision as revision
import ct_almacen as pruebas
from ct_planeacion import csv_seguro
from formato_fechas import visible

D=lambda v:Decimal(str(v or 0))

def hoy():return datetime.now(ZoneInfo('America/Mexico_City')).date()

def signo(m):return -D(m['quantity']) if m['type'] in ('Salida','Ajuste -') else D(m['quantity'])

def saldos(datos):
    r=defaultdict(Decimal)
    for m in datos['movements']:r[m['product_id']]+=signo(m)
    return r

def activos(datos):
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
    return sorted([p for p in datos['products'] if p['id'] not in ocultos],key=lambda p:revision.orden_nombre(p['name']))

def mensual(datos,mes):
    if not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])',mes):raise ValueError('Selecciona un mes válido.')
    date.fromisoformat(mes+'-01')
    porid=defaultdict(list)
    for m in datos['movements']:porid[m['product_id']].append(m)
    filas=[]
    for p in sorted(datos['products'],key=lambda p:revision.orden_nombre(p['name'])):
        ms=porid[p['id']];periodo=[m for m in ms if m['date'].startswith(mes)]
        anterior=sum((signo(m) for m in ms if m['date']<mes+'-01'),Decimal(0))
        def total(tipo,transferencia=False):return sum((D(m['quantity']) for m in periodo if m['type']==tipo and bool(m.get('transfer_id'))==transferencia),Decimal(0))
        fila={'Identificador':p['code'],'Producto':p['name'],'Unidad':p['unit'],'Saldo anterior':anterior,
            'Inicial registrado':total('Inicial'),'Entradas':total('Entrada'),'Salidas':total('Salida'),
            'Devoluciones':total('Devolución'),'Ajustes netos':total('Ajuste +')-total('Ajuste -'),
            'Rellenado entrada':total('Entrada',True),'Rellenado salida':total('Salida',True),
            'Consumo neto':total('Salida')-total('Devolución'),
            'Saldo final':anterior+sum((signo(m) for m in periodo),Decimal(0)),
            'Compras MXN':sum((D(m['quantity'])*D(m['cost']) for m in periodo if not m.get('transfer_id') and m['type']=='Entrada'),Decimal(0))}
        filas.append({k:float(v) if isinstance(v,Decimal) else v for k,v in fila.items()})
    return filas

def movimientos(datos,desde=None,hasta=None,busqueda='',pid=''):
    if desde and hasta and desde>hasta:raise ValueError('La fecha inicial no puede ser posterior a la final.')
    ps={p['id']:p for p in datos['products']};filas=[];texto=busqueda.strip().casefold()
    for m in sorted(datos['movements'],key=lambda m:(m['date'],m['created'],m['id']),reverse=True):
        p=ps[m['product_id']]
        if (desde and m['date']<desde) or (hasta and m['date']>hasta) or (pid and m['product_id']!=pid):continue
        if texto and texto not in ' '.join(str(v) for v in [p['name'],p['code'],p['brand'],m['type'],m['note']]).casefold():continue
        tipo=('Rellenado · entrada' if m['type']=='Entrada' else 'Rellenado · salida') if m.get('transfer_id') else m['type']
        filas.append({'Fecha':m['date'],'Producto':p['name'],'Identificador':p['code'],'Tipo':tipo,'Cantidad':m['quantity'],
            'Unidad':p['unit'],'Costo unitario MXN':m['cost'],'Referencia':m['note'],'Revisión':m['revision'],'Registro':m['id']})
    return filas

def excel(filas,hoja='Datos'):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill
    from openpyxl.utils import get_column_letter
    wb=Workbook();ws=wb.active;ws.title=hoja
    if filas:
        ws.append(list(filas[0]))
        for r in filas:
            ws.append([visible(v) if isinstance(v,(str,date)) else v for v in r.values()])
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value,str):c.data_type='s' # Nunca ejecutar fórmulas aportadas por un texto.
        for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='548329')
        ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
        for i in range(1,len(filas[0])+1):ws.column_dimensions[get_column_letter(i)].width=24
    salida=io.BytesIO();wb.save(salida);return salida.getvalue()

def descargas(filas,nombre,hoja='Datos'):
    if not filas:return
    st.download_button('Descargar CSV',data=csv_seguro(filas),file_name=nombre+'.csv',mime='text/csv',key=nombre+'csv')
    st.download_button('Descargar Excel',data=excel(filas,hoja),file_name=nombre+'.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',key=nombre+'xlsx')
    st.caption('Archivos de consulta del almacén operativo.')

def resumen(datos):
    ps=activos(datos);stocks=saldos(datos);mes=hoy().strftime('%Y-%m')
    bajos=[p for p in ps if p['counted'] and stocks[p['id']]<=D(p['minimum'])]
    valor=sum((stocks[p['id']]*D(p['cost']) for p in ps),Decimal(0))
    cols=st.columns(4)
    for c,label,v in zip(cols,['Insumos activos','Por reponer','Valor estimado MXN','Movimientos del mes'],[len(ps),len(bajos),f'${valor:,.2f}',sum(m['date'].startswith(mes) for m in datos['movements'])]):c.metric(label,v)
    st.caption('Valor estimado = existencias × costo de referencia; no es una valuación contable. Las alertas consideran mínimo y conteo inicial.')
    st.subheader('Insumos por reponer')
    revision.tabla([{'Identificador':p['code'],'Insumo':p['name'],'Existencia':float(stocks[p['id']]),'Mínimo':p['minimum'],'Unidad':p['unit']} for p in bajos])
    st.subheader('Granel y botellas')
    grupos=[]
    for p in ps:
        if p['presentation']!='Granel':continue
        botellas=[b for b in ps if b['bulk_product_id']==p['id'] and b['presentation']=='Botella'];factor=1000 if p['unit'] in ('ml','g') else 1
        total=stocks[p['id']]+sum((stocks[b['id']] for b in botellas),Decimal(0))
        grupos.append({'Granel':p['name'],'Identificador':p['code'],'Cantidad granel':float(stocks[p['id']]/factor),
         'Cantidad en botellas':float((total-stocks[p['id']])/factor),'Total combinado':float(total/factor),'Unidad':{'ml':'L','g':'kg'}.get(p['unit'],p['unit'])})
    revision.tabla(grupos)
    st.subheader('Últimos movimientos');revision.tabla(movimientos(datos)[:10])

def catalogos(datos):
    grupo=st.selectbox('Catálogo para consultar / exportar',['Insumos','Máquinas','Accesorios','Vehículos'],key='ctop_rep_catalogo')
    incluir=st.checkbox('Incluir fichas ocultas',key='ctop_rep_ocultas')
    if grupo=='Insumos':
        categoria=st.selectbox('Categoría del catálogo',['Todas','Líquidos','Herramientas'],key='ctop_rep_categoria')
        filas=revision.existencias(datos)
        filas=[f for f in filas if (incluir or not f['Oculto']) and (categoria=='Todas' or f['Categoría']==categoria)]
    else:
        tipo={'Máquinas':'Máquina','Accesorios':'Accesorio','Vehículos':'Camioneta'}[grupo]
        ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='asset' and s['inactive']}
        porid={a['id']:a for a in datos['assets']};filas=[]
        for a in sorted(datos['assets'],key=lambda a:revision.orden_nombre(a['name'])):
            if a['kind']!=tipo or (not incluir and a['id'] in ocultos):continue
            f={'Identificador':a['code'],'Nombre':a['name'],'Marca':a['brand'],'Modelo':a['model'],'Fecha compra':a['purchase_date'],
              'Número de serie':a['serial'],'Estado inicial':a['initial_state'],'Observaciones':a['initial_note'],'Estante':a['shelf'],'Oculto':a['id'] in ocultos,'Registro':a['id']}
            if tipo=='Camioneta':f.update({'Submarca':a['subbrand'],'Tenencia':a['tax_status'],'Próxima verificación':a['verification_month'],'Estado verificación':a['verification_status'],'Último mantenimiento':a['last_service'],'Próximo mantenimiento':a['next_service']})
            if tipo=='Accesorio':
                try:ids=json.loads(a['machine_ids'])
                except (TypeError,ValueError):ids=[]
                ids=ids or ([a['machine_id']] if a['machine_id'] else [])
                f.update({'Cantidad total':a['quantity'],'Por arreglar':a['repair_quantity'],'Disponibles':a['quantity']-a['repair_quantity'],
                    'Máquinas asociadas':', '.join(porid[i]['name']+' · '+porid[i]['code'] if i in porid else i for i in ids)})
            filas.append(f)
    revision.tabla(filas);descargas(filas,'cleantox-'+grupo.lower()+'-almacen','Catálogo')

def respaldo():
    actor=revision.identidad()
    if revision.permiso(actor)!='administrador':raise PermissionError('Solo el administrador puede descargar el respaldo completo.')
    from psycopg import sql
    with pruebas.conectar() as cn:
        tablas=cn.execute("SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='almacen_operativo' ORDER BY tablename").fetchall()
        datos={r['tablename']:cn.execute(sql.SQL('SELECT * FROM {}.{}').format(sql.Identifier('almacen_operativo'),sql.Identifier(r['tablename']))).fetchall() for r in tablas}
    contenido={'formato':'cleantox-tablas-v1','entorno':'operativo','creado':datetime.now(ZoneInfo('America/Mexico_City')).isoformat(),
        'conteos':{t:len(rs) for t,rs in datos.items()},'tablas':datos}
    salida=io.BytesIO()
    with zipfile.ZipFile(salida,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('cleantox-respaldo-almacen.json',json.dumps(contenido,ensure_ascii=False,default=str))
    return salida.getvalue(),contenido['conteos']

def mostrar(datos):
    st.subheader('Resumen y reportes')
    modo=st.radio('Consultar reporte',['Resumen','Movimientos','Reporte mensual','Catálogos / exportaciones','Respaldo completo'],horizontal=True,key='ctop_rep_modo')
    if modo=='Resumen':resumen(datos)
    elif modo=='Movimientos':
        desde=st.date_input('Desde',value=None,format='DD/MM/YYYY',key='ctop_rep_desde');hasta=st.date_input('Hasta',value=None,format='DD/MM/YYYY',key='ctop_rep_hasta')
        texto=st.text_input('Buscar producto, identificador o referencia',key='ctop_rep_buscar')
        try:filas=movimientos(datos,desde.isoformat() if desde else None,hasta.isoformat() if hasta else None,texto)
        except ValueError as e:st.warning(str(e));return
        revision.tabla(filas);descargas(filas,'cleantox-movimientos-almacen','Movimientos')
    elif modo=='Reporte mensual':
        dia=st.date_input('Mes del reporte (elige cualquier día)',value=hoy(),format='DD/MM/YYYY',key='ctop_rep_mes');mes=dia.strftime('%Y-%m')
        st.caption('Mes: '+dia.strftime('%m/%Y'));filas=mensual(datos,mes)
        st.caption('Cantidades en unidad base (ml, g o piezas). Los rellenados se separan del consumo y de las compras. Incluye insumos ocultos para conservar el histórico.')
        st.metric('Compras del mes MXN',f"${sum(D(r['Compras MXN']) for r in filas):,.2f}")
        revision.tabla(filas);descargas(filas,'cleantox-reporte-almacen-'+mes,'Reporte mensual')
    elif modo=='Catálogos / exportaciones':catalogos(datos)
    else:
        if revision.permiso(revision.identidad())!='administrador':st.info('Solo el administrador puede descargar el respaldo completo.');return
        st.info('Descarga las tablas completas del almacén operativo, incluidas fotos, usuarios históricos, bitácoras y auditorías. Conserva este archivo de forma privada. Corresponde al almacén integrado en Servicios.')
        if st.button('Preparar respaldo'):
            try:archivo,conteos=respaldo()
            except Exception as e:pruebas.error_seguro(e)
            else:st.session_state['ctop__rep_respaldo']={'actor':revision.identidad(),'archivo':archivo,'conteos':conteos}
        r=st.session_state.get('ctop__rep_respaldo')
        if r and r['actor']==revision.identidad():
            revision.tabla([{'Tabla':k,'Registros':v} for k,v in r['conteos'].items()])
            st.download_button('Descargar respaldo completo',data=r['archivo'],file_name='cleantox-respaldo-almacen.zip',mime='application/zip')
