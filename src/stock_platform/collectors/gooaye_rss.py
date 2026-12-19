"""Official Gooaye SoundOn RSS + local Whisper transcript collector.

Auto-selects the fastest available local backend:
1. `whisper.cpp` Vulkan GPU (`tools/whisper-vulkan/whisper-cli.exe` + `models/ggml-large-v3-turbo.bin`)
   — runs natively on AMD Radeon RX 9070 XT (and any Vulkan GPU) with direct MP3 support.
2. Fallback: `faster-whisper` CPU (`int8`, `vad_filter=True`).

Applies `config/glossary.yaml` replacements and emits stable `[P01..Pxx]` `AnchoredParagraph`s
compatible with `GooayeStore` & `GooayeAnalyst`.
"""

from __future__ import annotations

import html
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterable

import requests

from stock_platform.collectors.whatmkreallysaid import (
    USER_AGENT,
    AnchoredParagraph,
    FetchedEpisode,
    load_simple_replacements,
)

GOOAYE_RSS_URL = "https://feeds.soundon.fm/podcasts/954689a5-3096-43a4-a80b-7810b219cef3.xml"
EP_TITLE_RE = re.compile(r"\bEP\s*(\d{2,4})\b", re.IGNORECASE)

INITIAL_PROMPT_ZH = (
    "以下是台灣財經投資 Podcast《股癌 Gooaye》主持人謝孟恭（主委）的繁體中文逐字稿，"
    "內容常涉及台股、美股、台積電、輝達 NVIDIA、聯準會 Fed、CPI、殖利率、CoWoS、"
    "散熱、光通訊、CPO、PCB、記憶體、ASIC、AI 伺服器、ETF、融資、外資、投信與 QA 聽眾問答。"
)


@dataclass(slots=True)
class RssEpisodeRef:
    episode_number: int
    title: str
    published_date: str
    audio_url: str
    page_url: str
    description: str


