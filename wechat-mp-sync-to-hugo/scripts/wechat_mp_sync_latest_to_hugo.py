#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

try:
    import requests
except ModuleNotFoundError:
    raise SystemExit(
        "Missing dependency: requests\n"
        "Run one of:\n"
        "1) python3 -m pip install -r "
        "/Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/scripts/requirements.txt\n"
        "2) /Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/scripts/bootstrap_venv.sh\n"
        "   then use: "
        "/Users/qinjianbo/.codex/skills/wechat-mp-sync-to-hugo/.venv/bin/python ..."
    )

ACCESS_TOKEN_URL = "https://api.weixin.qq.com/cgi-bin/token"
FREEPUBLISH_BATCHGET_URL = "https://api.weixin.qq.com/cgi-bin/freepublish/batchget"
FREEPUBLISH_GETARTICLE_URL = "https://api.weixin.qq.com/cgi-bin/freepublish/getarticle"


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
    candidates: List[Path] = []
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

    def get(name: str) -> str:
        return (os.environ.get(name) or file_env.get(name) or "").strip()

    appid = get("WECHAT_MP_APPID") or get("WECHAT_APPID") or get("WX_APPID")
    appsecret = get("WECHAT_MP_APPSECRET") or get("WECHAT_APPSECRET") or get("WX_APPSECRET")

    if not appid or not appsecret:
        raise SystemExit(
            "Missing credentials. Set WECHAT_MP_APPID/WECHAT_MP_APPSECRET "
            "or create ~/.codex/wechat-mp.env"
        )

    return Credentials(appid=appid, appsecret=appsecret)


def _cache_dir() -> Path:
    p = Path.home() / ".codex" / "cache" / "wechat-mp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _token_cache_path() -> Path:
    return _cache_dir() / "access_token.json"


