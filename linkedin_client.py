import os, time, requests
BASE="https://api.linkedin.com/v2"

def _retry(fn, tries=5, base_sleep=3, label="op"):
    last=None
    for i in range(tries):
        try: return fn()
        except Exception as e:
            last=e
            print(f"[LI retry] {label} attempt {i+1}/{tries} failed: {e}")
            time.sleep(base_sleep*(2**i))
    raise last
def _h(t): return {"Authorization":f"Bearer {t}","Content-Type":"application/json","X-Restli-Protocol-Version":"2.0.0"}
def _token():
    t=os.getenv("LINKEDIN_ACCESS_TOKEN","")
    if not t: raise RuntimeError("LINKEDIN_ACCESS_TOKEN not set")
    return t
def _urn():
    u=os.getenv("LINKEDIN_PERSON_URN","")
    if not u: raise RuntimeError("LINKEDIN_PERSON_URN not set")
    return u

def _org_urn():
    """Company page URN, e.g. urn:li:organization:12345678"""
    u=os.getenv("LINKEDIN_ORG_URN","")
    return u or None

def upload_image(path, owner_urn=None):
    token=_token(); urn=owner_urn or _urn()
    def _reg():
        r=requests.post(f"{BASE}/assets?action=registerUpload",headers=_h(token),json={"registerUploadRequest":{"recipes":["urn:li:digitalmediaRecipe:feedshare-image"],"owner":urn,"serviceRelationships":[{"relationshipType":"OWNER","identifier":"urn:li:userGeneratedContent"}]}},timeout=30)
        r.raise_for_status(); return r.json()
    d=_retry(_reg,label=f"registerUpload {os.path.basename(path)}")
    url=d["value"]["uploadMechanism"]["com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]["uploadUrl"]
    asset=d["value"]["asset"]
    def _put():
        with open(path,"rb") as f:
            r=requests.put(url,headers={"Authorization":f"Bearer {token}","Content-Type":"image/png"},data=f,timeout=60)
        r.raise_for_status()
    _retry(_put,label=f"upload {os.path.basename(path)}")
    print(f"[LI] Uploaded {os.path.basename(path)}"); return asset

def upload_carousel_images(paths, owner_urn=None):
    urns=[]
    for p in paths:
        try: urns.append(upload_image(p, owner_urn=owner_urn))
        except Exception as e: print(f"[LI] Failed {p}: {e}")
    return urns

def upload_document(x, owner_urn=None):
    return upload_carousel_images(x, owner_urn=owner_urn) if isinstance(x,list) else []

def _ensure_hashtags(text: str) -> str:
    """Guarantee LinkedIn caption has hashtags. Append defaults if LLM forgot."""
    if "#" in text:
        return text
    return text.rstrip() + "\n\n#AI #LinkedIn #Influnexus #PersonalBranding #ContentCreation #Marketing #BuildInPublic #CreatorEconomy"

def create_post(text, media=None, author_urn=None):
    text = _ensure_hashtags(text)
    token=_token(); urn=author_urn or _urn()
    if isinstance(media,list) and media:
        c={"shareCommentary":{"text":text},"shareMediaCategory":"IMAGE","media":[{"status":"READY","media":u} for u in media]}
    elif isinstance(media,str) and media:
        c={"shareCommentary":{"text":text},"shareMediaCategory":"DOCUMENT","media":[{"status":"READY","media":media,"title":{"text":text[:100]}}]}
    else:
        c={"shareCommentary":{"text":text},"shareMediaCategory":"NONE"}
    payload={"author":urn,"lifecycleState":"PUBLISHED","specificContent":{"com.linkedin.ugc.ShareContent":c},"visibility":{"com.linkedin.ugc.MemberNetworkVisibility":"PUBLIC"}}
    def _post():
        r=requests.post(f"{BASE}/ugcPosts",headers=_h(token),json=payload,timeout=30); r.raise_for_status(); return r
    r=_retry(_post,label="ugcPosts")
    pid=r.headers.get("X-RestLi-Id") or r.json().get("id",""); print(f"[LI] Posted: {pid}"); return pid

def get_post_comments(post_urn):
    token=_token(); enc=requests.utils.quote(post_urn,safe="")
    r=requests.get(f"{BASE}/socialActions/{enc}/comments",headers=_h(token),params={"count":50})
    if r.status_code!=200: return []
    out = []
    for i in r.json().get("elements",[]):
        actor = i.get("actor","")
        # actor is "urn:li:person:ABC123" — extract display name from nested fields if available
        name = (i.get("commenter",{}).get("name","") or
                i.get("actor","").split(":")[-1])
        out.append({
            "id": i.get("id",""),
            "post_id": post_urn,
            "author": name,
            "profile_urn": actor,   # "urn:li:person:ABC123"
            "text": i.get("message",{}).get("text",""),
        })
    return out

def reply_to_comment(post_urn, comment_id, reply_text):
    token=_token(); urn=_urn(); enc=requests.utils.quote(post_urn,safe="")
    r=requests.post(f"{BASE}/socialActions/{enc}/comments",headers=_h(token),json={"actor":urn,"message":{"text":reply_text},"parentComment":comment_id})
    return r.status_code in (200,201)


def upload_video(path: str, owner_urn: str = None) -> str:
    """
    Upload a video file to LinkedIn. Returns media URN.
    3-step: register → upload → finalize.
    """
    token = _token()
    urn = owner_urn or _urn()
    size = os.path.getsize(path)

    # Step 1: Register upload
    reg = requests.post(
        f"{BASE}/videos?action=initializeUpload",
        headers=_h(token),
        json={"initializeUploadRequest": {
            "owner": urn,
            "fileSizeBytes": size,
            "uploadCaptions": False,
            "uploadThumbnail": False,
        }},
        timeout=30,
    )
    reg.raise_for_status()
    reg_data = reg.json().get("value", {})
    video_urn = reg_data["video"]
    upload_url = reg_data["uploadInstructions"][0]["uploadUrl"]
    upload_token = reg_data.get("uploadToken", "")

    # Step 2: Upload bytes
    with open(path, "rb") as f:
        up = requests.put(upload_url, data=f, headers={"Content-Type": "application/octet-stream"}, timeout=300)
    up.raise_for_status()

    # Step 3: Finalize
    fin = requests.post(
        f"{BASE}/videos?action=finalizeUpload",
        headers=_h(token),
        json={"finalizeUploadRequest": {"video": video_urn, "uploadToken": upload_token,
                                         "uploadedPartIds": [up.headers.get("ETag", "")]}},
        timeout=30,
    )
    fin.raise_for_status()
    return video_urn


def send_connection_request(person_urn: str, message: str = "") -> bool:
    """
    Send a LinkedIn connection request with personalised note (max 300 chars).
    person_urn: "urn:li:person:ABC123"
    Uses /v2/invitations — requires w_member_social scope.
    """
    token = _token()
    my_urn = _urn()
    payload = {
        "invitee": {"memberUrn": person_urn},
        "inviter": {"memberUrn": my_urn},
    }
    if message:
        payload["message"] = message[:300]
    r = requests.post(
        f"{BASE}/invitations",
        headers=_h(token),
        json=payload,
        timeout=20,
    )
    if r.status_code not in (200, 201, 204):
        print(f"[LI Connect] {r.status_code}: {r.text[:200]}")
    return r.status_code in (200, 201, 204)


def send_message(recipient_urn: str, text: str) -> bool:
    """
    Send a LinkedIn message to an existing connection.
    recipient_urn: e.g. "urn:li:person:ABC123"
    Requires w_messages scope.
    """
    token = _token()
    urn = _urn()
    payload = {
        "recipients": [{"com.linkedin.messaging.MessagingMember": {"miniProfile": {"objectUrn": recipient_urn}}}],
        "subject": "",
        "body": text[:1000],
        "originToken": "",
        "dedupeValue": f"{urn}_{recipient_urn}_{int(__import__('time').time())}",
    }
    r = requests.post(
        f"{BASE}/messages",
        headers={**_h(token), "X-Restli-Method": "CREATE"},
        json=payload,
        timeout=20,
    )
    return r.status_code in (200, 201)


def post_first_comment(post_urn: str, comment_text: str) -> bool:
    """Post a comment on your own post immediately after publishing."""
    token = _token()
    my_urn = _urn()
    enc = requests.utils.quote(post_urn, safe="")
    r = requests.post(
        f"{BASE}/socialActions/{enc}/comments",
        headers=_h(token),
        json={"actor": my_urn, "message": {"text": comment_text}},
        timeout=20,
    )
    return r.status_code in (200, 201)


def create_poll_post(question: str, options: list, commentary: str = "") -> str:
    """
    Post a LinkedIn poll. Options: list of 2-4 strings.
    Uses ugcPosts with shareMediaCategory=NONE — formats as structured text poll
    since native poll API requires special access. Returns post URN.
    """
    token = _token()
    my_urn = _urn()
    # Format as text poll (works universally, looks clean on LinkedIn)
    option_lines = "\n".join(f"{'ABCD'[i]}. {opt}" for i, opt in enumerate(options[:4]))
    full_text = f"{question}\n\n{option_lines}"
    if commentary:
        full_text = f"{commentary}\n\n{full_text}"
    payload = {
        "author": my_urn,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": full_text},
                "shareMediaCategory": "NONE",
            }
        },
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }
    def _post_fn():
        r = requests.post(f"{BASE}/ugcPosts", headers=_h(token), json=payload, timeout=30)
        r.raise_for_status()
        return r
    r = _retry(_post_fn, label="poll_post")
    return r.headers.get("x-restli-id", "")


