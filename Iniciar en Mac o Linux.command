#!/bin/bash
# Iniciador para Mac y Linux
set -e
cd "$(dirname "$0")"
RT="$PWD/runtime"
# Todo se queda en esta carpeta, también lo temporal: al borrarla no queda nada en la computadora.
export UV_CACHE_DIR="$RT/cache" UV_PYTHON_INSTALL_DIR="$RT/python" UV_PYTHON_INSTALL_BIN=0 HF_HOME="$RT/modelos" TMPDIR="$RT/tmp"
rm -rf "$TMPDIR"
mkdir -p "$TMPDIR"
if [ ! -x "$RT/uv" ]; then
  echo "Preparando el programa por primera vez. Tarda unos minutos..."
  M="$(uname -m)"
  # Una Terminal abierta con Rosetta dice «x86_64» aunque el chip sea Apple.
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ] && M=arm64
  case "$(uname -s)-$M" in
    Darwin-arm64)  P=uv-aarch64-apple-darwin ;;
    Darwin-x86_64) P=uv-x86_64-apple-darwin ;;
    Linux-x86_64)  P=uv-x86_64-unknown-linux-gnu ;;
    Linux-aarch64) P=uv-aarch64-unknown-linux-gnu ;;
    *) echo "Este sistema no es compatible."; exit 1 ;;
  esac
  curl -fL --retry 3 "https://github.com/astral-sh/uv/releases/download/0.14.0/$P.tar.gz" | tar xz -C "$RT" --strip-components 1
fi
python() { ls -d "$RT"/python/cpython-3.12*/bin/python3.12 2>/dev/null | head -1; }
# Lo que necesita se instala una vez, y otra solo si cambia la lista.
if [ ! -x "$(python)" ] || ! cmp -s requirements.txt "$RT/paquetes/instalado.txt"; then
  echo "Instalando lo que necesita. Solo pasa la primera vez o al actualizarlo..."
  rm -rf "$RT/paquetes"
  "$RT/uv" python install 3.12
  "$RT/uv" pip install --managed-python --python 3.12 --target "$RT/paquetes" --compile-bytecode -r requirements.txt
  cp requirements.txt "$RT/paquetes/instalado.txt"
  rm -rf "$UV_CACHE_DIR"   # ya está instalado: no hace falta guardarlo dos veces
fi
echo "Abriendo el traductor. No cierres esta ventana mientras lo uses."
export PYTHONPATH="$RT/paquetes"
exec "$(python)" app.py "$@"
