"""
Prueba de voces Piper para Cypher
---------------------------------
1. Descarga algunas voces en español a la carpeta voces_piper\
2. Genera el mismo texto con cada una (prueba_<voz>.wav)
3. Muestra cuánto tarda cada voz

Cómo correrlo (PowerShell, desde la carpeta de Cypher):
    .\\venv312\\Scripts\\python.exe -m pip install piper-tts
    .\\venv312\\Scripts\\python.exe probar_piper.py

Después escucha los .wav de voces_piper\\ y pon la que te guste en
VOZ_PIPER dentro de asistente_avatar.py.
"""

import time
import wave
from pathlib import Path

import requests

CARPETA = Path(__file__).parent / "voces_piper"
BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

# nombre de la voz : ruta dentro del repositorio de voces de Piper
VOCES = {
    "es_MX-claude-high": "es/es_MX/claude/high",     # México, hombre, alta calidad
    "es_MX-ald-medium": "es/es_MX/ald/medium",       # México, hombre
    "es_ES-davefx-medium": "es/es_ES/davefx/medium", # España, hombre
}

TEXTO = (
    "Hola, Andrés. Soy Cypher. Un buen analista de blue team no busca "
    "respuestas rápidas: busca entender qué está pasando en su red. "
    "¿Por dónde quieres empezar hoy?"
)


def descargar(nombre, ruta):
    """Baja el modelo (.onnx) y su configuración (.onnx.json) si no existen."""
    for extension in (".onnx", ".onnx.json"):
        destino = CARPETA / f"{nombre}{extension}"
        if destino.exists():
            continue
        url = f"{BASE}/{ruta}/{nombre}{extension}"
        print(f"   Descargando {destino.name}...")
        respuesta = requests.get(url, stream=True, timeout=60)
        if respuesta.status_code != 200:
            print(f"   ⚠ No se pudo descargar ({respuesta.status_code}): {url}")
            return False
        with open(destino, "wb") as archivo:
            for parte in respuesta.iter_content(chunk_size=1 << 20):
                archivo.write(parte)
    return True


def main():
    try:
        from piper_tts import PiperVoice
    except ImportError:
        from piper import PiperVoice

    CARPETA.mkdir(exist_ok=True)
    for nombre, ruta in VOCES.items():
        print(f"\n🗣 {nombre}")
        if not descargar(nombre, ruta):
            continue

        voz = PiperVoice.load(str(CARPETA / f"{nombre}.onnx"))
        salida = CARPETA / f"prueba_{nombre}.wav"
        inicio = time.perf_counter()
        with wave.open(str(salida), "wb") as wav:
            voz.synthesize_wav(TEXTO, wav)
        print(f"   Listo en {time.perf_counter() - inicio:.2f} s -> {salida.name}")

    print(f"\nEscucha los archivos prueba_*.wav en: {CARPETA}")


if __name__ == "__main__":
    main()
