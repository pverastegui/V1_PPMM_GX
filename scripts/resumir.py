#!/usr/bin/env python3
"""
Produce dos CSVs chicos y ya agregados, pensados para que el visor los descargue
rapido desde el navegador (en vez de bajar los eventos completos, que crecen a
decenas de MB):

  data/resumen_diario.csv   vista, fecha, empresa, tramo_potencia, power_type, transacciones, energia_kwh
  data/resumen_parque.csv   vista, empresa, power_type, sitios, conectores, kw
                            (kw = potencia por cargador repartida entre sus conectores,
                             columna potencia_efectiva_kw del catalogo; ver sondear.py)

La columna "vista" dice COMO se atribuyo el conector, y hay una fila por cada
una de las tres formas (ver el docstring de sondear.py):
  opc    -> quien opera el punto de carga (la definicion habitual de "red")
  owner  -> de quien es la instalacion (el campo mas completo de los tres)
  pse    -> quien le vende la carga al usuario final

La columna "power_type" dice si el conector es AC o DC. Por cada combinacion
de las demas columnas hay TRES filas: una con power_type="" (el total, AC+DC
juntos) y una para cada tipo por separado. La fila en blanco no es la suma de
las otras dos calculada por el visor -- se calcula aca porque "sitios" es un
CONTEO DE UBICACIONES DISTINTAS, y una ubicacion con cargadores de ambos tipos
se contaria dos veces si el total fuera simplemente AC + DC.

Una transaccion = un evento con estado_nuevo = OCUPADO (el mismo criterio de la
planilla).

--- ENERGIA (columna energia_kwh) ---
Es una estimacion: la SEC no informa los kWh. Cada sesion vale lo MENOR entre:
  1) los kWh de una sesion completa, segun el tipo de conector y su potencia
  2) lo maximo que el conector pudo entregar: potencia nominal x horas ocupado
Es la MISMA regla del visor (kwhPorSesion en VISOR_PPMM_V1.html): si se cambia un
valor aca, hay que cambiarlo tambien alla, o Resumen y Publica dejan de coincidir.

--- FILAS "EDS Copec Voltex" (vistas opc_eds, owner_eds, pse_eds) ---
Ademas de las tres vistas, cada archivo trae filas EXTRA con vista = "<vista>_eds"
y empresa = "EDS Copec Voltex": es el SUBCONJUNTO de Copec Voltex (en esa vista)
cuyos conectores estan en un sitio de la SEC asignado a una estacion de servicio
(config/eds_sitios.csv del repo de datos, columna location_id). Son filas de
detalle, NO una empresa mas: sumarlas a las de la vista duplicaria esas
transacciones/conectores (ya estan dentro de Copec Voltex). Por eso viven en una
vista aparte: quien filtra por vista == "opc" no las ve.
Los eventos no traen location_id: se cruza connector_id -> location_id con el
catalogo. Si config/eds_sitios.csv no existe, simplemente no hay filas EDS.

--- POR QUE LA FECHA ES EN HORA DE CHILE Y NO UTC ---
Los eventos se guardan en UTC. Pero cuando compares las sesiones diarias contra
los datos internos de Voltex, esos van a estar en hora de Chile. Un dia UTC no es
un dia chileno: entre las 20:00 y las 24:00 de Chile ya es el dia siguiente en
UTC, asi que agrupar por dia UTC te movia ~4 horas de sesiones al dia equivocado
y los totales no iban a calzar nunca. Por eso aca se convierte a
America/Santiago antes de sacar la fecha.
"""
from __future__ import annotations

import csv
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    TZ_CHILE = ZoneInfo("America/Santiago")
except Exception:  # pragma: no cover - si falta la base de datos de zonas
    TZ_CHILE = None

RAIZ = Path(__file__).resolve().parent.parent
DIR_DATA = Path(os.environ.get("SONDEAR_DIR_DATA", str(RAIZ / "data")))
DIR_EVENTOS = DIR_DATA / "eventos"
ARCHIVO_CATALOGO = DIR_DATA / "catalogo.csv"
SALIDA_DIARIO = DIR_DATA / "resumen_diario.csv"
SALIDA_PARQUE = DIR_DATA / "resumen_parque.csv"
# Sitios de la SEC que son estaciones de servicio (EDS) Copec Voltex. Vive en config/ del
# repo de datos, al lado de data/ (en el workflow: datos-privados/config/eds_sitios.csv).
ARCHIVO_EDS = Path(os.environ.get("RESUMIR_ARCHIVO_EDS", str(DIR_DATA.parent / "config" / "eds_sitios.csv")))
FOCO = "Copec Voltex"            # la marca de la que las EDS son un subconjunto
EMPRESA_EDS = "EDS Copec Voltex"  # nombre de la fila extra en los resumenes


