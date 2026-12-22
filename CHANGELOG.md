# Changelog

All notable changes to stapel-cms are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pre-1.0 semver: **minor = breaking**, patch = compatible.

## [Unreleased]

- The `test` extra installs `stapel-cdn[images]` (stapel-cdn 0.34+ re-encodes
  uploads with libvips) and CI installs `libvips-dev`.
- `docs/errors.{en,es,ru}.md` regenerated: they gain stapel-cdn's three image
  sanitizer keys.

## [0.2.0] - 2026-12-16

Page and post media is claimed by construction. **Breaking for deployments**
(floors, backfill, one setting removed); the API (`docs/schema.json`) is
unchanged.

- **Fix: restoring a revision re-attached refs nobody claimed.** The old
  bookkeeping (`cdn.refs_sync` called after commit with a `media_refs`
  baseline) claimed only the working copy and the live/scheduled snapshots, so
  every other retained revision's media could be reaped 48 h after the edit
  dropped it, and a restore then pointed at media that was gone. Also, an unreachable
  CDN was a silent skip with no backfill.
- `Page.og_image`, `Post.og_image` and `Post.cover` are now `CdnRefField`s
  (stapel-core 0.105). `Page.cdn_claim` / `Post.cdn_claim` claim, under the
  keys 0.1.x already used (`cms/page/<pk>`, `cms/post/<pk>`), the union of
  those fields, the media refs of the block tree and **the snapshots of every
  retained revision**: a revision can be restored, so what it holds stays
  claimed until the revision is pruned (`REVISIONS_KEEP`), and pruning
  releases the refs only that revision held. Deleting a page or post releases
  the working copy and all its revisions. Every `save()` (create, update,
  restore, transition, `promote_due`) re-asserts the claim; no write path
  used `QuerySet.update` on a ref or watched field.
- **Removed setting `MEDIA_REFS_FUNCTION`** (it named the old sync Function;
  nothing reads it, a host that still sets it changes nothing). The model
  column `media_refs` stays unused for one minor and is dropped in 0.3.0.
- **Migration `0002_cdn_ref_fields`**: five `AlterField`, no DDL (`sqlmigrate`
  prints `-- (no-op)` on PostgreSQL 16). The ref columns are 200 characters,
  wide enough for `<type>/<64 hex>`; nothing is widened.
- **Floors**: `stapel-core>=0.105.0,<1.0`; test extra `stapel-cdn>=0.33.0,<1.0`;
  `cdn_claim_proof = "require"` in the pytest config. `docs/errors.*`
  regenerated for core 0.105 (one core-owned error added).
- **Tests**: `tests/test_cdn_claims.py` (replaces `tests/test_media.py`) runs
  the real sweep a TTL plus an hour ahead over pages and posts: survival through
  publish and archive, replaced and pruned revisions, restore, schedule +
  `promote_due`, delete released, a bare `update()` refused, key and migration
  pinned. Seven of its nine tests are red against 0.1.0 (the page-survival and
  schedule/`promote_due` proofs already held there and stay as regression guards).
- **Upgrade (hosts running the CDN)**: pause the CDN sweep, deploy, run
  `manage.py cdn_claims_sync --json`, run it again and check `added: 0`, check
  `manage.py cdn_sweep_unclaimed --dry-run --as-of +49h --json` lists none of
  your media, restore the sweep. Details in MODULE.md.

## [0.1.0] - 2026-11-28

- **Contract profile 2:** `docs/schema.v2.json` beside `docs/schema.json`, for
  a native client generator; `tests/test_contract_profile2.py` on stapel-tools
  0.84.0 `contract_gates`; `make contract-check` in CI. Requires
  stapel-core 0.99.3 (errors.json and the generic 404 binding).

### Added
- Pages in a slug tree (path unique per site and locale), blog posts with
  tags, date and tag archives and an RSS/Atom feed, menus with page / post /
  URL / named-route targets, SEO fields, redirects.
- Typed block registry (MERGE over built-ins `rich_text`, `hero`, `faq`,
  `gallery`, `embed`, `form`, `listing_rail`) validated by pydantic models;
  rich text is a ProseMirror/TipTap JSON document; one safe-URL rule for
  every link; embed host allowlist (a capabilities axis, published to
  renderers as `meta.embed_hosts` in every resolve answer); the `form` block is checked through
  stapel-forms' `forms.form.exists` (unknown refused on save, unpublished
  refused on publish, unreachable = shape check plus a staff `warnings`
  entry).
- Workflow draft → scheduled → published → archived with full-snapshot
  revisions and restore, signed preview tokens, optimistic lock on
  `version`; the public reads the published snapshot only.
- Automatic redirects when a published page subtree or post moves (chains
  collapse, a page beats a redirect).
- Site scoping through the stapel-core site registry, locale variants with a
  fallback chain and hreflang alternates, optional machine translation via a
  comm Function (stapel-translate's `translate.text`): human text only —
  block fields declared `x-cms-translatable`, rich-text nodes one by one —
  long texts split at sentences, batches chunked to the provider's bounds,
  all-or-nothing with a 503 `reason`.
- Cached public read API (per-site generation token, ETag / Last-Modified,
  304); public page and post answers carry `media` (images described by
  `cdn.describe_many` in core's `StapelImage` shape, bare refs kept) and
  `seo.og_image_url`, refs only when the cdn is unreachable and staff API (`STAFF_AUTHZ` = `staff` | `model_perms`).
- Facts `cms.page.published`, `cms.page.unpublished`, `cms.post.published`,
  `cms.post.unpublished`, `cms.menu.changed`, `cms.redirect.created`;
  Functions `cms.sitemap_entries`, `cms.resolve_path`, `cms.feed`;
  `cms.sitemap_entries` is a provider of stapel-core's sitemap aggregator
  (registered when core has it; publish / unpublish / move drop the site's
  cached sitemaps; hreflang alternates for variant groups);
  `user.merged` consumer; GDPR owner (staff ids pseudonymized, content kept).
- Error catalogs `translations/errors.{ru,es}.json` (every cms-owned key)
  and the per-language references `docs/errors.{en,ru,es}.md`.
- `cms_seed` (about, contacts, terms, privacy, FAQ as drafts),
  `cms_publish_due` and the beat entry, admin, system checks E001–E005,
  W001–W003.
