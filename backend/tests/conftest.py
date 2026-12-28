"""Pin settings that a developer's backend/.env would otherwise change during tests.

app.core.config loads backend/.env without overriding variables already set, so these
values win. Tests that need different values set them explicitly.
"""

import os

os.environ["TRUST_CLOUDFLARE"] = "true"
os.environ["SES_ENABLED"] = "0"
os.environ["SES_LIVE_SENDING"] = "0"
