"""
Pruebas de las filas "EDS Copec Voltex" de resumir.py (vistas opc_eds, owner_eds, pse_eds), sin red.
Corre con: python tests/test_resumir_eds.py   (o con pytest)

Escenario: 4 conectores en 3 sitios.
  - conector 1 y 2: sitio 10, Copec Voltex, es una EDS (esta en eds_sitios.csv)
  - conector 3:     sitio 20, Copec Voltex, NO es EDS (ej. un mall)
  - conector 4:     sitio 30, otra empresa, aparece en eds_sitios.csv por error -> no debe contar
"""
import csv
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import resumir  # noqa: E402


def escribir_csv(ruta, columnas, filas):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas)
        w.writeheader()
        w.writerows(filas)


def armar_datos(carpeta: Path, con_eds=True):
    """Deja catalogo, eventos y (opcional) eds_sitios.csv en carpeta/data y carpeta/config."""
    cat = [
        {"connector_id": 1, "location_id": 10, "operador_agrupado": "Copec Voltex", "owner_agrupado": "Copec Voltex",
         "pse_agrupado": "Copec Voltex", "power_type": "DC", "max_electric_power": 180, "activo": 1, "potencia_efectiva_kw": 90},
        {"connector_id": 2, "location_id": 10, "operador_agrupado": "Copec Voltex", "owner_agrupado": "Copec Voltex",
         "pse_agrupado": "Copec Voltex", "power_type": "AC", "max_electric_power": 22, "activo": 1, "potencia_efectiva_kw": 22},
        {"connector_id": 3, "location_id": 20, "operador_agrupado": "Copec Voltex", "owner_agrupado": "Inmobiliaria X",
         "pse_agrupado": "Copec Voltex", "power_type": "AC", "max_electric_power": 7, "activo": 1, "potencia_efectiva_kw": 7},
        {"connector_id": 4, "location_id": 30, "operador_agrupado": "Enel", "owner_agrupado": "Enel",
         "pse_agrupado": "Enel", "power_type": "DC", "max_electric_power": 50, "activo": 1, "potencia_efectiva_kw": 50},
    ]
    escribir_csv(carpeta / "data" / "catalogo.csv", list(cat[0].keys()), cat)

    def ev(cid, ts, anterior="DISPONIBLE"):
        c = next(x for x in cat if x["connector_id"] == cid)
        return {"timestamp_deteccion": ts, "connector_id": cid, "estado_anterior": anterior, "estado_nuevo": "OCUPADO",
                "operador_agrupado": c["operador_agrupado"], "owner_agrupado": c["owner_agrupado"],
                "pse_agrupado": c["pse_agrupado"], "tramo_potencia": "150", "power_type": c["power_type"]}
    eventos = [
        ev(1, "2026-12-10T15:00:00+00:00"), ev(1, "2026-12-10T16:00:00+00:00"),   # 2 tx EDS DC
        ev(2, "2026-12-10T17:00:00+00:00"),                                        # 1 tx EDS AC
        ev(2, "2026-12-10T12:00:00+00:00", anterior="PRIMERA_LECTURA"),           # no es transaccion
        ev(3, "2026-12-10T18:00:00+00:00"),                                        # Copec Voltex, no EDS
        ev(4, "2026-12-10T19:00:00+00:00"),                                        # Enel en "EDS" -> no cuenta
    ]
    escribir_csv(carpeta / "data" / "eventos" / "2026-12.csv", list(eventos[0].keys()), eventos)

    if con_eds:
        escribir_csv(carpeta / "config" / "eds_sitios.csv", ["eds", "location_id"],
                     [{"eds": "10024", "location_id": 10}, {"eds": "40390", "location_id": 30},
                      {"eds": "20852", "location_id": ""}])   # EDS sin sitio SEC: se ignora


def correr(carpeta: Path):
    """Apunta resumir.py a la carpeta de prueba, corre los dos resumenes y restaura las rutas."""
    originales = (resumir.DIR_EVENTOS, resumir.ARCHIVO_CATALOGO, resumir.ARCHIVO_EDS)
    resumir.DIR_EVENTOS = carpeta / "data" / "eventos"
    resumir.ARCHIVO_CATALOGO = carpeta / "data" / "catalogo.csv"
    resumir.ARCHIVO_EDS = carpeta / "config" / "eds_sitios.csv"
    try:
        return resumir.resumen_diario(), resumir.resumen_parque()
    finally:
        resumir.DIR_EVENTOS, resumir.ARCHIVO_CATALOGO, resumir.ARCHIVO_EDS = originales


def tx(diario, vista, empresa, power_type=""):
    return sum(r["transacciones"] for r in diario
               if r["vista"] == vista and r["empresa"] == empresa and r["power_type"] == power_type)


def test_filas_eds_en_resumen_diario():
    with tempfile.TemporaryDirectory() as t:
        armar_datos(Path(t))
        diario, _ = correr(Path(t))
    # La vista normal NO cambia: Copec Voltex tiene sus 4 transacciones y Enel la suya.
    assert tx(diario, "opc", "Copec Voltex") == 4
    assert tx(diario, "opc", "Enel") == 1
    assert not any(r["empresa"] == resumir.EMPRESA_EDS for r in diario if r["vista"] == "opc")
    # La fila EDS es el subconjunto: solo el sitio 10 (3 tx: 2 DC + 1 AC), sin el Enel del sitio 30.
    assert tx(diario, "opc_eds", resumir.EMPRESA_EDS) == 3
    assert tx(diario, "opc_eds", resumir.EMPRESA_EDS, "DC") == 2
    assert tx(diario, "opc_eds", resumir.EMPRESA_EDS, "AC") == 1
    # En las otras vistas el subconjunto se calcula con la empresa de ESA vista.
    assert tx(diario, "owner_eds", resumir.EMPRESA_EDS) == 3
    assert tx(diario, "pse_eds", resumir.EMPRESA_EDS) == 3
    assert {r["empresa"] for r in diario if r["vista"].endswith("_eds")} == {resumir.EMPRESA_EDS}
    print("OK: resumen_diario.csv trae las filas EDS en vistas aparte, sin tocar las vistas normales")


def test_filas_eds_en_resumen_parque():
    with tempfile.TemporaryDirectory() as t:
        armar_datos(Path(t))
        _, parque = correr(Path(t))
    fila = {(r["vista"], r["empresa"], r["power_type"]): r for r in parque}
    eds = fila[("opc_eds", resumir.EMPRESA_EDS, "")]
    assert (eds["sitios"], eds["conectores"], eds["kw"]) == (1, 2, 112), eds
    cv = fila[("opc", "Copec Voltex", "")]
    assert (cv["sitios"], cv["conectores"], cv["kw"]) == (2, 3, 119), cv   # la vista normal sigue igual
    assert ("opc_eds", "Enel", "") not in fila
    print("OK: resumen_parque.csv trae la fila EDS (sitios, conectores y kW del subconjunto)")


def test_sin_archivo_eds_no_hay_filas_eds():
    with tempfile.TemporaryDirectory() as t:
        armar_datos(Path(t), con_eds=False)
        diario, parque = correr(Path(t))
    assert not any(r["vista"].endswith("_eds") for r in diario + parque)
    assert tx(diario, "opc", "Copec Voltex") == 4
    print("OK: sin config/eds_sitios.csv los resumenes quedan como siempre")


if __name__ == "__main__":
    test_filas_eds_en_resumen_diario()
    test_filas_eds_en_resumen_parque()
    test_sin_archivo_eds_no_hay_filas_eds()
