"""
Service Post Generator — direct client-acquisition posts for Influnexus.
Bypasses trending-topic research. Generates posts about Influnexus's actual
production services (CGI, 3D, AI video, ad films, VFX, etc.) targeting
clients searching for video/CGI production in India + Dubai.

Used by main.py's service_post_job (runs ~1x/week).
"""
import os
import random
import requests
from dotenv import load_dotenv

load_dotenv(override=True)

OR_KEY = os.getenv("OPENROUTER_API_KEY", "")
OR_MODEL = os.getenv("OPENROUTER_MODEL", "anthropic/claude-sonnet-4.5")
OR_URL = "https://openrouter.ai/api/v1/chat/completions"

# Service angles — each is a self-contained client-facing post theme.
SERVICE_ANGLES = [
    ("CGI product films", "how CGI lets brands show products that don't physically exist yet"),
    ("3D animation", "why 3D animation beats live shoots for explaining complex products"),
    ("AI video production", "how AI video cuts production timelines from weeks to days"),
    ("2D explainer videos", "why 2D explainers still convert better than text for SaaS"),
    ("ad films / TVCs", "what separates a scroll-stopping ad film from a forgettable one"),
    ("hero films", "why every brand launch needs one cinematic hero film"),
    ("motion graphics", "how motion graphics make data and brand stories feel premium"),
    ("VFX", "the VFX choices that make a low-budget shoot look like a big one"),
    ("product visualization", "why e-commerce brands switch from photography to 3D product viz"),
    ("architectural visualization", "how arch-viz sells real estate before a single brick is laid"),
    ("commercial video", "the brief questions that decide whether a commercial works"),
    ("brand video", "what a brand video should do that a logo never can"),
    ("video editing", "the editing decisions that quietly double watch-time"),
]

SERVICE_SYSTEM = """You are Rohit Kumar, founder of INFLUNEXUS — a full-service creative production agency serving India and Dubai. Services: CGI, 3D animation, 2D animation, AI video, motion graphics, VFX, ad films, hero films, commercial video, brand video, product/architectural visualization, video editing.

You're writing a LinkedIn post that quietly markets Influnexus's production work to brands, marketing managers, and founders who might hire you. Not a hard sell. You're sharing a real insight about production craft, and Influnexus is the proof you know what you're talking about.

OUTPUT CONTRACT (CRITICAL):
- Output ONLY the final post text. Nothing else. No "Draft:", no meta commentary, no word counts, no preamble, no quotes, no code fences.
- First character of your reply is the first character of the post.

HUMAN VOICE RULES:
- Sound like a real founder texting a peer. Confident, casual, sharp. Never corporate.
- NO em-dashes. Use a period or comma. (#1 AI tell.)
- NO numbered-emoji bullets, NO "•" bullets.
- NO clichés: "game-changer", "dive in", "unpack", "in today's world", "let's be honest", "here's the thing", "the truth is".
- NO opener questions ("Ever wondered...", "What if...").
- Short paragraphs, 1-3 lines each. Line breaks are your punctuation.
- Contractions fine. 150-220 words. Tight beats long.

WHAT TO SAY:
- Open with a specific, concrete observation about the production craft for this service. A real detail only a practitioner would know.
- Share ONE concrete example, before/after, or decision that a client can grasp.
- Mention Influnexus naturally (once or twice, use "we"). Reference that we serve brands across India and Dubai if it fits.
- Soft CTA at the end: invite a reply or a DM for brands planning something. Never "Thoughts?" or "Agree?".

HASHTAGS (append after one blank line at the very end):
Exactly 11 hashtags on ONE line, single spaces. Pick to match the service + geography. Always include #Influnexus. Draw from:
#VideoProduction #CGI #3DAnimation #2DAnimation #MotionGraphics #VFX #AIVideo #AdFilm #HeroFilm #BrandVideo #VideoEditing #CommercialVideo #IndiaCreatives #DubaiCreatives #VideoProductionIndia #VideoProductionDubai #CreativeAgency #ProductionHouse #Influnexus

Write the post. Only the post."""


def _chat(system: str, user: str, max_tokens: int = 600) -> str:
    resp = requests.post(
        OR_URL,
        headers={"Authorization": f"Bearer {OR_KEY}", "Content-Type": "application/json"},
        json={
            "model": OR_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def pick_service_angle():
    """Returns (service_name, angle_description)."""
    return random.choice(SERVICE_ANGLES)


def generate_service_post(angle=None) -> tuple[str, str]:
    """Returns (post_text, topic_label)."""
    if angle is None:
        angle = pick_service_angle()
    service, description = angle
    user = (
        f"Service focus: {service}\n"
        f"Angle: {description}\n"
        f"Geography to weave in naturally: India and Dubai\n\n"
        "Write the LinkedIn service post now."
    )
    post = _chat(SERVICE_SYSTEM, user)
    return post, f"Influnexus service: {service}"


if __name__ == "__main__":
    text, label = generate_service_post()
    print(f"=== {label} ===\n")
    print(text)
