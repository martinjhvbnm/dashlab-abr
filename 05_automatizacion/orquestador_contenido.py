#!/usr/bin/env python3
"""
orquestador_contenido.py
========================

Ejecuta de forma desatendida la campaña de videos de contenido (60 s) desde el PC cliente.
Para cada repetición, video, traza y algoritmo arranca NS-3 por SSH, reproduce el video en
DASHLab con Playwright, exporta el JSON de la sesión y detiene NS-3.

Uso
---
    python orquestador_contenido.py
    python orquestador_contenido.py --runs 1 --videos ducks_60s --trazas traza_media --algoritmos bola

Si se interrumpe, al volver a lanzarlo se saltan las pruebas que ya tienen su JSON.
"""
import argparse
import csv
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

# --------------------------------------------------------------------------
# Configuración
# --------------------------------------------------------------------------
NS3_SSH = "usuario@IP_RASPBERRY_NS3"  # cambiar por el usuario e IP de la Raspberry de NS-3
URL = "http://10.10.10.1:8080/index.html"
TRAZAS = ["traza_baja", "traza_media", "traza_alta"]
ALGORITMOS = ["bola", "throughput", "pensieve", "comyco", "fixed"]
RUNS = 10
TIEMPO_MAX_S = 400          # video de 60 s: si no termina en este tiempo, la prueba se marca incompleta
SALIDA = Path("experimentos_contenido")

# "Sin ABR" (fixed): en cada video, la calidad más alta que no supera 3500 kbps (el mismo nivel
# que Sintel q3). Índice dentro de la lista de calidades ordenada de menor a mayor bitrate.
VIDEOS = {
    #  id en DASHLab          índice Sin ABR   (bitrate fijo)
    "akiyo_60s":              0,   # 313 kbps (única calidad)
    "stefan_60s":             1,   # 744 kbps
    "FourPeople_60s":         2,   # 1093 kbps
    "noticiass_60s":          3,   # 3203 kbps
    "sports_60s":             3,   # 2764 kbps
    "ducks_60s":              3,   # 3500 kbps
    "rush_60s":               3,   # 2522 kbps
    "entrevista_60s":         3,   # 3365 kbps
    "deportes_60s":           3,   # 2744 kbps
    "animation_05f8_60s":     2,   # 3028 kbps
    "ducks_50fps_60s":        0,   # 1087 kbps (la siguiente ya es 4046)
    "animation_3dbf_40s_60s": 4,   # 1419 kbps (la siguiente ya es 3795)
    "gaming_1080p_60s":       2,   # 2230 kbps
    "park_joy_50fps_60s":     2,   # 1634 kbps
}


# --------------------------------------------------------------------------
# Funciones auxiliares
# --------------------------------------------------------------------------
def ssh(comando, timeout=90):
    """Ejecuta un comando en la Raspberry de NS-3 por SSH."""
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", NS3_SSH, comando],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout + r.stderr
    except Exception as exc:
        return f"FALLO_SSH: {exc}"


def esperar_ns3():
    """Comprueba la conexión con la Raspberry de NS-3 y, si no responde, reintenta cada 60 s hasta 60 min."""
    for intento in range(61):
        if "PARADO" in ssh("sudo /usr/local/bin/dashlab-ns3 stop"):
            return True
        if intento == 0:
            print(f"   ! Sin conexión con la Raspberry de ns-3 ({datetime.now():%H:%M}). "
                  "¿Está encendido el hotspot? Reintento cada minuto durante 1 h...")
        time.sleep(60)
    return False


def registrar(fila):
    """Añade una línea al registro de la campaña."""
    ruta = SALIDA / "registro_pruebas.csv"
    nuevo = not ruta.exists()
    with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(fila))
        if nuevo:
            w.writeheader()
        w.writerow(fila)


def destino_de(video, traza, alg, run):
    """Devuelve la ruta del JSON de una prueba."""
    return SALIDA / video / traza / f"{alg}_run{run:02d}.json"


