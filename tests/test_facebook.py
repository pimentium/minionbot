import json
from unittest.mock import MagicMock

import httpx
import pytest

from minionbot.social.facebook import (
    Combine,
    FacebookDownloader,
    FacebookPageReader,
    FacebookStory,
    NO_VIDEO_NOTE,
    ParseFacebookPage,
    ParseFacebookVideo,
    VideoId,
)
from minionbot.social.factory import BuildDownloaders
from minionbot.social.models import PHOTO, VIDEO, DownloadError, RemoteMedia, RemotePost, SocialAccount

URL = "https://www.facebook.com/sharer/posts/pfbidX"


# Structure taken from a real page (story -> attached_story, each with actors/message/post_id); text is placeholder.
def Story(author, text, attached=None, postId="1"):
    story = {"actors": [{"name": author}], "message": {"text": text} if text is not None else None, "post_id": postId, "comet_sections": {}}
    if attached:
        story["attached_story"] = attached
    return story


def Page(story, extraScripts=()):
    data = {"data": {"node_v2": {"comet_sections": {"content": {"story": story}}}}}
    scripts = [f'<script type="application/json" data-sjs>{json.dumps(item)}</script>' for item in [*extraScripts, data]]
    return "<html>" + "".join(scripts) + "</html>"


SHARED_PAGE = Page(Story("Sharer", "My comment", Story("Original", "Original text", postId="2")))


def test_parse_shared_post():
    story = ParseFacebookPage(SHARED_PAGE)
    assert (story.author, story.text) == ("Sharer", "My comment")
    assert (story.shared.author, story.shared.text) == ("Original", "Original text")


def test_parse_plain_post_and_missing_message():
    story = ParseFacebookPage(Page(Story("Poster", None)))
    assert (story.author, story.text, story.shared) == ("Poster", "", None)


def test_parse_ignores_broken_scripts_and_pages_without_stories():
    assert ParseFacebookPage('<script type="application/json">{broken</script>') is None
    assert ParseFacebookPage(Page({"unrelated": 1})) is None
    assert ParseFacebookPage("<html>login wall</html>") is None


def test_parse_takes_first_story_in_document_order():
    other = {"data": {"story": Story("Feed Item", "unrelated", postId="9")}}
    # the page's own story comes first in real pages; later feed items must not win
    html = Page(Story("Sharer", "mine")) + Page(other["data"]["story"])
    assert ParseFacebookPage(html).author == "Sharer"


def GalleryPost(author="Original", text="Original text"):
    return RemotePost("facebook", URL, author, text, [RemoteMedia("https://cdn/1.jpg", PHOTO)])


def test_combine_shared_post_shows_sharer_then_original():
    post = Combine(GalleryPost(), FacebookStory("Sharer", "My comment", FacebookStory("Original", "Original text")))
    assert post.author == "Sharer"
    assert post.text == "My comment\n\n↪ Shared post by Original:\nOriginal text"
    assert len(post.media) == 1


def test_combine_shared_without_comment_and_with_gallery_text_only():
    post = Combine(GalleryPost(), FacebookStory("Sharer", "", FacebookStory("", "")))
    assert post.author == "Sharer" and post.text == "↪ Shared post by Original:\nOriginal text"


def test_combine_plain_post_prefers_page_then_gallery():
    assert Combine(GalleryPost("G", "gtext"), FacebookStory("Page", "ptext")).text == "ptext"
    kept = Combine(GalleryPost("G", "gtext"), FacebookStory("", ""))
    assert (kept.author, kept.text) == ("G", "gtext")
    assert Combine(GalleryPost("G", "gtext"), None).author == "G"


class StubGallery:
    def __init__(self, post=None, error=None):
        self.post, self.error = post, error

    def Fetch(self, url):
        if self.error:
            raise self.error
        return self.post


class StubReader:
    def __init__(self, story):
        self.story = story

    def Load(self, url):
        return (url, "") if self.story is not None else None

    def Story(self, page):
        return self.story if page else None


