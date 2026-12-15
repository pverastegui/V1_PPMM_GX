"""
Pruebas de la potencia por cargador (sondear.potencia_del_cargador) y de su uso en resumir.py, sin red.
Los casos salen de cargadores reales de la SEC (snapshot del 4-dic-2026).
Corre con: python tests/test_potencia_cargador.py
"""
import csv
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import resumir  # noqa: E402
import sondear  # noqa: E402


def evse(declarada, conectores, simultanea=True):
    """Un cargador con la forma de la API: conectores = lista de kW nominales."""
    return {
        "evse_uid": 1, "max_electric_power": declarada, "permite_carga_simultanea": simultanea,
        "connectors": [{"connector_id": 100 + i, "max_electric_power": kw} for i, kw in enumerate(conectores)],
    }


def cerca(a, b):
    return abs(a - b) < 1e-6


def test_dos_conectores_de_180_en_cargador_de_191():
    """El ejemplo tipico de Copec Voltex (INFYPOWER): 180 + 180 kW, cargador de 191 kW."""
    p = sondear.potencia_del_cargador(evse(191, [180, 180]))
    assert cerca(p["potencia"], 191) and not p["inconsistente"]
    assert cerca(p["por_conector"]["100"], 95.5) and cerca(p["por_conector"]["101"], 95.5)
    print("OK: 180 + 180 kW en un cargador de 191 kW -> 95,5 kW cada conector")


def test_reparto_proporcional_con_conectores_distintos():
    """ABB Terra 53: 22 (AC) + 50 + 50 (DC), cargador de 72 kW. La suma por conector da el cargador."""
    p = sondear.potencia_del_cargador(evse(72, [22, 50, 50]))
    assert cerca(p["potencia"], 72)
    assert cerca(p["por_conector"]["100"], 72 * 22 / 122)
    assert cerca(sum(p["por_conector"].values()), 72)
    print("OK: el reparto es proporcional y suma exactamente la potencia del cargador")


def test_declarada_mayor_que_la_suma_usa_la_suma():
    """Si el cargador declara mas que sus conectores juntos, manda la suma de los conectores."""
    p = sondear.potencia_del_cargador(evse(44, [7.4, 7.4]))
    assert cerca(p["potencia"], 14.8)
    print("OK: un cargador no entrega mas que la suma de sus conectores")


def test_sin_carga_simultanea_usa_el_conector_mas_potente():
    p = sondear.potencia_del_cargador(evse(160, [150, 50], simultanea=False))
    assert cerca(p["potencia"], 150)
    assert cerca(sum(p["por_conector"].values()), 150)
    print("OK: sin carga simultanea, el cargador entrega a lo mas su conector mas potente")


def test_declarada_inconsistente_usa_al_menos_el_conector_mas_potente():
    """Enel X Station: declara 60 kW con dos conectores de 150 kW (probable error de registro)."""
    p = sondear.potencia_del_cargador(evse(60, [150, 150]))
    assert p["inconsistente"] and cerca(p["potencia"], 150)
    print("OK: si declara menos que su propio conector, se usa al menos ese conector y se marca")


def test_cargador_sin_conectores_no_rompe():
    p = sondear.potencia_del_cargador({"max_electric_power": 22, "connectors": []})
    assert p["potencia"] == 0 and p["por_conector"] == {}
    print("OK: un cargador sin conectores no rompe")


def test_aplanar_escribe_las_columnas_nuevas():
    loc = {"location_id": 1, "name": "COPEC Placilla", "OPC": {"normalized_name": "COPEC S.A."},
           "owner": {"name": "COPEC S.A."}, "evses": [evse(191, [180, 180])]}
    for c in loc["evses"][0]["connectors"]:
        c.update({"status": "DISPONIBLE", "standard": "CCS 2", "power_type": "DC"})
    fila = sondear.aplanar([loc], {})["100"]
    assert fila["max_electric_power"] == 180                       # la nominal no cambia
    assert fila["potencia_cargador_declarada_kw"] == 191
    assert fila["potencia_cargador_kw"] == 191
    assert cerca(fila["potencia_efectiva_kw"], 95.5)
    assert fila["potencia_cargador_inconsistente"] == 0
    assert "potencia_efectiva_kw" in sondear.COLUMNAS_CATALOGO
    # Las columnas nuevas van al final: las existentes no se mueven de lugar.
    assert sondear.COLUMNAS_CATALOGO[-4:] == ["potencia_cargador_declarada_kw", "potencia_cargador_kw",
                                              "potencia_efectiva_kw", "potencia_cargador_inconsistente"]
    print("OK: el catalogo guarda la potencia del cargador y la efectiva de cada conector")


def test_resumen_parque_suma_la_potencia_efectiva():
    """resumir.py suma potencia_efectiva_kw; con un catalogo viejo (sin la columna) cae a la nominal."""
    with tempfile.TemporaryDirectory() as t:
        ruta = Path(t) / "catalogo.csv"
        cols = ["connector_id", "location_id", "operador_agrupado", "power_type", "max_electric_power",
                "activo", "potencia_efectiva_kw"]
        with ruta.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerow({"connector_id": 1, "location_id": 1, "operador_agrupado": "Copec Voltex", "power_type": "DC",
                        "max_electric_power": 180, "activo": 1, "potencia_efectiva_kw": 95.5})
            w.writerow({"connector_id": 2, "location_id": 1, "operador_agrupado": "Copec Voltex", "power_type": "DC",
                        "max_electric_power": 180, "activo": 1, "potencia_efectiva_kw": 95.5})
            w.writerow({"connector_id": 3, "location_id": 2, "operador_agrupado": "Otro", "power_type": "AC",
                        "max_electric_power": 22, "activo": 1, "potencia_efectiva_kw": ""})   # catalogo viejo
        original = resumir.ARCHIVO_CATALOGO
        resumir.ARCHIVO_CATALOGO = ruta
        try:
            filas = resumir.resumen_parque()
        finally:
            resumir.ARCHIVO_CATALOGO = original
    total = {r["empresa"]: r["kw"] for r in filas if r["vista"] == "opc" and r["power_type"] == ""}
    assert total == {"Copec Voltex": 191, "Otro": 22}, total
    print("OK: resumen_parque.csv suma la potencia por cargador (y cae a la nominal si falta)")


if __name__ == "__main__":
    test_dos_conectores_de_180_en_cargador_de_191()
    test_reparto_proporcional_con_conectores_distintos()
    test_declarada_mayor_que_la_suma_usa_la_suma()
    test_sin_carga_simultanea_usa_el_conector_mas_potente()
    test_declarada_inconsistente_usa_al_menos_el_conector_mas_potente()
    test_cargador_sin_conectores_no_rompe()
    test_aplanar_escribe_las_columnas_nuevas()
    test_resumen_parque_suma_la_potencia_efectiva()
    print("\nTodas las pruebas pasaron.")
