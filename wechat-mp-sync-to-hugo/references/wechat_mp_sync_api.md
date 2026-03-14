# WeChat MP Sync API Notes

## Endpoints used

- `GET /cgi-bin/token`
  - Obtain `access_token` via `appid` + `secret`
- `POST /cgi-bin/freepublish/batchget`
  - Read latest published messages list
  - Request payload used by script: `{ "offset": 0, "count": 20, "no_content": 1 }`
- `POST /cgi-bin/freepublish/getarticle`
  - Fetch full article content by `article_id`

## Why these endpoints

- The sync job needs published history (not draft box).
- `batchget` gives recent publish records and article ids.
- `getarticle` returns full article body (`content`) for Hugo post generation.

## Sync key precedence

1. `wechat_article_id`
2. `wechat_url` / `source_url` / `content_source_url`
3. Normalized title + `wechat_sync: true`

## Operational cautions

- Access token is cached under `~/.codex/cache/wechat-mp/access_token.json`.
- If API returns non-zero `errcode`, stop and surface exact `errmsg`.
- `deploy.sh` is executed only when `--no-deploy` is not set and not in `--dry-run` mode.
- `errcode=40164 invalid ip` means this machine outbound IP is not in WeChat MP whitelist.
