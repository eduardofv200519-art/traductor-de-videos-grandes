"""Arma «Traductor de videos.zip», listo para compartir. Uso: empaquetar.py CARPETA_DE_DESTINO"""
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ARCHIVOS = ("Iniciar en Windows.bat", "Iniciar en Mac o Linux.command", "LEEME.txt", "LICENCIAS.txt", "app.py", "aspecto.py", "motor.py",
            "cohere.py", "convertir.py", "requirements.txt")

destino = Path(sys.argv[1]).resolve() / "Traductor de videos.zip"
temporal = destino.with_suffix(".tmp")
with zipfile.ZipFile(temporal, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for nombre in ARCHIVOS:
        datos = (RAIZ / nombre).read_bytes()
        if nombre in ("LEEME.txt", "LICENCIAS.txt"):   # para que el Bloc de notas lo muestre bien
            datos = ("\ufeff" + datos.decode("utf-8-sig")).replace("\r\n", "\n").replace("\n", "\r\n").encode()
        info = zipfile.ZipInfo.from_file(RAIZ / nombre, f"Traductor de videos/{nombre}")
        info.create_system = 3   # para que Mac conserve el permiso de ejecución del iniciador
        info.external_attr = (0o100755 if nombre.endswith(".command") else 0o100644) << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, datos)
temporal.replace(destino)
print(destino)
