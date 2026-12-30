# El DJ que mezcla

**Fecha:** 30 de diciembre de 2026
**Pedido de Luciano:** *«un DJ que sea capaz de mezclar canciones, generar cortes y cosas así,
tomando las canciones que uno le pida […] ir cortando partes para llegar al tema y esto
decidiendo de la forma que le parezca como hacerlo»*. El modo de YouTube no era la idea.

## Qué hace

Recibe una carpeta de archivos y devuelve una mezcla en mp3, con un `.txt` que cuenta qué hizo y
por qué.

1. **Entiende cada tema:** tempo, tonalidad, y dónde están sus frases de 8 compases. Mide cuánto
   grave, melodía y batería tiene cada una, y cuáles se repiten. La más fuerte que vuelve es el
   «momento fuerte».
2. **Decide:** en qué orden van, qué pedazos de cada uno pasa y cómo entra el siguiente.
3. **Mezcla el audio** y **revisa el resultado** antes de entregarlo.

| Recurso | Cuándo lo usa |
|---|---|
| Mezcla larga, con cambio de bajos | mismo tempo (hasta 6,5 % de diferencia) y notas compatibles |
| Loop del que se va | mismo tempo, cuando conviene vaciar al que sale |
| Turnarse de a dos compases | mismo tempo, aunque las notas no se lleven |
| Repetir cada vez más corto y caer en el estribillo | casi siempre: no necesita ni tempo ni notas |
| Eco | saltos grandes de tempo |
| Frenar el disco | saltos muy grandes |

No repite el mismo recurso dos veces seguidas, y corta siempre en el borde de una frase.

## De dónde sale la música

De archivos. **No baja nada de Spotify ni de YouTube:** los dos lo prohíben. La muestra usa 15
temas con licencia libre de archive.org.

## Lo que enseñó la música real

- **El detector se pierde sin batería.** Decía que un tema hecho en computadora variaba 62 % de
  tempo. Ahora se busca una sola grilla fija para todo el tema (`pulso.grilla_fija`).
- **Lo que el oído alinea es el ataque del bombo, no su cuerpo.** El grave llega hasta 34 ms más
  tarde, distinto en cada tema. Centrar por los graves desalineaba.
- **El estirado «de alta calidad» corre los golpes** hasta 36 ms en 20 segundos. El otro modo es
  exacto.

## Cómo se comprobó

Con números: el detector de pulsos, que no participó de la mezcla, oyó el pulso limpio en 13 de
los 14 pases de la muestra; en el otro el que se corre es el detector. **Nadie la escuchó
todavía:** si el criterio es bueno lo dice Luciano.

## Lo que falta

- No distingue la voz: puede encimar dos cantantes. Separar voz y batería lo resolvería y además
  permitiría poner la voz de un tema sobre la base de otro.
- Temas tocados en vivo, sin tempo fijo, quedan afuera.
- No hay pantalla: se usa con el acceso directo «Mezclar» o por comando.
