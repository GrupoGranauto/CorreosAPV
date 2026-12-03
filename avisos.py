"""
Switches y WhatsApp de las citas, leídos del mismo Sheet que "Calendar".

Pestaña "Avisos" (la misma que usan WebHook-Seekop y el worker de DealerOn),
tabla Tipo | Estado (casillas), ubicada por texto y no por celdas fijas:
    "Correos Citas APV"  -> manda la invitación por correo.
    "Mensajes Citas APV" -> junto con el correo, manda un WhatsApp al APV
                            pidiéndole que revise su correo.
Casilla marcada = se envía. Si falta la fila, ese envío queda ENCENDIDO.
Se lee con cache de 60 s; si una lectura falla se usa la última buena.

El teléfono del APV sale de la pestaña "Datos APV" (columnas CORREO y
TELEFONO, con APV_KOMMO como respaldo para buscar por nombre).
"""
import logging
import os
import re
import time
import unicodedata

import requests

logger = logging.getLogger("apv_calendars.avisos")

CONTROL_TAB = os.getenv("CONTROL_TAB", "Avisos")
DIRECTORIO_TAB = os.getenv("DIRECTORIO_TAB", "Datos APV")
ETIQUETA_CORREOS = "Correos Citas APV"
ETIQUETA_WHATSAPP = "Mensajes Citas APV"
CONTROL_TTL = 60          # segundos
DIRECTORIO_TTL = 300      # segundos

META_ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN", "").strip()
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "1554017081120795")  # +52 662 462 4947 (GranAuto - AutoInsights)
META_API_VERSION = os.getenv("META_API_VERSION", "v20.0")
WA_TEMPLATE_CITA = os.getenv("WA_TEMPLATE_CITA", "cita_agendada_asesor")      # 3 variables: nombre, fecha, correo

_VALORES_ENCENDIDO = {"true", "verdadero", "si", "1", "x", "on", "encendido", "activo"}

_control_cache = {"data": None, "ts": 0.0}
_directorio_cache = {"data": None, "ts": 0.0}


def whatsapp_configurado() -> bool:
    return bool(META_ACCESS_TOKEN and META_PHONE_NUMBER_ID)


