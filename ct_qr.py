"""Etiquetas QR y lector por código, imagen o cámara. Identificar no modifica existencias."""
import base64
from decimal import Decimal,InvalidOperation
from html import escape
import io
from urllib.parse import urlencode,urlsplit,parse_qs
import streamlit as st
import ct_revision as revision
import ct_almacen as pruebas

URL_APP='https://cleantox-servicios.streamlit.app/'

def codigo(p):return p.get('code') or 'CT-'+p['id'].replace('-','').upper()

def porciones(unidad):return [250,500] if unidad=='ml' else [100] if unidad=='g' else []

def identificar(raw,productos):
    if not isinstance(raw,str) or len(raw)>4000:raise ValueError('Código demasiado largo o inválido.')
    key=raw.strip();porcion=0
    u=urlsplit(key)
    if u.scheme in ('http','https'):
        qs=parse_qs(u.query,keep_blank_values=True)
        if len(qs.get('producto',[]))!=1 or len(qs.get('porcion',['0']))!=1:raise ValueError('El enlace no tiene un producto válido.')
        key=qs['producto'][0]
        try:q=Decimal(qs.get('porcion',['0'])[0])
        except InvalidOperation:raise ValueError('Presentación del QR inválida.') from None
        if not q.is_finite() or q<0 or q!=q.to_integral_value():raise ValueError('Presentación del QR inválida.')
        porcion=int(q)
    ps=[p for p in productos if p['id']==key or codigo(p).casefold()==key.casefold()]
    if len(ps)!=1:raise ValueError('El identificador no corresponde a un único insumo de este almacén.')
    p=ps[0]
    if porcion and porcion not in porciones(p['unit']):raise ValueError('La presentación del QR no corresponde a la unidad del insumo.')
    if p['presentation']=='Botella' and porcion and (not p['pack'] or Decimal(porcion)%Decimal(str(p['pack']))):raise ValueError('El QR no corresponde al contenido por botella de esta ficha.')
    return p,porcion

def url_producto(p,porcion=0):
    return URL_APP+'?'+urlencode({'vista':'almacen','producto':p['id'],**({'porcion':porcion} if porcion else {})})

def png_qr(texto):
    import qrcode
    qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=8,border=4);qr.add_data(texto);qr.make(fit=True)
    out=io.BytesIO();qr.make_image(fill_color='black',back_color='white').save(out,format='PNG');return out.getvalue()

def leer_imagen(archivo):
    from PIL import Image,ImageOps
    import zxingcpp
    if hasattr(archivo,'getbuffer') and len(archivo.getbuffer())>10*1024*1024:raise ValueError('Usa una imagen de hasta 10 MB.')
    with Image.open(archivo) as img:
        if img.width*img.height>30000000:raise ValueError('Usa una foto de menos de 30 megapíxeles.')
        img=ImageOps.exif_transpose(img).convert('RGB')
        resultados=zxingcpp.read_barcodes(img,formats=zxingcpp.BarcodeFormat.QRCode)
    textos=list(dict.fromkeys(r.text for r in resultados if r.valid))
    if len(textos)!=1:raise ValueError('Enfoca un solo QR completo y vuelve a tomar la foto.' if textos else 'No se encontró un QR legible. Acércate o escribe el identificador.')
    return textos[0]

def variantes(productos):
    filas=[]
    for p in productos:
        for q in [0]+([] if p['presentation'] else porciones(p['unit'])):
            filas.append({'id':p['id']+'|'+str(q),'producto':p,'porcion':q})
    return filas

