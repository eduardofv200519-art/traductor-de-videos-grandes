"""Ventana del traductor de videos. Los pasos pesados corren en un hilo aparte."""

import json
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from tkinter import BooleanVar, StringVar, Tk, filedialog, messagebox, scrolledtext, ttk

import motor

MODELOS_ESCUCHA = {
    "Precisa (recomendada, descarga 1.6 GB)": "large-v3-turbo",
    "Precisa, modelo grande: más lenta, útil si la otra falla (3 GB)": "large-v3",
    "Rápida, para computadoras modestas (descarga 0.5 GB)": "small",
}
MODELOS_CLAUDE = {"Claude Opus 5.6 (mejor)": "claude-opus-5-6", "Claude Sonnet 5.6 (mitad de precio)": "claude-sonnet-5-6"}
CHAT, API = "chat", "api"
EXTENSIONES = "mkv mp4 avi mov m4v ts m2ts mts webm wmv flv mpg mpeg vob 3gp ogv".split()
TIPOS = [("Videos", " ".join(f"*.{e} *.{e.upper()}" for e in EXTENSIONES)), ("Todos", "*")]
AJUSTES = motor.CARPETA_APP / "runtime" / "ajustes.json"
REGISTRO = motor.CARPETA_APP / "runtime" / "registro.txt"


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


