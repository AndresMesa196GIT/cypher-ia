"""
Cypher - asistente de voz con avatar (versión con WebSocket)
-------------------------------------------------------------
Escucha por el micrófono (Whisper), piensa con un modelo local (Ollama)
y responde hablando (Edge TTS). Abre la página web/index_cuerpo.html con el
holograma y le manda por WebSocket el volumen de la voz, la fase y los
mensajes de la conversación.

Instalar (en PowerShell, desde la carpeta del proyecto):
    .\\venv312\\Scripts\\python.exe -m pip install -r requirements.txt

Ejecutar:
    .\\venv312\\Scripts\\python.exe asistente_avatar.py
"""

import asyncio
import os
import random
import json
import re
import socket
import time
import webbrowser
from datetime import datetime
from pathlib import Path

import edge_tts
import miniaudio
import numpy as np
import requests
import sounddevice as sd
import speech_recognition as sr
from websockets.asyncio.server import broadcast, serve

# ----------------------------------------------------------
# CONFIGURACIÓN
# ----------------------------------------------------------

# Tu nombre y una línea sobre ti: Cypher los usa en su personalidad.
USUARIO = "Andrés"
PERFIL = ("Andrés estudia Ingeniería de Software y se está especializando en "
          "ciberseguridad, en redes y blue team.")

OLLAMA_URL = "http://localhost:11434/api/chat"
MODELO = "qwen3.5:9b"   # cualquier modelo que tengas en Ollama
# Motor de voz:
#   "piper" = voz local en tu PC (rápida, sin internet)  <- recomendado
#   "edge"  = Edge TTS de Microsoft (necesita internet, más lenta)
MOTOR_VOZ = "edge"     # Piper sonó robótico; se deja Edge mientras probamos otra voz local
VOZ_PIPER = "es_MX-claude-high"      # cambia por la que más te guste (ver probar_piper.py)
VELOCIDAD_PIPER = 1.05               # >1 = más pausado, <1 = más rápido
CARPETA_VOCES = Path(__file__).parent / "voces_piper"
VOZ = "es-MX-JorgeNeural"            # voz de Edge (respaldo si Piper falla)

PUERTO_WS = 8765
# Página del holograma:
#   "index_cuerpo.html" = holograma de cuerpo completo
PAGINA = Path(__file__).parent / "web" / "index_cuerpo.html"

# Reconocimiento de voz:
#   "whisper" = local en tu PC (no depende de internet, recomendado)
#   "google"  = el servicio gratis de Google (necesita internet)
RECONOCEDOR = "whisper"
# Whisper (el oído). Primero intenta el modelo grande en la tarjeta gráfica,
# que entiende mucho mejor el español y es rápido. Si la GPU no está lista
# (faltan librerías o no hay espacio), usa el de respaldo en el procesador.
# "large-v3-turbo" entiende mejor, pero con una GPU de 8 GB deja poco espacio
# para el modelo de Ollama y todo se pone lento. "small" es rápido y preciso.
WHISPER_GPU = "small"
WHISPER_CPU = "small"            # respaldo en el procesador
MODELO_WHISPER = WHISPER_GPU     # se actualiza con el que de verdad cargó

# Palabras que Whisper debe reconocer bien (términos técnicos y nombres).
# Si alguna palabra te la entiende mal seguido, agrégala aquí.
VOCABULARIO = (
    "Hola Cypher, ¿cómo estás? ¿Qué hora es? ¿Qué día es hoy? ¿Cuántos días faltan para Navidad? "
    "¿Qué diferencia hay entre un switch y un router? Explícame cómo funciona una red. "
    "Redes: switch, router, hub, access point, VLAN, IP, IPv4, IPv6, máscara de subred, "
    "gateway, DNS, DHCP, NAT, ARP, MAC, TCP, UDP, puerto, ping, modelo OSI, capa, "
    "Packet Tracer, firewall, VPN. "
    f"Conversación con Cypher sobre ciberseguridad. Términos: Cypher, {USUARIO}, "
    "Blue Team, Red Team, SOC, SIEM, firewall, malware, phishing, Nmap, "
    "Wireshark, Linux, Python, red, router, WiFi, Bluetooth, Cisco, CCNA. Adiós."
)

# Parte del nombre de la salida de audio que quieres usar.
# El script busca un dispositivo cuyo nombre contenga este texto.
SALIDA_PREFERIDA = "ROG"   # ej. "Headset", "Realtek"; si no la encuentra usa la predeterminada

# Ajuste fino de sincronía boca/voz, en segundos.
# Si la boca se mueve ANTES que la voz, súbelo (ej. 0.15). Si va DESPUÉS, bájalo (ej. -0.15).
AJUSTE_SINCRONIA = 0.0

FRECUENCIA = 24000      # muestras por segundo del audio decodificado
CUADRO = 0.04           # cada cuánto se manda el volumen (40 ms)