def _ensure_ok_wechat_json(data: Dict[str, Any], context: str) -> None:
    errcode = data.get("errcode", 0)
    if errcode and errcode != 0:
        errmsg = data.get("errmsg", "")
        if int(errcode) == 48001 and context.startswith("freepublish/"):
            raise SystemExit(
                "WeChat API error (api unauthorized): freepublish API is not authorized for this account.\n"
                "Likely causes:\n"
                "1) AppID/AppSecret is from a different app (e.g. mini-program), not this Official Account.\n"
                "2) Current Official Account type/verification level does not have freepublish API permission.\n"
                "3) Interface permission not enabled in MP admin console.\n"
                "Check in MP admin: 开发 -> 接口权限 / 基本配置, then retry.\n"
                f"Raw error: errcode={errcode} errmsg={errmsg}"
            )
        raise SystemExit(f"WeChat API error ({context}): errcode={errcode} errmsg={errmsg}")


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
        json.dumps({"access_token": token, "expires_at": now + expires_in}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return token


def batch_get_published(access_token: str, session: requests.Session, count: int = 20) -> List[Dict[str, Any]]:
    payload = {"offset": 0, "count": count, "no_content": 1}
    resp = session.post(
        FREEPUBLISH_BATCHGET_URL,
        params={"access_token": access_token},
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=60,
    )
    data = resp.json()
    _ensure_ok_wechat_json(data, "freepublish/batchget")
    items = data.get("item") or []
    if not isinstance(items, list):
        return []
    return items


def _extract_news_items(article_detail: Any) -> List[Dict[str, Any]]:
    if isinstance(article_detail, dict):
        for key in ("item", "news_item", "articles"):
            v = article_detail.get(key)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    if isinstance(article_detail, list):
        return [x for x in article_detail if isinstance(x, dict)]
    return []


def select_latest_article_meta(batch_items: List[Dict[str, Any]]) -> Dict[str, Any]:
    candidates: List[Dict[str, Any]] = []

    for entry in batch_items:
        if not isinstance(entry, dict):
            continue

        article_id = str(entry.get("article_id") or "").strip()
        publish_time = int(entry.get("publish_time") or entry.get("update_time") or 0)
        news_items = _extract_news_items(entry.get("article_detail") or entry.get("content") or {})

        if news_items:
            for idx, n in enumerate(news_items):
                title = str(n.get("title") or "").strip()
                url = str(n.get("url") or n.get("link") or "").strip()
                candidates.append(
                    {
                        "article_id": article_id,
                        "publish_time": publish_time,
                        "idx": idx,
                        "title": title,
                        "url": url,
                    }
                )
        else:
            candidates.append(
                {
                    "article_id": article_id,
                    "publish_time": publish_time,
                    "idx": 0,
                    "title": str(entry.get("title") or "").strip(),
                    "url": str(entry.get("url") or "").strip(),
                }
            )

    if not candidates:
        raise SystemExit("No published article returned from freepublish/batchget.")

    candidates.sort(key=lambda x: (x.get("publish_time", 0), -x.get("idx", 0)), reverse=True)
    return candidates[0]


def get_article_content(
    access_token: str,
    article_id: str,
    preferred_title: str,
    preferred_url: str,
    session: requests.Session,
) -> Dict[str, Any]:
    payload = {"article_id": article_id}
    resp = session.post(
        FREEPUBLISH_GETARTICLE_URL,
        params={"access_token": access_token},
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=60,
    )
    data = resp.json()
    _ensure_ok_wechat_json(data, "freepublish/getarticle")

    news_items = _extract_news_items(data.get("news_item") or data.get("article_detail") or data)
    if not news_items:
        raise SystemExit("freepublish/getarticle returned no news_item.")

    def score(item: Dict[str, Any]) -> int:
        s = 0
        t = str(item.get("title") or "").strip()
        u = str(item.get("url") or item.get("link") or "").strip()
        if preferred_title and t == preferred_title:
            s += 2
        if preferred_url and u == preferred_url:
            s += 3
        return s

    selected = sorted(news_items, key=score, reverse=True)[0]
    title = str(selected.get("title") or preferred_title or "").strip()
    url = str(selected.get("url") or selected.get("link") or preferred_url or "").strip()
    content = str(selected.get("content") or "").strip()
    digest = str(selected.get("digest") or "").strip()
    source_url = str(selected.get("content_source_url") or "").strip()
    author = str(selected.get("author") or "").strip()

    if not title:
        raise SystemExit("Unable to determine article title.")
    if not content:
        raise SystemExit("No content in selected article.")

    return {
        "article_id": article_id,
        "title": title,
        "url": url,
        "content": content,
        "digest": digest,
        "content_source_url": source_url,
        "author": author,
        "publish_time": 0,
    }


def _extract_meta_content(html: str, prop_or_name: str) -> str:
    pattern = re.compile(
        r"<meta[^>]+(?:property|name)\s*=\s*['\"]"
        + re.escape(prop_or_name)
        + r"['\"][^>]+content\s*=\s*['\"](.*?)['\"][^>]*>",
        re.I | re.S,
    )
    m = pattern.search(html)
    if not m:
        return ""
    return unescape(m.group(1).strip())


def _extract_js_var(html: str, var_name: str) -> str:
    m = re.search(
        rf"\bvar\s+{re.escape(var_name)}\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|(\d+))",
        html,
        re.S,
    )
    if not m:
        return ""
    return unescape(next((g for g in m.groups() if g is not None), "").strip())


def _extract_element_inner_html_by_id(html: str, element_id: str) -> str:
    start_re = re.compile(
        r"<(?P<tag>[a-zA-Z0-9]+)\b[^>]*\bid\s*=\s*['\"]"
        + re.escape(element_id)
        + r"['\"][^>]*>",
        re.I,
    )
    m = start_re.search(html)
    if not m:
        return ""

    tag = m.group("tag")
    open_end = m.end()
    pos = open_end
    depth = 1
    token_re = re.compile(rf"</?{re.escape(tag)}\b[^>]*>", re.I)
    while True:
        t = token_re.search(html, pos)
        if not t:
            break
        token = t.group(0)
        if token.startswith("</"):
            depth -= 1
            if depth == 0:
                return html[open_end : t.start()].strip()
        elif not token.endswith("/>"):
            depth += 1
        pos = t.end()
    return ""


def _normalize_wechat_url(url: str) -> str:
    parsed = urlparse(url)
    return parsed._replace(fragment="").geturl()


def _article_id_from_url(url: str) -> str:
    parsed = urlparse(url)
    q = parse_qs(parsed.query)
    mid = (q.get("mid") or [""])[0]
    idx = (q.get("idx") or [""])[0]
    sn = (q.get("sn") or [""])[0]
    if mid and idx and sn:
        return f"url:{mid}:{idx}:{sn}"
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return f"url:{digest}"


def fetch_article_from_wechat_url(url: str, session: requests.Session) -> Dict[str, Any]:
    normalized_url = _normalize_wechat_url(url)
    resp = session.get(
        normalized_url,
        timeout=60,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"
            )
        },
    )
    resp.raise_for_status()
    html = resp.text

    title = (_extract_meta_content(html, "og:title") or _extract_js_var(html, "msg_title") or "").strip()
    if not title:
        title = "微信公众号文章"

    content_html = _extract_element_inner_html_by_id(html, "js_content")
    if not content_html:
        raise SystemExit("Unable to extract article content from URL (missing #js_content).")

    author = (_extract_meta_content(html, "og:article:author") or _extract_js_var(html, "nickname") or "").strip()
    source_url = _extract_js_var(html, "msg_source_url")
    digest = _extract_meta_content(html, "description")
    publish_ts_raw = _extract_js_var(html, "ct")
    publish_ts = int(publish_ts_raw) if publish_ts_raw.isdigit() else 0

    return {
        "article_id": _article_id_from_url(normalized_url),
        "title": title,
        "url": normalized_url,
        "content": content_html,
        "digest": digest,
        "content_source_url": source_url,
        "author": author,
        "publish_time": publish_ts,
    }