def test_downloader_combines_both_sources():
    reader = StubReader(FacebookStory("Sharer", "My comment", FacebookStory("Original", "Original text")))
    post = FacebookDownloader(StubGallery(GalleryPost()), reader).Fetch(URL)
    assert post.author == "Sharer" and "My comment" in post.text and post.media


def test_downloader_text_only_post_when_gallery_finds_no_media():
    reader = StubReader(FacebookStory("Poster", "Just words"))
    post = FacebookDownloader(StubGallery(error=DownloadError("Nothing found")), reader).Fetch(URL)
    assert (post.author, post.text, post.media) == ("Poster", "Just words", [])


def test_downloader_raises_when_both_sources_fail():
    with pytest.raises(DownloadError):
        FacebookDownloader(StubGallery(error=DownloadError("Nothing found")), StubReader(None)).Fetch(URL)
    with pytest.raises(DownloadError):
        FacebookDownloader(StubGallery(error=DownloadError("x")), StubReader(FacebookStory("A", ""))).Fetch(URL)


def test_downloader_works_when_page_cannot_be_read():
    post = FacebookDownloader(StubGallery(GalleryPost()), StubReader(None)).Fetch(URL)
    assert post.author == "Original"


def test_reader_fetches_with_browser_headers_and_parses():
    seen = {}

    def Handler(request):
        seen.update(request.headers)
        return httpx.Response(200, text=SHARED_PAGE)

    client = httpx.Client(transport=httpx.MockTransport(Handler), headers={"User-Agent": "x"})
    assert FacebookPageReader(client=client).Read(URL).author == "Sharer"


def test_reader_default_headers_avoid_zstd_and_use_browser_agent():
    from minionbot.social.facebook import PAGE_HEADERS

    assert "zstd" not in PAGE_HEADERS["Accept-Encoding"] and "Firefox" in PAGE_HEADERS["User-Agent"]


def test_reader_returns_none_on_http_errors():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(400, text="Error")))
    assert FacebookPageReader(client=client).Read(URL) is None


def test_reader_survives_unreadable_cookie_file(tmp_path):
    assert FacebookPageReader(str(tmp_path / "missing.txt")).client is not None


def test_factory_builds_facebook_downloader():
    assert isinstance(BuildDownloaders({"facebook": SocialAccount(cookiesFile="/nonexistent")})["facebook"], FacebookDownloader)
    assert isinstance(BuildDownloaders({})["facebook"], FacebookDownloader)


# ---- videos: reels and share links --------------------------------------------------------------------------------------

VIDEO_PAGE_ID = "2388213708593933"
SHARE_VIDEO = "https://www.facebook.com/share/v/1EdZe2JKHv/"
REEL = f"https://www.facebook.com/reel/{VIDEO_PAGE_ID}/?rdid=x"


def Scripts(*items):
    return "<html>" + "".join(f'<script type="application/json" data-sjs>{json.dumps(i)}</script>' for i in items) + "</html>"


def VideoPage(hd="https://video.fbcdn.net/hd.mp4", sd="https://video.fbcdn.net/sd.mp4"):
    story = {"message": {"text": "A caption"}, "short_form_video_context": {"video_owner": {"name": "U2Valencia"}}}
    related = {"id": "999", "browser_native_hd_url": "https://video.fbcdn.net/related.mp4",
               "creation_story": {"message": {"text": "other"}, "short_form_video_context": {"video_owner": {"name": "Other"}}}}
    urls = {"id": VIDEO_PAGE_ID, "browser_native_hd_url": hd, "browser_native_sd_url": sd}
    return Scripts({"a": related}, {"data": {"video": {"id": VIDEO_PAGE_ID, "creation_story": story}}}, {"delivery": urls})


