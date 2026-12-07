# tape

Tape deck TUI para capturar ideas de guitarra sin abrir un DAW.

Canciones → takes inmutables. Grabás con `r`, reproducís con Enter, y nunca pisás una toma existente.

## Instalar

```bash
cd ~/dev/tape
uv sync
```

Para correr los tests hace falta el extra de desarrollo:

```bash
uv sync --extra dev
```

## Correr

```bash
uv run tape
```

Con storage aislado (útil para probar sin mezclar takes reales):

```bash
TAPE_DIR=/tmp/tape-qa uv run tape
```

Sin hardware (backend sintético, útil para demos y tests):

```bash
TAPE_AUDIO=fake uv run tape
```

## Teclas

| Tecla | Acción |
|---|---|
| `↑` `↓` | mover selección |
| `Enter` | play / stop |
| `←` `→` | seek ±5 s |
| `Shift+←` `Shift+→` | seek ±30 s |
| `r` | grabar |
| `a` | analizar (peak / mean) |
| `n` | etiqueta del take / título de la canción |
| `d` | borrar (con confirmación) |
| `o` | abrir carpeta |
| `e` | exportar canción (o el take seleccionado) a un `.zip` |
| `i` | abrir selector de archivos e importar un `.zip` |
| `c` | elegir interfaz de audio |
| `s` | filtro |
| `1` `2` … `9` | marcar/mover un punto en el playhead del take |
| `0` | borrar todos los puntos del take |
| `f` | abrir regiones (pares de puntos) y loopear |
| `q` | salir |
| `esc` | cerrar modal / limpiar filtro / descartar grabación |

En el modal de regiones: `↑` `↓` eligen, `enter` reproduce en loop esa
región, `n` le pone nombre (ej. «Intro») y `esc` cierra. Los nombres se
guardan por take y aparecen como `Intro (1→2)`. `enter` en la biblioteca
detiene el loop.

En la pantalla de grabación:

| Tecla | Acción |
|---|---|
| `space` | detener y guardar |
| `esc` | descartar (pide confirmación si ya hay más de 5 s) |
| `m` | prender / apagar el click |
| `[` `]` | bajar / subir 1 BPM |

## Grabar

`r` abre el formulario de nueva grabación:

- **Canción**: elegí una existente o `＋ Nueva canción` y escribí el título.
- **Etiqueta**: opcional (`riff doom`, `intro`, …).
- **Click**: opcional. Si lo marcás, aparecen **BPM** (negra), **compás**
  (`4/4`, `3/4`, `2/4`, `6/8`, `4/8`, `12/8`) y **count-in** (`0` a `3` compases).
- **Count-in**: con el click activo, el click suena uno o más compases antes de
  arrancar la grabación. La entrada no se graba.

La elección de click, BPM, compás y count-in se guarda como default para la
próxima. El click sale por la interfaz de audio y **no se graba en el take**.

Si no hay interfaz disponible, `r` aparece deshabilitado (gris) en el footer y
el estado avisa cómo configurarla con `c`.

## Compartir canciones y takes

`e` exporta a un `.zip` la canción completa (si está seleccionada) o solo el
take seleccionado. `i` abre un selector de archivos (empieza en la última
carpeta usada, `~/Downloads` o `exports/`) y fusiona los takes en la canción
que tenga el mismo slug; si no existe, la crea. En el selector: `↑↓` para
moverse, `enter` para abrir una carpeta o importar el `.zip`, `esc` para
cerrar.

El bundle contiene `manifest.json`, `song.json` y `takes/take-NNN.{wav,json}`,
así que se puede inspeccionar o descomprimir sin tape. Los nombres de regiones,
puntos, etiquetas y metadatos viajan con cada take.

- Si un take importado ya existe (mismo audio), se omite: reimportar el mismo
  bundle no duplica nada.
- Si el ID está ocupado por otro audio, el take se renumera al siguiente libre
  y los `loop_of` internos se remapean.
- El audio no se comprime (el WAV ya viene comprimido como PCM) y no hay
  servidor ni bucket: el `.zip` es el transporte.

## Storage

Default `~/Music/tape`:

```
~/Music/tape/
└─ takes/
   └─ obelisco/
      ├─ song.json
      ├─ take-001.wav
      ├─ take-001.json
      └─ take-002.wav
```

- Los takes son inmutables: `r` siempre crea el siguiente ID.
- `take-001`, `take-002`… nunca se renumeran.
- Borrar `002` deja `001, 003`; el próximo es `004`.
- El slug de la canción y los nombres de archivo nunca cambian.
- Cada take guarda duración, samplerate, canales, bit depth, peak/mean dB,
  dispositivo, sus puntos (`flags`, hasta 9 por take) y los nombres de
  regiones (`regions`, ej. `"1→2": "Intro"`).
- Los archivos `.tmp.wav` huérfanos de grabaciones interrumpidas se limpian al arrancar.

## Config

`~/.config/tape/config.toml` (Linux), o el equivalente de `platformdirs` en macOS/Windows.

```toml
[audio]
device = "BlackBox"      # match por substring; vacío = default del sistema
backend = "real"         # "fake" para tests/demo
samplerate = 44100
channels = 2
bit_depth = 24

[storage]
dir = "~/Music/tape"

[recording]
max_seconds = 0          # 0 = sin límite

[ui]
theme = "textual-dark"   # se puede cambiar con Ctrl+P → Change theme

[metronome]
enabled = false          # arrancar el click automáticamente al grabar
bpm = 120.0              # negra
beats = 4                # numerador
beat_unit = 4            # denominador (4 = negra, 8 = corchea)
count_in = 1             # compases de entrada (solo con click activo)
```

Notas:

- El playback usa la misma interfaz que grabás cuando tiene salida; si no, el
  dispositivo por defecto del sistema.
- El BPM del click es siempre la negra. En `4/8` a 90 BPM el click suena cada
  corchea (0.333 s) y acentúa cada 4.
- El tema de Textual se persiste en `[ui] theme`.
- El count-in solo aplica cuando el click está activo; la entrada nunca entra
  en el WAV.

Overrides por entorno:

- `TAPE_DIR`
- `TAPE_DEVICE`
- `TAPE_AUDIO=fake`
- `TAPE_CONFIG`

## Tests

```bash
uv run pytest
```

Cubren modelos, storage, config, audio falso, análisis, metrónomo y la TUI con
`Textual Pilot` (grabar, cancelar, borrar, filtrar, renombrar, configurar,
alta de canción, click y errores de dispositivo).

## Estado

v1: biblioteca, playback con seek y loop por regiones, puntos (1–9) por take,
grabación con nivel en vivo, análisis, etiquetas, borrado, configuración de
interfaz, filtro, alta de canciones desde el formulario, metrónomo con
BPM/compás y count-in, tema persistente, playback por la interfaz, nombres de
regiones y export/import de canciones y takes en `.zip`.

v2: overdub (grabar encima de una región en loop), tags, zoom de waveform.

Ver [`SPEC.md`](SPEC.md) para user stories, criterios de aceptación y modelo de datos.