def num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def kw_efectivo(fila: dict) -> float:
    """Potencia del conector para SUMAR: su parte de la potencia del cargador
    (potencia_efectiva_kw, ver sondear.potencia_del_cargador). Si el catalogo es
    anterior a esa columna, cae a la potencia nominal del conector."""
    v = fila.get("potencia_efectiva_kw")
    return num(v) if v not in (None, "") else num(fila.get("max_electric_power"))


def kwh_sesion(tipo: str, kw: float, horas: float | None) -> float:
    """kWh estimados de UNA sesion (ver "ENERGIA" arriba).

    tipo  = tipo de conector ("CCS 2", "Tipo 2", ...)
    kw    = potencia nominal del conector
    horas = tiempo ocupado; None si todavia no se sabe cuando termino (no se aplica el tope)
    """
    # 1) kWh de una sesion completa
    if tipo.startswith("CCS"):
        kwh = 29.7 if kw <= 80 else 30.1
    elif tipo == "CHAdeMO":
        kwh = 10.8
    elif tipo in ("Tipo 2", "Tipo 1", "GB/T AC"):
        kwh = 12.7
    else:
        # GB/T DC y conectores sin tipo informado: supuesto de siempre, sin tope
        return 10.0 if kw <= 22 else 26.0

    # 2) tope: no pudo entregar mas que su potencia nominal por el tiempo ocupado
    if horas is None or kw <= 0:
        return kwh
    return min(kwh, kw * horas)


def anotar_horas(eventos: list[dict]) -> None:
    """Agrega a cada evento "horas": lo que duro ese estado, es decir, el tiempo hasta el
    siguiente evento del mismo conector. Queda en None si no hay un evento posterior en
    el archivo del mes. Se recorre de atras hacia adelante porque los eventos vienen en
    orden de fecha: asi el "siguiente" de cada conector ya se vio."""
    siguiente = {}   # connector_id -> hora del evento que viene despues
    for e in reversed(eventos):
        conector = e.get("connector_id")
        try:
            hora = datetime.fromisoformat(e.get("timestamp_deteccion"))
        except (ValueError, TypeError):
            e["horas"] = None
            continue
        if hora.tzinfo is None:          # unos pocos eventos antiguos vienen sin zona: son UTC
            hora = hora.replace(tzinfo=timezone.utc)
        if conector in siguiente:
            e["horas"] = (siguiente[conector] - hora).total_seconds() / 3600
        else:
            e["horas"] = None
        siguiente[conector] = hora


