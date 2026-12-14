"""Minimal Gemini REST client returning parsed JSON. Errors are raised, never swallowed."""
import json
import time

import requests

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class GeminiError(Exception):
    pass


def generate_json(prompt: str, schema: dict, api_key: str, model: str,
                  session=None, timeout: int = 60, retries: int = 2):
    if not api_key:
        raise GeminiError("GEMINI_API_KEY is not set in Streamlit secrets")
    http = session or requests
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json",
                             "responseSchema": schema, "temperature": 0},
    }
    last = ""
    for attempt in range(retries + 1):
        try:
            resp = http.post(ENDPOINT.format(model=model), json=body, timeout=timeout,
                             headers={"x-goog-api-key": api_key})
        except requests.RequestException as exc:
            last = f"request failed: {exc.__class__.__name__}"
        else:
            if resp.status_code == 200:
                try:
                    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return json.loads(text)
                except (KeyError, IndexError, ValueError) as exc:
                    raise GeminiError(f"unexpected Gemini response: {exc}") from exc
            last = f"HTTP {resp.status_code}: {resp.text[:300]}"
            if resp.status_code not in RETRY_STATUSES:
                break
        if attempt < retries:
            time.sleep(2 ** attempt * 2)
    raise GeminiError(f"Gemini model '{model}' failed: {last}")