def _strip_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _format_ts(seconds: float) -> str:
    total = max(0, int(seconds))
    m, s = divmod(total, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _apply_replacements(text: str, replacements: dict[str, str]) -> str:
    out = text
    for src, dst in replacements.items():
        if src:
            out = out.replace(src, dst)
    return out


def _group_segments_into_paragraphs(
    segments: Iterable[tuple[float, float, str]],
    replacements: dict[str, str],
) -> tuple[list[AnchoredParagraph], str]:
    raw_lines: list[str] = []
    paragraphs: list[AnchoredParagraph] = []
    buf: list[str] = []
    buf_start = 0.0
    buf_chars = 0
    seq = 1

    def _flush() -> None:
        nonlocal seq, buf, buf_chars
        if not buf:
            return
        joined = _apply_replacements("".join(buf).strip(), replacements)
        if joined:
            paragraphs.append(
                AnchoredParagraph(
                    paragraph_id=f"P{seq:02d}",
                    seq=seq,
                    heading=_format_ts(buf_start),
                    is_sponsor=False,
                    content=joined,
                )
            )
            seq += 1
        buf = []
        buf_chars = 0

    for start_s, end_s, raw_text in segments:
        text = (raw_text or "").strip()
        if not text:
            continue
        raw_lines.append(f"[{_format_ts(start_s)}] {text}")
        if not buf:
            buf_start = start_s
        sep = "" if (buf and buf[-1].endswith(("，", "。", "？", "！", "、"))) else "，"
        if buf:
            buf.append(sep + text)
            buf_chars += len(text) + 1
        else:
            buf.append(text)
            buf_chars += len(text)

        if buf_chars >= 200 or (end_s - buf_start) >= 38.0:
            _flush()

    _flush()
    return paragraphs, "\n".join(raw_lines)


def _find_vulkan_whisper(repo_root: Path | None = None) -> tuple[Path, Path] | None:
    root = repo_root or Path(__file__).resolve().parents[3]
    cli = root / "tools" / "whisper-vulkan" / "whisper-cli.exe"
    if not cli.exists():
        return None
    models_dir = root / "tools" / "whisper-vulkan" / "models"
    for name in (
        "ggml-large-v3-turbo.bin",
        "ggml-large-v3-turbo-q5_0.bin",
        "ggml-large-v3.bin",
        "ggml-medium.bin",
        "ggml-small.bin",
        "ggml-base.bin",
    ):
        cand = models_dir / name
        if cand.exists() and cand.stat().st_size > 50_000_000:
            return cli, cand
    return None


class GooayeRssWhisperProvider:
    """Fetches episodes from Gooaye's official SoundOn RSS and transcribes locally (Vulkan GPU preferred)."""

    def __init__(
        self,
        *,
        rss_url: str = GOOAYE_RSS_URL,
        glossary_path: Path | None = None,
        audio_dir: Path | None = None,
        whisper_model: str = "small",
        compute_type: str = "int8",
        repo_root: Path | None = None,
    ) -> None:
        self.rss_url = rss_url
        self.replacements = load_simple_replacements(glossary_path)
        self.audio_dir = audio_dir or Path("data/audio")
        self.whisper_model = whisper_model
        self.compute_type = compute_type
        self.repo_root = repo_root or Path(__file__).resolve().parents[3]

    def list_available_episodes(self, limit: int = 50) -> list[RssEpisodeRef]:
        resp = requests.get(
            self.rss_url,
            headers={"User-Agent": USER_AGENT},
            timeout=25,
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        channel = root.find("channel")
        if channel is None:
            return []

        refs: list[RssEpisodeRef] = []
        for item in channel.findall("item"):
            title = (item.findtext("title") or "").strip()
            m = EP_TITLE_RE.search(title)
            if not m:
                continue
            ep_num = int(m.group(1))
            enclosure = item.find("enclosure")
            audio_url = (enclosure.attrib.get("url") if enclosure is not None else "") or ""
            if not audio_url:
                continue
            pub_raw = (item.findtext("pubDate") or "").strip()
            pub_date = ""
            if pub_raw:
                try:
                    pub_date = parsedate_to_datetime(pub_raw).strftime("%Y-%m-%d")
                except Exception:
                    pub_date = pub_raw[:10]
            page_url = (item.findtext("link") or audio_url).strip()
            desc = _strip_html(item.findtext("description") or "")
            refs.append(
                RssEpisodeRef(
                    episode_number=ep_num,
                    title=title,
                    published_date=pub_date,
                    audio_url=audio_url,
                    page_url=page_url,
                    description=desc[:600],
                )
            )
            if len(refs) >= limit:
                break

        refs.sort(key=lambda r: r.episode_number)
        return refs

    def download_audio(self, ref: RssEpisodeRef, *, force: bool = False) -> Path:
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.audio_dir / f"ep{ref.episode_number}.mp3"
        if out_path.exists() and out_path.stat().st_size > 100_000 and not force:
            return out_path

        with requests.get(
            ref.audio_url,
            headers={"User-Agent": USER_AGENT},
            stream=True,
            timeout=120,
        ) as resp:
            resp.raise_for_status()
            tmp_path = out_path.with_suffix(".mp3.part")
            with tmp_path.open("wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 128):
                    if chunk:
                        f.write(chunk)
            tmp_path.replace(out_path)
        return out_path

    def _transcribe_with_vulkan(self, audio_path: Path, cli: Path, model_path: Path) -> tuple[list[AnchoredParagraph], str]:
        out_prefix = audio_path.with_suffix("")
        json_out = out_prefix.with_suffix(".json")
        if json_out.exists():
            json_out.unlink()

        print(f"      [WHISPER-VULKAN] Using GPU binary {cli.name} + {model_path.name} ...")
        cmd = [
            str(cli),
            "-m", str(model_path),
            "-f", str(audio_path),
            "-l", "zh",
            "--prompt", INITIAL_PROMPT_ZH,
            "-oj",
            "-of", str(out_prefix),
            "-np",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not json_out.exists():
            raise RuntimeError(
                f"whisper-cli.exe failed (code={proc.returncode}). STDERR: {proc.stderr[-800:]}"
            )

        try:
            data = json.loads(json_out.read_text(encoding="utf-8", errors="replace"))
        finally:
            if json_out.exists():
                try:
                    json_out.unlink()
                except OSError:
                    pass

        segs: list[tuple[float, float, str]] = []
        for item in data.get("transcription") or []:
            offsets = item.get("offsets") or {}
            start_s = float(offsets.get("from", 0)) / 1000.0
            end_s = float(offsets.get("to", 0)) / 1000.0
            text = str(item.get("text") or "").strip()
            if text:
                segs.append((start_s, end_s, text))
        print(f"      [WHISPER-VULKAN] Transcribed {len(segs)} segments on GPU.")
        return _group_segments_into_paragraphs(segs, self.replacements)

    def _transcribe_with_faster_whisper(self, audio_path: Path) -> tuple[list[AnchoredParagraph], str]:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "找不到 Vulkan whisper-cli.exe，且尚未安裝 faster-whisper，請先執行：python -m pip install faster-whisper"
            ) from exc

        print(f"      [WHISPER-CPU] Loading model='{self.whisper_model}' (device=cpu, compute_type={self.compute_type}) ...")
        model = WhisperModel(self.whisper_model, device="cpu", compute_type=self.compute_type)
        segments, info = model.transcribe(
            str(audio_path),
            language="zh",
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            beam_size=5,
            initial_prompt=INITIAL_PROMPT_ZH,
        )
        duration = getattr(info, "duration", 0.0) or 0.0
        print(f"      [WHISPER-CPU] Audio duration ~{duration / 60:.1f} min")
        segs = [(seg.start, seg.end, seg.text or "") for seg in segments]
        return _group_segments_into_paragraphs(segs, self.replacements)

    def transcribe_audio_to_paragraphs(self, audio_path: Path) -> tuple[list[AnchoredParagraph], str, str]:
        vk = _find_vulkan_whisper(self.repo_root)
        if vk is not None:
            cli, model_path = vk
            paragraphs, raw = self._transcribe_with_vulkan(audio_path, cli, model_path)
            return paragraphs, raw, "soundon_whisper_vulkan"
        paragraphs, raw = self._transcribe_with_faster_whisper(audio_path)
        return paragraphs, raw, "soundon_whisper_cpu"

    def fetch_episode(
        self,
        ref: RssEpisodeRef,
        *,
        force_download: bool = False,
        keep_audio: bool = False,
    ) -> FetchedEpisode:
        audio_path = self.download_audio(ref, force=force_download)
        size_mb = audio_path.stat().st_size / (1024 * 1024)
        print(f"      [RSS] Downloaded {audio_path.name} ({size_mb:.1f} MB)")
        try:
            paragraphs, raw_transcript, provider_name = self.transcribe_audio_to_paragraphs(audio_path)
        finally:
            if not keep_audio and audio_path.exists():
                try:
                    audio_path.unlink()
                except OSError:
                    pass

        cleaned = "\n\n".join(f"[{p.paragraph_id}] {p.content}" for p in paragraphs)
        return FetchedEpisode(
            episode_number=ref.episode_number,
            title=ref.title,
            published_date=ref.published_date,
            source_provider=provider_name,
            source_url=ref.page_url,
            site_summary=ref.description,
            raw_transcript=raw_transcript,
            cleaned_transcript=cleaned,
            paragraphs=paragraphs,
        )
