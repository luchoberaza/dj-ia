# Motor de programación musical

Programa la música de una noche de baile sin romper el ambiente: mantiene coherencia de
tempo, tonalidad, género y energía, e incorpora lo que el público vota **sin que el voto
rompa la noche**.

> El problema que resuelve, en las palabras que lo originaron: *"la mayoría te pone
> buenos temas pero de la nada te cambia completamente de género sin ningún corte, y eso
> te mata el ambiente"*.
>
> No es la selección de temas. Es la **programación del set**. Y eso es lógica y datos,
> que es justo donde el software le gana al DJ promedio.

Diseño completo: [`docs/superpowers/specs/2026-08-17-dj-ia-diseno.md`](docs/superpowers/specs/2026-08-17-dj-ia-diseno.md)
Hallazgos de la implementación: [etapa 1](docs/hallazgos-etapa-1.md) ·
[etapa 3](docs/hallazgos-etapa-3.md)

## Estado

Construidas las **etapas 1 a 3**. La 1 es el núcleo de decisión y sus tests de
propiedad: es la pieza que decide si el proyecto sirve, y se valida **en seco** — sin audio, sin reproductor,
sin nube.

| Etapa | Estado |
|---|---|
| 1. Núcleo de decisión + invariantes | ✅ construido |
| 2. Destilador de corpus + auditoría de configuración | ✅ construido — **falta el corpus real** (ver abajo) |
| 3. Analizador de biblioteca (Beat This! + librosa) | ✅ construido — **falta ajustarlo con música real** (ver abajo) |
| 4. Auditoría de sets generados sobre catálogo real | pendiente (necesita música real) |
| 5. Nube + votación | pendiente |
| 6. Agente reproductor y costura | pendiente |
| 7. Modo degradado y observabilidad | pendiente |

**La etapa 2 está construida pero sin alimentar.** La maquinaria que convierte sets
reales en reglas del motor funciona y está testeada; lo que falta es el corpus, y está
bloqueado por el riesgo **R2** (términos de servicio de las fuentes). Ver
[`docs/formato-corpus.md`](docs/formato-corpus.md). El archivo de ejemplo que viene en
`datos/` es sintético y lo generó el propio motor: **sirve para demostrar el formato y
nada más** — calibrar con él sería circular.

**La etapa 3 se probó solo con temas generados por código.** Acierta el tempo, la
tonalidad y los puntos de mezcla porque la batería es limpia y no canta nadie: es una
condición necesaria, no una prueba de que ande con música de verdad. La escala de
energía, en particular, está sin calibrar. Ver
[`docs/hallazgos-etapa-3.md`](docs/hallazgos-etapa-3.md).

El núcleo es una **librería pura**: sin audio, sin red, sin base de datos. El analizador
vive aparte, en `dj/analisis/`, y el núcleo no lo importa nunca. Corre
igual en la nube y en el agente del local, que es lo que hace trivial el modo sin
internet.

## Probarlo

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"

# generar una noche de 6 horas y auditarla
.venv/Scripts/python -m dj.cli --duracion 360

# lo mismo, pero con el público votando cumbia (el caso difícil: baja el tempo)
.venv/Scripts/python -m dj.cli --duracion 360 --votos cumbia --motivos

