"""Pasa un Whisper publicado en Hugging Face (safetensors) al formato que usa el programa (CTranslate2). Solo necesita numpy."""

import json
import shutil
import sys
from pathlib import Path

import numpy as np


class _Pesos:
    """Lee las tablas de un archivo safetensors de una en una, sin cargarlo entero."""

    def __init__(self, ruta: Path):
        with open(ruta, "rb") as f:
            largo = int.from_bytes(f.read(8), "little")
            self.indice = json.loads(f.read(largo))
        self.datos = np.memmap(ruta, np.uint8, "r", offset=8 + largo)

    def __contains__(self, nombre: str) -> bool:
        return nombre in self.indice

    def __getitem__(self, nombre: str) -> np.ndarray:
        d = self.indice[nombre]
        a, b = d["data_offsets"]
        return np.array(self.datos[a:b].view({"F32": np.float32, "F16": np.float16}[d["dtype"]]).reshape(d["shape"]))


def convertir(origen: Path, destino: Path, precision: str = "int8_float16", progreso=lambda parte: None) -> None:
    from ctranslate2.converters import utils
    from ctranslate2.specs import common_spec, whisper_spec
    from tokenizers import Tokenizer
    c = json.loads((origen / "config.json").read_text("utf-8"))
    g = json.loads((origen / "generation_config.json").read_text("utf-8"))
    p = _Pesos(origen / "model.safetensors")
    spec = whisper_spec.WhisperSpec(c["encoder_layers"], c["encoder_attention_heads"], c["decoder_layers"], c["decoder_attention_heads"])

    def pesos(sitio, nombre):
        sitio.weight = p[f"{nombre}.weight"]
        if f"{nombre}.bias" in p:
            sitio.bias = p[f"{nombre}.bias"]

    def norma(sitio, nombre):
        sitio.gamma, sitio.beta = p[f"{nombre}.weight"], p[f"{nombre}.bias"]

    def atencion(sitio, nombre, juntas):
        """«juntas»: qué tablas guarda CTranslate2 pegadas en una."""
        for lugar, letras in zip(sitio.linear, juntas):
            partes = [common_spec.LinearSpec() for _ in letras]
            for parte, letra in zip(partes, letras):
                pesos(parte, f"{nombre}.{letra}_proj")
            utils.fuse_linear(lugar, partes)
        pesos(sitio.linear[-1], f"{nombre}.out_proj")
        norma(sitio.layer_norm, f"{nombre}_layer_norm")

    pesos(spec.encoder.conv1, "model.encoder.conv1")
    pesos(spec.encoder.conv2, "model.encoder.conv2")
    hechas, total = 0, c["encoder_layers"] + c["decoder_layers"]
    for lado, parte in (("encoder", spec.encoder), ("decoder", spec.decoder)):
        parte.position_encodings.encodings = p[f"model.{lado}.embed_positions.weight"]
        norma(parte.layer_norm, f"model.{lado}.layer_norm")
        for n, capa in enumerate(parte.layer):
            raiz = f"model.{lado}.layers.{n}"
            atencion(capa.self_attention, f"{raiz}.self_attn", ["qkv"])
            if lado == "decoder":
                atencion(capa.attention, f"{raiz}.encoder_attn", ["q", "kv"])
            pesos(capa.ffn.linear_0, f"{raiz}.fc1")
            pesos(capa.ffn.linear_1, f"{raiz}.fc2")
            norma(capa.ffn.layer_norm, f"{raiz}.final_layer_norm")
            hechas += 1
            progreso(hechas / total)
    spec.decoder.embeddings.weight = p["model.decoder.embed_tokens.weight"]
    spec.decoder.projection.weight = spec.decoder.embeddings.weight   # la salida comparte tabla con la entrada
    vocabulario = Tokenizer.from_file(str(origen / "tokenizer.json"))
    # Una ficha sin nombre se queda vacía: con cualquier otro, CTranslate2 cree que el modelo solo sabe inglés.
    spec.register_vocabulary([vocabulario.id_to_token(i) or "" for i in range(c["vocab_size"])])
    spec.config.suppress_ids, spec.config.suppress_ids_begin = g.get("suppress_tokens"), g.get("begin_suppress_tokens")
    spec.config.alignment_heads, spec.config.lang_ids = g["alignment_heads"], sorted(g["lang_to_id"].values())
    spec.validate()
    spec.optimize(quantization=precision)
    # Se arma aparte y se renombra al final: si se corta a medias, la próxima vez empieza de cero.
    temporal = destino.with_name(destino.name + ".tmp")
    shutil.rmtree(temporal, ignore_errors=True)
    temporal.mkdir(parents=True)
    spec.save(str(temporal))
    for nombre in ("tokenizer.json", "preprocessor_config.json"):
        shutil.copyfile(origen / nombre, temporal / nombre)
    shutil.rmtree(destino, ignore_errors=True)
    temporal.replace(destino)


if __name__ == "__main__":
    convertir(Path(sys.argv[1]), Path(sys.argv[2]))
