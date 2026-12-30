"""Música online: el DJ pasa temas desde YouTube, sin descargar nada y sin pagar.

La música suena en el reproductor oficial de YouTube, dentro de una página propia. Acá se
decide qué va, cuándo entra y cuándo se va; el audio nunca pasa por el programa.

De eso salen los dos límites de este modo:

- **No hay mezcla encimada.** YouTube no permite que dos videos suenen a la vez en forma
  automática: un tema baja, termina, y recién ahí entra el otro. Para el motor, todo tema
  online es "no apto para costura".
- **No se puede analizar el audio.** El tempo sale de Deezer, de alguien que lo marca a
  mano o, si no hay otra cosa, se estima por el género, y queda dicho cuál de los tres es.

Es para uso personal: las condiciones de YouTube no permiten pasar su música en un local.
"""
