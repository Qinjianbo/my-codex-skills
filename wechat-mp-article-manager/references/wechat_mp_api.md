# WeChat Official Account (公众号) API notes (minimal)

This skill uses these endpoints (all are `https://api.weixin.qq.com`):

## 1) Get `access_token`

- `GET /cgi-bin/token?grant_type=client_credential&appid=APPID&secret=APPSECRET`
- Returns: `{"access_token":"...","expires_in":7200}`

## 2) Upload inline-content image (returns a URL)

- `POST /cgi-bin/media/uploadimg?access_token=ACCESS_TOKEN`
- Multipart form field: `media` (image file)
- Returns: `{"url":"https://mmbiz.qpic.cn/..."}`
- Use this URL in article HTML `<img src="...">`

## 3) Upload permanent image material (returns `media_id`)

- `POST /cgi-bin/material/add_material?access_token=ACCESS_TOKEN&type=image`
- Multipart form field: `media` (image file)
- Returns: `{"media_id":"...","url":"..."}`
- Use `media_id` as `thumb_media_id` in draft/article payloads

## 4) Create draft (草稿箱)

- `POST /cgi-bin/draft/add?access_token=ACCESS_TOKEN`
- Payload: `{"articles":[{...article fields...}]}`
- Returns: `{"media_id":"..."}`

Typical fields used by this skill:

- `title` (required)
- `author` (optional)
- `digest` (recommended)
- `content` (required; HTML)
- `content_source_url` (optional)
- `thumb_media_id` (required by WeChat API)
- `need_open_comment` / `only_fans_can_comment` (optional)

## Common error patterns

- Invalid/expired token: re-fetch token (this skill caches token and refreshes it).
- Missing required fields: usually `thumb_media_id` is missing.
