"""Importación privada y atómica de catálogos; nunca elimina filas omitidas."""
import csv
from datetime import date,datetime
from decimal import Decimal,InvalidOperation
import hashlib
import io
import json
import re
import unicodedata
import uuid
import zipfile
from zoneinfo import ZoneInfo
import streamlit as st
import ct_almacen as pruebas
import ct_revision as revision
from formato_fechas import visible

PRODUCTO=['identificador','nombre','marca','proveedor','unidad','categoria','minimo','existencia_mensual','contenido_envase','costo_envase','ubicacion','existencia_inicial','presentacion','identificador_granel']
HERRAMIENTAS=['identificador','nombre','marca','proveedor','unidad','costo_por_unidad','ubicacion','existencia_inicial','minimo','existencia_mensual']
BASE_ASSET={'identificador':'code','nombre':'name','marca':'brand','fecha_compra':'purchase_date','numero_serie':'serial','estado_inicial':'initial_state','observaciones':'initial_note','modelo':'model'}
VEHICULO={'submarca':'subbrand','tenencia':'tax_status','proxima_verificacion':'verification_month','estado_verificacion':'verification_status','ultimo_mantenimiento':'last_service','proximo_mantenimiento':'next_service'}
ACCESORIO={'identificador':'code','nombre':'name','marca':'brand','estante':'shelf','maquina_asociada':'machine_name','cantidad_total':'quantity','por_arreglar':'repair_quantity','observaciones':'initial_note'}
CALCULADOS={'costo_por_unidad_captura_calculado','unidad_control_calculada','costo_por_unidad_control_calculado'}
ESTADOS=['Por verificar','Funciona','Funciona con fallas','No funciona']

def clave(v):return unicodedata.normalize('NFC',str(v or '')).strip().lower()

def texto(v,maximo=100):
    s=str(v if v is not None else '').strip()
    if len(s)>maximo:raise ValueError(f'Texto de más de {maximo} caracteres.')
    return s

def numero(v,label,default=None,entero=False):
    if v is None or (isinstance(v,str) and not v.strip()):
        if default is None:raise ValueError(label+': falta el número.')
        return Decimal(default)
    if isinstance(v,bool) or (isinstance(v,str) and not re.fullmatch(r'\d+(?:\.\d+)?',v.strip())):raise ValueError(label+': usa números sin moneda ni separadores de miles, con punto decimal.')
    try:n=Decimal(str(v))
    except InvalidOperation:raise ValueError(label+': número inválido.') from None
    if not n.is_finite() or n<0 or n>Decimal('1e9') or (entero and n!=n.to_integral_value()):raise ValueError(label+': número fuera de rango o no entero.')
    return n

def unidad(v):
    k=clave(v);aliases={'l':('ml',1000),'litro':('ml',1000),'litros':('ml',1000),'ml':('ml',1),'mililitro':('ml',1),'mililitros':('ml',1),
       'kg':('g',1000),'kilogramo':('g',1000),'kilogramos':('g',1000),'g':('g',1),'gr':('g',1),'gramo':('g',1),'gramos':('g',1),
       'pza':('pieza',1),'pieza':('pieza',1),'piezas':('pieza',1),'par':('par',1),'paquete':('paquete',1),'rollo':('rollo',1),'bolsa':('bolsa',1)}
    if k not in aliases:raise ValueError('Unidad no válida.')
    return aliases[k]

def fecha_iso(v):
    if isinstance(v,(date,datetime)):return v.date().isoformat() if isinstance(v,datetime) else v.isoformat()
    s=texto(v)
    if not s:return ''
    try:
        if re.fullmatch(r'\d{2}/\d{2}/\d{4}',s):return datetime.strptime(s,'%d/%m/%Y').date().isoformat()
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):return date.fromisoformat(s).isoformat()
    except ValueError:pass
    raise ValueError('Fecha inválida; usa DD/MM/AAAA o AAAA-MM-DD.')

def columnas_asset(clase):return ACCESORIO if clase=='Accesorio' else {**BASE_ASSET,**(VEHICULO if clase=='Camioneta' else {'estante':'shelf'})}

