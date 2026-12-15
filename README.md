# V1_PPMM_GX — robot de sondeo de cargadores públicos

Robot que consulta cada minuto la API pública de la SEC (`https://cargadorespublicos.cl/api/data`, Plataforma de
Interoperabilidad) y arma el histórico de estados, precios y resúmenes que usa el visor comercial.

Este repositorio es **público** y contiene **solo código**. Los datos se guardan en un repositorio **privado**
aparte (ver «Datos en un repositorio privado»).

## Cómo funciona

1. **Despertador** (`apps-script/disparar_sondeo.gs`): un activador de Google Apps Script llama cada minuto al
   workflow `sondear.yml`. Se usa porque el `schedule` de GitHub Actions se atrasa o se salta bajo carga; el cron
   propio de `sondear.yml` (una vez por hora) queda solo como respaldo.
2. **Sondeo** (`scripts/sondear.py`, workflow `sondear.yml`): baja la API, compara contra el estado anterior y escribe
   en el repositorio de datos:
   - `data/catalogo.csv`: una fila por conector, con su estado actual (se reescribe en cada corrida).
   - `data/eventos/AAAA-MM.csv`: una fila por cada cambio de estado (solo se agregan filas).
   - `data/corridas.csv`: una fila por corrida, exitosa o fallida.
   - `data/tarifas_cambios.csv`: historial de precios (paso aislado: si falla, el sondeo sigue).
   - `data/cobertura_diaria.csv`: días con huecos del sondeo (paso aislado, lógica en `scripts/cobertura.py`).
   - `snapshots/AAAA-MM-DD/HHMM.json.gz`: la respuesta cruda, cuando hubo algún cambio o cada 5 minutos.
3. **Resumen** (`scripts/resumir.py`, workflow `resumir.yml`, cada 30 min): arma `resumen_diario.csv` y
   `resumen_parque.csv` y los guarda en la rama `resumen` del repositorio de datos. Si existe
   `config/eds_sitios.csv` en el repositorio de datos, agrega filas «EDS Copec Voltex» (subconjunto de Copec Voltex
   en estaciones de servicio) en vistas aparte (`opc_eds`, `owner_eds`, `pse_eds`), para no duplicar totales.
4. **Mantenimiento**:
   - `chequeo_salud.yml` (cada 30 min, `scripts/chequeo_salud.py`): revisa que el sondeo siga corriendo y actualiza
     `ESTADO.md`. Además evita que GitHub apague los workflows por 60 días sin actividad.
   - `limpiar.yml` (diario, `scripts/limpiar_crudos.py`): borra los snapshots crudos más antiguos que el plazo de
     retención.
   - `compactar_privado.yml` (día 1 de cada mes): publica un respaldo del mes como Release del repositorio privado y
     reinicia su historial de git dejando solo el contenido actual.

## Reglas principales

- **Transacción** = un evento con `estado_nuevo = OCUPADO`, sin contar `estado_anterior = PRIMERA_LECTURA`.
- Los timestamps se guardan en **UTC**; los resúmenes cuentan los días en **hora de Chile**.
- La marca de cada conector se agrupa con `config/mapeo_operadores.csv` y `config/palabras_clave_marca.csv` del
  repositorio de datos (se aplican al sondear).
- Potencia por cargador: la potencia de un cargador se reparte entre sus conectores (`potencia_efectiva_kw`).

El detalle de cada regla está explicado en los comentarios al inicio de `scripts/sondear.py`.

## Datos en un repositorio privado

Los workflows guardan todo en un repositorio privado cuando están configurados:

- Variable del repositorio `PRIVATE_REPO`: `dueño/nombre` del repositorio privado de datos.
- Secreto `PRIVATE_REPO_TOKEN`: token con permiso de escritura (Contents: Read and write) sobre ese repositorio.

Si no están configurados, los datos quedan en `data/` y `snapshots/` de este mismo repositorio, que es público.

## Desarrollo

```bash
pip install -r requirements.txt pytest
python -m pytest -q
```

`scripts/reconstruir_tarifas.py` es una herramienta de una sola vez: reconstruye el historial de precios desde los
snapshots crudos que existan (ver sus instrucciones al inicio del archivo).
