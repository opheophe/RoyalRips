# RoyalRips

RoyalRips is a self-hosted Royal Road library manager. It checks books for new
chapters, fetches the chapter HTML and images, builds EPUBs, and keeps the whole
library readable and editable in a browser.

The app is a FastAPI web application styled after JFTools. The old desktop and
headless entry points are gone; the Scheduler tab now runs the automatic fetch,
backup and update checks.

Royal Road sits behind Cloudflare, so the scraper uses
[`curl_cffi`](https://github.com/lexiforest/curl_cffi) to impersonate a browser's
TLS handshake; plain `urllib`/`httpx` requests get a "Just a moment…" challenge.

## Features

- **Books** — add books from a Royal Road URL, edit metadata, filter by status
  and badge, refresh info, fetch the cover, clone, rebuild or download the EPUB,
  and delete with confirmation. A single click selects a book; a double-click
  opens its chapters. Click any column header to sort: first ascending, then
  descending, then off. Multiple columns can be active at once, the newest click
  has priority, and the filters and sort order are remembered in the browser.
- **Chapters** — fetch the chapter list, fetch missing content, hide or unhide,
  tag, rename, reorder, delete, preview the formatting and read chapters in the
  browser. The search filter, hidden-chapter toggle and click-to-sort headers
  persist per browser.
- **Editor** — edit a chapter's stored HTML with a split source and rendered
  preview. Both sides are editable: type raw HTML in the source pane, or click
  the rendered pane and use the formatting toolbar for bold, italic, headings,
  paragraphs, quotes and links. Switch to a source-only or preview-only view at
  any time. Saving writes the file and rebuilds the EPUB.
- **Logs** — per-area logs (Books, Scheduler, Backup, Web, Events, Errors and crashes).
  The list and the open file refresh when the tab is opened; there is no live
  tail.
- **Scheduler** — automatic "check and fetch", single-book fetch, backup and
  update check jobs. Frequencies include minutes, hours, daily, weekly and
  **On launch**. Definitions live in `schedules.json`.
- **Settings** — fetch delay, rows per page, timezone, notifications, backup
  retention, account username and password. Backup timing and startup fetching
  belong to the Scheduler, not to Settings. Backups zip the library plus
  `Settings.ini`, `web.json` and `schedules.json`, and can be restored with
  **Import backup**.
- **About** — version, build time, GitHub links, update check and changelog.
- **Notifications** — durable task results in the bell menu and toasts, with
  details and links back to the relevant page.

## Requirements

- Python 3.13
- Or Docker

## Run locally

```powershell
.\run.bat
```

`run.bat` creates `.venv` and installs `requirements.txt` on the first run, then
starts the app and opens a browser on Windows. To use an existing environment
instead:

```powershell
py -3.13 -m pip install -r requirements.txt
py -3.13 -m royalrips --host 0.0.0.0 --port 8098
```

The app listens on **http://localhost:8098**. The server binds to `0.0.0.0` so
you can also reach it from other machines on the network; drop `--host 0.0.0.0`
to listen on localhost only.

On the first run the browser shows a **First run** page. Choose the username and
a password of at least 8 characters. The password is stored as a scrypt hash in
`web.json`; the session secret is kept in `.secret_key` so restarts do not sign
everyone out. Login works from any address; five failed attempts lock that
client out for 15 minutes.

A brand-new install also seeds three Scheduler definitions so the library stays
current without extra setup:

| Operation | Frequency |
| --- | --- |
| Create a backup | Daily at 02:00 |
| Check and fetch all active books | Daily at 03:00 |
| Check for updates | Every 30 minutes, silent unless a new release exists |

Existing installs are never seeded or migrated; their `schedules.json` is left
exactly as it is. The update check only writes a notification when a newer
release is available.

## Docker

The image is published to `ghcr.io/opheophe/royalrips` for `linux/amd64` and
`linux/arm64`.

```yaml
services:
  royalrips:
    image: ghcr.io/opheophe/royalrips:latest
    container_name: royalrips
    ports:
      - "8098:8098"
    volumes:
      - ./data:/data
    environment:
      - TZ=Europe/Stockholm
      - ROYALRIPS_TIMEZONE=Europe/Stockholm
      # Optional first-run bootstrap. Create the login in the browser instead
      # when these are left unset.
      # - ROYALRIPS_USERNAME=admin
      # - ROYALRIPS_PASSWORD=change-me-now
    restart: unless-stopped
```

Save it as `compose.yaml` next to a `data` folder and run:

```bash
docker compose up -d
```

The container stores everything under `/data`: the library folder (`books`),
`Settings.ini`, `web.json`, `schedules.json`, notifications, logs and backups.
Point the volume at an existing RoyalRips folder to keep the current library.
The app prefers an existing `Books` folder (capital B) when that is what the
mounted volume already contains, so older Windows installs keep working on a
case-sensitive Linux filesystem.

Available tags: `latest`, `edge` (main branch), semantic versions such as
`1.1.0` and `1.1`, and `sha-<commit>`.

### YAML configuration

The block above is the complete `compose.yaml`. The publish workflow is also
plain YAML; it lives in [`.github/workflows/release.yml`](.github/workflows/release.yml).

<details>
<summary><code>.github/workflows/release.yml</code></summary>

```yaml
name: Publish

on:
  push:
    branches: [main]
    tags: ["v*"]
  workflow_dispatch:

permissions:
  contents: write
  packages: write

env:
  IMAGE: ghcr.io/${{ github.repository }}

jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.13"

      - name: Build changelog
        run: |
          pip install -r requirements.txt
          python -m royalrips.web.changelog || echo "No release tags yet"

      - name: Resolve version
        id: version
        shell: bash
        run: |
          if [[ "${GITHUB_REF}" == refs/tags/v* ]]; then
            echo "value=${GITHUB_REF_NAME#v}" >> "$GITHUB_OUTPUT"
          else
            echo "value=edge-${GITHUB_SHA::12}" >> "$GITHUB_OUTPUT"
          fi

      - name: Set up QEMU
        uses: docker/setup-qemu-action@v3

      - name: Set up Buildx
        uses: docker/setup-buildx-action@v3

      - name: Log in to GHCR
        uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: Docker metadata
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: ${{ env.IMAGE }}
          tags: |
            type=semver,pattern={{version}}
            type=semver,pattern={{major}}.{{minor}}
            type=ref,event=tag
            type=raw,value=latest,enable=${{ startsWith(github.ref, 'refs/tags/v') }}
            type=raw,value=edge,enable=${{ github.ref == 'refs/heads/main' }}
            type=sha

      - name: Build and push
        uses: docker/build-push-action@v6
        with:
          context: .
          platforms: linux/amd64,linux/arm64
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          build-args: |
            ROYALRIPS_VERSION=${{ steps.version.outputs.value }}
          cache-from: type=gha
          cache-to: type=gha,mode=max

      - name: Create GitHub release
        if: startsWith(github.ref, 'refs/tags/v')
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          gh release create "$GITHUB_REF_NAME" \
            --repo "$GITHUB_REPOSITORY" \
            --title "$GITHUB_REF_NAME" \
            --generate-notes
```

</details>

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `ROYALRIPS_DATA_DIR` | program folder, `/data` in Docker | Root for the library and state files |
| `ROYALRIPS_HOST` | `0.0.0.0` | Bind address |
| `ROYALRIPS_PORT` | `8098` | HTTP port |
| `ROYALRIPS_TIMEZONE` | `Europe/Stockholm` | Scheduler timezone |
| `ROYALRIPS_USERNAME` / `ROYALRIPS_PASSWORD` | unset | Optional first-run bootstrap credentials |
| `ROYALRIPS_SECRET_KEY` | generated | Session signing key |
| `ROYALRIPS_COOKIE_SECURE` | `false` | Set `true` behind HTTPS |
| `ROYALRIPS_TRUST_PROXY` | `false` | Read `X-Forwarded-For` for the login lockout |
| `ROYALRIPS_NO_BROWSER` | unset | Set `1` to stop the launcher opening a browser |
| `ROYALRIPS_GITHUB_TOKEN` | unset | GitHub token so the About update check can read a private repo's releases |

Settings are stored in `Settings.ini`. The web app keeps the existing file
format and adds a `[Web]` section for rows per page, timezone, log retention and
notifications. The old `fetch_on_start`, `Backup.active` and
`Backup.days_between` keys may still exist in an existing file; they are ignored
now, because fetch and backup timing are Scheduler definitions.

## Library layout

```
data/
  books/
    books.xml
    <book id>/
      chapters.xml
      cover.jpg
      chapters/*.html
      images/*
      Author - Title.epub
  Backups/Backup YYYY-MM-DD HHMM.zip
  logs/
  Settings.ini
  web.json
  schedules.json
  notifications.json
```

Writes use a shared lock and atomic file replacement. Deleting a book from the
UI removes its folder as well, so the confirmation dialog is deliberately
explicit.

## Development

```powershell
py -3.13 -m pip install -r requirements-dev.txt
py -3.13 -m pytest
```

The test suite covers the storage layer, fetch pipeline, EPUB generation,
preview formatting and the web API. The web tests create an app with a temporary
data folder (`create_app(WebConfig(tmp_path))`).

To run the app without opening a browser:

```powershell
py -3.13 -m royalrips.web.run --no-browser
```

## Releases

`release.ps1` tags a release and pushes it:

```powershell
.\release.ps1 1.2.0
```

The `.github/workflows/release.yml` workflow runs on tags and pushes
`latest`, semantic-version and SHA tags to GHCR, builds the multi-architecture
image and creates the GitHub release. Pushes to `main` publish the `edge` tag.

## Migrating from the desktop app

The web app reads the existing `books.xml`, `chapters.xml`, chapter HTML,
images, covers, EPUBs, logs, backups and `Settings.ini`. It adds web state next
to them (`web.json`, `.secret_key`, `schedules.json`, `notifications.json`)
without rewriting the existing library files.

The purpose of the project remains the same: keep a Royal Road library complete,
readable and easy to update.
