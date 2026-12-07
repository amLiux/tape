# tape — SPEC v1

Tape deck TUI para capturar ideas de guitarra sin abrir un DAW.

- **Nombre:** `tape`
- **Stack:** Python 3.11+ + Textual
- **Plataformas:** Linux, macOS, Windows
- **Audio:** `sounddevice` (PortAudio) + `soundfile` + `numpy`
- **Almacenamiento:** configurable, default `~/Music/tape`

---

## 1. Objetivo

Abrir una terminal, ver las canciones y takes, reproducir, y grabar una idea nueva en menos de cinco segundos. Nada de proyectos, pistas, plugins ni mezcla.

### No-goals v1

- Edición, trim, normalize, fade.
- Mezcla y render (el export/import de bundles `.zip` sí está en v1).
- Metrónomo, count-in.
- Jam / loop sobre otro take.
- Tags, búsqueda avanzada, nube.
- Waveform editable o zoom.

Estos van a v2, pero la arquitectura los deja preparados.

---

## 2. Reglas del dominio

1. **Los takes son inmutables.** Nunca se sobrescribe un take ni se graba encima. `r` siempre crea el siguiente.
2. **IDs cronológicos.** `take-001`, `take-002`… 3 dígitos, nunca se renumeran. El próximo es `max(existente) + 1`: si existen `001`, `002`, `003` y se borra `002`, los que quedan siguen siendo `001` y `003`, y el próximo es `004`.
3. **Canción = slug + título.** El slug es la carpeta (`obelisco`); el título es lo que se ve (`Obelisco`). El slug nunca cambia.
4. **Take = ID + archivo + metadata.** `take-001.wav` y `take-001.json`. El nombre de archivo nunca cambia.
5. **`n` no renombra archivos.** En un take edita `label` en el JSON; en una canción edita `title` en `song.json`.
6. **Formato fijo:** 44.1 kHz / 24-bit / estéreo. Override solo en `config.toml`.
7. **Borrado contextual.** Sobre un take borra ese take; sobre una canción borra la carpeta completa. Ambos piden confirmación.

---

## 3. User stories

| ID | Historia |
|---|---|
| US-01 | Como guitarrista quiero ver mis canciones y takes al abrir `tape`. |
| US-02 | Quiero reproducir y detener un take con Enter. |
| US-03 | Quiero saltar ±5 s y ±30 s dentro de un take. |
| US-04 | Quiero grabar un take nuevo con `r`, sin riesgo de pisar uno existente. |
| US-05 | Quiero ver el nivel en vivo y un indicador de clipping mientras grabo. |
| US-06 | Quiero cancelar una grabación con `esc` y que no quede basura. |
| US-07 | Quiero analizar un take para ver peak y mean. |
| US-08 | Quiero ponerle una etiqueta a un take y un título a una canción. |
| US-09 | Quiero borrar un take o una canción con confirmación. |
| US-10 | Quiero elegir la interfaz de audio desde `c` y ver si está conectada. |
| US-11 | Quiero filtrar la lista con `s`. |
| US-12 | Quiero que si se desconecta la interfaz se guarde lo grabado y se muestre un error. |

---

## 4. Criterios de aceptación

### Biblioteca

- **Given** una carpeta con canciones y takes, **when** abre la app, **then** el árbol muestra cada canción y sus takes con nombre y duración.
- **Given** una canción seleccionada, **when** se mueve el cursor, **then** el panel derecho muestra su detalle.
- **Given** un take sonando, **when** se cambia la selección, **then** la reproducción se detiene.
- **Given** un take seleccionado, **when** presiona Enter, **then** reproduce; Enter de nuevo detiene.
- **Given** un take reproduciendo, **when** presiona `←`/`→`, **then** salta ±5 s; con Shift, ±30 s.
- **Given** un take termina, **then** el playhead vuelve a 0.

### Grabación

- **Given** una canción seleccionada, **when** presiona `r`, **then** se abre el modal con esa canción preseleccionada y el próximo ID.
- **Given** el modal, **when** confirma, **then** se abre la pantalla de grabación y empieza a capturar.
- **Given** una grabación en curso, **when** presiona espacio, **then** detiene, analiza, guarda WAV + JSON y vuelve a la biblioteca con el take nuevo seleccionado.
- **Given** una grabación de más de 5 s, **when** presiona `esc`, **then** pide confirmación para descartar.
- **Given** una grabación de menos de 5 s, **when** presiona `esc`, **then** descarta sin confirmar.
- **Given** una grabación descartada, **then** no queda `.wav` ni `.json`.
- **Given** un take existente `take-001`, **when** graba otro, **then** crea `take-002`; nunca sobrescribe.
- **Given** los takes `001` y `003`, **when** graba otro, **then** crea `take-004`; no renumera los existentes.
- **Given** un pico mayor a −1 dB, **then** el medidor se muestra en rojo.
- **Given** desconexión del dispositivo, **then** guarda lo capturado y muestra `device_disconnected`.

### Configuración

- **Given** la app, **when** presiona `c`, **then** se abre el modal de interfaces de audio.
- **Given** una interfaz elegida, **then** se guarda en `config.toml` y el punto de estado cambia a verde si está presente.

### Datos

- **Given** `song.json`, **then** contiene `schema`, `slug`, `title`, `created`, `notes`.
- **Given** `take-001.json`, **then** contiene `schema`, `id`, `label`, `file`, `created`, `duration`, `samplerate`, `channels`, `bit_depth`, `peak_db`, `mean_db`, `device`, `loop_of`, `offset_ms`, `error`.
- **Given** un `.tmp` huérfano, **when** arranca la app, **then** se limpia.
- **Given** el borrado, **then** los archivos van a la papelera si es posible; si no, se eliminan.