def leer_archivo(contenido,nombre,clase):
    if len(contenido)>2*1024*1024:raise ValueError('Archivo de hasta 2 MB.')
    if nombre.lower().endswith('.csv'):
        try:s=contenido.decode('utf-8-sig')
        except UnicodeDecodeError:raise ValueError('Guarda el CSV con codificación UTF-8.') from None
        # Detectar separador exclusivamente en el encabezado, fuera de comillas.
        primera=s.splitlines()[0] if s else '';sin_comillas=re.sub(r'"(?:[^"]|"")*"','',primera);sep=';' if sin_comillas.count(';')>sin_comillas.count(',') else ','
        try:grid=list(csv.reader(io.StringIO(s),delimiter=sep,strict=True))
        except csv.Error:raise ValueError('El CSV contiene comillas o filas inválidas.') from None
    elif nombre.lower().endswith('.xlsx'):
        from openpyxl import load_workbook
        try:
            with zipfile.ZipFile(io.BytesIO(contenido)) as z:
                if len(z.infolist())>500 or sum(i.file_size for i in z.infolist())>25*1024*1024:raise ValueError('El Excel descomprimido es demasiado grande.')
            wb=load_workbook(io.BytesIO(contenido),read_only=True,data_only=False,keep_links=False)
            hoja='Insumos' if clase=='Insumos' else {'Máquina':'Máquinas','Accesorio':'Accesorios','Camioneta':'Vehículos'}[clase]
            if clase!='Insumos' and hoja not in wb.sheetnames:raise ValueError('El archivo no corresponde al catálogo seleccionado.')
            ws=wb[hoja] if hoja in wb.sheetnames else wb.worksheets[0]
            if ws.max_row>1000 or ws.max_column>50:raise ValueError('Usa la plantilla de hasta 200 fichas.')
            grid=[];headers=[]
            for i,row in enumerate(ws.iter_rows()):
                if i==0:headers=[clave(c.value) for c in row]
                vals=[]
                for j,c in enumerate(row):
                    if headers[j] in CALCULADOS:vals.append('');continue
                    if c.data_type=='f':raise ValueError('Escribe valores, no fórmulas, en las columnas de captura.')
                    vals.append(c.value if c.value is not None else '')
                grid.append(vals)
            wb.close()
        except (ValueError,KeyError):raise
        except Exception:raise ValueError('No se pudo leer el Excel; usa una plantilla .xlsx válida.') from None
    else:raise ValueError('Selecciona un archivo .xlsx o .csv.')
    if not grid or len(grid)>1000 or max(map(len,grid),default=0)>50:raise ValueError('Archivo vacío o demasiado grande.')
    headers=[clave(h) for h in grid[0]]
    while headers and not headers[-1]:headers.pop()
    headers=['identificador' if h=='codigo' else 'existencia_mensual' if h=='objetivo' else h for h in headers]
    if len(headers)!=len(set(headers)):raise ValueError('Hay encabezados duplicados.')
    rows=[]
    for i,vs in enumerate(grid[1:],start=2):
        r={h:vs[j] if j<len(vs) else '' for j,h in enumerate(headers)}
        if not any(str(v if v is not None else '').strip() for k,v in r.items() if k not in CALCULADOS):continue
        rows.append((i,r))
    if not 1<=len(rows)<=200:raise ValueError('Importa entre 1 y 200 fichas por archivo.')
    return headers,rows

def codigo(p):return p.get('code') or 'CT-'+p['id'].replace('-','').upper()

def hash_origen(p,datos,clase):
    # Compatibilidad con productSnapshot/assetSnapshot de la app original.
    import rfc8785
    if clase=='Insumos':
        status=next((s for s in datos['catalog_status'] if s['entity']=='product' and s['record_id']==p['id']),{})
        fields=['id','code','name','description','brand','supplier','machine','unit','category','minimum','target','pack','cost','location','counted','inactive','presentation','bulk_product_id']
        values=[status.get('inactive',0) if k=='inactive' else p.get(k,'') for k in fields]
        ms=sorted([m for m in datos['movements'] if m['product_id']==p['id']],key=lambda m:m['id'])
        rows=[[m['id'],m['type'],m['quantity'],m['cost'],m['date'],m['created'],m.get('transfer_id') or ''] for m in ms]
        value=[values,rows]
    else:
        keys=['code','name','brand','purchase_date','serial','initial_state','initial_note','model',*VEHICULO.values(),'shelf','machine_id','quantity','repair_quantity']
        value=[p['id'],p['kind'],*[p.get(k,'') for k in keys]]
        if p.get('machine_ids') and p['machine_ids']!='[]':value.append(p['machine_ids'])
    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()

