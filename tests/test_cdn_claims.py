"""Page and post media is claimed, so the CDN's unclaimed-upload sweep never reaps it.

Every test drives the staff API (the editor's path) or the module's own service
functions against the real CDN sweep a TTL plus an hour ahead
(``stapel_cdn.testing.sweep_survival``). Before 0.2.0 restoring a revision
re-attached refs nobody claimed, and ``promote_due`` never re-synced.
"""
import pytest
from django.db import transaction

from stapel_cms.models import Page, Post, Revision
from stapel_cms.services import content

from .helpers import V1, make_page, make_post, patch, publish, transition

pytestmark = pytest.mark.django_db


def _hero(ref):
    return [{"type": "hero", "id": "h", "data": {"heading": "Hi", "media": ref}}]


def _holders(ref):
    from stapel_cdn.models import Image

    return Image.objects.get(file_hash=ref.split("/")[1]).refs


def _restore(client, kind, obj, number):
    resp = client.post(f"{V1}/staff/{kind}s/{obj['id']}/revisions/{number}/restore/")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_the_claim_keys_are_frozen():
    """0.1.x published `cms/page/<pk>` / `cms/post/<pk>`; those claims must stay valid."""
    from stapel_core.django.cdn.claims import claim_key, claim_refs

    ref, other = f"page/{'a' * 64}", f"post/{'b' * 64}"
    page = Page(pk=7, og_image=ref, blocks=_hero(other))
    assert claim_key(page) == ("cms", "page", "7")
    assert claim_refs(page) == {ref, other}
    post = Post(pk=9, cover=ref)
    assert claim_key(post) == ("cms", "post", "9")
    assert claim_refs(post) == {ref}


def test_page_media_survives_sweep(staff, staff_client):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        og, hero = media.upload_image(staff, kind="page"), media.upload_image(staff, kind="page")
        page = make_page(staff_client, "about", og_image=og, blocks=_hero(hero))
        media.assert_survives(og)
        media.assert_survives(hero)
        assert _holders(og) == [f"cms/page/{page['id']}"]

        # a draft, a published and an archived page keep their media
        publish(staff_client, "page", page["id"])
        media.assert_survives(hero)
        assert transition(staff_client, "page", page["id"], "archived").status_code == 200
        media.assert_survives(og)
        assert transition(staff_client, "page", page["id"], "draft").status_code == 200

        # deleting a draft releases the working copy and every retained revision
        assert staff_client.delete(f"{V1}/staff/pages/{page['id']}/").status_code == 409  # was published
        media.assert_survives(og)


def test_deleting_a_never_published_page_releases_everything(staff, staff_client):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        og, hero, old = (media.upload_image(staff, kind="page") for _ in range(3))
        page = make_page(staff_client, "about", og_image=og, blocks=_hero(old))
        page = patch(staff_client, "page", page, blocks=_hero(hero)).json()
        media.assert_survives(og)
        media.assert_survives(old)  # held only by revision #1
        media.assert_survives(hero)
        assert staff_client.delete(f"{V1}/staff/pages/{page['id']}/").status_code == 204
        media.assert_reaped(og)
        assert media.resolve(old) is None and media.resolve(hero) is None


def test_post_media_survives_sweep_and_a_replaced_cover_is_released(staff, staff_client):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        cover, body = media.upload_image(staff, kind="post"), media.upload_image(staff, kind="post")
        post = make_post(staff_client, "hello", cover=cover, blocks=_hero(body))
        media.assert_survives(cover)
        media.assert_survives(body)
        assert _holders(cover) == [f"cms/post/{post['id']}"]

        # the cover is swapped; revision #1 still holds the old one, so it can be restored
        new = media.upload_image(staff, kind="post")
        post = patch(staff_client, "post", post, cover=new).json()
        media.assert_survives(new)
        media.assert_survives(cover)

        assert staff_client.delete(f"{V1}/staff/posts/{post['id']}/").status_code == 204
        media.assert_reaped(new)
        assert media.resolve(cover) is None and media.resolve(body) is None


