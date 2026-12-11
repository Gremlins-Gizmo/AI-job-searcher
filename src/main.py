import argparse
from pathlib import Path

from src.analyzer import analyze_pending_offers
from src.collector import collect_offers
from src.reporter import generate_report
from src.storage import OfferStorage


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pipeline de veille et d'analyse critique d'offres Applied AI / Computer Vision."
    )
    parser.add_argument(
        "--db",
        default="data/offers_cache.db",
        help="Chemin vers la base SQLite (défaut: data/offers_cache.db)",
    )
    parser.add_argument(
        "--config",
        default="config/sources.json",
        help="Chemin vers la configuration des sources (défaut: config/sources.json)",
    )
    parser.add_argument(
        "--output-dir",
        default="outputs",
        help="Dossier de sortie des rapports Markdown (défaut: outputs)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Nombre maximum d'offres à analyser avec Gemini lors de cette exécution",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=6.0,
        help="Pause en secondes entre deux appels Gemini (défaut: 6.0)",
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=7,
        help="Score minimum (sur 10) pour classer une offre comme prioritaire (défaut: 7)",
    )
    parser.add_argument(
        "--skip-collect",
        action="store_true",
        help="Ne lance pas la collecte des sources",
    )
    parser.add_argument(
        "--skip-analyze",
        action="store_true",
        help="Ne lance pas l'analyse LLM Gemini",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Régénère uniquement le rapport Markdown à partir des analyses déjà en base",
    )
    parser.add_argument(
        "--print-report",
        action="store_true",
        help="Affiche le contenu du rapport généré dans le terminal",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    storage = OfferStorage(args.db)

    run_collect = not args.skip_collect and not args.report_only
    run_analyze = not args.skip_analyze and not args.report_only

    if run_collect:
        print("=== 1/3 Collecte des offres ===")
        collect_stats = collect_offers(storage=storage, config_path=args.config)
        print(f"Collecte terminée : {collect_stats}")
    else:
        print("=== 1/3 Collecte ignorée ===")

    if run_analyze:
        print("\n=== 2/3 Analyse critique (Gemini) ===")
        analyze_stats = analyze_pending_offers(
            storage=storage,
            limit=args.limit,
            sleep_seconds=args.sleep,
        )
        print(f"Analyse terminée : {analyze_stats}")
    else:
        print("\n=== 2/3 Analyse ignorée ===")

    print("\n=== 3/3 Génération du rapport Markdown ===")
    report_path: Path = generate_report(
        storage=storage,
        output_dir=args.output_dir,
        min_priority_score=args.min_score,
    )
    print(f"Rapport généré : {report_path}")

    if args.print_report:
        print("\n" + "=" * 60 + "\n")
        print(report_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()