def encontrar(r,catalogo,clase,datos):
    rid=texto(r.get('id_insumo' if clase=='Insumos' else 'id_ficha',''))
    code=texto(r.get('identificador',''),80)
    if rid:matches=[p for p in catalogo if p['id']==rid]
    elif code:matches=[p for p in catalogo if clave(codigo(p))==clave(code)]
    elif clase=='Insumos':matches=[p for p in catalogo if clave(p['name'])==clave(r.get('nombre')) and clave(p['brand'])==clave(r.get('marca'))]
    else:matches=[]
    if len(matches)>1:raise ValueError('Identificación ambigua; usa el identificador interno de una exportación reciente.')
    if rid and not matches:raise ValueError('La ficha exportada no existe en este catálogo.')
    old=matches[0] if matches else None
    if old:
        entidad='product' if clase=='Insumos' else 'asset'
        if any(s['entity']==entidad and s['record_id']==old['id'] and s['inactive'] for s in datos['catalog_status']):raise ValueError('Reactiva la ficha antes de importarla.')
        version=texto(r.get('version_exportada',''),100)
        if version and (not re.fullmatch('[a-f0-9]{64}',version) or version!=hash_origen(old,datos,clase)):raise ValueError('La ficha o sus movimientos cambiaron desde la exportación. Exporta otra vez.')
    elif clase=='Insumos' and any(clave(p['name'])==clave(r.get('nombre')) and clave(p['brand'])==clave(r.get('marca')) for p in catalogo):raise ValueError('Nombre y marca ya existentes con otro identificador.')
    return old

def resolver_maquinas(r,datos):
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='asset' and s['inactive']}
    maquinas=[a for a in datos['assets'] if a['kind']=='Máquina' and a['id'] not in ocultos]
    if r.get('maquina_asociada'):
        grupos={}
        for a in maquinas:grupos.setdefault(tuple(clave(a[k]) for k in ('name','brand','model')),[]).append(a)
        matches=[vs for vs in grupos.values() if clave(' · '.join(str(vs[0][k]).strip() for k in ('name','brand','model') if str(vs[0][k]).strip()))==clave(r['maquina_asociada'])]
        if len(matches)!=1:raise ValueError('Máquina asociada no encontrada o ambigua; usa nombre · marca · modelo de una máquina activa.')
        return '',json.dumps(sorted(a['id'] for a in matches[0]),ensure_ascii=False,separators=(',',':'))
    matches=[a for a in maquinas if clave(a['code'])==clave(r.get('identificador_maquina'))]
    if len(matches)!=1:raise ValueError('Selecciona una máquina activa con identificador único.')
    return matches[0]['id'],'[]'

