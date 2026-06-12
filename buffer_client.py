"""Buffer GraphQL API client for Influnexus company page cross-posting.

Workaround for LinkedIn Community Management API being gated. Free Buffer
plan + personal API key from publish.buffer.com/settings/api lets autopilot
push posts to the Influnexus LinkedIn company page without CMA approval.

Env:
- BUFFER_ACCESS_TOKEN: API key from publish.buffer.com/settings/api
- BUFFER_ORG_ID: (cached, optional) organization id
- BUFFER_ORG_CHANNEL_ID: (cached, optional) Influnexus LinkedIn channel id

Endpoint: https://api.buffer.com (GraphQL)
Auth: Authorization: Bearer <token>

Image hosting: Buffer requires public URLs for images (no file upload).
We relay the first carousel slide via catbox.moe (free, no-auth, permanent).
"""
import os
import requests

GRAPHQL_URL = "https://api.buffer.com"
CATBOX_URL = "https://catbox.moe/user/api.php"


def _token() -> str:
    t = os.getenv("BUFFER_ACCESS_TOKEN", "").strip()
    if not t:
        raise RuntimeError("BUFFER_ACCESS_TOKEN not set")
    return t


def enabled() -> bool:
    return bool(os.getenv("BUFFER_ACCESS_TOKEN", "").strip())


def _gql(query: str, variables: dict = None) -> dict:
    r = requests.post(
        GRAPHQL_URL,
        headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"},
        json={"query": query, "variables": variables or {}},
        timeout=45,
    )
    r.raise_for_status()
    payload = r.json()
    if "errors" in payload:
        raise RuntimeError(f"Buffer GraphQL errors: {payload['errors']}")
    return payload["data"]


def get_organization_id() -> str:
    cached = os.getenv("BUFFER_ORG_ID", "").strip()
    if cached:
        return cached
    q = """
    query { account { id organizations { id name channelCount } } }
    """
    data = _gql(q)
    orgs = data.get("account", {}).get("organizations", []) or []
    if not orgs:
        raise RuntimeError("No Buffer organizations on this account")
    # Prefer org with channels
    orgs.sort(key=lambda o: o.get("channelCount", 0), reverse=True)
    return orgs[0]["id"]


def list_channels(org_id: str = None) -> list:
    org_id = org_id or get_organization_id()
    q = """
    query($orgId: OrganizationId!) {
      channels(input: { organizationId: $orgId }) {
        id name displayName service isQueuePaused
      }
    }
    """
    data = _gql(q, {"orgId": org_id})
    return data.get("channels", []) or []


def resolve_org_channel_id() -> str:
    """Find Buffer channel id for Influnexus LinkedIn company page."""
    cached = os.getenv("BUFFER_ORG_CHANNEL_ID", "").strip()
    if cached:
        return cached
    for c in list_channels():
        if c.get("service") != "linkedin":
            continue
        name = (c.get("displayName") or c.get("name") or "").lower()
        if "influnexus" in name:
            return c["id"]
    # Fallback — first LinkedIn channel
    for c in list_channels():
        if c.get("service") == "linkedin":
            return c["id"]
    raise RuntimeError("No Influnexus LinkedIn channel found in Buffer")


def _upload_to_catbox(path: str) -> str:
    """Upload local file to catbox.moe (anon, permanent). Returns public URL."""
    with open(path, "rb") as f:
        r = requests.post(
            CATBOX_URL,
            data={"reqtype": "fileupload"},
            files={"fileToUpload": f},
            timeout=120,
        )
    r.raise_for_status()
    url = r.text.strip()
    if not url.startswith("http"):
        raise RuntimeError(f"catbox upload failed: {url}")
    return url


def _create_post(text: str, channel_id: str, image_url: str = None) -> str:
    assets_block = ""
    variables = {"text": text, "channelId": channel_id}
    if image_url:
        variables["imageUrl"] = image_url
        assets_block = 'assets: { images: [{ url: $imageUrl }] }'
    q = f"""
    mutation CreatePost($text: String!, $channelId: ChannelId!{', $imageUrl: String!' if image_url else ''}) {{
      createPost(input: {{
        text: $text,
        channelId: $channelId,
        schedulingType: automatic,
        mode: shareNow,
        {assets_block}
      }}) {{
        ... on PostActionSuccess {{ post {{ id text }} }}
        ... on MutationError {{ message }}
      }}
    }}
    """
    data = _gql(q, variables)
    res = data.get("createPost", {}) or {}
    if "message" in res and res["message"]:
        raise RuntimeError(f"Buffer createPost error: {res['message']}")
    post = res.get("post") or {}
    return post.get("id", "")


def post_text(text: str) -> str:
    """Cross-post text-only to Influnexus company page."""
    return _create_post(text, resolve_org_channel_id(), image_url=None)


def post_carousel_first_slide(text: str, slide_paths: list) -> str:
    """Legacy single-image fallback. Prefer post_carousel (document/PDF = native
    swipeable carousel on LinkedIn company page)."""
    if not slide_paths:
        return post_text(text)
    img_url = _upload_to_catbox(slide_paths[0])
    return _create_post(text, resolve_org_channel_id(), image_url=img_url)


def _slides_to_pdf(slide_paths: list, out_path: str) -> str:
    """Combine carousel slides into one PDF. LinkedIn renders PDFs as native
    swipeable document carousels — same visual format as the personal flow.
    """
    from PIL import Image
    pages = []
    for p in slide_paths:
        img = Image.open(p)
        if img.mode != "RGB":
            img = img.convert("RGB")
        pages.append(img)
    if not pages:
        raise RuntimeError("No slides to build PDF from")
    pages[0].save(out_path, save_all=True, append_images=pages[1:], format="PDF", resolution=150.0)
    return out_path


def post_carousel(text: str, slide_paths: list, title: str = "Carousel") -> str:
    """Post native swipeable document carousel to company page.

    Pipeline:
    1. Combine slides into one PDF
    2. Upload PDF + thumbnail (slide 1) to catbox
    3. Buffer createPost with DocumentAssetInput
    4. LinkedIn company page renders it as native swipeable carousel
    """
    if not slide_paths:
        return post_text(text)
    pdf_path = os.path.join(os.path.dirname(slide_paths[0]), "carousel.pdf")
    _slides_to_pdf(slide_paths, pdf_path)
    pdf_url = _upload_to_catbox(pdf_path)
    thumb_url = _upload_to_catbox(slide_paths[0])

    channel_id = resolve_org_channel_id()
    q = """
    mutation CreateDocPost($text: String!, $channelId: ChannelId!, $docUrl: String!, $title: String!, $thumb: String!) {
      createPost(input: {
        text: $text,
        channelId: $channelId,
        schedulingType: automatic,
        mode: shareNow,
        assets: { documents: [{ url: $docUrl, title: $title, thumbnailUrl: $thumb }] }
      }) {
        ... on PostActionSuccess { post { id text } }
        ... on MutationError { message }
      }
    }
    """
    data = _gql(q, {
        "text": text,
        "channelId": channel_id,
        "docUrl": pdf_url,
        "title": title[:200] or "Carousel",
        "thumb": thumb_url,
    })
    res = data.get("createPost", {}) or {}
    if "message" in res and res["message"]:
        raise RuntimeError(f"Buffer createPost (doc) error: {res['message']}")
    return (res.get("post") or {}).get("id", "")
