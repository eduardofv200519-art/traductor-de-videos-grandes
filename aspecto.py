"""Aspecto de la ventana: una sala de cine.

Arriba, la pantalla enseña el video y habla con subtítulos: en blanco lo que se dice en la película, en amarillo lo que
dice el programa. Debajo, lo demás va en voz baja; solo lo que toca hacer ahora lleva el amarillo de los subtítulos.
"""

import struct
import sys
import zlib
from math import hypot
from tkinter import Canvas, PhotoImage, TclError, font, ttk

SALA, BUTACA, REALCE = "#24131A", "#37202A", "#4A2D39"      # fondo, botones y botones al pasar por encima
COSTURA, APAGADO, CAMPO = "#8B6474", "#9C808A", "#180B10"   # bordes, texto desactivado y casillas para escribir
LUZ, PENUMBRA = "#F7ECE6", "#C9ADB2"                        # texto principal y secundario
SUBTITULO, SUBTITULO_VIVO, SUBTITULO_HONDO = "#FFDF6B", "#FFEBA3", "#E3C04B"
# La primera que haya en la computadora. En Mac, «Avenir» y no «Avenir Next»: a este tamaño, Tk separa demasiado sus letras.
FAMILIAS = ("Avenir", "Segoe UI", "Inter", "Ubuntu", "DejaVu Sans")


# --------------------------------------------------------------- dibujos

def _color(hexadecimal: str) -> tuple[int, int, int]:
    return tuple(int(hexadecimal[i:i + 2], 16) for i in (1, 3, 5))


def _png(ancho: int, alto: int, capas) -> bytes:
    """Dibuja figuras de bordes suaves sin depender de nada. Cada capa: (distancia al borde, color); negativo es dentro."""
    filas = bytearray()
    for y in range(alto):
        filas.append(0)
        for x in range(ancho):
            r = g = b = a = 0.0
            for distancia, color in capas:
                cubre = min(max(0.5 - distancia(x + 0.5, y + 0.5), 0.0), 1.0)
                if cubre:
                    total = cubre + a * (1 - cubre)
                    r, g, b = ((c * cubre + v * a * (1 - cubre)) / total for c, v in zip(color, (r, g, b)))
                    a = total
            filas += bytes((round(r), round(g), round(b), round(a * 255)))

    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))

    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(bytes(filas))) + trozo(b"IEND", b""))


def _caja(x1, y1, x2, y2, radio):
    def distancia(x, y):
        dx, dy = abs(x - (x1 + x2) / 2) - (x2 - x1) / 2 + radio, abs(y - (y1 + y2) / 2) - (y2 - y1) / 2 + radio
        return hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radio
    return distancia


def _trazo(grosor, *puntos):
    def distancia(x, y):
        mejor = 1e9
        for (ax, ay), (bx, by) in zip(puntos, puntos[1:]):
            t = min(max(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2), 0), 1)
            mejor = min(mejor, hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay)))
        return mejor - grosor / 2
    return distancia


def _aro(x, y, radio):
    return lambda px, py: hypot(px - x, py - y) - radio


def icono(lado: int = 128) -> bytes:
    """La pantalla con dos renglones de subtítulo."""
    e = lado / 64
    return _png(lado, lado, [(_caja(2 * e, 2 * e, 62 * e, 62 * e, 14 * e), _color("#5E2536")), (_caja(9 * e, 14 * e, 55 * e, 50 * e, 3 * e), (0, 0, 0)),
                             (_caja(17 * e, 35 * e, 47 * e, 38.5 * e, 1.5 * e), _color(SUBTITULO)), (_caja(23 * e, 41 * e, 41 * e, 44.5 * e, 1.5 * e), _color(SUBTITULO))])


# ----------------------------------------------------------------- estilo

