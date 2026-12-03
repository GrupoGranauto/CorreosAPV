# 📅 Servicio de Invitaciones de Calendario APV

Envía una invitación de calendario (correo HTML + `.ics` con botones Sí/No/Quizás) al Asesor Profesional de Ventas (APV) cada vez que se agenda una cita en Kommo, y junto con ella un WhatsApp al APV pidiéndole que revise su correo.

## Cómo funciona

```
Kommo (lead con la casilla "cita agendada", campo 1895392)
   │  webhook (el mismo de prospectos)
   ▼
Apps Script "prospectos" de la hoja Leads-Kommo-Seekop
   doPost (Prospectos-Sekoop.gs) ──► procesarCitas_K (Citas-Calendar.gs)
                                      ├─► hoja "Citados" (fila nueva)
                                      └─► hoja "Calendar": casilla L = ✔, estado M = "Esperando..."
                                             ▲  ARRAYFORMULA sobre Citados (APV, correo, fecha, etc.)
                                             │
Coolify: worker.py (cada 15 s) ──────────────┘  lee filas con L = ✔ y M ≠ "Enviado"
   ├─► Gmail API ──► correo al APV ──► M = "Enviado ✓ — fecha"
   └─► WhatsApp (plantilla cita_agendada_asesor) al teléfono del APV en "Datos APV"
                                    ──► M = "Enviado ✓ — fecha · WhatsApp ✓"
```

- **Remitente:** la cuenta autorizada por OAuth, hoy `notificaciones@autoinsights.mx` (desde el 3-dic-2026; antes `bdccenter@grupogranauto.mx`). Gmail reconoce el `.ics` y muestra **"Añadir al calendario"**; el organizador del evento es esa misma cuenta.
- **Zona horaria:** el worker interpreta fecha/hora con la zona de la hoja (Archivo › Configuración; hoy `America/Hermosillo`).
- **Citas pasadas:** no se envían; se marcan `Omitido — la cita ya pasó` y se desmarca la casilla.
- **Errores:** se escriben en M como `ERROR: ...` y se desmarca la casilla. Para reintentar, corrige el dato y vuelve a marcar la casilla.
- **WhatsApp:** sale después del correo, desde el número de GranAuto - AutoInsights (el mismo de WebHook-Seekop). El teléfono se busca en "Datos APV" por `CORREO` (y por `APV_KOMMO` si no aparece). Si falla, el correo queda igual como enviado y M dice por qué, p. ej. `· WhatsApp ✗ sin teléfono en Datos APV`. No se reintenta solo.

## Switches (pestaña "Avisos")

En la tabla **Tipo | Estado** de la pestaña "Avisos" (la misma de los masivos de WebHook-Seekop y DealerOn):

| Casilla | Qué controla |
|---|---|
| **Correos Citas APV** | Si se mandan las invitaciones. Apagada, las filas se quedan pendientes y salen al volver a encenderla; las citas que ya pasaron se omiten. |
| **Mensajes Citas APV** | Si junto con cada invitación se manda el WhatsApp al APV. |

Se leen cada minuto. Si falta la fila, ese envío queda encendido.
- **Por qué Gmail API y no SMTP:** se eligió cuando corría en Railway (bloqueaba SMTP en planes sin costo); la Gmail API usa HTTPS y sigue funcionando igual en Coolify.

## Archivos

| Archivo | Qué hace |
|---|---|
| `main.py` | FastAPI: arranca el worker en segundo plano, expone `/`, `/health` y `POST /webhook` (envío directo con `X-API-Key`). |
| `worker.py` | Lee la hoja "Calendar" y procesa las filas pendientes. También corre solo: `python worker.py`. |
| `mailer.py` | Arma el correo (texto, HTML con logo, `.ics`) y lo envía por Gmail API. |
| `avisos.py` | Lee los switches de "Avisos", busca el teléfono del APV en "Datos APV" y manda el WhatsApp. |
| `apps_script/Citas-Calendar.gs` | **Copia de lo que está en producción**: recepción de citas dentro del Apps Script "prospectos" (ver abajo). |
| `appsscript.js` | Versión original e independiente del receptor (su propio `doPost`). **Ya no se usa**: se deja como referencia. |
| `configurar_railway.py` | Autoriza la cuenta remitente y manda una prueba (`auth`, `prueba`). Los pasos `railway`/`todo` subían a Railway, que ya no existe. |
| `test_webhook.py` | Prueba manual de `POST /webhook`. |

## Despliegue (Coolify)

- App **Invitaciones Citas APV** en el proyecto **BDC** del Coolify de Auto Insights (`https://vps.autoinsights.mx`), desde `GrupoGranauto/CorreosAPV` rama `main` (cada push redeploya). Build pack Railpack, puerto 8000.
- URL: `https://citas-apv.apps.autoinsights.mx` (noindex) — `/health` muestra el estado del worker y de Gmail.
- Historia: corrió en Railway (proyecto *APV Calendars*) hasta que se retiró Railway en oct-2026 sin migrarlo; se reactivó en Coolify el 3-dic-2026.

