"""Eval dataset builder.

Loads rag_eval_dataset.json (75 QA pairs), runs retrieve() against the
live Pinecone index per question, generates a candidate answer via the
configured LLM, and returns a ragas EvaluationDataset ready for run_evals.py.

Contexts are populated at eval runtime — not stored in the JSON file.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Path to the committed QA JSON file.
_DATASET_PATH: Path = Path(__file__).parent / "dataset" / "rag_eval_dataset.json"

# Max retrieved chunks per question for eval context.
_DEFAULT_TOP_K: int = 5


def _load_qa_pairs() -> list[dict[str, Any]]:
    """Load the committed QA pairs from JSON.

    Each item has keys: question, ground_truth, kb_source, section.
    """
    if not _DATASET_PATH.exists():
        raise FileNotFoundError(
            f"Eval dataset not found at {_DATASET_PATH}. "
            "Ensure rag_eval_dataset.json is committed to the repository."
        )

    with _DATASET_PATH.open(encoding="utf-8") as fh:
        data = json.load(fh)

    if not isinstance(data, list):
        raise ValueError("rag_eval_dataset.json must be a JSON array")

    required_keys = {"question", "ground_truth", "kb_source", "section"}
    for i, item in enumerate(data):
        missing = required_keys - set(item.keys())
        if missing:
            raise ValueError(
                f"Item {i} in rag_eval_dataset.json is missing keys: {missing}"
            )

    logger.info("Loaded %d QA pairs from %s", len(data), _DATASET_PATH)
    return data


def _generate_answer(question: str, contexts: list[str]) -> str:
    """Generate a candidate answer using the configured LLM with retrieved context.

    Single LLM call per question — only used during dataset construction.
    Returns "[no context retrieved]" when contexts is empty.
    """
    if not contexts:
        return "[no context retrieved]"

    try:
        from backend.llm import get_llm  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "langchain-google-genai is required for answer generation during evals."
        ) from exc

    

    settings = get_settings()
    llm = ChatGroq(
        model="llama-3.3-70b-versatile",
        api_key=settings.groq_api_key,
        temperature=0.0,
    )

    context_block = "\n\n---\n\n".join(contexts)
    prompt = (
        "You are a Kubernetes expert. Answer the question below using ONLY the "
        "provided context. Be concise and factual.\n\n"
        f"CONTEXT:\n{context_block}\n\n"
        f"QUESTION: {question}\n\n"
        "ANSWER:"
    )

    response = llm.invoke(prompt)
    return response.content.strip()


def build_eval_dataset(
    top_k: int = _DEFAULT_TOP_K,
    limit: int | None = None,
) -> Any:
    """Build a ragas EvaluationDataset from the committed QA pairs.

    For each QA pair: retrieves top_k chunks, generates a candidate answer,
    assembles into SingleTurnSample. Pass limit to cap the number of pairs
    for quick sanity checks.
    """
    try:
        from ragas import EvaluationDataset  # type: ignore
        from ragas.dataset_schema import SingleTurnSample  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "ragas is required.  Run: pip install ragas"
        ) from exc

    from backend.rag.pipeline import retrieve

    qa_pairs = _load_qa_pairs()
    if limit is not None:
        qa_pairs = qa_pairs[:limit]
        logger.info("Limiting eval dataset to %d items (limit=%d)", len(qa_pairs), limit)

    samples: list[SingleTurnSample] = []

    for i, item in enumerate(qa_pairs):
        question: str = item["question"]
        ground_truth: str = item["ground_truth"]

        logger.debug("Processing item %d/%d: %s", i + 1, len(qa_pairs), question[:60])

        chunks = retrieve(question, top_k=top_k)
        contexts = [c["content"] for c in chunks]
        answer = _generate_answer(question, contexts)

        sample = SingleTurnSample(
            user_input=question,
            response=answer,
            retrieved_contexts=contexts,
            reference=ground_truth,
        )
        samples.append(sample)

    logger.info(
        "Built EvaluationDataset with %d samples (top_k=%d)", len(samples), top_k
    )
    return EvaluationDataset(samples=samples)
