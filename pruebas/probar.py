"""Prueba el motor con videos reales y un servidor que imita la API de Claude.
Uso: python probar.py VIDEO CARPETA_SALIDA"""
import json, sys, threading, time, resource
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import motor

peticiones, modo = [], {"v": "bien"}

class API(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["content-length"])))
        peticiones.append((dict(self.headers), req))
        if modo["v"] == "clave_mala":
            cuerpo = json.dumps({"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}).encode()
            self.send_response(401); self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(cuerpo))); self.end_headers(); self.wfile.write(cuerpo); return
        partes = req["messages"][0]["content"].split("Traduce estas líneas:\n")
        lineas = json.loads(partes[1]) if len(partes) == 2 else []
        stop, texto = "end_turn", None if lineas else "Guía: Ana es mujer."
        if modo["v"] == "refusal" and any(l["id"] == 2 for l in lineas):
            stop, texto = "refusal", ""
        elif modo["v"] == "omite" and len(lineas) > 1:
            lineas = lineas[1:] + [{"id": 9999, "texto": "inventada"}]
        elif modo["v"] == "json_roto" and len(lineas) > 2:
            stop, texto = "end_turn", '{"lineas": [{"id'
        if texto is None:
            texto = json.dumps({"lineas": [{"id": l["id"], "texto": "ES " + l["texto"]} for l in lineas]}, ensure_ascii=False)
        self.send_response(200); self.send_header("content-type", "text/event-stream"); self.end_headers()
        def ev(t, **d): self.wfile.write(f"event: {t}\ndata: {json.dumps({'type': t, **d})}\n\n".encode())
        ev("message_start", message={"id": "m", "type": "message", "role": "assistant", "model": req["model"], "content": [],
           "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}})
        ev("content_block_start", index=0, content_block={"type": "text", "text": ""})
        ev("content_block_delta", index=0, delta={"type": "text_delta", "text": texto})
        ev("content_block_stop", index=0)
        ev("message_delta", delta={"stop_reason": stop, "stop_sequence": None}, usage={"output_tokens": 20})
        ev("message_stop")

srv = ThreadingHTTPServer(("127.0.0.1", 0), API)
threading.Thread(target=srv.serve_forever, daemon=True).start()
import os
os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{srv.server_port}"
os.environ["NO_PROXY"] = "127.0.0.1"

ruta, salida = Path(sys.argv[1]), Path(sys.argv[2])
salida.mkdir(parents=True, exist_ok=True)
avisos = []
canal = (lambda m: (avisos.append(m), print("  ·", m)), lambda f: None, threading.Event())
v = motor.analizar(ruta)
print([p.nombre() for p in v.origenes()], v.duracion)
o = v.origenes()[0]
assert o.tipo == "subtitulo"
def proy(): return motor.Proyecto(v, o, "small", "Latinoamérica", salida, notas="Ilsa (mujer)")
def espera_error(f, trozo):
    try: f()
    except motor.ErrorUsuario as e: assert trozo in str(e), e; return
    raise AssertionError("debía fallar: " + trozo)

# una carpeta con un archivo ajeno que no se debe pisar
ajeno = salida / f"{ruta.stem}.es.srt"; ajeno.write_text("MIO")
p = proy(); t = time.time(); p.obtener_texto(*canal); print("extraer", round(time.time() - t, 1), "s")
assert [l.texto for l in p.lineas][:3] == ["Where were you last night?", "- I was at home.\n- Liar!", "1984"], p.lineas
assert abs(p.lineas[3].inicio - 20) < .1

modo["v"] = "clave_mala"; espera_error(lambda: p.traducir_con_api("sk-x", "claude-opus-5-6", *canal), "rechazó la clave")
for m in ("bien", "omite", "json_roto"):
    p.traduccion = {}; modo["v"] = m; p.traducir_con_api("sk-x", "claude-opus-5-6", *canal)
    assert not p.pendientes() and p.traduccion[3] == "ES 1984" and len(p.traduccion) == 4, (m, p.traduccion)
cab, req = peticiones[-1]
guias = [q for _, q in peticiones if "Todavía no traduzcas" in q["messages"][0]["content"]]
assert len(guias) == 2, "una con la clave mala y una buena: la guía se guarda y no se repite"
assert "Ana es mujer" in req["system"][1]["text"] and "4|We have" in req["system"][1]["text"]
assert req["system"][1]["cache_control"] and "Ilsa (mujer)" in req["system"][0]["text"]
assert any("Costo aproximado" in a for a in avisos)
assert req["output_config"]["effort"] and req["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in cab["anthropic-beta"]
p.traduccion = {}; modo["v"] = "refusal"; p.traducir_con_api("sk-x", "claude-opus-5-6", *canal)
assert [l.id for l in p.pendientes()] == [2] and any("OJO" in a for a in avisos)

# retomar desde disco: solo queda pendiente la línea 2
p = proy(); assert [l.id for l in p.pendientes()] == [2]
# camino del chat
p.traduccion = {}
f = p.exportar_para_chat(); assert len(f) == 1
espera_error(lambda: (p.importar_del_chat([ajeno])), "NÚMERO|TEXTO")
resp = salida / "respuesta.txt"
resp.write_text("Aquí está:\n1|¿Dónde estabas anoche?\n2|- Estaba en casa. / - ¡Mentiroso!\n3|1984\n")
assert p.importar_del_chat([resp]) == 1
assert "4|We have" in p.exportar_para_chat()[0].read_text() and "1|Where" not in p.exportar_para_chat()[0].read_text()
resp.write_text("4|Tenemos que irnos de este pueblo antes de que salga el sol, o nos van a encontrar a los dos.\n")
assert p.importar_del_chat([resp]) == 0

# la respuesta puede llegar en muchos formatos
def trae(texto, enc="utf-8", nombre="r.txt"):
    (salida / nombre).write_bytes(texto.encode(enc)); p.traduccion = {}; falta = p.importar_del_chat([salida / nombre]); return falta, p.traduccion
bien = {1: "¿Dónde estabas anoche?", 2: "- En casa.\n- ¡Mentiroso!", 3: "1984", 4: "Nos vamos."}
for f in ("{n}|{t}", "{n} | {t}", "| {n} | {t} |", "| **{n}** | {o} | {t} |", "{n}|{o}|{t}", "{n}. {t}", "{n}: {t}", "- {n}) {t}", "**{n}** – {t}", "{n}\t{t}", "{n}|(?) {t}   [otra escucha: a // b]"):
    for enc in ("utf-8", "utf-8-sig", "utf-16", "cp1252"):
        cuerpo = "Aquí tienes la traducción:\n\n" + "\n".join(f.format(n=n, t=t.replace("\n", " / "), o=" / ".join(p.lineas[n - 1].texto.splitlines())) for n, t in bien.items()) + "\n\n¡Listo!"
        assert trae(cuerpo, enc) == (0, bien), (f, enc, p.traduccion)
assert trae("\r\n\r\n".join(f"{n}\r\n00:00:0{n},000 --> 00:00:0{n},900\r\n" + t.replace("\n", "\r\n") for n, t in bien.items())) == (0, bien), p.traduccion
espera_error(lambda: trae("{\\rtf1\\ansi 1|Hola}"), "sin formato"); espera_error(lambda: trae("PK\x03\x04zzz", nombre="r.docx"), ".txt"); espera_error(lambda: trae("no hay nada aquí"), "NÚMERO|TEXTO")
espera_error(lambda: trae("\n".join(f"{n}|x{n}" for n in range(1, 90))), "otro video")
# el mismo nombre con los acentos escritos de las dos formas que usa Mac: es el mismo trabajo
import os, unicodedata
nombres = [salida / unicodedata.normalize(f, "canción ñandú.mp4") for f in ("NFC", "NFD")]
for x in nombres: x.unlink(missing_ok=True); os.link(ruta, x)
va, vb = (motor.Video(x, v.duracion, v.pistas) for x in nombres); qa = motor.Proyecto(va, o, "small", "Latinoamérica", salida); qa.lineas = [motor.Linea(1, 0, 1, "Hi")]; qa.guardar()
assert motor._clave(va, qa.ajustes) == motor._clave(vb, qa.ajustes) and len(motor._leer_avances(vb, qa.carpeta)) == 1
for x in nombres: x.unlink()
# respuestas de otra película, con los números corridos o dentro de un .zip
import random, zipfile
rng = random.Random(4); frase = lambda: " ".join("abcdefgh"[:rng.randint(1, 8)] for _ in range(rng.randint(1, 12)))
q = proy(); q.lineas = [motor.Linea(n, n * 3, n * 3 + 2, frase()) for n in range(1, 301)]; q.traduccion = {}
tr = {l.id: "é" + l.texto[::-1] + "o" * rng.randint(0, 6) for l in q.lineas}; hoja = lambda d: "\n".join(f"{n}|{x}" for n, x in d.items())
def llega(d, nombre="r.txt"): (salida / nombre).write_text(hoja(d)); return q.importar_del_chat([salida / nombre], avisos.append)
avisos = []; assert llega(tr) == 0 and not avisos and q.traduccion == tr, avisos
q.traduccion = {}; espera_error(lambda: llega({n: frase() for n in tr}), "otra película"); assert not q.traduccion
falta = llega({n: tr[n] if n < 120 else tr[n + 1] for n in range(1, 300)}); assert 175 < falta < 230 and "corrida" in avisos[0] and all(q.traduccion[n] == tr[n] for n in q.traduccion), (falta, avisos)
assert set(range(120, 301)) <= {l.id for l in q.pendientes()} and llega({l.id: tr[l.id] for l in q.pendientes()}) == 0 and q.traduccion == tr
corrida = {n: tr[n] if n < 120 else tr[n + 1] for n in range(1, 300)}; q.traduccion = {}; assert llega(corrida) > 170; q.traduccion = {}; assert llega(corrida) == 1 and "sigue pareciendo" in avisos[-1], avisos   # a la tercera no insiste
q.traduccion = {}
with zipfile.ZipFile(salida / "todo.zip", "w") as z: z.writestr("traduccion_1.txt", hoja({n: tr[n] for n in range(1, 151)})); z.writestr("b/traduccion_2.md", hoja({n: tr[n] for n in range(151, 301)})); z.writestr("__MACOSX/traduccion_1.txt", "basura")
assert q.importar_del_chat([salida / "todo.zip"]) == 0 and q.traduccion == tr
with zipfile.ZipFile(salida / "r.docx", "w") as z: z.writestr("word/document.xml", "<w/>")
espera_error(lambda: q.importar_del_chat([salida / "r.docx"]), ".txt")
q.archivo.unlink()
# solo faltan algunas: se piden con lo que las rodea, y lo de contexto no se confunde con una respuesta
lee = motor._leer_respuesta
for cuerpo, espero in (("11|uno\n12|\n13|Hola\n", {11: "uno", 13: "Hola"}), ("11|uno\n12| \n\n13|Hola", {11: "uno", 13: "Hola"}),   # vacías: no se comen la siguiente
                ("| N | Original | Traducción |\n|---|---|---|\n| 11 | a | uno |\n| 12 | b |  |\n| 13 | c | tres |", {11: "uno", 13: "tres"}),
                ("| 11 | uno |\n| 12 | dos |", {11: "uno", 12: "dos"}), ("11. uno\n12.\n13. tres", {11: "uno", 13: "tres"}),
                ("Aquí tienes:\n\n```\n1|Hola\n2|1984 fue un año\n3|3\n```\nTotal: 3 líneas.\n- Nota: revisa la 2.", {1: "Hola", 2: "1984 fue un año", 3: "3"}),
                ("1|- ¿Vienes?\n- No.\n2|Bien", {1: "- ¿Vienes?\n- No.", 2: "Bien"}), ("1|Bien\n2|- ¿Vienes?\n- No.", {1: "Bien", 2: "- ¿Vienes?\n- No."}),
                ("1|Me dijo que vendría\npero no vino\n2|Bien\nEspero que te sirva.", {1: "Me dijo que vendría\npero no vino", 2: "Bien"}),
                ("1|Hola\n\nParte 2:\n2|Bien|", {1: "Hola", 2: "Bien"}), ("1\tHola\n2\t- En casa\n3\t\n4\tFin", {1: "Hola", 2: "- En casa", 4: "Fin"}),
                ("1\n00:00:01,000 --> 00:00:02,000\nHola\n\n2\n00:00:03,000 --> 00:00:04,000\n\n3\n00:00:05,000 --> 00:00:06,000\n- Tres\n- Cuatro\n", {1: "Hola", 3: "- Tres\n- Cuatro"})):
    assert lee(cuerpo) == espero, (cuerpo, lee(cuerpo))
trae("1|¿Dónde estabas anoche?\n2|- En casa. / - ¡Mentiroso!\n4|Nos vamos."); e = p.exportar_para_chat()[0]; assert "(2) - I was at home. / - Liar! => - En casa. / - ¡Mentiroso!" in e.read_text() and set(motor._leer_respuesta(e.read_text())) == {3}, e.read_text()
# una línea inventada se quita; «Nada.» como diálogo se queda
trae("1|Nada.\n2|[nada]\n3|1984\n4|[NADA]."); r = p.terminar(False, False, *canal)[0].read_text("utf-8-sig"); assert "Nada." in r and "[" not in r and r.count("-->") == 2, r
trae("\n".join(f"{n}|{t}" for n, t in {**bien, 1: "¿Dónde estabas anoche?", 4: "Tenemos que irnos de este pueblo antes de que salga el sol, o nos van a encontrar a los dos."}.items()).replace("- En casa.\n-", "- En casa. / -"))

t = time.time(); r = p.terminar(True, True, *canal); print("terminar", round(time.time() - t, 1), "s", [x.name for x in r])
assert ajeno.read_text() == "MIO"
r2 = p.terminar(False, False, *canal); assert r2[0] == r[0], "debe reutilizar su propio archivo"
n = motor.analizar(r[1])
print([(q.tipo, q.codec, q.idioma, q.titulo, q.predeterminada) for q in n.pistas], n.duracion)
assert abs(n.duracion - v.duracion) < 1 and n.audios()[0].idioma == "spa" and n.audios()[0].predeterminada
assert len(n.audios()) == len(v.audios()) + 1
# tiempos de lectura: se alarga lo corto, pero nunca encima de la línea siguiente
L = motor.Linea
a = motor._ajustar_tiempos([L(1, 0, .4, "Sí."), L(2, 5, 5.5, "x" * 60), L(3, 6, 7, "y"), L(4, 7, 7.2, "z")])
assert a[0].fin == 1 and 5.5 <= a[1].fin <= 6 and a[2].fin <= 7 and a[3].fin == 8, a
assert motor._es_invento("Subtitles by the Amara.org community", 0, 1, [(0, 1)])
assert motor._es_invento("Thank you.", 10, 11, [(0, 9)]) and not motor._es_invento("Thank you.", 10, 11, [(9, 12)])
assert motor._es_invento("Thank you for watching tonight.", 10, 11, []) and motor._es_invento("We'll see you next time.", 10, 11, [])
assert not motor._es_invento("See you next time.", 10, 11, [(9, 12)]) and motor._es_invento("Yeah, right.", 10, 11, [(2, 8)], True)
assert not motor._es_invento("You killed him.", 10, 11, []) and not motor._es_invento("So what?", 10, 11, [])
assert not motor._es_invento("Meanwhile!", 10, 11, [])   # una palabra real dicha sobre música no se pierde
# votación palabra por palabra entre varias escuchas
from collections import namedtuple
def pal(t, ini=0): return [motor.Palabra(ini + i * .4, ini + i * .4 + .3, " " + w, .9) for i, w in enumerate(t.split())]
def vota(*t, voces=(), nombres=()):
    return " ".join(p.word.strip() for _, p in motor._votar(motor._alinear([pal(x) if isinstance(x, str) else x for x in t]), voces, frozenset(nombres)))
assert vota("the train lifts at seven", "the train leaves at seven", "The train leaves, at seven.").split()[2].startswith("leaves")
assert vota("that is my segment", "that is my segment Meanwhile", "that is my segment meanwhile") == "that is my segment Meanwhile"
assert vota("a b c x", "a b c", "a b c") == "a b c"                 # sobra: dos de tres no lo oyeron
assert vota("hello there", "", "") == "" and vota("", "hi", "hi") == "hi" and vota("", "", "") == ""
assert vota("THAT IS IT", "That is it.", "that is it") == "That is it."
assert vota("goodbye my love", "good bye my love", "good bye my love") == "good bye my love"
# un pasaje que la primera no oyó y las otras dos oyeron casi igual
a, b, c = (pal("one two") + x + pal("three four", 8) for x in ([], pal("we have to leave this town now", 1), pal("we have to leave the town now", 1)))
assert vota(a, b, c) in ("one two we have to leave this town now three four", "one two we have to leave the town now three four")
# un pasaje que solo oyó una: se queda si alguien hablaba, pero no si es la misma frase con otro tiempo
a, b, c = pal("one two") + pal("run they found us", 3) + pal("three four", 8), pal("one two") + pal("three four", 8), pal("one two") + pal("three four", 8)
assert "found" in vota(a, b, c, voces=[(3, 5)]) and "found" not in vota(a, b, c) and "found" not in vota(a, b + pal("they found us run", 12), b + pal("they found us run", 12), voces=[(0, 20)]).split("three")[0]
# la puntuación la pone la escucha que puntúa, aunque las otras dos no lo hagan
con = "Are you coming? No, not now. Where is the car? It is outside. Fine, let us go. Take the keys, please."
sin = con.lower().translate(str.maketrans("", "", "?.,")); assert vota(sin, con, sin) == con and vota(sin, con.upper(), con) == con and vota(sin, sin, sin) == sin
# el modelo rellena una pausa con frases distintas o a una velocidad imposible: no se añade
def rapido(t, ini): return [motor.Palabra(ini + i * .05, ini + i * .05 + .04, " " + w, .95) for i, w in enumerate(t.split())]
a, b, c = pal("un jour environ"), pal("un jour environ") + rapido("la police a dit que le corps est la depuis longtemps", 1.3), pal("un jour environ") + rapido("le match est fini sur un point pour les noirs ce soir", 1.3)
assert vota(a, b, c, voces=[(0, 1.2)]) == "un jour environ" and vota(a, b, b, voces=[(0, 5)]) == "un jour environ"
x, y = pal("depuis"), pal("un jour environ", 3); assert vota(x + y, x + pal("un jour environ", .4) + y, x + pal("un jour environ", .4) + y, voces=[(0, 5)]) == "depuis un jour environ"
assert vota([], pal("oh oh oh oh oh oh"), pal("oh oh oh oh oh oh")) == "" and vota([], pal("Meanwhile!"), pal("Meanwhile!")) == "Meanwhile!"
t = motor._votar(motor._alinear([pal("a b c d"), pal("a z b c d"), pal("a z b c d")])); assert all(x.start <= y.start for (_, x), (_, y) in zip(t, t[1:]))
# cerca de un corte, unas escuchas sitúan la frase segundos antes que las demás: no sale dos veces. Si alguna oyó las dos, es que se dijo dos veces
a, b = pal("well then") + pal("we are planning a big", 2) + pal("barbecue", 9), pal("well then") + pal("we are planning a big", 7) + pal("barbecue", 9)
assert vota(a, a, b, b, b) == vota(a, a, a, b, b) == "well then we are planning a big barbecue"
a, b = pal("get out of here"), pal("get out of here", 6); assert [len(motor._alinear(t)) for t in ([a, a, b], [a + b, a + b, b], [a + b, a, b])] == [4, 8, 8]
# un nombre que escribió el usuario gana a algo parecido, pero no a otra cosa
assert vota("Doctor Javago is here", "Doctor Javago is here", "Doctor Zhivago is here") == "Doctor Javago is here"
assert vota("Doctor Javago is here", "Doctor Javago is here", "Doctor Zhivago is here", nombres={"zhivago"}) == "Doctor Zhivago is here"
assert vota("where is the car", "where is the car", "where is Zhivago car", nombres={"zhivago"}) == "where is the car"
# cuánto acuerdo hubo en una palabra: de ahí salen las líneas dudosas
casilla = [motor.Palabra(0, 1, " Leaves", 1.0), motor.Palabra(0, 1, " leaves,", .5), motor.Palabra(0, 1, " lifts", 1.0), None]; assert abs(motor._acuerdo(casilla, casilla[0]) - 1.55 / 4) < 1e-9
# chino y japonés, letra a letra: cada modelo los reparte a su manera
assert [x.word for x in motor._por_letras(motor.Palabra(0, 1, "「行く」、OK"))] == ["「行", "く」、", "OK"] and motor._por_letras(motor.Palabra(0, 1, " hello")) == [motor.Palabra(0, 1, " hello")]
# lo que entendieron las demás viaja con su línea, solo si de verdad cambia
def otras(*t):
    r = motor._alinear([pal(x) for x in t]); v = motor._votar(r); l = motor._cortar_en_lineas([p for _, p in v]); return motor._otras_versiones(r, [n for n, _ in v], l)
assert otras("Hello my good friend.", "hello, my good friend", "Hello my good friend") == [""] and otras("Good bye now.", "Goodbye now.", "Good bye now.") == [""]
assert otras("The train leaves at seven.", "The train lifts at seven.", "The train leaves at seven.") == ["The train lifts at seven."]
assert otras("That is my segment.", "That is my segment. Meanwhile!", "That is my segment.") == ["That is my segment. Meanwhile!"]
assert otras("I am here.", "", "I am here.") == [""] and otras("Stop it.", "Stop it. " + "no " * 80, "Stop it.") == [""]
# cortes: ni palabras sueltas, ni frases partidas, ni diálogos pegados
def corta(t):
    o, x = [], 0
    for w in t.split():
        if w[0] == "|": x += float(w[1:]); continue
        o.append(motor.Palabra(x, x + .28, " " + w)); x += .3
    r = motor._cortar_en_lineas(o)
    assert sum(l[3] for l in r) == len(o) and " ".join(l[2] for l in r) == "".join(p.word for p in o).strip()
    assert all(a[0] <= b[0] for a, b in zip(r, r[1:])) and all(len(l[2]) <= 85 for l in r)
    return r
assert [l[2] for l in corta("I'm |2 not your friend.")] == ["I'm not your friend."]
r = corta("Leave. |5 The |11 sexiest man alive."); assert r[1][2] == "The sexiest man alive." and r[1][0] > 16, r
assert [l[2] for l in corta("Meanwhile |4 You know, folks, I'm here.")][0] == "Meanwhile"
assert [l[2] for l in corta("Where is the detonator? |.4 I have it.")] == ["Where is the detonator?", "I have it."]
assert [l[2] for l in corta("أين أخوك؟ |.4 لا أعرف. |.4 لقد رحل.")] == ["أين أخوك؟", "لا أعرف. لقد رحل."] or [l[2] for l in corta("أين أخوك؟ |.4 لا أعرف. |.4 لقد رحل.")][0] == "أين أخوك؟"
assert motor._termina_frase("नहीं।") and motor._termina_frase("好。") and not motor._termina_frase("Mr.") and set(motor.EJEMPLOS) == {v for v in motor.IDIOMAS_VIDEO.values() if v}
assert motor._es_invento("I don't know. He left.", 10, 11, [], False, motor.EJEMPLOS["en"]) and not motor._es_invento("I don't know. He left.", 10, 11, [(10, 11)], False, motor.EJEMPLOS["en"])
assert corta("") == [] and len(corta("Hi")) == 1
assert len(corta("word " * 400)) >= 23
assert all(len(l[2]) <= 43 for l in motor._cortar_en_lineas([motor.Palabra(i * .2, i * .2 + .2, "語") for i in range(120)]))
# lo que ve y devuelve el chat
p.lineas[2].otra = "Nineteen eighty-five"; p.lineas[2].dudosa = True; p.traduccion.pop(3)
assert "3|(?) 1984   [otra escucha: Nineteen eighty-five]" in p.exportar_para_chat()[0].read_text()
resp.write_text("3|(?) Mil novecientos   [otra escucha: Nineteen]\n"); assert p.importar_del_chat([resp]) == 0 and p.traduccion[3] == "Mil novecientos", p.traduccion
# guardar solo el audio, también la narración del video creado
nar = next(q for q in n.audios() if "Narración" in q.titulo)
for i, (nombre, (ext, _, _)) in enumerate(motor.FORMATOS_AUDIO.items()):
    f = motor.guardar_audio(n if i else v, nar if i else v.audios()[0], nombre, salida / f"solo audio {i}", *canal)
    a = motor.analizar(f)
    assert f.suffix == ext and len(a.pistas) == 1 and abs(a.duracion - v.duracion) < 1, (f, a)
espera_error(lambda: motor.guardar_audio(motor.analizar(f), a.audios()[0], nombre, f, *canal), "video original")
# cancelar no deja restos
canal[2].set()
try: p.terminar(True, False, *canal); raise SystemExit("no canceló")
except motor.Cancelado: pass
try: motor.guardar_audio(v, v.audios()[0], nombre, salida / "cortado", *canal); raise SystemExit("no canceló")
except motor.Cancelado: pass
assert not list(salida.glob("*.parcial")) and not list(salida.glob("cortado*"))
print("memoria máxima MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "/ ffmpeg", resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024)
print("TODO BIEN", ruta.name)
