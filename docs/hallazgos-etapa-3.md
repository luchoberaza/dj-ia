# Hallazgos de la etapa 3: el analizador de biblioteca

**Fecha:** 29 de diciembre de 2026
**Alcance:** lo que la construcción reveló y lo que se apartó del diseño.

> **Todo lo de acá se midió con temas generados por código**, no con música real. Sirve
> para saber que el analizador mide lo que dice medir. No dice cómo le va con una cumbia
> grabada en 1998.

## Lo medido

24 temas generados: los 10 géneros, distintas tonalidades, y cuatro casos difíciles a
propósito (dos con el tempo que respira mucho o es una banda en vivo, uno que respira
poco, uno que termina de golpe).

| Qué | Resultado |
|---|---|
| Tempo, en los 20 temas normales | error máximo de 0,08 BPM |
| Tonalidad compatible | 24 de 24 (exacta en 19; en las otras 5 da la relativa) |
| Entrada y salida de mezcla | a menos de 40 ms, salvo los dos que quedaron marcados como dudosos |
| Casos difíciles | los 4 quedan para entrar por corte, no por costura |
| Tiempo por tema | 21 s para uno de 3 min 34 s, sin placa de video: mil temas, unas 6 horas |

## H7: Essentia y madmom quedaron afuera

El diseño los pedía. La última versión de Essentia no trae paquete para Windows, y madmom
no se actualiza desde 2018. Los reemplazan **Beat This!** (pulso y compás; mismo grupo que
hizo madmom, licencia MIT) y **librosa** (tonalidad y descriptores).

librosa también sabe medir tempo y se probó: leía 129 BPM donde había 98, porque confunde
el 3-3-2 del reggaetón con el pulso. Para este catálogo no sirve.

## H8: el desacuerdo entre dos modelos es la mejor señal de confianza

En un cuarteto a 136 BPM el modelo grande corrió el pulso medio tiempo. El BPM daba
perfecto y la mezcla habría sonado cruzada. Se corre también el modelo chico y, cuando no
coinciden, el tema no se costura. El BPM solo no alcanza para detectar ese error.

## H9: tres errores de tonalidad que daban un número creíble

1. **El bombo y el bajo tapaban las notas.** Con el espectro completo acertaba menos de la
   mitad. Se mira de do3 para arriba, con la percusión filtrada.
2. **La afinación se estimaba en tercios de semitono.** Un tema corrido 20 centésimas
   caía en la tonalidad de al lado, con confianza alta. El banco no lo mostraba porque
   todo estaba perfectamente afinado: apareció al probar grabaciones desafinadas.
3. **El perfil importa.** Con el de Temperley quedaba algún error con confianza alta. Con
   el de Albrecht y Shanahan, ninguno en 72 temas.

## H10: el género de la carpeta le gana al del tag

El género es el dato que más pesa en el motor y el análisis no lo mide. Sale de la carpeta,
después del tag, y si no está en el vocabulario **no se adivina**: el tema no se programa y
encabeza la cola de revisión.

## Decisiones que conviene conocer

- **Un tema se identifica por su sonido**, no por su archivo. Moverlo, renombrarlo o
  corregirle los tags no pierde las correcciones hechas a mano.
- **Sin un primer tiempo claro, el tema no se costura**, aunque el tempo sea exacto: no hay
  con qué alinear la frase.
- **Terminar de golpe no es una duda.** El tema entra por corte y no va a revisión.
- **Cambiar el tempo a mano invalida la grilla de pulsos**: el tema pasa a corte.

## Lo que falta, y necesita música real

- **Calibrar la energía.** La escala de 1 a 10 es una fórmula provisoria. En los temas
  generados da entre 3,9 y 7,5, y el pico de la política pide 9.
- **Ajustar los umbrales** de confianza, de variación de tempo y de tonalidad.
- **Los rangos de tempo por género** siguen saliendo de tablas.

## Lo que quedó afuera de esta etapa

- **Identificar temas por huella acústica** (AcoustID, MusicBrainz, Deezer): necesita una
  clave y consultar afuera. Hoy el ISRC sale del tag, si está.
- **La misma canción en dos versiones** (mp3 y wav, o radio y extended) cuenta como dos
  temas y el motor las puede poner seguidas. Solo se detecta el audio idéntico.
- **Pantalla de revisión:** la cola se maneja por comandos, y falta poder escuchar el tema.
