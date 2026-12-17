"""Build the per-network downloaders from configuration."""

from __future__ import annotations

from minionbot.social.facebook import FacebookDownloader, FacebookPageReader
from minionbot.social.gallerydl import GalleryDlDownloader
from minionbot.social.instagram import InstagramDownloader
from minionbot.social.models import SocialAccount
from minionbot.social.threads import ThreadsDownloader

NETWORKS = ("instagram", "facebook", "twitter", "threads")


def BuildDownloaders(accounts: dict[str, SocialAccount]) -> dict:
    facebookCookies = accounts["facebook"].cookiesFile if "facebook" in accounts else ""
    downloaders: dict = {
        "twitter": GalleryDlDownloader("twitter", accounts.get("twitter")),
        "facebook": FacebookDownloader(
            GalleryDlDownloader("facebook", accounts.get("facebook")),
            FacebookPageReader(facebookCookies),
            FacebookPageReader() if facebookCookies else None,
        ),
        "threads": ThreadsDownloader(),
    }
    instagram = accounts.get("instagram")
    if instagram and instagram.sessionId:
        downloaders["instagram"] = InstagramDownloader(instagram.sessionId)
    else:
        downloaders["instagram"] = GalleryDlDownloader("instagram", instagram)
    return downloaders
