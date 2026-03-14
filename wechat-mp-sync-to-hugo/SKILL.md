---
name: wechat-mp-sync-to-hugo
description: "Fetch the latest published WeChat Official Account article (微信公众号已群发文章) and its full content via WeChat MP APIs, compare against local Hugo posts to detect whether it has already been synced, and if not synced, create a new Markdown post under content/posts and publish the blog (run deploy.sh). Use when requests mention pulling latest WeChat article, checking sync status between公众号 and Hugo blog, auto-syncing missing posts, or syncing公众号文章并发布博客."
---

# WeChat MP Sync To Hugo

## Overview

Synchronize the newest published WeChat article into this Hugo blog with idempotent checks.
If the latest article already exists in `content/posts`, skip creation; otherwise generate a new post and deploy.

## Workflow

### 1) Choose sync mode

Mode A: API mode (auto fetch latest published article):
- Requires `freepublish/*` API permission.
- Requires credentials.

Provide WeChat MP credentials by either env vars or file:
- Env vars: `WECHAT_MP_APPID`, `WECHAT_MP_APPSECRET`
- Or file `~/.codex/wechat-mp.env` with those keys.

Mode B: URL mode (recommended for personal account):
- Pass `--wechat-url`.
- No freepublish permission needed.
- No credentials needed.

### 2) Run sync script

Install deps once (recommended: isolated venv):

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/scripts/bootstrap_venv.sh
```

Default behavior: fetch latest article, compare, create post if missing, then run `deploy.sh`.

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/.venv/bin/python \
  /Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/scripts/wechat_mp_sync_latest_to_hugo.py \
  --repo-root /Users/qinjianbo/Documents/hugo_blog
```

URL mode (no API permission required):

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/.venv/bin/python \
  /Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/scripts/wechat_mp_sync_latest_to_hugo.py \
  --repo-root /Users/qinjianbo/Documents/hugo_blog \
  --wechat-url "https://mp.weixin.qq.com/s/xxxxxx" \
  --dry-run
```

Useful options:

- `--dry-run`: only inspect and compare, no write/deploy
- `--no-deploy`: write post but do not execute `deploy.sh`
- `--force`: create a new post even if script thinks it is already synced
- `--scan-count 20`: number of recent published items to inspect
- `--tags "微信公众号,同步"`
- `--categories "微信公众号"`

Example (safe check first):

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/.venv/bin/python \
  /Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/scripts/wechat_mp_sync_latest_to_hugo.py \
  --repo-root /Users/qinjianbo/Documents/hugo_blog \
  --dry-run
```

### 3) Sync decision rule

Treat as already synced when one of the following matches an existing post front matter:

- `wechat_article_id` equals latest WeChat `article_id`
- `wechat_url` / `source_url` / `content_source_url` equals latest WeChat URL
- Same normalized title AND `wechat_sync: true`

If no match is found, create a new post with these front matter keys:

- `wechat_sync: true`
- `wechat_article_id`
- `wechat_url`
- `source_url`

### 4) Output contract

The script prints JSON for automation, including:

- `latest_article` (title, article_id, url, publish_time)
- `already_synced`
- `synced_post`
- `created_post`
- `deployed`

### 5) API details

For WeChat endpoints and caveats, read:

- `references/wechat_mp_sync_api.md`

## Troubleshooting

- If `invalid ip ... not in whitelist` appears while getting access token:
  - Add current outbound IP to WeChat MP backend whitelist:
    - 公众号后台 -> 开发 -> 基本配置 -> IP白名单
