import os
import anthropic
from database import get_recent_topics

def classify_intent(comment_text):
    """Classify LinkedIn comment intent using OpenRouter-compatible Anthropic client"""
    # Get API key from environment
    api_key = os.getenv("ANTHROPIC_AUTH_TOKEN")
    if not api_key:
        raise ValueError("ANTHROPIC_AUTH_TOKEN environment variable not set")

    # Initialize client for OpenRouter
    client = anthropic.Anthropic(
        api_key=api_key,
        base_url="https://openrouter.ai/api/v1"
    )

    # Get recent topics for context
    recent_topics = get_recent_topics(hours=1)

    # Construct messages
    system_prompt = """As a marketing lead qualifier analyzing LinkedIn comments, score this comment's business intent from 0-1.0.

    Consider:
    1. Professional context (mentions of specific industries/tools)
    2. Engagement depth (specific questions vs generic comments)
    3. Topic alignment (mention of current trending subjects)
    4. Call-to-action potential (if they're inquiring about services)

    Return ONLY in this exact format:
    INTENT_SCORE: [0.0-1.0] (rounded to 1 decimal place)
    EXPLANATION: Brief justification (1 sentence)
    """

    user_prompt = f"""COMMENT: {comment_text}

    Recent trending topics: {recent_topics[-2:] if recent_topics else 'None'} (last 24 hours)"""

    try:
        response = client.messages.create(
            model="qwen/qwen3-coder:free",
            max_tokens=150,
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_prompt}
            ]
        )
        analysis = response.content[0].text.strip().lower()

        # Validate response format
        if "intent_score:" not in analysis or "explanation:" not in analysis:
            return 0.0, "Missing required response fields"

        # Extract score
        score_part = analysis.split("intent_score:")[1].split("explanation:")[0].strip()
        # Handle potential extra text
        score_part = score_part.split()[0] if score_part.split() else "0.0"
        score = round(float(score_part), 1)

        # Extract explanation
        explanation = analysis.split("explanation:")[1].strip()
        # Take first line only
        explanation = explanation.split('\n')[0].strip()

        return score, explanation

    except Exception as e:
        return 0.0, f"Error: {str(e)}"