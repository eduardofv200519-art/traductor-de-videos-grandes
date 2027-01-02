"""Ventana del traductor de videos. Los pasos pesados corren en un hilo aparte."""

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from tkinter import BooleanVar, StringVar, Text, Tk, filedialog, messagebox, ttk

import aspecto
import motor

MODELOS_ESCUCHA = {
    f"Precisa (recomendada, descarga {6 if motor._chip_apple() else 3} GB)": "large-v3-turbo",
    f"Precisa, otro modelo: más lenta, útil si la otra falla ({6 if motor._chip_apple() else 3} GB)": "large-v3",
    "Rápida, para computadoras modestas (descarga 0.5 GB)": "small",
}
MODELOS_CLAUDE = {"Claude Opus 5.6 (mejor)": "claude-opus-5-6", "Claude Sonnet 5.6 (mitad de precio)": "claude-sonnet-5-6"}
CHAT, API = "chat", "api"
PEDIDO = "traduce estos archivos siguiendo las instrucciones que traen"
EXTENSIONES = "mkv mp4 avi mov m4v ts m2ts mts webm wmv flv mpg mpeg vob 3gp ogv".split()
TIPOS = [("Videos", " ".join(f"*.{e} *.{e.upper()}" for e in EXTENSIONES)), ("Todos", "*")]
AJUSTES = motor.CARPETA_APP / "runtime" / "ajustes.json"
REGISTRO = motor.CARPETA_APP / "runtime" / "registro.txt"
# Cada trabajo que hace la ventana y lo que dice al terminar.
TRADUCIR, AUDIO, PEGAR = "Listo, ya puedes verla en español", "Audio guardado", "Listo, ya puedes verla con tus subtítulos"


def leer_ajustes() -> dict:
    try:
        d = json.loads(AJUSTES.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_ajustes(**nuevos) -> None:
    """Recuerda preferencias entre una vez y otra. La clave de la API nunca se guarda."""
    try:
        AJUSTES.parent.mkdir(parents=True, exist_ok=True)
        motor._guardar(AJUSTES, json.dumps({**leer_ajustes(), **nuevos}, ensure_ascii=False, indent=1))
    except OSError:
        pass   # solo es comodidad: no vale la pena interrumpir por esto


def registrar(texto: str) -> None:
    """Deja constancia de lo que pasa, para poder averiguar un fallo después."""
    try:
        REGISTRO.parent.mkdir(parents=True, exist_ok=True)
        if REGISTRO.exists() and REGISTRO.stat().st_size > 1e6:
            os.replace(REGISTRO, REGISTRO.with_name("registro anterior.txt"))
        with open(REGISTRO, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {texto}\n")
    except OSError:
        pass


def abrir(ruta: Path) -> None:
    if sys.platform == "win32":
        os.startfile(ruta)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(ruta)])


class SinDormir:
    """Evita que la computadora se suspenda sola a mitad de un trabajo largo."""

    def __enter__(self):
        self.proc = None
        if sys.platform == "darwin":
            self.proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
        elif sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)

    def __exit__(self, *_):
        if self.proc:
            self.proc.terminate()
            self.proc.wait()
        elif sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)


def recortar(texto: str, letras: int) -> str:
    """Acorta por el medio, para que se vean el principio y el final."""
    return texto if len(texto) <= letras else f"{texto[:letras * 2 // 3]}…{texto[-(letras // 3):]}"


def reloj(segundos: float) -> str:
    return f"{int(segundos) // 3600}:{int(segundos) // 60 % 60:02}:{int(segundos) % 60:02}"


class Proyector:
    """Saca imágenes del video en segundo plano. Si se acumulan pedidos, solo atiende el último."""

    def __init__(self, entregar):
        self.entregar, self.pedido, self.hay = entregar, None, threading.Event()
        threading.Thread(target=self._trabajar, daemon=True).start()

    def pedir(self, *pedido) -> None:
        self.pedido = pedido
        self.hay.set()

    def _trabajar(self) -> None:
        while True:
            self.hay.wait()
            self.hay.clear()
            video, momentos, ancho, alto, texto = self.pedido
            for segundo in momentos:   # si la imagen es casi negra (pesa muy poco), prueba con otro momento
                imagen = motor.fotograma(video, segundo, ancho, alto)
                if len(imagen) > 12000:
                    break
            self.entregar((video, imagen, segundo, texto))


