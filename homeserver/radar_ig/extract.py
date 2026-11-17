"""Read job postings out of story images with a vision model on OpenRouter."""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel

log = logging.getLogger("radar_ig.extract")

PROMPT = """These are frames from one Instagram story by a careers account that posts job openings \
for CS students (internships and new-grad roles).

Pull out every job posting shown. A story can show several. For each:
- company and role title exactly as shown (expand obvious abbreviations only in `title` if needed)
- type: "internship" for internships/co-ops/summer analyst roles, "new_grad" for new grad, \
entry-level or full-time early-career roles, "other" for anything else (events, ads, memes)
- locations and terms (e.g. "Summer 2027") if shown, else empty lists
- url: the apply link if one is visible in the image or matches a link sticker listed below, else ""
- deadline if shown, else ""
- degrees: which of "Bachelor's", "Master's", "PhD" the role is open to, only if the post says; else []
- sponsorship: "citizen" if it requires US citizenship or a security clearance, "no" if it says no \
visa sponsorship, else "unknown"
- confidence 0-1 that company, title and type are read correctly

Set is_job_post false (with no jobs) when the story is not about specific openings.
{links}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "is_job_post": {"type": "boolean"},
        "jobs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "company": {"type": "string"},
                    "title": {"type": "string"},
                    "type": {"type": "string", "enum": ["internship", "new_grad", "other"]},
                    "locations": {"type": "array", "items": {"type": "string"}},
                    "terms": {"type": "array", "items": {"type": "string"}},
                    "url": {"type": "string"},
                    "deadline": {"type": "string"},
                    "degrees": {"type": "array", "items": {"type": "string", "enum": ["Bachelor's", "Master's", "PhD"]}},
                    "sponsorship": {"type": "string", "enum": ["citizen", "no", "unknown"]},
                    "confidence": {"type": "number"},
                },
                "required": ["company", "title", "type", "locations", "terms", "url", "deadline", "degrees",
                             "sponsorship", "confidence"],
                "additionalProperties": False,
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["is_job_post", "jobs", "notes"],
    "additionalProperties": False,
}


class ExtractedJob(BaseModel):
    company: str
    title: str
    type: Literal["internship", "new_grad", "other"]
    locations: list[str]
    terms: list[str]
    url: str
    deadline: str
    degrees: list[str] = []
    sponsorship: Literal["citizen", "no", "unknown"] = "unknown"
    confidence: float


class Extraction(BaseModel):
    is_job_post: bool
    jobs: list[ExtractedJob]
    notes: str


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def _image_part(path: Path) -> dict:
    media_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{data}"}}


def _json_text(text: str) -> str:
    """Models sometimes wrap JSON in a ```json fence even with a schema set."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return text


def extract(http: httpx.Client, api_key: str, model: str, images: list[Path], links: list[str]) -> Extraction:
    link_text = ("Link stickers on this story:\n" + "\n".join(f"- {l}" for l in links)) if links else ""
    content = [{"type": "text", "text": PROMPT.format(links=link_text)}]
    content += [_image_part(p) for p in images]

    resp = http.post(
        OPENROUTER_URL,
        headers={"Authorization": f"Bearer {api_key}", "X-Title": "Intern Radar"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "story_jobs", "strict": True, "schema": SCHEMA},
            },
            "temperature": 0,
        },
        timeout=180,
    )
    resp.raise_for_status()
    body = resp.json()
    if "error" in body:
        raise RuntimeError(f"OpenRouter error: {body['error']}")
    text = body["choices"][0]["message"]["content"] or ""
    result = Extraction.model_validate(json.loads(_json_text(text)))
    usage = body.get("usage", {})
    log.info("extracted %d jobs (%s in / %s out tokens)", len(result.jobs),
             usage.get("prompt_tokens"), usage.get("completion_tokens"))
    return result
