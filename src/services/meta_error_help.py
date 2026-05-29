"""User-facing hints for common Meta Marketing API errors."""

from __future__ import annotations

from typing import Optional

from src.models import MetaPublishProgress


def describe_publish_progress(progress: Optional[MetaPublishProgress]) -> str:
    if not progress:
        return ""

    created = []
    if progress.campaign_id:
        created.append(f"campaign `{progress.campaign_id}`")
    if progress.ad_set_id:
        created.append(f"ad set `{progress.ad_set_id}`")
    if progress.ad_creative_id:
        created.append(f"ad creative `{progress.ad_creative_id}`")
    if progress.ad_id:
        created.append(f"ad `{progress.ad_id}`")

    if not created:
        return ""

    lines = [
        "**Partial publish:** Meta created " + ", ".join(created) + " before the failure."
    ]
    if progress.failed_step:
        lines.append(
            f"Publish stopped at the **{progress.failed_step}** step — "
            "that is why you may see a campaign/ad set in Ads Manager but no ad."
        )
    if progress.campaign_id and progress.ad_set_id and not progress.ad_id:
        lines.append(
            "Retry **Publish** in this app to resume from where it left off "
            "(it will not recreate the campaign or ad set)."
        )
    return "\n".join(lines)


def meta_activation_help(details: dict) -> Optional[str]:
    """Return remediation steps when Meta error is a known account/platform issue."""
    combined = " ".join(
        str(details.get(key, ""))
        for key in ("error_user_msg", "error_user_title", "message")
    ).lower()

    if "authenticate your account" in combined or "pending action" in combined:
        return (
            "Meta blocked the **ad creative or ad** step (creating the actual ad), "
            "not campaign/ad set setup. Account Quality can look clean while this "
            "separate write-protection is active.\n\n"
            "1. Open [Ads Manager](https://adsmanager.facebook.com) in Chrome **incognito**.\n"
            "2. Open any **existing ad** (not just the campaign list), rename it, click **Publish**.\n"
            "3. Look for **Start Authentication** (top banner or after publish) and verify via email/SMS.\n"
            "4. Wait ~5 minutes, disconnect and **reconnect Meta** in this app.\n"
            "5. Click **Publish** again — the app resumes and only creates the missing ad.\n\n"
            "You can delete duplicate paused campaigns from earlier failed attempts in Ads Manager."
        )

    if "development mode" in combined and "public" in combined:
        return (
            "Your Meta app is in Development mode. Switch it to **Live** in "
            "[Meta Developer Console](https://developers.facebook.com) → your app → App Mode, "
            "or add your Facebook user as a Tester on the app and ad account."
        )

    if "advantage audience" in combined:
        return (
            "Meta requires an explicit Advantage+ audience setting on ad sets. "
            "Update the app and retry publish."
        )

    return None


def format_meta_activation_error(
    message: str,
    details: dict,
    progress: Optional[MetaPublishProgress] = None,
    failed_step: Optional[str] = None,
) -> str:
    detail = message
    if details.get("error_user_msg"):
        detail = str(details["error_user_msg"])

    parts = [detail]
    progress_note = describe_publish_progress(progress)
    if progress_note:
        parts.append(progress_note)
    elif failed_step:
        parts.append(f"Publish failed at the **{failed_step}** step.")

    help_text = meta_activation_help(details)
    if help_text:
        parts.append(help_text)
    return "\n\n".join(parts)
