"""WhatMkReallySaid (https://whatmkreallysaid.com/) transcript collector.

Polite, stdlib/requests-only collector that discovers episodes via sitemap.xml,
parses static episode HTML pages, strips optional sponsor sections, applies
glossary replacements, and attaches stable [P01..Pxx] paragraph anchor IDs.
"""

from __future__ import annotations

import html
import json
import random
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import requests


USER_AGENT = "StockPlatformPersonalResearch/0.1 (non-commercial personal study; polite rate-limited)"
SITEMAP_URL = "https://whatmkreallysaid.com/sitemap.xml"
EPISODE_URL_TEMPLATE = "https://whatmkreallysaid.com/episodes_static/ep{episode_number}"


@dataclass(slots=True)
class EpisodeRef:
    episode_number: int
    url: str
    lastmod: str


@dataclass(slots=True)
class AnchoredParagraph:
    paragraph_id: str
    seq: int
    heading: str | None
    is_sponsor: bool
    content: str


@dataclass(slots=True)
class FetchedEpisode:
    episode_number: int
    title: str
    published_date: str
    source_provider: str
    source_url: str
    site_summary: str
    raw_transcript: str
    cleaned_transcript: str
    paragraphs: list[AnchoredParagraph]


def load_simple_replacements(glossary_path: Path | None) -> dict[str, str]:
    """Minimal YAML reader for the `replacements:` block without extra deps."""
    if not glossary_path or not glossary_path.exists():
        return {}
    replacements: dict[str, str] = {}
    in_section = False
    for raw_line in glossary_path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw_line.startswith(" ") and stripped.endswith(":"):
            in_section = stripped == "replacements:"
            continue
        if in_section and ":" in stripped:
            k, v = stripped.split(":", 1)
            k = k.strip().strip('"').strip("'")
            v = v.split("#", 1)[0].strip().strip('"').strip("'")
            if k and v:
                replacements[k] = v
    return replacements


