"""Los dos modelos de verdad, en un Mac con chip Apple: pausar, continuar y volver a escuchar da el mismo texto, y al
acabar sueltan la memoria. La ventana escucha en un hilo nuevo cada vez, así que aquí también.
Uso, con el Python y las variables del iniciador: probar_dos_modelos.py CARPETA AUDIO.wav (con cuatro minutos o más hablados)"""
import os, subprocess, sys, threading, time, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import motor

W, AUDIO = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
W.mkdir(parents=True, exist_ok=True)
motor.MINUTOS_POR_TROZO = 1
corto = W / "corto.wav"
with wave.open(str(AUDIO)) as a, wave.open(str(corto), "wb") as b:
    b.setparams(a.getparams()), b.writeframes(a.readframes(4 * 60 * a.getframerate()))


def memoria() -> float:
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True).stdout) / 1e6


def escuchar(carpeta: str, parar: float = 2.0) -> list | float:
    """Un hilo nuevo, como al pulsar «Empezar» o «Continuar». «parar»: por qué parte se pulsa «Pausar». Devuelve las
    líneas o, si se paró, el segundo en el que se quedó."""
    avisos, alto, salida = [], threading.Event(), []

    def tarea():
        video = motor.analizar(corto)
        p = motor.Proyecto(video, video.origenes()[0], "large-v3-turbo", "Latinoamérica", W / carpeta)
        try:
            p.obtener_texto(avisos.append, lambda parte: parte > parar and "Escuchando" in avisos[-1] and alto.set(), alto)
            salida.append([(l.texto, round(l.inicio, 2), round(l.fin, 2), l.dudosa) for l in p.lineas])
        except motor.Cancelado:
            salida.append(p.estado.get("escuchado", 0) / 16000)

    t, hilo = time.time(), threading.Thread(target=tarea)
    hilo.start(), hilo.join()
    raros = [a for a in avisos if "OJO" in a or "falló" in a or "No se pudo" in a]
    assert salida and not raros, f"{carpeta}: {raros or 'el hilo se cayó'}"
    print(f"{carpeta}: {time.time() - t:.0f} s,", f"{len(salida[0])} líneas," if isinstance(salida[0], list) else f"parado en el segundo {salida[0]:.0f},",
          f"{memoria():.1f} GB", flush=True)
    return salida[0]


import mlx.core as mx   # noqa: E402
seguido = escuchar("seguido")
assert mx.get_active_memory() + mx.get_cache_memory() < 2e8, "no soltó la memoria de la gráfica"
primera, segunda = escuchar("con pausas", .45), escuchar("con pausas", .7)
assert 0 < primera < segunda, "no siguió donde quedó"
por_partes = escuchar("con pausas")
assert por_partes == seguido, "con pausas sale otro texto:\n" + "\n".join(f"{a}\n{b}" for a, b in zip(seguido, por_partes) if a != b)
assert escuchar("otra vez") == seguido, "la segunda vez sale otro texto"
assert mx.get_active_memory() + mx.get_cache_memory() < 2e8, "no soltó la memoria de la gráfica"
print("DOS MODELOS BIEN")
