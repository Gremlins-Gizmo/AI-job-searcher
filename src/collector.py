import html
import json
import re
import time
from pathlib import Path
from typing import Any
import feedparser
import requests

from src.storage import OfferStorage


def clean_text(raw_text: str) -> str:
    """Nettoie les balises HTML residuelles et normalise les espaces."""
    if not raw_text:
        return ""
    text = html.unescape(raw_text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def load_sources_config(config_path: str | Path = "config/sources.json") -> dict[str, Any]:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Fichier de configuration introuvable : {path}")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def fetch_rss_offers(feed_cfg: dict[str, Any], timeout: int = 15) -> list[dict[str, str]]:
    """Recupere les offres depuis un flux RSS public."""
    url = feed_cfg.get("url", "").strip()
    source_name = feed_cfg.get("name", url)
    if not url:
        return []

    resp = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "AppliedAIJobRadar/0.1 (personal-job-watch)"},
    )
    resp.raise_for_status()

    parsed = feedparser.parse(resp.text)
    offers: list[dict[str, str]] = []
    for entry in parsed.entries:
        title = clean_text(getattr(entry, "title", "") or "")
        link = (getattr(entry, "link", "") or "").strip()
        summary = getattr(entry, "summary", "") or getattr(entry, "description", "") or ""
        description = clean_text(summary)
        if title and description:
            offers.append(
                {
                    "title": title,
                    "company": source_name,
                    "location": "",
                    "url": link,
                    "source": f"rss:{source_name}",
                    "description": description,
                }
            )
    return offers


def fetch_greenhouse_offers(board_cfg: dict[str, Any], timeout: int = 15) -> list[dict[str, str]]:
    """Recupere les offres depuis l'endpoint JSON public d'un board Greenhouse."""
    token = board_cfg.get("board_token", "").strip()
    company = board_cfg.get("company", token).strip()
    if not token:
        return []

    api_url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    resp = requests.get(
        api_url,
        timeout=timeout,
        headers={"User-Agent": "AppliedAIJobRadar/0.1 (personal-job-watch)"},
    )
    resp.raise_for_status()

    payload = resp.json()
    jobs = payload.get("jobs", [])
    offers: list[dict[str, str]] = []

    for job in jobs:
        title = clean_text(job.get("title", ""))
        url = (job.get("absolute_url") or "").strip()
        loc_obj = job.get("location") or {}
        location = clean_text(loc_obj.get("name", ""))
        content_html = job.get("content", "")
        description = clean_text(content_html)
        if title and description:
            offers.append(
                {
                    "title": title,
                    "company": company,
                    "location": location,
                    "url": url,
                    "source": f"greenhouse:{token}",
                    "description": description,
                }
            )
    return offers


def fetch_lever_offers(lever_cfg: dict[str, Any], timeout: int = 15) -> list[dict[str, str]]:
    """Recupere les offres depuis l'API JSON publique d'une entreprise sur Lever."""
    site = lever_cfg.get("site", "").strip()
    company = lever_cfg.get("company", site).strip()
    if not site:
        return []

    api_url = f"https://api.lever.co/v0/postings/{site}?mode=json"
    resp = requests.get(
        api_url,
        timeout=timeout,
        headers={"User-Agent": "AppliedAIJobRadar/0.1 (personal-job-watch)"},
    )
    resp.raise_for_status()

    postings = resp.json()
    offers: list[dict[str, str]] = []
    for post in postings:
        title = clean_text(post.get("text", ""))
        url = (post.get("hostedUrl") or "").strip()
        categories = post.get("categories") or {}
        location = clean_text(categories.get("location", ""))

        parts: list[str] = []
        if post.get("descriptionPlain"):
            parts.append(post["descriptionPlain"])
        for block in post.get("lists", []):
            if block.get("text"):
                parts.append(block["text"])
            if block.get("content"):
                parts.append(block["content"])
        if post.get("additionalPlain"):
            parts.append(post["additionalPlain"])

        description = clean_text("\n".join(parts))
        if title and description:
            offers.append(
                {
                    "title": title,
                    "company": company,
                    "location": location,
                    "url": url,
                    "source": f"lever:{site}",
                    "description": description,
                }
            )
    return offers


