# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Google Cloud and AWS work accounts: the user signs in with their own tool, Anka reads the result.

Anka never signs in to these itself and never stores what they give. It only says which
commands the user runs, in their own terminal; the variables they set are then read from the
environment (anka/models/adapters/google.py and bedrock.py).
"""

from __future__ import annotations

from typing import Dict, Tuple

from anka.cli.language import t

# The console name of each provider, with the commands the user runs one after another.
PROVIDERS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "vertex": (
        "Google Cloud",
        (
            "gcloud auth login",
            "export GOOGLE_CLOUD_ACCESS_TOKEN=$(gcloud auth print-access-token)",
            "export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID",
            "export GOOGLE_CLOUD_REGION=YOUR_REGION",
        ),
    ),
    "bedrock": (
        "AWS",
        (
            "aws sso login --profile YOUR_PROFILE",
            'eval "$(aws configure export-credentials --profile YOUR_PROFILE --format env)"',
            "export AWS_REGION=YOUR_REGION",
        ),
    ),
}


def text(provider: str) -> str:
    """What to tell the user: the commands to run themselves, and that the token ends."""
    name, commands = PROVIDERS[provider]
    lines = [
        t("Anka does not sign in to {name} itself. Run these in your own terminal:", name=name),
        *(f"  {command}" for command in commands),
        t(
            "Google's token lasts about an hour, AWS's while the session lasts. "
            "Then start Anka in that terminal."
        ),
    ]
    return "\n".join(lines)
