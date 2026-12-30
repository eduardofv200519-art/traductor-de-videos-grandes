"""Cohere Transcribe 2 en la gráfica de los Mac con chip Apple: texto, momento de cada palabra y seguridad.

El modelo es de Cohere (licencia Apache 2.0). Este código es una versión reducida del de mlx-audio (licencia MIT, © Prince
Canuma, y © 2026 Neywa Labs Inc.), que a su vez adapta el de Hugging Face Transformers (licencia Apache 2.0).
"""

import json
import math
import unicodedata
from pathlib import Path

import numpy as np

IDIOMAS = {"ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"}
SR = 16000
VENTANA, BUSCA = 35, 5   # segundos que escucha de una vez, y en cuántos del final busca un silencio para cortar
A_LA_VEZ = 4             # ventanas que atiende juntas: la gráfica rinde más
MAXIMO = 500             # fichas por ventana: el triple de lo que cabe hablando rápido
_SIGNOS = {"", *",.!?;:…，。！？；：、」』）"}


def cortes(datos: np.ndarray, desfase: float = 0) -> list[tuple[int, int]]:
    """Reparte el audio en ventanas, cada una hasta el momento más callado de sus últimos segundos.
    Con «desfase» la primera es más corta: así otra escucha corta en sitios distintos."""
    pos, salida, paso = 0, [], SR // 10
    while pos < len(datos):
        fin = pos + int((desfase if desfase and not salida else VENTANA) * SR)
        if fin < len(datos):
            cola = datos[fin - BUSCA * SR:fin]
            energia = (cola[: len(cola) // paso * paso].reshape(-1, paso) ** 2).mean(1)
            fin += int(energia.argmin()) * paso + paso // 2 - BUSCA * SR
        salida.append((pos, min(fin, len(datos))))
        pos = salida[-1][1]
    return salida


# ------------------------------------------------------- lo que ve el modelo

def _filtros(bandas: int = 128, n_fft: int = 512) -> np.ndarray:
    """Las bandas de frecuencia, en la escala «mel» de Slaney."""
    paso = math.log(6.4) / 27
    m = np.linspace(0, 15 + math.log(SR / 2 / 1000) / paso, bandas + 2)
    puntos = np.where(m >= 15, 1000 * np.exp(paso * (m - 15)), 200 / 3 * m)
    rampas, ancho = puntos[None] - np.linspace(0, SR / 2, n_fft // 2 + 1)[:, None], np.diff(puntos)
    banda = np.maximum(0, np.minimum(-rampas[:, :-2] / ancho[:-1], rampas[:, 2:] / ancho[1:]))
    return (banda * (2 / (puntos[2:] - puntos[:-2]))).astype(np.float32)


def _espectro(onda: np.ndarray, filtros: np.ndarray) -> np.ndarray:
    """Un renglón cada 10 ms con la fuerza de cada banda, igualada para que dé lo mismo grabado alto o bajo."""
    onda = onda + 1e-5 * np.random.default_rng(len(onda)).standard_normal(len(onda), np.float32)
    onda = np.concatenate((onda[:1], onda[1:] - 0.97 * onda[:-1]))
    marcos = np.lib.stride_tricks.sliding_window_view(np.pad(onda, 256), 512)[::160][: len(onda) // 160]
    fuerza = np.abs(np.fft.rfft(marcos * np.pad(np.hanning(400), 56), axis=1)) ** 2
    mel = np.log(fuerza @ filtros + 2.0 ** -24)
    return ((mel - mel.mean(0)) / (mel.std(0, ddof=1) + 1e-5)).astype(np.float32)


# ----------------------------------------------------------------- el modelo

def aligerar(origen: Path, destino: Path, progreso=lambda parte: None) -> None:
    """Guarda el modelo con sus tablas grandes en 8 bits: ocupa la mitad, en el disco y en la memoria."""
    import mlx.core as mx
    pesos, salida = mx.load(str(origen)), {}
    for n, nombre in enumerate(sorted(pesos)):
        p = pesos.pop(nombre)
        if nombre.startswith("preprocessor.") or nombre.endswith("num_batches_tracked"):
            continue
        if p.ndim == 3 and p.shape[2] == 1 and "pointwise" in nombre:
            p = p[:, :, 0]
        if p.ndim == 2 and nombre.endswith(".weight") and p.shape[1] % 64 == 0 and "embedding" not in nombre and "aux_ctc" not in nombre:
            raiz = nombre.removesuffix("weight")
            p, salida[f"{raiz}scales"], salida[f"{raiz}biases"] = mx.quantize(p, group_size=64, bits=8)
            mx.eval(p, salida[f"{raiz}scales"], salida[f"{raiz}biases"])
        else:
            mx.eval(p)
        salida[nombre] = p
        progreso((n + 1) / (n + 1 + len(pesos)))
    mx.save_safetensors(str(destino), salida)


class Cohere:
    def __init__(self, carpeta: str | Path):
        import mlx.core as mx
        from tokenizers import Tokenizer
        carpeta = Path(carpeta)
        mx.set_cache_limit(1 << 30)   # si no, MLX se guarda toda la memoria que ha ido usando
        self.mx, c = mx, json.loads((carpeta / "config.json").read_text("utf-8"))
        self.co, self.de, a = c["encoder_config"], c["decoder_config"], c["alignment_head_config"]
        self.capa_letras, self.capa_bordes, self.saltos = a["word_timestamp_layer"], a["word_boundary_layer"], a["word_boundary_dilations"]
        self.principio, self.fin = c["decoder_start_token_id"], c["eos_token_id"]
        self.fichas = Tokenizer.from_file(str(carpeta / "tokenizer.json"))
        self.letras = Tokenizer.from_file(str(carpeta / "alignment_tokenizer" / "tokenizer.json"))
        self.nada = self.letras.token_to_id("▁")
        self.filtros, self.p = _filtros(), {}
        for archivo in sorted(carpeta.glob("model*.safetensors")):
            self.p.update(mx.load(str(archivo)))
        procesador = mx.default_device() == mx.Device(mx.cpu)   # solo para las pruebas: ahí el formato corto va lentísimo
        for nombre, p in self.p.items():
            if procesador and p.dtype == mx.bfloat16:
                p = p.astype(mx.float32)
            if p.ndim == 4 or p.ndim == 3 and not nombre.startswith("preprocessor."):   # MLX pone los canales al final
                p = p.transpose(0, 2, 3, 1) if p.ndim == 4 else p.transpose(0, 2, 1)
            self.p[nombre] = p
        self.tipo = self.p["encoder.final_norm.weight"].dtype

    # --- las piezas

    def _lineal(self, nombre, x):
        p, escalas = self.p[f"{nombre}.weight"], self.p.get(f"{nombre}.scales")
        if escalas is not None:
            x = self.mx.quantized_matmul(x, p, escalas, self.p[f"{nombre}.biases"], transpose=True, group_size=64, bits=8)
        else:
            x = x @ (p[:, 0] if p.ndim == 3 else p).T
        return x + self.p[f"{nombre}.bias"] if f"{nombre}.bias" in self.p else x

    def _norma(self, nombre, x):
        return self.mx.fast.rms_norm(x, self.p[f"{nombre}.weight"], self.co["rms_norm_eps"])

    def _conv(self, nombre, x, **opciones):
        p = self.p[f"{nombre}.weight"].astype(x.dtype)
        return (self.mx.conv1d if x.ndim == 3 else self.mx.conv2d)(x, p, **opciones) + self.p[f"{nombre}.bias"].astype(x.dtype)

    def _silu(self, x):
        return x * self.mx.sigmoid(x)

    def _red(self, nombre, x):
        return self._lineal(f"{nombre}.down_proj", self._silu(self._lineal(f"{nombre}.gate_proj", x)) * self._lineal(f"{nombre}.up_proj", x))

    def _atencion(self, nombre, x, mascara, cabezas, letras, salida, cache=None, memoria=None):
        """Con «memoria» mira el audio; sin ella, se mira a sí misma."""
        mx, (b, t, _) = self.mx, x.shape
        q = self._norma(f"{nombre}.q_norm", self._lineal(f"{nombre}.{letras[0]}", x).reshape(b, t, cabezas, -1)).transpose(0, 2, 1, 3)
        ancho = q.shape[-1]
        if memoria is not None and cache:
            k, v = cache
        else:
            de = x if memoria is None else memoria
            k = self._norma(f"{nombre}.k_norm", self._lineal(f"{nombre}.{letras[1]}", de).reshape(b, de.shape[1], -1, ancho)).transpose(0, 2, 1, 3)
            v = self._lineal(f"{nombre}.{letras[2]}", de).reshape(b, de.shape[1], -1, ancho).transpose(0, 2, 1, 3)
        if memoria is None:
            antes = cache[0].shape[2] if cache else 0
            q, k = (mx.fast.rope(y, ancho, traditional=False, base=10000.0, scale=1.0, offset=antes) for y in (q, k))
            if cache:
                k, v = mx.concatenate((cache[0], k), axis=2), mx.concatenate((cache[1], v), axis=2)
        if cache is not None:
            cache[:] = k, v
        y = mx.fast.scaled_dot_product_attention(q, k, v, scale=ancho ** -0.5, mask=mascara)
        return self._lineal(f"{nombre}.{salida}", y.transpose(0, 2, 1, 3).reshape(b, t, -1))

    def _oir(self, mel, largos):
        """El audio, ya entendido: un vector cada 80 ms, dónde hay audio de verdad, y dos estados intermedios para situar las palabras."""
        mx, p, estados = self.mx, self.p, {}

        def hay(x):
            return (mx.arange(x.shape[1])[None] < largos[:, None]).reshape(x.shape[0], x.shape[1], *[1] * (x.ndim - 2)).astype(x.dtype)

        x = mel[..., None]
        x = x * hay(x)
        for n in (0, 2, 3, 5, 6):
            encoge = n in (0, 2, 5)
            x = self._conv(f"encoder.pre_encode.conv.{n}", x, stride=1 + encoge, padding=int(encoge), groups=x.shape[-1] if n in (2, 5) else 1)
            if encoge:
                largos = (largos - 1) // 2 + 1
            x = x * hay(x)
            if n in (0, 3, 6):
                x = self._silu(x)
        x = self._lineal("encoder.pre_encode.out", x.transpose(0, 1, 3, 2).reshape(x.shape[0], x.shape[1], -1))
        valido, mascara = hay(x), mx.arange(x.shape[1])[None] < largos[:, None]
        for n in range(self.co["num_hidden_layers"]):
            c = f"encoder.layers.{n}"
            x = x + 0.5 * self._red(f"{c}.feed_forward1", self._norma(f"{c}.norm_feed_forward1", x))
            x = x + self._atencion(f"{c}.self_attn", self._norma(f"{c}.norm_self_att", x), mascara[:, None, None], self.co["num_attention_heads"],
                                   ("linear_q", "linear_k", "linear_v"), "linear_out")
            a, b = mx.split(self._lineal(f"{c}.conv.pointwise_conv1", self._norma(f"{c}.norm_conv", x)), 2, axis=-1)
            y = self._conv(f"{c}.conv.depthwise_conv", a * mx.sigmoid(b) * valido, padding=self.co["conv_kernel_size"] // 2, groups=a.shape[-1])
            y = (y - p[f"{c}.conv.batch_norm.running_mean"]) * mx.rsqrt(p[f"{c}.conv.batch_norm.running_var"] + 1e-5)
            x = x + self._lineal(f"{c}.conv.pointwise_conv2", self._silu(y * p[f"{c}.conv.batch_norm.weight"] + p[f"{c}.conv.batch_norm.bias"]))
            x = x + 0.5 * self._red(f"{c}.feed_forward2", self._norma(f"{c}.norm_feed_forward2", x))
            if n in (self.capa_letras, self.capa_bordes):
                estados[n] = x.astype(mx.float32)
        return self._norma("encoder.final_norm", x), mascara, estados

    def _decir(self, fichas, memoria, mascara, caches):
        """Lo que piensa que viene después de esas fichas."""
        x = self.p["transf_decoder._decoder.embedding.token_embedding.weight"][fichas]
        for n, (propia, ajena) in enumerate(caches):
            c = f"transf_decoder._decoder.layers.{n}"
            nombres = ("q_proj", "k_proj", "v_proj")
            x = x + self._atencion(f"{c}.self_attention", self._norma(f"{c}.self_norm", x), "causal" if fichas.shape[1] > 1 else None,
                                   self.de["num_attention_heads"], nombres, "o_proj", propia)
            x = x + self._atencion(f"{c}.cross_attention", self._norma(f"{c}.cross_norm", x), mascara[:, None, None], self.de["num_attention_heads"],
                                   nombres, "o_proj", ajena, memoria)
            x = x + self._red(f"{c}.ffn", self._norma(f"{c}.ffn_norm", x))
        return self._elegir(self._norma("transf_decoder._decoder.final_norm", x[:, -1]))

    def _elegir(self, x):
        """Los puntos de cada ficha posible: la tabla de entrada, leída al revés."""
        return x @ self.p["transf_decoder._decoder.embedding.token_embedding.weight"].T

    def _bordes(self, estado, mel):
        """Cuánto se parece cada centésima de segundo al principio y al final de una palabra."""
        mx, c = self.mx, "aux_ctc.boundary_head"
        x = self._lineal32(f"{c}.enc_proj", estado)[:, :, None] + self.p[f"{c}.sub"].astype(mx.float32)
        x = x.reshape(x.shape[0], -1, x.shape[-1])[:, : mel.shape[1]]
        x = x + self._conv(f"{c}.mel_proj", mel[:, : x.shape[1]], padding=2)
        for n, salto in enumerate(self.saltos):
            y = (x - x.mean((1, 2), keepdims=True)) * mx.rsqrt(x.var((1, 2), keepdims=True) + 1e-5)
            y = y * self.p[f"{c}.blocks.{n}.norm.weight"].astype(mx.float32) + self.p[f"{c}.blocks.{n}.norm.bias"].astype(mx.float32)
            y = self._conv(f"{c}.blocks.{n}.conv", y, padding=2 * salto, dilation=salto)
            y = y * (1 + mx.erf(y / math.sqrt(2))) / 2
            x = x + self._conv(f"{c}.blocks.{n}.pw", y)
        return self._conv(f"{c}.out", x)

    def _lineal32(self, nombre, x):
        return x @ self.p[f"{nombre}.weight"].astype(self.mx.float32).T + self.p[f"{nombre}.bias"].astype(self.mx.float32)

    # --- escuchar

    def escuchar(self, datos: np.ndarray, idioma: str, desfase: float = 0):
        """Va entregando, ventana a ventana, (segundo en que acaba, [(inicio, fin, palabra, seguridad), ...])."""
        ventanas = cortes(datos, desfase)
        for n in range(0, len(ventanas), A_LA_VEZ):
            grupo = [v for v in ventanas[n:n + A_LA_VEZ] if v[1] - v[0] >= SR // 10]   # menos de una décima no es nada
            if grupo:
                for (a, b), palabras in zip(grupo, self._varias([datos[a:b] for a, b in grupo], idioma)):
                    yield b / SR, [(a / SR + i, a / SR + f, texto, seguridad) for texto, i, f, seguridad in palabras]

    def _varias(self, ondas, idioma):
        mx, rasgos = self.mx, [_espectro(o, self.filtros) for o in ondas]
        largos = [len(r) for r in rasgos]
        mel = mx.array(np.stack([np.pad(r, ((0, max(largos) - len(r)), (0, 0))) for r in rasgos]))
        oido, mascara, estados = self._oir(mel.astype(self.tipo), mx.array(largos))
        memoria = self._lineal("transf_decoder._decoder.encoder_bridge", oido)
        caches = [([], []) for _ in range(self.de["num_hidden_layers"])]
        pedido = "<|startofcontext|><|startoftranscript|><|pnc|><|verbatim|>" + f"<|{idioma}|>"
        sigue = mx.array([[self.principio, *self.fichas.encode(pedido, add_special_tokens=False).ids]] * len(ondas))
        dichas, seguras, acabadas = [[] for _ in ondas], [[] for _ in ondas], set()
        for _ in range(MAXIMO):
            puntos = self._decir(sigue, memoria, mascara, caches).astype(mx.float32)
            mejor = mx.argmax(puntos, axis=-1)
            seguridad = mx.exp(puntos.max(-1) - mx.logsumexp(puntos, axis=-1))
            mx.eval(mejor, seguridad)
            for k, (ficha, s) in enumerate(zip(mejor.tolist(), seguridad.tolist())):
                if ficha == self.fin:
                    acabadas.add(k)
                elif k not in acabadas:
                    dichas[k].append(ficha), seguras[k].append(s)
            if len(acabadas) == len(ondas):
                break
            sigue = mejor[:, None]
        for k, largo in enumerate(largos):
            yield self._situar(dichas[k], seguras[k], idioma, {n: e[k:k + 1, : -(-largo // 8)] for n, e in estados.items()}, mel[k:k + 1, :largo])

    def _palabras(self, fichas, seguras, idioma) -> list[tuple[str, float]]:
        """Junta las fichas en palabras. Cada una es tan segura como su ficha más dudosa."""
        letras, grupos = idioma in ("ja", "zh"), []
        leer = lambda f: self.fichas.decode(f, skip_special_tokens=True)
        for f, s in zip(fichas, seguras):
            pieza = self.fichas.id_to_token(f) or ""
            if pieza.startswith("<|") and pieza.endswith("|>"):
                continue
            anterior = leer(grupos[-1][0]) if grupos else ""
            # «well-known» se guarda como « well» y «-known», igual que lo hace Whisper: así se pueden comparar.
            guion = pieza.startswith("-") and anterior[-1:].isalnum()
            # En chino y japonés cada letra va suelta, pero las raras vienen repartidas en varias fichas.
            suelta = letras and "\ufffd" not in anterior and leer([f]).strip() not in _SIGNOS
            if not grupos or suelta or guion or pieza.startswith("▁"):
                grupos.append(([f], [s], "" if letras or guion else " "))
            else:
                grupos[-1][0].append(f), grupos[-1][1].append(s)
        return [(separa + leer(f).strip(), min(s)) for f, s, separa in grupos if leer(f).strip()]

    def _situar(self, fichas, seguras, idioma, estados, mel) -> list[tuple[str, float, float, float]]:
        """Busca en qué momento se dice cada palabra: primero sus letras, y luego los bordes que mejor le encajan."""
        mx, largo = self.mx, mel.shape[1]
        palabras = self._palabras(fichas, seguras, idioma)
        suyas = [[l for l in self.letras.encode(unicodedata.normalize("NFKC", p.strip()).casefold(), add_special_tokens=False).ids if l != self.nada]
                 for p, _ in palabras]
        todas, tiempos = [l for ls in suyas for l in ls], [None] * len(palabras)
        if todas:
            distintas = sorted({self.nada, *todas})
            c, estado = f"aux_ctc.heads.{self.capa_letras}.net.1", estados[self.capa_letras][0]
            cuales = mx.array(distintas)
            puntos = estado @ self.p[f"{c}.weight"][cuales, 0].astype(mx.float32).T + self.p[f"{c}.bias"][cuales].astype(mx.float32)
            anclas = _repartir(np.array(puntos), [distintas.index(l) for l in todas], distintas.index(self.nada))
            if anclas:
                paso, i, tramos = 8 * estado.shape[0] // (anclas[-1][2]), 0, []
                for ls in suyas:
                    tramos.append((anclas[i][0] * paso, anclas[i + len(ls) - 1][1] * paso) if ls else None)
                    i += len(ls)
                bordes = np.array(self._bordes(estados[self.capa_bordes], mel)[0], np.float64)
                bordes = -np.logaddexp(0, -np.concatenate((bordes, bordes[-1:])))
                ciertos = [t for t in tramos if t]
                puestos = iter(_poner_bordes(bordes, ciertos) or [(a, min(b, largo)) for a, b in ciertos])
                tiempos = [next(puestos) if t else None for t in tramos]
        salida, ultimo = [], 0.0
        for (texto, seguridad), t in zip(palabras, tiempos):   # lo que no tiene letras va pegado a lo anterior
            inicio, fin = (t[0] / 100, t[1] / 100) if t else (ultimo, ultimo)
            salida.append((texto, inicio, fin, seguridad))
            ultimo = fin
        return salida


def _repartir(puntos: np.ndarray, letras: list[int], nada: int) -> list[tuple[int, int, int]]:
    """Reparte las letras, en orden, por el audio (alineamiento CTC). Devuelve principio, fin y total de pasos."""
    hacen_falta = len(letras) + sum(a == b for a, b in zip(letras, letras[1:]))
    partes = 1 if hacen_falta <= len(puntos) else 2   # si se habla muy rápido, medio paso por letra
    if hacen_falta > partes * len(puntos):
        return []
    estados = np.full(2 * len(letras) + 1, nada)
    estados[1::2] = letras
    salta = np.zeros(len(estados), bool)
    salta[2:] = (estados[2:] != nada) & (estados[2:] != estados[:-2])
    total = partes * len(puntos)
    antes, viene = np.full(len(estados), -np.inf), np.zeros((total, len(estados)), np.int8)
    antes[:2] = puntos[0, estados[:2]]
    infinito = np.array([-np.inf, -np.inf])
    for t in range(1, total):
        opciones = np.stack((antes, np.concatenate((infinito[:1], antes[:-1])), np.where(salta, np.concatenate((infinito, antes[:-2])), -np.inf)))
        viene[t] = opciones.argmax(0)
        antes = opciones.max(0) + puntos[t // partes, estados]
    e = len(estados) - (1 if antes[-1] >= antes[-2] else 2)
    if not np.isfinite(antes[e]):
        return []
    camino = np.empty(total, np.int64)
    for t in range(total - 1, -1, -1):
        camino[t] = e
        e -= int(viene[t, e])
    desde, hasta = np.searchsorted(camino, np.arange(len(estados))), np.searchsorted(camino, np.arange(len(estados)), "right")
    return [(int(desde[n]), int(hasta[n]), total) for n in range(1, len(estados), 2)]


def _poner_bordes(puntos: np.ndarray, anclas: list[tuple[int, int]], ventana=48, castigo=0.05, minimo=6) -> list[tuple[int, int]] | None:
    """Coloca principio y fin de cada palabra donde más lo parecen, cerca de su ancla, en orden y sin montarse."""
    imposible, pasos = -1e18, []
    for n in range(2 * len(anclas)):
        ancla = anclas[n // 2][n % 2]
        bajo, alto = max(0, ancla - ventana), min(len(puntos) - 1, ancla + ventana)
        if bajo > alto:
            return None
        sitios = np.arange(bajo, alto + 1)
        valores, indice = puntos[bajo:alto + 1, n % 2] - castigo * np.abs(sitios - ancla), None
        if pasos:
            antes, mejor, cual = pasos[-1][0], pasos[-1][1], pasos[-1][2]
            ultimo = np.minimum(sitios - (minimo if n % 2 else 0), antes + len(mejor) - 1) - antes
            llega, ultimo = ultimo >= 0, np.maximum(ultimo, 0)
            suma = np.where(llega, mejor[ultimo], imposible)
            valores, indice = np.where(suma > imposible / 2, valores + suma, imposible), np.where(llega, cual[ultimo], 0)
        if valores.max() < imposible / 2:
            return None
        mejor = np.maximum.accumulate(valores)
        cual = np.maximum.accumulate(np.where(valores >= mejor, np.arange(len(valores)), 0))
        pasos.append((bajo, mejor, cual, indice, valores))
    i = int(pasos[-1][4].argmax())
    camino = [pasos[-1][0] + i]
    for n in range(len(pasos) - 1, 0, -1):
        i = int(pasos[n][3][i])
        camino.append(pasos[n - 1][0] + i)
    camino.reverse()
    return list(zip(camino[::2], camino[1::2]))