def preparar(contenido,nombre,clase,datos):
    headers,rows=leer_archivo(contenido,nombre,clase);plan=[];preview=[];used=set();codes=set();names=set();legacy=False
    if clase=='Insumos':
        tools='costo_por_unidad' in headers and 'contenido_envase' not in headers and 'categoria' not in headers
        legacy='costo_envase' not in headers and 'costo_por_unidad' in headers
        required=HERRAMIENTAS[:8] if tools else [h for h in PRODUCTO if h not in ('presentacion','identificador_granel','identificador','proveedor') and not (legacy and h=='costo_envase')]
        if legacy and not tools:required+=['costo_por_unidad']
        catalogo=datos['products']
    else:
        tools=False;required=list(columnas_asset(clase))
        if clase=='Accesorio' and 'maquina_asociada' not in headers and 'identificador_maquina' in headers:required=[h if h!='maquina_asociada' else 'identificador_maquina' for h in required]
        catalogo=[a for a in datos['assets'] if a['kind']==clase]
    missing=[h for h in required if h not in headers]
    if missing:raise ValueError('Faltan columnas: '+', '.join(missing))
    for num,r in rows:
        try:
            old=encontrar(r,catalogo,clase,datos);rid=old['id'] if old else ''
            if rid and rid in used:raise ValueError('La misma ficha aparece más de una vez.')
            if rid:used.add(rid)
            code=texto(r.get('identificador',''),80)
            if code and clave(code) in codes:raise ValueError('Identificador duplicado.')
            if code:codes.add(clave(code))
            if old and not code:code=codigo(old)
            name=texto(r.get('nombre',''),300)
            if not name:raise ValueError('El nombre es obligatorio.')
            fields={'code':code,'name':name,'brand':texto(r.get('marca',''))}
            item={'record_id':rid,'source_row':num,'fields':fields}
            if clase=='Insumos':
                nk=(clave(name),clave(fields['brand']))
                if nk in names:raise ValueError('Nombre y marca duplicados en el archivo.')
                names.add(nk)
                cat='Herramientas' if tools else texto(r.get('categoria',''))
                u,factor=unidad(r.get('unidad',''));factor=Decimal(factor)
                if (cat=='Líquidos' and u not in ('ml','g')) or (cat=='Herramientas' and u not in ('pieza','par','paquete','rollo','bolsa','g')) or cat not in ('Líquidos','Herramientas'):raise ValueError('Categoría y unidad incompatibles.')
                minimo=numero(r.get('minimo'),'Mínimo',0 if tools else None)*factor;target=numero(r.get('existencia_mensual'),'Mensual',0 if tools else None)*factor
                pack=(Decimal(str(old['pack']))/factor if old else Decimal(1)) if tools else numero(r.get('contenido_envase'),'Contenido del envase')
                if pack<=0:raise ValueError('Contenido del envase mayor a cero.')
                basepack=pack*factor;initial=numero(r.get('existencia_inicial'),'Existencia inicial')*factor
                price=numero(r.get('costo_por_unidad'),'Costo por unidad')/factor if legacy else numero(r.get('costo_envase'),'Costo del envase')/basepack
                if any(x>Decimal('1e9') for x in (minimo,target,basepack,initial,price)) or target<minimo:raise ValueError('Revisa cantidades convertidas y mínimo / mensual.')
                pres=texto(r.get('presentacion',''))
                if pres not in ('','Granel','Botella') or (cat=='Herramientas' and pres):raise ValueError('Presentación incompatible.')
                if pres=='Botella' and abs(initial/basepack-(initial/basepack).to_integral_value())>Decimal('.000001'):raise ValueError('La existencia debe corresponder a botellas completas.')
                bulk=texto(r.get('identificador_granel',''),80)
                if pres=='Botella' and not bulk:raise ValueError('Falta el identificador del granel asociado.')
                if pres!='Botella' and bulk:raise ValueError('Solo las botellas se vinculan a granel.')
                fields.update({'supplier':texto(r.get('proveedor','')),'unit':u,'category':cat,'minimum':float(minimo),'target':float(target),'pack':float(basepack),'cost':float(price),'location':texto(r.get('ubicacion','')),'presentation':pres})
                item.update({'initial':float(initial),'bulk_code':bulk})
                actual=sum(((-1 if m['type'] in ('Salida','Ajuste -') else 1)*Decimal(str(m['quantity'])) for m in datos['movements'] if old and m['product_id']==rid),Decimal(0))
                preview.append({'Fila':num,'Acción':'Actualizar' if old else 'Crear','Identificador':code or '(se asignará)','Nombre':name,'Categoría':cat,'Unidad base':u,'Presentación':pres,'Granel asociado':bulk,'Contenido por envase (base)':float(basepack),'Costo por unidad base MXN':float(price),'Mínimo':float(minimo),'Mensual':float(target),'Saldo actual (base)':float(actual),'Saldo a guardar (base)':float(initial),'Diferencia (base)':float(initial-actual),'Ubicación':fields['location']})
            else:
                if not code:raise ValueError('El identificador es obligatorio.')
                fields.update({f:texto(r.get(h,''),500 if f=='initial_note' else 100) for h,f in columnas_asset(clase).items() if f not in ('code','name','brand','quantity','repair_quantity','machine_name')})
                if clase!='Accesorio':
                    fields['initial_state']=fields['initial_state'] or 'Por verificar'
                    if fields['initial_state'] not in ESTADOS:raise ValueError('Estado inicial no válido.')
                    for k in ('purchase_date','last_service','next_service'):
                        if k in fields:fields[k]=fecha_iso(r.get(next(h for h,f in columnas_asset(clase).items() if f==k),''))
                else:
                    total=numero(r.get('cantidad_total'),'Cantidad total',entero=True);repair=numero(r.get('por_arreglar'),'Por arreglar',entero=True)
                    if repair>total:raise ValueError('Por arreglar no puede superar el total.')
                    mid,mids=resolver_maquinas(r,datos);fields.update({'quantity':int(total),'repair_quantity':int(repair),'machine_id':mid,'machine_ids':mids})
                preview.append({'Fila':num,'Acción':'Actualizar' if old else 'Crear','Identificador':code,'Nombre':name,**{h:fields.get(f,r.get(h,'')) for h,f in columnas_asset(clase).items() if f not in ('code','name')}})
            plan.append(item)
        except (ValueError,TypeError,KeyError,InvalidOperation) as e:raise ValueError(f'Fila {num}: {e}') from None
    return plan,preview,legacy

