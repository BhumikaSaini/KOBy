"""RAG evaluation runner.

Runs four ragas metrics against the KOBy RAG pipeline:
  context_precision  >= 0.75   (retrieval)
  context_recall     >= 0.70   (retrieval)
  faithfulness       >= 0.85   (generation)
  answer_relevancy   >= 0.80   (generation)

Results are saved to backend/evals/results/<timestamp>.json and latest.json.
Exit 0 = all metrics above threshold. Exit 1 = one or more below.

Usage:
    python -m backend.evals.run_evals              # full dataset (75 items)
    python -m backend.evals.run_evals --limit 10   # quick smoke run
    python -m backend.evals.run_evals --top-k 3
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("run_evals")

# Output directory for eval results.
_RESULTS_DIR: Path = Path(__file__).parent / "results"

# Baseline thresholds — exit 1 if any metric falls below.
BASELINES: dict[str, float] = {
    "context_precision": 0.75,
    "context_recall": 0.70,
    "faithfulness": 0.85,
    "answer_relevancy": 0.80,
}


def _build_llm_judge():  # type: ignore[return]
    """Build the LLM judge wrapped for ragas (LangchainLLMWrapper)."""
    try:
        from backend.llm import get_llm  # type: ignore
        from ragas.llms import LangchainLLMWrapper  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "langchain-google-genai and ragas are required. "
            "Run: pip install langchain-google-genai ragas"
        ) from exc

    

    settings = get_settings()
    llm = ChatGroq(
        model="llama-3.3-70b-versatile",
        api_key=settings.groq_api_key,
        temperature=0.0,
    )
    return LangchainLLMWrapper(llm)


def _build_embeddings_wrapper():  # type: ignore[return]
    """Wrap the active embedding model for ragas (LangchainEmbeddingsWrapper)."""
    try:
        from ragas.embeddings import LangchainEmbeddingsWrapper  # type: ignore
    except ImportError as exc:
        raise ImportError("ragas is required.  Run: pip install ragas") from exc

    from backend.rag.embeddings import get_embeddings

    return LangchainEmbeddingsWrapper(get_embeddings())


def _save_results(
    scores: dict[str, float],
    passed: bool,
    timestamp: str,
) -> None:
    """Write scores to results/<timestamp>.json and results/latest.json."""
    _RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "timestamp": timestamp,
        "passed": passed,
        "scores": scores,
        "thresholds": BASELINES,
        "failures": [
            metric
            for metric, score in scores.items()
            if score < BASELINES.get(metric, 0.0)
        ],
    }

    archive_path = _RESULTS_DIR / f"{timestamp.replace(':', '-')}.json"
    latest_path = _RESULTS_DIR / "latest.json"

    for path in (archive_path, latest_path):
        with path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)

    logger.info("Results saved to %s", archive_path)
    logger.info("Latest results updated at %s", latest_path)


def _print_report(scores: dict[str, float]) -> bool:
    """Print a formatted results table. Returns True if all baselines are met."""
    print("\n" + "=" * 60)
    print("  KOBy RAG Eval Results")
    print("=" * 60)

    all_passed = True
    for metric, threshold in BASELINES.items():
        score = scores.get(metric, float("nan"))
        status = "✓" if score >= threshold else "✗"
        if score < threshold:
            all_passed = False
        print(f"  {status}  {metric:<25}  {score:.4f}  (threshold: {threshold:.2f})")

    print("=" * 60)
    if all_passed:
        print("  RESULT: PASSED — all metrics above baseline\n")
    else:
        print("  RESULT: FAILED — one or more metrics below baseline\n")

    return all_passed


def run_evals(
    top_k: int = 5,
    limit: int | None = None,
) -> tuple[dict[str, float], bool]:
    """Execute the full ragas eval pipeline.

    Returns (scores_dict, passed_bool) where passed is True iff every
    metric met its baseline threshold.
    """
    try:
        from ragas import evaluate  # type: ignore
        from ragas.metrics import (  # type: ignore
            AnswerRelevancy,
            ContextPrecision,
            ContextRecall,
            Faithfulness,
        )
    except ImportError as exc:
        raise ImportError(
            "ragas is required.  Run: pip install ragas"
        ) from exc

    from backend.evals.dataset import build_eval_dataset

    logger.info("Building eval dataset (top_k=%d, limit=%s) …", top_k, limit)
    dataset = build_eval_dataset(top_k=top_k, limit=limit)

    llm_judge = _build_llm_judge()
    embeddings_wrapper = _build_embeddings_wrapper()

    metrics = [
        ContextPrecision(llm=llm_judge),
        ContextRecall(llm=llm_judge),
        Faithfulness(llm=llm_judge),
        AnswerRelevancy(llm=llm_judge, embeddings=embeddings_wrapper),
    ]

    logger.info("Running ragas evaluate() with 4 metrics …")
    result = evaluate(dataset=dataset, metrics=metrics)

    scores: dict[str, float] = {
        "context_precision": float(result["context_precision"]),
        "context_recall": float(result["context_recall"]),
        "faithfulness": float(result["faithfulness"]),
        "answer_relevancy": float(result["answer_relevancy"]),
    }

    return scores, _print_report(scores)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns 0 if all metrics pass, 1 if any fall below threshold."""
    parser = argparse.ArgumentParser(
        description="Run ragas evals against the KOBy RAG pipeline."
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Number of chunks to retrieve per question (default: 5).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Evaluate only the first N QA pairs (default: all 75).",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Skip saving results to disk.",
    )
    args = parser.parse_args(argv)

    timestamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    logger.info("=== KOBy RAG Evals  [%s] ===", timestamp)

    try:
        scores, passed = run_evals(top_k=args.top_k, limit=args.limit)
    except Exception:
        logger.exception("Eval run failed with an unexpected error")
        return 1

    if not args.no_save:
        _save_results(scores, passed, timestamp)

    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
