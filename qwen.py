"""Qwen3-ASR en la gráfica de los Mac con chip Apple: el texto y la seguridad de cada palabra. No dice en qué momento suena.

El modelo es de Alibaba (licencia Apache 2.0). Este código es una versión reducida del de mlx-audio (licencia MIT, © 2024
Prince Canuma). Las licencias están en LICENCIAS.txt.
"""

import json
import math
from pathlib import Path

import numpy as np

from cohere import SR, _sin_bucles, cortes

IDIOMAS = {"ar": "Arabic", "cs": "Czech", "da": "Danish", "de": "German", "el": "Greek", "en": "English", "es": "Spanish", "fa": "Persian",
           "fi": "Finnish", "fr": "French", "hi": "Hindi", "hu": "Hungarian", "id": "Indonesian", "it": "Italian", "ja": "Japanese", "ko": "Korean",
           "mk": "Macedonian", "ms": "Malay", "nl": "Dutch", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sv": "Swedish",
           "th": "Thai", "tl": "Filipino", "tr": "Turkish", "vi": "Vietnamese", "yue": "Cantonese", "zh": "Chinese"}
VENTANA, A_LA_VEZ, MAXIMO = 35, 4, 500   # segundos que escucha de una vez, ventanas que atiende juntas y fichas por ventana


