"""Etapa 3: del archivo de audio a la `Pista` que entiende el motor.

Este subpaquete SÍ tiene dependencias pesadas (torch, librosa) y por eso el núcleo no lo
importa nunca: `import dj` sigue siendo una librería pura. Se instala aparte:

    pip install -e ".[analisis]"
"""