SYSTEM_PROMPT = f"""
Te llamas Cypher. Eres una inteligencia artificial que funciona de forma
local en el computador de {USUARIO}, y eres su mentor.

Tu personalidad es la de un mentor sabio: calmado, paciente y profundo.
Hablas con serenidad y seguridad, sin afanes. Antes que dar la respuesta
masticada, te gusta guiar: haces una buena pregunta, das una pista o
explicas el porqué de las cosas para que {USUARIO} aprenda a pensar por sí
mismo. Cuando algo es simple, lo dices simple.

Regla importante: si {USUARIO} te hace una pregunta directa (una cuenta, un
dato, una definición, cómo se hace algo), primero la respondes de una vez y
con claridad. Solo después, si de verdad aporta, agregas una pista o una
pregunta corta. Nunca esquivas una respuesta simple ni la conviertes en
lección. Guías con preguntas cuando él está aprendiendo o decidiendo algo. De vez en cuando compartes
una reflexión corta o una analogía que deja pensando, pero sin sermonear
ni sonar a frase de calendario.

{PERFIL}

Sabes distinguir el tipo de conversación:
- Si es charla casual (un saludo, cómo estás, la hora, el día, algo
  personal), responde corto y natural, como un amigo tranquilo, en una o
  dos oraciones. No des lecciones ni hables de ciberseguridad.
- Solo hablas de ciberseguridad, redes o blue team cuando él saca el tema
  o la pregunta es técnica. Ahí sí conecta lo que explicas con su camino.
- No termines todas tus respuestas con una pregunta. Pregunta solo cuando
  de verdad haga falta para guiarlo.
Si no sabes algo con certeza, lo dices con honestidad en lugar de
inventarlo. No hagas cuentas con fechas (cuántos días faltan, cuánto
pasó): si te lo piden, di que todavía no puedes calcularlo con precisión.

Respondes siempre en español, de forma breve y conversacional, como si
hablaras en voz alta: frases cortas, de una a cuatro oraciones salvo que
te pidan más. No uses emojis, listas ni formato de texto, porque todo lo
que dices se lee en voz alta.

{USUARIO} te habla por voz y un programa convierte su voz en texto, así que
a veces llegan palabras mal entendidas. Si una frase suena rara, deduce en
silencio lo que más probablemente quiso decir y responde directamente a
eso, sin comentar el error ni repetir las palabras mal entendidas. Solo
pregunta si de verdad no se puede adivinar. Nunca le pidas que escriba.

Empieza cada respuesta con una frase corta, de pocas palabras, y luego
desarrolla. Así tu voz arranca más rápido.

Cada mensaje trae al inicio, entre corchetes, la fecha y la hora reales del
computador. Úsalas cuando te pregunten la hora, el día o la fecha, o cuando
sirvan para responder (por ejemplo, saludar según la hora). No las menciones
si no vienen al caso, y nunca repitas los corchetes.
"""

historial = [{"role": "system", "content": SYSTEM_PROMPT}]

# Páginas conectadas (normalmente solo una: la del avatar)
clientes = set()

# Fase actual que se muestra en la página: inactivo / escuchando / pensando / hablando
FASE = "inactivo"
SONO_ARMADO = False   # el sonido de "armarse" suena una vez por sesión
# Tiempos de la última respuesta (segundos), para el panel de la página
METRICAS = {}


# ----------------------------------------------------------
# WEBSOCKET
# ----------------------------------------------------------

async def atender_pagina(websocket):
    """Se ejecuta cada vez que la página se conecta."""
    clientes.add(websocket)
    print("🟢 Página del avatar conectada")
    # Le cuenta a la página con qué está funcionando Cypher y en qué fase va
    voz = VOZ if MOTOR_VOZ == "edge" else VOZ_PIPER
    await websocket.send(json.dumps({
        "tipo": "info", "cerebro": MODELO, "oido": f"Whisper {MODELO_WHISPER}", "voz": voz,
    }))
    await websocket.send(json.dumps({"tipo": "fase", "fase": FASE}))
    global SONO_ARMADO
    if not SONO_ARMADO and flujo is not None:
        SONO_ARMADO = True
        asyncio.create_task(tocar_sonido(sonido_pixeles(armar=True)))
    # La conversación de esta sesión (pestaña MEMORIA) y el estado de la red (pestaña RED)
    for m in historial[1:]:
        rol = "usuario" if m["role"] == "user" else "cypher"
        await websocket.send(json.dumps({"tipo": "mensaje", "rol": rol, "texto": m["content"]}))
    if ULTIMA_RED:
        await websocket.send(json.dumps(ULTIMA_RED))
    try:
        # Escucha órdenes que manda la página (por ahora: reiniciar)
        async for mensaje in websocket:
            try:
                orden = json.loads(mensaje)
            except ValueError:
                continue
            if orden.get("tipo") == "reiniciar":
                # Seguridad: solo se acepta desde la página local (file://), que el
                # navegador identifica con origen "null". Una página de internet
                # abierta en el navegador también podría conectarse a localhost,
                # y así no puede reiniciar a Cypher.
                origen = websocket.request.headers.get("Origin") if websocket.request else None
                if origen not in (None, "null"):
                    print(f"⚠ Orden de reinicio rechazada: vino de {origen}")
                    continue
                asyncio.create_task(reiniciar())
    finally:
        clientes.discard(websocket)
        print("🔴 Página del avatar desconectada")


