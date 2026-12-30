"""Convierte un Whisper publicado por su autor (safetensors de Hugging Face) al formato que usa el programa. Solo necesita numpy."""
import json, shutil, sys
from pathlib import Path


def convertir(origen: Path, destino: Path, precision: str = "int8_float16", progreso=lambda f: None) -> None:
    from ctranslate2.converters import utils
    from ctranslate2.specs import common_spec, whisper_spec
    from safetensors import safe_open
    from tokenizers import Tokenizer
    c = json.loads((origen / "config.json").read_text("utf-8"))
    g = json.loads((origen / "generation_config.json").read_text("utf-8"))
    spec = whisper_spec.WhisperSpec(c["encoder_layers"], c["encoder_attention_heads"], c["decoder_layers"], c["decoder_attention_heads"])
    hechas, total = 0, c["encoder_layers"] + c["decoder_layers"]
    with safe_open(str(origen / "model.safetensors"), "np") as f:
        nombres = set(f.keys())

        def pesos(destino_, nombre):
            destino_.weight = f.get_tensor(f"{nombre}.weight")
            if f"{nombre}.bias" in nombres:
                destino_.bias = f.get_tensor(f"{nombre}.bias")

        def norma(destino_, nombre):
            destino_.gamma, destino_.beta = f.get_tensor(f"{nombre}.weight"), f.get_tensor(f"{nombre}.bias")

        def atencion(destino_, nombre, propia):
            partes = [common_spec.LinearSpec() for _ in range(3)]
            for parte, letra in zip(partes, "qkv"):
                pesos(parte, f"{nombre}.{letra}_proj")
            if propia:
                utils.fuse_linear(destino_.linear[0], partes)
            else:
                utils.fuse_linear(destino_.linear[0], partes[:1])
                utils.fuse_linear(destino_.linear[1], partes[1:])
            pesos(destino_.linear[-1], f"{nombre}.out_proj")

        pesos(spec.encoder.conv1, "model.encoder.conv1")
        pesos(spec.encoder.conv2, "model.encoder.conv2")
        for lado, parte in (("encoder", spec.encoder), ("decoder", spec.decoder)):
            parte.position_encodings.encodings = f.get_tensor(f"model.{lado}.embed_positions.weight")
            norma(parte.layer_norm, f"model.{lado}.layer_norm")
            for n, capa in enumerate(parte.layer):
                raiz = f"model.{lado}.layers.{n}"
                atencion(capa.self_attention, f"{raiz}.self_attn", True)
                norma(capa.self_attention.layer_norm, f"{raiz}.self_attn_layer_norm")
                if lado == "decoder":
                    atencion(capa.attention, f"{raiz}.encoder_attn", False)
                    norma(capa.attention.layer_norm, f"{raiz}.encoder_attn_layer_norm")
                pesos(capa.ffn.linear_0, f"{raiz}.fc1")
                pesos(capa.ffn.linear_1, f"{raiz}.fc2")
                norma(capa.ffn.layer_norm, f"{raiz}.final_layer_norm")
                hechas += 1
                progreso(hechas / total)
        spec.decoder.embeddings.weight = f.get_tensor("model.decoder.embed_tokens.weight")
        spec.decoder.projection.weight = spec.decoder.embeddings.weight   # la salida comparte pesos con la entrada
    vocabulario = Tokenizer.from_file(str(origen / "tokenizer.json"))
    primera = vocabulario.token_to_id("<|0.00|>") or c["vocab_size"] - 1501
    # Una ficha sin nombre se queda vacía: con cualquier otro, CTranslate2 cree que el modelo solo sabe inglés.
    spec.register_vocabulary([vocabulario.id_to_token(i) or (f"<|{(i - primera) * 0.02:.2f}|>" if i >= primera else "") for i in range(c["vocab_size"])])
    spec.config.suppress_ids, spec.config.suppress_ids_begin = g.get("suppress_tokens"), g.get("begin_suppress_tokens")
    spec.config.alignment_heads, spec.config.lang_ids = g["alignment_heads"], sorted(g["lang_to_id"].values())
    spec.validate()
    spec.optimize(quantization=precision)
    destino.mkdir(parents=True, exist_ok=True)
    spec.save(str(destino))
    for nombre in ("tokenizer.json", "preprocessor_config.json"):
        shutil.copy(origen / nombre, destino / nombre)


if __name__ == "__main__":
    convertir(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:4])
