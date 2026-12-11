import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from src.storage import OfferStorage


def _parse_analysis_payload(raw_analysis: Any) -> dict[str, Any]:
    """Convertit l'analyse stockee en dictionnaire Python."""
    if isinstance(raw_analysis, dict):
        return raw_analysis
    if isinstance(raw_analysis, str) and raw_analysis.strip():
        try:
            parsed = json.loads(raw_analysis)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {}


def _load_analyzed_offers(storage: OfferStorage) -> list[dict[str, Any]]:
    """
    Charge les offres analysees depuis OfferStorage si une methode dediee existe,
    sinon lit directement la base SQLite.
    """
    for method_name in ("get_analyzed_offers", "get_offers_by_status"):
        method = getattr(storage, method_name, None)
        if callable(method):
            try:
                if method_name == "get_offers_by_status":
                    rows = method("analyzed")
                else:
                    rows = method()
                return [dict(r) for r in rows]
            except TypeError:
                pass

    db_path = (
        getattr(storage, "db_path", None)
        or getattr(storage, "path", None)
        or "data/offers_cache.db"
    )
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "offers" not in tables:
            return []

        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(offers)").fetchall()
        }

        if "analyses" in tables:
            rows = conn.execute(
                """
                SELECT o.*, a.score_global, a.model_used, a.analysis_json, a.analyzed_at
                FROM offers o
                INNER JOIN analyses a ON a.offer_id = o.offer_id
                """
            ).fetchall()
            return [dict(r) for r in rows]

        score_col = next((c for c in ("score_global", "fit_score") if c in columns), None)
        analysis_col = next(
            (c for c in ("analysis_data", "analysis_json", "analysis") if c in columns),
            None,
        )

        if score_col or analysis_col:
            condition = (
                f"{score_col} IS NOT NULL"
                if score_col
                else f"{analysis_col} IS NOT NULL"
            )
            if "status" in columns:
                condition = f"status = 'analyzed' OR {condition}"
            rows = conn.execute(f"SELECT * FROM offers WHERE {condition}").fetchall()
            return [dict(r) for r in rows]

        return []
    finally:
        conn.close()


def _extract_offer_url(offer: dict[str, Any], analysis: dict[str, Any]) -> str:
    """Extrait l'URL de l'offre depuis l'enregistrement ou l'analyse si presente."""
    for key in ("url", "job_url", "apply_url", "link"):
        val = offer.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for key in ("url", "job_url", "apply_url", "link"):
        val = analysis.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _format_offer_block(item: dict[str, Any], rank: int) -> str:
    """Formate une offre analysee en section Markdown."""
    offer = item["offer"]
    analysis = item["analysis"]
    score = item["score"]

    title = offer.get("title", "Titre non précisé")
    company = offer.get("company", "Entreprise non précisée")
    location = offer.get("location", "Localisation non précisée")
    url = _extract_offer_url(offer, analysis)
    source = offer.get("source", "")

    seniority = analysis.get("seniority_level", "Non précisé")
    years_min = analysis.get("years_experience_min")
    salary = analysis.get("salary_mentioned", "Non mentionné")
    is_idf = analysis.get("is_ile_de_france")
    model_used = analysis.get("model_used") or offer.get("model_used") or ""

    tech_stack = analysis.get("tech_stack") or []
    strengths = analysis.get("strengths") or []
    red_flags = analysis.get("red_flags") or []
    summary = analysis.get("critique_summary") or "Aucune synthèse disponible."

    exp_label = seniority
    if years_min is not None:
        exp_label = f"{seniority} ({years_min}+ ans min.)"

    idf_label = "Oui" if is_idf is True else ("Non" if is_idf is False else "À vérifier")

    lines = [
        f"### #{rank} — {title} | **{company}** (`{score}/10`)",
        "",
        f"- **Localisation :** {location} *(Île-de-France : {idf_label})*",
        f"- **Niveau / Expérience :** {exp_label}",
        f"- **Salaire mentionné :** {salary}",
    ]

    if source or model_used:
        meta_parts = []
        if source:
            meta_parts.append(f"**Source :** {source}")
        if model_used:
            meta_parts.append(f"**Modèle :** `{model_used}`")
        lines.append(f"- {' — '.join(meta_parts)}")

    if url:
        lines.append(f"- **Lien :** {url}")

    if tech_stack:
        stack_formatted = ", ".join(f"`{tech}`" for tech in tech_stack)
        lines.append(f"- **Stack détectée :** {stack_formatted}")

    lines.extend(["", f"**Avis critique :** {summary}"])

    if strengths:
        lines.extend(["", "**Points forts :**"])
        for item_str in strengths:
            lines.append(f"* {item_str}")

    if red_flags:
        lines.extend(["", "**Points de vigilance / Red flags :**"])
        for rf_str in red_flags:
            lines.append(f"* {rf_str}")

    lines.extend(["", "---", ""])
    return "\n".join(lines)