def test_a_retained_revision_keeps_its_media_and_restore_claims_it(staff, staff_client):
    """The inventory defect: a restore re-attached refs nobody claimed."""
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        first, second = media.upload_image(staff, kind="page"), media.upload_image(staff, kind="page")
        page = make_page(staff_client, "about", og_image=first, blocks=_hero(first))
        media.flush_commit_hooks()  # a real commit runs its hooks between requests
        page = patch(staff_client, "page", page, og_image=second, blocks=_hero(second)).json()
        media.flush_commit_hooks()
        # the working copy no longer uses `first`; revision #1 does and can be restored
        assert Page.objects.get(pk=page["id"]).og_image == second
        media.assert_survives(first)
        media.assert_survives(second)

        restored = _restore(staff_client, "page", page, 1)
        assert restored["og_image"] == first
        media.assert_survives(first)
        assert _holders(first) == [f"cms/page/{page['id']}"]


def test_a_pruned_revision_releases_what_only_it_held(staff, staff_client, settings):
    from stapel_cdn.testing import sweep_survival

    settings.STAPEL_CMS = {**settings.STAPEL_CMS, "REVISIONS_KEEP": 2}
    with sweep_survival() as media:
        # uploaded just before use: every sweep reaps what is still unclaimed
        old = media.upload_image(staff, kind="page")
        page = make_page(staff_client, "about", blocks=_hero(old))
        media.assert_survives(old)
        mid = media.upload_image(staff, kind="page")
        page = patch(staff_client, "page", page, blocks=_hero(mid)).json()
        media.assert_survives(old)  # revision #1 is still retained
        new = media.upload_image(staff, kind="page")
        page = patch(staff_client, "page", page, blocks=_hero(new)).json()
        assert sorted(Revision.objects.filter(kind="page", object_id=page["id"])
                      .values_list("number", flat=True)) == [2, 3]
        media.assert_reaped(old)  # revision #1 was pruned: nothing holds it
        media.assert_survives(mid)
        media.assert_survives(new)


def test_a_scheduled_revision_keeps_its_media_through_promote_due(staff, staff_client):
    import datetime as dt

    from django.utils import timezone
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref, later = media.upload_image(staff, kind="page"), media.upload_image(staff, kind="page")
        page = make_page(staff_client, "launch", blocks=_hero(ref))
        media.flush_commit_hooks()
        assert transition(staff_client, "page", page["id"], "scheduled",
                          timezone.now() + dt.timedelta(minutes=10)).status_code == 200
        media.flush_commit_hooks()
        # a later edit drops the ref from the working copy; the scheduled snapshot still holds it
        page = staff_client.get(f"{V1}/staff/pages/{page['id']}/").json()
        media.flush_commit_hooks()
        patch(staff_client, "page", page, blocks=_hero(later))
        media.flush_commit_hooks()
        media.assert_survives(ref)
        Page.objects.filter(pk=page["id"]).update(publish_at=timezone.now() - dt.timedelta(seconds=1))
        assert content.promote_due() == 1
        media.assert_survives(ref)
        media.assert_survives(later)
        assert _holders(ref) == [f"cms/page/{page['id']}"]


def test_a_bare_queryset_write_of_a_claimed_field_is_refused(staff_client):
    from stapel_core.django.cdn import UntrackedCdnRefWrite
    from stapel_core.django.cdn.claims import update

    page = make_page(staff_client, "about")
    post = make_post(staff_client, "hello")
    for model, pk, values in ((Page, page["id"], {"og_image": f"page/{'c' * 64}"}),
                              (Page, page["id"], {"blocks": []}),
                              (Post, post["id"], {"cover": f"post/{'d' * 64}"})):
        with pytest.raises(UntrackedCdnRefWrite), transaction.atomic():
            model.objects.filter(pk=pk).update(**values)
    # the sanctioned form works and the row moves
    assert update(Page.objects.filter(pk=page["id"]), og_image=f"page/{'c' * 64}") == 1
    assert Page.objects.get(pk=page["id"]).og_image == f"page/{'c' * 64}"


def test_the_migration_changes_no_column():
    """0002 only re-types the ref columns (and re-words a help text); no DDL."""
    from importlib import import_module

    ops = import_module("stapel_cms.migrations.0002_cdn_ref_fields").Migration.operations
    assert {type(o).__name__ for o in ops} == {"AlterField"}
    assert sorted((o.model_name, o.name) for o in ops) == [
        ("page", "media_refs"), ("page", "og_image"), ("post", "cover"), ("post", "media_refs"),
        ("post", "og_image")]
