# Traductor de videos grandes al español

Programa para traducir al español películas y videos de cualquier tamaño (4 GB, 20 GB...) sin subirlos a internet. Funciona en Mac y Windows.

El video se lee directo del disco. A Claude solo le llega el texto de los diálogos, que pesa menos de 1 MB.

![La ventana: la pantalla enseña la película y habla con subtítulos, en amarillo lo que dice el programa y en blanco lo que se oye](docs/ventana.png)

## Qué hace

- **Saca el texto** de los subtítulos que ya traiga el video o, si no trae, escuchando el audio en tu propia computadora.
- **Lo traduce con Claude**, desde tu chat o de forma automática con una clave de la API.
- **Crea los subtítulos** en español (`.srt`) y, si quieres, un video nuevo con los subtítulos dentro o con una voz en español encima. El original nunca se modifica.
- **Guarda solo el audio** de un video en MP3, M4A o WAV.

Se puede pausar, cerrar y seguir otro día.

## Cómo usarlo

1. Descarga el proyecto: botón verde **Code** y luego **Download ZIP**. Extráelo en una carpeta tuya.
2. Ábrelo:
   - **Mac:** doble clic en `Iniciar en Mac o Linux.command`.
   - **Windows:** doble clic en `Iniciar en Windows.bat`.
3. Pulsa **Elegir un video** y luego **Empezar**.

La primera vez descarga lo que necesita (unos 5 GB libres). En Mac, todo queda dentro de la carpeta del programa: si la borras, no queda nada en la computadora. La guía completa, con los avisos de seguridad de Mac y Windows, está en [LEEME.txt](LEEME.txt).

## Qué tan preciso es

Medido con audio en inglés que no se usó para ajustar el programa:

| | Palabras distintas a las correctas |
|---|---|
| Programas de TV, audio limpio (24 min) | 3,7 % |
| Programas de TV, con música y ruido de fondo (24 min) | 3,8 % |
| *Suddenly* (1954), película completa con sonido de la época (77 min) | 9,8 % |
| La misma película, escribiendo antes los nombres de los personajes | 9,1 % |

En la película, parte de las diferencias son formas de escribir lo mismo («okay» por «OK»), no errores de oído.

En un Mac con chip Apple escucha cada parte tres veces y se queda con lo que diga la mayoría: una película de 2 horas tarda unos 16 minutos en un M6. Sin gráfica compatible escucha una sola vez y puede tardar horas.

No funciona con películas protegidas (Netflix, Prime Video, Blu-ray sin copiar...).

## Para quien quiera cambiarlo

- `motor.py`: todo el trabajo (ffmpeg, escucha, traducción, voz).
- `app.py`: la ventana y sus pasos.
- `aspecto.py`: colores, controles y la pantalla con subtítulos.
- `pruebas/`: comprobaciones automáticas. Cada archivo explica cómo se usa en su primera línea.
- `herramientas/empaquetar.py`: arma el ZIP para compartir.