def parse_manual_offers(md_path: str | Path) -> list[dict[str, str]]:
    """
    Parse un fichier Markdown contenant des blocs separes par '---'.
    Champs reconnus en debut de bloc : Titre :, Entreprise :, Localisation :, URL :, Description :
    """
    path = Path(md_path)
    if not path.exists():
        return []

    raw_content = path.read_text(encoding="utf-8")
    blocks = re.split(r"(?m)^---\s*$", raw_content)
    offers: list[dict[str, str]] = []

    for block in blocks:
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if not lines:
            continue

        title = ""
        company = "Entreprise non précisée"
        location = ""
        url = ""
        desc_lines: list[str] = []
        in_desc = False

        for line in lines:
            lower = line.lower()
            if not in_desc and lower.startswith("titre"):
                title = clean_text(line.split(":", 1)[1]) if ":" in line else ""
            elif not in_desc and lower.startswith("entreprise"):
                company = clean_text(line.split(":", 1)[1]) if ":" in line else company
            elif not in_desc and lower.startswith("localisation"):
                location = clean_text(line.split(":", 1)[1]) if ":" in line else ""
            elif not in_desc and lower.startswith("url"):
                url = line.split(":", 1)[1].strip() if ":" in line else ""
            elif not in_desc and lower.startswith("description"):
                in_desc = True
                after_colon = line.split(":", 1)[1].strip() if ":" in line else ""
                if after_colon:
                    desc_lines.append(after_colon)
            else:
                in_desc = True
                desc_lines.append(line)

        description = clean_text(" ".join(desc_lines))
        if title and description:
            offers.append(
                {
                    "title": title,
                    "company": company,
                    "location": location,
                    "url": url,
                    "source": f"manual:{path.name}",
                    "description": description,
                }
            )

    return offers

def fetch_ashby_offers(ashby_cfg: dict[str, Any], timeout: int = 15) -> list[dict[str, str]]:
    """Recupere les offres depuis l'API JSON publique d'un board Ashby."""
    board_name = ashby_cfg.get("board_name", "").strip()
    company = ashby_cfg.get("company", board_name).strip()
    if not board_name:
        return []

    api_url = f"https://api.ashbyhq.com/posting-api/job-board/{board_name}"
    resp = requests.get(
        api_url,
        timeout=timeout,
        headers={"User-Agent": "AppliedAIJobRadar/0.1 (personal-job-watch)"},
    )
    resp.raise_for_status()

    payload = resp.json()
    jobs = payload.get("jobs", [])
    offers: list[dict[str, str]] = []

    for job in jobs:
        if job.get("isListed") is False:
            continue

        title = clean_text(job.get("title", ""))
        url = (job.get("jobUrl") or job.get("applyUrl") or "").strip()

        loc_parts: list[str] = []
        if job.get("location"):
            loc_parts.append(clean_text(str(job["location"])))
        for sec in job.get("secondaryLocations") or []:
            if isinstance(sec, dict) and sec.get("location"):
                loc_parts.append(clean_text(str(sec["location"])))
        location = " | ".join(dict.fromkeys([p for p in loc_parts if p]))

        raw_desc = job.get("descriptionPlain") or job.get("descriptionHtml") or ""
        description = clean_text(raw_desc)

        if title and description:
            offers.append(
                {
                    "title": title,
                    "company": company,
                    "location": location,
                    "url": url,
                    "source": f"ashby:{board_name}",
                    "description": description,
                }
            )
    return offers

