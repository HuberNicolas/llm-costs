<div align="center">

# LLM Costs

**See what LLM calls via OpenRouter cost per app, model and day, with SQLite history and an HTML dashboard**

![Python](https://img.shields.io/badge/Python-3.9+-3776AB?logo=python&logoColor=white)
![OpenRouter](https://img.shields.io/badge/OpenRouter-API-6467F2)
![SQLite](https://img.shields.io/badge/SQLite-history-003B57?logo=sqlite&logoColor=white)
![Dependencies](https://img.shields.io/badge/Dependencies-none-brightgreen)
![License](https://img.shields.io/badge/License-MIT-yellow)

[Quick start](#quick-start) · [Usage](#usage) · [Automation](#automation) · [Security](#security)

</div>

LLM Costs shows what your LLM use via OpenRouter costs: per app, per model, per day and per month. Hermes Agent,
mail-sort and my other tools all call models through OpenRouter, so all costs are in one place. The numbers come from
OpenRouter itself. They are the real bill, not an estimate like `hermes insights`.

## Features

- 🔑 **Costs per app**: one OpenRouter API key per app, and the viewer splits the costs by key
- 🧠 **Costs per model** and per day, with totals for today, this week and this month
- 🗄️ **History beyond 30 days**: each sync stores the daily data in a local SQLite file
- 🖥️ **Terminal overview** and a static **HTML dashboard** (`costs.html`)
- 💱 **Optional CHF amounts** with a fixed exchange rate
- 👀 **Read-only**: only GET requests, nothing in your account changes
- 📦 **No dependencies**: only the Python standard library

> [!NOTE]
> Written in December 2026 to keep track of the costs of my agents.

## Quick start

Requirements: Python 3.9 or newer and an OpenRouter account. Nothing to install.

1. Clone the repository:

   ```bash
   git clone git@github.com:HuberNicolas/llm-costs.git
   ```

   ```bash
   cd llm-costs
   ```

2. Create a **management key**: openrouter.ai → Settings → Management Keys. A normal API key does not work.

3. Copy the template and enter the key:

   ```bash
   cp .env.example .env && chmod 600 .env
   ```

   Set `CHF_PER_USD` (for example `0.80`) if you want amounts in CHF.

4. Fetch the data, print the overview and build the dashboard:

   ```bash
   python3 llm_costs.py all
   ```

5. Create **one API key per app** in OpenRouter, with a clear name such as `hermes`, `mail-sort` or `claude-code`.
   Only then can the viewer split the costs per app.
   - Hermes: put the new key into `/opt/data/.env` in the `hermes-data` volume and restart the container.
   - mail-sort: `OPENROUTER_API_KEY` in its `.env`.
   - Give each key a limit in OpenRouter, so no app can run away with your credit.

## Usage

```text
python3 llm_costs.py {sync,show,html,all} [--days DAYS] [--db DB] [-o OUT] [--env ENV]
```

| Command | Meaning |
|---|---|
| `sync` | Fetch the data from OpenRouter and store it in `costs.db` |
| `show` | Print the overview in the terminal |
| `html` | Build the dashboard `costs.html` |
| `all` | `sync`, then `show`, then `html` |

| Argument | Default | Meaning |
|---|---|---|
| `--days` | `30` | Period of the overview in days |
| `--db` | `costs.db` | SQLite file |
| `-o`, `--out` | `costs.html` | Dashboard file |
| `--env` | `.env` | File with the management key |

- OpenRouter gives daily data only for the **last 30 completed days**. If you sync regularly, the database builds up
  a history over months.
- Costs that belong to no current key, for example because the key was deleted, show as "(unassigned)".
- The values for today, this week and this month per key include the current day. The daily chart ends yesterday.

## Automation

The easiest way is a daily cron job on your server or computer:

```cron
17 6 * * *  cd /path/to/llm-costs && python3 llm_costs.py all >/dev/null 2>&1
```

Open `costs.html` locally. If you publish it on a server, put it **behind a login** (for example Basic Auth in
Traefik or Coolify), because it shows your usage.

## Security

- The management key can create and delete API keys. Treat it like an admin password: use it only here, never in
  Hermes or other apps.
- `.env`, `costs.db` and `costs.html` are in `.gitignore`. The repository contains only the template `.env.example`.

## License

The code is licensed under the [MIT License](LICENSE).

## Author

Nicolas Huber · [GitHub](https://github.com/HuberNicolas) · nicolas.huber.dev@gmail.com
