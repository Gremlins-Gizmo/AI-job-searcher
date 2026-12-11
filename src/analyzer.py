import os
import time
from typing import Any, Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from src.storage import OfferStorage


class OfferEvaluation(BaseModel):
    is_relevant_role: bool = Field(
        description="True uniquement si le poste concerne réellement l'IA appliquée, Computer Vision, ML/DL ou Agentic AI (pas un poste purement web/infra/conseil sans IA)."
    )
    seniority_level: Literal["Junior / Jeune Diplômé", "Intermédiaire (2-4 ans)", "Senior / Lead (5+ ans)", "Non précisé"] = Field(
        description="Niveau d'expérience réellement exigé dans l'annonce."
    )
    years_experience_min: int = Field(
        description="Nombre minimum d'années d'expérience exigées (0 si jeune diplômé / non exigé)."
    )
    is_ile_de_france: bool = Field(
        description="True si le poste est basé en Île-de-France (Paris, Saclay, Massy, La Défense, etc.)."
    )
    salary_mentioned: str = Field(
        description="Fourchette salariale mentionnée dans l'offre, ou 'Non mentionné'."
    )
    tech_stack: list[str] = Field(
        description="Technologies, frameworks et outils clés demandés (ex: PyTorch, OpenCV, ONNX, Python, Docker, LangGraph)."
    )
    strengths: list[str] = Field(
        description="2 à 3 points forts concrets de l'offre pour un profil Junior Applied AI / Computer Vision."
    )
    red_flags: list[str] = Field(
        description="2 à 3 points de vigilance, pièges ou écarts par rapport au profil ciblé (ex: seniorité cachée, stack floue, ESN/conseil pur, salaire absent)."
    )
    critique_summary: str = Field(
        description="Analyse critique directe et sans langue de bois en 2-3 phrases : faut-il postuler ou passer son tour, et pourquoi ?"
    )
    fit_score: int = Field(
        ge=0,
        le=10,
        description="Note stricte sur 10 pour un Junior Applied AI / Vision en Île-de-France (47-49k€). 8-10: match idéal junior IA; 5-7: jouable mais compromis; 0-4: hors cible (trop senior, pas d'IA, mauvaise zone)."
    )


SYSTEM_PROMPT = """Tu es un recruteur technique senior et mentor carrière exigeant spécialisé en Intelligence Artificielle Appliquée et Computer Vision en France.
Ton rôle est d'analyser des offres d'emploi de manière critique, honnête et sans complaisance pour un candidat ayant le profil suivant :
- Profil : Ingénieur Junior / Jeune Diplômé en Applied AI & Computer Vision.
- Compétences : Python, PyTorch, OpenCV, ONNX, optimisation/quantification, déploiement Edge/embarqué, pipelines LLM/RAG/LangGraph.
- Cible géographique : Île-de-France (Paris, Saclay, Massy, Palaiseau, Boulogne, La Défense, etc.).
- Prétentions salariales : 47 000 € - 49 000 € brut annuel.

Règles strictes de notation (`fit_score` de 0 à 10) :
- Sois sévère sur l'expérience : si l'offre exige 3 ans d'expérience ou plus, ou vise un profil Senior/Staff/Lead, `fit_score` doit être <= 4.
- Sois sévère sur le contenu technique : si le titre dit "AI" ou "Product Engineer" mais que le poste est du conseil stratégique, de la gestion de projet ou du développement web classique sans modèle ML/DL/Vision/LLM, `is_relevant_role` = False et `fit_score` <= 3.
- Valorise fortement (8 à 10) les postes ouverts aux juniors / jeunes diplômés avec de la vraie technique (PyTorch, Vision, Edge, ML en production, Agentic AI) en Île-de-France.
- Identifie toujours les red flags (ex: "autonomie totale attendue sur toute l'architecture", cabinet de conseil déguisé, stack datée, salaire non indiqué).
"""


def _build_offer_prompt(offer: dict[str, Any]) -> str:
    # Limite la description a 12 000 caracteres pour rester sobre en tokens tout en gardant tout le contenu utile
    description = (offer.get("description") or "")[:12000]
    return (
        f"Analyse cette offre d'emploi :\n\n"
        f"- Titre : {offer.get('title', 'N/A')}\n"
        f"- Entreprise : {offer.get('company', 'N/A')}\n"
        f"- Localisation : {offer.get('location', 'N/A')}\n"
        f"- Source : {offer.get('source', 'N/A')}\n"
        f"- URL : {offer.get('url', 'N/A')}\n\n"
        f"--- DESCRIPTION ---\n{description}"
    )


