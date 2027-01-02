# Traductor de videos grandes al español

Programa para traducir al español películas y videos de cualquier tamaño (4 GB, 20 GB...) sin subirlos a internet. Funciona en Mac y Windows.

El video se lee directo del disco. A Claude solo le llega el texto de los diálogos, que pesa menos de 1 MB.

![La ventana: la pantalla enseña la película y habla con subtítulos, en amarillo lo que dice el programa y en blanco lo que se oye](docs/ventana.png)

## Qué hace

- **Saca el texto** de los subtítulos que ya traiga el video o, si no trae, escuchando el audio en tu propia computadora.
- **Lo traduce con Claude**, desde tu chat o de forma automática con una clave de la API.
- **Crea los subtítulos** en español (`.srt`) y, si quieres, un video nuevo con los subtítulos dentro o con una voz en español encima. El original nunca se modifica.
- **Pega un `.srt` que ya tengas** a una película: crea una copia, sin perder calidad, con esos subtítulos dentro, que se encienden y se apagan desde el reproductor. No escucha ni traduce nada.
- **Guarda solo el audio** de un video en MP3, M4A o WAV.

Se puede pausar, cerrar y seguir otro día.

## Cómo usarlo

1. Descarga el proyecto: botón verde **Code** y luego **Download ZIP**. Extráelo en una carpeta tuya.
2. Ábrelo:
   - **Mac:** doble clic en `Iniciar en Mac o Linux.command`.
   - **Windows:** doble clic en `Iniciar en Windows.bat`.
3. Pulsa **Elegir un video** y luego **Empezar**.

La primera vez descarga lo que necesita (deja unos 6 GB libres). En Mac, todo queda dentro de la carpeta del programa: si la borras, no queda nada en la computadora. La guía completa, con los avisos de seguridad de Mac y Windows, está en [LEEME.txt](LEEME.txt).

## Qué tan preciso es

En un Mac con chip Apple escuchan dos modelos distintos, que se equivocan en sitios distintos: cuatro veces Cohere Transcribe 2, el que mejor oye con ruido, eco o voces lejanas, y una vez TheWhisper. Entre las cinco se vota palabra por palabra, y cuenta más la que cada escucha oyó con más seguridad. Una película de 2 horas tarda unos 8 minutos en un M6.

Palabras equivocadas de cada 100, medidas con grabaciones que no se usaron para ajustar el programa:

| | Antes | Ahora |
|---|---|---|
| Inglés con ruido, eco, cortes, distorsión, tapado o de lejos (8 tipos de audio malo) | 7.9 | 3.3 |
| Chino, los mismos 8 tipos | 15.1 | 3.9 |
| Cena con cuatro personas hablando a la vez, con el micrófono lejos | 47.5 | 36.9 |
| Tres películas de 1932 a 1955 | 7.9 | 6.8 |
| Programas de TV | 4.5 | 3.6 |
| Otros 13 idiomas, audio limpio | 8.8 | 4.7 |
| Otros 13 idiomas, audio estropeado a propósito | 76.6 | 30.4 |
| **Todo junto, 45 725 palabras** | **22.1** | **11.4** |

«Antes» es la versión anterior de este programa, con un solo modelo escuchando tres veces. En las películas, parte de las diferencias son subtítulos que resumen lo que se dice, no errores de oído. En chino y japonés se cuentan letras. En 23 minutos de música, ruidos y silencios no inventó ni una palabra.

Escribir antes los nombres de los personajes ayuda a que salgan bien escritos. Las líneas en las que las escuchas no se pusieron de acuerdo llegan a Claude marcadas, con lo que entendió cada una, para que decida por el contexto.

Cohere sabe alemán, árabe, chino, coreano, español, francés, griego, inglés, italiano, japonés, neerlandés, polaco, portugués y vietnamita, y necesita macOS 14 o posterior. En los demás idiomas, y con una tarjeta NVIDIA, escucha tres veces solo TheWhisper. Sin gráfica compatible escucha una sola vez y puede tardar horas.

No funciona con películas protegidas (Netflix, Prime Video, Blu-ray sin copiar...).

## Para quien quiera cambiarlo

- `motor.py`: todo el trabajo (ffmpeg, escucha, traducción, voz).
- `app.py`: la ventana y sus pasos.
- `aspecto.py`: colores, controles y la pantalla con subtítulos.
- `cohere.py`: el modelo Cohere Transcribe 2 en la gráfica de los Mac con chip Apple.
- `convertir.py`: prepara TheWhisper la primera vez.
- `pruebas/`: comprobaciones automáticas. Cada archivo explica cómo se usa en su primera línea. En `pruebas/banco/` está lo que mide la precisión.
- `herramientas/empaquetar.py`: arma el ZIP para compartir.

Los modelos y el código adaptado de otros proyectos, con sus licencias, están en [LICENCIAS.txt](LICENCIAS.txt).
