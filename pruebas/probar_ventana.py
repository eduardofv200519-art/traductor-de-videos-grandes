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
assert str(a.boton["state"]) == "disabled"
a.cargar(str(video)); a.salida = salida; a.crear_video.set(True)
a.empezar(); assert str(a.boton["state"]) == "disabled"
gira(lambda: a.hilo is None and abiertos)
foto("chat.png")
f = next(salida.glob("*/PARA CLAUDE*.txt"))
# elegir por error el archivo sin traducir
app.filedialog.askopenfilenames = lambda **k: [str(f.with_name("resp.txt"))]
todo = re.sub(r"(?m)^(\d+)\|(.*)$", r"\1|ES \2", f.read_text())
# primero solo una línea: avisa de lo que falta, sin dar por terminado
f.with_name("resp.txt").write_text("1|ES una")
a.importar(); gira(lambda: a.hilo is None and faltaban); assert "Van 1 de" in faltaban[0] and not list(salida.glob("*.srt")) and not errores, (faltaban, errores)
abiertos[:] = [1, 2]; f.with_name("resp.txt").write_text(todo)
a.importar(); gira(lambda: a.hilo is None and len(abiertos) >= 3)
assert not errores, errores
assert list(salida.glob("*ESPAÑOL.mkv")) and list(salida.glob("*.es.srt"))
antes = len(abiertos); carpetas = len(list(salida.iterdir()))
app.filedialog.asksaveasfilename = lambda **k: str(salida / k["initialfile"])
assert str(a.boton_audio["state"]) == "normal"
a.guardar_audio(); gira(lambda: a.hilo is None and len(abiertos) > antes)
assert (salida / (video.stem + ".mp3")).stat().st_size > 1e5 and len(list(salida.iterdir())) == carpetas + 1 and not errores, errores
a.modo.set("api"); a.refrescar(); foto("api.png")
a.cargar(__file__); assert errores and "como video" in errores[-1], errores
r.destroy(); print("VENTANA BIEN")