def analyze_single_offer(
    client: genai.Client,
    offer: dict[str, Any],
    models_priority: list[str] | None = None,
) -> tuple[OfferEvaluation, str]:
    """
    Analyse une offre avec Gemini et retourne (evaluation_pydantic, modele_utilise).
    Gere automatiquement le fallback de modele en cas de quota atteint (429).
    """
    if models_priority is None:
        models_priority = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]

    prompt = _build_offer_prompt(offer)
    last_error: Exception | None = None

    for model_name in models_priority:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        response_schema=OfferEvaluation,
                        temperature=0.1,
                    ),
                )
                raw_json = response.text
                if not raw_json:
                    raise ValueError(f"Réponse vide reçue de {model_name}")

                evaluation = OfferEvaluation.model_validate_json(raw_json)
                return evaluation, model_name

            except Exception as exc:
                last_error = exc
                err_str = str(exc)
                # Si rate-limit temporaire (RPM), on attend 15s avant de retenter une fois
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    if attempt == 0:
                        time.sleep(15)
                        continue
                    # Sinon on passe au modele de fallback suivant
                    break
                # Pour toute autre erreur transitoire, courte pause puis retry
                if attempt == 0:
                    time.sleep(3)
                    continue
                break

    raise RuntimeError(f"Échec de l'analyse Gemini sur tous les modèles : {last_error}")


def analyze_pending_offers(
    storage: OfferStorage,
    limit: int | None = None,
    sleep_seconds: float = 6.0,
) -> dict[str, Any]:
    """
    Lit les offres 'new' dans SQLite, les analyse avec Gemini,
    et sauvegarde chaque evaluation immediatement en base.
    En cas d'erreur sur une offre, passe aux suivantes puis retente une seule fois en fin de lot.
    """
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError("Variable GEMINI_API_KEY manquante dans .env")

    client = genai.Client(api_key=api_key)
    pending = storage.get_unanalyzed_offers()

    if limit is not None:
        pending = pending[:limit]

    analyzed_count = 0
    error_count = 0
    retry_queue: list[tuple[int, dict[str, Any]]] = []

    # 1re passe : traitement séquentiel du lot
    for idx, offer in enumerate(pending, start=1):
        offer_id = offer.get("offer_id") or offer.get("id") or str(idx)
        print(f"[{idx}/{len(pending)}] Analyse : {offer['title']} ({offer['company']})...")
        try:
            evaluation, used_model = analyze_single_offer(client, offer)
            payload = evaluation.model_dump()
            payload["model_used"] = used_model

            storage.save_analysis(
                offer_id=offer_id,
                score_global=evaluation.fit_score,
                model_used=used_model,
                analysis_data=payload,
            )
            analyzed_count += 1
            print(
                f"   -> Score : {evaluation.fit_score}/10 | "
                f"Niveau : {evaluation.seniority_level} | Modèle : {used_model}"
            )

        except Exception as exc:
            print(f"   -> [RATTRAPAGE PRÉVU] Erreur sur l'offre {offer_id} : {exc}")
            retry_queue.append((idx, offer))

        if idx < len(pending) and sleep_seconds > 0:
            time.sleep(sleep_seconds)

    # 2e passe : une seule nouvelle tentative par offre en échec
    if retry_queue:
        print(f"\n=== Rattrapage unique ({len(retry_queue)} offre(s) en erreur) ===")
        for r_idx, (orig_idx, offer) in enumerate(retry_queue, start=1):
            offer_id = offer.get("offer_id") or offer.get("id") or str(orig_idx)
            print(
                f"[Rattrapage {r_idx}/{len(retry_queue)}] "
                f"Analyse : {offer['title']} ({offer['company']})..."
            )
            try:
                evaluation, used_model = analyze_single_offer(client, offer)
                payload = evaluation.model_dump()
                payload["model_used"] = used_model

                storage.save_analysis(
                    offer_id=offer_id,
                    score_global=evaluation.fit_score,
                    model_used=used_model,
                    analysis_data=payload,
                )
                analyzed_count += 1
                print(
                    f"   -> Score : {evaluation.fit_score}/10 | "
                    f"Niveau : {evaluation.seniority_level} | Modèle : {used_model}"
                )

            except Exception as exc:
                error_count += 1
                print(f"   -> ERREUR définitive sur l'offre {offer_id} : {exc}")

            if r_idx < len(retry_queue) and sleep_seconds > 0:
                time.sleep(sleep_seconds)

    return {
        "pending_found": len(pending),
        "analyzed_success": analyzed_count,
        "errors": error_count,
    }