def generate_report(
    storage: OfferStorage,
    output_dir: str = "outputs",
    min_priority_score: int = 7,
) -> Path:
    """
    Genere le fichier outputs/rapport_offres_YYYY-MM-DD.md trie par score decroissant.
    """
    raw_records = _load_analyzed_offers(storage)

    items: list[dict[str, Any]] = []
    for rec in raw_records:
        raw_analysis = (
            rec.get("analysis_data")
            or rec.get("analysis_json")
            or rec.get("analysis")
            or {}
        )
        analysis = _parse_analysis_payload(raw_analysis)

        raw_score = (
            rec.get("score_global")
            if rec.get("score_global") is not None
            else rec.get("fit_score")
            if rec.get("fit_score") is not None
            else analysis.get("fit_score")
            if analysis.get("fit_score") is not None
            else 0
        )
        try:
            score = int(raw_score)
        except (TypeError, ValueError):
            score = 0

        items.append({"offer": rec, "analysis": analysis, "score": score})

    items.sort(
        key=lambda x: (
            x["score"],
            str(x["offer"].get("company", "")),
            str(x["offer"].get("title", "")),
        ),
        reverse=True,
    )

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    today_str = datetime.now().strftime("%Y-%m-%d")
    report_path = out_path / f"rapport_offres_{today_str}.md"

    priority_items = [it for it in items if it["score"] >= min_priority_score]
    other_items = [it for it in items if it["score"] < min_priority_score]

    lines: list[str] = [
        f"# Rapport de veille — Offres IA & Vision ({today_str})",
        "",
        f"- **Offres analysées :** {len(items)}",
        f"- **Prioritaires (score ≥ {min_priority_score}/10) :** {len(priority_items)}",
        f"- **Autres offres analysées (score < {min_priority_score}/10) :** {len(other_items)}",
        "",
    ]

    if items:
        lines.extend(
            [
                "## Tableau récapitulatif",
                "",
                "| Rang | Score | Entreprise | Poste | Localisation | Niveau | Offre |",
                "| :---: | :---: | --- | --- | --- | --- | :---: |",
            ]
        )
        for idx, it in enumerate(items, start=1):
            off = it["offer"]
            ana = it["analysis"]
            offer_url = _extract_offer_url(off, ana)
            lien_cell = f"[Lien]({offer_url})" if offer_url else ""
            lines.append(
                f"| {idx} | **{it['score']}/10** | {off.get('company', '')} | "
                f"{off.get('title', '')} | {off.get('location', '')} | "
                f"{ana.get('seniority_level', 'Non précisé')} | {lien_cell} |"
            )
        lines.append("")

    if priority_items:
        lines.append(f"## Offres prioritaires (Score ≥ {min_priority_score}/10)\n")
        for idx, it in enumerate(priority_items, start=1):
            lines.append(_format_offer_block(it, idx))

    if other_items:
        lines.append(f"## Autres offres analysées (Score < {min_priority_score}/10)\n")
        base_rank = len(priority_items) + 1
        for offset, it in enumerate(other_items):
            lines.append(_format_offer_block(it, base_rank + offset))

    if not items:
        lines.append("*Aucune offre analysée trouvée dans la base pour le moment.*\n")

    report_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    
    return report_path