def get_connection_count() -> int:
    """Return your LinkedIn connection count."""
    token = _token()
    try:
        r = requests.get(
            f"{BASE}/me",
            headers=_h(token),
            params={"projection": "(numConnections)"},
            timeout=15,
        )
        if r.status_code == 200:
            return r.json().get("numConnections", 0)
    except Exception as e:
        print(f"[LI] get_connection_count failed: {e}")
    return 0


def get_post_stats(post_urn):
    """Fetch likes/comments counts from socialActions. Impressions require
    LinkedIn Marketing Dev API (paid tier) — we approximate using engagement."""
    token = _token()
    enc = requests.utils.quote(post_urn, safe="")
    stats = {"likes": 0, "comments": 0, "shares": 0, "impressions": 0}
    try:
        r = requests.get(f"{BASE}/socialActions/{enc}", headers=_h(token), timeout=20)
        if r.status_code == 200:
            d = r.json()
            stats["likes"] = d.get("likesSummary", {}).get("totalLikes", 0)
            stats["comments"] = d.get("commentsSummary", {}).get("totalFirstLevelComments", 0)
    except Exception as e:
        print(f"[LI Stats] {e}")
    # Rough impression estimate: engagement * 50 (typical org reach ratio on LinkedIn)
    stats["impressions"] = (stats["likes"] + stats["comments"] * 3) * 50
    return stats