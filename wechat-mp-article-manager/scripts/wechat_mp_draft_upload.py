#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

import requests
from bs4 import BeautifulSoup

try:
    import markdown as md_lib
except Exception:  # pragma: no cover
    md_lib = None


ACCESS_TOKEN_URL = "https://api.weixin.qq.com/cgi-bin/token"
UPLOADIMG_URL = "https://api.weixin.qq.com/cgi-bin/media/uploadimg"
ADD_MATERIAL_URL = "https://api.weixin.qq.com/cgi-bin/material/add_material"
DRAFT_ADD_URL = "https://api.weixin.qq.com/cgi-bin/draft/add"


@dataclass(frozen=True)
class Credentials:
    appid: str
    appsecret: str


def _read_env_file(path: Path) -> Dict[str, str]:
    if not path.exists():
        return {}
    out: Dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip("'").strip('"')
    return out


def load_credentials(secrets_file: Optional[Path]) -> Credentials:
    candidates: Iterable[Path] = []
    if secrets_file is not None:
        candidates = [secrets_file]
    else:
        candidates = [
            Path.home() / ".codex" / "wechat-mp.env",
            Path.home() / ".config" / "codex" / "wechat-mp.env",
        ]

    file_env: Dict[str, str] = {}
    for p in candidates:
        file_env.update(_read_env_file(p))

    def get(name: str) -> Optional[str]:
        return os.environ.get(name) or file_env.get(name)

    appid = (
        get("WECHAT_MP_APPID")
        or get("WECHAT_APPID")
        or get("WX_APPID")
        or ""
    ).strip()
    appsecret = (
        get("WECHAT_MP_APPSECRET")
        or get("WECHAT_APPSECRET")
        or get("WX_APPSECRET")
        or ""
    ).strip()

    if not appid or not appsecret:
        raise SystemExit(
            "Missing credentials. Set WECHAT_MP_APPID/WECHAT_MP_APPSECRET env vars "
            "or create ~/.codex/wechat-mp.env with those keys (key=value)."
        )

    return Credentials(appid=appid, appsecret=appsecret)


def _cache_dir() -> Path:
    p = Path.home() / ".codex" / "cache" / "wechat-mp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _token_cache_path() -> Path:
    return _cache_dir() / "access_token.json"