def normalizar(texto) -> str:
    s = unicodedata.normalize("NFKD", str(texto if texto is not None else ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.lower().split())


def normalizar_telefono(valor):
    """Número de WhatsApp de México (52 + 10 dígitos) o None si no lo parece."""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    digitos = re.sub(r"\D", "", str(valor if valor is not None else ""))
    if len(digitos) == 10:
        return "52" + digitos
    if len(digitos) == 12 and digitos.startswith("52"):
        return digitos
    if len(digitos) == 13 and digitos.startswith("521"):
        return "52" + digitos[3:]
    return None


def nombre_saludo(apv: str) -> str:
    partes = str(apv or "").split()
    return partes[0].title() if partes else "Asesor"


# ---------------------------------------------------------------- switches
def _a_bool(valor) -> bool:
    if isinstance(valor, bool):
        return valor
    return normalizar(valor) in _VALORES_ENCENDIDO


def _buscar(vals, etiqueta):
    objetivo = normalizar(etiqueta)
    for r, fila in enumerate(vals):
        for c, v in enumerate(fila):
            if normalizar(v) == objetivo:
                return r, c
    return None


def _leer_switch(vals, etiqueta) -> bool:
    pos = _buscar(vals, etiqueta)
    if pos is None:
        return True
    r, c = pos
    col_estado = c + 1
    estado = _buscar(vals, "Estado")
    if estado is not None and estado[0] < r:
        col_estado = estado[1]
    fila = vals[r]
    return _a_bool(fila[col_estado] if col_estado < len(fila) else "")


def parsear_control(vals) -> dict:
    return {
        "correos": _leer_switch(vals, ETIQUETA_CORREOS),
        "whatsapp": _leer_switch(vals, ETIQUETA_WHATSAPP),
    }


def leer_control(spreadsheet, forzar: bool = False) -> dict:
    """{"correos": bool, "whatsapp": bool} según la pestaña Avisos."""
    from gspread.utils import ValueRenderOption

    entrada = _control_cache["data"]
    if entrada is not None and not forzar and (time.time() - _control_cache["ts"]) < CONTROL_TTL:
        return entrada
    try:
        vals = spreadsheet.worksheet(CONTROL_TAB).get_values(value_render_option=ValueRenderOption.unformatted)
        data = parsear_control(vals)
    except Exception as err:
        logger.error(f"No se pudo leer la pestaña {CONTROL_TAB}: {type(err).__name__}: {err}")
        return entrada if entrada is not None else {"correos": True, "whatsapp": True}
    if data != entrada:
        logger.info(f"[control] {ETIQUETA_CORREOS}={'ON' if data['correos'] else 'OFF'}, "
                    f"{ETIQUETA_WHATSAPP}={'ON' if data['whatsapp'] else 'OFF'} (pestaña {CONTROL_TAB})")
    _control_cache["data"], _control_cache["ts"] = data, time.time()
    return data


# --------------------------------------------------------------- directorio
def parsear_directorio(registros) -> dict:
    """{"correo": {...}, "nombre": {...}} -> teléfono normalizado o None."""
    por_correo, por_nombre = {}, {}
    for r in registros:
        tel = normalizar_telefono(r.get("TELEFONO", ""))
        correo = str(r.get("CORREO", "")).strip().lower()
        nombre = normalizar(r.get("APV_KOMMO", ""))
        if correo and (tel or correo not in por_correo):
            por_correo[correo] = tel
        if nombre and (tel or nombre not in por_nombre):
            por_nombre[nombre] = tel
    return {"correo": por_correo, "nombre": por_nombre}


def leer_directorio(spreadsheet) -> dict:
    entrada = _directorio_cache["data"]
    if entrada is not None and (time.time() - _directorio_cache["ts"]) < DIRECTORIO_TTL:
        return entrada
    try:
        data = parsear_directorio(spreadsheet.worksheet(DIRECTORIO_TAB).get_all_records())
    except Exception as err:
        logger.error(f"No se pudo leer la pestaña {DIRECTORIO_TAB}: {type(err).__name__}: {err}")
        return entrada if entrada is not None else {"correo": {}, "nombre": {}}
    _directorio_cache["data"], _directorio_cache["ts"] = data, time.time()
    return data


def telefono_apv(directorio: dict, email: str, apv: str):
    tel = directorio["correo"].get(str(email or "").strip().lower())
    return tel or directorio["nombre"].get(normalizar(apv))


# ----------------------------------------------------------------- WhatsApp
def enviar_whatsapp_cita(telefono: str, apv: str, fecha_hora: str, email: str):
    """Manda la plantilla WA_TEMPLATE_CITA. Regresa (ok, error)."""
    if not whatsapp_configurado():
        return False, "falta META_ACCESS_TOKEN"
    url = f"https://graph.facebook.com/{META_API_VERSION}/{META_PHONE_NUMBER_ID}/messages"
    parametros = [nombre_saludo(apv), fecha_hora, email]
    payload = {
        "messaging_product": "whatsapp",
        "to": telefono,
        "type": "template",
        "template": {
            "name": WA_TEMPLATE_CITA,
            "language": {"code": "es_MX"},
            "components": [{
                "type": "body",
                "parameters": [{"type": "text", "text": str(p).strip() or "N/D"} for p in parametros],
            }],
        },
    }
    try:
        res = requests.post(
            url,
            headers={"Authorization": f"Bearer {META_ACCESS_TOKEN}", "Content-Type": "application/json"},
            json=payload,
            timeout=20,
        )
    except requests.RequestException as err:
        return False, f"{type(err).__name__}: {err}"
    if res.status_code == 200:
        return True, None
    try:
        detalle = res.json().get("error", {})
        error = f"HTTP {res.status_code} ({detalle.get('code')}): {detalle.get('message')}"
    except ValueError:
        error = f"HTTP {res.status_code}"
    return False, error
