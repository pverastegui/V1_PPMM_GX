"""
Pruebas de la energia estimada de resumir.py (columna energia_kwh), sin red.
Corre con: python tests/test_resumir_energia.py   (o con pytest)
"""
import csv
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import resumir  # noqa: E402


def test_kwh_de_una_sesion():
    # Sesion larga: vale los kWh de una sesion completa.
    assert resumir.kwh_sesion("CCS 2", 180, 40 / 60) == 30.1
    assert resumir.kwh_sesion("CCS 2", 60, 1) == 29.7
    assert resumir.kwh_sesion("CHAdeMO", 50, 1) == 10.8
    assert resumir.kwh_sesion("Tipo 2", 22, 3) == 12.7
    # Sesion corta: vale lo maximo que el conector pudo entregar (180 kW x 5 min = 15 kWh).
    assert round(resumir.kwh_sesion("CCS 2", 180, 5 / 60), 6) == 15
    assert round(resumir.kwh_sesion("Tipo 2", 7.4, 0.5), 6) == 3.7
    # Limite entre los dos grupos de CCS: 80 kW va con el grupo menor.
    assert resumir.kwh_sesion("CCS 2", 80, 5) == 29.7
    assert resumir.kwh_sesion("CCS 2", 100, 5) == 30.1
    # Sin duracion o sin potencia conocida no se aplica el tope.
    assert resumir.kwh_sesion("CCS 2", 180, None) == 30.1
    assert resumir.kwh_sesion("Tipo 2", 0, 0.1) == 12.7
    # GB/T DC y sin tipo informado: igual que antes, sin tope.
    assert resumir.kwh_sesion("GB/T DC", 60, 0.01) == 26
    assert resumir.kwh_sesion("", 7, 0.01) == 10


def test_horas_hasta_el_siguiente_evento_del_mismo_conector():
    eventos = [
        {"connector_id": "1", "timestamp_deteccion": "2026-12-10T15:00:00+00:00"},
        {"connector_id": "2", "timestamp_deteccion": "2026-12-10T15:10:00+00:00"},   # otro conector: no corta al 1
        {"connector_id": "1", "timestamp_deteccion": "2026-12-10T15:30:00+00:00"},
    ]
    resumir.anotar_horas(eventos)
    assert [e["horas"] for e in eventos] == [0.5, None, None]
    # Los eventos antiguos sin zona horaria se leen como UTC (existen en septiembre de 2026).
    eventos = [
        {"connector_id": "1", "timestamp_deteccion": "2026-09-07T15:05:00"},
        {"connector_id": "1", "timestamp_deteccion": "2026-09-07T16:05:00+00:00"},
    ]
    resumir.anotar_horas(eventos)
    assert eventos[0]["horas"] == 1


def test_energia_en_resumen_diario():
    columnas = ["timestamp_deteccion", "connector_id", "estado_anterior", "estado_nuevo", "standard",
                "max_electric_power", "power_type", "tramo_potencia", "operador_agrupado"]
    filas = [
        ["2026-12-10T15:00:00+00:00", 1, "DISPONIBLE", "OCUPADO", "CCS 2", 180, "DC", "150", "X"],     # 5 min -> 15
        ["2026-12-10T15:05:00+00:00", 1, "OCUPADO", "DISPONIBLE", "CCS 2", 180, "DC", "150", "X"],
        ["2026-12-10T16:00:00+00:00", 1, "DISPONIBLE", "OCUPADO", "CCS 2", 180, "DC", "150", "X"],     # 1 h -> 30,1
        ["2026-12-10T17:00:00+00:00", 1, "OCUPADO", "DISPONIBLE", "CCS 2", 180, "DC", "150", "X"],
    ]
    original = resumir.DIR_EVENTOS, resumir.ARCHIVO_CATALOGO, resumir.ARCHIVO_EDS
    with tempfile.TemporaryDirectory() as t:
        resumir.DIR_EVENTOS = Path(t)
        resumir.ARCHIVO_CATALOGO = resumir.ARCHIVO_EDS = Path(t) / "no_existe" / "x.csv"
        with (Path(t) / "2026-12.csv").open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([columnas] + filas)
        try:
            diario = resumir.resumen_diario()
        finally:
            resumir.DIR_EVENTOS, resumir.ARCHIVO_CATALOGO, resumir.ARCHIVO_EDS = original
    opc = {r["power_type"]: (r["transacciones"], r["energia_kwh"]) for r in diario if r["vista"] == "opc"}
    assert opc == {"": (2, 45.1), "DC": (2, 45.1)}, opc


if __name__ == "__main__":
    test_kwh_de_una_sesion()
    test_horas_hasta_el_siguiente_evento_del_mismo_conector()
    test_energia_en_resumen_diario()
    print("OK: energia de resumir.py")
