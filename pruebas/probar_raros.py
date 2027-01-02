"""Videos raros, dañados y discos con problemas. Uso: probar_raros.py CARPETA [grupo]
Cada caso fabrica su propio archivo. No necesita internet ni modelos."""
import json, os, shutil, subprocess, sys, threading, time, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import motor

W = Path(sys.argv[1]).resolve(); GRUPO = sys.argv[2] if len(sys.argv) > 2 else ""; W.mkdir(parents=True, exist_ok=True)
FF, malos, avisos = motor._ffmpeg(), [], []
def canal(): return (avisos.append, lambda f: None, threading.Event())
def ff(*a, **k): return subprocess.run([FF, "-v", "error", "-y", *map(str, a)], check=True, **k)
V = ["-f", "lavfi", "-i", "testsrc2=s=160x120:r=10"]
def pitidos(ruta, tiempos, dura, sr=48000):
    """Audio con un pitido en cada tiempo: sirve para comprobar que los subtítulos caerán a tiempo."""
    x = np.zeros(int(dura * sr))
    for t in tiempos: i = int(t * sr); x[i:i + sr // 5] = .5 * np.sin(2 * np.pi * 880 * np.arange(sr // 5) / sr)
    with wave.open(str(ruta), "wb") as w: w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr), w.writeframes((x * 32767).astype("<i2").tobytes())
