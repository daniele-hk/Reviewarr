# Reviewarr behind nginx (optional)

Reviewarr works without a reverse proxy (at home, through Tailscale). Put it behind one when it must be reached from
the internet: the proxy adds HTTPS and a few limits Reviewarr cannot enforce by itself.

| File | What it is |
|---|---|
| `reviewarr.conf` | Complete example for plain nginx: zones, upstream, HTTP → HTTPS redirect, TLS server. |
| `reviewarr-locations.conf` | The rules for the server block (included by `reviewarr.conf`). |

## What the example adds

- **HTTPS**: TLS 1.2/1.3 and HSTS. TLS 1.2 accepts only forward-secret AEAD cipher suites. The HTTP → HTTPS
  redirect uses the server's own name, never the Host header the visitor sent.
- **Short timeouts for slow clients** (slowloris): headers within 10 s, no pause over 30 s while a body is sent.
- **Rate limit on sign-in, two-factor and invite links**: 10 a minute per address, with a burst of 10. Reviewarr
  also slows down failed attempts itself.
- **Rate limit on requests that check a password or a code**: 20 a minute per address, with a burst of 20, POST
  only. They are the first admin and the setup code (`POST /api/users`), the changes to users that ask for the
  admin's password, invites, two-factor setup, the master key, the AI key, and linking a Jellyfin or Emby account.
- **Scheme headers**: only `X-Forwarded-Proto` reaches Reviewarr. `X-Forwarded-Ssl` and `X-Forwarded-Protocol` sent
  by a visitor are dropped.
- **Cap on requests that wait for other sites**:
  - The endpoints are the feed checker, the article reader, the feed refresh, the AI model list, AI drafts and
    notification tests. The other requests that wait for a site (your media servers, TMDB, Radarr...) are capped by
    Reviewarr alone.
  - At most 4 run at once in total, and 2 per address.
  - Reviewarr has its own cap (6 at once, 3 per user, since 0.8.13). The proxy adds a stricter cap per address,
    which applies before requests even reach Reviewarr.
  - `proxy_ignore_client_abort on` keeps a request counted until Reviewarr finishes it, so closing and reopening
    connections does not get past the cap.
- **Request size limits**: the same as Reviewarr's (256 KB, and larger only for the five upload routes: backup
  import, Tools upload, review import, avatar and notification icon).
- **Error answers**: refusals come back as Reviewarr-style JSON (`{"ok":false,"msg":...}`), so the app shows a
  normal message.

Reviewarr's own security headers (CSP, X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy, COOP) pass
through unchanged. Do not add a second Content-Security-Policy in the proxy: browsers apply both, and the
stricter one can break the app.

## Container settings that go with it

See `../SECURITY.md`. In short:

- **`TRUSTED_PROXIES`**: the address nginx connects from, as Reviewarr sees it. Do not use a broad range.
- **`COOKIE_SECURE=1`**.
- **`ALLOWED_HOSTS=your.name,127.0.0.1`**. Keep `127.0.0.1`: the container health check uses it.
- **Port**: publish Reviewarr's port only to nginx, either on a Docker network shared with nginx or on the host's
  `127.0.0.1`. If the port stays open to the network, anyone can bypass the proxy and its limits.

## Nginx Proxy Manager

Nginx Proxy Manager makes the `location /` block itself, so it needs a different setup:

1. Put the zone lines (the `map $request_method $rv_post_ip` block and the four `limit_req_zone` /
   `limit_conn_zone` lines from `reviewarr.conf`) in `/data/nginx/custom/http_top.conf`, which Nginx Proxy Manager
   includes at http level.
2. In the proxy host's **Advanced** tab, paste:
   - the `error_page` lines and the two `@rv_...` blocks;
   - the `location` blocks of `reviewarr-locations.conf`, but not `location /`.
3. In each of those blocks, replace `proxy_pass http://reviewarr_app;` with `include conf.d/include/proxy.conf;`.
   That file already holds a `proxy_pass`: nginx does not start with two in the same block.
4. Turn on "Force SSL" and "HSTS" in the SSL tab instead of the `add_header Strict-Transport-Security` lines.

An **Access List** of the proxy host does not cover the blocks you paste: sign-in and the other paths in them answer
without it. If you rely on an Access List, do not paste them, or repeat its rules in each block.

## SWAG and other nginx-based proxies

- Put the zone lines and the `map` block in a file that the main `nginx.conf` includes **inside `http { }`**. The
  folder depends on the version: check your `nginx.conf`.
- Use `reviewarr-locations.conf` in the site's server block, with `proxy_pass` pointing at the Reviewarr container.

## Check

```
nginx -t
```

Then sign in through the proxy. In Settings › Security, "This connection uses HTTPS" should be green, and the
client address shown should be your own, not the proxy's.