@pytest.mark.parametrize("url,videoId", [
    (REEL, VIDEO_PAGE_ID),
    ("https://www.facebook.com/watch/?v=123", "123"),
    ("https://www.facebook.com/video.php?v=123", "123"),
    ("https://www.facebook.com/someone/videos/123/", "123"),
    ("https://www.facebook.com/someone/videos/a-title/123", "123"),
    ("https://www.facebook.com/someone/posts/pfbid0abc", None),
    ("https://www.facebook.com/watch/?v=abc", None),
    ("https://www.facebook.com/login", None),
])
def test_video_id(url, videoId):
    assert VideoId(url) == videoId


def test_the_video_with_sound_and_its_caption_come_from_the_page_not_from_related_videos():
    video = ParseFacebookVideo(VideoPage(), VIDEO_PAGE_ID)
    assert (video.url, video.author, video.text) == ("https://video.fbcdn.net/hd.mp4", "U2Valencia", "A caption")


def test_sd_is_used_without_hd_and_nothing_without_either():
    assert ParseFacebookVideo(VideoPage(hd=None), VIDEO_PAGE_ID).url.endswith("sd.mp4")
    assert ParseFacebookVideo(VideoPage(hd=None, sd=None), VIDEO_PAGE_ID) is None


def test_a_share_link_redirecting_to_a_reel_is_downloaded_without_gallery_dl():
    def Handler(request):
        if request.url.path.startswith("/share/"):
            return httpx.Response(302, headers={"location": REEL})
        return httpx.Response(200, text=VideoPage())

    reader = FacebookPageReader(client=httpx.Client(transport=httpx.MockTransport(Handler), follow_redirects=True))
    post = FacebookDownloader(StubGallery(error=DownloadError("Unsupported URL")), reader).Fetch(SHARE_VIDEO)
    assert post.url == SHARE_VIDEO and post.author == "U2Valencia" and post.text == "A caption"
    assert [(m.url, m.kind) for m in post.media] == [("https://video.fbcdn.net/hd.mp4", VIDEO)]


class PageReader(StubReader):
    """Serves one fixed page for a reel address; `story` is what a story lookup finds on it."""

    def __init__(self, html, story=None):
        self.html, self.story, self.loaded = html, story, 0

    def Load(self, url):
        self.loaded += 1
        return (REEL, self.html)

    def Story(self, page):
        return self.story


LOGGED_IN = Scripts({"data": {"video": {"id": VIDEO_PAGE_ID}}})  # no ready-made file on this layout
NOTHING = StubGallery(error=DownloadError("Unsupported URL"))


def test_when_the_logged_in_page_has_no_file_the_anonymous_page_is_used():
    anonymous = PageReader(VideoPage())
    post = FacebookDownloader(NOTHING, PageReader(LOGGED_IN, FacebookStory("A", "text")), anonymous).Fetch(SHARE_VIDEO)
    assert [m.url for m in post.media] == ["https://video.fbcdn.net/hd.mp4"] and post.notes == [] and anonymous.loaded == 1


def test_the_anonymous_page_is_not_needed_when_the_first_one_has_the_video():
    anonymous = PageReader(VideoPage())
    FacebookDownloader(NOTHING, PageReader(VideoPage()), anonymous).Fetch(SHARE_VIDEO)
    assert anonymous.loaded == 0


def test_a_video_that_cannot_be_found_is_mentioned_not_silently_dropped():
    reader = PageReader(LOGGED_IN, FacebookStory("A", "just text"))
    post = FacebookDownloader(NOTHING, reader, PageReader(LOGGED_IN)).Fetch(SHARE_VIDEO)
    assert post.media == [] and post.text == "just text" and post.notes == [NO_VIDEO_NOTE]


def test_factory_adds_an_anonymous_reader_only_with_cookies(tmp_path):
    cookies = tmp_path / "c.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n")
    assert BuildDownloaders({"facebook": SocialAccount(cookiesFile=str(cookies))})["facebook"].anonymousReader is not None
    assert BuildDownloaders({})["facebook"].anonymousReader is None