def normalize_title(s: str) -> str:
    out = s.strip().lower()
    out = re.sub(r"\s+", "", out)
    out = re.sub(r"[\-_:：，。！？!?,\.\(\)（）\[\]【】'\"`·]+", "", out)
    return out


def parse_front_matter(md_text: str) -> Dict[str, str]:
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}

    fm: Dict[str, str] = {}
    for i in range(1, len(lines)):
        line = lines[i]
        if line.strip() == "---":
            break
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key:
            fm[key] = value
    return fm


def detect_synced_post(posts_dir: Path, article_id: str, url: str, title: str) -> Optional[Path]:
    title_norm = normalize_title(title)
    for p in sorted(posts_dir.glob("*.md")):
        text = p.read_text(encoding="utf-8", errors="ignore")
        fm = parse_front_matter(text)

        if article_id and (fm.get("wechat_article_id") or "").strip() == article_id:
            return p

        if url:
            for key in ("wechat_url", "source_url", "content_source_url"):
                if (fm.get(key) or "").strip() == url:
                    return p

        existing_title = (fm.get("title") or "").strip()
        if title_norm and normalize_title(existing_title) == title_norm:
            if (fm.get("wechat_sync") or "").strip().lower() in {"true", "1", "yes"}:
                return p

    return None


def _to_local_iso(ts: int) -> str:
    if ts <= 0:
        dt = datetime.now().astimezone()
    else:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()
    return dt.isoformat(timespec="seconds")


def _date_prefix(ts: int) -> str:
    if ts <= 0:
        dt = datetime.now().astimezone()
    else:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()
    return dt.strftime("%Y-%m-%d")


def slugify(title: str, article_id: str) -> str:
    s = title.lower().strip()
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    if not s:
        s = f"wechat-article-{article_id or int(time.time())}"
    return s[:80]


def choose_output_path(posts_dir: Path, ts: int, title: str, article_id: str) -> Path:
    date_part = _date_prefix(ts)
    slug = slugify(title, article_id)
    candidate = posts_dir / f"{date_part}-{slug}.md"
    if not candidate.exists():
        return candidate

    i = 2
    while True:
        candidate = posts_dir / f"{date_part}-{slug}-{i}.md"
        if not candidate.exists():
            return candidate
        i += 1


def _pick_description(digest: str, content: str) -> str:
    if digest:
        return digest[:140]
    txt = re.sub(r"<[^>]+>", " ", content)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:140]


def _normalize_wechat_images(html: str) -> str:
    def repl(tag: re.Match[str]) -> str:
        full = tag.group(0)
        if re.search(r'\ssrc\s*=\s*["\']', full, flags=re.I):
            return full
        m = re.search(r'\sdata-src\s*=\s*(["\'])(.*?)\1', full, flags=re.I)
        if not m:
            return full
        url = m.group(2)
        return full[:-1] + f' src="{url}">'

    return re.sub(r"<img\b[^>]*>", repl, html, flags=re.I)


def build_markdown(
    *,
    title: str,
    description: str,
    published_iso: str,
    author: str,
    article_id: str,
    wechat_url: str,
    source_url: str,
    content_html: str,
    tags: List[str],
    categories: List[str],
) -> str:
    content_html = _normalize_wechat_images(content_html)

    tags_yaml = "\n".join([f"  - {t}" for t in tags])
    categories_yaml = "\n".join([f"  - {c}" for c in categories])

    front_matter = (
        "---\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"date: {published_iso}\n"
        f"lastmod: {published_iso}\n"
        f"author: {json.dumps(author, ensure_ascii=False)}\n"
        "draft: false\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "wechat_sync: true\n"
        f"wechat_article_id: {json.dumps(article_id, ensure_ascii=False)}\n"
        f"wechat_url: {json.dumps(wechat_url, ensure_ascii=False)}\n"
        f"source_url: {json.dumps(source_url, ensure_ascii=False)}\n"
        "categories:\n"
        f"{categories_yaml}\n"
        "tags:\n"
        f"{tags_yaml}\n"
        "---\n"
    )

    source_line = f"本文同步自微信公众号，原文链接：[{wechat_url}]({wechat_url})" if wechat_url else "本文同步自微信公众号。"
    if source_url:
        source_line += f"\n\n外部来源链接：[{source_url}]({source_url})"

    body = f"{source_line}\n\n<!--more-->\n\n## 正文\n\n{content_html}\n"
    return front_matter + "\n" + body


