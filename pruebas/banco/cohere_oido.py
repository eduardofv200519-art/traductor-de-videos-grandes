"""Cohere Transcribe 2 en la gráfica del chip Apple: texto, momento de cada palabra y seguridad."""
import json
from pathlib import Path
import numpy as np

IDIOMAS = {"ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"}

SIGNOS = {"", *",.!?;:…，。！？；：、」』）"}


class Cohere:
    def __init__(self, carpeta: str):
        import mlx.core as mx
        from mlx.utils import tree_unflatten
        from mlx_audio.stt.models.cohere_asr_v2 import Model, load_source_weights
        from mlx_audio.stt.models.cohere_asr_v2.alignment import ReferenceAligner
        config = json.loads((Path(carpeta) / "config.json").read_text())
        self.mx, self.m = mx, Model(config)
        self.m.load_weights(list(self.m.sanitize(load_source_weights(carpeta)).items()), strict=True)
        self.m.eval()
        Model.post_load_hook(self.m, carpeta)
        c = self.m.config
        self.paso = c.encoder_config["subsampling_factor"]
        self.alineador = ReferenceAligner(self.m._tokenizer, window=c.word_boundary_window_frames, penalty=c.word_boundary_penalty,
                                          min_duration=c.word_boundary_min_duration_frames, subsampling_factor=self.paso,
                                          alignment_tokenizer=self.m._alignment_tokenizer, hop_duration=0.01)

    def cortes(self, datos, sr=16000, ventana=35.0, busca=5.0, desfase=0.0):
        """Los límites de cada tramo, en el momento más callado de los últimos segundos de cada ventana."""
        n, pos, salida = len(datos), 0, []
        v, b, w = int(ventana * sr), int(busca * sr), sr // 10
        primera = int(desfase * sr) or v
        while pos < n:
            fin = min(pos + (primera if not salida else v), n)
            if fin < n:
                cola = datos[fin - b:fin]
                e = (cola[: len(cola) // w * w].reshape(-1, w) ** 2).mean(1)
                fin = fin - b + int(e.argmin()) * w + w // 2
            salida.append((pos, fin)); pos = fin
        return salida

    def tramo(self, onda, idioma, modo="verbatim", maximo=1024):
        """Un tramo de hasta 35 s: lista de (texto de la palabra, inicio, fin, seguridad)."""
        mx, m = self.mx, self.m
        rasgos, largos = m._frontend([mx.array(onda)])
        rasgos = rasgos.astype(m.model["encoder"].subsampler.layers[0].weight.dtype)
        cod, valido, estados = m.encode(rasgos, largos, timestamps=True)
        memoria, cache = m.model["decoder"].proj(cod), m.make_cache()
        ids, fichas, segura = mx.array([m.prompt_tokens(idioma or "auto", modo)]), [], []
        for _ in range(maximo):
            logits = m.decode(ids, memoria, valido, cache)[:, -1].astype(mx.float32)
            sig = mx.argmax(logits, axis=-1)
            p = mx.exp(mx.max(logits, axis=-1) - mx.logsumexp(logits, axis=-1))
            mx.eval(sig, p)
            t = int(sig.item())
            if t == m.config.eos_token_id:
                break
            fichas.append(t); segura.append(float(p.item()))
            ids = sig[:, None]
        return self._palabras(fichas, segura, estados, rasgos, int(largos[0].item()), idioma)

    def _palabras(self, fichas, segura, estados, rasgos, largo, idioma):
        from mlx_audio.stt.models.cohere_asr_v2.alignment import _place_word_boundaries, ctc_spans
        tk, junto, grupos = self.m._tokenizer, idioma in ("ja", "zh"), []   # cada grupo: fichas, seguridad y si va separado de la anterior
        for t, p in zip(fichas, segura):
            pieza = tk.id_to_token(t) or ""
            if pieza.startswith("<|") and pieza.endswith("|>"):
                continue
            # En chino y japonés cada letra va suelta, pero las raras vienen repartidas en varias fichas.
            # En los demás idiomas «well-known» se guarda como « well» y «-known», igual que lo hace Whisper.
            guion = pieza.startswith("-") and bool(grupos) and tk.decode(grupos[-1][0], skip_special_tokens=True)[-1:].isalnum()
            anterior = tk.decode(grupos[-1][0], skip_special_tokens=True) if junto and grupos else ""
            suelta = junto and "\ufffd" not in anterior and tk.decode([t], skip_special_tokens=True).strip() not in SIGNOS
            if not grupos or suelta or pieza.startswith("▁") or guion:
                grupos.append(([t], [p], not (junto or guion)))
            else:
                grupos[-1][0].append(t); grupos[-1][1].append(p)
        palabras = [((" " if separada else "") + tk.decode(g, skip_special_tokens=True).strip(), min(ps)) for g, ps, separada in grupos]
        palabras = [(w, p) for w, p in palabras if w.strip()]
        if not palabras:
            return []
        ctc, borde = self.m._alignment_logits(estados, rasgos, largo)
        etiquetas = [self.alineador._word_labels(w.strip(), idioma) for w, _ in palabras]
        todas = [e for g in etiquetas for e in g]
        ctc = ctc[: -(-largo // self.paso)]
        tiempos = [None] * len(palabras)
        if todas:
            hacen_falta = len(todas) + sum(a == b for a, b in zip(todas, todas[1:]))
            partes = 2 if hacen_falta > len(ctc) else 1
            if hacen_falta <= 2 * len(ctc):
                tramos = iter(ctc_spans(ctc, todas, self.alineador.blank, split=partes))
                paso, anclas, cuales = self.paso // partes, [], []
                for i, g in enumerate(etiquetas):
                    if g:
                        s = [next(tramos) for _ in g]
                        anclas.append((s[0][0] * paso, s[-1][1] * paso)); cuales.append(i)
                puntos = -np.logaddexp(0.0, -borde[:largo].astype(np.float64))
                puntos = np.concatenate((puntos, puntos[-1:]))
                b = _place_word_boundaries(puntos[:, 0], puntos[:, 1], anclas, self.alineador.window, self.alineador.penalty, self.alineador.min_duration)
                for i, (ini, fin) in zip(cuales, b or [(a, min(z, largo)) for a, z in anclas]):
                    tiempos[i] = (ini * 0.01, fin * 0.01)
        # Lo que no se pudo situar (signos sueltos) va pegado a su vecina.
        ultimo = 0.0
        for i, t in enumerate(tiempos):
            if t is None:
                tiempos[i] = (ultimo, ultimo)
            ultimo = tiempos[i][1]
        return [(w, *t, p) for (w, p), t in zip(palabras, tiempos)]

    def escuchar(self, datos, idioma, desfase=0.0, sr=16000, modo="verbatim"):
        salida = []
        for a, b in self.cortes(datos, sr, desfase=desfase):
            for w, i, f, p in self.tramo(datos[a:b], idioma, modo):
                salida.append((a / sr + i, a / sr + f, w, p))
        return salida
