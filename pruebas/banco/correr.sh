#!/bin/bash
# Mide en un Mac, todo dentro de una carpeta de pruebas. Uso: correr.sh "CARPETA DE PRUEBAS" "CARPETA DEL PROGRAMA" PASO [argumentos]
# La carpeta de pruebas ya tiene descargas/, modelos/ y paquetes/, y paquetes2/ con mlx-audio si se prueban Qwen3-ASR o Mega-ASR.
P="$1"; APP="$2"; shift 2
export TMPDIR="$P/tmp" HF_HOME="$P/cache/hf" XDG_CACHE_HOME="$P/cache" PYTHONPYCACHEPREFIX="$P/cache/pyc" PYTHONPATH="$P/paquetes:$P/paquetes2" HF_HUB_OFFLINE=1
export MODELO_ACTUAL="$(ls -d "$APP"/runtime/modelos/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/*/ | head -1)"
exec caffeinate -i "$(ls "$APP"/runtime/python/cpython-3.12*/bin/python3.12 | head -1)" "$(dirname "$0")/banco.py" "$P" "$@"
