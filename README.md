# Cypher — asistente de voz 100 % local con holograma

Cypher es un asistente de IA que corre completo en tu PC: te escucha por el micrófono, piensa con un modelo local y te responde hablando, mientras un holograma en el navegador reacciona a su voz. No usa APIs de pago ni manda tus conversaciones a la nube.

Su personalidad es la de un mentor de ciberseguridad (redes y blue team): responde directo cuando le preguntas algo concreto y te guía con preguntas cuando estás aprendiendo.

![Holograma de Cypher](docs/captura.jpg)

## Qué hace

- **Escucha** con [faster-whisper](https://github.com/SYSTRAN/faster-whisper) en tu GPU (o en el procesador si no hay GPU).
- **Piensa** con [Ollama](https://ollama.com) y un modelo local (`qwen3.5:9b` por defecto).
- **Habla** con Edge TTS, frase por frase: empieza a hablar mientras el modelo todavía está escribiendo.
- **Holograma** en una página web con pestañas (Resumen, Sistema, Memoria, Red), tiempos de cada respuesta y un efecto de desintegración en cubos al despedirse.
- **Pestaña Red**: muestra tu IP local, si hay internet y la latencia. Solo lee, no cambia nada.
- **Reinicio** desde la misma página, y un lanzador de PowerShell que lo vuelve a abrir.

## Cómo funciona

```mermaid
flowchart LR
    M[Micrófono] --> W[Whisper<br/>voz a texto]
    W --> O[Ollama<br/>modelo local]
    O -- frases en streaming --> T[Edge TTS<br/>texto a voz]
    T --> P[Parlantes]
    T -- volumen y fase<br/>WebSocket :8765 --> H[Holograma<br/>web/index_cuerpo.html]
```

Tiempos típicos con una RTX 3070 (8 GB): oído 0,2–0,6 s, cerebro 2,3–3 s hasta la primera frase.

## Requisitos

- Windows 10/11 con PowerShell
- Python 3.12
- [Ollama](https://ollama.com) instalado
- Micrófono
- Recomendado: GPU NVIDIA con 8 GB de VRAM o más
- Internet solo para la voz (Edge TTS). El cerebro y el oído son locales.

## Instalación

En PowerShell:

```powershell
git clone https://github.com/AndresMesa196GIT/cypher-ia.git
cd cypher-ia
py -3.12 -m venv venv312
.\venv312\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3.5:9b
```

Si tienes GPU NVIDIA y quieres Whisper en la tarjeta:

```powershell
.\venv312\Scripts\python.exe -m pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
```

## Uso

```powershell
.\venv312\Scripts\python.exe asistente_avatar.py
```

O doble clic en `Iniciar Cypher.bat`. Se abre el holograma en el navegador; habla cuando diga que está escuchando. Para cerrar, dile "adiós" o "chao".

Si PowerShell no deja correr el lanzador, desbloquéalo una vez:

```powershell
Unblock-File .\iniciar_cypher.ps1
```

Teclas en el holograma: `H` holograma, `T` mostrar u ocultar el panel, `D` probar la desintegración.

## Configuración

Todo está arriba en `asistente_avatar.py`:

| Variable | Para qué |
|---|---|
| `USUARIO`, `PERFIL` | Tu nombre y una línea sobre ti, para la personalidad |
| `MODELO` | Modelo de Ollama |
| `VOZ` | Voz de Edge TTS |
| `MOTOR_VOZ` | `"edge"` o `"piper"` (voz 100 % local, más robótica) |
| `WHISPER_GPU`, `WHISPER_CPU` | Tamaño del modelo de Whisper |
| `SALIDA_PREFERIDA` | Parte del nombre de tus parlantes o audífonos |
| `VOCABULARIO` | Palabras que Whisper debe reconocer bien |

Para probar voces de Piper: `.\venv312\Scripts\python.exe probar_piper.py`

## Seguridad

- **Todo local:** el modelo y el reconocimiento de voz corren en tu equipo. Solo el texto que Cypher va a decir sale hacia el servicio de voz de Microsoft.
- **WebSocket solo en `localhost`:** la página se conecta al puerto 8765 de tu propio PC.
- **Protección contra Cross-Site WebSocket Hijacking:** la orden de reinicio solo se acepta si viene de la página local (`Origin` vacío o `null`). Una web externa abierta en tu navegador no puede reiniciar a Cypher.
- **Pestaña Red de solo lectura:** abre una conexión a 1.1.1.1 para medir la latencia y no toca la configuración.
- Sin claves ni secretos en el código.

## Próximos pasos

- Herramientas (tool calling) con el modelo local: tareas, recordatorios y revisión de la red
- Holograma animado de cuerpo completo
- Acceso desde el celular con Tailscale
- Control de dispositivos con ESP32

## Créditos

Holograma diseñado con imágenes generadas con IA. Voz por Microsoft Edge TTS.

## Licencia

[MIT](LICENSE) — Andrés Mesa, 2026