def libro(clase,categoria,datos=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    wb=Workbook();ws=wb.active;ws.title='Insumos' if clase=='Insumos' else {'Máquina':'Máquinas','Accesorio':'Accesorios','Camioneta':'Vehículos'}[clase]
    headers=(HERRAMIENTAS if categoria=='Herramientas' else PRODUCTO) if clase=='Insumos' else list(columnas_asset(clase))
    headers=list(headers)
    if datos:headers+=['id_insumo' if clase=='Insumos' else 'id_ficha','version_exportada']
    ws.append(headers)
    if datos:
        entidad='product' if clase=='Insumos' else 'asset';ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']==entidad and s['inactive']}
        filas=[p for p in datos['products' if clase=='Insumos' else 'assets'] if p['id'] not in ocultos and (p['category']==categoria if clase=='Insumos' else p['kind']==clase)]
        if len(filas)>200:raise ValueError('Exporta hasta 200 fichas por archivo.')
        for p in sorted(filas,key=lambda p:revision.orden_nombre(p['name'])):
            if clase=='Insumos':
                factor=1000 if p['unit'] in ('ml','g') else 1
                saldo=sum(((-1 if m['type'] in ('Salida','Ajuste -') else 1)*Decimal(str(m['quantity'])) for m in datos['movements'] if m['product_id']==p['id']),Decimal(0))
                bulk=next((g for g in datos['products'] if g['id']==p['bulk_product_id']),None)
                r={'identificador':codigo(p),'nombre':p['name'],'marca':p['brand'],'proveedor':p['supplier'],'unidad':{'ml':'L','g':'kg'}.get(p['unit'],p['unit']),
                   'categoria':p['category'],'minimo':p['minimum']/factor,'existencia_mensual':p['target']/factor,'contenido_envase':p['pack']/factor,
                   'costo_envase':p['pack']*p['cost'],'costo_por_unidad':p['cost']*factor,'ubicacion':p['location'],
                   'existencia_inicial':float(saldo/factor) if p['counted'] else '', 'presentacion':p['presentation'],'identificador_granel':codigo(bulk) if bulk else ''}
            else:
                r={h:p.get(f,'') for h,f in columnas_asset(clase).items()}
                if clase=='Accesorio':
                    try:ids=json.loads(p['machine_ids'])
                    except (TypeError,ValueError):ids=[]
                    ids=ids or ([p['machine_id']] if p['machine_id'] else [])
                    grupos=[]
                    for a in datos['assets']:
                        if a['id'] in ids:
                            label=' · '.join(str(a[k]).strip() for k in ('name','brand','model') if str(a[k]).strip())
                            if label not in grupos:grupos.append(label)
                    r['maquina_asociada']=' / '.join(grupos)
            r['id_insumo' if clase=='Insumos' else 'id_ficha']=p['id'];r['version_exportada']=hash_origen(p,datos,clase)
            ws.append([r.get(h,'') for h in headers])
    for row in ws:
        for c in row:
            if isinstance(c.value,str):c.data_type='s'
    for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='548329')
    ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    for i in range(1,len(headers)+1):ws.column_dimensions[get_column_letter(i)].width=25
    for i,h in enumerate(headers,1):
        if h in ('id_insumo','id_ficha','version_exportada'):ws.column_dimensions[get_column_letter(i)].hidden=True
    guide=wb.create_sheet('Guía');guide.column_dimensions['A'].width=28;guide.column_dimensions['B'].width=110
    guide.append(['Uso','Importación. No actualiza la app original.'])
    guide.append(['Cantidad','existencia_inicial es el total en la unidad capturada; no número de envases. Para 10 botellas de 500 ml, usa 5000 ml (o 5 L).'])
    guide.append(['Actualización','La existencia sustituye el saldo mediante un ajuste. No se sumará como compra. No se elimina ninguna fila omitida ni su historial.'])
    guide.append(['Identificación','Conserva id_insumo / id_ficha y version_exportada de una exportación editable. Si la ficha cambió, exporta otra vez.'])
    guide.append(['Vacíos','Las celdas vacías borran datos de texto al actualizar. Nombre y campos numéricos obligatorios no pueden quedar vacíos.'])
    guide.append(['Fechas','DD/MM/AAAA o AAAA-MM-DD, preferentemente como texto. No uses fórmulas.'])
    guide.append(['Botellas','El granel debe tener unidad compatible. Puede estar en el mismo archivo; se procesa antes que las botellas. No cambia el granel al importar existencias físicas de botellas.'])
    guide.append(['Conteo pendiente','Un insumo exportado sin conteo tiene existencia vacía: captura el conteo real antes de importarlo.'])
    if clase=='Accesorio':
        groups={}
        ocultos={s['record_id'] for s in (datos or {}).get('catalog_status',[]) if s['entity']=='asset' and s['inactive']}
        for a in (datos or {}).get('assets',[]):
            if a['kind']=='Máquina' and a['id'] not in ocultos:
                groups[tuple(clave(a[k]) for k in ('name','brand','model'))]=' · '.join(str(a[k]).strip() for k in ('name','brand','model') if str(a[k]).strip())
        if groups:
            g=wb.create_sheet('Máquinas asociadas');g.append(['maquina_asociada'])
            for v in sorted(groups.values()):g.append([v])
            g.column_dimensions['A'].width=90
            dv=DataValidation(type='list',formula1=f"'Máquinas asociadas'!$A$2:$A${len(groups)+1}");ws.add_data_validation(dv);dv.add('E2:E201')
    from openpyxl.styles import Alignment
    for row in guide:
        for c in row:c.alignment=Alignment(wrap_text=True,vertical='top')
        guide.row_dimensions[row[0].row].height=44
    out=io.BytesIO();wb.save(out);return out.getvalue()

