"""¿Marca el programa con (?) las líneas que oyó mal? Prueba varios límites con lo que ya oyeron los oyentes del banco.
Uso: dudas.py CARPETA OYENTE+OYENTE... [GRUPO...]"""
import sys
import banco
import motor


def lineas(nombres, grupo):
    """Cada línea de subtítulo: si tiene alguna palabra mal, su palabra menos segura y la que tuvo menos votos."""
    from rapidfuzz.distance import Levenshtein
    texto, idioma = banco.referencia(grupo)
    salida, oido, duena = [], [], []
    for escuchas, voces in banco.oidas(nombres, grupo):
        red, k = motor._alinear(escuchas), 0
        votadas = motor._votar(red, voces, fiables=banco.fiables(nombres))
        for _, _, linea, cuantas in motor._cortar_en_lineas([p for _, p in votadas]):
            suyas, k = votadas[k:k + cuantas], k + cuantas
            votos = [sum(.1 + .9 * q.probability for q in red[n] if q and motor._limpia(q.word) == motor._limpia(p.word)) / len(red[n]) for n, p in suyas]
            palabras = banco.normalizar(linea, idioma)
            oido += palabras
            duena += [len(salida)] * len(palabras)
            salida.append((min(p.probability for _, p in suyas), min(votos)))
    malas = {duena[i] for op in Levenshtein.opcodes(banco.normalizar(texto, idioma), oido) if op.tag in ("replace", "insert") for i in range(op.dest_start, op.dest_end)}
    return [(n in malas, *x) for n, x in enumerate(salida)]


if __name__ == "__main__":
    nombres = sys.argv[2].split("+")
    grupos = sys.argv[3:] or sorted(p.stem for p in banco.DATOS.glob("*_en_a.wav") if all((banco.SALIDAS / n / f"{p.stem}.json").exists() for n in nombres))
    todas = [l for g in grupos for l in lineas(nombres, g)]
    malas = sum(l[0] for l in todas)
    print(f"{len(todas)} líneas, {malas} con algo mal oído")
    for seguridad in (0, .2, .3, .4, .5, .6, .7):
        for votos in (0, .3, .4, .5, .6):
            marcadas = [l for l in todas if l[1] < seguridad or l[2] < votos]
            if marcadas:
                bien = sum(l[0] for l in marcadas)
                print(f"seguridad < {seguridad:.1f} o votos < {votos:.1f}: marca {100 * len(marcadas) / len(todas):5.1f} %, encuentra {100 * bien / malas:5.1f} % de las malas, acierta {100 * bien / len(marcadas):5.1f} %")