def documento(filas,copias):
    if not filas or not isinstance(copias,int) or not 1<=copias<=20 or len(filas)*copias>1000:raise ValueError('Selecciona hasta 1000 etiquetas en total, de 1 a 20 copias.')
    partes=[]
    for f in filas:
        p=f['producto'];q=f['porcion'];img=base64.b64encode(png_qr(url_producto(p,q))).decode('ascii')
        detalle=f"{q} {p['unit']}" if q else f"{p['pack']:g} {p['unit']}" if p['presentation']=='Botella' else 'Granel · '+p['unit'] if p['presentation']=='Granel' else 'Ficha general · '+p['unit']
        label=f'<section class="etiqueta"><img src="data:image/png;base64,{img}" alt="QR"><div><b>CleanTox</b><strong>{escape(p["name"])}</strong><span>{escape(detalle)}</span><span>{escape(p["location"])}</span><code>{escape(codigo(p))}</code></div></section>'
        partes.extend([label]*copias)
    html='''<!doctype html><html lang="es"><meta charset="utf-8"><title>CleanTox · Etiquetas QR</title>
<style>@page{size:A4;margin:10mm}body{font:12px Arial;margin:0;color:#111}.controles{margin:20px}.hoja{display:grid;grid-template-columns:repeat(3,60mm);gap:3mm}.etiqueta{width:60mm;height:40mm;box-sizing:border-box;border:1px solid #aaa;display:flex;align-items:center;padding:2mm;break-inside:avoid;overflow:hidden}.etiqueta img{width:27mm;height:27mm;flex-shrink:0}.etiqueta div{min-width:0;overflow-wrap:anywhere}.etiqueta b,.etiqueta strong,.etiqueta span,.etiqueta code{display:block;margin-bottom:2px}.etiqueta strong{font-size:11px}.etiqueta span,.etiqueta code{font-size:9px}@media print{.controles{display:none}}</style>
<div class="controles"><h1>Etiquetas</h1><p>60 × 40 mm · hoja A4. Imprime al 100%, sin encabezados del navegador. No sustituyas las etiquetas de operación todavía.</p><button onclick="window.print()">Imprimir / guardar PDF</button></div><main class="hoja">'''+''.join(partes)+'</main></html>'
    return html.encode('utf-8')

def abrir_captura(datos,pid,porcion,destino):
    # Se ejecuta antes de crear los widgets de captura, tras una selección explícita.
    ps={p['id']:p for p in datos['products']};p=ps.get(pid)
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
    if not p or pid in ocultos:raise ValueError('Reactiva el insumo antes de capturar.')
    if destino not in ('Nuevo movimiento','Conteo físico'):raise ValueError('Destino de captura inválido.')
    if destino=='Nuevo movimiento' and not p['counted']:raise ValueError('Registra primero el conteo físico inicial.')
    st.session_state['ctop_prueba_accion']=destino
    if destino=='Conteo físico':
        for k in ('ctop__conteo_guardado','ctop__conteo_solicitud','ctop__conteo_edicion'):st.session_state.pop(k,None)
        st.session_state['ctop_conteo_producto']=pid
    else:
        for k in ('ctop__prueba_movimiento_guardado','ctop__almacen_prueba_solicitud_registrar'):st.session_state.pop(k,None)
        st.session_state['ctop_prueba_producto']=pid;st.session_state['ctop_prueba_tipo']='Salida'
        if p['presentation']=='Botella':st.session_state['ctop_prueba_cantidad_botellas']=int(porcion/p['pack']) if porcion else 1
        else:
            _,factor=pruebas.unidad(p);st.session_state['ctop_prueba_cantidad_base']=porcion/factor if porcion else 1.0
        st.session_state['ctop_prueba_nota']='Lectura QR · '+codigo(p)

def preparar_navegacion(datos):
    raw=st.session_state.pop('ctop__qr_enlace',None)
    if raw:
        st.session_state['ctop_prueba_accion']='Lector QR y etiquetas';st.session_state['ctop__qr_codigo']=raw
    destino=st.session_state.pop('ctop__qr_destino',None)
    if destino:
        try:abrir_captura(datos,*destino)
        except ValueError as e:st.session_state['ctop__qr_error']=str(e)