class App:
    def __init__(self, raiz: Tk):
        self.raiz = raiz
        self.cola: queue.Queue = queue.Queue()
        self.cancelar = threading.Event()
        self.video = self.proyecto = self.hilo = None
        self.salida: Path | None = None
        self.origenes: dict[str, motor.Pista] = {}
        self.audios: dict[str, motor.Pista] = {}
        self.fase = (0.0, 0.0)   # cuándo empezó el paso actual y con qué avance, para calcular lo que falta

        raiz.title("Traductor de videos al español")
        raiz.minsize(720, min(790, raiz.winfo_screenheight() - 90))   # en pantallas bajas se encoge el texto de abajo
        raiz.columnconfigure(0, weight=1)
        raiz.protocol("WM_DELETE_WINDOW", self.cerrar)
        self.archivo, self.destino = StringVar(value="Ningún video elegido"), StringVar(value="")
        previos = leer_ajustes()
        self.origen = StringVar()
        self.variante = StringVar(value=previos.get("variante") if previos.get("variante") in motor.VARIANTES else "Latinoamérica")
        self.escucha = StringVar(value=next(iter(MODELOS_ESCUCHA)))
        self.idioma, self.notas = StringVar(value="Detectar solo"), StringVar()
        self.modo, self.clave = StringVar(value=API if previos.get("modo") == API else CHAT), StringVar()
        self.claude = StringVar(value=next(iter(MODELOS_CLAUDE)))
        self.crear_video, self.narrar, self.de_cero = BooleanVar(), BooleanVar(), BooleanVar()
        self.pista_audio, self.formato = StringVar(), StringVar(value=next(iter(motor.FORMATOS_AUDIO)))
        self.controles: list[ttk.Widget] = []

        p = self._marco("1. Tu video", 0)
        self._control(ttk.Button(p, text="Elegir video...", command=self.elegir_video)).grid(row=0, column=0, sticky="w")
        ttk.Label(p, textvariable=self.archivo, wraplength=480).grid(row=0, column=1, sticky="w", padx=8)
        self._control(ttk.Button(p, text="Guardar en...", command=self.elegir_salida)).grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Label(p, textvariable=self.destino, wraplength=480).grid(row=1, column=1, sticky="w", padx=8, pady=(6, 0))

        p = self._marco("2. Cómo traducirlo", 1)
        self.caja_origen = self._lista(p, 0, "De dónde sacar el texto", self.origen, [])
        self.caja_origen.bind("<<ComboboxSelected>>", lambda _: self.refrescar())
        self.caja_escucha = self._lista(p, 1, "Calidad de escucha", self.escucha, list(MODELOS_ESCUCHA))
        self.caja_idioma = self._lista(p, 2, "Idioma del video", self.idioma, list(motor.IDIOMAS_VIDEO))
        ttk.Label(p, text="Personajes y nombres\n(opcional, ayuda mucho)").grid(row=3, column=0, sticky="w", padx=(0, 10))
        self._control(ttk.Entry(p, textvariable=self.notas)).grid(row=3, column=1, sticky="ew", pady=2)
        self._lista(p, 4, "Español de", self.variante, list(motor.VARIANTES))
        ttk.Label(p, text="Quién traduce").grid(row=5, column=0, sticky="w", pady=(8, 0))
        for i, (valor, texto) in enumerate([(CHAT, "Mi chat de Claude (sin clave: subes un texto pequeño y bajas la respuesta)"),
                                            (API, "Automático con una clave de la API de Claude (se paga aparte)")]):
            self._control(ttk.Radiobutton(p, text=texto, value=valor, variable=self.modo, command=self.refrescar)
                          ).grid(row=5 + i, column=1, sticky="w", pady=(8 if i == 0 else 0, 0))
        self.fila_api = ttk.Frame(p)
        self.fila_api.grid(row=7, column=1, sticky="ew")
        self.fila_api.columnconfigure(1, weight=1)
        ttk.Label(self.fila_api, text="Clave").grid(row=0, column=0, padx=(22, 6))
        self._control(ttk.Entry(self.fila_api, textvariable=self.clave, show="•")).grid(row=0, column=1, sticky="ew")
        self._control(ttk.Combobox(self.fila_api, textvariable=self.claude, values=list(MODELOS_CLAUDE),
                                   state="readonly", width=32)).grid(row=0, column=2, padx=(6, 0))

        p = self._marco("3. Qué quieres obtener", 2)
        ttk.Label(p, text="Siempre: subtítulos en español (.srt) junto al video").grid(row=0, column=0, columnspan=2, sticky="w")
        self._control(ttk.Checkbutton(p, variable=self.crear_video, text="Un video nuevo con los subtítulos dentro (ocupa lo mismo que el original)")
                      ).grid(row=1, column=0, columnspan=2, sticky="w")
        self._control(ttk.Checkbutton(p, variable=self.narrar, text="Un video nuevo con una voz en español encima (una sola voz, tipo documental)")
                      ).grid(row=2, column=0, columnspan=2, sticky="w")
        self._control(ttk.Checkbutton(p, variable=self.de_cero, text="Empezar de cero (olvida lo ya escuchado y traducido de este video)")
                      ).grid(row=3, column=0, columnspan=2, sticky="w")

        p = self._marco("Guardar solo el audio (no hace falta traducir)", 3)
        self.caja_audio = self._control(ttk.Combobox(p, textvariable=self.pista_audio, state="readonly"))
        self.caja_audio.grid(row=0, column=1, sticky="ew", padx=6)
        self._control(ttk.Combobox(p, textvariable=self.formato, values=list(motor.FORMATOS_AUDIO), state="readonly",
                                   width=30)).grid(row=0, column=2)
        self.boton_audio = ttk.Button(p, text="Guardar audio...", command=self.guardar_audio, state="disabled")
        self.boton_audio.grid(row=0, column=0)

        p = ttk.Frame(raiz, padding=(12, 8))
        p.grid(row=4, column=0, sticky="ew")
        p.columnconfigure(3, weight=1)
        self.boton = ttk.Button(p, text="Empezar", command=self.empezar, state="disabled")
        self.boton.grid(row=0, column=0)
        self.boton_cancelar = ttk.Button(p, text="Pausar", command=self.pausar, state="disabled")
        self.boton_cancelar.grid(row=0, column=1, padx=6)
        self.boton_importar = ttk.Button(p, text="Ya tengo la respuesta de Claude...", command=self.importar, state="disabled")
        self.boton_importar.grid(row=0, column=2)
        self.barra = ttk.Progressbar(p, maximum=1000)
        self.barra.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        self.falta = StringVar()
        ttk.Label(p, textvariable=self.falta).grid(row=2, column=0, columnspan=4, sticky="w")

        self.texto = scrolledtext.ScrolledText(raiz, height=9, wrap="word", state="disabled")
        self.texto.grid(row=5, column=0, sticky="nsew", padx=12, pady=(4, 12))
        raiz.rowconfigure(5, weight=1)
        self.refrescar()
        self.avisar("Elige un video para empezar. No se sube a ningún sitio: se lee directo de tu disco.")
        self.reloj = self.raiz.after(100, self.revisar_cola)

    # --- piezas de la ventana

    def _marco(self, titulo, fila):
        m = ttk.LabelFrame(self.raiz, text=titulo, padding=10)
        m.grid(row=fila, column=0, sticky="ew", padx=12, pady=(10, 0))
        m.columnconfigure(1, weight=1)
        return m

    def _control(self, w):
        self.controles.append(w)
        return w

    def _lista(self, marco, fila, etiqueta, variable, valores):
        ttk.Label(marco, text=etiqueta).grid(row=fila, column=0, sticky="w", padx=(0, 10), pady=2)
        caja = self._control(ttk.Combobox(marco, textvariable=variable, values=valores, state="readonly"))
        caja.grid(row=fila, column=1, sticky="ew", pady=2)
        return caja

    def refrescar(self):
        ocupado = self.hilo is not None
        for w in self.controles:
            w.configure(state="disabled" if ocupado else ("readonly" if isinstance(w, ttk.Combobox) else "normal"))
        origen = self.origenes.get(self.origen.get())
        if origen and origen.tipo == "subtitulo":
            self.caja_escucha.configure(state="disabled")
            self.caja_idioma.configure(state="disabled")
        (self.fila_api.grid if self.modo.get() == API else self.fila_api.grid_remove)()
        self.boton.configure(state="normal" if self.video and not ocupado else "disabled")
        self.boton_audio.configure(state="normal" if self.audios and not ocupado else "disabled")
        self.boton_cancelar.configure(state="normal" if ocupado else "disabled")
        self.boton_importar.configure(state="normal" if self.video and not ocupado and self.modo.get() == CHAT else "disabled")

    def avisar(self, mensaje):
        registrar(mensaje)
        self.texto.configure(state="normal")
        self.texto.insert("end", mensaje + "\n")
        self.texto.see("end")
        self.texto.configure(state="disabled")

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
            texto = motor.explicar(e) if isinstance(e, OSError) else str(e)
            registrar(f"No se pudo abrir {ruta}: {texto}")
            messagebox.showerror("No se pudo abrir", texto)
            return
        self.origenes = {p.nombre(): p for p in self.video.origenes()}
        self.caja_origen.configure(values=list(self.origenes))
        self.origen.set(next(iter(self.origenes)))
        self.audios = {p.nombre_audio(): p for p in self.video.audios()}
        self.caja_audio.configure(values=list(self.audios))
        principal = next((p for p in self.video.origenes() if p.tipo == "audio"), None)   # evita comentarios del director
        self.pista_audio.set(principal.nombre_audio() if principal else "Este video no tiene audio")
        self.idioma.set("Detectar solo")
        self.notas.set("")
        self.de_cero.set(False)
        d = int(self.video.duracion)
        mb = self.video.ruta.stat().st_size / 1e6
        largo = f"{d // 3600}:{d // 60 % 60:02}:{d % 60:02}" if d else "duración desconocida"
        self.archivo.set(f"{self.video.ruta.name}  ({f'{mb / 1000:.2f} GB' if mb >= 1000 else f'{max(mb, 1):.0f} MB'}, {largo})")
        self.destino.set(str(self.salida or self.video.ruta.parent))
        self.avisar(f"Abierto: {self.video.ruta.name}")
        if trabajos:
            self._recuperar(trabajos[0])
        elif self.origenes[self.origen.get()].tipo == "subtitulo":
            self.avisar("Este video ya trae subtítulos de texto: los usaré, es más rápido y exacto que escuchar el audio.")
        propios = [p for p in self.video.pistas if p.tipo == "subtitulo" and p.es_espanol and not p.parcial]
        if propios and not trabajos:
            self.avisar(f"Ojo: este video ya trae subtítulos en español (pista {propios[0].indice + 1}). Quizá no necesites traducirlo.")
        self.refrescar()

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
        if not trabajo["lineas"]:
            return
        if not trabajo["texto_listo"]:
            estado = f"van {trabajo['lineas']} líneas escuchadas. Pulsa Empezar y sigue donde quedó."
        elif trabajo["traducidas"] >= trabajo["lineas"]:
            estado = "ya está traducido. Pulsa Empezar para volver a crear los archivos."
        else:
            estado = (f"el texto está listo ({trabajo['lineas']} líneas) y faltan {trabajo['lineas'] - trabajo['traducidas']} por traducir. "
                      "Si ya tienes la respuesta de Claude, pulsa «Ya tengo la respuesta de Claude...».")
        self.avisar(f"Recuperé el trabajo guardado de este video: {estado}")

    def elegir_salida(self):
        ruta = filedialog.askdirectory(title="Dónde guardar el resultado")
        if ruta:
            self.salida = Path(ruta)
            self.destino.set(ruta)
            if self.video:
                clave = motor._mismo(str(self.video.ruta))
                salidas = {k: v for k, v in leer_ajustes().get("salidas", {}).items() if k != clave}
                guardar_ajustes(salidas=dict([*salidas.items(), (clave, ruta)][-50:]))
                trabajos = motor.trabajos_previos(self.video, self.salida)
                if trabajos:
                    self._recuperar(trabajos[0])
                    self.refrescar()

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
            self._lanzar(self._trabajo_audio, dict(video=self.video, pista=pista, formato=formato, ruta=ruta), con_proyecto=False)

    def _trabajo_audio(self, video, pista, formato, ruta):
        self.cola.put(("listo", [motor.guardar_audio(video, pista, formato, ruta, *self._canales())]))

    def _lanzar(self, funcion, opciones, con_proyecto=True):
        if con_proyecto:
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
        self.cancelar.clear()

        def correr():
            try:
                with SinDormir():
                    funcion(**opciones)
            except motor.Cancelado:
                self.cola.put(("aviso", "En pausa. Pulsa Empezar cuando quieras y sigue donde quedó." if con_proyecto
                               else "Cancelado. No se guardó el audio."))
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
        self.refrescar()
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
                    self._avance(None)
                    self.avisar(dato)
                elif tipo == "avance":
                    self._avance(dato)
                elif tipo == "fin":
                    self.hilo = None
                    self._avance(None)
                    self.refrescar()
                elif tipo == "error":
                    self.avisar("ERROR: " + dato)
                    messagebox.showerror("Algo falló", dato)
                elif tipo == "exportado":
                    self.avisar("Falta la traducción:\n"
                                f"  1. Sube a tu chat de Claude: {', '.join(r.name for r in dato)}\n"
                                "  2. Escríbele: «traduce estos archivos siguiendo las instrucciones que traen».\n"
                                "  3. Descarga lo que te devuelva y pulsa «Ya tengo la respuesta de Claude...». Si son varios archivos, "
                                "márcalos todos a la vez.")
                    abrir(dato[0].parent)
                    webbrowser.open("https://claude.ai/new")
                elif tipo == "incompleto":
                    faltan, total, rutas = dato
                    mensaje = (f"Guardado. Van {total - faltan} de {total} líneas traducidas.\n\n"
                               "¿Claude te dio más archivos? Pulsa otra vez «Ya tengo la respuesta de Claude...» y elige los que faltan.\n\n"
                               f"¿Ya eran todos? Entonces se saltó líneas: sube a tu chat {', '.join(r.name for r in rutas)} (en la carpeta "
                               f"«{rutas[0].parent.name}»), que solo trae lo que falta, y pídele lo mismo que antes.")
                    self.avisar(mensaje)
                    if faltan < 100:   # unas pocas: se las saltó Claude, no es que falte un archivo
                        abrir(rutas[0].parent)
                    messagebox.showinfo("Todavía faltan líneas", mensaje)
                elif tipo == "listo":
                    self.avisar("¡Terminado!")
                    abrir(dato[0].parent)
        except queue.Empty:
            pass
        self.reloj = self.raiz.after(100, self.revisar_cola)

    def _avance(self, parte):
        """Mueve la barra y calcula cuánto falta. None = empieza otro paso."""
        ahora = time.monotonic()
        if parte is None:
            self.barra["value"], self.fase = 0, (0.0, 0.0)
            self.falta.set("")
            return
        self.barra["value"] = parte * 1000
        if not self.fase[0] or parte < self.fase[1]:
            self.fase = (ahora, parte)
        pasado, hecho = ahora - self.fase[0], parte - self.fase[1]
        texto = f"{parte:.0%}"
        if pasado > 8 and hecho > 0.01:
            resto = pasado / hecho * (1 - parte)
            texto += (" · falta menos de un minuto" if resto < 60 else f" · faltan unos {resto / 60:.0f} min" if resto < 5400
                      else f" · faltan unas {resto / 3600:.1f} horas")
        self.falta.set(texto)

    def pausar(self):
        self.cancelar.set()
        self.avisar("Pausando...")

    def cerrar(self):
        if self.hilo and not messagebox.askokcancel("¿Cerrar?", "Hay un trabajo en marcha. Lo avanzado queda guardado."):
            return
        self.cancelar.set()
        self._cerrar_cuando_pare(time.monotonic() + 30)

    def _cerrar_cuando_pare(self, limite):
        """Espera a que el trabajo guarde y termine, sin congelar la ventana."""
        if self.hilo and self.hilo.is_alive() and time.monotonic() < limite:
            self.falta.set("Guardando para cerrar...")
            self.raiz.after(200, self._cerrar_cuando_pare, limite)
        else:
            self.raiz.after_cancel(self.reloj)
            self.raiz.destroy()


if __name__ == "__main__":
    raiz = Tk()
    aplicacion = App(raiz)
    if len(sys.argv) > 1 and sys.argv[1]:   # también se puede arrastrar un video sobre el iniciador
        aplicacion.cargar(sys.argv[1])
    raiz.mainloop()
