#!/usr/bin/env python3
"""
orquestador_sintel.py
=====================

Ejecuta de forma desatendida la campaña con Sintel desde el PC cliente. Para cada repetición,
traza y algoritmo arranca NS-3 por SSH, reproduce el video en DASHLab con Playwright,
exporta el JSON de la sesión y detiene NS-3.

Uso
---
    python orquestador_sintel.py
    python orquestador_sintel.py --runs 1 --trazas traza_media --algoritmos bola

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
VIDEO = "sintel"
TRAZAS = ["traza_baja", "traza_media", "traza_alta"]
ALGORITMOS = ["bola", "throughput", "pensieve", "comyco", "fixed"]
FIXED_Q = 3                 # calidad para "Sin ABR" (0 = 400 kbps ... 3 = 3500 kbps)
RUNS = 30
TIEMPO_MAX_S = 850          # si el video no termina en este tiempo, la prueba se marca incompleta
SALIDA = Path("experimentos")


# --------------------------------------------------------------------------
# Funciones auxiliares
# --------------------------------------------------------------------------
def ssh(comando, timeout=90):
    """Ejecuta un comando en la Raspberry de NS-3 por SSH."""
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", NS3_SSH, comando],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout + r.stderr
    except Exception as exc:          # sin red de gestión, timeout, etc.
        return f"ERROR ssh: {exc}"


def esperar_ns3(max_min=60):
    """Si la Raspberry de NS-3 no responde, espera a que vuelva antes de continuar."""
    inicio = time.time()
    while "PARADO" not in ssh("sudo /usr/local/bin/dashlab-ns3 stop"):
        espera = (time.time() - inicio) / 60
        if espera > max_min:
            return False
        print(f"   ! Sin conexión con la Raspberry de ns-3 desde hace {espera:.0f} min. Reintentando en 60 s...")
        time.sleep(60)
    return True


def registrar(fila):
    """Añade una línea al registro de la campaña."""
    ruta = SALIDA / "registro_pruebas.csv"
    nuevo = not ruta.exists()
    with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(fila))
        if nuevo:
            w.writeheader()
        w.writerow(fila)


# --------------------------------------------------------------------------
# Ejecución de una prueba
# --------------------------------------------------------------------------
def una_prueba(navegador, traza, alg, run):
    """Ejecuta una prueba completa y devuelve su estado."""
    nombre = f"{traza}_{alg}_run{run:02d}"
    destino = SALIDA / traza / f"{alg}_run{run:02d}.json"
    incompletas = SALIDA / "incompletas" / traza
    t0 = time.time()

    salida = ssh(f"sudo /usr/local/bin/dashlab-ns3 start {traza} {run} {nombre}")
    if "LISTO" not in salida:
        print(f"   ! ns-3 no arrancó:\n{salida}")
        return "error_ns3", 0
    semilla = next((l for l in salida.splitlines() if "SEMILLA" in l), "")

    contexto = navegador.new_context(accept_downloads=True)   # contexto nuevo = sin caché
    pagina = contexto.new_page()
    errores_abr = []
    pagina.on("console", lambda m: errores_abr.append(m.text) if "Error ABR" in m.text else None)
    estado = "error_carga"
    try:
        params = f"?auto=1&abr={alg}&video={VIDEO}&traza={traza}&id={nombre}&q={FIXED_Q}"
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
        while time.time() < limite:
            estado = pagina.evaluate("window.DASHLAB_AUTO ? window.DASHLAB_AUTO.estado : 'sin_auto'")
            if estado == "fin" or estado.startswith("error"):
                break
            if time.time() - ultimo_aviso > 60:
                vt = pagina.evaluate("document.getElementById('video').currentTime")
                print(f"     ... {estado}, video en {vt:.0f} s de 300")
                ultimo_aviso = time.time()
            time.sleep(5)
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
    registrar({"fecha": datetime.now().isoformat(timespec="seconds"), "traza": traza, "algoritmo": alg,
               "run": run, "estado": estado, "duracion_s": round(duracion),
               "errores_abr": len(errores_abr), "semilla": semilla.strip(), "json": str(destino)})
    if errores_abr:
        print(f"   ! {len(errores_abr)} errores del servidor ABR (¿está encendido abr_server?)")
    return estado, duracion


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
def main():
    """Recorre todas las combinaciones de repetición, traza y algoritmo."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=RUNS, help="Número de repeticiones (1..N)")
    ap.add_argument("--desde", type=int, default=1, help="Primer Run")
    ap.add_argument("--trazas", nargs="+", default=TRAZAS)
    ap.add_argument("--algoritmos", nargs="+", default=ALGORITMOS)
    a = ap.parse_args()

    print("Comprobando SSH con la Raspberry de ns-3...")
    if "PARADO" not in ssh("sudo /usr/local/bin/dashlab-ns3 stop"):
        sys.exit("No se pudo usar SSH/sudo sin contraseña. Revisa la llave SSH y el archivo sudoers.")

    tareas = [(r, t, g) for r in range(a.desde, a.desde + a.runs) for t in a.trazas for g in a.algoritmos]
    pendientes = [x for x in tareas if not (SALIDA / x[1] / f"{x[2]}_run{x[0]:02d}.json").exists()]
    print(f"{len(tareas)} pruebas en total, {len(pendientes)} pendientes "
          f"(~{len(pendientes) * 6 / 60:.1f} h estimadas)\n")

    duraciones = []
    with sync_playwright() as p:
        navegador = p.chromium.launch(channel="chrome", headless=False,
                                      args=["--autoplay-policy=no-user-gesture-required",
                                            # que Chrome no frene la página si la ventana queda tapada,
                                            # minimizada o con la pantalla apagada/bloqueada
                                            "--disable-background-timer-throttling",
                                            "--disable-backgrounding-occluded-windows",
                                            "--disable-renderer-backgrounding",
                                            "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling"])
        try:
            fallos_seguidos = 0
            for i, (run, traza, alg) in enumerate(pendientes, 1):
                if not esperar_ns3():
                    print("\nLa Raspberry de ns-3 no responde desde hace 1 h. Se detiene la campaña;"
                          " vuelve a lanzar el script cuando esté disponible.")
                    break
                print(f"[{i}/{len(pendientes)}] {datetime.now():%H:%M}  {traza}  {alg}  run {run}")
                estado, dur = una_prueba(navegador, traza, alg, run)
                fallos_seguidos = 0 if estado in ("fin", "incompleta") else fallos_seguidos + 1
                if fallos_seguidos >= 5:
                    print("\n5 pruebas seguidas con error. Se detiene la campaña para revisar"
                          " (servidores encendidos, red, Chrome). Relanza el script para continuar.")
                    break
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