.venv/Scripts/python -m pytest
```

La salida marca cada transición: `≈≈` costura larga · `≈` costura corta · `|` corte en
break · `‖` corte con puente · `★` cedió al voto.

## Mezclar canciones

```bash
.venv/Scripts/python -m dj.cli_mezcla "D:/Musica" --salida mezcla.mp3
.venv/Scripts/python -m dj.cli_mezcla "D:/Musica" --pedir "mentiras, a-40" --segundos 40
```

Corta, repite, estira y encima las canciones de una carpeta, decidiendo solo cómo. Necesita el
extra `[analisis]`. Cómo decide y qué falta, en [`docs/mezcla.md`](docs/mezcla.md).

## Escucharlo: música de YouTube

```bash
.venv/Scripts/python -m dj.online.servidor
```

Abre una página donde el DJ pasa temas desde YouTube, sin descargar nada y sin pagar. Se le
pegan listas públicas, una por género. No necesita el extra `[analisis]`. Es para uso
personal y los temas no se enciman: qué se puede y qué no, en
[`docs/musica-online.md`](docs/musica-online.md).

## Analizar música

```bash
.venv/Scripts/pip install -e ".[analisis]"      # torch y librosa: pesan
.venv/Scripts/python -m dj.cli_biblioteca analizar "D:/Musica"
.venv/Scripts/python -m dj.cli_biblioteca revisar
.venv/Scripts/python -m dj.cli_biblioteca corregir 3f2a genero cumbia
.venv/Scripts/python -m dj.cli --biblioteca biblioteca.db --duracion 60
```

La música va en carpetas con el nombre del género (`cumbia/`, `cuarteto/`…); si no, el
género se lee del tag. **Un tema sin género no se programa**: queda primero en la cola de
revisión. La primera vez se descargan los modelos (90 MB) a `modelos/`. Se puede cortar y
volver a correr: sigue desde donde quedó, y lo corregido a mano no se pisa.

## Qué hace, medido

Curva de una noche de 6 horas sobre el catálogo sintético de 1200 temas:

| Fase | Objetivo | Logrado | Género dominante | Energía |
|---|---|---|---|---|
| apertura | 96 | **96.2** | cumbia | 4.4 |
| calentando | 104 | **104.1** | cumbia_420 | 7.2 |
| build | 116 | **116.1** | dembow | 8.2 |
| pico | 126 | **125.7** | tech_house | 9.1 |
| meseta | 124 | **123.2** | latin_house | 7.7 |
| cierre | 108 | **108.2** | pop_latino | 5.8 |

Con el público votando cumbia, la misma noche **se dobla sin romperse**: el pico sigue a
126 (la regla dura aguanta) pero migra a cuarteto en vez de tech house, la meseta baja a
113 —dentro del ±10% declarado— y el cierre vuelve a cumbia. El voto torció el rumbo; no
lo rompió.

## Cómo está armado

```
dominio.py       Pista, GrafoGeneros, PoliticaNoche, EstadoNoche, Atractor, Desglose
tempo.py         distancia de tempo módulo octava (95 y 190 son el mismo pulso)
tonalidad.py     rueda Camelot y compatibilidad armónica
costos.py        cuánto cuesta una transición y de qué tipo es
deseabilidad.py  qué tan bueno es un tema ahora (votos, tendencia, histórico local)
restricciones.py las reglas duras: no son costo, son ley
planificador.py  beam search: busca la ruta, no el próximo tema
invariantes.py   nivel 0 de validación: audita PLANES — corre en tests Y en producción
corpus.py        sets reales: el formato de ingesta del nivel 1
destilacion.py   convierte sets reales en el grafo, la tolerancia y las curvas
auditoria.py     audita la CONFIGURACIÓN: trampas de tempo y profundidad por fase
aprendizaje.py   nivel 2: corregirse con lo que se mide, no con lo que se opina
catalogo_demo.py catálogo sintético de boliche argentino, reproducible
cli.py           generación en seco de una noche entera
cli_corpus.py    destilar un corpus · auditar catálogo y grafo
cli_biblioteca.py  analizar la música del local · revisar · corregir

mezcla/          el DJ que mezcla archivos: partes, decidir, sonido, armar, revisar
online/          música de YouTube: catálogo, noche en vivo, servidor local y página

analisis/        etapa 3, con dependencias pesadas y aislada del núcleo
  audio.py       leer cualquier formato; la huella que identifica al tema por su sonido
  pulso.py       tempo, grilla de pulsos, compás, octava y su confianza
  tono.py        tonalidad Camelot y su confianza
  forma.py       puntos de mezcla, sonoridad y energía
  generos.py     del género del tag al género del grafo
  analizador.py  el pipeline de un archivo; decide si se puede costurar
  biblioteca.py  SQLite: lo medido, lo corregido y la cola de revisión
  sintetico.py   temas generados con respuesta conocida, para probar todo lo anterior
```

Las dos ideas que sostienen todo:

**El voto es un destino, no una instrucción.** Si lo más votado está a 20 BPM y dos
géneros de distancia, el planificador devuelve la escalera de 4 temas que llega. Eso es
lo que convierte la votación de jukebox —que vacía pistas— en navegación.

**El salto de género sin puente es estructuralmente imposible.** No es que el motor
"trate de evitarlo": si no hay arista en el grafo, esa transición no existe como opción.

## Imitar no es lo mismo que medir

La distinción que ordena de dónde puede salir cada regla, y por qué el sistema funciona
aunque lo que suene alrededor sea mediocre:

|  | Qué es | Cuándo sirve |
|---|---|---|
| **Imitar** (nivel 1) | Copiar lo que se tocó | Solo si la fuente es buena. Con material mediocre, basura entra y basura sale |
| **Medir** (nivel 2) | Registrar qué pasó al tocarlo | **Siempre** — y un DJ malo enseña *más*, porque produce ejemplos negativos |

Para medir hacen falta **varianza y etiquetas**, no calidad. Por eso `aprendizaje.py`
tiene dos asimetrías deliberadas:

- **El motor se vuelve más conservador solo, nunca más aventurero.** Encarece y saca
  aristas; jamás las agrega. Sacar una porque la pista se vació es una medición; agregar
  una es una decisión de gusto, y le corresponde a una persona.
- **Nada se toca con pocas observaciones.** Una mala noche no descalifica a nadie.

Y que un local pase mala música *en promedio* no lo vuelve inservible: `mejores_tramos`
se queda con la cola, no con la media. El filtro es el resultado, no el criterio de
nadie.

## Las invariantes

`invariantes.py` audita cualquier plan sin que nadie opine nada:

- ninguna costura supera el 6% de diferencia de tempo (módulo octava)
- no se costura material que el análisis marcó como no costurable
- no hay saltos de género sin puente en el grafo
- no se repite artista consecutivo ni más de N por hora
- no se repite un tema dentro del cooldown
- el tempo nunca baja durante el pico
- el BPM promedio de cada fase cae dentro de su objetivo
- nada de la lista negra suena

Un tramo de **emergencia** puede sacrificar las tres del medio —el silencio es el único
fracaso inaceptable— pero nunca las que rompen el ambiente. Eso está codificado en
`TOLERADAS_EN_EMERGENCIA` y testeado.