---

## 5. UX y keymap

```
┌ tape ──────────────────────────┬──────────────────────────────┐
│ ● BlackBox                     │ Obelisco / take-002          │
│ ───────────────────────────────│ 0:42 · -6.1 dB               │
│ ▾ Obelisco                     │                              │
│    take-002               0:42 │ ▁▃▅▇▅▃▁▂▄▆▄▂▁▃▅▇▅▃▁        │
│    take-001               1:10 │            ▲                 │
│ ▸ Miedo y Hambre               │                              │
│ ▸ Óxido                        │ ▶ 00:12 / 00:42              │
│ ▸ Tronos                       │ ████████░░░░░░░░░░░░░░░░     │
└────────────────────────────────┴──────────────────────────────┘
```

| Tecla | Acción |
|---|---|
| `↑` `↓` | mover selección |
| `Enter` | play / stop |
| `←` `→` | seek ±5 s |
| `Shift+←` `Shift+→` | seek ±30 s |
| `r` | grabar |
| `a` | analizar |
| `n` | etiqueta (take) / título (canción) |
| `d` | borrar (con confirmación) |
| `o` | abrir carpeta |
| `c` | configuración de audio |
| `s` | filtro |
| `q` | salir |
| `esc` | cerrar modal / descartar grabación |

### Pantalla de grabación

```
┌ tape · grabando ──────────────────────────────────┐
│ ● REC   Obelisco / take-003            00:42      │
│                                                   │
│ ▁▃▅▇▅▃▁▂▄▆▄▂▁▃▅▇▅▃▁▂▄▆▄▂▁▃▅▇▅▃▁▂▄▆▄▂▁▃▅▇▅▃▁        │
│ nivel -6.1 dB                                     │
│                                                   │
│ space detener y guardar   esc cancelar            │
└───────────────────────────────────────────────────┘
```

---

## 6. Modelo de datos

### Config (`platformdirs`, ej. `~/.config/tape/config.toml`)

```toml
[audio]
device = "BlackBox"
backend = "real"
samplerate = 44100
channels = 2
bit_depth = 24

[storage]
dir = "~/Music/tape"

[recording]
max_seconds = 0
```

Overrides por entorno: `TAPE_DIR`, `TAPE_DEVICE`, `TAPE_AUDIO=fake`.

### Song (`takes/<slug>/song.json`)

```json
{
  "schema": 1,
  "slug": "obelisco",
  "title": "Obelisco",
  "created": "2026-12-03T00:00:00-06:00",
  "notes": ""
}
```

### Take (`takes/<slug>/take-001.json`)

```json
{
  "schema": 1,
  "id": "take-001",
  "label": "",
  "file": "take-001.wav",
  "created": "2026-12-03T00:42:13-06:00",
  "duration": 42.3,
  "samplerate": 44100,
  "channels": 2,
  "bit_depth": 24,
  "peak_db": -6.1,
  "mean_db": -22.2,
  "device": "BlackBox",
  "loop_of": null,
  "offset_ms": 0,
  "error": null
}
```

`loop_of` y `offset_ms` existen desde v1 aunque Jam sea v2.

### Layout en disco

```
~/Music/tape/
└─ takes/
   └─ obelisco/
      ├─ song.json
      ├─ take-001.wav
      ├─ take-001.json
      └─ take-002.wav
```

---

## 7. Pipeline de audio

- **Grabar:** `sounddevice.InputStream` → chunks float32 en memoria → al detener, `soundfile.write` a `take-NNN.tmp.wav` → rename atómico a `take-NNN.wav` → escribir JSON.
- **Nivel en vivo:** RMS por bloque del callback → dBFS.
- **Analizar:** leer WAV con `soundfile`, calcular peak y RMS con `numpy`. Sin `ffmpeg`.
- **Reproducir:** cargar WAV en memoria, `sounddevice.OutputStream`, cursor de frames, seek y stop.
- **Interfaz:** `Engine` compone `Player` y `Recorder` separados desde v1 para habilitar duplex/Jam en v2.
- **Desconexión:** si el stream falla, se cierra, se escribe lo capturado y el take se marca con `error: "device_disconnected"`.

---

## 8. Plan de tests

### Unit

- `slugify` con acentos, espacios y símbolos.
- `next_take_id` con huecos y sin takes.
- `format_duration`.
- Serialización `Song`/`Take` contra golden JSON.
- Config: defaults, override por env, round-trip TOML.
- Filtro case-insensitive.

### Integration (backend falso)

- `TAPE_AUDIO=fake` genera una fuente sintética.
- Grabar 1 s → WAV existe, duración ≈ 1 s, JSON correcto.
- Analizar → peak/mean dentro de rango.
- Borrar take → archivos fuera.
- Borrar canción → carpeta fuera.
- Etiqueta → JSON cambia, filename no.
- Play/seek con player falso → posición correcta.
- `.tmp` huérfano se limpia.

### TUI (Textual Pilot)

- Arranca y renderiza canciones/takes.
- `r` → modal → Enter → recording → espacio → take nuevo seleccionado.
- `esc` en recording → no crea take.
- `d` en take / canción → confirmación → borra.
- `s` → filtro aplica.
- `n` → etiqueta/título actualizado.
- `c` → config abre y persiste.

### Golden files

`tests/golden/song.json`, `tests/golden/take-001.json`.

---

## 9. Backlog

### v2

- **Jam mode:** loopear un take y grabar otro encima (usa `loop_of` + `offset_ms`).
- Metrónomo y count-in.
- Tags y búsqueda.
- Zoom de waveform.
- Mezcla y render.
