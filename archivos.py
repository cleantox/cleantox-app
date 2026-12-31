"""
Archivos de Google de cada año: FIN (ingresos y egresos), Gastos (caja chica) y Nómina.

Cada año tiene sus propios archivos. Cuando empiece 2028 se agrega aquí su renglón (o en los secretos:
FIN2028_SHEET_ID, GASTOS2028_SHEET_ID, NOMINA2028_SHEET_ID) y la app lo toma sola.
Los secretos viejos FIN_SHEET_ID / GASTOS_SHEET_ID / NOMINA_SHEET_ID siguen valiendo, pero solo para 2026.
"""

from __future__ import annotations

ARCHIVOS: dict[int, dict[str, str]] = {
    2025: {"fin": "1J5h-n4RilD3YABIdoa2zhyDT2Yo7cysRdwhoDXtFeZI"},
    2026: {"fin": "1h9zFaFOba3sh4v2UHvTXALBRuTnJcrFXJAVCEEYlOYo",
           "gastos": "1Dq-oa5CzEugZezQGTjDAEyo6GDLqX2LNsCFuEddiiDE",
           "nomina": "1X-i5kpwc4cMOdHrLRLlCyL3Zq3EDeAAQRcE7XOu8LhM"},
    2027: {"fin": "1JVPw1LXsSyrJOTAfSEnvrXdGlr9am5Q9Vv9StS-A6_M",
           "gastos": "1S-QdXatS8t3JDU9HzS9Vk6tOh5249KKpvbAi8FXFriQ",
           "nomina": "15y9K6i0T4qZhyJN3LLxOYtEk9xRLUSwe5sa8i68NB68"},
}
_LEGADO = {"FIN_SHEET_ID": (2026, "fin"), "GASTOS_SHEET_ID": (2026, "gastos"),
           "NOMINA_SHEET_ID": (2026, "nomina"), "FIN2025_SHEET_ID": (2025, "fin")}
_NOMBRE = {"fin": "FIN{a}", "gastos": "Gastos {a}", "nomina": "Nomina {a}"}


def configurar(leer) -> None:
    """leer(nombre) -> valor de los secretos/config o None. Los secretos mandan sobre lo de arriba."""
    for clave, (anio, tipo) in _LEGADO.items():
        v = leer(clave)
        if v:
            ARCHIVOS.setdefault(anio, {})[tipo] = str(v).strip()
    for anio in list(ARCHIVOS) + [max(ARCHIVOS) + 1]:
        for tipo in _NOMBRE:
            v = leer(f"{tipo.upper()}{anio}_SHEET_ID")
            if v:
                ARCHIVOS.setdefault(anio, {})[tipo] = str(v).strip()


def nombre(tipo: str, anio: int) -> str:
    return _NOMBRE[tipo].format(a=anio)


def hay(tipo: str, anio: int) -> bool:
    return bool(ARCHIVOS.get(anio, {}).get(tipo))


def id_de(tipo: str, anio: int) -> str:
    """ID del archivo de ese año. Si no existe, error con el nombre del archivo que falta."""
    v = ARCHIVOS.get(anio, {}).get(tipo)
    if not v:
        raise LookupError(f"Falta el archivo {nombre(tipo, anio)}: agrégalo en archivos.py")
    return v


def anios(tipo: str, desde: int = 2026, hasta: int | None = None) -> list[int]:
    return sorted(a for a, d in ARCHIVOS.items() if d.get(tipo) and a >= desde and (hasta is None or a <= hasta))
