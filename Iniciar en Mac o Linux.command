#!/bin/bash
# Iniciador para Mac y Linux
set -e
cd "$(dirname "$0")"
RT="$PWD/runtime"
export UV_CACHE_DIR="$RT/cache" UV_PYTHON_INSTALL_DIR="$RT/python" HF_HOME="$RT/modelos"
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
  mkdir -p "$RT"
  curl -fL --retry 3 "https://github.com/astral-sh/uv/releases/download/0.14.0/$P.tar.gz" | tar xz -C "$RT" --strip-components 1
fi
echo "Abriendo el traductor. No cierres esta ventana mientras lo uses."
exec "$RT/uv" run --no-project --managed-python --python 3.12 --with-requirements requirements.txt app.py "$@"