class WhatMkReallySaidProvider:
    name = "whatmkreallysaid"

    def __init__(
        self,
        glossary_path: Path | None = None,
        delay_range: tuple[float, float] = (1.5, 2.5),
        timeout: int = 20,
    ) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.replacements = load_simple_replacements(glossary_path)
        self.delay_range = delay_range
        self.timeout = timeout
        self._last_request_ts: float = 0.0

    def _polite_get(self, url: str) -> str:
        elapsed = time.monotonic() - self._last_request_ts
        min_wait = random.uniform(*self.delay_range)
        if self._last_request_ts > 0 and elapsed < min_wait:
            time.sleep(min_wait - elapsed)
        resp = self.session.get(url, timeout=self.timeout)
        self._last_request_ts = time.monotonic()
        resp.raise_for_status()
        resp.encoding = "utf-8"
        return resp.text

    def list_available_episodes(self) -> list[EpisodeRef]:
        xml_text = self._polite_get(SITEMAP_URL)
        root = ET.fromstring(xml_text)
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        refs: list[EpisodeRef] = []
        pattern = re.compile(r"/episodes_static/ep(\d+)$")
        for url_el in root.findall("sm:url", ns):
            loc_el = url_el.find("sm:loc", ns)
            lastmod_el = url_el.find("sm:lastmod", ns)
            if loc_el is None or not loc_el.text:
                continue
            m = pattern.search(loc_el.text.strip())
            if not m:
                continue
            refs.append(
                EpisodeRef(
                    episode_number=int(m.group(1)),
                    url=loc_el.text.strip(),
                    lastmod=(lastmod_el.text.strip() if lastmod_el is not None and lastmod_el.text else ""),
                )
            )
        refs.sort(key=lambda r: r.episode_number)
        return refs

    def fetch_episode(self, ref: EpisodeRef) -> FetchedEpisode:
        page_html = self._polite_get(ref.url)
        title, site_summary = self._extract_metadata(page_html, ref.episode_number)
        raw_transcript = self._extract_transcript_text(page_html)
        cleaned_transcript = self._apply_replacements(raw_transcript)
        paragraphs = self._build_anchored_paragraphs(cleaned_transcript)
        return FetchedEpisode(
            episode_number=ref.episode_number,
            title=title,
            published_date=ref.lastmod,
            source_provider=self.name,
            source_url=ref.url,
            site_summary=site_summary,
            raw_transcript=raw_transcript,
            cleaned_transcript=cleaned_transcript,
            paragraphs=paragraphs,
        )

    @staticmethod
    def _extract_metadata(page_html: str, episode_number: int) -> tuple[str, str]:
        title = f"EP{episode_number}"
        summary = ""

        # Try JSON-LD first
        ld_match = re.search(
            r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
            page_html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if ld_match:
            try:
                data = json.loads(ld_match.group(1).strip())
                if isinstance(data, dict):
                    title = str(data.get("headline") or title).strip()
                    summary = str(data.get("description") or "").strip()
            except json.JSONDecodeError:
                pass

        if title == f"EP{episode_number}":
            h1_match = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, flags=re.DOTALL | re.IGNORECASE)
            if h1_match:
                title = html.unescape(re.sub(r"<[^>]+>", "", h1_match.group(1))).strip()

        return title, html.unescape(summary)

    @staticmethod
    def _extract_transcript_text(page_html: str) -> str:
        div_match = re.search(
            r'<div[^>]+class="transcript"[^>]*>(.*?)</div>',
            page_html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if not div_match:
            raise ValueError("Could not locate <div class='transcript'> in episode HTML.")
        inner = div_match.group(1)
        # Convert <br> tags to newlines and strip any remaining HTML tags
        inner = re.sub(r"<br\s*/?>", "\n", inner, flags=re.IGNORECASE)
        inner = re.sub(r"</p\s*>", "\n\n", inner, flags=re.IGNORECASE)
        inner = re.sub(r"<[^>]+>", "", inner)
        text = html.unescape(inner)
        # Normalize line endings and excessive blank lines
        lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
        normalized = "\n".join(lines)
        normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
        return normalized

    def _apply_replacements(self, text: str) -> str:
        out = text
        for src, dst in self.replacements.items():
            # Avoid double-replacing if dst already contains src
            if src in out and dst not in out:
                out = out.replace(src, dst)
        return out

    @staticmethod
    def _build_anchored_paragraphs(cleaned_text: str) -> list[AnchoredParagraph]:
        """Group contiguous text blocks under their heading and assign [P01..Pxx]."""
        raw_blocks = [b.strip() for b in cleaned_text.split("\n\n") if b.strip()]
        current_heading: str | None = None
        is_sponsor = False
        paragraphs: list[AnchoredParagraph] = []
        seq = 0

        for block in raw_blocks:
            if block.startswith("# "):
                # Episode H1 title line
                continue
            if block.startswith("## "):
                current_heading = block.lstrip("#").strip()
                is_sponsor = "贊助" in current_heading or "業配" in current_heading
                continue

            # Merge very short blocks (< 120 chars) with previous paragraph if same heading
            if (
                paragraphs
                and paragraphs[-1].heading == current_heading
                and paragraphs[-1].is_sponsor == is_sponsor
                and len(paragraphs[-1].content) < 350
            ):
                paragraphs[-1].content = f"{paragraphs[-1].content}\n\n{block}"
            else:
                seq += 1
                paragraphs.append(
                    AnchoredParagraph(
                        paragraph_id=f"P{seq:02d}",
                        seq=seq,
                        heading=current_heading,
                        is_sponsor=is_sponsor,
                        content=block,
                    )
                )
        return paragraphs


def format_anchored_document(
    episode: FetchedEpisode,
    include_sponsor: bool = False,
) -> str:
    """Render the whole episode with stable [Pxx] anchor markers for single-session AGY input."""
    lines: list[str] = [
        f"# {episode.title}",
        f"- 集數：EP{episode.episode_number}",
        f"- 日期：{episode.published_date}",
        f"- 來源：{episode.source_url}",
        "",
    ]
    last_heading: str | None = None
    for p in episode.paragraphs:
        if p.is_sponsor and not include_sponsor:
            continue
        if p.heading and p.heading != last_heading:
            lines.append(f"## {p.heading}")
            lines.append("")
            last_heading = p.heading
        lines.append(f"[{p.paragraph_id}] {p.content}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