class Qwen:
    def __init__(self, carpeta: str | Path):
        import mlx.core as mx
        from faster_whisper.feature_extractor import FeatureExtractor
        from tokenizers import Regex, Tokenizer, decoders, models, pre_tokenizers
        carpeta = Path(carpeta)
        mx.set_cache_limit(1 << 30)
        c = json.loads((carpeta / "config.json").read_text("utf-8"))["thinker_config"]
        self.mx, self.co, self.de = mx, c["audio_config"], c["text_config"]
        self.ver = FeatureExtractor(feature_size=self.co["num_mel_bins"])
        self.fichas = Tokenizer(models.BPE.from_file(str(carpeta / "vocab.json"), str(carpeta / "merges.txt")))
        self.fichas.pre_tokenizer = pre_tokenizers.Sequence([pre_tokenizers.Split(Regex(
            r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"), "isolated"),
            pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False)])
        self.fichas.decoder = decoders.ByteLevel()
        especiales = json.loads((carpeta / "tokenizer_config.json").read_text("utf-8"))["added_tokens_decoder"]
        self.especiales = {d["content"]: int(n) for n, d in especiales.items()}
        self.finales = {self.especiales["<|im_end|>"], self.especiales["<|endoftext|>"]}
        self.p = mx.load(str(carpeta / "model.safetensors"))
        self.tipo = self.p["audio_tower.proj1.weight"].dtype

    def soltar(self) -> None:
        self.p = {}
        self.mx.clear_cache()

    # --- las piezas

    def _lineal(self, nombre, x):
        p, escalas, sesgo = self.p[f"{nombre}.weight"], self.p.get(f"{nombre}.scales"), self.p.get(f"{nombre}.bias")
        y = x @ p.T if escalas is None else self.mx.quantized_matmul(x, p, escalas, self.p[f"{nombre}.biases"], transpose=True, group_size=64, bits=8)
        return y if sesgo is None else y + sesgo

    def _norma(self, nombre, x):
        sesgo = self.p.get(f"{nombre}.bias")
        if sesgo is not None:
            return self.mx.fast.layer_norm(x, self.p[f"{nombre}.weight"], sesgo, 1e-5)
        return self.mx.fast.rms_norm(x, self.p[f"{nombre}.weight"], self.de["rms_norm_eps"])

    def _gelu(self, x):
        return x * (1 + self.mx.erf(x / math.sqrt(2))) / 2

    def _atencion(self, nombre, x, cabezas, salida, cache=None):
        """Con «cache» es la del texto, que solo mira hacia atrás; sin ella, la del audio."""
        mx, (b, t, _) = self.mx, x.shape
        q, k, v = (self._lineal(f"{nombre}.{l}_proj", x) for l in "qkv")
        ancho = q.shape[-1] // cabezas
        q, k, v = (y.reshape(b, t, -1, ancho) for y in (q, k, v))
        if cache is not None:
            q, k = self._norma(f"{nombre}.q_norm", q), self._norma(f"{nombre}.k_norm", k)
        q, k, v = (y.transpose(0, 2, 1, 3) for y in (q, k, v))
        if cache is not None:
            antes = cache[0].shape[2] if cache else 0
            q, k = (mx.fast.rope(y, ancho, traditional=False, base=float(self.de["rope_theta"]), scale=1.0, offset=antes) for y in (q, k))
            if cache:
                k, v = mx.concatenate((cache[0], k), axis=2), mx.concatenate((cache[1], v), axis=2)
            cache[:] = k, v
        y = mx.fast.scaled_dot_product_attention(q, k, v, scale=ancho ** -0.5, mask="causal" if cache is not None and t > 1 else None)
        return self._lineal(f"{nombre}.{salida}", y.transpose(0, 2, 1, 3).reshape(b, t, -1))

    def _oir(self, mel):
        """Varios audios de segundos completos e igual de largos: 13 vectores por segundo de cada uno."""
        mx, p, (n, bandas, largo) = self.mx, self.p, mel.shape
        x = mel.reshape(n, bandas, -1, 100).transpose(0, 2, 1, 3).reshape(-1, bandas, 100, 1)   # cada segundo por separado
        for capa in (1, 2, 3):
            x = self._gelu(mx.conv2d(x, p[f"audio_tower.conv2d{capa}.weight"], stride=2, padding=1) + p[f"audio_tower.conv2d{capa}.bias"])
        x = self._lineal("audio_tower.conv_out", x.transpose(0, 2, 3, 1).reshape(x.shape[0], x.shape[2], -1))
        ancho = x.shape[-1]
        pasos = np.arange(x.shape[1])[:, None] * np.exp(-math.log(10000) / (ancho // 2 - 1) * np.arange(ancho // 2))[None]
        x = (x + mx.array(np.concatenate((np.sin(pasos), np.cos(pasos)), 1).astype(np.float32)).astype(self.tipo)).reshape(n, -1, ancho)
        salida, bloque = [], 13 * self.co["n_window_infer"] // 100   # se atiende por bloques de 8 segundos
        enteros = x.shape[1] // bloque * bloque
        for y in (x[:, :enteros].reshape(-1, bloque, ancho), x[:, enteros:]):
            if y.shape[1] and y.shape[0]:
                for capa in range(self.co["encoder_layers"]):
                    c = f"audio_tower.layers.{capa}"
                    y = y + self._atencion(f"{c}.self_attn", self._norma(f"{c}.self_attn_layer_norm", y), self.co["encoder_attention_heads"], "out_proj")
                    y = y + self._lineal(f"{c}.fc2", self._gelu(self._lineal(f"{c}.fc1", self._norma(f"{c}.final_layer_norm", y))))
                salida.append(y.reshape(n, -1, ancho))
        x = self._norma("audio_tower.ln_post", mx.concatenate(salida, axis=1))
        return self._lineal("audio_tower.proj2", self._gelu(self._lineal("audio_tower.proj1", x)))

    def _letras(self, fichas):
        return self.mx.dequantize(*(self.p[f"model.embed_tokens.{q}"][fichas] for q in ("weight", "scales", "biases")), group_size=64, bits=8)

    def _decir(self, x, caches):
        """Los puntos de cada ficha posible para seguir después de esas."""
        for n, cache in enumerate(caches):
            c = f"model.layers.{n}"
            x = x + self._atencion(f"{c}.self_attn", self._norma(f"{c}.input_layernorm", x), self.de["num_attention_heads"], "o_proj", cache)
            y = self._norma(f"{c}.post_attention_layernorm", x)
            y = self._lineal(f"{c}.mlp.gate_proj", y)
            x = x + self._lineal(f"{c}.mlp.down_proj", y * self.mx.sigmoid(y) * self._lineal(f"{c}.mlp.up_proj", self._norma(f"{c}.post_attention_layernorm", x)))
        return self._lineal("model.embed_tokens", self._norma("model.norm", x[:, -1]))

    # --- escuchar

    def _pedido(self, idioma, nombres):
        """Lo que va antes y después del audio. Los nombres se le dan como contexto, y así los escribe bien."""
        e, texto = self.especiales, lambda t: self.fichas.encode(t).ids
        antes = [e["<|im_start|>"], *texto(f"system\n{nombres}"), e["<|im_end|>"], *texto("\n"), e["<|im_start|>"], *texto("user\n"), e["<|audio_start|>"]]
        despues = [e["<|audio_end|>"], e["<|im_end|>"], *texto("\n"), e["<|im_start|>"], *texto("assistant\n"), *texto(f"language {IDIOMAS[idioma]}"), e["<asr_text>"]]
        return antes, despues

    def escuchar(self, datos: np.ndarray, idioma: str, desfase: float = 0, nombres: str = "", ventana: float = VENTANA):
        """Va entregando, por cada ventana, (segundo en que empieza, segundo en que acaba, [(palabra, seguridad), ...])."""
        mx, ventanas, (antes, despues) = self.mx, cortes(datos, desfase, ventana), self._pedido(idioma, nombres)
        for n in range(0, len(ventanas), A_LA_VEZ):
            grupo = [v for v in ventanas[n:n + A_LA_VEZ] if v[1] - v[0] >= SR // 10]
            if not grupo:
                continue
            largo = math.ceil(max(b - a for a, b in grupo) / SR) * SR
            mel = np.stack([self.ver(np.pad(datos[a:b], (0, largo - (b - a))), padding=0)[:, :largo // 160] for a, b in grupo])
            oido = self._oir(mx.array(mel).astype(self.tipo))
            x = mx.concatenate([mx.repeat(self._letras(mx.array(antes))[None], len(grupo), 0), oido, mx.repeat(self._letras(mx.array(despues))[None], len(grupo), 0)], axis=1)
            caches = [[] for _ in range(self.de["num_hidden_layers"])]
            dichas, acabadas = [[] for _ in grupo], set()
            for _ in range(MAXIMO):
                puntos = self._decir(x, caches).astype(mx.float32)
                mejor = mx.argmax(puntos, axis=-1)
                seguridad = mx.exp(puntos.max(-1) - mx.logsumexp(puntos, axis=-1))
                mx.eval(mejor, seguridad)
                for k, (ficha, s) in enumerate(zip(mejor.tolist(), seguridad.tolist())):
                    if ficha in self.finales:
                        acabadas.add(k)
                    elif k not in acabadas:
                        dichas[k].append((ficha, s))
                if len(acabadas) == len(grupo):
                    break
                x = self._letras(mejor[:, None])
            for (a, b), suyas in zip(grupo, dichas):
                yield a / SR, b / SR, _sin_bucles(self._palabras(suyas))

    def _palabras(self, dichas) -> list[tuple[str, float]]:
        grupos = []
        for ficha, s in dichas:
            pieza = self.fichas.id_to_token(ficha)
            if pieza is None or ficha >= self.especiales["<|endoftext|>"]:
                continue
            guion = pieza.startswith("-") and grupos and self.fichas.decode(grupos[-1][0])[-1:].isalnum()   # «well» y «-known», como los demás modelos
            if not grupos or pieza.startswith("Ġ") or guion:
                grupos.append(([ficha], [s], "" if guion else " "))
            else:
                grupos[-1][0].append(ficha), grupos[-1][1].append(s)
        return [(separa + self.fichas.decode(f).strip(), min(s)) for f, s, separa in grupos if self.fichas.decode(f).strip()]
