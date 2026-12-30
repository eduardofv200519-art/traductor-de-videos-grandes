"""Usa la ventana como una persona, en varios días: cerrar a la mitad, reabrir, entregar la respuesta, empezar de cero.
Uso: probar_dias.py VIDEO_EN_INGLES CARPETA. Escucha de verdad, con el modelo pequeño."""
import sys, time, json, shutil
from pathlib import Path
from tkinter import Tk
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import motor, app
W = Path(sys.argv[2]).resolve(); shutil.rmtree(W, ignore_errors=True); W.mkdir(parents=True)
app.AJUSTES, app.REGISTRO = W / 'ajustes.json', W / 'registro.txt'
vid = W / 'mi video.mp4'; shutil.copy(sys.argv[1], vid)
abiertos, errores, preguntas = [], [], []
app.abrir = abiertos.append; app.webbrowser.open = lambda u: None
app.messagebox.showerror = lambda t, m: errores.append(m)
app.messagebox.showinfo = lambda t, m: None
app.messagebox.askokcancel = lambda t, m: preguntas.append(m) or True
motor.MINUTOS_POR_TROZO = 1
def nueva():
    r = Tk(); a = app.App(r); return r, a
def gira(r, cond, s=60):
    fin = time.time() + s
    while time.time() < fin and not cond(): r.update(); time.sleep(.02)
    assert cond(), (errores, app.REGISTRO.read_text()[-600:])
texto = lambda a: a.texto.get('1.0', 'end')

# día 1: elige ajustes propios, escucha un rato y cierra a mitad
r, a = nueva(); a.cargar(str(vid)); assert a.falta.get() == ''
a.escucha.set(next(k for k, v in app.MODELOS_ESCUCHA.items() if v == 'small')); a.idioma.set('Inglés'); a.notas.set('Ilsa (mujer)'); a.variante.set('España')
a.empezar(); gira(r, lambda: a.proyecto and a.proyecto.lineas); van = len(a.proyecto.lineas)
vivos = [True]; destruir = r.destroy
cuando = [0]
def fin(): cuando[0] = time.time(); vivos[0] = a.hilo.is_alive() if a.hilo else False; destruir()
r.destroy = fin; a.cerrar(); t = time.time()
while not cuando[0] and time.time() - t < 40: r.update(); time.sleep(.02)
j = [json.loads(f.read_text()) for f in (W / 'mi video - traduccion').glob('avance*.json')]
print('cerró en', round(cuando[0] - t, 1), 's; el trabajo había terminado de guardar:', not vivos[0], '| líneas guardadas', len(j[0]['lineas']), '| marca de caída', j[0]['usando_grafica'])
assert not vivos[0] and len(j) == 1 and j[0]['usando_grafica'] is False and len(j[0]['lineas']) >= van and preguntas

# día 2: reabre; todo como estaba, y termina
r, a = nueva(); assert a.variante.get() == 'España', a.variante.get()
a.cargar(str(vid)); print(texto(a).strip().splitlines()[-1])
assert app.MODELOS_ESCUCHA[a.escucha.get()] == 'small' and a.idioma.get() == 'Inglés' and a.notas.get() == 'Ilsa (mujer)' and 'Recuperé' in texto(a)
assert a.boton['text'] == 'Seguir' and 'Seguimos' in a.pantalla.texto
a.empezar(); gira(r, lambda: a.hilo is None and a.estado == 'claude', 100); n = len(a.proyecto.lineas); assert not errores, errores
a.cerrar()

# día 3: reabre y entrega la respuesta sin tocar nada más
r, a = nueva(); a.cargar(str(vid)); print(texto(a).strip().splitlines()[-1]); assert f'{n} líneas' in texto(a) and 'faltan' in texto(a) and a.estado == 'claude'   # vuelve al paso en que estaba
f = W / 'resp.txt'; f.write_text('\n'.join(f'{i}|hola {i}' for i in range(1, n + 1))); app.filedialog.askopenfilenames = lambda **k: [str(f)]
a.importar(); gira(r, lambda: a.hilo is None and a.estado == 'final'); assert not errores and (W / 'mi video.es.srt').exists(), errores
# cambia de variante por error y vuelve: la traducción sigue ahí
a.variante.set('Latinoamérica'); p = a._abrir_proyecto(); p.guardar(); assert len(p.pendientes()) == n
a.variante.set('España'); p = a._abrir_proyecto(); assert not p.pendientes(); p.guardar()
# carpeta de salida distinta: se recuerda para este video
otra = W / 'otra'; otra.mkdir(); app.filedialog.askdirectory = lambda **k: str(otra); a.elegir_salida(); a.cerrar()
r, a = nueva(); a.cargar(str(vid)); assert a.salida == otra and a.destino.get().endswith('otra'), a.destino.get()
app.filedialog.askdirectory = lambda **k: str(W); a.elegir_salida(); assert 'ya está traducido' in texto(a)
# empezar de cero
preguntas.clear(); a.de_cero.set(True)
a.empezar(); assert preguntas and f'{n} líneas' in preguntas[0] and not a.de_cero.get(); r.update(); assert not a.proyecto.traduccion
a.pausar(); gira(r, lambda: a.hilo is None); assert 'En pausa' in texto(a) and a.falta.get() == ''
# cálculo de lo que falta
a._avance(0.1); a.fase = (time.monotonic() - 60, 0.1); a._avance(0.4); print('estimación:', a.falta.get()); assert '2 min' in a.falta.get() and a.porcentaje.get() == '40 %'
# error del sistema explicado y registrado
def disco(*x, **k): raise OSError(28, 'No space left on device')
a._lanzar(disco, {}, con_proyecto=False); gira(r, lambda: a.hilo is None and errores); print(errores[-1]); assert 'Se llenó el disco' in errores[-1] and 'Traceback' in app.REGISTRO.read_text()
assert 'sk-' not in app.AJUSTES.read_text() and 'clave' not in app.AJUSTES.read_text()
a.cerrar(); print('VENTANA 2 BIEN')
