# LLM-Kosten-Viewer (OpenRouter)

Zeigt, was deine LLM-Nutzung über OpenRouter kostet: pro App, pro Modell, pro Tag und pro Monat.
Weil Hermes Agent, mail-sort und andere Tools alle über OpenRouter laufen, siehst du hier alles an einem Ort.
Die Zahlen kommen direkt von OpenRouter. Das ist die echte Rechnung, keine Schätzung wie `hermes insights`.

Nur Python 3.9+, nichts zu installieren.

## Einrichten
1. **Management Key** erstellen: openrouter.ai → Settings → Management Keys. Den normalen API-Key brauchst du dafür nicht.
2. `cp .env.example .env && chmod 600 .env` und den Key eintragen. Optional `CHF_PER_USD`, wenn du Beträge in CHF willst.
3. **Pro App einen eigenen API-Key** anlegen, mit sprechendem Namen: `hermes`, `mail-sort`, `claude-code` usw.
   Nur so kann der Viewer die Kosten pro App trennen.
   - Hermes: den neuen Key in `/opt/data/.env` im `hermes-data`-Volume eintragen und den Container neu starten.
   - mail-sort: `OPENROUTER_API_KEY` in dessen `.env`.
   - Tipp: Jedem Key in OpenRouter ein Limit geben, dann kann keine App aus dem Ruder laufen.

## Benutzen
```bash
python3 llm_costs.py all          # holen + Übersicht + Dashboard (costs.html)
python3 llm_costs.py show --days 7
```
- `sync` speichert alles in `costs.db` (SQLite). OpenRouter liefert Tagesdaten nur für die **letzten 30 abgeschlossenen
  Tage**. Wenn du regelmässig synchronisierst, baut sich eine Historie über Monate auf.
- Was keinem aktuellen Key zugeordnet werden kann, zum Beispiel weil der Key gelöscht wurde, erscheint als „(ohne Zuordnung)“.
- Die Werte „heute / Woche / Monat“ pro Key enthalten den laufenden Tag. Die Tagesgrafik endet gestern.

## Automatisch (optional)
Am einfachsten per Cron auf deinem Server oder Mac, einmal täglich:
```cron
17 6 * * *  cd /pfad/zu/llm-costs && python3 llm_costs.py all >/dev/null 2>&1
```
Das `costs.html` kannst du lokal öffnen. Wenn du es auf deinem Server veröffentlichst, dann **nur hinter Login**
(z.B. Basic Auth in Traefik/Coolify), denn es zeigt deine Nutzung.

## Sicherheit
- Der Management Key kann Keys erstellen und löschen. Behandle ihn wie ein Admin-Passwort: nur hier verwenden,
  nie in Hermes oder in andere Apps.
- `.env`, `costs.db` und `costs.html` sind in `.gitignore`. Im Repo liegt nur die Vorlage `.env.example`.
- Das Tool liest nur. Es ruft ausschliesslich GET-Endpunkte auf und ändert nichts an deinem Account.