class App:
    def __init__(self, raiz: Tk):
        self.raiz = raiz
        self.cola: queue.Queue = queue.Queue()
        self.cancelar = threading.Event()
        self.video = self.proyecto = self.hilo = None
        self.salida: Path | None = None
        self.origenes: dict[str, motor.Pista] = {}
        self.audios: dict[str, motor.Pista] = {}
        self.creados: list[Path] = []
        self.tarea = TRADUCIR
        self.mi_srt: list[motor.Linea] = []   # los subtítulos que el usuario está pegando a la película
        self.fase = (0.0, 0.0)   # cuándo empezó el paso actual y con qué avance, para calcular lo que falta
        self.escena: tuple = ()   # lo último que se pidió ver: momentos y frase
        self.espera = ""   # la imagen que se pedirá cuando la ventana deje de cambiar de tamaño
        self.hablando = self.siguiente = 0.0   # hasta cuándo se queda en pantalla lo que dice el programa, y cuándo toca otra imagen
        self.proyector = Proyector(lambda vista: self.cola.put(("vista", vista)))

        raiz.title("Traductor de videos al español")
        aspecto.aplicar(raiz)
        ancho, alto = 800, min(900, raiz.winfo_screenheight() - 90)
        raiz.geometry(f"{ancho}x{alto}+{(raiz.winfo_screenwidth() - ancho) // 2}+{max((raiz.winfo_screenheight() - alto) // 3, 0)}")
        raiz.minsize(720, min(760, alto))
        raiz.columnconfigure(0, weight=1)
        raiz.rowconfigure(0, weight=1, minsize=110)   # la pantalla ocupa todo lo que dejan libre los controles
        raiz.protocol("WM_DELETE_WINDOW", self.cerrar)
        raiz.bind("<Command-o>" if sys.platform == "darwin" else "<Control-o>", lambda _: self.hilo or self.elegir_video())
        raiz.bind_class("TButton", "<Return>", lambda e: e.widget.invoke())

        previos = leer_ajustes()
        self.archivo, self.datos, self.destino = StringVar(), StringVar(), StringVar()
        self.origen = StringVar()
        self.variante = StringVar(value=previos.get("variante") if previos.get("variante") in motor.VARIANTES else "Latinoamérica")
        self.escucha = StringVar(value=next(iter(MODELOS_ESCUCHA)))
        self.idioma, self.notas = StringVar(value="Detectar solo"), StringVar()
        self.modo, self.clave = StringVar(value=API if previos.get("modo") == API else CHAT), StringVar()
        self.claude = StringVar(value=next(iter(MODELOS_CLAUDE)))
        self.crear_video, self.narrar, self.de_cero = BooleanVar(), BooleanVar(), BooleanVar()
        self.pista_audio, self.formato = StringVar(), StringVar(value=next(iter(motor.FORMATOS_AUDIO)))
        self.porcentaje, self.falta, self.paso, self.explicacion = StringVar(), StringVar(), StringVar(), StringVar()
        self.encargo, self.final, self.lista, self.avisos = StringVar(), StringVar(), StringVar(), StringVar()

        self.pantalla = aspecto.Pantalla(raiz, 300, cursor="pointinghand" if sys.platform == "darwin" else "hand2")
        self.pantalla.grid(row=0, column=0, sticky="nsew")
        self.pantalla.bind("<Button-1>", lambda _: self.estado == "vacio" and self.elegir_video())
        self.pantalla.bind("<Configure>", self._cambio_de_tamano, add="+")
        self.boton_elegir = ttk.Button(self.pantalla, text="Elegir un video", style="Pantalla.Principal.TButton", command=self.elegir_video)
        self.barra = aspecto.Recorrido(raiz)
        self.barra.grid(row=1, column=0, sticky="ew")

        cuerpo = ttk.Frame(raiz, padding=(30, 20, 30, 0))
        cuerpo.grid(row=2, column=0, sticky="nsew")
        cuerpo.columnconfigure(0, weight=1)
        self.nota = ttk.Label(cuerpo, textvariable=self.avisos, style="Aviso.TLabel", wraplength=730)
        self.nota.grid(row=0, column=0, sticky="w", pady=(0, 14))
        self.paneles = {}
        for nombre, armar in (("vacio", self._panel_vacio), ("video", self._panel_video), ("audio", self._panel_audio),
                              ("trabajo", self._panel_trabajo), ("claude", self._panel_claude), ("final", self._panel_final)):
            self.paneles[nombre] = p = ttk.Frame(cuerpo)
            p.grid(row=1, column=0, sticky="nsew")
            p.columnconfigure(1, weight=1)
            armar(p)

        pie = ttk.Frame(raiz, padding=(30, 6, 30, 14))
        pie.grid(row=3, column=0, sticky="ew")
        pie.columnconfigure(0, weight=1)
        self.boton_detalles = ttk.Button(pie, text="Ver los detalles", style="Enlace.TButton", command=self._ver_detalles)
        self.boton_detalles.grid(row=0, column=0, sticky="e")
        self.detalles = ttk.Frame(pie)
        self.detalles.columnconfigure(0, weight=1)
        self.texto = Text(self.detalles, height=8, wrap="word", state="disabled", font="Menor", background=aspecto.CAMPO, foreground=aspecto.PENUMBRA,
                          borderwidth=0, highlightthickness=0, padx=12, pady=10)
        self.texto.grid(row=0, column=0, sticky="ew")
        deslizador = ttk.Scrollbar(self.detalles, command=self.texto.yview, style="Fina.Vertical.TScrollbar")
        deslizador.grid(row=0, column=1, sticky="ns")
        self.texto.configure(yscrollcommand=deslizador.set)

        self._mostrar("vacio")
        self._decir("Elige una película o un video para empezar.")
        self.reloj = self.raiz.after(100, self.revisar_cola)

    # --- los paneles: solo se ve el del paso en que está

    def _panel_vacio(self, p):
        ttk.Label(p, text="Puedes traducirla, pegarle un archivo .srt que ya tengas o guardar solo su audio.").grid(sticky="w")
        ttk.Label(p, text="Tu video no se sube a ningún sitio: se lee directo de tu disco, pese lo que pese.", style="Menor.TLabel").grid(sticky="w", pady=(4, 0))

    def _panel_video(self, p):
        ttk.Label(p, textvariable=self.archivo, style="Titulo.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Button(p, text="Cambiar", style="Enlace.TButton", command=self.elegir_video).grid(row=0, column=2, sticky="e")
        ttk.Label(p, textvariable=self.datos, style="Menor.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 14))

        for i, (valor, texto) in enumerate([(CHAT, "Mi chat de Claude: subes un texto pequeño y bajas la respuesta"),
                                            (API, "Automático, con una clave de la API de Claude (se paga aparte)")]):
            ttk.Radiobutton(self._fila(p, 2 + i, "Quién traduce" if i == 0 else ""), text=texto, value=valor, variable=self.modo,
                            command=self.refrescar).grid(sticky="w")
        self.fila_api = self._fila(p, 4, "")
        self.fila_api.columnconfigure(1, weight=1)
        self.fila_api.columnconfigure(0, weight=0)
        ttk.Label(self.fila_api, text="Clave", style="Menor.TLabel").grid(row=0, column=0, padx=(28, 10))
        ttk.Entry(self.fila_api, textvariable=self.clave, show="•", font="Texto").grid(row=0, column=1, sticky="ew")
        ttk.Combobox(self.fila_api, textvariable=self.claude, values=list(MODELOS_CLAUDE), state="readonly", width=30, font="Texto"
                     ).grid(row=0, column=2, padx=(8, 0))

        f = self._fila(p, 5, "Español de")
        f.columnconfigure(0, weight=0)
        for i, nombre in enumerate(motor.VARIANTES):
            ttk.Radiobutton(f, text=nombre, value=nombre, variable=self.variante).grid(row=0, column=i, padx=(0, 26))
        f = self._fila(p, 6, "Personajes", 18)
        ttk.Entry(f, textvariable=self.notas, font="Texto").grid(sticky="ew")
        ttk.Label(f, text="Sus nombres, para oírlos bien: Rick, Ilsa (mujer), capitán Renault", style="Menor.TLabel").grid(sticky="w", pady=(3, 0))
        f = self._fila(p, 7, "Además de los\nsubtítulos, crear")
        ttk.Checkbutton(f, variable=self.crear_video, text="Un video nuevo con los subtítulos dentro (pesa lo mismo)").grid(sticky="w")
        ttk.Checkbutton(f, variable=self.narrar, text="Un video nuevo con una voz en español encima (una sola voz, tipo documental)").grid(sticky="w")
        f = self._fila(p, 8, "Guardar en", 12)
        f.columnconfigure(0, weight=0)
        ttk.Label(f, textvariable=self.destino).grid(row=0, column=0, sticky="w")
        ttk.Button(f, text="Cambiar", style="Enlace.TButton", command=self.elegir_salida).grid(row=0, column=1, padx=(12, 0))

        self.boton_mas = ttk.Button(p, text="Más opciones", style="Enlace.TButton", command=self._ver_mas)
        self.boton_mas.grid(row=9, column=0, sticky="w", pady=(8, 0))
        self.mas = ttk.Frame(p)
        self.mas.columnconfigure(1, weight=1)
        self.caja_origen = self._lista(self.mas, 0, "Sacar el texto de", self.origen, [])
        self.caja_origen.bind("<<ComboboxSelected>>", lambda _: self.refrescar())
        self.caja_escucha = self._lista(self.mas, 1, "Calidad de escucha", self.escucha, list(MODELOS_ESCUCHA))
        self.caja_idioma = self._lista(self.mas, 2, "Idioma del video", self.idioma, list(motor.IDIOMAS_VIDEO))
        ttk.Checkbutton(self._fila(self.mas, 3, ""), variable=self.de_cero, text="Empezar de cero: olvida lo ya escuchado y traducido de este video"
                        ).grid(sticky="w")

        f = ttk.Frame(p)
        f.grid(row=11, column=0, columnspan=3, sticky="w", pady=(14, 0))
        self.boton = ttk.Button(f, text="Empezar", style="Principal.TButton", command=self.empezar, state="disabled")
        self.boton.grid(row=0, column=0)
        self.boton_pegar = ttk.Button(f, text="Pegar un archivo .srt...", style="Normal.TButton", command=self.pegar)
        self.boton_pegar.grid(row=0, column=1, padx=(10, 0))
        self.boton_solo_audio = ttk.Button(f, text="Guardar solo el audio...", style="Normal.TButton", command=lambda: self._mostrar("audio"))
        self.boton_solo_audio.grid(row=0, column=2, padx=(10, 0))

    def _panel_audio(self, p):
        ttk.Label(p, text="Guardar solo el audio", style="Titulo.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(p, text="Para esto no hace falta traducir nada.", style="Menor.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 14))
        self.caja_audio = self._lista(p, 2, "Pista", self.pista_audio, [])
        self._lista(p, 3, "Formato", self.formato, list(motor.FORMATOS_AUDIO))
        f = ttk.Frame(p)
        f.grid(row=4, column=0, columnspan=2, sticky="w", pady=(16, 0))
        self.boton_audio = ttk.Button(f, text="Guardar audio...", style="Principal.TButton", command=self.guardar_audio, state="disabled")
        self.boton_audio.grid(row=0, column=0)
        ttk.Button(f, text="Volver", style="Normal.TButton", command=lambda: self._mostrar("video")).grid(row=0, column=1, padx=(10, 0))

    def _panel_trabajo(self, p):
        ttk.Label(p, textvariable=self.paso, style="Titulo.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(p, textvariable=self.explicacion, style="Menor.TLabel", wraplength=730).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 0))
        f = ttk.Frame(p)
        f.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(16, 0))
        f.columnconfigure(1, weight=1)
        self.boton_pausar = ttk.Button(f, text="Pausar", style="Normal.TButton", command=self.pausar)
        self.boton_pausar.grid(row=0, column=0)
        ttk.Label(f, textvariable=self.falta, style="Menor.TLabel").grid(row=0, column=1, sticky="e", padx=(0, 14))
        ttk.Label(f, textvariable=self.porcentaje, style="Titulo.TLabel").grid(row=0, column=2, sticky="e")

    def _panel_claude(self, p):
        p.columnconfigure(0, weight=0)
        ttk.Label(p, text="Ahora, la traducción", style="Titulo.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(p, textvariable=self.encargo, style="Menor.TLabel", wraplength=730).grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 14))
        pasos = (("", [("Abrir la carpeta", lambda: abrir(self.proyecto.carpeta)), ("Abrir Claude", lambda: webbrowser.open("https://claude.ai/new"))]),
                 (f"Escríbele: «{PEDIDO}».", [("Copiar el mensaje", self._copiar)]),
                 ("Descarga lo que te devuelva y tráelo aquí. Si son varios archivos, márcalos todos a la vez.", []))
        for n, (texto, botones) in enumerate(pasos, 1):
            ttk.Label(p, text=str(n), style="Paso.TLabel").grid(row=n + 1, column=0, padx=(0, 16))
            rotulo = ttk.Label(p, text=texto, wraplength=390 if botones else 680)
            rotulo.grid(row=n + 1, column=1, sticky="w", pady=(10, 10), columnspan=1 if botones else 2)
            self.subir = rotulo if n == 1 else self.subir
            f = ttk.Frame(p)
            f.grid(row=n + 1, column=2, sticky="e", pady=4)
            for i, (nombre, orden) in enumerate(botones):
                ttk.Button(f, text=nombre, style="Normal.TButton", command=orden).grid(row=0, column=i, padx=(8, 0))
        f = ttk.Frame(p)
        f.grid(row=5, column=1, columnspan=2, sticky="w", pady=(4, 0))
        self.boton_importar = ttk.Button(f, text="Ya tengo la respuesta de Claude...", style="Principal.TButton", command=self.importar)
        self.boton_importar.grid(row=0, column=0)
        ttk.Button(f, text="Cambiar opciones", style="Enlace.TButton", command=lambda: self._mostrar("video")).grid(row=0, column=1, padx=(16, 0))

    def _panel_final(self, p):
        ttk.Label(p, textvariable=self.final, style="Titulo.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(p, textvariable=self.lista, wraplength=730).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        f = ttk.Frame(p)
        f.grid(row=2, column=0, columnspan=2, sticky="w", pady=(16, 0))
        ttk.Button(f, text="Mostrar los archivos", style="Principal.TButton", command=lambda: abrir(self.creados[0].parent)).grid(row=0, column=0)
        ttk.Button(f, text="Elegir otro video", style="Normal.TButton", command=self.elegir_video).grid(row=0, column=1, padx=(10, 0))
        ttk.Button(f, text="Cambiar opciones", style="Enlace.TButton", command=lambda: self._mostrar("video")).grid(row=0, column=2, padx=(16, 0))

    # --- piezas de la ventana

    def _fila(self, marco, fila, etiqueta, baja=14):
        """Una fila del formulario: el nombre a la izquierda y, a la derecha, un hueco para sus controles.
        «baja» pone el nombre a la altura del texto del control."""
        if etiqueta:
            ttk.Label(marco, text=etiqueta, style="Menor.TLabel").grid(row=fila, column=0, sticky="nw", padx=(0, 18), pady=(baja, 0))
        marco.columnconfigure(0, minsize=146)
        f = ttk.Frame(marco)
        f.grid(row=fila, column=1, columnspan=2, sticky="ew", pady=(8 if etiqueta else 0, 0))
        f.columnconfigure(0, weight=1)
        return f

    def _lista(self, marco, fila, etiqueta, variable, valores):
        caja = ttk.Combobox(self._fila(marco, fila, etiqueta, 18), textvariable=variable, values=valores, state="readonly", font="Texto")
        caja.grid(sticky="ew")
        return caja

    def _mostrar(self, estado):
        self.estado = estado
        for nombre, panel in self.paneles.items():
            (panel.grid if nombre == estado else panel.grid_remove)()
        self.pantalla.configure(cursor=("pointinghand" if sys.platform == "darwin" else "hand2") if estado == "vacio" else "")
        self.pantalla.invitacion = self.boton_elegir if estado == "vacio" else None
        self.pantalla.pintar()
        self.refrescar()

    def refrescar(self):
        """Pone cada control como toca y hace sitio si algo no cabe."""
        ocupado = self.hilo is not None
        origen = self.origenes.get(self.origen.get())
        for caja in (self.caja_escucha, self.caja_idioma):
            caja.configure(state="disabled" if origen and origen.tipo == "subtitulo" else "readonly")
        (self.fila_api.grid if self.modo.get() == API else self.fila_api.grid_remove)()
        (self.nota.grid if self.avisos.get() else self.nota.grid_remove)()
        self.boton.configure(state="normal" if self.origenes and not ocupado else "disabled")
        self.boton_pegar.configure(state="normal" if self.video and not ocupado else "disabled")
        for boton in (self.boton_audio, self.boton_solo_audio):
            boton.configure(state="normal" if self.audios and not ocupado else "disabled")
        self.boton_pausar.configure(state="disabled" if self.cancelar.is_set() else "normal", text="Pausar" if self.tarea == TRADUCIR else "Cancelar")
        self.raiz.update_idletasks()
        falta = self.raiz.winfo_reqheight() - self.pantalla.winfo_reqheight() + 110 - self.raiz.winfo_height()
        if falta > 0 and self.raiz.winfo_height() > 1:
            self.raiz.geometry(f"{self.raiz.winfo_width()}x{min(self.raiz.winfo_height() + falta, self.raiz.winfo_screenheight() - 60)}")

    def _ver_mas(self):
        abierto = bool(self.mas.grid_info())
        self.mas.grid_remove() if abierto else self.mas.grid(row=10, column=0, columnspan=3, sticky="ew")
        self.boton_mas.configure(text="Más opciones" if abierto else "Menos opciones")
        self.refrescar()

    def _ver_detalles(self):
        abierto = bool(self.detalles.grid_info())
        self.detalles.grid_remove() if abierto else self.detalles.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.boton_detalles.configure(text="Ver los detalles" if abierto else "Ocultar los detalles")
        self.refrescar()

    def _copiar(self):
        self.raiz.clipboard_clear()
        self.raiz.clipboard_append(PEDIDO)
        self._decir("Mensaje copiado. Pégalo en tu chat de Claude.")

    # --- la pantalla

    def _decir(self, mensaje, segundos=4.0):
        """El programa habla: subtítulo amarillo, que se queda un rato aunque la película siga."""
        self.pantalla.proyectar(texto=mensaje, color=aspecto.SUBTITULO)
        self.hablando = time.monotonic() + segundos
        self.escena = (self.escena[0], None) if self.escena else ()

    def _proyectar(self, momentos, texto=None):
        """Pide una imagen de alguno de esos momentos. Sin texto, se queda el subtítulo que hubiera."""
        self.escena = (momentos, texto)
        ancho, alto = max(self.pantalla.winfo_width(), 320), max(self.pantalla.winfo_height(), 180)
        self.proyector.pedir(self.video, momentos, ancho, alto, texto)

    def _pasar_escena(self, segundo, texto):
        """Mientras trabaja: enseña por dónde va, sin correr tanto que no se pueda leer."""
        ahora = time.monotonic()
        if ahora >= self.siguiente:
            self.siguiente = ahora + 2.5
            self._proyectar((segundo,), texto)

    def _cambio_de_tamano(self, _):
        if self.escena and self.video:
            self.raiz.after_cancel(self.espera or "0")
            self.espera = self.raiz.after(250, lambda: self._proyectar(*self.escena))

    def _frases(self):
        """Lo que se lee en la película nueva, con su momento."""
        if self.tarea == PEGAR:
            return [(l, motor.sin_etiquetas(l.texto)) for l in self.mi_srt]
        return [(l, self.proyecto.traduccion.get(l.id, l.texto)) for l in self.proyecto.lineas]

    def _escena_final(self):
        """Una frase de la película, tal como se verá."""
        frases = self._frases()
        buenas = [(l, t) for l, t in frases if 12 <= len(t) <= 70 and "[" not in t] or frases
        l, texto = buenas[len(buenas) * 2 // 5]
        self.hablando = 0.0
        self._proyectar(((l.inicio + l.fin) / 2,), texto)

    def avisar(self, mensaje):
        registrar(mensaje)
        self.texto.configure(state="normal")
        self.texto.insert("end", mensaje + "\n")
        self.texto.see("end")
        self.texto.configure(state="disabled")

    def _advertir(self, mensaje):
        """Lo que conviene que se vea aunque el trabajo siga."""
        self.avisos.set("\n".join([*self.avisos.get().split("\n"), mensaje][-3:]).strip())
        self.refrescar()

    # --- elegir archivos

    def elegir_video(self):
        ruta = filedialog.askopenfilename(title="Elige la película o el video", filetypes=TIPOS)
        if ruta:
            self.cargar(ruta)

    def cargar(self, ruta):
        try:
            self.video = motor.analizar(ruta)
            salida = leer_ajustes().get("salidas", {}).get(motor._mismo(str(self.video.ruta)))
            self.salida = Path(salida) if salida and Path(salida).is_dir() else None
            trabajos = motor.trabajos_previos(self.video, self.salida)
        except (motor.ErrorUsuario, OSError) as e:
            self._no_se_abre(ruta, e)
            return
        self.origenes = {p.nombre(): p for p in self.video.origenes()}
        self.caja_origen.configure(values=list(self.origenes))
        self.origen.set(next(iter(self.origenes), ""))
        self.audios = {p.nombre_audio(): p for p in self.video.audios()}
        self.caja_audio.configure(values=list(self.audios))
        principal = next((p for p in self.video.origenes() if p.tipo == "audio"), None)   # evita comentarios del director
        self.pista_audio.set(principal.nombre_audio() if principal else "Este video no tiene audio")
        self.idioma.set("Detectar solo")
        self.notas.set("")
        self.de_cero.set(False)
        self.avisos.set("")
        self.boton.configure(text="Empezar")
        mb = self.video.ruta.stat().st_size / 1e6
        peso = f"{mb / 1000:.2f} GB" if mb >= 1000 else f"{max(mb, 1):.0f} MB"
        self.archivo.set(recortar(self.video.ruta.name, 56))
        self.datos.set(f"{peso}, dura {reloj(self.video.duracion)}" if self.video.duracion else f"{peso}, no dice cuánto dura")
        self._poner_destino()
        self.avisar(f"Abierto: {self.video.ruta.name}")
        self._mostrar("video")
        self._decir("¿La traducimos al español?" if self.origenes else "¿Le pegamos unos subtítulos?")
        if trabajos:
            self._recuperar(trabajos[0])
        elif not self.origenes:
            self._advertir("Este video no tiene audio ni subtítulos de texto: no hay nada que traducir, pero sí puedes pegarle un archivo .srt.")
        elif self.origenes[self.origen.get()].tipo == "subtitulo":
            self._advertir("Este video ya trae subtítulos: los usaré, es más rápido y exacto que escuchar el audio.")
        propios = [p for p in self.video.pistas if p.tipo == "subtitulo" and p.es_espanol and not p.parcial]
        if propios and not trabajos:
            self._advertir(f"Ya trae subtítulos en español (pista {propios[0].indice + 1}). Quizá no necesites traducirlo.")
        self._proyectar(tuple(self.video.duracion * parte for parte in (0.2, 0.35, 0.5)))

    def _no_se_abre(self, ruta, e):
        texto = motor.explicar(e) if isinstance(e, OSError) else str(e)
        registrar(f"No se pudo abrir {ruta}: {texto}")
        messagebox.showerror("No se pudo abrir", texto)

    def _recuperar(self, trabajo):
        """Vuelve a poner los ajustes con los que se quedó este video, para seguir donde iba."""
        for nombre, p in self.origenes.items():
            if (p.tipo, p.indice) == (trabajo["tipo"], trabajo["indice"]):
                self.origen.set(nombre)
        for caja, opciones, valor in ((self.escucha, MODELOS_ESCUCHA, trabajo.get("modelo")), (self.idioma, motor.IDIOMAS_VIDEO, trabajo.get("idioma"))):
            caja.set(next((n for n, v in opciones.items() if v == valor), caja.get()))
        if trabajo.get("variante") in motor.VARIANTES:
            self.variante.set(trabajo["variante"])
        self.notas.set(trabajo.get("notas", ""))
        self.refrescar()
        if not trabajo["lineas"]:
            return
        faltan = trabajo["lineas"] - trabajo["traducidas"]
        if not trabajo["texto_listo"]:
            self.boton.configure(text="Seguir")
            self._decir("Lo dejamos a medias. ¿Seguimos?")
            estado = f"van {trabajo['lineas']} líneas escuchadas. Pulsa Seguir y continúa donde quedó."
        elif faltan <= 0:
            self.boton.configure(text="Crear los archivos otra vez")
            self._decir("Esta ya está traducida.")
            estado = "ya está traducido."
        else:
            self.boton.configure(text="Seguir")
            estado = f"el texto está listo ({trabajo['lineas']} líneas) y faltan {faltan} por traducir."
            self.proyecto = self._abrir_proyecto()
            archivos = sorted(self.proyecto.carpeta.glob("PARA CLAUDE*.txt"))
            if self.modo.get() == CHAT and archivos:   # ya estaba esperando la respuesta: vuelve a ese paso
                self._esperar_a_claude(archivos)
        self.avisar(f"Recuperé el trabajo guardado de este video: {estado}")

    def _poner_destino(self):
        self.destino.set(recortar(str(self.salida or self.video.ruta.parent), 58))

    def _esperar_a_claude(self, archivos):
        total, faltan = len(self.proyecto.lineas), len(self.proyecto.pendientes())
        self.encargo.set(f"Ya tengo los diálogos: {total} líneas. Falta pasarlos por tu chat de Claude." if faltan == total else
                         f"Van {total - faltan} de {total} líneas traducidas. Los archivos de la carpeta traen solo lo que falta.")
        self.subir.configure(text="Sube a tu chat el archivo «PARA CLAUDE»." if len(archivos) == 1 else f"Sube a tu chat los {len(archivos)} archivos «PARA CLAUDE».")
        self._mostrar("claude")
        self._decir("Ya tengo los diálogos. Ahora hay que traducirlos." if faltan == total else "Ya casi. Faltan algunas líneas.")

    def elegir_salida(self):
        ruta = filedialog.askdirectory(title="Dónde guardar el resultado")
        if ruta:
            self.salida = Path(ruta)
            if self.video:
                self._poner_destino()
                clave = motor._mismo(str(self.video.ruta))
                salidas = {k: v for k, v in leer_ajustes().get("salidas", {}).items() if k != clave}
                guardar_ajustes(salidas=dict([*salidas.items(), (clave, ruta)][-50:]))
                trabajos = motor.trabajos_previos(self.video, self.salida)
                if trabajos:
                    self._recuperar(trabajos[0])

    # --- trabajo

    def _abrir_proyecto(self):
        return motor.Proyecto(self.video, self.origenes[self.origen.get()], MODELOS_ESCUCHA[self.escucha.get()],
                              self.variante.get(), self.salida,
                              motor.IDIOMAS_VIDEO[self.idioma.get()], self.notas.get())

    def empezar(self):
        guardar_ajustes(variante=self.variante.get(), modo=self.modo.get())
        opciones = dict(modo=self.modo.get(), clave=self.clave.get().strip(), claude=MODELOS_CLAUDE[self.claude.get()],
                        crear=self.crear_video.get(), narrar=self.narrar.get())
        self._lanzar(self._trabajo, opciones)

    def importar(self):
        rutas = filedialog.askopenfilenames(title="Elige lo que te devolvió Claude (puedes marcar varios archivos)", filetypes=[("Respuestas", "*.txt *.md *.srt *.zip"), ("Todos", "*")])
        if rutas:
            self._lanzar(self._trabajo_importar, dict(rutas=rutas, crear=self.crear_video.get(), narrar=self.narrar.get()))

    def guardar_audio(self):
        formato, pista = self.formato.get(), self.audios[self.pista_audio.get()]
        extension = motor.FORMATOS_AUDIO[formato][0]
        ruta = filedialog.asksaveasfilename(title="Dónde guardar el audio", initialdir=self.destino.get(), defaultextension=extension,
                                            initialfile=motor._recortar(self.video.ruta.stem) + extension, filetypes=[("Audio", "*" + extension)])
        if ruta:
            self._lanzar(self._trabajo_audio, dict(video=self.video, pista=pista, formato=formato, ruta=ruta), AUDIO)

    def _trabajo_audio(self, video, pista, formato, ruta):
        self.cola.put(("listo", [motor.guardar_audio(video, pista, formato, ruta, *self._canales())]))

    def pegar(self):
        ruta = filedialog.askopenfilename(title="Elige el archivo .srt", initialdir=str(self.video.ruta.parent),
                                          filetypes=[("Subtítulos", "*.srt *.SRT"), ("Todos", "*")])
        if not ruta:
            return
        try:
            self.mi_srt = motor.abrir_srt(ruta)
        except (motor.ErrorUsuario, OSError) as e:
            self._no_se_abre(ruta, e)
            return
        self._lanzar(self._trabajo_pegar, dict(video=self.video, srt=ruta, salida=self.salida or self.video.ruta.parent), PEGAR)

    def _trabajo_pegar(self, video, srt, salida):
        self.cola.put(("listo", [motor.pegar_srt(video, srt, salida, *self._canales())]))

    def _lanzar(self, funcion, opciones, tarea=TRADUCIR):
        if tarea == TRADUCIR:
            try:
                self.proyecto = self._abrir_proyecto()
                if self.de_cero.get() and funcion == self._trabajo:
                    if self.proyecto.lineas and not messagebox.askokcancel(
                            "¿Empezar de cero?", f"Se olvidarán {len(self.proyecto.lineas)} líneas ya escuchadas y su traducción. "
                            "Los subtítulos y videos ya creados no se borran."):
                        return
                    self.proyecto.borrar_avance()
                    self.de_cero.set(False)
            except (motor.ErrorUsuario, OSError) as e:
                messagebox.showerror("No se pudo empezar", motor.explicar(e) if isinstance(e, OSError) else str(e))
                return
            self.proyecto.mostrar = lambda segundo, texto: self.cola.put(("escena", (segundo, texto)))
        self.tarea = tarea
        self.cancelar.clear()
        self.avisos.set("")
        self.paso.set("Un momento...")
        self.explicacion.set("")

        def correr():
            try:
                with SinDormir():
                    funcion(**opciones)
            except motor.Cancelado:
                self.cola.put(("aviso", "En pausa. Pulsa Seguir cuando quieras: continúa donde quedó." if tarea == TRADUCIR
                               else "Cancelado. No se guardó nada."))
            except motor.ErrorUsuario as e:
                self.cola.put(("error", str(e)))
            except OSError as e:
                registrar(traceback.format_exc())
                self.cola.put(("error", motor.explicar(e)))
            except Exception as e:
                registrar(traceback.format_exc())
                self.cola.put(("error", f"Fallo inesperado: {type(e).__name__}: {e}\n\nEl detalle quedó en «{REGISTRO.name}», dentro de "
                                        "la carpeta «runtime» del programa. Pásaselo a Claude para que lo arregle."))
            finally:
                self.cola.put(("fin", None))

        self.hilo = threading.Thread(target=correr, daemon=True)
        self._mostrar("trabajo")
        self.hilo.start()

    def _canales(self):
        return (lambda m: self.cola.put(("aviso", m)), lambda f: self.cola.put(("avance", f)), self.cancelar)

    def _trabajo(self, modo, clave, claude, crear, narrar):
        canales = self._canales()
        self.proyecto.obtener_texto(*canales)
        if self.proyecto.pendientes():
            if modo == CHAT:
                self.cola.put(("exportado", self.proyecto.exportar_para_chat()))
                return
            self.proyecto.traducir_con_api(clave, claude, *canales)
        self.cola.put(("listo", self.proyecto.terminar(crear, narrar, *canales)))

    def _trabajo_importar(self, rutas, crear, narrar):
        if not self.proyecto.estado.get("texto_listo"):
            raise motor.ErrorUsuario("Primero pulsa Empezar para " + ("terminar de sacar" if self.proyecto.lineas else "sacar") + " el texto de este video.")
        canales = self._canales()
        faltan = self.proyecto.importar_del_chat(rutas, canales[0])
        if faltan:
            self.cola.put(("incompleto", (faltan, len(self.proyecto.lineas), self.proyecto.exportar_para_chat())))
            return
        self.cola.put(("listo", self.proyecto.terminar(crear, narrar, *canales)))

    def revisar_cola(self):
        try:
            while True:
                tipo, dato = self.cola.get_nowait()
                if tipo == "aviso":
                    self._contar(dato)
                elif tipo == "avance":
                    self._avance(dato)
                elif tipo == "escena":
                    self._pasar_escena(*dato)
                elif tipo == "vista":
                    video, imagen, segundo, texto = dato
                    if video is self.video:   # si ya se eligió otro, esa imagen llega tarde
                        self.pantalla.proyectar(imagen, texto if time.monotonic() >= self.hablando else None,
                                                hora=reloj(segundo) if self.estado == "trabajo" else "")
                elif tipo == "fin":
                    self.hilo = None
                    self._avance(None)
                    if self.estado == "trabajo":   # se pausó o falló: de vuelta a las opciones
                        if self.tarea == TRADUCIR and (self.proyecto.lineas or self.cancelar.is_set()):
                            self.boton.configure(text="Seguir")
                        self._mostrar("video")
                    self.refrescar()
                elif tipo == "error":
                    self.avisar("ERROR: " + dato)
                    self._decir("Algo falló. Mira el aviso.")
                    messagebox.showerror("Algo falló", dato)
                elif tipo == "exportado":
                    self.avisar(f"Falta la traducción. Archivos para tu chat: {', '.join(r.name for r in dato)}")
                    self._esperar_a_claude(dato)
                    self._llamar_la_atencion()
                elif tipo == "incompleto":
                    faltan, total, rutas = dato
                    mensaje = (f"Guardado. Van {total - faltan} de {total} líneas traducidas.\n\n"
                               "¿Claude te dio más archivos? Pulsa otra vez «Ya tengo la respuesta de Claude...» y elige los que faltan.\n\n"
                               f"¿Ya eran todos? Entonces se saltó líneas: sube a tu chat {', '.join(r.name for r in rutas)}, que solo trae lo que "
                               "falta, y pídele lo mismo que antes.")
                    self.avisar(mensaje)
                    self._esperar_a_claude(rutas)
                    messagebox.showinfo("Todavía faltan líneas", mensaje)
                elif tipo == "listo":
                    self.avisar("¡Terminado!")
                    self.creados = dato
                    self.final.set(self.tarea)
                    self.lista.set("\n".join(recortar(r.name, 80) for r in dato)
                                   + ("\nSe encienden y se apagan en el menú de subtítulos de tu reproductor." if self.tarea == PEGAR else ""))
                    self._mostrar("final")
                    if self.tarea == TRADUCIR:
                        self.boton.configure(text="Crear los archivos otra vez")
                    if self.tarea == AUDIO:
                        self._decir("Audio guardado.")
                    else:
                        self._escena_final()
                    self._llamar_la_atencion()
        except queue.Empty:
            pass
        self.reloj = self.raiz.after(100, self.revisar_cola)

    def _contar(self, mensaje):
        """Un mensaje del trabajo en marcha: a los detalles, a la pantalla y, si es una advertencia, a la vista."""
        self._avance(None)
        self.avisar(mensaje)
        if mensaje.startswith("OJO"):
            aviso = mensaje.removeprefix("OJO:").strip()
            self._advertir(aviso[:1].upper() + aviso[1:])
            return
        paso = re.match(r"\w+(?:ando|iendo|yendo)\b[^.(]*", mensaje)   # «Escuchando los diálogos. Es la parte más larga...»
        if paso:
            self.paso.set(paso[0].strip())
            self.explicacion.set(mensaje[paso.end():].strip(" ."))
        self._decir(mensaje if len(mensaje) < 110 else re.split(r"(?<=[.?!])\s", mensaje)[0])

    def _llamar_la_atencion(self):
        """Terminó un paso largo y quizá nadie esté mirando: un sonido y, en Mac, el icono salta."""
        self.raiz.bell()
        if sys.platform == "darwin" and not self.raiz.focus_displayof():
            self.raiz.attributes("-notify", 1)

    def _avance(self, parte):
        """Mueve la barra y calcula cuánto falta. None = empieza otro paso."""
        ahora = time.monotonic()
        if parte is None:
            self.barra.poner(0)
            self.fase = (0.0, 0.0)
            self.falta.set("")
            self.porcentaje.set("")
            return
        self.barra.poner(parte)
        if not self.fase[0] or parte < self.fase[1]:
            self.fase = (ahora, parte)
        pasado, hecho = ahora - self.fase[0], parte - self.fase[1]
        self.porcentaje.set(f"{parte * 100:.0f} %")
        if pasado > 8 and hecho > 0.01:
            resto = pasado / hecho * (1 - parte)
            self.falta.set("falta menos de un minuto" if resto < 60 else f"faltan unos {resto / 60:.0f} min" if resto < 5400
                           else f"faltan unas {resto / 3600:.1f} horas")
        if self.video and self.paso.get().startswith(("Sacando el audio", "Creando", "Pegando", "Guardando")):   # van en orden por el video
            segundo = parte * self.video.duracion
            frases = self._frases() if self.paso.get().startswith(("Creando", "Pegando")) else None
            self._pasar_escena(segundo, None if frases is None else next((t for l, t in frases if l.inicio <= segundo <= l.fin + 1), ""))

    def pausar(self):
        self.cancelar.set()
        aviso = "Pausando..." if self.tarea == TRADUCIR else "Cancelando..."
        self.avisar(aviso)
        self._decir(aviso)
        self.refrescar()

    def cerrar(self):
        if self.hilo and not messagebox.askokcancel("¿Cerrar?", "Hay un trabajo en marcha. Lo avanzado queda guardado."):
            return
        self.cancelar.set()
        self._cerrar_cuando_pare(time.monotonic() + 30)

    def _cerrar_cuando_pare(self, limite):
        """Espera a que el trabajo guarde y termine, sin congelar la ventana."""
        if self.hilo and self.hilo.is_alive() and time.monotonic() < limite:
            self.paso.set("Guardando para cerrar...")
            self.raiz.after(200, self._cerrar_cuando_pare, limite)
        else:
            for pendiente in (self.reloj, self.espera or "0"):
                self.raiz.after_cancel(pendiente)
            self.raiz.destroy()


if __name__ == "__main__":
    raiz = Tk()
    aplicacion = App(raiz)
    if len(sys.argv) > 1 and sys.argv[1]:   # también se puede arrastrar un video sobre el iniciador
        aplicacion.cargar(sys.argv[1])
    raiz.mainloop()
