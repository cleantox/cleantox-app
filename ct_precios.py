"""Captura por envase; la base persistida sigue siendo ml o g."""
from decimal import Decimal
import streamlit as st

def calcular(envases,contenido,factor,precio):
    n,c,f,p=map(lambda x:Decimal(str(x)),(envases,contenido,factor,precio))
    if n<=0 or n!=n.to_integral_value() or c<=0 or f<=0 or p<0:
        raise ValueError('Revisa el número de envases, contenido y precio.')
    return float(n*c*f),float(p/(c*f)),float(n*p)

def capturar(p,clave,cantidad_base=None):
    unidad,factor=('L',1000) if p['unit']=='ml' else ('kg',1000)
    pack=float(p['pack']) if p['pack']>0 else float(factor)
    import math
    defecto=max(1,math.ceil(float(cantidad_base)/pack)) if cantidad_base is not None else 1
    n=st.number_input('Número de envases',min_value=1,value=defecto,step=1,key=clave+'_envases')
    contenido=st.number_input(f'Contenido de un envase ({unidad})',min_value=0.001,value=pack/factor,step=0.1,format='%.3f',key=clave+'_contenido')
    precio=st.number_input('Precio de un envase completo (MXN)',min_value=0.0,value=float(p['cost']*pack),step=1.0,key=clave+'_precio')
    q,costo,total=calcular(n,contenido,factor,precio)
    st.write(f'**{n} envases × {contenido:g} {unidad} = {q/factor:g} {unidad} · Total: ${total:,.2f}**')
    st.caption('Captura el precio del envase completo. La app calcula el costo por ml o g; no cambia la presentación del catálogo.')
    if precio==0:st.warning('El precio está en cero. Esta entrada no sumará costo al reporte.')
    return q,costo
