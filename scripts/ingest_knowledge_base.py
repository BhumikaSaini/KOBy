from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ingest_knowledge_base")

# Constants
BATCH_SIZE: int = 100          # vectors per Pinecone upsert batch
SECTION_HEADER_LEVEL: str = "##"  # MarkdownHeaderTextSplitter split level


def _derive_issue_name(filename: str) -> str:
    """Convert a snake_case filename stem into a human-readable issue name.

    E.g. "crashloopbackoff" → "CrashLoopBackOff", "dns_coredns_failure" → "DNS/CoreDNS Failure"
    """
    # Special-case known compound words
    known_map: dict[str, str] = {
        "crashloopbackoff": "CrashLoopBackOff",
        "imagepullbackoff": "ImagePullBackOff",
        "oomkilled": "OOMKilled",
        "pvc_binding_failure": "PVC Binding Failure",
        "pv_reclaim": "PV Reclaim",
        "networkpolicy_blocking": "NetworkPolicy Blocking",
        "dns_coredns_failure": "DNS/CoreDNS Failure",
        "node_notready": "Node NotReady",
        "rbac_denied": "RBAC Denied",
        "tls_certificate_expiry": "TLS Certificate Expiry",
        "etcd_disk_pressure": "etcd Disk Pressure",
        "hpa_not_scaling": "HPA Not Scaling",
        "ingress_misconfiguration": "Ingress Misconfiguration",
        "configmap_secret_mount_failure": "ConfigMap/Secret Mount Failure",
        "liveness_probe_loop": "Liveness Probe Loop",
        "resourcequota_exceeded": "ResourceQuota Exceeded",
        "namespace_stuck_terminating": "Namespace Stuck Terminating",
        "daemonset_not_scheduled": "DaemonSet Not Scheduled",
        "statefulset_stalling": "StatefulSet Stalling",
        "cronjob_failure": "CronJob Failure",
        "api_server_unreachable": "API Server Unreachable",
        "webhook_admission_blocking": "Webhook Admission Blocking",
        "service_not_routing": "Service Not Routing",
        "pending_insufficient_resources": "Pending (Insufficient Resources)",
        "pending_node_selector_taints": "Pending (Node Selector/Taints)",
    }
    stem_lower = filename.lower()
    if stem_lower in known_map:
        return known_map[stem_lower]
    return filename.replace("_", " ").title()


def load_and_chunk_markdown(
    kb_path: Path,
) -> list[dict[str, Any]]:
    """Read all markdown files and split on ## headings into chunks.

    Each chunk carries metadata: source_file, section, issue_name.
    """
    from langchain_text_splitters import MarkdownHeaderTextSplitter  # type: ignore

    if not kb_path.exists():
        raise FileNotFoundError(f"Knowledge base directory not found: {kb_path}")

    md_files = sorted(kb_path.glob("*.md"))
    if not md_files:
        raise RuntimeError(f"No .md files found in {kb_path}")

    logger.info("Found %d markdown files in %s", len(md_files), kb_path)

    splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("##", "section")],
        strip_headers=False,
    )

    chunks: list[dict[str, Any]] = []

    for md_file in md_files:
        issue_name = _derive_issue_name(md_file.stem)
        source_file = md_file.name
        raw_text = md_file.read_text(encoding="utf-8")

        try:
            docs = splitter.split_text(raw_text)
        except Exception:
            logger.exception("Failed to split %s — skipping", md_file.name)
            continue

        for doc in docs:
            section = doc.metadata.get("section", "Overview").strip()
            chunk_text = doc.page_content.strip()
            if not chunk_text:
                continue
            chunks.append(
                {
                    "text": chunk_text,
                    "metadata": {
                        "source_file": source_file,
                        "section": section,
                        "issue_name": issue_name,
                    },
                }
            )

    logger.info("Produced %d chunks from %d files", len(chunks), len(md_files))
    return chunks


def embed_and_upsert(
    chunks: list[dict[str, Any]],
    batch_size: int = BATCH_SIZE,
    dry_run: bool = False,
) -> int:
    """Embed chunks and upsert to Pinecone in batches.

    Returns total vectors upserted (0 when dry_run=True).
    """
    from langchain_pinecone import PineconeVectorStore  # type: ignore
    from pinecone import Pinecone  # type: ignore

    from backend.config.settings import get_settings
    from backend.rag.embeddings import get_embeddings

    settings = get_settings()
    embeddings = get_embeddings()

    texts = [c["text"] for c in chunks]
    metadatas = [c["metadata"] for c in chunks]

    if dry_run:
        logger.info("DRY RUN — embedding %d chunks (no Pinecone upsert)", len(texts))
        _ = embeddings.embed_documents(texts[:1])  # smoke test only
        logger.info("Embedding model OK")
        return 0

    logger.info(
        "Connecting to Pinecone index '%s' namespace '%s'",
        settings.pinecone_index_name,
        settings.pinecone_namespace,
    )
    pc = Pinecone(api_key=settings.pinecone_api_key)

    total_upserted: int = 0

    for batch_start in range(0, len(texts), batch_size):
        batch_texts = texts[batch_start : batch_start + batch_size]
        batch_meta = metadatas[batch_start : batch_start + batch_size]

        logger.info(
            "Upserting batch %d–%d of %d",
            batch_start + 1,
            batch_start + len(batch_texts),
            len(texts),
        )

        try:
            PineconeVectorStore.from_texts(
                texts=batch_texts,
                embedding=embeddings,
                metadatas=batch_meta,
                index_name=settings.pinecone_index_name,
                namespace=settings.pinecone_namespace,
            )
            total_upserted += len(batch_texts)
        except Exception:
            logger.exception(
                "Batch upsert failed (batch_start=%d) — aborting", batch_start
            )
            raise

        # Brief pause to respect Pinecone free-tier rate limits.
        time.sleep(0.5)

    logger.info("Ingestion complete. %d vectors upserted.", total_upserted)
    return total_upserted


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns 0 on success, 1 on error."""
    from backend.config.settings import get_settings

    parser = argparse.ArgumentParser(
        description="Ingest KOBy knowledge base into Pinecone."
    )
    parser.add_argument(
        "--kb-path",
        type=Path,
        default=None,
        help="Path to knowledge_base/ directory. Defaults to KNOWLEDGE_BASE_PATH env var.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=BATCH_SIZE,
        help=f"Vectors per Pinecone upsert batch (default: {BATCH_SIZE}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Embed but skip Pinecone upsert. Useful for testing embedding connectivity.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    kb_path = args.kb_path or Path(settings.knowledge_base_path)

    logger.info("=== KOBy knowledge base ingestion ===")
    logger.info("KB path      : %s", kb_path)
    logger.info("Batch size   : %d", args.batch_size)
    logger.info(
        "Embeddings   : %s",
        "local (all-MiniLM-L6-v2)" if settings.local_embeddings else "Google text-embedding-004",
    )
    logger.info("Dry run      : %s", args.dry_run)

    try:
        chunks = load_and_chunk_markdown(kb_path)
        upserted = embed_and_upsert(chunks, batch_size=args.batch_size, dry_run=args.dry_run)
    except Exception:
        logger.exception("Ingestion failed")
        return 1

    if not args.dry_run:
        logger.info("✓ Successfully upserted %d vectors to Pinecone.", upserted)
    else:
        logger.info("✓ Dry run complete — no vectors written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
