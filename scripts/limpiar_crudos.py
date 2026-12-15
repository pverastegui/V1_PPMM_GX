#!/usr/bin/env python3
"""
Borra las carpetas de snapshots crudos mas viejas que DIAS_RETENCION.
"""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DIAS_RETENCION = int(os.environ.get("LIMPIAR_DIAS_RETENCION", "60"))

RAIZ = Path(__file__).resolve().parent.parent
_dir_snapshots_env = os.environ.get("SONDEAR_DIR_SNAPSHOTS")
DIR_SNAPSHOTS = Path(_dir_snapshots_env) if _dir_snapshots_env else (RAIZ / "snapshots")


def main() -> int:
    if not DIR_SNAPSHOTS.exists():
        print("No hay carpeta snapshots/ todavia, nada que limpiar.")
        return 0

    corte = (datetime.now(timezone.utc) - timedelta(days=DIAS_RETENCION)).date()
    borradas = 0
    mb_liberados = 0.0

    for carpeta in sorted(DIR_SNAPSHOTS.iterdir()):
        if not carpeta.is_dir():
            continue
        try:
            fecha = datetime.strptime(carpeta.name, "%Y-%m-%d").date()
        except ValueError:
            print(f"Se ignora '{carpeta.name}' (no tiene formato de fecha).")
            continue

        if fecha < corte:
            mb = sum(f.stat().st_size for f in carpeta.rglob("*")) / 1e6
            shutil.rmtree(carpeta)
            borradas += 1
            mb_liberados += mb
            print(f"Borrada {carpeta.name} ({mb:.1f} MB)")

    if borradas == 0:
        print(f"Nada mas viejo que {DIAS_RETENCION} dias (corte: {corte}).")
    else:
        print(f"Total: {borradas} carpetas, {mb_liberados:.1f} MB liberados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
