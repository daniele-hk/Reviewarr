# Running Reviewarr safely

A checklist for whoever installs Reviewarr. Each step is a setting on your server. None of them changes how the app
works.

## 1. First start: create the admin before anyone else can

- **Who can create the first admin**: for the first 15 minutes after the container starts, anyone who opens
  Reviewarr can do it. Later, or when the database already has data, the one-time setup code from the container log
  is needed.
- **Keep the port closed until then**: don't forward the port on your router and don't put it behind a public proxy
  until your admin account exists.
- **If you miss the window**: restart the container, or use the setup code from the log (Docker › reviewarr › Logs).

## 2. Container settings (Unraid template)

The template already starts the container with these options, so keep them in Extra Parameters:

- a read-only file system and no capabilities;
- no new privileges;
- a process limit.

The template also has these settings, under "Show more settings". All are optional and empty by default:

| Setting | Fill it in when | Value |
|---|---|---|
| `ALLOWED_HOSTS` | You always open Reviewarr with the same names or addresses. | Those names/IPs, comma-separated, without the port, **always plus `127.0.0.1`**, e.g. `reviewarr.example.com,192.168.1.10,127.0.0.1`. The API then refuses other names, which protects against DNS rebinding. Without `127.0.0.1` the container health check fails. |
| `TRUSTED_PROXIES` | Reviewarr sits behind a reverse proxy. | The address of that proxy as Reviewarr sees it (a single address: on a Docker network of your own look it up with `docker inspect`, it is not `172.17.0.1`). Never your visitors' networks or a broad range: whoever is listed can claim any address. |
| `COOKIE_SECURE` | Reviewarr is reached **only** over HTTPS. | `1`. With `http://` addresses (home network, Tailscale) leave it empty, or signing in stops working. |

## 3. Master key and backups

- **The data folder**: it holds the database, with the password hashes, the reviews and the logs. It must belong to
  `99:100`. With permissions only for that owner, other users of the server cannot read it. On Unraid this is
  optional: afterwards the folder may no longer open from another computer through a network share.
  ```
  chown 99:100 /mnt/user/appdata/reviewarr/data
  chmod 700 /mnt/user/appdata/reviewarr/data
  ```
- **The master key**: without any setting Reviewarr creates it at the first start, in the data folder (`master.key`).
  That is enough for most homes. To keep it apart from the data, create a file of your own before the first start:
  ```
  mkdir -p secrets && openssl rand -hex 32 > secrets/master.key
  sudo chown -R 99:100 secrets && sudo chmod 400 secrets/master.key
  ```
  then remove the `#` from the two master key lines of `docker-compose.yml`. On Unraid, fill in the two optional *Master key file* fields of the template
  instead (Advanced view). Never change the key or lose it.
- **The master key file**: keep it outside the folders you back up. It decrypts the API keys stored in Reviewarr.
  If it leaks together with a backup, both are exposed.
- **Backup folder**: the folder must belong to `99:100` (nobody:users), with permissions only for that owner:
  ```
  chown 99:100 /mnt/user/backups/reviewarr
  chmod 700 /mnt/user/backups/reviewarr
  ```
  Restore reads the daily backups from this folder. Since 0.8.13 every daily backup has a `.sig` signature made with
  the master key: a file planted or changed there is marked *not signed* and is restored only after the admin has seen
  what it holds (accounts, new admins) and confirmed. That is a confirmation, not a block: still don't share the
  folder over SMB/NFS with write access for other users. Copy the `.sig` files together with the backups.
- **Full backups (export / import)**: import only backups you made yourself, with your own key. A backup made by
  someone else, together with the key they give you, can contain their accounts (an admin included) and their
  settings. Importing it replaces yours. Since 0.8.13 the restore first shows the accounts, the admins that do not
  exist today and the integration addresses that would change: read that window before entering the password.

## 4. Reaching it from outside

- **The simplest way: don't publish Reviewarr to the internet.** Use a VPN such as Tailscale or WireGuard.
- **For a public address**: use a reverse proxy with HTTPS. See [`nginx/`](nginx/README.md): it adds HTTPS, HSTS,
  a rate limit on sign-in, invite links, the setup code and the other requests that check a password or a code, and
  a cap on requests that make Reviewarr wait for other sites. Then:
  - fill in the three settings above (`ALLOWED_HOSTS`, `TRUSTED_PROXIES`, `COOKIE_SECURE`);
  - publish the Reviewarr port only to the proxy (in `docker-compose.yml`: the `127.0.0.1:8099:8099` line).
- **Two-factor sign-in**: turn it on for every admin (Settings › Security).

## 5. Outgoing traffic (optional)

- **What Reviewarr already does**: it refuses to fetch private addresses for the links users can enter (feeds,
  articles, images).
- **Optional second fence**: [`docker-egress.sh`](docker-egress.sh) blocks the container, at the network level,
  from your LAN and from other containers. The internet and the integrations you list stay reachable.
- **What it needs**: a user-defined Docker network. Run it at every boot (User Scripts on Unraid).
- **What it does not cover**: the server Reviewarr runs on (on Unraid its own admin page stays reachable), and IPv6
  unless you add `--subnet6`. Even then, devices at home with a public IPv6 address are not refused.
- **Rollback**: `docker-egress.sh --remove`, as root.
- **Before you rely on it**: try it with `--print` first. Then check that Plex, Tautulli, Radarr, Sonarr and the AI
  provider still pass their test in Settings.

## 6. Updates

- **Image tag**: use a version tag (`:0.9.x`) or `:latest`, and update when a release fixes security issues (see
  the CHANGELOG).
- **Image source**: images are built and published only by GitHub Actions from this repository.

## 7. Locked out

Another admin can give you a temporary password or reset your two-factor sign-in, in Settings › Users. If you are the
only admin, use a terminal of the server:

```
docker exec reviewarr python /app/app.py --reset-password NAME
docker exec reviewarr python /app/app.py --reset-2fa NAME
```

The first prints a temporary password, the second turns two-factor sign-in off for that user. Only who already controls
the server can run them: they cannot be reached from the web page.
