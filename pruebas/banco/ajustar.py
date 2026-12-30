"""Busca la mejor manera de votar con lo que ya oyeron los oyentes del banco. Solo usa los audios de ajuste (_a).
Uso: ajustar.py CARPETA OYENTE,OYENTE... MAXIMO_DE_OYENTES [GRUPO...]"""
import sys
from itertools import combinations
from multiprocessing import Pool
import banco
import motor

# Cuánto cuenta la seguridad de cada palabra (el resto es un voto igual para todos) y cuánto vale el voto de «aquí no oí nada».
PESOS = [(beta, nulo) for beta in (0, .3, .6, .9) for nulo in (.3, .5, .7, .9)]


def votar(red, beta, nulo):
    texto = []
    for casilla in red:
        puntos = {}
        for p in casilla:
            clave = motor._limpia(p.word) if p else None
            puntos.setdefault(clave, [0, p])[0] += 1 - beta + beta * (p.probability if p else nulo)
        clave, (_, p) = max(puntos.items(), key=lambda t: t[1][0])
        if p:
            texto.append(p.word)
    return "".join(texto)


def medir(tarea):
    combo, grupo = tarea
    texto, idioma = banco.referencia(grupo)
    ref, salidas = banco.normalizar(texto, idioma), {}
    for partes in zip(*(banco.leidas(n, grupo) for n in combo)):
        escuchas = [[q for p in parte["palabras"] for q in motor._por_letras(motor.Palabra(*p))] for parte in partes]
        red = motor._alinear(escuchas) if len(escuchas) > 1 else [[p] for p in escuchas[0]]
        for nada in (.3, .5, .7, .9) if banco.fiables(combo) and len(escuchas) > 1 else (.5,):
            motor.NADA = nada
            salidas.setdefault(f"programa {nada}", []).append("".join(p.word for _, p in motor._votar(red, partes[0]["voces"], fiables=banco.fiables(combo)))
                                                              if len(escuchas) > 1 else "".join(p.word for p in escuchas[0]))
        for beta, nulo in PESOS if len(escuchas) > 1 else ():
            salidas.setdefault((beta, nulo), []).append(votar(red, beta, nulo))
    return combo, grupo, len(ref), {v: banco.errores(ref, banco.normalizar("".join(t), idioma)) for v, t in salidas.items()}


if __name__ == "__main__":
    oyentes, maximo = sys.argv[2].split(","), int(sys.argv[3])
    grupos = sys.argv[4:] or sorted(p.stem for p in banco.DATOS.glob("*_a.wav") if all((banco.SALIDAS / o / f"{p.stem}.json").exists() for o in oyentes))
    print("grupos:", *grupos)
    tareas, total = [(c, g) for n in range(1, maximo + 1) for c in combinations(oyentes, n) for g in grupos], {}
    with Pool() as pool:
        for combo, grupo, n, medidas in pool.imap_unordered(medir, tareas, 4):
            for voto, e in medidas.items():
                total.setdefault((combo, voto), {})[grupo] = (e, n)

    def error(suyos, cuales):   # la media de los grupos: cada tipo de audio malo cuenta igual
        return sum(100 * suyos[g][0][0] / suyos[g][1] for g in cuales) / len(cuales)
    dificiles = [g for g in grupos if g.startswith("cena")]
    normales = [g for g in grupos if g not in dificiles]
    for nombre, cuales in (("sin las cenas", normales), ("solo las cenas", dificiles)):
        if cuales:
            print(f"\n{nombre}: media de los grupos (sustituidas/omitidas/añadidas en total)")
            orden = sorted(total, key=lambda k: error(total[k], cuales))
            for k in orden[:25] + [k for k in orden[25:] if len(k[0]) == 1 or k[1] == "programa 0.5" and len(k[0]) >= 3][:25]:
                e = [sum(total[k][g][0][i] for g in cuales) for i in (1, 2, 3)]
                print(f"  {error(total[k], cuales):6.2f}  {'+'.join(k[0]):28} {k[1]!s:12} {e[0]}/{e[1]}/{e[2]}")