def mostrar(datos,permitir_capturas=True):
    st.subheader('Lector QR y etiquetas')
    modo=st.radio('Opciones QR',['Leer / buscar insumo','Etiquetas para imprimir'],horizontal=True,key='ctop_qr_modo')
    ocultos={s['record_id'] for s in datos['catalog_status'] if s['entity']=='product' and s['inactive']}
    ps=sorted(datos['products'],key=lambda p:revision.orden_nombre(p['name']))
    if modo=='Etiquetas para imprimir':
        categoria=st.selectbox('Categoría de etiquetas',['Todas','Líquidos','Herramientas'],key='ctop_qr_categoria');buscar=st.text_input('Buscar etiqueta',key='ctop_qr_buscar').strip().casefold()
        filas=variantes([p for p in ps if p['id'] not in ocultos and (categoria=='Todas' or p['category']==categoria) and (not buscar or buscar in (p['name']+' '+codigo(p)).casefold())]);porid={f['id']:f for f in filas}
        ids=st.multiselect('Etiquetas',list(porid),format_func=lambda i:codigo(porid[i]['producto'])+' · '+porid[i]['producto']['name']+' · '+(str(porid[i]['porcion'])+' '+porid[i]['producto']['unit'] if porid[i]['porcion'] else 'Ficha general'),key='ctop_qr_etiquetas')
        copias=st.number_input('Copias por etiqueta',min_value=1,max_value=20,value=1,step=1,key='ctop_qr_copias')
        if ids and len(ids)*copias<=1000:
            seleccion=[porid[i] for i in ids];st.image(png_qr(url_producto(seleccion[0]['producto'],seleccion[0]['porcion'])),caption='Vista previa del primer QR',width=180)
            st.download_button('Descargar etiquetas para imprimir',data=documento(seleccion,copias),file_name='cleantox-etiquetas-almacen.html',mime='text/html')
            st.caption('Abre el archivo descargado en tu navegador y presiona Imprimir / guardar PDF. Escanear un QR abre Servicios y requiere iniciar sesión con una cuenta autorizada.')
        elif ids:st.warning('Prepara hasta 1000 etiquetas a la vez.')
        return
    if st.session_state.get('ctop__qr_error'):st.warning(st.session_state.pop('ctop__qr_error'))
    raw=st.text_input('Identificador o enlace QR',value=st.session_state.get('ctop__qr_codigo',''),max_chars=4000,key='ctop_qr_codigo_manual')
    if st.button('Buscar insumo por código'):st.session_state['ctop__qr_codigo']=raw
    fuente=st.radio('Leer una imagen',['Sin imagen','Subir imagen','Tomar foto del QR'],horizontal=True,key='ctop_qr_fuente')
    archivo=st.file_uploader('Imagen del QR',type=['png','jpg','jpeg','webp'],key='ctop_qr_archivo') if fuente=='Subir imagen' else st.camera_input('Fotografía del QR',key='ctop_qr_camara') if fuente=='Tomar foto del QR' else None
    if archivo and st.button('Leer QR de la foto'):
        try:st.session_state['ctop__qr_codigo']=leer_imagen(archivo)
        except Exception as e:st.warning(str(e) if isinstance(e,ValueError) else 'No se pudo leer esta imagen. Usa otra foto o escribe el identificador.')
    codigo_leido=st.session_state.get('ctop__qr_codigo')
    if not codigo_leido:return
    try:p,q=identificar(codigo_leido,ps)
    except ValueError as e:st.warning(str(e));return
    st.success('Insumo identificado');st.subheader(p['name']);st.caption(codigo(p))
    saldo=pruebas.saldo(datos,p['id']);u,factor=pruebas.unidad(p)
    st.write('Existencia: '+(f"{saldo/p['pack']:g} botellas de {p['pack']:g} {p['unit']}" if p['presentation']=='Botella' else f'{saldo/factor:g} {u}'))
    if q:st.info(f'Cantidad sugerida para salida: {q} {p["unit"]}. Puedes revisarla antes de guardar.')
    if p['id'] in ocultos:st.warning('Esta ficha está oculta. Reactívala antes de capturar.');return
    if p['counted'] and st.button('Abrir movimiento del insumo',disabled=not permitir_capturas):
        st.session_state['ctop__qr_destino']=[p['id'],q,'Nuevo movimiento'];st.rerun()
    if st.button('Abrir conteo físico del insumo',disabled=not permitir_capturas):
        st.session_state['ctop__qr_destino']=[p['id'],0,'Conteo físico'];st.rerun()
    st.caption('Leer el QR solo identifica el insumo. Las existencias cambian únicamente cuando confirmas y guardas un movimiento o conteo.')
