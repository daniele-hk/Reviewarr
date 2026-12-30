<p align="center"><img src="reviewarr/assets/logo.png" alt="Reviewarr" width="180"></p>

<h1 align="center">Reviewarr</h1>

<p align="center"><b>Your own journal for movies, TV shows and anime.</b><br>
It reads your media servers, remembers what you watched, and gives you a calm place to write about it.</p>

<p align="center">
  <img alt="Beta" src="https://img.shields.io/badge/status-beta-ffb000">
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-2a6db0"></a>
  <a href="#docker-compose"><img alt="Docker" src="https://img.shields.io/badge/docker-ghcr.io-2496ed?logo=docker&logoColor=white"></a>
  <a href="#unraid"><img alt="Unraid" src="https://img.shields.io/badge/unraid-Community%20Apps-f15a2c?logo=unraid&logoColor=white"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#works-with">Works with</a> ·
  <a href="#install">Install</a> ·
  <a href="#update">Update</a> ·
  <a href="#help-and-feedback">Help and feedback</a> ·
  <a href="reviewarr/ROADMAP.md">Roadmap</a> ·
  <a href="reviewarr/CHANGELOG.md">Changelog</a>
</p>

> [!NOTE]
> **Reviewarr is a beta.** It works, and it still changes. Keep backups, and please [tell me](https://github.com/daniele-hk/reviewarr/issues/new/choose) what breaks. 1.0.0 will be the first stable release.

https://github.com/user-attachments/assets/c7070f8e-bf17-480c-a363-66357e57b51f

<table>
  <tr>
    <td width="50%" align="center"><img src="docs/images/home.webp" alt="Home: new titles, this month, the latest reviews and what is coming up" width="100%"><br><b>Home</b>: what is new and what is coming</td>
    <td width="50%" align="center"><img src="docs/images/diary.webp" alt="The Diary: two days, each with its own page" width="100%"><br><b>The Diary</b>: a page for every day</td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/images/title.webp" alt="The page of a movie" width="100%"><br><b>Your review</b> beside audience and critics</td>
    <td width="50%" align="center"><img src="docs/images/timeline.webp" alt="The timeline of a saga" width="100%"><br><b>Timelines</b> of sagas and franchises</td>
  </tr>
</table>

## Features

| | |
|---|---|
| ✍️ **Reviews** | Movies, shows, seasons and episodes, rated from 1 to 10. Drafts saved while you type, quick notes, tags, and more than one review of a title after a rewatch. |
| 📚 **One library** | All your media servers together, with posters, cast and ratings. Titles that are on no server can be added by hand. |
| 📔 **Diary** | A page for every day, made by itself like a collage. You can rearrange it, write on it and add stickers. |
| 🎬 **Year in review** | Your year told as a show, from 24 December, with a picture to share. |
| 📊 **Stats** | Hours, genres, people, habits, and how your taste changes. |
| 🔭 **Discover and Calendar** | What is trending, what is coming, what is in cinemas. Follow titles and people, and ask for new ones through Radarr and Sonarr. |
| 🤖 **Writing assistant** | Optional. It prepares a prompt from your notes for any AI chat, or writes a draft with your own API key. |
| 🔄 **Library sync** | Brings in ratings and reviews from IMDb, Letterboxd and Trakt exports, or from any CSV file of your own. |
| 👥 **Several users** | Each with their own reviews, linked accounts and notifications. Share the reviews you choose and comment on them. Invite links for friends and family. |
| 🔒 **Security** | Two-factor sign-in, encrypted API keys, signed daily backups, a container without special rights. |

Your reviews stay on your server. They leave it only when you send them somewhere yourself.

## Works with

| | |
|---|---|
| **Media servers** | Plex, Jellyfin, Silo, Emby (experimental) |
| **Viewing history** | Recorded by Reviewarr itself, or read from Tautulli and Tracearr |
| **Library managers** | Radarr, Sonarr |
| **Information and ratings** | TMDB, MDBList, OMDb, MyAnimeList, AniList |
| **Notifications** | Discord, Telegram, ntfy, email and many others through Apprise |
| **AI (optional)** | Anthropic, OpenAI, Gemini, or any compatible server, also at home with Ollama |

Everything is optional: connect what you have.

## Install

You need Docker, on a 64-bit x86 or ARM machine (amd64 or arm64).

### Docker Compose

1. Put [`docker-compose.yml`](reviewarr/deploy/docker-compose.yml) in a folder of its own. **On a rented or public server**, first change its port line to `"127.0.0.1:8099:8099"`: with the line as it is, anybody could open Reviewarr, and create the admin, before you. Then reach it through a tunnel, a VPN or a [reverse proxy with HTTPS](reviewarr/deploy/SECURITY.md).
2. In that folder, create the data folder and start Reviewarr:

   ```sh
   mkdir -p data && sudo chown 99:100 data && sudo chmod 700 data
   docker compose up -d
   ```

3. Open `http://YOUR-SERVER:8099` and create the admin. If it asks for a setup code, it is in the log: `docker logs reviewarr`.

The key that encrypts your API keys is created by itself at the first start. If you copy the data folder elsewhere as a backup, it is safer to [keep that key apart](reviewarr/deploy/SECURITY.md#3-master-key-and-backups).

### Unraid

Reviewarr is in Community Apps: **Apps** › search **Reviewarr** › **Install**. The fields already filled in are enough.

### After the first sign-in

A short introduction helps you connect a media server. The other services are in Settings › Integrations, and all of them are optional. The full guide is in the app, under **Help**.

Before opening Reviewarr to the internet, read [Running Reviewarr safely](reviewarr/deploy/SECURITY.md).

## Settings of the container

All are optional.

| Variable | What it does |
|---|---|
| `REVIEWARR_MASTER_KEY_FILE` | Path, inside the container, of a file with your own master key, kept outside the data folder |
| `TZ` | Time zone, for example `Europe/Rome` |
| `REVIEWARR_BACKUP_DIR` | Folder for the daily backups, when you want them outside `/data` |
| `ALLOWED_HOSTS` | The names you open Reviewarr with, separated by commas; always include `127.0.0.1` |
| `TRUSTED_PROXIES` | The address of your reverse proxy |
| `COOKIE_SECURE` | `1` when Reviewarr is reached only over HTTPS |

## Update

```sh
docker compose pull && docker compose up -d
```

On Unraid: Docker › reviewarr › Apply update. What changed is in the [changelog](reviewarr/CHANGELOG.md).

From 0.9.6 every image is signed by GitHub when it is built. If you want to check that yours really comes from this repository, use the [GitHub CLI](https://cli.github.com):

```sh
gh attestation verify oci://ghcr.io/daniele-hk/reviewarr:X.Y.Z --repo daniele-hk/reviewarr --signer-workflow daniele-hk/reviewarr/.github/workflows/build.yml --source-ref refs/tags/vX.Y.Z
```

Put the version you install in place of `X.Y.Z` (both times): without the last part a test build would pass too.

## Help and feedback

- 🐞 **Something is wrong?** [Report it](https://github.com/daniele-hk/reviewarr/issues/new?template=bug.yml).
- 💡 **An idea?** [Tell me about it](https://github.com/daniele-hk/reviewarr/issues/new?template=idea.yml).
- 🔐 **A security problem?** Please report it privately, as [SECURITY.md](SECURITY.md) explains.
- 📖 **How does it work?** The full guide is in the app, under **Help**.
- 🔑 **Locked out?** [How to get back in](reviewarr/deploy/SECURITY.md#7-locked-out).

## License

Copyright (C) 2026 daniele-hk. Reviewarr is free software under the [GNU Affero General Public License, version 3](LICENSE): you may use, change and share it. If you share a changed version, or let other people use it over a network, you must give them its source code under the same license.

The fonts of the Diary have their own licenses, in [`fonts/LICENSES.md`](reviewarr/src/static/fonts/LICENSES.md).

Reviewarr is not affiliated with the services it connects to. Their names and logos belong to their owners. This product uses the TMDB API but is not endorsed or certified by TMDB.
