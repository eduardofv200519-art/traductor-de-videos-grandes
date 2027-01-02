"""Recorre la ventana completa por el camino del chat. Uso: probar_ventana.py VIDEO SALIDA CAPTURAS"""
import re, sys, time
from pathlib import Path
from tkinter import Tk
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from PIL import ImageGrab
video, salida, cap = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
salida.mkdir(parents=True, exist_ok=True)
app.AJUSTES, app.REGISTRO = salida / "ajustes.json", salida / "registro.txt"
abiertos, errores = [], []
app.abrir = abiertos.append
app.webbrowser.open = abiertos.append
app.messagebox.showerror = lambda t, m: errores.append(m)
faltaban = []; app.messagebox.showinfo = lambda t, m: faltaban.append(m)
r = Tk(); a = app.App(r)
def gira(cond=lambda: False, s=30):
    fin = time.time() + s
    while time.time() < fin and not cond(): r.update(); time.sleep(.02)
    assert cond(), errores
def foto(n): 
    r.lift(); [r.update() or time.sleep(.05) for _ in range(5)]
    ImageGrab.grab(xdisplay="").save(cap / n)
def visible(): return [n for n, p in a.paneles.items() if p.grid_info()]
def cabe():   # nada se sale por abajo
    r.update_idletasks(); return r.winfo_reqheight() - a.pantalla.winfo_reqheight() + 110 <= r.winfo_height()
