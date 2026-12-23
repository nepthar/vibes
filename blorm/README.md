# blorm

Blorm (BLogging platfORM) turns a folder of plain-text posts into a site of
static files. It keeps no blog of its own: a blog is a folder, usually its own
git repo, that blorm works on.

```
blorm                 the command: draft, drafts, publish, save, build, preview
CONTEXT.md            what the words here mean
```

`blorm` needs Python 3.12+ and the renderer the blog's `site.toml` names.

## A blog

```
site.toml             title, subtitle, URL, banner, and the command that renders a post
drafts/               work in progress, never on the site: draft-<slug>.article
posts/<year>/         published posts: <yyyy-mm-dd>-<slug>.article, at /<year>/<slug>/
theme/                page.html, and the stylesheets, fonts and images it uses
media/                images and files posts refer to, served at /media/
public/               the rendered site, written by blorm; not committed
```

blorm works on the blog it is run in, or in a folder above that, so run it
from anywhere inside the blog. `-C DIR` names a blog instead:

```bash
blorm -C ~/Code/notes.parker.sh build
```

## The renderer

Posts are written in [Articles](https://github.com/nepthar/articles), but the
script only knows a command, `render` in `site.toml`. It runs that command
with the post on stdin and one of two flags:

- `--fragment` prints the post as an HTML `<article>` whose title is its
  first `<h1>`.
- `--meta` prints the post's metadata as a JSON object. `title` and `date`
  are the keys the script reads.

Any command that answers both can render the blog. This is the same shape as
Hugo's external helpers (asciidoctor, pandoc, rst2html), which get the content
on stdin and print HTML, with `--meta` added because here the metadata is part
of the post's format rather than a separate front matter.

## Theming

A blog's `theme/` is copied into its site, and `page.html` is the page every
post and the index are set in, with `$title`, `$site` and `$content` filled
in. The theme in notes.parker.sh keeps everything a look would change as
custom properties in `tokens.css`: type size and fonts, colors, the racing
stripes' three colors, margins, the text column and the cards. Its
`blog.css` uses only those.

A post whose renderer output has nothing for the margin (no sidenote, margin
note or figure caption) gets `<article class="narrow">`, so a theme can drop
the margin column for it. notes.parker.sh's theme shrinks its cards to the
text then. To change the look,
change values in `tokens.css`; to make another look, copy it. `banner` in
`site.toml` names the front page's image in `theme/`, and `subtitle`, if
set, is shown under the site's title and used as the feed's
description. `feed.xml` is the site's RSS feed: every published post in full, newest
first, with the post's links made absolute for feed readers. Every page names
it in its `<head>`, and the front page's footer links it. `language` in
`site.toml`, such as `en-us`, is given to readers if set. The front page ends
with an RSS link, a copyright notice for `author`, if
set, from the year of the first post to this one, and the blog's commit: the
first 8 characters of its sha, with `-dirty` when files have changed since.

A post's `location:` metadata is shown opposite its date; without one it
says "Somewhere in the ’verse".

## Writing

```bash
blorm draft "A Title"         # drafts/draft-a-title.article, opened in $EDITOR
blorm drafts                  # list drafts
blorm preview                 # posts and drafts at http://127.0.0.1:8000/
blorm publish a-title         # adds `date:`, moves it to posts/<year>/, commits, renders
blorm save "What changed"     # commits everything, renders public/
```

A post starts with metadata. `draft` writes `title:` and `started_at:`, the
day the draft was started, and `publish` adds `date:`, the day it was
published, and names the file for that day:

```
title: A Title
started_at: 2026-11-20
date: 2026-11-23

  The first paragraph.
```

`save` commits every change in the blog's repo with the message `save: What
changed`. A post's page lists the saves that touched it, with their dates,
from `git log`. Commits made any other way don't appear there. `build`
renders without committing.

When a post doesn't look the way you meant, ask the renderer. With Articles,
`--diagnose` writes a page showing how each line was read, and `fmt.py`
rewraps a file and warns about misread lines.

## Hosting

`public/` is plain static files; anything can serve it, and blorm doesn't
know what does. notes.parker.sh, for one, keeps a kelso bundle that serves a
copy of it; its README says how.
