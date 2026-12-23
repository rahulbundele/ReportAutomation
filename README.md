# Report Automation

Generates the **Data Load** (overnight jobs) and **Data Streaming** (health) reports.

## Prerequisites (Windows)

- Python 3.9+ (3.12 tested), added to PATH: `python --version`
- Git
- Outlook desktop (only for `--send` / `--draft`)

## Setup on a new machine

1. Clone and enter the project:

   ```powershell
   git clone <repo-url> ReportAutomation
   cd ReportAutomation
   ```

2. Create a `.env` file in the project root (it is git-ignored, so it is not in the clone):

   ```
   GRAFANA_USERNAME=your-user
   GRAFANA_PASSWORD=your-password

   CIA_CONTROLM_BASE_URL=https://<host>:8443/automation-api
   CIA_CONTROLM_TOKEN=<token>
   # or instead of the token:
   # CIA_CONTROLM_USERNAME=...
   # CIA_CONTROLM_PASSWORD=...
   ```

3. Run the setup script once:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```

   It creates `.venv`, installs the app and its dependencies, downloads Playwright's Chromium,
   creates launchers in `bin\`, and adds `bin\` to your **user** PATH (no admin needed).

4. **Open a new terminal** (PATH changes only apply to new terminals).

## Running

Works from any directory, no venv activation needed:

```powershell
data-load-report
data-streaming-report
```

Options for `data-streaming-report`:

| Option | Meaning |
| --- | --- |
| `--date YYYY-MM-DD` | Day to report on (default: yesterday) |
| `--no-open` | Don't open the HTML report in the browser |
| `--send` | Email the report through Outlook (`config/email.json`) |
| `--draft` | Open the email in Outlook without sending |

HTML reports are saved in `output\`; load history in `data\history\`.

## Configuration

JSON files in `config\` define jobs, Elastic indexes, streaming applications and email settings.
Edit them directly; no reinstall is needed.

## Notes

- First Kibana use opens a browser for OAuth login; the token is cached in `~\.error_analysis`.
- If `.ps1` scripts are blocked, use the `-ExecutionPolicy Bypass` command above.
- To remove: delete the project folder and remove its `bin` entry from your user PATH
  (Settings > System > About > Advanced system settings > Environment Variables).
- Re-running `setup.ps1` is safe; it only adds what's missing.
