# Reviewarr through Tailscale

> **Experimental**: new in 0.8.19 and not yet tried on many servers.

An optional second container that gives Reviewarr an https address of its own, without opening ports on the router and
without a domain. Only Reviewarr is reachable through it, not the rest of the server.

| | Who can open it | What they need |
|---|---|---|
| **Private** (recommended) | Your devices and the people you share it with | The Tailscale app |
| **Public link** (Tailscale Funnel) | Anyone with the address | Nothing: they get Reviewarr's sign-in page |

## Install

1. **In Tailscale, once**: open [DNS](https://login.tailscale.com/admin/dns) and check that **MagicDNS** and
   **HTTPS Certificates** are on. The name of the machine becomes public in the certificate logs.
2. **Start the container**:
   - **Unraid**: Apps › search **reviewarr-tailscale** › Install › Apply. Nothing to fill in, if your Reviewarr container
     is called `reviewarr` (otherwise change *Network*). While it is not in Apps, copy
     [`reviewarr-tailscale.xml`](reviewarr-tailscale.xml) to
     `/boot/config/plugins/dockerMan/templates-user/my-reviewarr-tailscale.xml`: it is then in Docker › Add Container.
   - **Docker Compose**: put [`docker-compose.yml`](docker-compose.yml) in a folder of its own, then `docker compose up -d`.
3. **Sign in**: open the log of the container and click the `https://login.tailscale.com/…` link.

Reviewarr is now at `https://reviewarr.<your-tailnet>.ts.net`: the exact address is in
[Machines](https://login.tailscale.com/admin/machines). There, choose **Disable key expiry** for the new machine, or it
has to sign in again after some months.

If you use `ALLOWED_HOSTS`, add the new name. Leave `COOKIE_SECURE` empty if you also open Reviewarr at home with `http://`.

## For a public link, or when other people use it

1. In the Reviewarr container set `TRUSTED_PROXIES` to `127.0.0.1`. Reviewarr then sees each visitor's own address:
   without it everybody looks like one person, and a stranger's wrong passwords slow down your own sign-in too.
2. For a public link, in the Tailscale console: [Access controls](https://login.tailscale.com/admin/acls), open
   **Funnel** and press **Add Funnel to policy**.
3. Choose **Public link** yes and Apply (Compose: `RV_PUBLIC=yes docker compose up -d --force-recreate`). A new link can
   take up to 10 minutes to work.

Changing a setting of Reviewarr recreates its container, and this one has to be made again too (see the end of the page).

Unraid's own *Use Tailscale* switch does not work with Reviewarr: it needs a container that runs as root, and Reviewarr
does not on purpose.

## Before you share a public link

- Turn on **two-factor sign-in** for every admin (Settings › Security).
- Give people their own account, never an admin one.
- Close the link when you no longer need it. Funnel has Tailscale's own bandwidth limits.

## If it does not open

- See what is open: `docker exec reviewarr-tailscale tailscale --socket=/tmp/tailscaled.sock funnel status`. *Tailnet only*
  means private.
- A public link that never works: check *Add Funnel to policy* (step 1).
- After an update or a change of the Reviewarr container this one has to be made again (a restart is not enough), because
  it uses the other's network. Unraid notices by itself: open the Docker page and accept *Rebuild the listed containers?*
  With Compose: `docker compose up -d --force-recreate`.
- *This site can't be reached* for the first minutes: the public name is still spreading.
- Tailscale on the Unraid server itself (the plugin) is another machine with another name: its Funnel option
  (*Allow Tailscale Funnel*) does not matter for this container.