def get_access_token(creds: Credentials, session: requests.Session) -> str:
    cache_path = _token_cache_path()
    now = int(time.time())
    if cache_path.exists():
        try:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            token = payload.get("access_token", "")
            expires_at = int(payload.get("expires_at", 0))
            if token and expires_at - 60 > now:
                return token
        except Exception:
            pass

    resp = session.get(
        ACCESS_TOKEN_URL,
        params={
            "grant_type": "client_credential",
            "appid": creds.appid,
            "secret": creds.appsecret,
        },
        timeout=30,
    )
    data = resp.json()
    if "access_token" not in data:
        raise SystemExit(f"Failed to get access_token: {data}")

    token = data["access_token"]
    expires_in = int(data.get("expires_in", 7200))
    cache_path.write_text(
        json.dumps(
            {"access_token": token, "expires_at": now + expires_in},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return token


def _ensure_ok_wechat_json(data: Dict[str, Any], context: str) -> None:
    errcode = data.get("errcode", 0)
    if errcode and errcode != 0:
        errmsg = data.get("errmsg", "")
        raise SystemExit(f"WeChat API error ({context}): errcode={errcode} errmsg={errmsg}")


def upload_inline_image(access_token: str, image_path: Path, session: requests.Session) -> str:
    with image_path.open("rb") as f:
        resp = session.post(
            UPLOADIMG_URL,
            params={"access_token": access_token},
            files={"media": (image_path.name, f)},
            timeout=60,
        )
    data = resp.json()
    _ensure_ok_wechat_json(data, f"uploadimg {image_path}")
    url = data.get("url", "")
    if not url:
        raise SystemExit(f"uploadimg did not return url: {data}")
    return url


def upload_permanent_image(access_token: str, image_path: Path, session: requests.Session) -> str:
    with image_path.open("rb") as f:
        resp = session.post(
            ADD_MATERIAL_URL,
            params={"access_token": access_token, "type": "image"},
            files={"media": (image_path.name, f)},
            timeout=60,
        )
    data = resp.json()
    _ensure_ok_wechat_json(data, f"add_material {image_path}")
    media_id = data.get("media_id", "")
    if not media_id:
        raise SystemExit(f"add_material did not return media_id: {data}")
    return media_id


FRONT_MATTER_RE = re.compile(r"^---\s*$", re.M)


def extract_front_matter(md_text: str) -> Tuple[Dict[str, str], str]:
    """
    Very small YAML-like extractor for Hugo-style front matter:
    ---
    title: "..."
    ---
    """
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, md_text

    fm: Dict[str, str] = {}
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
        if ":" not in lines[i]:
            continue
        key, value = lines[i].split(":", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value:
            fm[key] = value

    if end_idx is None:
        return {}, md_text

    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return fm, body


def markdown_to_html(md_text: str) -> str:
    if md_lib is None:
        raise SystemExit(
            "Missing python dependency 'markdown'. Install requirements.txt for this skill."
        )
    # Keep it conservative; WeChat has HTML restrictions.
    return md_lib.markdown(md_text, extensions=["extra"])


def _apply_template(*, template_path: Optional[Path], title: str, digest: str, html: str) -> str:
    if template_path is None:
        return html
    if not template_path.exists():
        raise SystemExit(f"Template not found: {template_path}")
    tpl = template_path.read_text(encoding="utf-8")
    if "{{CONTENT}}" not in tpl:
        raise SystemExit("Template must contain {{CONTENT}} placeholder.")
    return (
        tpl.replace("{{CONTENT}}", html)
        .replace("{{TITLE}}", title)
        .replace("{{DIGEST}}", digest)
    )


def _style_preset_wechat_clean(html: str) -> str:
    """
    Apply a WeChat-friendly inline style preset to common tags and upgrade images to figure+figcaption.
    This intentionally stays conservative to avoid WeChat HTML/CSS restrictions.
    """
    soup = BeautifulSoup(html, "html.parser")

    def _set_style(tag, style: str) -> None:
        existing = tag.get("style")
        if existing and isinstance(existing, str) and existing.strip():
            tag["style"] = existing.rstrip(";") + ";" + style
        else:
            tag["style"] = style

    for p in soup.find_all("p"):
        _set_style(p, "margin:0 0 12px;")

    for h1 in soup.find_all("h1"):
        _set_style(h1, "font-size:24px;line-height:1.35;margin:0 0 16px;font-weight:700;")
    for h2 in soup.find_all("h2"):
        _set_style(h2, "font-size:18px;line-height:1.45;margin:22px 0 12px;font-weight:700;")
    for h3 in soup.find_all("h3"):
        _set_style(h3, "font-size:16px;line-height:1.55;margin:18px 0 10px;font-weight:700;")

    for bq in soup.find_all("blockquote"):
        _set_style(
            bq,
            "margin:12px 0;padding:10px 12px;border-left:4px solid #d0d0d0;background:#f7f7f7;color:#333;",
        )
        for p in bq.find_all("p"):
            _set_style(p, "margin:0;")

    for ul in soup.find_all("ul"):
        _set_style(ul, "margin:0 0 12px;padding-left:22px;")
    for ol in soup.find_all("ol"):
        _set_style(ol, "margin:0 0 12px;padding-left:22px;")
    for li in soup.find_all("li"):
        _set_style(li, "margin:0 0 6px;")

    for hr in soup.find_all("hr"):
        _set_style(hr, "border:none;border-top:1px solid #e5e5e5;margin:16px 0;")

    for img in list(soup.find_all("img")):
        alt = img.get("alt")
        alt_text = alt.strip() if isinstance(alt, str) else ""
        _set_style(img, "max-width:100%;height:auto;display:block;margin:0 auto;")

        if not alt_text:
            continue

        fig = soup.new_tag("figure")
        _set_style(fig, "margin:12px 0;")

        cap = soup.new_tag("figcaption")
        _set_style(cap, "font-size:13px;line-height:1.6;color:#666;text-align:center;margin-top:6px;")
        cap.string = alt_text

        parent = img.parent
        img.extract()
        fig.append(img)
        fig.append(cap)

        if parent and getattr(parent, "name", "") == "p" and parent.parent is not None:
            parent.replace_with(fig)
        else:
            img.replace_with(fig)

    return str(soup)

def _style_preset_wechat_greenbar(html: str) -> str:
    """
    A WeChat-friendly inline style preset that matches the user's reference template:
    - centered H1 with underline
    - centered H2 with green background
    - spaced paragraphs and lists
    - grey blockquote with green left border
    - clean code blocks
    - figures + captions (caption from <img alt="...">)
    """
    soup = BeautifulSoup(html, "html.parser")

    def _set_style(tag, style: str) -> None:
        existing = tag.get("style")
        if existing and isinstance(existing, str) and existing.strip():
            tag["style"] = existing.rstrip(";") + ";" + style
        else:
            tag["style"] = style

    def _convert_lists_to_paragraphs() -> None:
        """
        WeChat editor sometimes re-wraps <li> content into block tags (<p>),
        which can cause "marker on its own line" artifacts. To avoid that,
        convert lists into normal paragraphs with manual markers.
        """

        def convert(tag_name: str) -> None:
            for lst in list(soup.find_all(tag_name)):
                items = lst.find_all("li", recursive=False)
                container = soup.new_tag("div")
                _set_style(container, "margin:0.8em 0 1.2em;")

                for idx, li in enumerate(items, start=1):
                    p = soup.new_tag("p")
                    _set_style(p, "margin:0.9em 8px;letter-spacing:0.06em;")

                    prefix = soup.new_tag("span")
                    prefix.string = f"{idx}. " if tag_name == "ol" else "• "
                    _set_style(prefix, "color:#999;font-weight:700;")
                    p.append(prefix)

                    body = soup.new_tag("span")
                    for child in list(li.contents):
                        body.append(child.extract())
                    p.append(body)
                    container.append(p)

                lst.replace_with(container)

        convert("ol")
        convert("ul")

    _convert_lists_to_paragraphs()

    for p in soup.find_all("p"):
        _set_style(p, "margin:1.2em 8px;letter-spacing:0.06em;")

    for strong in soup.find_all("strong"):
        # Accent color for emphasis (avoid matching header green).
        _set_style(strong, "color:#D9480F;font-weight:700;")

    for h1 in soup.find_all("h1"):
        _set_style(
            h1,
            "text-align:center;font-size:18px;font-weight:700;display:table;"
            "margin:0 auto 1em;padding:0 1em;border-bottom:2px solid #009874;",
        )

    for h2 in soup.find_all("h2"):
        _set_style(
            h2,
            "text-align:center;font-size:18px;font-weight:700;display:table;"
            "margin:2.6em auto 1.4em;padding:0.2em 0.6em;color:#fff;background:#009874;"
            "border-radius:4px;",
        )

    for h3 in soup.find_all("h3"):
        _set_style(h3, "font-size:16px;font-weight:700;margin:1.6em 8px 0.8em;")

    for hr in soup.find_all("hr"):
        _set_style(
            hr,
            "border:none;border-top:1px solid rgba(0,0,0,0.12);margin:1.6em 0;",
        )

    # (ul/ol/li are converted into <p> markers above)

    for bq in soup.find_all("blockquote"):
        _set_style(
            bq,
            "margin:1.2em 8px;padding:0.9em 1em;border-left:4px solid #009874;"
            "background:#f6f7f8;border-radius:6px;color:#555;",
        )
        for p in bq.find_all("p"):
            _set_style(p, "margin:0;letter-spacing:0.06em;")

    for pre in soup.find_all("pre"):
        _set_style(
            pre,
            "margin:1em 8px;padding:0.9em 1em;overflow-x:auto;background:#f6f7f8;"
            "border-radius:8px;font-size:13px;line-height:1.6;",
        )
    for code in soup.find_all("code"):
        # markdown will emit inline code too; keep it simple.
        _set_style(code, "font-family:Menlo,Consolas,Monaco,monospace;white-space:pre;")

    # Images + captions from alt text
    for img in list(soup.find_all("img")):
        alt = img.get("alt")
        alt_text = alt.strip() if isinstance(alt, str) else ""
        _set_style(img, "display:block;max-width:100%;margin:0 auto 0.5em;border-radius:4px;")

        if not alt_text:
            continue

        fig = soup.new_tag("figure")
        _set_style(fig, "margin:1.2em 8px;")

        cap = soup.new_tag("figcaption")
        _set_style(cap, "text-align:center;font-size:12px;color:#888;")
        cap.string = alt_text

        parent = img.parent
        img.extract()
        fig.append(img)
        fig.append(cap)

        if parent and getattr(parent, "name", "") == "p" and parent.parent is not None:
            parent.replace_with(fig)
        else:
            img.replace_with(fig)

    return str(soup)


def style_html(*, html: str, preset: str) -> str:
    preset = (preset or "none").strip().lower()
    if preset in ("none", "off", "0"):
        return html
    if preset == "wechat-clean":
        return _style_preset_wechat_clean(html)
    if preset == "wechat-greenbar":
        return _style_preset_wechat_greenbar(html)
    raise SystemExit(f"Unknown --style-preset: {preset}")


def resolve_image_src(article_path: Path, src: str, repo_root: Path) -> Optional[Path]:
    """
    Return a local file path if src points to a local file; otherwise None.
    Resolution rules:
    - http(s)://... => None
    - /img/a.png => repo_root/static/img/a.png (if exists)
    - relative => relative to article file
    """
    s = src.strip()
    if not s:
        return None
    if s.startswith("http://") or s.startswith("https://"):
        return None
    if s.startswith("data:"):
        return None
    if s.startswith("/"):
        candidate = repo_root / "static" / s.lstrip("/")
        return candidate if candidate.exists() else None

    candidate = (article_path.parent / s).resolve()
    return candidate if candidate.exists() else None


def download_remote_image(url: str, session: requests.Session) -> Path:
    resp = session.get(url, stream=True, timeout=60)
    resp.raise_for_status()
    suffix = Path(url.split("?", 1)[0]).suffix or ".img"
    fd, tmp_path = tempfile.mkstemp(prefix="wechat-mp-img-", suffix=suffix)
    os.close(fd)
    p = Path(tmp_path)
    with p.open("wb") as f:
        for chunk in resp.iter_content(chunk_size=1024 * 128):
            if chunk:
                f.write(chunk)
    return p


def replace_images_in_html(
    *,
    html: str,
    article_path: Path,
    repo_root: Path,
    access_token: str,
    session: requests.Session,
    fetch_remote_images: bool,
) -> Tuple[str, Dict[str, str], Optional[Path], Optional[Path]]:
    soup = BeautifulSoup(html, "html.parser")
    replaced: Dict[str, str] = {}
    cover_candidate: Optional[Path] = None
    cover_candidate_tmp: Optional[Path] = None

    for img in soup.find_all("img"):
        src = img.get("src")
        if not src or not isinstance(src, str):
            continue

        local_path = resolve_image_src(article_path, src, repo_root)
        tmp: Optional[Path] = None

        if local_path is None and fetch_remote_images and (src.startswith("http://") or src.startswith("https://")):
            try:
                tmp = download_remote_image(src, session)
                local_path = tmp
            except Exception:
                local_path = None

        if local_path is None:
            continue

        if cover_candidate is None:
            cover_candidate = local_path
            cover_candidate_tmp = tmp

        try:
            new_url = upload_inline_image(access_token, local_path, session)
        finally:
            if tmp is not None:
                if cover_candidate_tmp is not None and tmp.resolve() == cover_candidate_tmp.resolve():
                    # Keep it for potential thumb_media_id upload; caller will clean up.
                    pass
                else:
                    try:
                        tmp.unlink(missing_ok=True)
                    except Exception:
                        pass

        replaced[src] = new_url
        img["src"] = new_url

    return str(soup), replaced, cover_candidate, cover_candidate_tmp


def html_to_text_summary(html: str, limit: int = 120) -> str:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def create_draft(
    *,
    access_token: str,
    article: Dict[str, Any],
    session: requests.Session,
    dry_run: bool,
) -> Dict[str, Any]:
    payload = {"articles": [article]}
    if dry_run:
        return {"dry_run": True, "payload": payload}

    # NOTE: requests' json= uses ensure_ascii=True which encodes non-ASCII as \uXXXX.
    # Some WeChat backends appear to store these sequences literally, resulting in drafts
    # showing "\u4e2d\u6587" instead of Chinese. Force UTF-8 JSON without ASCII escaping.
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    resp = session.post(
        DRAFT_ADD_URL,
        params={"access_token": access_token},
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=60,
    )
    data = resp.json()
    _ensure_ok_wechat_json(data, "draft/add")
    return data


def find_repo_root(start: Path) -> Path:
    p = start.resolve()
    for candidate in [p] + list(p.parents):
        if (candidate / "config.toml").exists() and (candidate / "content").exists():
            return candidate
    return start.resolve()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Upload an article to WeChat MP draft box (草稿箱), upload images and replace URLs."
    )
    parser.add_argument("--input", required=True, help="Path to .md or .html article file.")
    parser.add_argument("--title", help="Override title (otherwise read from Hugo front matter if present).")
    parser.add_argument("--author", default="", help="WeChat article author field (optional).")
    parser.add_argument("--digest", help="Override digest (otherwise auto-generate from content).")
    parser.add_argument("--content-source-url", default="", help="content_source_url (optional).")
    parser.add_argument("--cover", help="Cover image file path to upload as permanent material (for thumb_media_id).")
    parser.add_argument("--thumb-media-id", help="Existing thumb_media_id; overrides --cover upload.")
    parser.add_argument("--secrets-file", help="Optional secrets env file path (key=value).")
    parser.add_argument(
        "--template",
        help="Optional HTML template file. Must contain {{CONTENT}}; can use {{TITLE}}/{{DIGEST}}.",
    )
    parser.add_argument(
        "--style-preset",
        default="none",
        help="Optional styling preset for better WeChat typography. Supported: none, wechat-clean, wechat-greenbar.",
    )
    parser.add_argument(
        "--insert-title-in-content",
        action="store_true",
        help="Insert <h1>Title</h1> at the beginning of content HTML (in addition to WeChat title field).",
    )
    parser.add_argument(
        "--auto-cover",
        dest="auto_cover",
        action="store_true",
        help="If --cover/--thumb-media-id not provided, use the first image in the article as cover (default).",
    )
    parser.add_argument(
        "--no-auto-cover",
        dest="auto_cover",
        action="store_false",
        help="Disable auto cover selection; require --cover or --thumb-media-id.",
    )

    fetch_group = parser.add_mutually_exclusive_group()
    fetch_group.add_argument(
        "--fetch-remote-images",
        dest="fetch_remote_images",
        action="store_true",
        help="Download http(s) images, upload to WeChat, and replace URLs (default).",
    )
    fetch_group.add_argument(
        "--no-fetch-remote-images",
        dest="fetch_remote_images",
        action="store_false",
        help="Do not download remote images; keep their original URLs.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Do not call draft/add; print payload only.")
    parser.set_defaults(fetch_remote_images=True, auto_cover=True)
    args = parser.parse_args()

    article_path = Path(args.input).expanduser().resolve()
    if not article_path.exists():
        raise SystemExit(f"Input file not found: {article_path}")

    repo_root = find_repo_root(Path.cwd())
    secrets_file = Path(args.secrets_file).expanduser().resolve() if args.secrets_file else None
    creds = load_credentials(secrets_file)

    session = requests.Session()
    access_token = get_access_token(creds, session)

    raw = article_path.read_text(encoding="utf-8")
    title = args.title

    html: str
    if article_path.suffix.lower() in [".md", ".markdown"]:
        fm, body = extract_front_matter(raw)
        if not title:
            title = fm.get("title")
        html = markdown_to_html(body)
    else:
        html = raw

    if not title:
        raise SystemExit("Missing title. Provide --title or set title in Hugo front matter.")

    if bool(args.insert_title_in_content):
        html = f"<h1>{title}</h1>\n{html}"

    html = style_html(html=html, preset=str(args.style_preset))

    html, replaced, cover_candidate, cover_candidate_tmp = replace_images_in_html(
        html=html,
        article_path=article_path,
        repo_root=repo_root,
        access_token=access_token,
        session=session,
        fetch_remote_images=bool(args.fetch_remote_images),
    )

    thumb_media_id = (args.thumb_media_id or "").strip()
    if not thumb_media_id:
        if args.cover:
            cover_path = Path(args.cover).expanduser().resolve()
            if not cover_path.exists():
                raise SystemExit(f"Cover image not found: {cover_path}")
            thumb_media_id = upload_permanent_image(access_token, cover_path, session)
        elif bool(args.auto_cover):
            if cover_candidate is None:
                raise SystemExit(
                    "Missing cover. Provide --cover/--thumb-media-id, or include at least one image in the article "
                    "to auto-select a cover."
                )
            thumb_media_id = upload_permanent_image(access_token, cover_candidate, session)
        else:
            raise SystemExit("Missing cover. Provide --cover (file path) or --thumb-media-id.")

    if cover_candidate_tmp is not None:
        try:
            cover_candidate_tmp.unlink(missing_ok=True)
        except Exception:
            pass

    digest = args.digest or html_to_text_summary(html, limit=120)
    template_path = Path(args.template).expanduser().resolve() if args.template else None
    html = _apply_template(template_path=template_path, title=title, digest=digest, html=html)

    article: Dict[str, Any] = {
        "title": title,
        "author": args.author,
        "digest": digest,
        "content": html,
        "content_source_url": args.content_source_url,
        "thumb_media_id": thumb_media_id,
        "need_open_comment": 0,
        "only_fans_can_comment": 0,
    }

    result = create_draft(access_token=access_token, article=article, session=session, dry_run=args.dry_run)

    print(json.dumps({"result": result, "replaced_images": replaced}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
