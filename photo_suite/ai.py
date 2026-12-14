"""Riconoscimento carte PSA tramite modello vision su OpenRouter."""
import base64
import io
import json
import re

import requests
from PIL import Image

from . import core

API_URL = "https://openrouter.ai/api/v1/chat/completions"

PROMPT = """Analizza questa foto di una carta collezionabile gradata PSA (slab).
Determina se è il FRONTE (si vede l'illustrazione della carta e l'etichetta PSA con nome, numero e voto)
oppure il RETRO (si vede il retro della carta / il retro dell'etichetta con il numero di certificazione).
Rispondi SOLO con un oggetto JSON, senza testo aggiuntivo:
{"side": "front" | "back", "name": "nome del Pokemon/personaggio o null", "number": "numero carta o null",
 "serial": "numero di certificazione PSA completo (solo cifre) o null", "grade": "voto PSA o null"}"""


class AIError(Exception):
    pass


def _encode(path, max_side=1600):
    img = core.open_image(path)
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


def analyze_card(path, api_key, model):
    if not api_key:
        raise AIError("Chiave API OpenRouter mancante: inseriscila in Impostazioni.")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_encode(path)}"}},
        ]}],
        "temperature": 0,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
               "X-Title": "Photo Suite"}
    try:
        r = requests.post(API_URL, headers=headers, json=payload, timeout=60)
    except requests.RequestException as e:
        raise AIError(f"Connessione fallita: {e}") from e
    if r.status_code != 200:
        raise AIError(f"API {r.status_code}: {r.text[:200]}")
    text = r.json()["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise AIError(f"Risposta non valida: {text[:120]}")
    data = json.loads(m.group(0))
    serial = re.sub(r"\D", "", str(data.get("serial") or ""))
    number = re.sub(r"[^\w-]", "", str(data.get("number") or "").split("/")[0])
    return {
        "side": "back" if str(data.get("side", "")).lower().startswith("b") else "front",
        "name": (data.get("name") or "").strip() or None,
        "number": number or None,
        "serial": serial or None,
        "grade": str(data.get("grade") or "").strip() or None,
    }


def test_key(api_key, model):
    headers = {"Authorization": f"Bearer {api_key}"}
    r = requests.get("https://openrouter.ai/api/v1/key", headers=headers, timeout=15)
    if r.status_code != 200:
        raise AIError(f"Chiave non valida ({r.status_code})")
    return r.json().get("data", {})


def card_stem(info):
    name = core.sanitize(info.get("name") or "Unknown").replace(" ", "_")
    number = info.get("number") or "000"
    last3 = (info.get("serial") or "000")[-3:].zfill(3)
    return f"{name}_{number}_{last3}"


def group_cards(results):
    """results: {path: info}. Raggruppa per seriale; un retro senza nome eredita i dati dal fronte.
    Restituisce lista di dict {front, back, info}."""
    cards = {}
    orphans = []
    for path, info in results.items():
        if not info.get("serial"):
            orphans.append((path, info))
            continue
        card = cards.setdefault(info["serial"], {"front": None, "back": None, "info": {}})
        card[info["side"]] = path if not card[info["side"]] else card[info["side"]]
        for k in ("name", "number", "serial", "grade"):
            if info.get(k) and (not card["info"].get(k) or info["side"] == "front"):
                card["info"][k] = info[k]
    out = list(cards.values())
    for path, info in orphans:
        out.append({"front": path if info["side"] == "front" else None,
                    "back": path if info["side"] == "back" else None, "info": info})
    return out