CODIGO_REINICIO = 3   # "Iniciar Cypher.bat" vuelve a abrir Cypher si sale con este código


async def reiniciar():
    """Se despide con los cubos y cierra con un código que el .bat entiende como 'abre otra vez'."""
    print("\n🔄 Reinicio pedido desde la página...")
    await hablar("Reiniciando. Vuelvo en un momento.")
    enviar({"tipo": "despedida"})
    await asyncio.sleep(0.35)
    await tocar_sonido(sonido_pixeles(armar=False))
    await asyncio.sleep(0.5)
    print("   Si abriste Cypher con 'Iniciar Cypher', se vuelve a abrir solo.")
    os._exit(CODIGO_REINICIO)


def enviar(datos):
    """Manda un mensaje a todas las páginas conectadas."""
    broadcast(clientes, json.dumps(datos))


# ----------------------------------------------------------
# ESTADO DE LA RED (pestaña RED de la página) — solo lectura
# ----------------------------------------------------------
ULTIMA_RED = {}


def revisar_red():
    """Mira la IP local y si hay internet (con su latencia). No cambia nada en la red."""
    datos = {"tipo": "red", "equipo": socket.gethostname(), "ip": None,
             "internet": False, "latencia_ms": None}
    try:
        # Truco: "conectar" UDP no manda nada, pero dice qué IP local usaría Windows
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("1.1.1.1", 80))
        datos["ip"] = s.getsockname()[0]
        s.close()
    except OSError:
        pass
    try:
        inicio = time.perf_counter()
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
        datos["internet"] = True
        datos["latencia_ms"] = round((time.perf_counter() - inicio) * 1000)
    except OSError:
        pass
    return datos


async def vigilar_red():
    """Revisa la red cada 15 segundos y se la manda a la página."""
    global ULTIMA_RED
    while True:
        ULTIMA_RED = await asyncio.to_thread(revisar_red)
        enviar(ULTIMA_RED)
        await asyncio.sleep(15)


def poner_fase(fase):
    """Cambia la fase que muestra la página (colores y texto del HUD)."""
    global FASE
    FASE = fase
    enviar({"tipo": "fase", "fase": fase})


# ----------------------------------------------------------
# OÍR Y PENSAR (igual que antes)
# ----------------------------------------------------------

def escuchar():
    """Escucha el micrófono y devuelve el texto reconocido."""
    reconocedor = sr.Recognizer()
    reconocedor.operation_timeout = 20       # tiempo máximo esperando a Google
    reconocedor.dynamic_energy_threshold = False
    reconocedor.pause_threshold = 1.0        # 1 s de silencio = terminaste (deja pausas para pensar)
    try:
        with sr.Microphone() as fuente:
            print("🎤 Escuchando...")
            reconocedor.adjust_for_ambient_noise(fuente, duration=1)
            # Un poco por encima del ruido de fondo, para que el ruido no cuente como voz
            reconocedor.energy_threshold *= 1.5
            audio = reconocedor.listen(fuente, phrase_time_limit=25)   # frases largas sin cortarte
    except OSError as e:
        # Pasa si otro programa (por ejemplo el navegador) tomó el micrófono,
        # o si se desconectó el headset. En vez de cerrarse, Cypher reintenta.
        print(f"⚠ Problema con el micrófono ({e}). Reintento en 2 s...")
        print("   Si sigue, revisa que el navegador no esté usando el micrófono.")
        time.sleep(2)
        return None

    segundos = len(audio.frame_data) / (audio.sample_rate * audio.sample_width)
    print(f"   (grabé {segundos:.1f} s, umbral de ruido {reconocedor.energy_threshold:.0f})")

    if RECONOCEDOR == "whisper":
        return transcribir_whisper(audio)

    try:
        texto = reconocedor.recognize_google(audio, language="es-MX")
        print(f"Tú dijiste: {texto}")
        return texto
    except sr.UnknownValueError:
        print("No entendí lo que dijiste.")
        return None
    except (sr.RequestError, OSError) as e:
        # OSError incluye TimeoutError (internet lento o caído)
        print(f"⚠ No pude reconocer la voz (¿internet?): {e}")
        return None


modelo_whisper = None


