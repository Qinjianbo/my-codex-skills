---
name: hugo-write-deploy
description: >-
  Write, edit, and publish Hugo blog posts: turn raw notes into a clean Markdown post with YAML front matter, place/update it under content/posts, then build and deploy (e.g. run deploy.sh).
  Use for requests like "写一篇文章并发布/部署", "优化这篇文章并发布", "publish/deploy Hugo post", or "run deploy.sh".
---

# Hugo Write & Deploy (Hugo 文章撰写 + 发布)

## Workflow

Goal: create/update a Hugo post and (optionally) publish it by running the repo's deploy script.

### 1) Clarify Inputs (ask only if missing)

- Target: new post or edit existing post?
- Publish now? (If yes, run `./deploy.sh` at the end.)
- Title: provided by user, or propose 3 options and confirm.
- Tags/categories: use user input, or infer a reasonable default.
- URL stability: ask before changing filename/slug of an existing post.

### 2) Locate Post Directory + Conventions

- Prefer `content/posts/`. If uncertain, search for a `content/` dir and sample existing posts.
- Peek 1-2 recent posts to copy the site's front matter style/fields and defaults (author, timezone, optional cover/avatar fields).

Useful commands:

```bash
ls content
ls content/posts
rg -n "author:" content/posts -S | head
```

### 3) Create/Update the Post Markdown

#### File naming (new post)
Prefer: `YYYY-MM-DD-<short-slug>.md` under `content/posts/`.

#### Front matter (keep minimal, match repo style)
Use YAML front matter (`---` blocks). Include at least:

- `title`
- `date` (now)
- `lastmod` (now; if editing, update this)
- `author` (reuse repo default if present)
- `tags` / `categories`
- `draft` (`false` if publishing)
- `description` (1 sentence)

See `references/frontmatter.md` for templates.

#### Content style (keep concise)
- 1 short intro paragraph, then `<!--more-->`.
- Use clear headings; prefer bullets/steps.
- If the post is a "技巧/教程", include: "适用场景/注意事项/一句话总结".

### 4) Build + Publish

If the user asked to publish/deploy:

```bash
./deploy.sh
```

If the user only wants a local check (no deploy), build locally:

```bash
hugo -D -d public
```

### 5) Verify the Post Is Published

After build/deploy, confirm the post shows up in `public/`:

```bash
rg -n "<POST_TITLE>" public/index.xml public/archives/index.html -S
./scripts/find_post_url.sh "<POST_TITLE>"
```

If deploy logs a warning but exits 0, call it out and proceed; if deploy fails (non-zero), stop and report the error.

---