# --------------------------------------------------------------------------
# Ejecución de una prueba
# --------------------------------------------------------------------------
def una_prueba(navegador, video, traza, alg, run):
    """Ejecuta una prueba completa y devuelve su estado."""
    nombre = f"{video}_{traza}_{alg}_run{run:02d}".lower()
    destino = destino_de(video, traza, alg, run)
    incompletas = SALIDA / "incompletas" / video / traza
    t0 = time.time()

    salida = ssh(f"sudo /usr/local/bin/dashlab-ns3 start {traza} {run} {nombre}")
    if "LISTO" not in salida:
        print(f"   ! ns-3 no arrancó:\n{salida}")
        return "error_ns3", 0
    semilla = next((l for l in salida.splitlines() if "SEMILLA" in l), "")

    contexto = navegador.new_context(accept_downloads=True)   # contexto nuevo = sin caché
    pagina = contexto.new_page()
    errores_abr = []
    fin_forzado = False
    pagina.on("console", lambda m: errores_abr.append(m.text) if "Error ABR" in m.text else None)
    estado = "error_carga"
    try:
        params = f"?auto=1&abr={alg}&video={video}&traza={traza}&id={nombre}&q={VIDEOS[video]}"
        for intento in range(6):                 # la red emulada puede tardar en responder
            try:
                pagina.goto(URL + params, timeout=60000)
                break
            except Exception:
                time.sleep(5)
        else:
            raise RuntimeError("no se pudo abrir DASHLab")

        limite = time.time() + TIEMPO_MAX_S
        ultimo_aviso = 0
        historial = []          # (instante, posición del video) de los últimos segundos
        while time.time() < limite:
            estado = pagina.evaluate("window.DASHLAB_AUTO ? window.DASHLAB_AUTO.estado : 'sin_auto'")
            if estado == "fin" or estado.startswith("error"):
                break
            vt, total, termino, buf = pagina.evaluate(
                "(() => { const v = document.getElementById('video');"
                " const d = isFinite(v.duration) ? v.duration : 0;"
                " const b = v.buffered.length ? v.buffered.end(v.buffered.length - 1) : 0;"
                " return [v.currentTime, d, v.ended, b]; })()")
            ahora = time.time()
            historial = [(t, x) for t, x in historial if ahora - t <= 12] + [(ahora, vt)]
            avance = vt - min(x for _, x in historial)
            fin_teorico = total or 60
            # cerca del final y con todo el video ya descargado (así no se confunde con una
            # interrupción real esperando el último segmento)
            cerca_final = vt >= fin_teorico - 2.0 and buf >= fin_teorico - 1.0
            # El video llegó al final pero el navegador no lanza 'ended' (la última muestra termina
            # unas centésimas antes de la duración declarada). Si está a menos de 2 s del final y no
            # avanza en 10 s (o el elemento ya marca ended), se da por terminado.
            if termino or (cerca_final and ahora - historial[0][0] >= 10 and avance < 0.2):
                pagina.evaluate("document.getElementById('video').dispatchEvent(new Event('ended'))")
                time.sleep(3)
                fin_forzado = True
                estado = "fin"          # el video sí se vio completo
                break
            if ahora - ultimo_aviso > 30:
                print(f"     ... {estado}, video en {vt:.2f} s de {total:.2f} (descargado hasta {buf:.2f} s)")
                ultimo_aviso = ahora
            time.sleep(2)
        else:
            estado = "incompleta"

        with pagina.expect_download(timeout=30000) as descarga:
            pagina.click("#btnJson")
        if estado != "fin":
            incompletas.mkdir(parents=True, exist_ok=True)
            destino = incompletas / destino.name
        destino.parent.mkdir(parents=True, exist_ok=True)
        descarga.value.save_as(destino)
    except Exception as exc:
        print(f"   ! {exc}")
        estado = estado if estado.startswith("error") else f"error: {exc}"
    finally:
        contexto.close()
        ssh("sudo /usr/local/bin/dashlab-ns3 stop")

    duracion = time.time() - t0
    registrar({"fecha": datetime.now().isoformat(timespec="seconds"), "video": video, "traza": traza,
               "algoritmo": alg, "run": run, "q_fija": VIDEOS[video] if alg == "fixed" else "",
               "estado": estado, "fin_forzado": int(fin_forzado), "duracion_s": round(duracion),
               "errores_abr": len(errores_abr),
               "semilla": semilla.strip(), "json": str(destino)})
    if fin_forzado:
        print("   (el video llegó al final sin evento 'ended': fin dado por el orquestador)")
    if errores_abr:
        print(f"   ! {len(errores_abr)} errores del servidor ABR (¿está encendido abr_server?)")
    return estado, duracion


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
def main():
    """Recorre todas las combinaciones de repetición, video, traza y algoritmo."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=RUNS, help="Número de repeticiones (1..N)")
    ap.add_argument("--desde", type=int, default=1, help="Primer Run")
    ap.add_argument("--videos", nargs="+", default=list(VIDEOS))
    ap.add_argument("--trazas", nargs="+", default=TRAZAS)
    ap.add_argument("--algoritmos", nargs="+", default=ALGORITMOS)
    a = ap.parse_args()
    for v in a.videos:
        if v not in VIDEOS:
            sys.exit(f"Video desconocido: {v}. Opciones: {', '.join(VIDEOS)}")

    SALIDA.mkdir(exist_ok=True)
    print("Comprobando SSH con la Raspberry de ns-3...")
    if "PARADO" not in ssh("sudo /usr/local/bin/dashlab-ns3 stop"):
        sys.exit("No se pudo usar SSH/sudo sin contraseña. Revisa el hotspot, la llave SSH y el archivo sudoers.")

    # Orden: run -> video -> traza -> algoritmo (si se corta antes, los datos quedan equilibrados)
    tareas = [(r, v, t, g) for r in range(a.desde, a.desde + a.runs)
              for v in a.videos for t in a.trazas for g in a.algoritmos]
    pendientes = [x for x in tareas if not destino_de(x[1], x[2], x[3], x[0]).exists()]
    print(f"{len(tareas)} pruebas en total, {len(pendientes)} pendientes "
          f"(~{len(pendientes) * 1.7 / 60:.1f} h estimadas)\n")

    duraciones = []
    fallos_seguidos = 0
    with sync_playwright() as p:
        navegador = p.chromium.launch(channel="chrome", headless=False,
                                      args=["--autoplay-policy=no-user-gesture-required"])
        try:
            for i, (run, video, traza, alg) in enumerate(pendientes, 1):
                print(f"[{i}/{len(pendientes)}] {datetime.now():%H:%M}  {video}  {traza}  {alg}  run {run}")
                estado, dur = una_prueba(navegador, video, traza, alg, run)
                if estado == "error_ns3" or estado.startswith("error"):
                    fallos_seguidos += 1
                    if not esperar_ns3():
                        print("\nSin conexión con ns-3 durante 1 h. Me detengo; relanza cuando vuelva la red.")
                        break
                    if fallos_seguidos >= 5:
                        print("\n5 fallos seguidos con la conexión OK. Me detengo para que revises el montaje.")
                        break
                    continue
                fallos_seguidos = 0
                duraciones.append(dur)
                restante = (len(pendientes) - i) * (sum(duraciones) / len(duraciones)) / 3600
                print(f"   -> {estado} en {dur / 60:.1f} min | quedan ~{restante:.1f} h")
        except KeyboardInterrupt:
            print("\nInterrumpido. Vuelve a lanzar el script para continuar donde se quedó.")
        finally:
            ssh("sudo /usr/local/bin/dashlab-ns3 stop")
            navegador.close()
    print(f"\nListo. Registro en {SALIDA / 'registro_pruebas.csv'}")


if __name__ == "__main__":
    main()