### Variables

Todas solo **Runtime** (ninguna en Buildtime, para que los secretos no queden en la imagen).

| Variable | Descripción |
|---|---|
| `GMAIL_SENDER` | Cuenta que autorizó OAuth (dueña del refresh token). |
| `GMAIL_FROM` | Remitente visible (opcional). Si es distinto de `GMAIL_SENDER`, debe estar verificado como "Enviar como" en esa cuenta; si no, Gmail lo reemplaza por `GMAIL_SENDER`. Por eso hoy los dos son `notificaciones@autoinsights.mx`. |
| `GMAIL_CLIENT_ID` / `GMAIL_CLIENT_SECRET` | Cliente OAuth "App de escritorio" (Google Cloud › proyecto `gasme-bi` › Google Auth Platform › Clientes › *APV Calendars Railway*). |
| `GMAIL_REFRESH_TOKEN` | Token de la cuenta remitente (scope `gmail.send`). |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | JSON de la cuenta de servicio con edición en la hoja (`autoinsights@base-maestra-gn...`). Interpolación **literal**. |
| `API_SECRET_KEY` | Clave para `POST /webhook`. |
| `META_ACCESS_TOKEN` | Token de la API de WhatsApp (el mismo de WebHook-Seekop). Sin él no se manda el WhatsApp. |
| `META_PHONE_NUMBER_ID` | Opcional; por defecto `1554017081120795` (+52 662 462 4947, GranAuto - AutoInsights). |
| `WA_TEMPLATE_CITA` | Opcional; por defecto `cita_agendada_asesor` (Utilidad, es_MX, 3 variables: nombre, fecha y hora, correo). |
| `PORT` | `8000` (el puerto expuesto en Coolify). |
| `SPREADSHEET_ID`, `SHEET_NAME`, `WORKER_INTERVAL_SECONDS`, `WORKER_ENABLED`, `DEFAULT_TIMEZONE` | Opcionales (ver `.env.example`). |

### Reautorizar o cambiar remitente

1. Genera el token (abre el consentimiento de Google y lo guarda en `~/.apv_calendars/gmail_token.json`):
   ```bash
   python configurar_railway.py auth --client ~/.apv_calendars/oauth_client.json --cuenta remitente@grupogranauto.mx
   ```
2. Opcional, prueba: `python configurar_railway.py prueba --para tu@correo`.
3. Captura los valores en Coolify (app → Environment Variables) **sin pegarlos en chats ni archivos**. En PowerShell cada comando deja un valor en el portapapeles:
   ```powershell
   (Get-Content "$HOME\.apv_calendars\gmail_token.json" -Raw | ConvertFrom-Json).refresh_token | Set-Clipboard
   ```
   (igual con `.client_id` y `.client_secret`). Luego **Redeploy**.

## Estructura de "Calendar"

A `APV` · B `Nombre` · C `Apellido` · D `Contacto cliente` · E `Unidad de interés` · F `Agencia de cita` · G `Agencia Sekoop` (no se usa) · H `BDC Responsable` · I `Día de cita` · J `Hora de Cita` · K `Email APV` · L `Enviar` (casilla) · M `Estado Envío`

A–K vienen del ARRAYFORMULA en `Calendar!A2` (el correo del APV sale de `Datos APV`, columna `CORREO`, buscando por `APV_KOMMO`). L y M las escriben Apps Script y el worker.

## Apps Script (Kommo → Sheets)

La hoja solo tiene **un** proyecto de Apps Script ("prospectos") y un proyecto solo puede tener **un** `doPost`. Por eso la recepción de citas vive dentro de ese proyecto, junto con la de prospectos:

- `Citas-Calendar.gs` (copia en `apps_script/`): constantes y `procesarCitas_K(leads)`. Solo toma el lock del script cuando un lead trae la casilla "cita agendada"; no duplica leads (Script Properties `cita_lead_<id>` + búsqueda en "Citados").
- `Prospectos-Sekoop.gs` (no está en este repo): su `doPost`, justo después de `const leads = _extractLeads(payload);` y antes de sus `return`, llama:
  ```js
  try {
    procesarCitas_K(leads);
  } catch (citasErr) {
    console.error('Citas: ' + citasErr);
  }
  ```
  Así una falla de citas no afecta el registro de prospectos.
- Publicado en la implementación **"cambio a vps"** (versión 48, 3-dic-2026). Para cambios: **Implementar › Gestionar implementaciones › lápiz › Versión nueva**, así la URL del webhook en Kommo no cambia.

> Antecedente: en agosto de 2026 (versión 46) el `doPost` de prospectos reemplazó al de citas y la hoja "Citados" dejó de recibir filas (última: 3-ago-2026). Si alguien vuelve a reemplazar `Prospectos-Sekoop.gs`, hay que conservar la llamada a `procesarCitas_K`.
