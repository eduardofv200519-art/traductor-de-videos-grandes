"""Banco de pruebas: hace escuchar a varios modelos los mismos audios malos y cuenta las palabras equivocadas.
Uso: banco.py CARPETA datos | peliculas | idiomas | nada | detectar [GRUPO...] | programa NOMBRE GRUPO... | escuchar OYENTE[,OYENTE...] [GRUPO...] | puntuar"""
import io, json, os, platform, re, sys, time, unicodedata, wave
from itertools import groupby
from pathlib import Path

RAIZ = Path(os.environ.get("PROGRAMA", Path(__file__).resolve().parents[2]))   # para medir otra versión del programa
sys.path[:0] = [str(RAIZ), str(Path(__file__).resolve().parent)]
import numpy as np
import motor

W, SR = Path(sys.argv[1]), 16000
DATOS, SALIDAS, MODELOS = W / "datos", W / "salidas", W / "modelos"
CHINO = re.compile(r"[\u4e00-\u9fff]")
AGENTE = "subtitle-asr-evaluation/1.0"


# ------------------------------------------------------------ los audios

def guardar(grupo, trozos, texto, idioma="en", **mas):
    DATOS.mkdir(parents=True, exist_ok=True)
    x = np.concatenate(trozos)
    with wave.open(str(DATOS / f"{grupo}.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    (DATOS / f"{grupo}.json").write_text(json.dumps({"texto": texto, "idioma": idioma, "segundos": len(x) / SR, **mas}, ensure_ascii=False))
    print(f"{grupo}: {len(x) / SR / 60:.1f} min, {len(texto.split())} palabras", flush=True)


def bajar(url, destino):
    import subprocess
    if not destino.exists():
        destino.parent.mkdir(parents=True, exist_ok=True)
        parte = destino.with_name(destino.name + ".parte")
        subprocess.run(["curl", "-sSfL", "--retry", "5", "-A", AGENTE, "-C", "-", "-o", str(parte), url], check=True)
        parte.replace(destino)
    return destino


def leer(ruta):
    import pyarrow.parquet as pq
    return pq.read_table(ruta).to_pylist()


def audio(fila):
    from faster_whisper.audio import decode_audio
    return decode_audio(io.BytesIO(fila["audio"]["bytes"]))


def preparar():
    """Mitad «a» para ajustar y mitad «b» para el examen final. Los clips van seguidos, con una pausa, como escenas de una película."""
    from rapidfuzz.distance import Levenshtein
    D = W / "descargas"
    for tipo in "distortion dropout echo far_field mixed noise obstructed recording".split():
        filas = leer(D / f"vitw_real_{tipo}.parquet")
        for idioma, elegidas in (("en", [f for f in filas if not CHINO.search(f["answer"])]), ("zh", [f for f in filas if CHINO.search(f["answer"])])):
            for mitad, suyas in (("a", elegidas[::2]), ("b", elegidas[1::2])):
                if idioma == "zh" and mitad == "a":
                    continue
                azar, trozos = np.random.default_rng(7), []
                for f in suyas:
                    trozos += [audio(f), np.zeros(int(SR * azar.uniform(.8, 2.2)), np.float32)]
                guardar(f"{tipo}_{idioma}_{mitad}", trozos, "\n".join(f["answer"] for f in suyas), idioma)
    for n, mitad in ((0, "a"), (1, "b")):   # cenas de cuatro personas en su cocina, con el micrófono lejos
        f = leer(D / f"chime6_{n}.parquet")[0]
        turnos = [(q, next(g)[1]) for q, g in groupby(zip(f["speakers"], f["timestamps_start"]), lambda t: t[0])]
        dichos = [(q, [p for _, p in g]) for q, g in groupby(zip(f["word_speakers"], f["transcript"]), lambda t: t[0])]
        # Cuando dos hablan a la vez, las dos listas no siguen siempre el mismo orden: se casan por quién habla.
        casados = [(turnos[m.a + k][1], m.b + k) for m in Levenshtein.editops([q for q, _ in turnos], [q for q, _ in dichos]).as_matching_blocks() for k in range(m.size)]
        desde, hasta = 20 * 60, 45 * 60
        primero, ultimo = (next(d for t, d in casados if t >= borde) for borde in (desde, hasta))
        texto = [p for _, palabras in dichos[primero:ultimo] for p in palabras]
        guardar(f"cena_en_{mitad}", [audio(f)[desde * SR:hasta * SR]], " ".join(texto))
    filas = leer(D / "meanwhile.parquet")
    for mitad, suyas in (("a", filas[::2]), ("b", filas[1::2])):
        guardar(f"tv_en_{mitad}", [y for f in suyas for y in (audio(f), np.zeros(SR, np.float32))], "\n".join(f["text"] for f in suyas))


# Películas antiguas de dominio público con subtítulos puestos por personas en Wikimedia Commons: sonido de los años treinta,
# con soplido, golpes de aguja y diálogos mezclados con música. Título, idioma, mitad y minuto en que se empieza.
PELICULAS = (
    ("The Letter (1929) by Jean de Limur.webm", "en", "a", 5), ("A Farewell to Arms (1932).webm", "en", "a", 10),
    ("The Lady Refuses (1931).webm", "en", "a", 5), ("The Most Dangerous Game (1932).webm", "en", "b", 3),
    ("Bride of the Monster (1955).webm", "en", "b", 5), ("Becky Sharp (1935).webm", "en", "b", 10),
    ("All Quiet on the Western Front (1930, sound version).webm", "en", "b", 20),
)
MINUTOS_DE_PELICULA = 20


def peliculas():
    import hashlib, subprocess, urllib.parse, urllib.request
    from imageio_ffmpeg import get_ffmpeg_exe
    for titulo, idioma, mitad, minuto in PELICULAS:
        grupo = f"peli-{re.sub(r'[^a-z0-9]+', '-', titulo.lower())[:24].strip('-')}_{idioma}_{mitad}"
        if (DATOS / f"{grupo}.json").exists():
            continue
        nombre = titulo.replace(" ", "_")
        h, q = hashlib.md5(nombre.encode()).hexdigest(), urllib.parse.quote(nombre)
        video = f"https://upload.wikimedia.org/wikipedia/commons/transcoded/{h[0]}/{h[:2]}/{q}/{q}.240p.vp9.webm"
        pagina = f"https://commons.wikimedia.org/w/index.php?title=TimedText:{q}.{idioma}.srt&action=raw"
        for intento in range(8):
            try:
                srt = urllib.request.urlopen(urllib.request.Request(pagina, headers={"User-Agent": AGENTE}), timeout=60).read().decode("utf-8-sig")
                break
            except OSError as e:
                print(titulo, e, flush=True)
                time.sleep(20)
        else:
            continue
        # Entera y de una vez: si se piden trozos sueltos, Wikimedia corta la descarga.
        crudo = subprocess.run([get_ffmpeg_exe(), "-loglevel", "error", "-ss", str(minuto * 60), "-t", str(MINUTOS_DE_PELICULA * 60),
                                "-i", str(bajar(video, W / "descargas" / f"{grupo}.webm")), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], stdout=subprocess.PIPE).stdout
        if len(crudo) < MINUTOS_DE_PELICULA * 60 * SR * 2 * .98:
            print(f"{titulo}: solo llegaron {len(crudo) / SR / 120:.1f} minutos; vuelve a intentarlo", flush=True)
            continue
        dichas = []
        for ini, fin, texto in re.findall(r"(\d+:\d+:\d+[,.]\d+) *--> *(\d+:\d+:\d+[,.]\d+)[^\n]*\n(.*?)(?=\n\s*\n|\Z)", srt.replace("\r", ""), re.S):
            medio = sum(sum(float(x) * k for x, k in zip(t.replace(",", ".").split(":"), (3600, 60, 1))) for t in (ini, fin)) / 2 - minuto * 60
            texto = re.sub(r"<[^>]+>|\{[^}]+\}|\([^)]*\)|\[[^\]]*\]|^\s*-|^[A-Z][A-Z .']+:", " ", texto, flags=re.M)
            if 0 <= medio < MINUTOS_DE_PELICULA * 60 and "♪" not in texto and "#" not in texto:
                dichas.append(" ".join(texto.split()))
        guardar(grupo, [np.frombuffer(crudo, "<i2").astype(np.float32) / 32768], "\n".join(dichas), idioma)


# Frases leídas en otros idiomas (FLEURS, de Google, CC BY 4.0): tal cual, y estropeadas como una grabación mala.
# Los cuatro últimos no los sabe Cohere.
IDIOMAS = {"es": "es_419", "fr": "fr_fr", "de": "de_de", "it": "it_it", "pt": "pt_br", "ja": "ja_jp", "ko": "ko_kr", "zh": "cmn_hans_cn", "ar": "ar_eg",
           "ru": "ru_ru", "hi": "hi_in", "tr": "tr_tr", "sv": "sv_se"}
FRASES = 15


def estropear(x, azar):
    """Una sala con eco, soplido a 3-10 dB, sin graves ni agudos, y saturada."""
    cola = azar.standard_normal(int(SR * .9)) * np.exp(-6.9 * np.arange(int(SR * .9)) / SR / azar.uniform(.5, 1.0))
    cola[0] = np.sqrt((cola[1:] ** 2).sum())   # tan fuerte la voz directa como toda la que rebota
    n = len(x) + len(cola)
    y = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(cola, n), n)[:len(x)]
    f = np.fft.rfftfreq(len(x), 1 / SR)
    soplido = np.fft.irfft(np.fft.rfft(azar.standard_normal(len(x))) / np.sqrt(np.maximum(f, 50)), len(x))
    y = y / y.std() + soplido / soplido.std() * 10 ** (-azar.uniform(3, 10) / 20)
    y = np.fft.irfft(np.fft.rfft(y) * ((f > 250) & (f < 3600)), len(x))
    return (.25 * np.tanh(1.5 * y / y.std())).astype(np.float32)


def idiomas():
    import tarfile, urllib.request
    from faster_whisper.audio import decode_audio
    for idioma, carpeta in IDIOMAS.items():
        if (DATOS / f"sucio_{idioma}_b.wav").exists():
            continue
        base = f"https://huggingface.co/datasets/google/fleurs/resolve/main/data/{carpeta}"
        abrir = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": AGENTE}), timeout=120)
        dichos = {c[1]: c[2] for c in (l.split("\t") for l in abrir(f"{base}/test.tsv").read().decode().splitlines())}
        clips = {}
        with tarfile.open(fileobj=abrir(f"{base}/audio/test.tar.gz"), mode="r|gz") as tar:   # basta con el principio del archivo
            for m in tar:
                texto = dichos.get(m.name.split("/")[-1], "")
                if texto and not re.search(r"\d", texto) and texto not in clips:
                    clips[texto] = decode_audio(io.BytesIO(tar.extractfile(m).read()))
                    if len(clips) == 4 * FRASES:
                        break
        azar, clips = np.random.default_rng(7), list(clips.items())
        for n, (tipo, mitad) in enumerate((("limpio", "a"), ("sucio", "a"), ("limpio", "b"), ("sucio", "b"))):
            suyos = clips[n * FRASES:(n + 1) * FRASES]
            guardar(f"{tipo}_{idioma}_{mitad}", [y for _, x in suyos for y in (estropear(x, azar) if tipo == "sucio" else x, np.zeros(int(SR * azar.uniform(.8, 2.2)), np.float32))],
                    "\n".join(t for t, _ in suyos), idioma)


def nada():
    """Sonidos en los que nadie habla (Hush-Bench, de Udgam Labs, CC0): todo lo que se oiga ahí es inventado."""
    import csv, urllib.request
    from faster_whisper.audio import decode_audio
    base = "https://huggingface.co/datasets/udgamlabs/hush-bench/resolve/main"
    abrir = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": AGENTE}), timeout=120).read()
    tabla = lambda n: list(csv.DictReader(io.StringIO(abrir(f"{base}/{n}.csv").decode())))
    dudosos, filas = {f["id"] for f in tabla("holdout")}, tabla("clips")
    for mitad, desde in (("a", 0), ("b", 1)):
        trozos = []
        for tipo, cuantos in (("music", 36), ("noise", 24), ("silence", 6), ("nonverbal", 12)):
            suyas = [f for f in filas if f["category"] == tipo and f["id"] not in dudosos]
            trozos += [y for f in suyas[desde::len(suyas) // cuantos][:cuantos] for y in (decode_audio(io.BytesIO(abrir(f"{base}/{f['file']}")))[:40 * SR], np.zeros(SR, np.float32))]
        guardar(f"nada_en_{mitad}", trozos, "")


# ----------------------------------------------------------- los oyentes

def whisper(carpeta, manera, **cambios):
    import ctranslate2
    from faster_whisper import WhisperModel
    mac = sys.platform == "darwin" and platform.machine() == "arm64"
    m = _abiertos.get(carpeta) or WhisperModel(str(carpeta), device="mps" if mac else "cpu", compute_type="int8", cpu_threads=4)
    _abiertos[carpeta] = m
    opciones = {**motor.ESCUCHAS[manera], **cambios}

    def oir(datos, idioma, voces):
        ctranslate2.set_random_seed(len(datos) + manera)
        ejemplo = motor.EJEMPLOS.get(idioma) if opciones.get("condition_on_previous_text") else None
        salida, repetibles = [], motor.EJEMPLOS.get(idioma, "")
        for s in m.transcribe(datos, language=idioma, beam_size=5, word_timestamps=True, initial_prompt=ejemplo, **opciones)[0]:
            if s.words and not motor._es_invento(s.text.strip(), s.words[0].start, s.words[-1].end, voces, "vad_filter" in opciones, repetibles):
                salida += [(float(p.start), float(p.end), p.word, float(p.probability)) for p in s.words]
        return salida
    return oir


def whisper_por_tandas(carpeta):
    """Como lo usan los autores de TheWhisper: tramos hablados de hasta 30 s, sin fichas de tiempo y varios a la vez."""
    from faster_whisper import BatchedInferencePipeline
    whisper(carpeta, 1)
    m = BatchedInferencePipeline(_abiertos[carpeta])

    def oir(datos, idioma, voces):
        salida = []
        for s in m.transcribe(datos, language=idioma, beam_size=5, word_timestamps=True, batch_size=4, without_timestamps=True, vad_parameters=motor.VAD)[0]:
            salida += [(float(p.start), float(p.end), p.word, float(p.probability)) for p in s.words or ()]
        return salida
    return oir


def cohere(carpeta, desfase=0.0):
    from cohere_oido import Cohere
    c = _abiertos.get(carpeta) or Cohere(str(carpeta))
    _abiertos[carpeta] = c
    return lambda datos, idioma, voces: c.escuchar(datos, idioma, desfase)


def sin_ruido():
    """GTCRN, el quitarruidos más pequeño de sherpa-onnx (0,5 MB)."""
    import sherpa_onnx as so
    red = bajar("https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/gtcrn_simple.onnx", MODELOS / "gtcrn_simple.onnx")
    q = so.OfflineSpeechDenoiser(so.OfflineSpeechDenoiserConfig(model=so.OfflineSpeechDenoiserModelConfig(
        gtcrn=so.OfflineSpeechDenoiserGtcrnModelConfig(model=str(red)), num_threads=4)))

    def limpiar(datos):
        limpio = np.asarray(q.run(datos, SR).samples, np.float32)[:len(datos)]
        return np.pad(limpio, (0, len(datos) - len(limpio)))
    return limpiar


def cohere_propio(modelo, desfase=0.0, ritmo=1.0, antes=None, corte=(8, 5), modo="verbatim", solo=False):
    """El del programa (cohere.py), con la versión en 8 bits que publica mlx-community."""
    import cohere as c
    carpeta = MODELOS / modelo
    for f in ("config.json", "tokenizer.json", "alignment_tokenizer/tokenizer.json", "model.safetensors"):
        bajar(f"https://huggingface.co/mlx-community/{modelo}/resolve/main/{f}", carpeta / f)
    m = _abiertos.get(carpeta) or c.Cohere(carpeta)
    _abiertos[carpeta], antes = m, antes and antes()

    def oir(datos, idioma, voces):
        c.BUSCA, c.PAUSA = corte   # dónde parte el audio: en cuántos segundos busca una pausa, y de cuántas décimas
        palabras = [p for _, ps in m.escuchar(antes(datos) if antes else datos, None if solo else idioma, desfase, ritmo, modo) for p in ps]
        print(f"   memoria: {m.mx.get_active_memory() / 1e9:.2f} GB, máximo {m.mx.get_peak_memory() / 1e9:.2f} GB", flush=True)
        return palabras
    return oir


def qwen(repo, desfase=0.0, ventana=35, nombres=None):
    """Qwen3-ASR y Mega-ASR, su versión entrenada con audios malos, leídos con el paquete mlx-audio. No dicen cuándo se oye
    cada palabra: llevan el principio y el final de su ventana, y «con_momentos» las sitúa."""
    import mlx.core as mx
    import cohere as c
    from mlx_audio.lm.models.cache import KVCache
    from mlx_audio.stt import load
    carpeta = MODELOS / repo
    for f in ("config.json", "generation_config.json", "chat_template.json", "merges.txt", "vocab.json", "tokenizer_config.json", "preprocessor_config.json",
              "model.safetensors.index.json", "model.safetensors"):
        bajar(f"https://huggingface.co/mlx-community/{repo}/resolve/main/{f}", carpeta / f)
    m = _abiertos.get(carpeta) or load(str(carpeta))._model
    _abiertos[carpeta], fichas, finales = m, m._tokenizer, m._eos_token_ids()

    def oir(datos, idioma, voces):
        c.BUSCA, c.PAUSA = 8, 5
        ventanas, salida = c.cortes(datos, desfase, ventana), []
        for n in range(0, len(ventanas), 4):
            grupo, entradas = ventanas[n:n + 4], []
            for a, b in grupo:
                rasgos, mascara, cuantas = m._preprocess_audio(np.pad(datos[a:b], (0, max(z - y for y, z in grupo) - (b - a))))
                entradas.append(m._build_inputs_embeds(m._build_prompt(cuantas, idioma, nombres), m.get_audio_features(rasgos, mascara))[0])
            cache = [KVCache() for _ in range(m.config.text_config.num_hidden_layers)]
            puntos = m._forward_with_embeds(mx.stack(entradas), cache)[:, -1].astype(mx.float32)
            dichas, acabadas = [[] for _ in grupo], set()
            for _ in range(15 * ventana):
                mejor, seguridad = mx.argmax(puntos, -1), mx.exp(puntos.max(-1) - mx.logsumexp(puntos, -1))
                mx.eval(mejor, seguridad)
                for k, (ficha, s) in enumerate(zip(mejor.tolist(), seguridad.tolist())):
                    if ficha in finales:
                        acabadas.add(k)
                    elif k not in acabadas:
                        dichas[k].append((ficha, s))
                if len(acabadas) == len(grupo):
                    break
                puntos = m._forward_with_embeds(m.model.embed_tokens(mejor[:, None]), cache)[:, -1].astype(mx.float32)
            for (a, b), suyas in zip(grupo, dichas):
                largos = [len(fichas.decode([f for f, _ in suyas[:i + 1]], skip_special_tokens=True)) for i in range(len(suyas))]
                texto, palabras = fichas.decode([f for f, _ in suyas], skip_special_tokens=True), []
                for w in re.finditer(r"\S+", texto):
                    palabras.append((" " + w.group(), min((s for (_, s), i, f in zip(suyas, [0] + largos, largos) if f > w.start() and i < w.end()), default=0.5)))
                salida += [(a / SR, b / SR, p, s) for p, s in c._sin_bucles(palabras)]
        print(f"   memoria: {mx.get_active_memory() / 1e9:.2f} GB, máximo {mx.get_peak_memory() / 1e9:.2f} GB", flush=True)
        return salida
    return oir


def qwen_propio(repo, desfase=0.0, ventana=35):
    """Los mismos, con el lector del programa (qwen.py), que no necesita mlx-audio."""
    import qwen as lector
    carpeta = MODELOS / repo
    for f in ("config.json", "merges.txt", "vocab.json", "tokenizer_config.json", "model.safetensors"):
        bajar(f"https://huggingface.co/mlx-community/{repo}/resolve/main/{f}", carpeta / f)
    m = _abiertos.get((carpeta, "propio")) or lector.Qwen(carpeta)
    _abiertos[carpeta, "propio"] = m

    def oir(datos, idioma, voces):
        salida = [(a, b, p, s) for a, b, ps in m.escuchar(datos, idioma, desfase, os.environ.get("NOTAS", ""), ventana) for p, s in ps]
        print(f"   memoria: {m.mx.get_active_memory() / 1e9:.2f} GB, máximo {m.mx.get_peak_memory() / 1e9:.2f} GB", flush=True)
        return salida
    return oir


_abiertos = {}
ACTUAL = Path(os.environ.get("MODELO_ACTUAL", MODELOS / "fw-turbo"))
COHERE = "cohere-transcribe-2.0-8bit"
OYENTES = {
    "w0": lambda: whisper(ACTUAL, 0), "w1": lambda: whisper(ACTUAL, 1), "w2": lambda: whisper(ACTUAL, 2),
    "t0": lambda: whisper(MODELOS / "thewhisper-ct2", 0), "t1": lambda: whisper(MODELOS / "thewhisper-ct2", 1), "t2": lambda: whisper(MODELOS / "thewhisper-ct2", 2),
    "tb": lambda: whisper_por_tandas(MODELOS / "thewhisper-ct2"),
    "c1": lambda: cohere(MODELOS / "cohere-2.0"), "c2": lambda: cohere(MODELOS / "cohere-2.0", 18.0),
    "q1": lambda: cohere_propio(COHERE, corte=(5, 1)), "q2": lambda: cohere_propio(COHERE, 18.0, corte=(5, 1)),   # cortando donde menos se oye
    "q3": lambda: cohere_propio(COHERE, 9.0, 0.9, corte=(5, 1)), "q4": lambda: cohere_propio(COHERE, 27.0, 1.1, corte=(5, 1)),   # más despacio y más deprisa
    "d1": lambda: cohere_propio(COHERE, antes=sin_ruido, corte=(5, 1)), "d2": lambda: cohere_propio(COHERE, 18.0, antes=sin_ruido, corte=(5, 1)),
    # Cortando en la pausa de medio segundo más callada de los últimos 8: las del programa.
    "e1": lambda: cohere_propio(COHERE), "e2": lambda: cohere_propio(COHERE, 18.0), "e3": lambda: cohere_propio(COHERE, 9.0, 0.9), "e4": lambda: cohere_propio(COHERE, 27.0, 1.1),
    # Sin titubeos ni repeticiones; y sin decirle el idioma.
    "l1": lambda: cohere_propio(COHERE, modo="clean", corte=(5, 1)), "l2": lambda: cohere_propio(COHERE, 18.0, modo="clean", corte=(5, 1)),
    "a1": lambda: cohere_propio(COHERE, solo=True, corte=(5, 1)),
    "x1": lambda: qwen("Mega-ASR-8bit"), "x2": lambda: qwen("Mega-ASR-8bit", 18.0), "x3": lambda: qwen("Mega-ASR-8bit", 0.0, 120),
    "y1": lambda: qwen("Qwen3-ASR-1.7B-8bit"), "y2": lambda: qwen("Qwen3-ASR-1.7B-8bit", 18.0), "y3": lambda: qwen("Qwen3-ASR-1.7B-8bit", 0.0, 120), "z1": lambda: qwen("Qwen3-ASR-0.6B-8bit"),
    "r1": lambda: qwen_propio("Mega-ASR-8bit"), "r2": lambda: qwen_propio("Mega-ASR-8bit", 18.0), "s1": lambda: qwen_propio("Qwen3-ASR-1.7B-8bit"), "s2": lambda: qwen_propio("Qwen3-ASR-1.7B-8bit", 18.0),
    "n1": lambda: cohere(MODELOS / "cohere-nano"), "m1": lambda: cohere_propio("cohere-transcribe-2.0-nano-8bit"), "m2": lambda: cohere_propio("cohere-transcribe-2.0-nano-8bit", 9.0),
}


def trozos(grupo):
    """El audio en partes de 10 minutos, cortadas igual que en el programa, con los momentos en que hay voz."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    with wave.open(str(DATOS / f"{grupo}.wav")) as w:
        total, pos = w.getnframes(), 0
        while pos < total:
            w.setpos(pos)
            datos = np.frombuffer(w.readframes(motor.MINUTOS_POR_TROZO * 60 * SR), np.int16).astype(np.float32) / 32768
            if pos + len(datos) < total:
                datos = datos[:motor._fin_de_trozo(datos, SR)]
            yield pos / SR, datos, [(v["start"] / SR, v["end"] / SR) for v in get_speech_timestamps(datos, VadOptions(**motor.VAD_FINO))]
            pos += len(datos)


def escuchar(oyentes, grupos):
    grupos = grupos or sorted(p.stem for p in DATOS.glob("*.wav"))
    for nombre in oyentes:
        oir = None
        for g in grupos:
            destino = SALIDAS / nombre / f"{g}.json"
            if destino.exists():
                continue
            oir = oir or OYENTES[nombre]()
            idioma, t, partes = json.loads((DATOS / f"{g}.json").read_text())["idioma"], time.time(), []
            for desde, datos, voces in trozos(g):
                partes.append({"desde": desde, "voces": voces, "palabras": oir(datos, idioma, voces)})
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(json.dumps({"tardo": time.time() - t, "partes": partes}, ensure_ascii=False))
            print(f"{nombre} {g}: {time.time() - t:.0f} s, {sum(len(p['palabras']) for p in partes)} palabras", flush=True)


def programa(nombre, grupos):
    """El programa entero, del archivo a las líneas de los subtítulos, sin decirle el idioma. En NOTAS, los nombres de los personajes."""
    import threading
    for g in grupos:
        destino = SALIDAS / nombre / f"{g}.json"
        if destino.exists():
            continue
        t, avisos = time.time(), []
        video = motor.analizar(DATOS / f"{g}.wav")
        p = motor.Proyecto(video, video.origenes()[0], "large-v3-turbo", "Latinoamérica", W / "tmp" / nombre, notas=os.environ.get("NOTAS", ""))
        p.borrar_avance()
        try:
            p.obtener_texto(avisos.append, lambda f: None, threading.Event())
        except motor.ErrorUsuario as e:   # nadie habla en todo el audio
            avisos.append(f"OJO: {e}")
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps({"tardo": time.time() - t, "partes": [{"desde": 0, "voces": [], "palabras": [
            (l.inicio, l.fin, f" {l.texto}", 1.0) for l in p.lineas]}]}, ensure_ascii=False))
        print(f"{nombre} {g}: {time.time() - t:.0f} s, {len(p.lineas)} líneas, idioma {p.estado.get('idioma')}", *[a for a in avisos if "OJO" in a or "gráfica" in a], sep="\n   ", flush=True)


def detectar(grupos):
    """¿Reconoce cada modelo de Whisper el idioma, con el mismo método del programa?"""
    import threading
    for nombre in ("w1", "t1"):
        OYENTES[nombre]()
        oido = motor.Oido.__new__(motor.Oido)
        oido.modelo = _abiertos[ACTUAL if nombre == "w1" else MODELOS / "thewhisper-ct2"]
        malos = []
        for g in grupos or sorted(p.stem for p in DATOS.glob("*_a.wav")):
            with wave.open(str(DATOS / f"{g}.wav")) as w:
                r = oido.idioma_de(w, threading.Event())
            if not r or r[0][0] != referencia(g)[1] or r[0][1] < .8:
                malos.append(f"{g}: " + (" ".join(f"{i} {v:.2f}" for i, v in r[:3]) or "nada"))
        print(f"{nombre}: {len(malos)} dudosos o equivocados", *malos, sep="\n   ", flush=True)


# ------------------------------------------------------------ la medida

def normalizar(texto, idioma):
    """Sin mayúsculas ni signos. En inglés, además, con los números y las contracciones escritos siempre igual."""
    from whisper_normalizer.english import EnglishTextNormalizer
    texto = re.sub(r"\[[^\]]*\]", " ", texto)
    if idioma == "en":   # «alright» y «all right» son maneras de escribir lo mismo, no un error de oído
        iguales = {"alright": "all right", "goodnight": "good night", "goodbye": "good bye", "okay": "ok"}
        return " ".join(iguales.get(p, p) for p in EnglishTextNormalizer()(texto).split()).split()
    texto = unicodedata.normalize("NFKC", texto).lower()
    texto = texto.replace("ё", "е") if idioma == "ru" else texto
    if idioma == "ar":   # las vocales y los adornos de algunas letras se ponen o no según quién escribe
        texto = re.sub(r"[\u064b-\u065f\u0640]", "", texto).translate(str.maketrans("أإآىة", "اااية"[:4] + "ه"))
    texto = "".join(" " if unicodedata.category(c)[0] in "PSZC" else c for c in texto)
    # Chino, japonés y coreano no separan palabras, o no siempre igual: se cuentan las letras.
    return list(texto.replace(" ", "")) if idioma in ("zh", "ja", "ko") else texto.split()


def errores(ref, oido):
    from rapidfuzz.distance import Levenshtein
    e = Levenshtein.editops(ref, oido)
    tipos = [x.tag for x in e]
    return len(tipos), tipos.count("replace"), tipos.count("delete"), tipos.count("insert")


def referencia(grupo):
    d = json.loads((DATOS / f"{grupo}.json").read_text())
    return d["texto"], d["idioma"]


def leidas(nombre, grupo):
    return json.loads((SALIDAS / nombre / f"{grupo}.json").read_text())["partes"]


def con_momentos(palabras, guia):
    """Pone cada palabra en el momento en que la oyó otra escucha; las que esa no oyó, entre sus vecinas."""
    from difflib import SequenceMatcher
    salida = []
    for (a, b), suyas in groupby(palabras, lambda p: (p.start, p.end)):
        suyas, cerca = list(suyas), [p for p in guia if a - 1 < (p.start + p.end) / 2 < b + 1]
        cuando = [None] * len(suyas)
        for i, j, n in SequenceMatcher(None, [motor._limpia(p.word) for p in suyas], [motor._limpia(p.word) for p in cerca], autojunk=False).get_matching_blocks():
            cuando[i:i + n] = [(p.start, p.end) for p in cerca[j:j + n]]
        for falta, cuales in groupby(range(len(suyas)), lambda i: cuando[i] is None):
            if falta:
                cuales = list(cuales)
                i, j, n = cuales[0], cuales[-1] + 1, len(cuales)
                fin = cuando[j][0] if j < len(suyas) else min(b, cuando[i - 1][1] + .35 * n) if i else b
                ini = cuando[i - 1][1] if i else max(a, fin - .35 * n)
                paso = max(0, fin - ini) / n
                cuando[i:j] = [(ini + k * paso, ini + (k + 1) * paso) for k in range(n)]
        salida += [p._replace(start=x, end=y) for p, (x, y) in zip(suyas, cuando)]
    return salida


def oidas(nombres, grupo):
    """Trozo a trozo, lo que oyó cada uno, y los momentos en que hay voz."""
    guia = next((g for g in ("e1", "t1") if (SALIDAS / g / f"{grupo}.json").exists()), None) if any(n[0] in "xyzrs" for n in nombres) and len(nombres) > 1 else None
    guias = leidas(guia, grupo) if guia else [None] * 999
    for guia, *partes in zip(guias, *(leidas(n, grupo) for n in nombres)):
        escuchas = [[q for p in parte["palabras"] for q in motor._por_letras(motor.Palabra(*p))] for parte in partes]
        if guia:
            ella = [q for p in guia["palabras"] for q in motor._por_letras(motor.Palabra(*p))]
            escuchas = [con_momentos(e, ella) if n[0] in "xyzrs" else e for n, e in zip(nombres, escuchas)]
        yield escuchas, partes[0]["voces"]


def fiables(nombres):
    """Cuántos son de Cohere, o de los que inventan tan poco como él. Tienen que ir los primeros."""
    return sum(n[0] not in "wt" for n in nombres)


def combinar(nombres, grupo):
    """El texto que sale de la votación del programa entre esos oyentes."""
    texto = []
    for escuchas, voces in oidas(nombres, grupo):
        if len(escuchas) == 1:
            texto += [p.word for p in escuchas[0]]
        else:
            texto += [p.word for _, p in motor._votar(motor._alinear(escuchas), voces, fiables=fiables(nombres))]
    return "".join(texto)


def puntuar(combinaciones, grupos=None):
    grupos = grupos or sorted(p.stem for p in DATOS.glob("*.wav"))
    print("| grupo | palabras |" + "".join(f" {'+'.join(c)} |" for c in combinaciones))
    sumas = {}
    for g in grupos:
        texto, idioma = referencia(g)
        ref, fila = normalizar(texto, idioma), []
        for c in combinaciones:
            if not all((SALIDAS / n / f"{g}.json").exists() for n in c):
                fila.append("—"); continue
            e = errores(ref, normalizar(combinar(c, g), idioma))
            if not ref:
                fila.append(f"{e[0]} inventadas"); continue
            fila.append(f"{100 * e[0] / len(ref):.2f} ({e[1]}/{e[2]}/{e[3]})")
            for clave in (g[-1], "ab"):
                s = sumas.setdefault((clave, idioma, "+".join(c)), [0, 0]); s[0] += e[0]; s[1] += len(ref)
        print(f"| {g} | {len(ref)} |" + "".join(f" {x} |" for x in fila), flush=True)
    for (mitad, idioma, c), (e, n) in sorted(sumas.items()):
        print(f"total {mitad} {idioma} {c}: {100 * e / n:.2f} % de {n}")


if __name__ == "__main__":
    paso = sys.argv[2]
    if paso == "datos":
        preparar()
    elif paso == "peliculas":
        peliculas()
    elif paso == "idiomas":
        idiomas()
    elif paso == "nada":
        nada()
    elif paso == "detectar":
        detectar(sys.argv[3:])
    elif paso == "programa":
        programa(sys.argv[3], sys.argv[4:])
    elif paso == "escuchar":
        escuchar(sys.argv[3].split(","), sys.argv[4:])
    else:
        puntuar([c.split("+") for c in sys.argv[3].split(",")], sys.argv[4:])
