"""Identidad de CleanTox para pestañas y accesos móviles del despliegue.

Streamlit no expone apple-touch-icon en set_page_config. Se prepara su HTML
estático de arranque, conservando los scripts y estilos originales. No se
modifica manifest.json: ese archivo pertenece a la compilación de Streamlit.
"""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import logging
import os
import re
import tempfile

MARCA_INICIO='<!-- cleantox-identidad-inicio -->'
MARCA_FIN='<!-- cleantox-identidad-fin -->'


def _guardar(ruta,contenido):
    if ruta.exists() and ruta.read_bytes()==contenido:return
    with tempfile.NamedTemporaryFile(dir=ruta.parent,delete=False,prefix='.ct-icon-') as tmp:
        tmp.write(contenido);temporal=Path(tmp.name)
    try:
        os.chmod(temporal,0o644)
        os.replace(temporal,ruta)
    finally:
        temporal.unlink(missing_ok=True)


def preparar(directorio,icono):
    raiz=Path(directorio);imagen=Path(icono).read_bytes()
    if not imagen.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('El ícono debe ser PNG.')
    indice=raiz/'index.html';html=indice.read_text(encoding='utf-8')
    if '</head>' not in html.lower():raise ValueError('No se reconoció el HTML de Streamlit.')
    # Validar y convertir la misma imagen, sin alterar el diseño del logo.
    from PIL import Image
    import io
    with Image.open(io.BytesIO(imagen)) as original:
        original.load()
        if original.width!=original.height:raise ValueError('El ícono debe ser cuadrado.')
        versiones={}
        for lado in (180,192,512):
            salida=io.BytesIO()
            original.convert('RGB').resize((lado,lado),Image.Resampling.LANCZOS).save(salida,format='PNG')
            versiones[lado]=salida.getvalue()
    version=hashlib.sha256(imagen).hexdigest()[:12]
    media=raiz/'static'/'media';media.mkdir(parents=True,exist_ok=True)
    rutas={}
    for lado,datos in versiones.items():
        nombre=f'cleantox-{version}-{lado}.png'
        _guardar(media/nombre,datos);rutas[lado]='./static/media/'+nombre
    manifiesto={'id':'./','name':'CleanTox · Servicios','short_name':'CleanTox','lang':'es-MX',
      'start_url':'./','scope':'./','display':'standalone','background_color':'#ffffff','theme_color':'#ffffff',
      'icons':[{'src':rutas[n],'sizes':f'{n}x{n}','type':'image/png','purpose':'any'} for n in (192,512)]}
    nombre_manifest=f'cleantox-{version}.webmanifest'
    _guardar(raiz/nombre_manifest,json.dumps(manifiesto,ensure_ascii=False,indent=2).encode())
    # Favicons anteriores en rutas fijas: conservar compatibilidad con lectores móviles.
    _guardar(raiz/'favicon.png',versiones[192])
    for nombre in ('apple-touch-icon.png','apple-touch-icon-precomposed.png'):
        _guardar(raiz/nombre,versiones[180])
    html=re.sub(re.escape(MARCA_INICIO)+r'.*?'+re.escape(MARCA_FIN),'',html,flags=re.S)
    # Retirar solo los enlaces de identidad; los bundles originales quedan intactos.
    patron=r'<link\b[^>]*\brel\s*=\s*["\'](?:shortcut icon|icon|apple-touch-icon|apple-touch-icon-precomposed|manifest)["\'][^>]*>'
    html=re.sub(patron,'',html,flags=re.I)
    for nombre in ('apple-mobile-web-app-capable','apple-mobile-web-app-title','mobile-web-app-capable','theme-color'):
        html=re.sub(r'<meta\b[^>]*\bname\s*=\s*["\']'+re.escape(nombre)+r'["\'][^>]*>','',html,flags=re.I)
    bloque='\n'+MARCA_INICIO+f'''
<link rel="icon" type="image/png" href="{rutas[192]}">
<link rel="apple-touch-icon" sizes="180x180" href="{rutas[180]}">
<link rel="manifest" href="./{nombre_manifest}">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="CleanTox">
<meta name="theme-color" content="#ffffff">
'''+MARCA_FIN+'\n'
    html=re.sub(r'<title>.*?</title>','<title>CleanTox · Servicios</title>',html,count=1,flags=re.I|re.S)
    html=re.sub(r'</head>',lambda m:bloque+m[0],html,count=1,flags=re.I)
    _guardar(indice,html.encode('utf-8'))
    return version


@lru_cache(maxsize=1)
def configurar():
    try:
        import streamlit
        preparar(Path(streamlit.__file__).resolve().parent/'static',Path(__file__).with_name('icono.png'))
        return True
    except (OSError,ValueError,ImportError) as e:
        logging.getLogger(__name__).warning('CleanTox: no se actualizó el ícono de inicio (%s).',type(e).__name__)
        return False