def foto():
    with pruebas.conectar() as cn:
        return cn.execute('SELECT almacen_operativo.ver_importacion(%s) r',(revision.identidad(),)).fetchone()['r']

def guardar(v):
    actor=revision.identidad();payload=json.dumps([actor,v],ensure_ascii=False,sort_keys=True)
    req=st.session_state.get('ctop__import_solicitud')
    if not req or req['payload']!=payload:
        req={'id':str(uuid.uuid4()),'payload':payload};st.session_state['ctop__import_solicitud']=req
    if 'resultado' in req:return req['resultado']
    from psycopg.types.json import Jsonb
    with pruebas.conectar(escritura=True) as cn:
        r=cn.execute('SELECT almacen_operativo.importar_catalogo(%s,%s,%s,%s,%s,%s,%s) r',
            (actor,req['id'],v['clase'],v['dia'],Jsonb(v['esperado']),Jsonb(v['filas']),v['motivo'])).fetchone()['r']
    req['resultado']=r;st.session_state['ctop__import_solicitud']=req
    return r

def error(e):
    if getattr(e,'sqlstate','') in ('42P01','3F000','42883'):st.error('Falta ejecutar 12-preparar-almacen-operativo.sql en Supabase.')
    else:pruebas.error_seguro(e)

def mostrar(datos):
    st.subheader('Importar catálogos')
    actor=revision.identidad()
    if revision.permiso(actor)!='administrador':st.info('Solo el administrador puede importar catálogos.');return
    recibo=st.session_state.get('ctop__import_guardada')
    if recibo and recibo['actor']==actor:
        st.success(f"Esta importación ya quedó guardada: {recibo['fichas']} fichas.")
        st.caption('La app original y el respaldo de preparación no cambiaron.')
        if st.button('Preparar otra importación'):
            for k in ('ctop__import_guardada','ctop__import_vista','ctop__import_solicitud'):st.session_state.pop(k,None)
            st.session_state['ctop__import_version']=str(uuid.uuid4());st.rerun()
        return
    suf=st.session_state.setdefault('ctop__import_version',str(uuid.uuid4()))
    grupo=st.selectbox('Catálogo a importar',['Insumos','Máquinas','Accesorios','Vehículos'],key='ctop_import_clase'+suf)
    clase={'Máquinas':'Máquina','Vehículos':'Camioneta'}.get(grupo,'Accesorio' if grupo=='Accesorios' else 'Insumos')
    categoria=st.selectbox('Tipo de insumos',['Líquidos','Herramientas'],key='ctop_import_categoria'+suf) if clase=='Insumos' else ''
    st.download_button('Descargar plantilla Excel',data=libro(clase,categoria,datos if clase=='Accesorio' else None),file_name='plantilla-almacen-'+grupo.lower()+'.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    st.caption('Para editar datos existentes, prepara una exportación editable reciente. Las descargas de Resumen y reportes son de consulta y tienen encabezados distintos.')
    if st.button('Preparar catálogo editable para exportar'):
        try:
            snap=foto();b=libro(clase,categoria,snap)
        except Exception as e:error(e)
        else:st.session_state['ctop__import_export']={'actor':actor,'clase':clase,'categoria':categoria,'archivo':b}
    export=st.session_state.get('ctop__import_export')
    if export and export['actor']==actor and export['clase']==clase and export['categoria']==categoria:
        st.download_button('Descargar catálogo editable',data=export['archivo'],file_name='catalogo-editable-almacen-'+grupo.lower()+'.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    if clase=='Insumos' and categoria=='Herramientas':
        sample=','.join(HERRAMIENTAS)+'\r\nTEST-IMP-HER-01,HERRAMIENTA IMPORTADA,Prueba,Proveedor,pieza,10,Estante prueba,2,0,0\r\n'
        st.download_button('Descargar ejemplo (2 piezas)',data=sample.encode('utf-8-sig'),file_name='ejemplo-importacion-almacen.csv',mime='text/csv')
    dia=st.date_input('Fecha del conteo / actualización',value=datetime.now(ZoneInfo('America/Mexico_City')).date(),format='DD/MM/YYYY',key='ctop_import_dia'+suf)
    archivo=st.file_uploader('Archivo Excel o CSV',type=['xlsx','csv'],key='ctop_import_file'+suf)
    if archivo:
        contenido=archivo.getvalue();marca=hashlib.sha256(contenido).hexdigest()+'|'+clase
        if st.button('Preparar vista previa',type='primary'):
            try:
                snap=foto();filas,preview,legacy=preparar(contenido,archivo.name,clase,snap)
            except Exception as e:
                st.session_state.pop('ctop__import_vista',None);error(e)
            else:
                st.session_state['ctop__import_vista']={'actor':actor,'clase':clase,'marca':marca,'esperado':snap,'filas':filas,'preview':preview,'legacy':legacy}
                st.session_state.pop('ctop__import_solicitud',None)
        vista=st.session_state.get('ctop__import_vista')
        if vista and vista['actor']==actor and vista['marca']==marca:
            if vista['legacy']:st.warning('Plantilla de costo por unidad: ese costo se interpreta por la unidad capturada, no por envase.')
            revision.tabla(vista['preview'])
            st.warning('Revisa Crear / Actualizar y el saldo a guardar. Las existencias de los insumos reemplazan el saldo mediante ajustes. Los textos vacíos sustituyen los datos actuales. No se eliminan fichas omitidas ni bitácoras.')
            motivo=st.text_input('Motivo de la importación',max_chars=450,key='ctop_import_motivo'+suf)
            confirmar=st.checkbox('Revisé todas las filas y los saldos',key='ctop_import_confirm'+suf)
            if st.button('Confirmar importación',type='primary',disabled=not confirmar or not motivo.strip()):
                try:r=guardar({'clase':clase,'dia':dia.isoformat(),'esperado':vista['esperado'],'filas':vista['filas'],'motivo':motivo.strip()})
                except Exception as e:error(e)
                else:st.session_state['ctop__import_guardada']={'actor':actor,'fichas':r['fichas']};st.rerun()