def collect_offers(
    storage: OfferStorage,
    config_path: str | Path = "config/sources.json",
) -> dict[str, int]:
    """
    Collecte les offres depuis les sources actives et le fichier manuel,
    puis les enregistre en base si elles sont nouvelles.
    """
    cfg = load_sources_config(config_path)
    timeout = int(cfg.get("request_timeout_seconds", 15))
    sleep_sec = float(cfg.get("sleep_between_sources_seconds", 1.5))

    raw_offers: list[dict[str, str]] = []

    for feed_cfg in cfg.get("rss_feeds", []):
        if feed_cfg.get("enabled"):
            try:
                raw_offers.extend(fetch_rss_offers(feed_cfg, timeout=timeout))
            except Exception as exc:
                print(f"[WARN] Erreur RSS ({feed_cfg.get('name')}): {exc}")
            time.sleep(sleep_sec)

    for board_cfg in cfg.get("greenhouse_boards", []):
        if board_cfg.get("enabled"):
            try:
                raw_offers.extend(fetch_greenhouse_offers(board_cfg, timeout=timeout))
            except Exception as exc:
                print(f"[WARN] Erreur Greenhouse ({board_cfg.get('company')}): {exc}")
            time.sleep(sleep_sec)

    for lever_cfg in cfg.get("lever_companies", []):
        if lever_cfg.get("enabled"):
            try:
                raw_offers.extend(fetch_lever_offers(lever_cfg, timeout=timeout))
            except Exception as exc:
                print(f"[WARN] Erreur Lever ({lever_cfg.get('company')}): {exc}")
            time.sleep(sleep_sec)

    for ashby_cfg in cfg.get("ashby_boards", []):
        if ashby_cfg.get("enabled"):
            try:
                raw_offers.extend(fetch_ashby_offers(ashby_cfg, timeout=timeout))
            except Exception as exc:
                print(f"[WARN] Erreur Ashby ({ashby_cfg.get('company')}): {exc}")
            time.sleep(sleep_sec)

    manual_path = cfg.get("manual_offers_path", "data/offres_manuelles.md")
    raw_offers.extend(parse_manual_offers(manual_path))

    filters_cfg = cfg.get("filters", {})
    new_count = 0
    duplicate_count = 0
    filtered_out_count = 0

    for offer in raw_offers:
        if not matches_filters(offer, filters_cfg):
            filtered_out_count += 1
            continue

        is_new, _ = storage.add_offer_if_new(
            title=offer["title"],
            company=offer["company"],
            location=offer.get("location", ""),
            url=offer.get("url", ""),
            source=offer.get("source", ""),
            description=offer["description"],
        )
        if is_new:
            new_count += 1
        else:
            duplicate_count += 1

    return {
        "fetched_total": len(raw_offers),
        "filtered_out": filtered_out_count,
        "new_offers": new_count,
        "duplicates_skipped": duplicate_count,
    }

def matches_filters(offer: dict[str, str], filters_cfg: dict[str, Any]) -> bool:
    """
    Filtre gratuit en local avant stockage/appel Gemini :
    1. Exclut les titres hors cible (stage, alternance, comptabilite, RH, etc.).
    2. Verifie la localisation si renseignee (France / Ile-de-France / Paris).
    3. Verifie qu'au moins un mot-cle technique apparait dans le titre ou la description.
    """
    if not filters_cfg.get("enabled", True):
        return True

    title_lower = offer.get("title", "").lower()
    location_lower = offer.get("location", "").lower()
    full_text_lower = f"{title_lower} {offer.get('description', '').lower()}"

    # 1. Exclusion stricte sur le titre (utilise des bornes de mots pour eviter les faux positifs)
    for bad_kw in filters_cfg.get("exclude_title_keywords", []):
        kw = bad_kw.strip().lower()
        if kw and re.search(rf"\b{re.escape(kw)}\b", title_lower):
            return False

    # 2. Filtre localisation (si une localisation est renseignee sur l'offre)
    allowed_locs = [loc.strip().lower() for loc in filters_cfg.get("allowed_locations", []) if loc.strip()]
    if allowed_locs and location_lower:
        if not any(loc in location_lower for loc in allowed_locs):
            return False

    # 3. Inclusion par mots-cles techniques (titre ou description)
    include_kws = [kw.strip().lower() for kw in filters_cfg.get("include_keywords", []) if kw.strip()]
    if include_kws:
        has_tech_match = any(
            re.search(rf"\b{re.escape(kw)}\b", full_text_lower)
            for kw in include_kws
        )
        if not has_tech_match:
            return False

    return True