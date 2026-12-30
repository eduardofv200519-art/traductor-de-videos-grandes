"""Busca en Wikimedia Commons videos largos con subtítulos escritos por personas. Uso: buscar_peliculas.py SALIDA.tsv [bytes mínimos]"""
import json, sys, time, urllib.error, urllib.parse, urllib.request

API = "https://commons.wikimedia.org/w/api.php?"


def pedir(**q):
    espera = 2
    while True:
        try:
            r = urllib.request.Request(API + urllib.parse.urlencode({"format": "json", "maxlag": 5, **q}), headers={"User-Agent": "subtitle-asr-evaluation/1.0"})
            d = json.load(urllib.request.urlopen(r, timeout=60))
            if "error" not in d:
                return d
        except urllib.error.HTTPError as e:
            espera = max(espera, int(e.headers.get("Retry-After") or 0))
        except OSError:
            pass
        time.sleep(espera); espera = min(espera * 2, 60)


minimo, sigue, todos = int(sys.argv[2]) if len(sys.argv) > 2 else 25000, {}, []
while True:
    d = pedir(action="query", generator="allpages", gapnamespace=102, gaplimit=500, prop="info", **sigue)
    todos += [(p["title"].removeprefix("TimedText:"), p.get("length", 0)) for p in d.get("query", {}).get("pages", {}).values()]
    sigue = d.get("continue")
    if not sigue:
        break
    time.sleep(.3)
largos = sorted(t for t in todos if t[1] >= minimo)
open(sys.argv[1], "w").write("".join(f"{t}\t{n}\n" for t, n in largos))
print("subtítulos en total:", len(todos), "| largos:", len(largos))