def leer_csv(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def fecha_chile(ts: str) -> str | None:
    """'2026-09-01T23:30:00+00:00' -> '2026-09-01' en hora de Chile."""
    try:
        dt = datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if TZ_CHILE is not None:
        dt = dt.astimezone(TZ_CHILE)
    return dt.date().isoformat()


# columna del CSV donde vive cada vista, y como se llama en el resumen
VISTAS = {"opc": "operador_agrupado", "owner": "owner_agrupado", "pse": "pse_agrupado"}


def sitios_eds() -> set[str]:
    """location_id de la SEC asignados a una EDS (filas con location_id vacio = EDS sin sitio SEC)."""
    return {f["location_id"].strip() for f in leer_csv(ARCHIVO_EDS) if (f.get("location_id") or "").strip()}


def ubicacion_por_conector() -> dict[str, str]:
    """connector_id -> location_id, segun el catalogo (los eventos no traen location_id)."""
    return {f.get("connector_id"): (f.get("location_id") or "").strip() for f in leer_csv(ARCHIVO_CATALOGO)}


def es_foco(empresa: str) -> bool:
    """Mismo criterio que el visor: el nombre contiene "Copec Voltex" (sin importar mayusculas)."""
    return FOCO.upper() in str(empresa or "").upper()


def resumen_diario() -> list[dict]:
    conteo = defaultdict(int)       # transacciones de cada grupo
    energia = defaultdict(float)    # kWh estimados de cada grupo
    eds = sitios_eds()
    ubicacion = ubicacion_por_conector() if eds else {}
    if DIR_EVENTOS.exists():
        for ruta in sorted(DIR_EVENTOS.glob("*.csv")):
            eventos = leer_csv(ruta)
            anotar_horas(eventos)
            for e in eventos:
                if e.get("estado_nuevo") != "OCUPADO":
                    continue
                # Las primeras lecturas NO son transacciones: es la primera vez
                # que el script ve ese conector, no significa que alguien enchufo.
                if e.get("estado_anterior") == "PRIMERA_LECTURA":
                    continue
                fecha = fecha_chile(e.get("timestamp_deteccion"))
                if not fecha:
                    continue
                tramo = e.get("tramo_potencia") or "desconocido"
                tipo = e.get("power_type") or "desconocido"
                kwh = kwh_sesion((e.get("standard") or "").strip(), num(e.get("max_electric_power")), e["horas"])
                en_eds = ubicacion.get(e.get("connector_id")) in eds
                for vista, columna in VISTAS.items():
                    # Los eventos viejos (anteriores a las tres vistas) no traen
                    # owner ni pse: en ese caso se cae a la vista OPC.
                    empresa = (e.get(columna) or e.get("operador_agrupado")
                               or e.get("operator_name") or "Sin informar")
                    # fila en blanco ("") = total AC+DC, ademas de la fila del tipo
                    for power_type in ("", tipo):
                        grupo = (vista, fecha, empresa, tramo, power_type)
                        conteo[grupo] += 1
                        energia[grupo] += kwh
                        # Fila EXTRA (subconjunto de Copec Voltex), en su propia vista "<vista>_eds".
                        if en_eds and es_foco(empresa):
                            grupo_eds = (vista + "_eds", fecha, EMPRESA_EDS, tramo, power_type)
                            conteo[grupo_eds] += 1
                            energia[grupo_eds] += kwh

    filas = [{"vista": v, "fecha": f, "empresa": o, "tramo_potencia": t,
              "power_type": tp, "transacciones": n,
              "energia_kwh": round(energia[(v, f, o, t, tp)], 1)}
             for (v, f, o, t, tp), n in conteo.items()]
    filas.sort(key=lambda r: (r["vista"], r["fecha"], -r["transacciones"]))
    return filas


def resumen_parque() -> list[dict]:
    por_grupo = defaultdict(lambda: {"sitios": set(), "conectores": 0, "kw": 0.0})
    eds = sitios_eds()
    for fila in leer_csv(ARCHIVO_CATALOGO):
        if str(fila.get("activo")) != "1":
            continue
        tipo = fila.get("power_type") or "desconocido"
        en_eds = (fila.get("location_id") or "").strip() in eds
        for vista, columna in VISTAS.items():
            empresa = (fila.get(columna) or fila.get("operador_agrupado")
                       or fila.get("operator_name") or "Sin informar")
            # Grupos a los que suma este conector: su empresa y, si es una EDS de Copec Voltex,
            # tambien la fila EXTRA "EDS Copec Voltex" (vista "<vista>_eds", ver el docstring).
            grupos = [(vista, empresa)]
            if en_eds and es_foco(empresa):
                grupos.append((vista + "_eds", EMPRESA_EDS))
            # fila en blanco ("") = total AC+DC, ademas de la fila del tipo
            for v, emp in grupos:
                for power_type in ("", tipo):
                    d = por_grupo[(v, emp, power_type)]
                    d["sitios"].add(fila.get("location_id"))
                    d["conectores"] += 1
                    d["kw"] += kw_efectivo(fila)   # potencia por cargador, no la suma nominal

    filas = [{"vista": v, "empresa": e, "power_type": tp, "sitios": len(d["sitios"]),
              "conectores": d["conectores"], "kw": round(d["kw"])}
             for (v, e, tp), d in por_grupo.items()]
    filas.sort(key=lambda r: (r["vista"], r["power_type"], -r["conectores"]))
    return filas


def escribir(ruta: Path, columnas: list[str], filas: list[dict]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas)
        w.writeheader()
        w.writerows(filas)


def main() -> int:
    if TZ_CHILE is None:
        print("AVISO: no se encontro la base de datos de zonas horarias, se usa UTC. "
              "Instala 'tzdata' (pip install tzdata) para que las fechas queden en "
              "hora de Chile.", file=sys.stderr)

    diario = resumen_diario()
    parque = resumen_parque()

    escribir(SALIDA_DIARIO,
             ["vista", "fecha", "empresa", "tramo_potencia", "power_type", "transacciones",
              "energia_kwh"], diario)
    escribir(SALIDA_PARQUE,
             ["vista", "empresa", "power_type", "sitios", "conectores", "kw"], parque)

    # Los totales de abajo usan solo la fila power_type="" (el total AC+DC) para
    # no contar cada transaccion/conector tres veces (total + AC + DC).
    dias = len({r["fecha"] for r in diario})
    total_opc = sum(r["transacciones"] for r in diario if r["vista"] == "opc" and r["power_type"] == "")
    print(f"resumen_diario.csv: {len(diario)} filas ({dias} dias, {total_opc} transacciones por vista)")
    for v in VISTAS:
        n = sum(r["conectores"] for r in parque if r["vista"] == v and r["power_type"] == "")
        emp = len([r for r in parque if r["vista"] == v and r["power_type"] == ""])
        print(f"  vista {v:6}: {emp:3} empresas, {n} conectores activos")
    tx_eds = sum(r["transacciones"] for r in diario if r["vista"] == "opc_eds" and r["power_type"] == "")
    con_eds = sum(r["conectores"] for r in parque if r["vista"] == "opc_eds" and r["power_type"] == "")
    print(f"  {EMPRESA_EDS} (vista opc_eds, subconjunto de {FOCO}): {tx_eds} transacciones, "
          f"{con_eds} conectores activos ({len(sitios_eds())} sitios SEC en {ARCHIVO_EDS.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
