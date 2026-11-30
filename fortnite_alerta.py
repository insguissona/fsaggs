"""
Avisa a tu móvil cuando CUALQUIER isla de tu cuenta (creador "marcusz") supera
un umbral de jugadores. No hace falta poner códigos de isla: las descubre solas.
Usa la API pública de Epic (sin clave). Requiere:  pip install requests
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone
import requests

# ================== CONFIGURACIÓN ==================
CREADOR = "marcusz"                    # tu código de creador
UMBRAL = 15                            # avisa cuando una isla tiene MÁS de 15 jugadores
INTERVALO_SEG = 120                    # cada cuánto comprueba los jugadores
NTFY_TOPIC = "marcuszislasvintvint"    # inventa uno largo y único (tu canal privado)
REFRESCO_ISLAS_SEG = 3600              # cada cuánto busca islas nuevas tuyas
PAGINAS_REFRESCO = 40                  # páginas recientes a revisar en cada refresco
MAX_PAGINAS_INICIAL = 3000             # tope del primer rastreo completo
CACHE = "mis_islas.json"
# ===================================================

BASE = "https://api.fortnite.com"
API = BASE + "/ecosystem/v1/islands"
nombres = {}
sesion = requests.Session()


def get_json(url, **kw):
    for intento in range(4):
        r = sesion.get(url, timeout=20, **kw)
        if r.status_code == 429:           # límite de peticiones: espera y reintenta
            time.sleep(5 * (intento + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("Demasiados 429 (límite de la API)")


def es_mia(isla):
    return str(isla.get("creatorCode", "")).lower() == CREADOR.lower()


def rastrear(max_paginas, encontradas):
    """Recorre el catálogo (islas más nuevas primero) y guarda las de tu creador."""
    url, params, pagina = API, None, 0
    while url and pagina < max_paginas:
        data = get_json(url, params=params)
        for isla in data.get("data", []):
            if es_mia(isla):
                encontradas[isla["code"]] = isla.get("title", isla["code"])
        pagina += 1
        if pagina % 50 == 0:
            print(f"  ...{pagina} páginas revisadas, {len(encontradas)} islas tuyas")
        nxt = (data.get("links") or {}).get("next")
        url = (BASE + nxt) if nxt and nxt.startswith("/") else nxt
        params = None
        time.sleep(0.25)
    return encontradas


def descubrir(primera_vez):
    islas = {}
    if os.path.exists(CACHE):
        islas = json.load(open(CACHE, encoding="utf-8"))
    paginas = MAX_PAGINAS_INICIAL if (primera_vez and not islas) else PAGINAS_REFRESCO
    if primera_vez and not islas:
        print("Primer rastreo del catálogo para encontrar tus islas (puede tardar varios minutos)...")
    try:
        rastrear(paginas, islas)
    except Exception as e:
        print("Error al descubrir islas:", e)
    json.dump(islas, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return islas


def ccu_actual(code):
    ahora = datetime.now(timezone.utc)
    desde = ahora - timedelta(minutes=30)
    data = get_json(
        f"{API}/{code}/metrics/minute/peak-ccu",
        params={"from": desde.isoformat(), "to": ahora.isoformat()},
    )
    puntos = [p for p in data.get("intervals", []) if p.get("value") is not None]
    return puntos[-1]["value"] if puntos else None


def avisar(titulo, mensaje):
    print(titulo, "-", mensaje)
    try:
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=mensaje.encode("utf-8"),
            headers={"Title": titulo.encode("utf-8"), "Priority": "high", "Tags": "fire"},
            timeout=15,
        )
    except requests.RequestException as e:
        print("Error enviando aviso:", e)


def main():
    islas = descubrir(primera_vez=True)
    if not islas:
        avisar("Sin islas", f"No encontré islas públicas del creador '{CREADOR}'. Revisa el nombre.")
        return
    avisar("Alerta activada", f"Vigilando {len(islas)} islas de {CREADOR}. Umbral: {UMBRAL}.")
    avisado = {}
    ultimo_refresco = time.time()
    while True:
        if time.time() - ultimo_refresco > REFRESCO_ISLAS_SEG:
            islas = descubrir(primera_vez=False)
            ultimo_refresco = time.time()
        for code, titulo in islas.items():
            try:
                ccu = ccu_actual(code)
            except Exception as e:
                print(f"Error con {code}:", e)
                continue
            if ccu is None:
                avisado[code] = False
                continue
            print(f"{datetime.now():%H:%M:%S}  {titulo}: {ccu}")
            if ccu > UMBRAL and not avisado.get(code):
                avisar(f"🔥 {titulo}", f"{ccu} jugadores ahora mismo (umbral {UMBRAL})")
                avisado[code] = True
            elif ccu <= UMBRAL:
                avisado[code] = False
            time.sleep(0.3)
        time.sleep(INTERVALO_SEG)


if __name__ == "__main__":
    main()
