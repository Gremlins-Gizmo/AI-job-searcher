import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def compute_offer_id(url: str | None, title: str, company: str, description: str) -> str:
    """Genere un identifiant unique stable pour eviter les doublons."""
    cleaned_url = (url or "").strip().lower()
    if cleaned_url:
        raw_key = f"url::{cleaned_url}"
    else:
        snippet = " ".join(description.lower().split())[:400]
        raw_key = f"text::{title.strip().lower()}::{company.strip().lower()}::{snippet}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class OfferStorage:
    def __init__(self, db_path: str | Path = "data/offers_cache.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS offers (
                    offer_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new',
                    first_seen_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analyses (
                    offer_id TEXT PRIMARY KEY,
                    score_global INTEGER NOT NULL,
                    model_used TEXT NOT NULL,
                    analysis_json TEXT NOT NULL,
                    analyzed_at TEXT NOT NULL,
                    FOREIGN KEY (offer_id) REFERENCES offers (offer_id)
                )
                """
            )
            conn.commit()

    def add_offer_if_new(
        self,
        title: str,
        company: str,
        description: str,
        location: str = "",
        url: str = "",
        source: str = "",
    ) -> tuple[bool, str]:
        """
        Insere l'offre si elle n'existe pas deja.
        Retourne (est_nouvelle, offer_id).
        """
        offer_id = compute_offer_id(url=url, title=title, company=company, description=description)
        now_iso = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO offers (
                    offer_id, title, company, location, url, source, description, status, first_seen_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?)
                """,
                (
                    offer_id,
                    title.strip(),
                    company.strip(),
                    location.strip(),
                    url.strip(),
                    source.strip(),
                    description.strip(),
                    now_iso,
                ),
            )
            conn.commit()
            is_new = cur.rowcount > 0

        return is_new, offer_id

    def get_unanalyzed_offers(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Recupere les offres en attente d'analyse (statut 'new')."""
        query = """
            SELECT offer_id, title, company, location, url, source, description, first_seen_at
            FROM offers
            WHERE status = 'new'
            ORDER BY first_seen_at ASC
        """
        params: tuple[Any, ...] = ()
        if limit is not None:
            query += " LIMIT ?"
            params = (limit,)

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def save_analysis(
        self,
        offer_id: str,
        score_global: int,
        model_used: str,
        analysis_data: dict[str, Any],
    ) -> None:
        """Enregistre l'analyse et marque l'offre comme 'analyzed'."""
        now_iso = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(analysis_data, ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO analyses (offer_id, score_global, model_used, analysis_json, analyzed_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(offer_id) DO UPDATE SET
                    score_global = excluded.score_global,
                    model_used = excluded.model_used,
                    analysis_json = excluded.analysis_json,
                    analyzed_at = excluded.analyzed_at
                """,
                (offer_id, score_global, model_used, payload, now_iso),
            )
            conn.execute(
                "UPDATE offers SET status = 'analyzed' WHERE offer_id = ?",
                (offer_id,),
            )
            conn.commit()

    def mark_error(self, offer_id: str) -> None:
        """Marque une offre en erreur pour eviter de bloquer une boucle infinie."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE offers SET status = 'error' WHERE offer_id = ?",
                (offer_id,),
            )
            conn.commit()

    def get_all_analyzed_offers(self) -> list[dict[str, Any]]:
        """Retourne toutes les offres analysees, triees par score global decroissant."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    o.offer_id,
                    o.title,
                    o.company,
                    o.location,
                    o.url,
                    o.source,
                    o.first_seen_at,
                    a.score_global,
                    a.model_used,
                    a.analysis_json,
                    a.analyzed_at
                FROM offers o
                JOIN analyses a ON o.offer_id = a.offer_id
                WHERE o.status = 'analyzed'
                ORDER BY a.score_global DESC, a.analyzed_at DESC
                """
            ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["analysis"] = json.loads(item.pop("analysis_json"))
            results.append(item)
        return results