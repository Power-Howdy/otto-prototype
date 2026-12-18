import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Tests never talk to real services.
os.environ["OTTO_LLM"] = "mock"
for k in ("ANTHROPIC_API_KEY", "HUBSPOT_TOKEN", "MAIL_HOST", "TEAMS_WEBHOOK_URL"):
    os.environ[k] = ""

from otto.access.context import apply_verified_email  # noqa: E402
from otto.access.enrichment import Enricher  # noqa: E402
from otto.access.policy import AccessPolicy  # noqa: E402
from otto.content import load_content  # noqa: E402
from otto.db import DB  # noqa: E402
from otto.models import AccessContext, Tier  # noqa: E402


@pytest.fixture
def content():
    return load_content()


@pytest.fixture
def db():
    return DB(":memory:")


@pytest.fixture
def policy(content):
    return AccessPolicy(content)


@pytest.fixture
def make_ctx(content):
    enricher = Enricher(content)

    def _make(email: str | None = None, deep: bool = False, channel: str = "public") -> AccessContext:
        ctx = AccessContext(session_id="test", channel=channel,
                            link_tier_cap=Tier.DEEP if deep else Tier.VERIFIED)
        return apply_verified_email(ctx, email, enricher) if email else ctx
    return _make
