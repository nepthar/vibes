# Blorm

Writing a blog's posts as text files and rendering them into a site of static files.
Serving that site is outside this context.

## Language

**Blorm**:
The blogging platform (BLogging platfORM): the `blorm` command that drafts, saves, publishes and renders a blog.
_Avoid_: the blog script, blog (for the tool)

**Blog**:
A folder with a `site.toml`, holding a site's drafts, posts, theme and media. Blorm works on one; it holds none itself.
_Avoid_: site (the rendered folder), project

**Post**:
A published text file, `posts/<year>/<yyyy-mm-dd>-<slug>.article`, dated by its `date:`. It appears on the site at `/<year>/<slug>/`.
_Avoid_: article (that is the renderer's word for the file format), entry

**Draft**:
A text file, `drafts/draft-<slug>.article`, that is not yet a post. Its `started_at:` is the day it was begun, and stays when it is published. It appears in a preview and never on the site.

**Slug**:
The name of a post or draft made from its title, as in `a-title`: its file name without the `draft-` or date prefix and the extension, and the last part of its address on the site.

**Publish**:
Turn a draft into a post: give it today's date and move it to `posts/<year>/`, named for that date.
_Avoid_: release, post (as a verb)

**Save**:
Commit every change in the blog and render the site again. A post's page lists the saves that touched it.
_Avoid_: revision (the old name), build (rendering without committing)

**Renderer**:
The command, named in `site.toml`, that turns one post into HTML. Blorm asks it for a fragment and for metadata, and knows nothing else about it.
_Avoid_: Articles (the renderer in use, not the role)

**Site**:
The rendered folder of static files, `public/`: a page per post, an index, a feed and the theme.
_Avoid_: build output, bundle

**Preview**:
The site rendered with drafts included and served on this machine.

**Theme**:
The page template, stylesheets and fonts that surround and style every post.