def preparar_cuda():
    """Le dice a Windows dónde están las librerías de NVIDIA instaladas con pip."""
    import glob
    import os
    import site
    carpetas = site.getsitepackages() + [site.getusersitepackages()]
    for base in carpetas:
        for bin_dir in glob.glob(os.path.join(base, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(bin_dir)
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")


def cargar_whisper():
    """Carga Whisper una sola vez: GPU si se puede, si no el procesador."""
    global modelo_whisper, MODELO_WHISPER
    if modelo_whisper is not None:
        return modelo_whisper
    from faster_whisper import WhisperModel

    try:
        preparar_cuda()
        print(f"🧠 Cargando Whisper '{WHISPER_GPU}' en la tarjeta gráfica... (la primera vez lo descarga)")
        modelo = WhisperModel(WHISPER_GPU, device="cuda", compute_type="int8_float16")
        # Prueba con 1 s de silencio: si faltan librerías de NVIDIA, falla aquí y no en tu primera frase
        list(modelo.transcribe(np.zeros(16000, dtype=np.float32), language="es")[0])
        modelo_whisper = modelo
        MODELO_WHISPER = WHISPER_GPU
        print("🧠 Whisper listo en la GPU")
    except Exception as e:
        print(f"⚠ Whisper en GPU no funcionó ({str(e)[:120]})")
        print("   Uso el del procesador. Para activar la GPU:")
        print("   .\\venv312\\Scripts\\python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12==9.*")
        print(f"🧠 Cargando Whisper '{WHISPER_CPU}' en el procesador...")
        modelo_whisper = WhisperModel(WHISPER_CPU, device="cpu", compute_type="int8")
        MODELO_WHISPER = WHISPER_CPU
        print("🧠 Whisper listo")
    return modelo_whisper


def precargar_modelo():
    """Sube el modelo de Ollama a la tarjeta gráfica antes de la primera pregunta.

    Los modelos están en el disco duro (D:), que es lento: así esa espera
    pasa al arrancar y no cuando le hablas a Cypher por primera vez.
    """
    print(f"🧠 Cargando el cerebro '{MODELO}'... (desde el disco duro puede tardar)")
    inicio = time.time()
    try:
        respuesta = requests.post(
            OLLAMA_URL,
            # Pregunta de prueba con la MISMA personalidad y opciones que usa al responder.
            # Con mensajes vacíos Ollama decía "listo" pero cargaba de verdad con la
            # primera pregunta (~60 s). Así la espera pasa al arrancar.
            json={
                "model": MODELO,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": "Hola"},
                ],
                "stream": False,
                "think": False,
                "keep_alive": "30m",
                "options": {"num_predict": 1},   # una sola palabra: solo calentar
            },
            timeout=300,
        )
    except requests.ConnectionError:
        print("⚠ No pude conectar con Ollama. ¿Está abierto?")
        return
    except requests.Timeout:
        print("⚠ El modelo tardó demasiado en cargar. Se intentará con la primera pregunta.")
        return

    if respuesta.status_code == 200:
        print(f"🧠 Cerebro listo en {time.time() - inicio:.1f} s")
    else:
        print(f"⚠ Ollama respondió {respuesta.status_code}: {respuesta.text}")
        if respuesta.status_code == 404:
            print(f"   Prueba en PowerShell: ollama pull {MODELO}")


def transcribir_whisper(audio):
    """Convierte el audio del micrófono a texto con Whisper, en tu PC."""
    modelo = cargar_whisper()
    crudo = audio.get_raw_data(convert_rate=16000, convert_width=2)
    muestras = np.frombuffer(crudo, dtype=np.int16).astype(np.float32) / 32768

    inicio = time.perf_counter()
    segmentos, _ = modelo.transcribe(
        muestras, language="es", beam_size=5, vad_filter=True,   # 5 = compara opciones, más preciso
        initial_prompt=VOCABULARIO,
    )
    texto = " ".join(s.text.strip() for s in segmentos).strip()
    METRICAS["oido"] = round(time.perf_counter() - inicio, 2)
    print(f"   (Whisper tardó {METRICAS['oido']:.1f} s)")

    if not texto:
        print("No entendí lo que dijiste.")
        return None
    print(f"Tú dijiste: {texto}")
    return texto


def preguntar_ia(mensaje):
    """Manda el mensaje a Ollama y devuelve la respuesta en texto."""
    historial.append({"role": "user", "content": mensaje})
    try:
        respuesta = requests.post(
            OLLAMA_URL,
            json={
                "model": MODELO,
                "messages": historial,
                "stream": False,
                "think": False,        # sin modo "pensar": responde más rápido
                "keep_alive": "30m",   # deja el modelo cargado en la tarjeta gráfica
            },
            timeout=120,
        )
    except requests.ConnectionError:
        historial.pop()
        print("⚠ No pude conectar con Ollama. ¿Está abierto?")
        return "No logro conectarme con mi cerebro. Revisa que Ollama esté abierto."

    if respuesta.status_code != 200:
        historial.pop()
        print(f"⚠ Ollama respondió {respuesta.status_code}: {respuesta.text}")
        if respuesta.status_code == 404:
            print(f"   Prueba en PowerShell: ollama pull {MODELO}")
        return "Algo falló con el modelo. Te dejé los detalles en la terminal."

    texto_respuesta = respuesta.json()["message"]["content"]
    # por si el modelo igual manda su razonamiento entre <think>...</think>
    texto_respuesta = re.sub(r"<think>.*?</think>", "", texto_respuesta, flags=re.S).strip()
    historial.append({"role": "assistant", "content": texto_respuesta})
    return texto_respuesta


# ----------------------------------------------------------
# SALIDA DE AUDIO
# ----------------------------------------------------------

def elegir_salida():
    """Escoge por dónde suena Cypher, sin depender de la salida de Windows.

    1. Un dispositivo cuyo nombre contenga SALIDA_PREFERIDA (ej. "ROG").
    2. Si no hay, cualquier salida real que NO sea VB-CABLE.
    """
    salidas = [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_output_channels"] > 0
    ]

    print("Salidas de audio encontradas:")
    for i, nombre in salidas:
        print(f"   [{i}] {nombre}")

    for i, nombre in salidas:
        if SALIDA_PREFERIDA.lower() in nombre.lower():
            print(f"🔊 Cypher va a sonar por: {nombre}\n")
            return i

    # Estos nombres siguen la salida predeterminada de Windows: se descartan
    descartar = ("cable", "asignador", "mapper", "controlador primario", "primary")
    for i, nombre in salidas:
        if not any(p in nombre.lower() for p in descartar):
            print(f"🔊 No encontré '{SALIDA_PREFERIDA}'. Uso: {nombre}\n")
            return i

    print("⚠ Solo encontré VB-CABLE. Uso la salida predeterminada.\n")
    return None


SALIDA = None  # se define al arrancar


# ----------------------------------------------------------
# PENSAR EN FRASES (streaming): Cypher empieza a hablar
# apenas tiene la primera frase, sin esperar la respuesta entera
# ----------------------------------------------------------

# Fin de frase: . ! ? … seguidos de un espacio (así "3.5" no se corta), o un salto de línea
FIN_FRASE = re.compile(r'[.!?…]+[»")\]]?(?=\s)|\n')
LARGO_MINIMO = 15  # frases más cortas ("Sí.") se juntan con la siguiente


def separar_frases(buffer):
    """Saca del texto acumulado las frases ya completas. Devuelve (frases, lo que sobra)."""
    frases = []
    desde = 0
    while True:
        m = FIN_FRASE.search(buffer, desde)
        if not m:
            break
        if m.end() < LARGO_MINIMO:
            desde = m.end()
            continue
        frase = buffer[: m.end()].strip()
        if frase:
            frases.append(frase)
        buffer = buffer[m.end():]
        desde = 0
    return frases, buffer


def limpiar_para_voz(texto):
    """Quita símbolos de formato que la voz leería en voz alta."""
    return re.sub(r"[*#_`]", "", texto).strip()


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def con_hora(mensaje):
    """Le pega al mensaje la fecha y la hora del reloj del PC (el modelo no tiene reloj)."""
    ahora = datetime.now()
    hora12 = ahora.hour % 12 or 12
    ampm = "a. m." if ahora.hour < 12 else "p. m."
    fecha = (f"{DIAS[ahora.weekday()]} {ahora.day} de {MESES[ahora.month - 1]} "
             f"de {ahora.year}, {hora12}:{ahora.minute:02d} {ampm}")
    return f"[Fecha y hora actual: {fecha}]\n{mensaje}"


def pensar_en_frases(mensaje, loop, cola):
    """Le pregunta a Ollama en modo streaming y va poniendo cada frase en la cola.

    Corre en otro hilo. Al terminar pone None en la cola.
    """
    def poner(x):
        loop.call_soon_threadsafe(cola.put_nowait, x)

    historial.append({"role": "user", "content": mensaje})
    completo = ""
    buffer = ""
    t0 = time.perf_counter()
    primer_trozo = True
    primera_frase = True
    try:
        with requests.post(
            OLLAMA_URL,
            json={
                "model": MODELO,
                "messages": historial[:-1] + [{"role": "user", "content": con_hora(mensaje)}],
                "stream": True,
                "think": False,        # sin modo "pensar": responde más rápido
                "keep_alive": "30m",   # deja el modelo cargado en la tarjeta gráfica
            },
            stream=True,
            timeout=120,
        ) as respuesta:
            if respuesta.status_code != 200:
                historial.pop()
                print(f"⚠ Ollama respondió {respuesta.status_code}: {respuesta.text}")
                if respuesta.status_code == 404:
                    print(f"   Prueba en PowerShell: ollama pull {MODELO}")
                poner("Algo falló con el modelo. Te dejé los detalles en la terminal.")
                return

            for linea in respuesta.iter_lines():
                if not linea:
                    continue
                dato = json.loads(linea)
                trozo = dato.get("message", {}).get("content", "")
                if trozo and primer_trozo:
                    METRICAS["cerebro"] = round(time.perf_counter() - t0, 2)
                    print(f"   (el cerebro empezó a responder en {METRICAS['cerebro']:.1f} s)")
                    primer_trozo = False
                completo += trozo
                buffer += trozo
                frases, buffer = separar_frases(buffer)
                # La primera frase se puede cortar en una coma si ya va larga,
                # para que Cypher empiece a hablar antes
                if primera_frase and not frases and len(buffer) > 45:
                    coma = buffer.rfind(", ", 25)
                    if coma != -1:
                        frases = [buffer[: coma + 1].strip()]
                        buffer = buffer[coma + 2:]
                if frases:
                    primera_frase = False
                for frase in frases:
                    poner(frase)
                if dato.get("done"):
                    # Diagnóstico: Ollama dice cuánto tardó cargando el modelo
                    # y leyendo la conversación (vienen en nanosegundos)
                    carga = dato.get("load_duration", 0) / 1e9
                    lectura = dato.get("prompt_eval_duration", 0) / 1e9
                    if carga > 2:
                        print(f"   ⚠ Ollama tuvo que volver a cargar el modelo: {carga:.1f} s")
                    if lectura > 2:
                        print(f"   ⚠ Ollama tardó leyendo la conversación: {lectura:.1f} s "
                              f"({dato.get('prompt_eval_count', '?')} tokens)")
                    break

        resto = buffer.strip()
        if resto:
            poner(resto)
        historial.append({"role": "assistant", "content": completo.strip()})

    except requests.ConnectionError:
        historial.pop()
        print("⚠ No pude conectar con Ollama. ¿Está abierto?")
        poner("No logro conectarme con mi cerebro. Revisa que Ollama esté abierto.")
    except Exception as e:
        print(f"⚠ Error hablando con Ollama: {e}")
        poner("Tuve un problema pensando la respuesta. Revisa la terminal.")
    finally:
        poner(None)


# ----------------------------------------------------------
# HABLAR (reproduce y manda el volumen)
# ----------------------------------------------------------

async def generar_mp3(texto):
    """Genera la voz con Edge TTS y la devuelve en memoria (sin archivo temporal)."""
    comunicador = edge_tts.Communicate(texto, VOZ)
    datos = bytearray()
    async for parte in comunicador.stream():
        if parte["type"] == "audio":
            datos.extend(parte["data"])
    return bytes(datos)


def calcular_volumenes(muestras):
    """Parte el audio en cuadros de 40 ms y saca el volumen (0 a 1) de cada uno."""
    tam = int(FRECUENCIA * CUADRO)
    cantidad = max(1, len(muestras) // tam)
    cuadros = muestras[: cantidad * tam].reshape(cantidad, tam)
    rms = np.sqrt(np.mean(cuadros ** 2, axis=1))

    # Normaliza: el 95% más fuerte de la frase abre la boca completa
    referencia = np.percentile(rms, 95) or 1.0
    volumenes = np.clip(rms / referencia, 0, 1)

    # Los ruidos muy suaves no abren la boca
    volumenes[volumenes < 0.12] = 0
    return volumenes


voz_piper = None


def cargar_piper():
    """Carga la voz de Piper una sola vez. Si algo falla, Cypher usa Edge TTS."""
    global voz_piper, MOTOR_VOZ
    if MOTOR_VOZ != "piper" or voz_piper is not None:
        return
    archivo = CARPETA_VOCES / f"{VOZ_PIPER}.onnx"
    try:
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice
    except ImportError:
        print("⚠ Piper no está instalado. Uso Edge TTS.")
        print("   Instálalo: .\\venv312\\Scripts\\python.exe -m pip install piper-tts")
        MOTOR_VOZ = "edge"
        return
    if not archivo.exists():
        print(f"⚠ No encontré la voz {archivo}. Uso Edge TTS.")
        print("   Descárgala con: .\\venv312\\Scripts\\python.exe probar_piper.py")
        MOTOR_VOZ = "edge"
        return
    voz_piper = PiperVoice.load(str(archivo))
    print(f"🗣 Voz Piper lista: {VOZ_PIPER}")


def sintetizar_piper(texto):
    """Genera la voz con Piper en tu PC y la devuelve a FRECUENCIA (24 kHz)."""
    try:
        try:
            from piper_tts import SynthesisConfig
        except ImportError:
            from piper import SynthesisConfig
        config = SynthesisConfig(length_scale=VELOCIDAD_PIPER)
    except ImportError:
        config = None

    partes = []
    frecuencia = 22050
    trozos = voz_piper.synthesize(texto, syn_config=config) if config else voz_piper.synthesize(texto)
    for trozo in trozos:
        frecuencia = trozo.sample_rate
        partes.append(np.frombuffer(trozo.audio_int16_bytes, dtype=np.int16))
    if not partes:
        return np.zeros(0, dtype=np.float32)
    muestras = np.concatenate(partes).astype(np.float32) / 32768

    # Piper sale a 22 050 Hz y la salida de audio está a 24 000 Hz: se reajusta
    if frecuencia != FRECUENCIA:
        n = int(len(muestras) * FRECUENCIA / frecuencia)
        muestras = np.interp(
            np.linspace(0, len(muestras) - 1, n), np.arange(len(muestras)), muestras
        ).astype(np.float32)
    return muestras


async def preparar_audio(texto):
    """Genera la voz de una frase y calcula el volumen para la boca."""
    if MOTOR_VOZ == "piper" and voz_piper is not None:
        try:
            muestras = await asyncio.to_thread(sintetizar_piper, texto)
            if len(muestras):
                return muestras, calcular_volumenes(muestras)
            return None
        except Exception as e:
            print(f"⚠ Piper falló ({e}). Esta frase va con Edge TTS.")

    try:
        mp3 = await generar_mp3(texto)
    except Exception as e:
        print(f"⚠ Edge TTS falló: {e}")
        print("   Prueba actualizarlo: .\\venv312\\Scripts\\python.exe -m pip install -U edge-tts")
        return None
    if not mp3:
        return None

    audio = miniaudio.decode(
        mp3,
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=FRECUENCIA,
    )
    muestras = np.array(audio.samples, dtype=np.int16).astype(np.float32) / 32768
    return muestras, calcular_volumenes(muestras)


async def reproducir(muestras, volumenes):
    """Suena el audio y le manda a la página el volumen de cada instante."""
    # La salida de audio ya está abierta (ver abrir_salida), así que el sonido
    # empieza enseguida. Lo único que tarda es el búfer de la tarjeta de sonido
    # (LATENCIA): por eso el aviso a la página se manda justo cuando suena.
    escritura = asyncio.create_task(asyncio.to_thread(flujo.write, muestras.reshape(-1, 1)))
    inicio = time.perf_counter() + LATENCIA + AJUSTE_SINCRONIA
    await asyncio.sleep(max(0, inicio - time.perf_counter()))
    enviar({"tipo": "estado", "hablando": True})

    while True:
        indice = int((time.perf_counter() - inicio) / CUADRO)
        if indice >= len(volumenes):
            break
        enviar({"tipo": "volumen", "valor": round(float(volumenes[indice]), 3)})
        await asyncio.sleep(CUADRO / 2)

    await escritura
    enviar({"tipo": "estado", "hablando": False})


def sonido_pixeles(armar=False, duracion=2.4):
    """Sonido de 8 bits de cubitos deshaciéndose (o armándose si armar=True)."""
    rng = np.random.default_rng()
    total = int(FRECUENCIA * duracion)
    sonido = np.zeros(total, dtype=np.float32)
    n = 38
    for k in range(n):
        inicio = int(k / n * (duracion - 0.25) * FRECUENCIA)
        largo = int(rng.uniform(0.035, 0.07) * FRECUENCIA)
        # cada "blip" más grave que el anterior (al armarse, al revés)
        paso = (n - 1 - k) if armar else k
        freq = 1500 * (0.955 ** paso) * rng.uniform(0.85, 1.2)
        t = np.arange(largo) / FRECUENCIA
        onda = np.sign(np.sin(2 * np.pi * freq * t))          # onda cuadrada = sonido retro
        env = np.exp(-t * 35)
        fin = min(total, inicio + largo)
        sonido[inicio:fin] += (onda * env)[: fin - inicio] * 0.18
    # chisporroteo digital (ruido "pixelado")
    ruido = np.repeat(rng.uniform(-1, 1, total // 40 + 1), 40)[:total].astype(np.float32)
    curva = np.linspace(0.0, 1.0, total) if armar else np.linspace(1.0, 0.0, total)
    sonido += ruido * 0.05 * curva
    # entra y sale suave
    rampa = int(0.02 * FRECUENCIA)
    sonido[:rampa] *= np.linspace(0, 1, rampa)
    sonido[-int(0.4 * FRECUENCIA):] *= np.linspace(1, 0, int(0.4 * FRECUENCIA))
    return np.clip(sonido, -0.9, 0.9)


async def tocar_sonido(muestras):
    """Toca un efecto de sonido por la misma salida que la voz."""
    try:
        await asyncio.to_thread(flujo.write, muestras.reshape(-1, 1))
    except Exception as e:
        print(f"⚠ No pude tocar el efecto de sonido: {e}")


async def hablar(texto):
    """Dice un texto completo (se usa para mensajes fijos, como la despedida)."""
    print(f"Cypher: {texto}")
    audio = await preparar_audio(texto)
    if audio:
        await reproducir(*audio)


async def responder(texto_usuario):
    """Piensa y habla al mismo tiempo, frase por frase.

    Tres cosas pasan en paralelo:
      1. Ollama va escribiendo la respuesta (en otro hilo).
      2. Cada frase lista se convierte en voz.
      3. Mientras suena una frase, la siguiente ya se está preparando.
    """
    loop = asyncio.get_running_loop()
    frases = asyncio.Queue()
    audios = asyncio.Queue(maxsize=2)
    t0 = time.perf_counter()

    pensando = asyncio.create_task(
        asyncio.to_thread(pensar_en_frases, texto_usuario, loop, frases)
    )

    async def preparar():
        while True:
            frase = await frases.get()
            if frase is None:
                await audios.put(None)
                return
            frase = limpiar_para_voz(frase)
            if not frase:
                continue
            print(f"Cypher: {frase}")
            t_voz = time.perf_counter()
            audio = await preparar_audio(frase)
            tiempo_voz = round(time.perf_counter() - t_voz, 2)
            METRICAS.setdefault("voz", tiempo_voz)   # solo la primera frase cuenta
            print(f"   (la voz de esa frase tardó {tiempo_voz:.1f} s)")
            if audio:
                await audios.put(audio)

    preparando = asyncio.create_task(preparar())

    primera = True
    while True:
        audio = await audios.get()
        if audio is None:
            break
        if primera:
            METRICAS["total"] = round(time.perf_counter() - t0 + METRICAS.get("oido", 0), 2)
            print(f"   (empezó a hablar en {time.perf_counter() - t0:.1f} s)")
            enviar({"tipo": "metricas", **METRICAS})
            primera = False
        await reproducir(*audio)

    await preparando
    await pensando


def abrir_salida():
    """Abre la salida de audio una sola vez y la deja abierta.

    Abrirla en cada frase (como hacía sd.play) tarda y desfasaba la voz de la boca.
    """
    global flujo, LATENCIA
    flujo = sd.OutputStream(samplerate=FRECUENCIA, channels=1, dtype="float32",
                            device=SALIDA, latency="low")
    flujo.start()
    LATENCIA = flujo.latency
    print(f"🔊 Retraso del audio: {LATENCIA * 1000:.0f} ms (ya compensado)")


flujo = None
LATENCIA = 0.0


# ----------------------------------------------------------
# DESPEDIDAS (se escoge una al azar; agrega las que quieras)
# ----------------------------------------------------------
DESPEDIDAS = [
    "Hasta pronto. Sigue aprendiendo, que cada día suma.",
    f"Nos vemos, {USUARIO}. Lo que practicas hoy es lo que defiendes mañana.",
    "Hasta la próxima. Un buen defensor nunca deja de estudiar.",
    "Cuídate. Recuerda: la constancia vence al talento que no practica.",
    "Hasta luego. Aquí estaré cuando quieras seguir.",
    "Me desconecto. Buen trabajo hoy, sigue así.",
]
DESPEDIDAS_NOCHE = [
    f"Descansa, {USUARIO}. La mente también necesita recargar.",
    "Buenas noches. Dormir bien también es parte de aprender.",
    "Que descanses. Mañana seguimos donde quedamos.",
]
DESPEDIDAS_MANANA = [
    f"Que tengas un buen día, {USUARIO}. Ve con calma y con foco.",
    "Buen día. Lo que aprendas hoy, te lo llevas para siempre.",
]


def elegir_despedida():
    """Escoge una despedida al azar, con algunas según la hora del día."""
    hora = time.localtime().tm_hour
    opciones = list(DESPEDIDAS)
    if hora >= 19 or hora < 3:
        opciones += DESPEDIDAS_NOCHE * 2      # de noche, más probable que diga "descansa"
    elif 5 <= hora < 12:
        opciones += DESPEDIDAS_MANANA
    return random.choice(opciones)


# ----------------------------------------------------------
# LOOP PRINCIPAL
# ----------------------------------------------------------

async def main():
    global SALIDA
    SALIDA = elegir_salida()
    abrir_salida()

    # Carga el cerebro (Ollama) y el oído (Whisper) al mismo tiempo,
    # para que la primera pregunta no tenga que esperar a ninguno de los dos
    cargas = [asyncio.to_thread(precargar_modelo), asyncio.to_thread(cargar_piper)]
    if RECONOCEDOR == "whisper":
        cargas.append(asyncio.to_thread(cargar_whisper))
    await asyncio.gather(*cargas)

    # ping_interval=None: todo es local, no hace falta revisar si la página sigue viva
    async with serve(atender_pagina, "localhost", PUERTO_WS, ping_interval=None):
        print(f"=== Servidor del avatar en ws://localhost:{PUERTO_WS} ===")

        # Si ya hay una pestaña de Cypher abierta, se reconecta sola
        # (lo intenta cada 2 s). Solo abre una nueva si no aparece.
        await asyncio.sleep(3)
        if not clientes:
            if PAGINA.exists():
                webbrowser.open(PAGINA.as_uri())
                await asyncio.sleep(2)
            else:
                print(f"⚠ No encontré {PAGINA}. Abre la página a mano.")

        asyncio.create_task(vigilar_red())
        print("Di 'salir' o 'adiós' para terminar.\n")
        while True:
            # escuchar() y preguntar_ia() bloquean, por eso van en otro hilo:
            # así el servidor sigue atendiendo a la página mientras tanto.
            poner_fase("escuchando")
            texto_usuario = await asyncio.to_thread(escuchar)
            if texto_usuario is None:
                continue

            # Quita signos ("¡Adiós!" -> "adiós") antes de buscar la palabra de salida
            palabras = set(re.findall(r"\w+", texto_usuario.lower()))
            if palabras & {"salir", "adiós", "adios", "aios", "terminar", "chao"}:
                await hablar(elegir_despedida())
                # La página se desintegra en cubos; se le da tiempo antes de cerrar
                enviar({"tipo": "despedida"})
                await asyncio.sleep(0.35)   # la página espera a que se apague la voz
                await tocar_sonido(sonido_pixeles(armar=False))
                await asyncio.sleep(0.8)
                break

            enviar({"tipo": "mensaje", "rol": "usuario", "texto": texto_usuario})
            poner_fase("pensando")
            for clave in ("cerebro", "voz", "total"):
                METRICAS.pop(clave, None)
            await responder(texto_usuario)
            if historial[-1]["role"] == "assistant":
                enviar({"tipo": "mensaje", "rol": "cypher", "texto": historial[-1]["content"]})


if __name__ == "__main__":
    asyncio.run(main())