def aplicar(raiz) -> None:
    """Prepara letras, colores y controles. Es igual en Mac, Windows y Linux."""
    familia = next((f for f in FAMILIAS if f in font.families(raiz)), "TkDefaultFont")
    raiz.letras = {n: font.Font(raiz, name=n, family=familia, size=-t, weight=p, underline=s) for n, t, p, s in (
        ("Texto", 14, "normal", False), ("Menor", 13, "normal", False), ("Fuerte", 14, "bold", False), ("Titulo", 20, "bold", False),
        ("Enlace", 13, "normal", True), ("Subtitulo", 23, "bold", False))}
    raiz.configure(background=SALA)
    raiz.dibujos = []   # Tk los olvida si nadie los guarda

    def dibujo(ancho, alto, *capas):
        raiz.dibujos.append(PhotoImage(master=raiz, data=_png(ancho, alto, [(d, _color(c)) for d, c in capas]), format="png"))
        return raiz.dibujos[-1]

    def pieza(relleno, borde=None, foco=None):   # 22 x 22, y Tk estira el centro
        if foco:
            return dibujo(22, 22, (_caja(0, 0, 22, 22, 7), foco), (_caja(2, 2, 20, 20, 5), SALA), (_caja(3, 3, 19, 19, 4), relleno))
        return dibujo(22, 22, (_caja(0, 0, 22, 22, 7), borde or relleno), (_caja(1, 1, 21, 21, 6), relleno))

    s = ttk.Style(raiz)
    s.theme_use("clam")
    s.configure(".", background=SALA, foreground=LUZ, font="Texto", borderwidth=0, focuscolor=SUBTITULO, troughcolor=CAMPO)

    def boton(nombre, letra, texto, normal, encima, hondo, quieto, borde, relleno):
        s.element_create(f"{nombre}.fondo", "image", pieza(normal, borde), ("disabled", pieza(quieto)), ("pressed", pieza(hondo, borde)),
                         ("active", "focus", pieza(encima, borde, LUZ)), ("active", pieza(encima, borde)), ("focus", pieza(normal, borde, LUZ)),
                         border=9, padding=0, sticky="nsew")
        s.layout(f"{nombre}.TButton", [(f"{nombre}.fondo", {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
        s.configure(f"{nombre}.TButton", font=letra, foreground=texto, padding=relleno, anchor="center", background=SALA, width=0)
        s.map(f"{nombre}.TButton", foreground=[("disabled", APAGADO)], background=[])

    boton("Principal", "Fuerte", SALA, SUBTITULO, SUBTITULO_VIVO, SUBTITULO_HONDO, BUTACA, None, (24, 12))
    boton("Normal", "Texto", LUZ, BUTACA, REALCE, SALA, SALA, COSTURA, (18, 11))
    s.configure("Pantalla.Principal.TButton", background="#000000", padding=(32, 15))
    s.layout("Enlace.TButton", [("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})])
    s.configure("Enlace.TButton", font="Enlace", foreground=PENUMBRA, padding=(0, 4), background=SALA, anchor="w", width=0)
    s.map("Enlace.TButton", foreground=[("disabled", APAGADO), ("active", SUBTITULO), ("focus", SUBTITULO)], background=[])

    s.element_create("Campo.fondo", "image", pieza(CAMPO, COSTURA), ("disabled", pieza(SALA, REALCE)), ("focus", pieza(CAMPO, SUBTITULO)), border=9, padding=0, sticky="nsew")
    flecha = [dibujo(30, 12, (_trazo(1.8, (6, 3.5), (11, 8.5), (16, 3.5)), c)) for c in (LUZ, APAGADO)]
    s.element_create("Campo.flecha", "image", flecha[0], ("disabled", flecha[1]), sticky="")
    s.layout("TEntry", [("Campo.fondo", {"sticky": "nsew", "children": [("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])
    s.layout("TCombobox", [("Campo.fondo", {"sticky": "nsew", "children": [("Campo.flecha", {"side": "right", "sticky": ""}), (
        "Combobox.padding", {"expand": "1", "sticky": "nsew", "children": [("Combobox.textarea", {"sticky": "nsew"})]})]})])
    for campo in ("TEntry", "TCombobox"):
        s.configure(campo, foreground=LUZ, fieldbackground=CAMPO, background=SALA, insertcolor=SUBTITULO, padding=(12, 9), selectbackground=CAMPO if campo == "TCombobox" else SUBTITULO,
                    selectforeground=LUZ if campo == "TCombobox" else SALA)
        s.map(campo, foreground=[("disabled", APAGADO)], fieldbackground=[("disabled", SALA)], selectbackground=[], selectforeground=[], background=[])
    for opcion, valor in (("background", CAMPO), ("foreground", LUZ), ("selectBackground", SUBTITULO), ("selectForeground", SALA), ("font", "Texto"),
                          ("borderWidth", 0), ("relief", "flat"), ("highlightThickness", 0)):
        raiz.option_add(f"*TCombobox*Listbox.{opcion}", valor)

    def marca(cuadrada):
        borde = _caja(0, 3, 18, 21, 5) if cuadrada else _aro(9, 12, 9)
        dentro = _caja(1.3, 4.3, 16.7, 19.7, 4) if cuadrada else _aro(9, 12, 7.7)
        signo = _trazo(2.4, (4.6, 12.2), (7.8, 15.4), (13.6, 8.8)) if cuadrada else _aro(9, 12, 4.2)
        vacia, puesta = [(borde, COSTURA), (dentro, CAMPO)], [(borde, SUBTITULO), (dentro, SUBTITULO if cuadrada else CAMPO), (signo, SALA if cuadrada else SUBTITULO)]
        apagada = [(borde, REALCE), (dentro, SALA)]
        return (dibujo(28, 24, *vacia), ("disabled", "selected", dibujo(28, 24, *apagada, (signo, APAGADO))), ("disabled", dibujo(28, 24, *apagada)),
                ("selected", "focus", dibujo(28, 24, (borde, LUZ), *puesta[1:])), ("selected", dibujo(28, 24, *puesta)),
                ("focus", dibujo(28, 24, (borde, LUZ), *vacia[1:])))

    for clase, cuadrada in (("Checkbutton", True), ("Radiobutton", False)):
        s.element_create(f"Sala.{clase}", "image", *marca(cuadrada), sticky="n")
        s.layout(f"T{clase}", [(f"{clase}.padding", {"sticky": "nsew", "children": [(f"Sala.{clase}", {"side": "left", "sticky": "n"}), (f"{clase}.label", {"side": "left", "sticky": "nsew"})]})])
        s.configure(f"T{clase}", foreground=LUZ, background=SALA, font="Texto", padding=(0, 4))
        s.map(f"T{clase}", foreground=[("disabled", APAGADO)], background=[], indicatorcolor=[])

    s.configure("TLabel", foreground=LUZ, background=SALA)
    s.configure("Menor.TLabel", foreground=PENUMBRA, font="Menor")
    s.configure("Titulo.TLabel", font="Titulo")
    s.configure("Aviso.TLabel", foreground=SUBTITULO, font="Menor")
    s.configure("Paso.TLabel", foreground=SUBTITULO, font="Titulo")
    s.layout("Fina.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nsew"})]})])
    s.configure("Fina.Vertical.TScrollbar", troughcolor=CAMPO, background=COSTURA, bordercolor=CAMPO, lightcolor=COSTURA, darkcolor=COSTURA, width=8, gripcount=0)
    s.map("Fina.Vertical.TScrollbar", background=[("disabled", CAMPO), ("active", PENUMBRA)], lightcolor=[("disabled", CAMPO)], darkcolor=[("disabled", CAMPO)])
    _oscurecer_marco(raiz)
    raiz.icono = PhotoImage(master=raiz, data=icono(), format="png")
    raiz.iconphoto(True, raiz.icono)


def _oscurecer_marco(raiz) -> None:
    """La barra de título en oscuro, como la ventana."""
    if sys.platform == "darwin":
        for orden in (("wm", "attributes", raiz, "-appearance", "darkaqua"),
                      ("::tk::unsupported::MacWindowStyle", "appearance", raiz, "darkaqua")):
            try:
                return raiz.tk.call(*orden)
            except TclError:
                pass
    elif sys.platform == "win32":
        import ctypes
        raiz.update_idletasks()
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.windll.user32.GetParent(raiz.winfo_id()), 20, ctypes.byref(ctypes.c_int(1)), 4)
        except (AttributeError, OSError):
            pass


# --------------------------------------------------------------- la pantalla

class Recorrido(Canvas):
    """La barra de avance, pegada a la pantalla como la de un reproductor."""

    def __init__(self, padre):
        super().__init__(padre, height=5, background=BUTACA, highlightthickness=0, borderwidth=0)
        self.parte = 0.0
        self.tramo = self.create_rectangle(0, 0, 0, 5, fill=SUBTITULO, width=0)
        self.bind("<Configure>", lambda _: self.poner(self.parte))

    def poner(self, parte: float) -> None:
        self.parte = parte
        self.coords(self.tramo, 0, 0, self.winfo_width() * parte, 5)


class Pantalla(Canvas):
    """Enseña una imagen del video con un subtítulo encima. Sin imagen, la carta con la que empezaban los rollos de cine."""

    def __init__(self, padre, alto: int, **opciones):
        super().__init__(padre, height=alto, background="#000000", highlightthickness=0, borderwidth=0, **opciones)
        self.imagen, self.texto, self.color, self.hora, self.invitacion = None, "", LUZ, "", None
        self.bind("<Configure>", lambda _: self.pintar())

    def proyectar(self, imagen: bytes | None = None, texto: str | None = None, color: str = LUZ, hora: str = "") -> None:
        """Cambia lo que se ve. Con None, esa parte se queda como estaba; una imagen vacía deja la pantalla sin imagen."""
        if imagen is not None:
            try:
                self.imagen = PhotoImage(master=self, data=imagen, format="png") if imagen else None
            except TclError:
                self.imagen = None
            self.hora = hora
        if texto is not None:
            self.texto, self.color = texto, color
        self.pintar()

    def pintar(self) -> None:
        self.delete("all")
        ancho, alto = self.winfo_width(), self.winfo_height()
        x, y, pie = ancho / 2, alto / 2, alto - 18
        if self.imagen:
            self.create_image(ancho // 2, alto // 2, image=self.imagen)
            pie = min(pie, y + self.imagen.height() / 2 - 14)   # el subtítulo va sobre la imagen, no en el negro
        else:
            r = min(ancho, alto) * 0.3
            self.create_line(0, y, ancho, y, fill=BUTACA)
            self.create_line(x, 0, x, alto, fill=BUTACA)
            for radio in (r, r * 0.86):
                self.create_oval(x - radio, y - radio, x + radio, y + radio, outline=REALCE, width=2)
        if self.invitacion:
            self.create_window(x, y, window=self.invitacion)
        self._escribir(x, pie, self.texto, self.color, "Subtitulo", "s", 3, width=ancho * 0.84, justify="center")
        self._escribir(ancho - 16, 14, self.hora, LUZ, "Menor", "ne", 1)

    def _escribir(self, x, y, texto, color, letra, ancla, borde, **opciones):
        if not texto:
            return
        for i in range(-borde, borde + 1):   # contorno negro: se lee sobre cualquier imagen
            for j in range(-borde, borde + 1):
                if (i or j) and hypot(i, j) <= borde + 0.3:
                    self.create_text(x + i, y + j, text=texto, fill="#000000", font=letra, anchor=ancla, **opciones)
        self.create_text(x, y, text=texto, fill=color, font=letra, anchor=ancla, **opciones)
