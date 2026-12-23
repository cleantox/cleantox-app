"""Formato de fechas exclusivo de presentación; no modifica los datos originales."""
from datetime import date, datetime
import re

_FECHA = re.compile(r"(?<![\w/-])(\d{4})-(\d{2})-(\d{2})(?![\d/-])")
_PROTEGIDO = re.compile(r"https?://[^\s<>]+|<[^>]*>|`[^`]*`", re.I)

def texto(valor):
    if not isinstance(valor, str):
        if isinstance(valor, datetime): return valor.strftime('%d/%m/%Y %H:%M:%S')
        if isinstance(valor, date): return valor.strftime('%d/%m/%Y')
        return valor
    def reemplazo(m):
        try: return date(*map(int,m.groups())).strftime('%d/%m/%Y')
        except ValueError: return m.group(0)
    partes=[];inicio=0
    for m in _PROTEGIDO.finditer(valor):
        partes.extend([_FECHA.sub(reemplazo,valor[inicio:m.start()]),m.group(0)]);inicio=m.end()
    partes.append(_FECHA.sub(reemplazo,valor[inicio:]))
    return ''.join(partes)

def visible(valor):
    if isinstance(valor, str) or isinstance(valor, date): return texto(valor)
    if isinstance(valor, list): return [visible(v) for v in valor]
    if isinstance(valor, tuple): return tuple(visible(v) for v in valor)
    if isinstance(valor, dict): return {k:visible(v) for k,v in valor.items()}
    # Copia de presentación; conservar números, vacíos y el objeto de origen.
    import pandas as pd
    if isinstance(valor,pd.DataFrame):
        copia=valor.copy(deep=True)
        for c in copia.columns:
            if copia[c].dtype == object or pd.api.types.is_datetime64_any_dtype(copia[c]):
                copia[c]=copia[c].map(visible)
        return copia
    return valor

def etiqueta(funcion):
    return lambda valor: texto(str(funcion(valor)))