def oye(proy, pista):
    """Saca el audio como lo hace el programa y dice en qué segundos hay pitido."""
    class Alto(Exception): pass
    def corta(*a, **k): raise Alto
    guardado, motor._descargar_modelo = motor._descargar_modelo, corta
    try: motor._transcribir(proy, pista, "small", *canal())
    except Alto: pass
    finally: motor._descargar_modelo = guardado
    with wave.open(str(proy.carpeta / f"audio {proy.clave}.wav")) as w: x = np.abs(np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float))
    bloques = x[:len(x) // 800 * 800].reshape(-1, 800).mean(1) > 800; sube = np.flatnonzero(bloques[1:] & ~bloques[:-1]) + 1
    return [round(b * .05, 1) for b in ([0] if len(bloques) and bloques[0] else []) + list(sube)], len(x) / 16000
def cerca(a, b, m=.15): return len(a) == len(b) and all(abs(x - y) <= m for x, y in zip(a, b))
def espera(f, *trozos):
    try: f()
    except motor.ErrorUsuario as e:
        assert any(t in str(e) for t in trozos), f"mensaje poco claro: {e}"; return str(e)
    raise AssertionError("debía avisar del problema y no lo hizo")
def proyecto(v, d, pista=None): return motor.Proyecto(v, pista or v.origenes()[0], "small", "Latinoamérica", d)
def completo(ruta, d, narrar=False, pista=None):
    """Del video a los archivos finales, con una traducción de mentira."""
    v = motor.analizar(ruta); p = proyecto(v, d, pista)
    if p.origen.tipo == "subtitulo": p.obtener_texto(*canal())
    else: p.lineas = [motor.Linea(1, .5, 1.5, "Hi"), motor.Linea(2, 2, 3, "Bye")]
    p.traduccion = {l.id: "Hola" for l in p.lineas}
    r = p.terminar(True, narrar, *canal()); assert not list(d.glob("*.parcial")), "dejó restos"
    return p, r, motor.analizar(r[1])

casos = []
def caso(nombre, grupo):
    def deco(f): casos.append((nombre, grupo, f)); return f
    return deco

@caso("sin audio ni subtítulos: se abre, pero no hay nada que traducir. Una foto no es un video", "a")
def _(d):
    ff(*V, "-t", 2, d / "x.mp4"); assert not motor.analizar(d / "x.mp4").origenes()
    ff(*V, "-frames:v", 1, d / "x.jpg"); espera(lambda: motor.analizar(d / "x.jpg"), "No encontré en «x.jpg»")
@caso("archivo que no es video", "a")
def _(d): (d / "x.mkv").write_bytes(os.urandom(50000)); espera(lambda: motor.analizar(d / "x.mkv"), "No pude abrir", "No encontré")   # al azar, a veces parece un formato
@caso("archivo vacío", "a")
def _(d): (d / "x.mp4").write_bytes(b""); espera(lambda: motor.analizar(d / "x.mp4"), "No pude abrir")
@caso("MP4 cortado a la mitad de la descarga", "a")
def _(d):
    ff(*V, "-f", "lavfi", "-i", "sine", "-t", 5, d / "x.mp4"); b = (d / "x.mp4").read_bytes(); (d / "y.mp4").write_bytes(b[:len(b) // 2])
    espera(lambda: motor.analizar(d / "y.mp4"), "¿Está completo?")
@caso("MKV cortado a la mitad: funciona con lo que hay y avisa", "a")
def _(d):
    ff(*V, "-f", "lavfi", "-i", "sine", "-t", 400, "-c:v", "libx264", "-preset", "ultrafast", d / "x.mkv"); b = (d / "x.mkv").read_bytes(); (d / "y.mkv").write_bytes(b[:len(b) // 2])
    v = motor.analizar(d / "y.mkv"); avisos.clear(); oye(proyecto(v, d), v.audios()[0]); assert any("incompleto" in a for a in avisos), avisos
@caso("solo audio con carátula (mp3 y m4a)", "a")
def _(d):
    ff("-f", "lavfi", "-i", "testsrc2=s=300x300", "-frames:v", 1, d / "c.jpg")
    for e, c in (("mp3", ["-id3v2_version", 3]), ("m4a", ["-disposition:v:0", "attached_pic"])):
        ff("-f", "lavfi", "-i", "sine", "-i", d / "c.jpg", "-t", 5, "-map", 0, "-map", 1, "-c:v", "mjpeg", *c, d / f"x.{e}"); completo(d / f"x.{e}", d)
@caso("audio que empieza 3 s tarde: los tiempos siguen a la imagen", "b")
def _(d):
    pitidos(d / "p.wav", [1, 5], 8)
    for e in ("mkv", "mp4"):
        ff(*V, "-itsoffset", 3, "-i", d / "p.wav", "-t", 14, "-map", 0, "-map", 1, d / f"x.{e}"); v = motor.analizar(d / f"x.{e}"); t, _ = oye(proyecto(v, d), v.audios()[0]); assert cerca(t, [4, 8]), (e, t)
@caso("grabación de TV (.ts) que no empieza en cero", "b")
def _(d):
    pitidos(d / "p.wav", [1, 5], 8); ff(*V, "-i", d / "p.wav", "-t", 8, "-c:a", "ac3", "-output_ts_offset", 5000, d / "x.ts")
    v = motor.analizar(d / "x.ts"); t, _ = oye(proyecto(v, d), v.audios()[0]); assert cerca(t, [1, 5], .2) and abs(v.duracion - 8) < 1, (t, v.duracion)
    _, r, n = completo(d / "x.ts", d); ff("-i", r[1], "-map", "0:a:0", d / "s.wav"); assert abs(n.duracion - 8) < 1, n.duracion
@caso("audio con un hueco en medio: lo de después no se adelanta", "b")
def _(d):
    pitidos(d / "p.wav", [1], 3); pitidos(d / "q.wav", [1], 3)
    ff("-i", d / "p.wav", "-c:a", "aac", d / "p.mka"); ff("-i", d / "q.wav", "-c:a", "aac", d / "q.mka")
    (d / "l.txt").write_text(f"file '{d}/p.mka'\nduration 9\nfile '{d}/q.mka'\n"); ff("-f", "concat", "-safe", 0, "-i", d / "l.txt", "-c", "copy", d / "x.mka")
    v = motor.analizar(d / "x.mka"); t, _ = oye(proyecto(v, d), v.audios()[0]); assert cerca(t, [1, 10], .2), t
@caso("todas las distribuciones de altavoces", "b")
def _(d):
    pitidos(d / "p.wav", [1], 3)
    for l, n in (("mono", 1), ("stereo", 2), ("2.1", 3), ("3.0", 3), ("4.0", 4), ("quad", 4), ("5.0", 5), ("5.1", 6), ("5.1(side)", 6), ("6.0", 6), ("6.0(front)", 6), ("hexagonal", 6), ("6.1", 7), ("7.0(front)", 7), ("7.1", 8), ("7.1(wide)", 8)):
        ff("-i", d / "p.wav", "-filter_complex", f"[0:a]pan={l}|" + "|".join(f"c{i}=c0" for i in range(n)), "-c:a", "flac" if n < 9 else "pcm_s16le", d / "x.mka")
        v = motor.analizar(d / "x.mka"); t, _ = oye(proyecto(v, d), v.audios()[0]); assert cerca(t, [1]), (l, t); motor.guardar_audio(v, v.audios()[0], next(iter(motor.FORMATOS_AUDIO)), d / "s", *canal())
@caso("silencio, audio de una décima y audio normal corto", "b")
def _(d):
    for n, t in (("a", .1), ("b", 3)): ff("-f", "lavfi", "-i", "anullsrc", "-t", t, d / f"{n}.wav"); v = motor.analizar(d / f"{n}.wav"); assert oye(proyecto(v, d), v.audios()[0])[0] == []
@caso("formatos de todo tipo: video nuevo, voz y audio suelto", "c")
def _(d):
    A = ["-f", "lavfi", "-i", "sine"]
    for e, c in {"webm": ["-c:v", "libvpx-vp9", "-c:a", "libopus"], "mov": ["-c:v", "prores", "-c:a", "pcm_s24be"], "flv": ["-c:v", "flv1", "-c:a", "libmp3lame", "-ar", 44100], "wmv": ["-c:v", "wmv2", "-c:a", "wmav2"],
                 "mpg": ["-c:v", "mpeg2video", "-c:a", "mp2", "-r", 25], "avi": ["-c:v", "mpeg4", "-bf", 2, "-c:a", "libmp3lame"], "m2ts": ["-c:v", "libx264", "-c:a", "ac3"], "3gp": ["-c:v", "h263", "-s", "176x144", "-c:a", "aac"], "ogv": ["-c:v", "libtheora", "-c:a", "libvorbis"], "mp4": ["-c:v", "libx265", "-c:a", "alac"]}.items():
        try:
            ff(*V, *A, "-t", 5, *c, d / f"x.{e}"); _, r, n = completo(d / f"x.{e}", d, narrar=True); assert abs(n.duracion - 5) < .6 and len(n.audios()) == 2, n
            v = motor.analizar(d / f"x.{e}"); motor.guardar_audio(v, v.audios()[0], "M4A (mejor calidad, pesa poco)", d / f"s{e}", *canal())
        except Exception as x: raise AssertionError(f"{e}: {x}") from x
@caso("capítulos, tipografías y varios idiomas se conservan", "c")
def _(d):
    (d / "m.txt").write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=2\ntitle=Uno\n[CHAPTER]\nTIMEBASE=1/1\nSTART=2\nEND=5\ntitle=Dos\n"); (d / "f.ttf").write_bytes(b"\0\1\0\0" + os.urandom(500)); srt(d / "s.srt")
    ff(*V, "-f", "lavfi", "-i", "sine", "-f", "lavfi", "-i", "sine=f=300", "-i", d / "s.srt", "-i", d / "m.txt", "-t", 5, "-map", 0, "-map", 1, "-map", 2, "-map", 3, "-map_metadata", 4, "-attach", d / "f.ttf", "-metadata:s:t", "mimetype=font/ttf", "-metadata:s:s:0", "language=eng", d / "x.mkv")
    _, r, n = completo(d / "x.mkv", d); s = subprocess.run([FF, "-i", str(r[1])], capture_output=True, text=True).stderr
    assert "Uno" in s and "Dos" in s and "Attachment" in s and len(n.audios()) == 2 and sum(p.tipo == "subtitulo" for p in n.pistas) == 2 and "español" in n.pistas[2].nombre(), s
def srt(ruta, n=3): ruta.write_text("\n\n".join(f"{i}\n00:00:{i:02},000 --> 00:00:{i:02},900\nline {i}" for i in range(1, n + 1)) + "\n")
@caso("subtítulos .ass con dibujos, letreros animados y karaoke", "c")
def _(d):
    ev = ["Dialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,Second line", "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an8\\i1}First{\\i0} line\\Nbelow", "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\p1}m 0 0 l 100 0 100 100 0 100{\\p0}"]
    ev += [f"Dialogue: 0,0:00:05.{i:02},0:00:05.{i + 4:02},Sign,,0,0,0,,{{\\pos({i},9)}}HOTEL" for i in range(0, 80, 4)] + ["Dialogue: 0,0:00:07.00,0:00:08.00,Default,,0,0,0,,{\\k20}la{\\k30}la{\\k10}land"]
    (d / "s.ass").write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 640\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\nStyle: Default,Arial,20\nStyle: Sign,Arial,20\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(ev) + "\n")
    ff(*V, "-i", d / "s.ass", "-t", 10, "-map", 0, "-map", 1, "-c:s", "ass", d / "x.mkv"); v = motor.analizar(d / "x.mkv"); p = proyecto(v, d); p.obtener_texto(*canal()); t = [l.texto for l in p.lineas]
    assert t == ["First line\nbelow", "Second line", "HOTEL", "lalaland"], t
@caso("subtítulos con etiquetas, símbolos y saltos raros", "c")
def _(d):
    (d / "s.srt").write_bytes("1\r\n00:00:01,000 --> 00:00:02,000\r\n<font color=\"#fff\">Tom &amp; Jerry</font> 5 < 6\r\n\r\n2\r\n00:00:02,500 --> 00:00:03,500\r\n♪ La la ♪\r\n\r\n3\r\n00:00:04,000 --> 00:00:05,000\r\n1984\r\n\r\n4\r\n00:00:06,000 --> 00:00:07,000\r\n \r\n".encode())
    ff(*V, "-i", d / "s.srt", "-t", 9, "-map", 0, "-map", 1, "-c:s", "srt", d / "x.mkv"); v = motor.analizar(d / "x.mkv"); p = proyecto(v, d); p.obtener_texto(*canal()); t = [l.texto for l in p.lineas]
    assert t == ["Tom & Jerry 5 < 6", "♪ La la ♪", "1984"], t
@caso("nombres de archivo difíciles", "d")
def _(d):
    srt(d / "s.srt"); ff(*V, "-f", "lavfi", "-i", "sine", "-i", d / "s.srt", "-t", 4, "-map", 0, "-map", 1, "-map", 2, d / "b.mkv")
    for n in ("100% real %03d [2024] (HD)", "-guion al principio", "comillas \" y ' y `", "emoji 🎬 日本語 ñandú", "a;b&c|d$HOME", "puntos...v2.final", "espacio al final ", "back\\slash", "dos\nrenglones", "concat:x", "x" * 250):
        sub = d / f"c{abs(hash(n)) % 9999}"; sub.mkdir(); f = sub / (n[:251] + ".mkv"); shutil.copy(d / "b.mkv", f)
        try: p, r, _ = completo(f, sub); assert r[0].exists() and r[1].exists() and len(p.lineas) == 3 and motor.trabajos_previos(motor.analizar(f), sub)
        except Exception as x: raise AssertionError(f"{n!r}: {type(x).__name__} {x}") from x
@caso("no pisa archivos que ya existían y reutiliza los suyos", "d")
def _(d):
    srt(d / "s.srt"); ff(*V, "-i", d / "s.srt", "-t", 4, "-map", 0, "-map", 1, d / "x.mkv"); (d / "x.es.srt").write_text("MIO"); (d / "x - ESPAÑOL.mkv").write_text("MIO")
    _, r, _ = completo(d / "x.mkv", d); _, r2, _ = completo(d / "x.mkv", d); assert r == r2 and (d / "x.es.srt").read_text() == "MIO" == (d / "x - ESPAÑOL.mkv").read_text(), (r, r2)
@caso("disco lleno al crear el video: lo explica y no deja restos", "d")
def _(d):
    m = d / "disco"; m.mkdir()
    if subprocess.run(["mount", "-t", "tmpfs", "-o", "size=3m", "tmpfs", str(m)], capture_output=True).returncode: return print("      (aquí no se puede montar un disco pequeño)")
    try:
        srt(d / "s.srt"); ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25", "-i", d / "s.srt", "-t", 20, "-map", 0, "-map", 1, "-c:v", "rawvideo", "-pix_fmt", "yuv420p", d / "x.mkv")
        v = motor.analizar(d / "x.mkv"); p = proyecto(v, m); p.obtener_texto(*canal()); p.traduccion = {l.id: "Hola" for l in p.lineas}; espera(lambda: p.terminar(True, False, *canal()), "Falta espacio")
        g, motor._exigir_espacio = motor._exigir_espacio, lambda *a: None
        try: espera(lambda: p.terminar(True, False, *canal()), "Se llenó el disco")
        finally: motor._exigir_espacio = g
        assert not list(m.glob("*.parcial")) and not list(m.glob("*.mkv")) and proyecto(v, m).lineas
        subprocess.run(["mount", "-o", "remount,ro", str(m)], check=True); q = proyecto(v, m)
        try: q.guardar(); raise AssertionError("escribió en un disco de solo lectura")
        except OSError as e: assert "solo lectura" in motor.explicar(e), motor.explicar(e)
        shutil.copy(d / "x.mkv", d / "y.mkv"); espera(lambda: proyecto(motor.analizar(d / "y.mkv"), m), "solo lectura")
    finally: subprocess.run(["umount", str(m)])
@caso("disco que no admite archivos grandes (FAT32)", "d")
def _(d):
    import resource, signal; signal.signal(signal.SIGXFSZ, signal.SIG_IGN); ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25", "-f", "lavfi", "-i", "sine", "-t", 10, "-c:v", "rawvideo", d / "x.mkv"); antes = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (4000000, antes[1]))
    P = subprocess.Popen; motor.subprocess.Popen = lambda *a, **k: P(*a, **k, restore_signals=False)   # como un disco de verdad: error al escribir, no señal
    try: espera(lambda: completo(d / "x.mkv", d), "4 GB")
    finally: resource.setrlimit(resource.RLIMIT_FSIZE, antes); motor.subprocess.Popen = P
@caso("el video desaparece a mitad del trabajo", "d")
def _(d):
    srt(d / "s.srt"); ff(*V, "-i", d / "s.srt", "-t", 4, "-map", 0, "-map", 1, d / "x.mkv"); v = motor.analizar(d / "x.mkv"); p = proyecto(v, d); (d / "x.mkv").unlink(); espera(lambda: p.obtener_texto(*canal()), "No encuentro")
@caso("pausa inmediata aunque ffmpeg esté ocupado", "d")
def _(d):
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30", "-f", "lavfi", "-i", "sine", "-t", 60, "-c:v", "libx264", "-preset", "ultrafast", d / "x.mkv"); v = motor.analizar(d / "x.mkv"); a, f, ev = canal(); threading.Timer(.4, ev.set).start(); t = time.time()
    try: motor._correr_ffmpeg(["-i", str(v.ruta), "-c:v", "libx264", "-preset", "veryslow", str(d / "y.mkv")], 60, f, ev); raise AssertionError("no se pausó")
    except motor.Cancelado: assert time.time() - t < 2, time.time() - t
@caso("avance dañado o a medio escribir: el video se abre igual", "d")
def _(d):
    srt(d / "s.srt"); ff(*V, "-i", d / "s.srt", "-t", 4, "-map", 0, "-map", 1, d / "x.mkv"); v = motor.analizar(d / "x.mkv"); p = proyecto(v, d); p.obtener_texto(*canal()); (p.carpeta / "avance.json").write_text('{"huella": [1, 2'); (p.carpeta / "avance zzz.json").write_text("[1,2]"); (p.carpeta / "avance yyy.json").write_text('{"video": null}')
    assert len(proyecto(v, d).lineas) == 3; p.archivo.write_text(p.archivo.read_text()[:-50]); assert not proyecto(v, d).lineas and motor.trabajos_previos(v, d) == []
def frase(t, ini): return [motor.Palabra(ini + i * .4, ini + i * .4 + .3, " " + w, .9) for i, w in enumerate(t.split())]
def oido_falso(d, monkey):
    """Un video de 12 minutos (dos trozos) y un oído de mentira que falla donde diga «monkey»."""
    class Falso:
        def __init__(s, modelo, pistas, avisar, solo_procesador=False): s.cohere, s.en_grafica = not solo_procesador, not solo_procesador
        def idioma_de(s, *a): return [("en", 1.0)]
        def sumar_cohere(s, *a): pass
        def soltar_cohere(s): s.cohere = False
        def maneras(s): return motor.CON_COHERE if s.cohere else (0, 1, 2) if s.en_grafica else (0,)
        def escuchar(s, datos, idioma, manera, voces):
            monkey(s, manera)
            for t in range(0, len(datos) // 16000 - 5, 60): yield t + 5.0, frase("Where is the car? I left it outside.", t + 1)
    ff(*V, "-f", "lavfi", "-i", "sine", "-t", 720, "-c:v", "libx264", "-preset", "ultrafast", d / "x.mkv"); v = motor.analizar(d / "x.mkv"); p = proyecto(v, d); avisos.clear()
    guardado = motor.Oido, motor._modelo_whisper; motor.Oido, motor._modelo_whisper = Falso, lambda *a: ""
    try: p.obtener_texto(*canal())
    finally: motor.Oido, motor._modelo_whisper = guardado
    t = [l.texto for l in p.lineas]; assert len(t) >= 24 and t == ["Where is the car?", "I left it outside."] * (len(t) // 2) and all(a.inicio < b.inicio for a, b in zip(p.lineas, p.lineas[1:])), t
    assert not list(p.carpeta.glob("*.wav")); return [a for a in avisos if "OJO" in a or "procesador" in a]
@caso("recién instalado: sabe dónde guardar los modelos sin haber cargado nada más", "e")
def _(d):
    listo = d / "thewhisper-large-v3-turbo"; listo.mkdir()
    r = subprocess.run([sys.executable, "-c", "import motor; print(motor._modelo_whisper('large-v3-turbo', print, print, None))"],
                       cwd=Path(motor.__file__).parent, env={**os.environ, "HF_HOME": str(d)}, capture_output=True, text=True)
    assert r.stdout.strip() == str(listo), r.stderr[-400:]
@caso("borra del todo el modelo que ya no hace falta, y no toca los demás", "e")
def _(d):
    import huggingface_hub.constants as hf
    from huggingface_hub.utils._shared_blobs import publish_blob_to_shared_store
    hub, grandes = d / "hub", []
    for n, repo in enumerate(("uno/viejo", "otro/nuevo")):   # como los guarda huggingface_hub: el archivo grande, en una carpeta común
        suya, version, huella = hub / f"models--{repo.replace('/', '--')}", str(n) * 40, "ab"[n] * 64
        for c in ("blobs", "refs", f"snapshots/{version}"): (suya / c).mkdir(parents=True)
        (suya / "blobs" / huella).write_bytes(b"x" * 1000), (suya / "refs/main").write_text(version), (suya / f"snapshots/{version}/model.bin").symlink_to(f"../../blobs/{huella}")
        assert publish_blob_to_shared_store(blob_path=str(suya / "blobs" / huella), xet_hash=huella, cache_dir=hub, expected_size=1000)
        grandes.append(hub / "blobs" / huella[:2] / huella)
    assert all(g.is_file() for g in grandes)
    antes, hf.HF_HUB_CACHE = hf.HF_HUB_CACHE, str(hub)
    try: motor._borrar_modelo("uno/viejo"), motor._borrar_modelo("no/existe")
    finally: hf.HF_HUB_CACHE = antes
    assert not grandes[0].exists() and not (hub / "models--uno--viejo").exists() and (hub / "models--otro--nuevo/snapshots" / ("1" * 40) / "model.bin").stat().st_size == 1000
@caso("el segundo modelo falla en el segundo trozo: repite ese trozo con el otro", "e")
def _(d):
    veces = []
    def falla(s, manera):
        veces.append(manera)
        if len(veces) == len(motor.CON_COHERE) + 2: raise IndexError("fuera de la lista")   # la segunda escucha del segundo trozo, y un fallo cualquiera
    a = oido_falso(d, falla); assert len(a) == 1 and "sigo solo con el otro" in a[0] and veces == [*motor.CON_COHERE, *motor.CON_COHERE[:2], 0, 1, 2], (a, veces)
@caso("también falla la gráfica: termina con el procesador", "e")
def _(d):
    def falla(s, manera):
        if s.en_grafica: raise RuntimeError("Metal")
    a = oido_falso(d, falla); assert len(a) == 2 and "procesador" in a[1], a
@caso("lector de Cohere: ventanas, velocidad y reparto de las letras", "e")
def _(d):
    import cohere
    x = .1 * np.random.default_rng(1).standard_normal(16000 * 100).astype(np.float32); x[16000 * 32:16000 * 33] = 0; x[16000 * 60:16000 * 61] = 0
    for desfase in (0.0, 18.0):
        c = cohere.cortes(x, desfase); assert c[0][0] == 0 and c[-1][1] == len(x) and all(a[1] == b[0] for a, b in zip(c, c[1:])) and all(b - a <= 35 * 16000 for a, b in c), c
    assert 32 < cohere.cortes(x)[0][1] / 16000 < 33 and cohere.cortes(x[:0]) == [] and cohere.cortes(x[:100]) == [(0, 100)]
    junta = lambda t: " ".join(p for p, _ in cohere._sin_bucles([(w, .9) for w in t.split()]))
    assert junta("well Hey, " + "hey! " * 153 + "you there") == "well Hey, hey! you there" and junta("I know. " * 9 + "yes") == "I know. I know. yes" and junta("no no no no, he said no no no") == "no no no no, he said no no no" and junta("") == ""
    t = np.arange(16000) / 16000; y = cohere._a_ritmo(np.sin(2 * np.pi * 440 * t).astype(np.float32), 1.1); assert len(y) == 14545 and abs(np.abs(np.fft.rfft(y)).argmax() * 16000 / len(y) - 484) < 2 and abs(y.std() - .707) < .01
    puntos = np.full((12, 4), -9.0); puntos[:, 0] = 0
    for paso, letra in ((2, 1), (3, 1), (6, 2), (9, 2)): puntos[paso, [0, letra]] = -9, 0
    assert cohere._repartir(puntos, [1, 2, 2], 0) == [(2, 4, 12), (6, 7, 12), (9, 10, 12)] and cohere._repartir(puntos[:1], [1, 2, 3], 0) == []

def pega(d, video, suyo, salida=None):
    """Pega un .srt: devuelve el video nuevo, lo que ve en él el programa y los subtítulos que lleva dentro."""
    avisos.clear(); r = motor.pegar_srt(motor.analizar(video), suyo, salida or d, *canal()); assert not list(r.parent.glob("*.parcial")), "dejó restos"
    ff("-i", r, "-map", "0:s:0", "-c", "copy", d / "leido.srt"); return r, motor.analizar(r), [(l.inicio, l.fin, l.texto) for l in motor.abrir_srt(d / "leido.srt")]
@caso("pegar un .srt: va primero y encendido, con sus cursivas; lo demás y el original quedan igual", "f")
def _(d):
    (d / "m.txt").write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=5\ntitle=Uno\n"); (d / "f.ttf").write_bytes(b"\0\1\0\0" + os.urandom(500)); srt(d / "s.srt")
    ff(*V, "-f", "lavfi", "-i", "sine", "-f", "lavfi", "-i", "sine=f=300", "-i", d / "s.srt", "-i", d / "m.txt", "-t", 6, "-map", 0, "-map", 1, "-map", 2, "-map", 3, "-map_metadata", 4, "-attach", d / "f.ttf", "-metadata:s:t", "mimetype=font/ttf", "-metadata:s:s:0", "language=eng", "-disposition:s:0", "default", d / "x.mkv")
    (d / "mío.srt").write_text("1\n00:00:01,000 --> 00:00:02,500\n<i>¿Dónde</i> está?\n\n2\n00:00:03,000 --> 00:00:04,000\n{\\an8}<font color=\"#ffff00\">Aquí.</font>\n- 5 < 6 &amp; {7}\n")
    antes, hay = (d / "x.mkv").read_bytes(), set(d.iterdir()); r, n, l = pega(d, d / "x.mkv", d / "mío.srt"); s = subprocess.run([FF, "-i", str(r)], capture_output=True, text=True).stderr
    assert l == [(1, 2.5, "<i>¿Dónde</i> está?"), (3, 4, "{\\an8}<font color=\"#ffff00\">Aquí.</font>\n- 5 < 6 &amp; {7}")], l
    assert [(p.idioma, p.titulo, p.predeterminada) for p in n.pistas if p.tipo == "subtitulo"] == [("spa", "Español (mi .srt)", True), ("eng", "", False)], n.pistas
    huella = lambda f, m: subprocess.run([FF, "-v", "error", "-i", str(f), "-map", m, "-c", "copy", "-f", "md5", "-"], capture_output=True, text=True, check=True).stdout
    assert all(huella(r, m) == huella(d / "x.mkv", m) for m in ("0:v", "0:a:0", "0:a:1")) and "Uno" in s and "Attachment" in s, s
    assert (d / "x.mkv").read_bytes() == antes and set(d.iterdir()) - hay == {r, d / "leido.srt"} and r.name == "x - CON SUBTÍTULOS.mkv" and not [a for a in avisos if "OJO" in a], avisos
@caso("un .srt con cualquier codificación y cualquier salto de renglón", "f")
def _(d):
    t = "1\n00:00:01,000 --> 00:00:02,000\n¿Mañana? ¡Sí, señor!\n\n2\n00:00:03,000 --> 00:00:04,000\n1984\n\n3\n00:00:05,000 --> 00:00:06,000\n- «Adiós»\n- Él no…\n"; bien = ["¿Mañana? ¡Sí, señor!", "1984", "- «Adiós»\n- Él no…"]
    def lee(b): (d / "x.srt").write_bytes(b); return [l.texto for l in motor.abrir_srt(d / "x.srt")]
    for salto in ("\n", "\r\n", "\r", "\r\r\n"):
        for e in ("utf-8", "utf-8-sig", "utf-16", "cp1252"): assert lee(t.replace("\n", salto).encode(e)) == bien, (salto, e, lee(t.replace("\n", salto).encode(e)))
    assert lee(b"\xef\xbb\xbf" + t.encode("cp1252")) == bien and lee((t + "\x1a").encode()) == bien   # la marca de UTF-8 donde no lo es; el fin de archivo de MS-DOS
    assert lee(t.encode() + "\n4\n00:00:07,000 --> 00:00:08,000\nSubtítulos de Ana\n".encode("cp1252"))[:3] == bien   # dos codificaciones en el mismo archivo: no estropea lo demás
    assert lee(t.replace("ñ", "\ufffd").encode()) == [x.replace("ñ", "\ufffd") for x in bien]   # ya venía estropeado: no lo empeora
@caso("un .srt dañado o hecho a mano: se entiende lo que quería decir", "f")
def _(d):
    for t, espero in (("1\n00: 00: 01,500 -> 00: 00: 02, 000\nHola\n\n2\n00: 00: 03,000 -> 00: 00: 04,000\nAdiós", [(1.5, 2, "Hola"), (3, 4, "Adiós")]),   # pasado por un traductor
                      ("WEBVTT\n\n00:01.5 --> 00:02 align:start\nHola\n\n00:03 —> 00:04.250\n1984\n\n1:00:05 → 1:00:06\nFin", [(1.5, 2, "Hola"), (3, 4.25, "1984"), (3605, 3606, "Fin")]),   # sin números ni horas
                      ("1\n00:00:03,000 --> 00:00:04,000\nDespués\n2\n00:00:01,000 --> 00:00:02,000\nAntes\n3\n00:00:05,000 --> 00:00:06,000\n3", [(1, 2, "Antes"), (3, 4, "Después"), (5, 6, "3")]),   # desordenado y sin renglones vacíos
                      ("1\n00:00:01,000 --> 00:00:02,000\nUno\n\ndos\n\n2\n00:00:05,000 --> 00:00:03,000\nAl revés\n\n3\n00:00:08,000 --> 00:00:09,000\n\n4\n00:00:08,000 --> 00:00:09,000\n<i> </i>\n", [(1, 2, "Uno\ndos"), (5, 7, "Al revés")]),
                      ("1\n-00:00:02,000 --> 00:00:01,000\nHola\n\n2\n-00:00:05,000 --> -00:00:03,000\nNunca\n\n3\n00:00:00,000 --> 00:00:00,000\nCero", [(0, 1, "Hola"), (0, 2, "Cero")])):
        (d / "x.srt").write_text(t); r = [(l.inicio, l.fin, l.texto) for l in motor.abrir_srt(d / "x.srt")]; assert r == espero, (t, r)
@caso("lo que no es un .srt: lo dice y no crea nada", "f")
def _(d):
    ff(*V, "-f", "lavfi", "-i", "sine", "-t", 2, d / "x.mp4"); v = motor.analizar(d / "x.mp4"); s = d / "s"; s.mkdir()
    for b in (b"", "Querida Ana:\nNos vemos a las 10:30.\n".encode(), os.urandom(50000), b"1\n00:00:01,000 --> 00:00:02,000\n\n", b"PK\x03\x04zzz", b"%PDF-1.7"):
        (d / "x.srt").write_bytes(b); espera(lambda: motor.pegar_srt(v, d / "x.srt", s, *canal()), "«x.srt» no parece un archivo de subtítulos")
    (d / "x.srt").write_text("{\\rtf1\\ansi 1\\\n00:00:01,000 --> 00:00:02,000\\\nHola}"); espera(lambda: motor.pegar_srt(v, d / "x.srt", s, *canal()), "sin formato")
    with open(d / "peli.mkv", "wb") as f: f.truncate(8 * 10 ** 9)   # la película elegida por error: no la lee entera
    t = time.time(); espera(lambda: motor.pegar_srt(v, d / "peli.mkv", s, *canal()), "no parece"); assert time.time() - t < 1 and not list(s.iterdir())
@caso("pegar un .srt a formatos de todo tipo, también sin audio: cada frase en su momento", "f")
def _(d):
    import av
    srt(d / "s.srt"); pitidos(d / "p.wav", [1, 4], 6); P = ["-i", d / "p.wav"]
    for n, a in {"a.mp4": [*V, *P, "-i", d / "s.srt", "-map", 0, "-map", 1, "-map", 2, "-c:v", "libx265", "-c:s", "mov_text"], "b.mov": [*V, *P, "-c:v", "prores", "-c:a", "pcm_s24be"], "c.avi": [*V, *P, "-c:v", "mpeg4", "-bf", 2, "-c:a", "libmp3lame"],
                 "d.ts": [*V, *P, "-c:a", "ac3", "-output_ts_offset", 5000], "e.webm": [*V, *P, "-c:v", "libvpx-vp9", "-c:a", "libopus"], "f.wmv": [*V, *P, "-c:v", "wmv2", "-c:a", "wmav2"], "g.mpg": [*V, *P, "-c:v", "mpeg2video", "-c:a", "mp2", "-r", 25],
                 "h.mp4": [*V, "-an"], "i.mp4": [*V, "-itsoffset", 2, *P, "-map", 0, "-map", 1]}.items():
        ff(*a, "-t", 8 if n == "i.mp4" else 6, d / n); _, v, l = pega(d, d / n, d / "s.srt"); assert [round(x[0], 2) for x in l] == [1, 2, 3] and abs(v.duracion - (8 if n == "i.mp4" else 6)) < .6, (n, l, v.duracion)
        with av.open(str(v.ruta)) as c: p = next(c.demux(video=0)); assert abs(float(p.pts * p.time_base)) < .15, (n, p)
        if v.audios(): t, _ = oye(proyecto(v, d), v.audios()[0]); assert cerca(t, [3, 6] if n == "i.mp4" else [1, 4], .2), (n, t)
    assert sum(p.tipo == "subtitulo" for p in motor.analizar(d / "a - CON SUBTÍTULOS.mkv").pistas) == 2
@caso("pegar un .srt no pisa ningún archivo y vale para nombres difíciles", "f")
def _(d):
    srt(d / "s.srt"); ff(*V, "-f", "lavfi", "-i", "sine", "-t", 4, d / "x.mkv"); suyo = d / "x - CON SUBTÍTULOS.mkv"; suyo.write_text("MIO")
    a, b = pega(d, d / "x.mkv", d / "s.srt")[0], pega(d, d / "x.mkv", d / "s.srt")[0]; assert (a.name, b.name, suyo.read_text()) == ("x (2) - CON SUBTÍTULOS.mkv", "x (3) - CON SUBTÍTULOS.mkv", "MIO")
    (d / "otro.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n"); s = [(p.idioma, p.titulo, p.predeterminada) for p in pega(d, a, d / "otro.en.srt")[1].pistas if p.tipo == "subtitulo"]   # se puede repetir con otro idioma
    assert s == [("eng", "Inglés (mi .srt)", True), ("", "Subtítulos (mi .srt)", False)], s
    for n in ("100% real %03d [2024] (HD)", "-guion", "comillas \" y ' y `", "emoji 🎬 日本語 ñandú", "a;b&c|d$HOME", "puntos...v2.final", "dos\nrenglones", "concat:x", "x" * 250):
        sub = d / f"c{abs(hash(n)) % 9999}"; sub.mkdir(); f, g = sub / (n[:251] + ".mkv"), sub / (n[:251] + ".srt"); shutil.copy(d / "x.mkv", f); shutil.copy(d / "s.srt", g)
        try: assert len(pega(sub, f, g)[2]) == 3
        except Exception as x: raise AssertionError(f"{n!r}: {type(x).__name__} {x}") from x
@caso("avisa si el .srt es de otra versión; si se cancela o no cabe, no deja restos", "f")
def _(d):
    def hasta(s): (d / "s.srt").write_text(f"1\n00:00:05,000 --> 00:00:06,000\nHola\n\n2\n{motor._tiempo_srt(s)} --> {motor._tiempo_srt(s + 1)}\nAdiós\n")
    ff("-f", "lavfi", "-i", "color=s=64x48:r=1", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", 900, "-c:v", "libx264", "-preset", "ultrafast", d / "x.mkv"); v = motor.analizar(d / "x.mkv")
    for s, aviso in ((1300, "sigue hasta 00:21:40 y la película dura 00:15:00"), (300, "llega solo hasta 00:05:00 y la película dura 00:15:00"), (800, None), (903, None)):
        hasta(s); r = pega(d, d / "x.mkv", d / "s.srt")[0]; r.unlink(); o = [a for a in avisos if "OJO" in a]; assert (aviso in o[0]) if aviso else not o, (s, o)
    hay, para = set(d.iterdir()), threading.Event()
    try: motor.pegar_srt(v, d / "s.srt", d, avisos.append, lambda f: para.set(), para); raise AssertionError("no se canceló")
    except motor.Cancelado: pass
    g, motor.shutil.disk_usage = motor.shutil.disk_usage, lambda c: type(g(c))(10 ** 9, 10 ** 9 - 1000, 1000)
    try: espera(lambda: motor.pegar_srt(v, d / "s.srt", d, *canal()), "Falta espacio")
    finally: motor.shutil.disk_usage = g
    assert set(d.iterdir()) == hay

if __name__ == "__main__":
    for nombre, grupo, f in casos:
        if GRUPO and grupo not in GRUPO: continue
        d = W / f"{grupo}{len(malos)}{abs(hash(nombre)) % 9999}"; shutil.rmtree(d, ignore_errors=True); d.mkdir(); t = time.time()
        try: f(d); print(f"bien   {nombre} ({time.time() - t:.1f} s)", flush=True)
        except Exception as e: malos.append(nombre); print(f"FALLO  {nombre} -> {type(e).__name__}: {str(e)[:700]}", flush=True)
        shutil.rmtree(d, ignore_errors=True)
    print("RAROS: TODO BIEN" if not malos else f"RAROS: {len(malos)} FALLOS"); sys.exit(bool(malos))
