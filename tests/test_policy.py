"""The confidentiality core: tiers, blinding, conflict check (PRD §3, §4, FR-5, FR-19, FR-21)."""
import json

from otto.access.policy import Decision
from otto.models import Tier


def _dump(view) -> str:
    return json.dumps(view.model_dump()).lower()


def test_seed_blinded_versions_contain_no_identifying_names(content):
    for cs in content.case_studies.values():
        blob = json.dumps(cs.blinded.model_dump()).lower() + cs.client_descriptor.lower() + (cs.brand_descriptor or "").lower()
        for name in cs.identifying_names() + cs.client_domains:
            assert name.lower() not in blob, f"{cs.id} blinded copy leaks {name}"


def test_public_visitor_sees_only_blinded(policy, make_ctx, content):
    ctx = make_ctx()
    assert ctx.tier == Tier.PUBLIC
    all_names = content.all_identifying_names()
    for v in policy.visible_views(ctx):
        assert not v.named
        blob = _dump(v)
        for n in all_names:
            assert n.lower() not in blob, f"{v.id} leaks {n} to a public visitor"


def test_never_in_agent_is_excluded_at_every_tier(policy, make_ctx):
    for ctx in (make_ctx(), make_ctx("a@acmemotors.test"), make_ctx("a@acmemotors.test", deep=True)):
        assert "cs-crisis-restricted" not in {v.id for v in policy.visible_views(ctx)}


def test_neutral_client_side_visitor_unlocks_cleared_names(policy, make_ctx, content):
    ctx = make_ctx("jane@acmemotors.test")
    assert ctx.tier == Tier.VERIFIED
    views = {v.id: v for v in policy.visible_views(ctx)}
    assert views["cs-onc-launch"].named and views["cs-onc-launch"].client == "Veridian Pharma"
    assert views["cs-snack-launch"].named


def test_not_cleared_case_study_stays_blinded_at_every_tier(policy, make_ctx):
    for ctx in (make_ctx("a@acmemotors.test"), make_ctx("a@acmemotors.test", deep=True)):
        v = policy.view(policy.content.case_studies["cs-home-care"], ctx)
        assert not v.named and "bramblecrest" not in _dump(v) and "gleamwell" not in _dump(v)


def test_agency_and_non_corporate_stay_blinded(policy, make_ctx):
    for email in ("sam@kestrel-partners.test", "dr@ashford-university.test", "x@unknown-co.test"):
        ctx = make_ctx(email)
        assert ctx.verified and ctx.tier == Tier.PUBLIC
        assert all(not v.named for v in policy.visible_views(ctx))


def test_conflict_same_company_and_parent_family(policy, make_ctx):
    cs = policy.content.case_studies["cs-onc-launch"]
    for email in ("a@veridian.test", "b@veridian-onc.test", "c@veridianholdings.test"):
        ctx = make_ctx(email)
        decision, rule = policy.decide(cs, ctx)
        assert decision == Decision.BLINDED and rule == "conflict:same_company", email
        v = policy.view(cs, ctx)
        assert v.conflict_blinded and "veridian" not in _dump(v) and "quorvant" not in _dump(v)


def test_conflict_direct_competitor(policy, make_ctx):
    cs = policy.content.case_studies["cs-onc-launch"]
    ctx = make_ctx("jane@marlowe-bio.test")
    assert policy.decide(cs, ctx) == (Decision.BLINDED, "conflict:competitor")
    # ...while non-conflicting case studies stay named for the same visitor
    assert policy.view(policy.content.case_studies["cs-snack-launch"], ctx).named


def test_sector_default_competitor_list_applies(policy, make_ctx):
    cs = policy.content.case_studies["cs-rare-disease"]  # empty competitor_list -> sector default
    assert policy.decide(cs, make_ctx("a@ostrava-rare.test"))[1] == "conflict:competitor"


def test_conflict_view_does_not_reveal_rule_kind(policy, make_ctx):
    cs = policy.content.case_studies["cs-onc-launch"]
    own = policy.view(cs, make_ctx("a@veridian.test")).model_dump()
    comp = policy.view(cs, make_ctx("a@marlowe-bio.test")).model_dump()
    assert own == comp  # identical: nothing says "your own company" vs "competitor"


def test_metric_tiers_and_approval(policy, make_ctx):
    onc = policy.content.case_studies["cs-onc-launch"]
    t0 = {m.id for m in policy.view(onc, make_ctx()).metrics}
    t1 = {m.id for m in policy.view(onc, make_ctx("a@acmemotors.test")).metrics}
    t2 = {m.id for m in policy.view(onc, make_ctx("a@acmemotors.test", deep=True)).metrics}
    assert "rx_intent" not in t0 and "rx_intent" not in t1 and "rx_intent" in t2
    pc = policy.content.case_studies["cs-personal-care"]
    assert "retail_sales" not in {m.id for m in policy.view(pc, make_ctx("a@acmemotors.test", deep=True)).metrics}


def test_assets_follow_blinding(policy, make_ctx):
    onc = policy.content.case_studies["cs-onc-launch"]
    pub = {a.id for a in policy.view(onc, make_ctx()).assets}
    assert pub == {"pdf-onc-blinded"}  # no named PDF, no named video for public
    named = {a.id for a in policy.view(onc, make_ctx("a@acmemotors.test")).assets}
    assert named == {"pdf-onc-named", "vid-onc-named"}
    conflict = {a.id for a in policy.view(onc, make_ctx("a@marlowe-bio.test")).assets}
    assert conflict == {"pdf-onc-blinded"}


def test_microsite_link_alone_never_unlocks(policy, content):
    from otto.models import AccessContext
    ctx = AccessContext(session_id="s", channel="microsite", link_tier_cap=Tier.DEEP,
                        prospect_company="Acme Motors")
    assert ctx.tier == Tier.PUBLIC
    assert all(not v.named for v in policy.visible_views(ctx))


def test_forbidden_names_output_guard(policy, make_ctx):
    names = policy.forbidden_names(make_ctx("a@marlowe-bio.test"))
    assert "Veridian Pharma" in names and "Quorvant" in names
    assert "Northwind Foods" not in names        # named for this visitor
    assert "Marlowe Biosciences" not in names    # visitor's own company may be said
    assert "Bramblecrest Home" in names          # never cleared
