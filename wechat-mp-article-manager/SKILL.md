---
name: wechat-mp-article-manager
description: "Manage WeChat Official Account (微信公众号/订阅号/服务号) articles: upload a specified article to the draft box (草稿箱), upload/host local images via WeChat image APIs and replace image URLs inside the article, and read AppId/AppSecret from environment variables or a local secrets file. Use when publishing or preparing Hugo/Markdown/HTML articles for WeChat MP, especially when content includes local images that must be converted to WeChat-hosted URLs."
---

# WeChat MP Article Manager

## Workflow

### 0) One-time setup: provide AppId/AppSecret

Preferred (no files):

- Set env vars:
  - `WECHAT_MP_APPID`
  - `WECHAT_MP_APPSECRET`

Alternative (file-based secrets):

- Create `~/.codex/wechat-mp.env`:
  - `WECHAT_MP_APPID=xxx`
  - `WECHAT_MP_APPSECRET=yyy`

The scripts auto-cache `access_token` under `~/.codex/cache/wechat-mp/`.

### 1) Upload an article to 草稿箱 (with image hosting + URL replacement)

说明：为适配微信公众号的展示与限制（标题/摘要长度、排版、HTML支持等），上传前/上传时可以对文章标题、内容与格式进行必要的调整或重构；只要核心思想与表达意思一致即可。

Install deps (once; use a venv to avoid Homebrew Python's PEP 668限制):

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-article-manager/scripts/bootstrap_venv.sh
```

Upload a Markdown article (Hugo post) with a cover image:

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-article-manager/.venv/bin/python \
  /Users/qinjianbo/.codex/skills/wechat-mp-article-manager/scripts/wechat_mp_draft_upload.py \
  --input content/posts/2026-02-01-bond-basis-point-duration.md \
  --cover static/img/cover.png
```

Upload with a custom WeChat template + styling preset (recommended for better typography):

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-article-manager/.venv/bin/python \
  /Users/qinjianbo/.codex/skills/wechat-mp-article-manager/scripts/wechat_mp_draft_upload.py \
  --input content/posts/2026-02-01-bond-basis-point-duration.md \
  --cover static/img/cover.png \
  --insert-title-in-content \
  --style-preset wechat-clean \
  --template /path/to/wechat_template.html
```

Upload an HTML file:

```bash
/Users/qinjianbo/.codex/skills/wechat-mp-article-manager/.venv/bin/python \
  /Users/qinjianbo/.codex/skills/wechat-mp-article-manager/scripts/wechat_mp_draft_upload.py \
  --input /path/to/article.html \
  --title "自定义标题" \
  --cover /path/to/cover.jpg
```

### 2) Image handling rules (important)

- For `<img src="...">` and Markdown `![](...)`:
  - `http(s)://...` images are downloaded, uploaded to WeChat, and replaced by default
  - Use `--no-fetch-remote-images` to keep remote image URLs unchanged
  - `/img/a.png` is resolved to `static/img/a.png` (Hugo convention)
  - `./a.png` is resolved relative to the article file

- Cover handling:
  - If `--thumb-media-id` is provided, use it directly
  - Else if `--cover` is provided, upload it as permanent material and use its `media_id`
  - Else, auto-select the first image in the article as cover (default)
  - Use `--no-auto-cover` to force providing `--cover`/`--thumb-media-id`

### 3) Troubleshooting

- If draft creation fails, check required fields (especially `thumb_media_id`): pass `--cover` or `--thumb-media-id`.
- For API details / endpoints / common error codes, open `references/wechat_mp_api.md`.

### 4) Presets & templates

- Built-in templates:
  - `/Users/qinjianbo/.codex/skills/wechat-mp-article-manager/templates/wechat_template_output_section.html`
- Built-in style presets:
  - `wechat-clean` (simple clean typography)
  - `wechat-greenbar` (matches the green title-bar style)
