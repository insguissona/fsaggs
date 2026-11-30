"""
Versión para GitHub Actions: hace UNA comprobación y termina.
GitHub la ejecuta cada ~5 minutos, aunque tu PC esté apagado.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone
import requests

CREADOR = "marcusz"
UMBRAL = 15
PAGINAS_REFRESCO = 20            # páginas recientes que revisa para detectar islas nuevas
MAX_PAGINAS_INICIAL = 3000       # solo se usa si no existe mis_islas.json
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")   # viene de un "secret" de GitHub
ARCHIVO_ISLAS = "mis_islas.json"
ARCHIVO_ESTADO = "estado.json"

BASE = "https://api.fortnite.com"
API = BASE + "/ecosystem/v1/islands"
sesion = requests.Session()


def cargar(ruta, defecto):
    if os.path.exists(ruta):
        try:
            return json.load(open(ruta, encoding="utf-8"))
        except Exception:
            pass
    return defecto


def guardar(ruta, datos):
    json.dump(datos, open(ruta, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)


def get_json(url, **kw):
    for intento in range(4):
        r = sesion.get(url, timeout=20, **kw)
        if r.status_code == 429:
            time.sleep(5 * (intento + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("Demasiados 429")


def rastrear(max_paginas, islas):
    url, params, pagina = API, None, 0
    while url and pagina < max_paginas:
        data = get_json(url, params=params)
        for isla in data.get("data", []):
            if str(isla.get("creatorCode", "")).lower() == CREADOR.lower():
                islas[isla["code"]] = isla.get("title", isla["code"])
        pagina += 1
        nxt = (data.get("links") or {}).get("next")
        url = (BASE + nxt) if nxt and nxt.startswith("/") else nxt
        params = None
        time.sleep(0.2)


def ccu_actual(code):
    ahora = datetime.now(timezone.utc)
    desde = ahora - timedelta(minutes=30)
    data = get_json(
        f"{API}/{code}/metrics/minute/peak-ccu",
        params={"from": desde.isoformat(), "to": ahora.isoformat()},
    )
    valores = [p["value"] for p in data.get("intervals", []) if p.get("value") is not None]
    return valores[-1] if valores else None


def hora_madrid():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Madrid")).strftime("%H:%M")
    except Exception:
        return datetime.now().strftime("%H:%M")


def avisar(titulo, mensaje, code=None, prioridad="4", etiquetas="fire"):
    print(titulo, "-", mensaje)
    if not NTFY_TOPIC:
        print("Falta NTFY_TOPIC (secret de GitHub)")
        return
    cabeceras = {
        "Title": titulo.encode("utf-8"),
        "Priority": prioridad,
        "Tags": etiquetas,
        "Markdown": "yes",
    }
    if code:
        enlace = f"https://fortnite.gg/island?code={code}"
        cabeceras["Click"] = enlace                                   # tocar el aviso abre la isla
        cabeceras["Actions"] = f"view, Ver isla, {enlace}"            # botón bajo el aviso
    try:
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=mensaje.encode("utf-8"),
            headers=cabeceras,
            timeout=15,
        )
    except requests.RequestException as e:
        print("Error enviando aviso:", e)


def aviso_bonito(code, titulo, ccu):
    if ccu >= 50:
        emoji, frase, prio, tags = "🚀", "¡Tu isla está explotando!", "5", "rocket,tada"
    elif ccu >= 30:
        emoji, frase, prio, tags = "⚡", "¡Está subiendo fuerte!", "4", "zap,chart_with_upwards_trend"
    else:
        emoji, frase, prio, tags = "🔥", "¡Se está llenando!", "4", "fire"
    cuerpo = (
        f"{frase}\n\n"
        f"👥 **{ccu} jugadores** ahora mismo\n"
        f"🎯 Umbral: {UMBRAL}\n"
        f"🕒 {hora_madrid()}\n\n"
        f"👉 Toca para abrir la isla"
    )
    avisar(f"{emoji} {titulo}", cuerpo, code=code, prioridad=prio, etiquetas=tags)


def main():
    islas = cargar(ARCHIVO_ISLAS, {})
    estado = cargar(ARCHIVO_ESTADO, {"avisado": {}})
    avisado = estado.setdefault("avisado", {})

    # Descubrir islas (completo la primera vez, luego solo las más nuevas)
    try:
        rastrear(PAGINAS_REFRESCO if islas else MAX_PAGINAS_INICIAL, islas)
        guardar(ARCHIVO_ISLAS, islas)
    except Exception as e:
        print("Error descubriendo islas:", e)

    if not islas:
        print("Sin islas encontradas")
        return

    for code, titulo in islas.items():
        try:
            ccu = ccu_actual(code)
        except Exception as e:
            print(f"Error con {code}:", e)
            continue
        print(f"{titulo}: {ccu}")
        if ccu is None:
            avisado[code] = False
        elif ccu > UMBRAL and not avisado.get(code):
            aviso_bonito(code, titulo, ccu)
            avisado[code] = True
        elif ccu <= UMBRAL:
            avisado[code] = False
        time.sleep(0.3)

    # "Latido" semanal: mantiene activo el repositorio para que GitHub no pause el programa
    estado["semana"] = datetime.now(timezone.utc).strftime("%G-W%V")
    guardar(ARCHIVO_ESTADO, estado)


if __name__ == "__main__":
    main()