assert str(a.boton["state"]) == "disabled" and visible() == ["vacio"]; gira(lambda: r.winfo_height() > 1); foto("vacio.png")
a.cargar(str(video)); a.salida = salida; a.crear_video.set(True); assert visible() == ["video"] and "traducimos" in a.pantalla.texto
gira(lambda: a.pantalla.imagen); assert 0 < a.pantalla.imagen.width() <= a.pantalla.winfo_width() and a.pantalla.imagen.height() <= a.pantalla.winfo_height(), "la imagen no cabe"
a._ver_mas(); a.modo.set("api"); a.refrescar(); a._ver_detalles(); assert cabe(), "con todo abierto no cabe"; foto("todo.png"); a._ver_mas(); a._ver_detalles(); a.modo.set("chat"); a.refrescar()
a.empezar(); assert str(a.boton["state"]) == "disabled" and visible() == ["trabajo"]
gira(lambda: a.hilo is None); assert visible() == ["claude"] and not abiertos and "PARA CLAUDE" in a.subir["text"]   # no abre ventanas que nadie pidió
a._copiar(); assert r.clipboard_get() == app.PEDIDO; foto("chat.png")
f = next(salida.glob("*/PARA CLAUDE*.txt"))
# elegir por error el archivo sin traducir
app.filedialog.askopenfilenames = lambda **k: [str(f.with_name("resp.txt"))]
todo = re.sub(r"(?m)^(\d+)\|(.*)$", r"\1|ES \2", f.read_text())
# primero solo una línea: avisa de lo que falta, sin dar por terminado
f.with_name("resp.txt").write_text("1|ES una")
a.importar(); gira(lambda: a.hilo is None and faltaban); assert "Van 1 de" in faltaban[0] and not list(salida.glob("*.srt")) and not errores and visible() == ["claude"], (faltaban, errores)
f.with_name("resp.txt").write_text(todo)
a.importar(); gira(lambda: a.hilo is None and visible() == ["final"]); gira(lambda: "ES " in a.pantalla.texto and a.pantalla.color == app.aspecto.LUZ)   # enseña una frase ya traducida
assert not errores and "ESPAÑOL" in a.lista.get(), errores; foto("final.png")
r.geometry("760x820"); gira(lambda: a.pantalla.winfo_width() == 760); t = time.time(); gira(lambda: time.time() - t > 1); assert "ES " in a.pantalla.texto   # al cambiar de tamaño no se pierde
a._decir("Hola"); r.geometry("800x860"); t = time.time(); gira(lambda: time.time() - t > 5); assert a.pantalla.texto == "Hola" and a.pantalla.color == app.aspecto.SUBTITULO   # ni la frase tapa lo que dice el programa
assert list(salida.glob("*ESPAÑOL.mkv")) and list(salida.glob("*.es.srt"))
carpetas = len(list(salida.iterdir()))
app.filedialog.asksaveasfilename = lambda **k: str(salida / k["initialfile"])
a._mostrar("audio"); assert str(a.boton_audio["state"]) == "normal"
a.guardar_audio(); gira(lambda: a.hilo is None and visible() == ["final"]); assert a.final.get() == "Audio guardado"
assert (salida / (video.stem + ".mp3")).stat().st_size > 1e5 and len(list(salida.iterdir())) == carpetas + 1 and not errores, errores
a._mostrar("video"); a.modo.set("api"); a.refrescar(); foto("api.png")
a.cargar(__file__); assert errores and "como video" in errores[-1], errores
# pegarle un .srt propio: se elige y ya está, sin proyecto ni preguntas
mio, carta = salida / "mío.srt", salida / "carta.srt"; carta.write_text("Querida Ana:"); mio.write_text("1\n00:00:01,000 --> 00:00:30,000\n<i>Esto lo escribí yo.</i>\n", "cp1252")
a.cargar(str(video)); a.salida, rotulo, hay = salida, a.boton["text"], set(salida.iterdir()); errores.clear()
elige = []; app.filedialog.askopenfilename = lambda **k: elige.append(k["initialdir"]) or str(carta); a.pegar(); assert "no parece" in errores.pop() and visible() == ["video"] and a.hilo is None and elige == [str(video.resolve().parent)]
app.filedialog.askopenfilename = lambda **k: ""; a.pegar(); assert visible() == ["video"] and a.hilo is None   # se arrepiente
app.filedialog.askopenfilename = lambda **k: str(mio); a.pegar(); assert visible() == ["trabajo"] and a.boton_pausar["text"] == "Cancelar" and str(a.boton_pegar["state"]) == "disabled"
a.pausar(); gira(lambda: a.hilo is None); assert visible() == ["video"] and "No se guardó nada" in a.texto.get("1.0", "end") and a.boton["text"] == rotulo and set(salida.iterdir()) == hay
foto("con_srt.png"); a.pegar(); gira(lambda: a.hilo is None and visible() == ["final"]); nuevo, = set(salida.iterdir()) - hay
assert nuevo.name == video.stem + " - CON SUBTÍTULOS.mkv" and nuevo.name in a.lista.get() and a.final.get() == app.PEGAR and a.boton["text"] == rotulo and not errores, errores
gira(lambda: a.pantalla.texto == "Esto lo escribí yo." and a.pantalla.color == app.aspecto.LUZ); foto("pegado.png")
# un video sin sonido: no hay nada que traducir, pero admite un .srt
import subprocess; mudo = salida / "mudo.mp4"; subprocess.run([app.motor._ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=10", "-t", "3", str(mudo)], check=True)
a.cargar(str(mudo)); assert visible() == ["video"] and str(a.boton["state"]) == str(a.boton_solo_audio["state"]) == "disabled" and str(a.boton_pegar["state"]) == "normal" and "no hay nada que traducir" in a.avisos.get()
a.pegar(); gira(lambda: a.hilo is None and visible() == ["final"]); assert (salida / "mudo - CON SUBTÍTULOS.mkv").exists() and not errores, errores
# solo audio: sin imagen, pero sin fallar
mp3 = salida / "canción.mp3"; subprocess.run([app.motor._ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine", "-t", "3", str(mp3)], check=True)
a.cargar(str(mp3)); assert visible() == ["video"]; gira(lambda: a.pantalla.imagen is None); assert a.boton["text"] == "Empezar"
r.destroy(); print("VENTANA BIEN")