def find_repo_root(start: Path) -> Path:
    p = start.resolve()
    for candidate in [p] + list(p.parents):
        if (candidate / "content").exists() and ((candidate / "config.toml").exists() or (candidate / "config.yml").exists()):
            return candidate
    return start.resolve()


def run_deploy(repo_root: Path) -> None:
    deploy_script = repo_root / "deploy.sh"
    if not deploy_script.exists():
        raise SystemExit(f"deploy.sh not found: {deploy_script}")
    subprocess.run(["bash", str(deploy_script)], cwd=str(repo_root), check=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sync WeChat article to Hugo (from freepublish APIs or a specific --wechat-url)."
    )
    parser.add_argument("--repo-root", help="Hugo repo root path. Default: auto-detect from current directory.")
    parser.add_argument("--posts-dir", default="content/posts", help="Posts directory relative to repo root.")
    parser.add_argument("--wechat-url", help="Sync from a specific WeChat article URL (no freepublish permission needed).")
    parser.add_argument("--secrets-file", help="Optional secrets file path.")
    parser.add_argument("--scan-count", type=int, default=20, help="How many recent published entries to scan in API mode.")
    parser.add_argument("--author", default="胡巴", help="Fallback author for generated post.")
    parser.add_argument("--tags", default="微信公众号,同步", help="Comma-separated tags.")
    parser.add_argument("--categories", default="微信公众号", help="Comma-separated categories.")
    parser.add_argument("--no-deploy", action="store_true", help="Do not run deploy.sh after sync.")
    parser.add_argument("--force", action="store_true", help="Force create post even if appears synced.")
    parser.add_argument("--dry-run", action="store_true", help="Do not write files or deploy.")
    args = parser.parse_args()

    cwd = Path.cwd()
    repo_root = Path(args.repo_root).expanduser().resolve() if args.repo_root else find_repo_root(cwd)
    posts_dir = (repo_root / args.posts_dir).resolve()
    if not posts_dir.exists():
        raise SystemExit(f"Posts dir does not exist: {posts_dir}")

    tags = [x.strip() for x in args.tags.split(",") if x.strip()]
    categories = [x.strip() for x in args.categories.split(",") if x.strip()]
    session = requests.Session()

    if args.wechat_url:
        content_obj = fetch_article_from_wechat_url(args.wechat_url, session)
        article_id = str(content_obj.get("article_id") or "").strip()
        publish_time = int(content_obj.get("publish_time") or 0)
        title = content_obj["title"]
        wechat_url = content_obj["url"]
        source_url = content_obj["content_source_url"]
        content_html = content_obj["content"]
        description = _pick_description(content_obj.get("digest", ""), content_html)
        author = content_obj.get("author") or args.author
        published_iso = _to_local_iso(publish_time)
    else:
        creds = load_credentials(Path(args.secrets_file).expanduser() if args.secrets_file else None)
        access_token = get_access_token(creds, session)

        batch_items = batch_get_published(access_token, session, count=args.scan_count)
        latest = select_latest_article_meta(batch_items)

        article_id = str(latest.get("article_id") or "").strip()
        publish_time = int(latest.get("publish_time") or 0)
        title_hint = str(latest.get("title") or "").strip()
        url_hint = str(latest.get("url") or "").strip()

        content_obj = get_article_content(access_token, article_id, title_hint, url_hint, session)
        title = content_obj["title"]
        wechat_url = content_obj["url"] or url_hint
        source_url = content_obj["content_source_url"]
        content_html = content_obj["content"]
        description = _pick_description(content_obj.get("digest", ""), content_html)
        author = content_obj.get("author") or args.author
        published_iso = _to_local_iso(publish_time)

    synced = detect_synced_post(posts_dir, article_id, wechat_url, title)
    result: Dict[str, Any] = {
        "repo_root": str(repo_root),
        "posts_dir": str(posts_dir),
        "latest_article": {
            "title": title,
            "article_id": article_id,
            "wechat_url": wechat_url,
            "publish_time": publish_time,
            "published_iso": published_iso,
        },
        "already_synced": bool(synced),
        "synced_post": str(synced) if synced else None,
        "created_post": None,
        "deployed": False,
        "dry_run": args.dry_run,
    }

    if synced and not args.force:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    out_path = choose_output_path(posts_dir, publish_time, title, article_id)
    markdown = build_markdown(
        title=title,
        description=description,
        published_iso=published_iso,
        author=author,
        article_id=article_id,
        wechat_url=wechat_url,
        source_url=source_url,
        content_html=content_html,
        tags=tags,
        categories=categories,
    )

    result["created_post"] = str(out_path)

    if not args.dry_run:
        out_path.write_text(markdown, encoding="utf-8")
        if not args.no_deploy:
            run_deploy(repo_root)
            result["deployed"] = True

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
