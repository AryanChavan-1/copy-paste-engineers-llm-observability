"""Real-world dataset loader for Customer Support AI (Track 4).

Loads:
  1. Hugging Face `MakTek/Customer_support_faqs_dataset` (200 real Q&A rows)
     from `demo/demo/data/customer_support_faqs.json`
  2. Optional Kaggle `shiyalkishan01/indian-e-commerce-sales-and-customer-analytics`
     — drop any CSV from that dataset into `demo/demo/data/*.csv` and it is
     auto-loaded into the RAG knowledge base, traffic simulator, and dataset stats.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"
HF_FAQ_PATH = DATA_DIR / "customer_support_faqs.json"

CORE_KNOWLEDGE_BASE: list[dict[str, str]] = [
    {
        "id": "refund-policy",
        "title": "Refund Policy",
        "content": (
            "Customers can request a refund within 30 days of purchase. "
            "Refund requests must include the order ID. Approved refunds "
            "are returned to the original payment method within 5-7 business days."
        ),
        "source": "core_policy",
    },
    {
        "id": "billing-sla",
        "title": "Billing Support SLA",
        "content": (
            "Billing queries receive an initial response within 24 business "
            "hours. Duplicate charges and failed payments are treated as "
            "high-priority billing incidents."
        ),
        "source": "core_policy",
    },
    {
        "id": "pricing-tiers",
        "title": "Pricing Tiers",
        "content": (
            "Basic costs $19 per month and includes 1 user. Pro costs "
            "$49 per month and includes 5 users. Enterprise pricing is "
            "custom and includes dedicated support."
        ),
        "source": "core_policy",
    },
    {
        "id": "ticket-escalation",
        "title": "Ticket Escalation",
        "content": (
            "Customers can request escalation when an issue remains "
            "unresolved after the initial support response. Critical "
            "account access and payment issues should be marked urgent."
        ),
        "source": "core_policy",
    },
]


def load_hf_faqs() -> list[dict[str, str]]:
    """Load real customer support FAQs from Hugging Face MakTek dataset."""
    if not HF_FAQ_PATH.exists():
        return []
    try:
        raw = json.loads(HF_FAQ_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []

    docs: list[dict[str, str]] = []
    for idx, row in enumerate(raw):
        q = str(row.get("question", "")).strip()
        a = str(row.get("answer", "")).strip()
        if not q or not a:
            continue
        docs.append(
            {
                "id": f"hf-faq-{idx + 1:03d}",
                "title": q,
                "content": a,
                "source": "hf_maktek_faqs",
            }
        )
    return docs


def load_kaggle_ecommerce(max_rows: int = 250) -> list[dict[str, Any]]:
    """Auto-load rows from any Kaggle CSV placed in demo/demo/data/*.csv."""
    if not DATA_DIR.exists():
        return []
    csv_files = sorted(DATA_DIR.glob("*.csv"))
    if not csv_files:
        return []

    records: list[dict[str, Any]] = []
    for csv_path in csv_files:
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                for idx, row in enumerate(reader):
                    if len(records) >= max_rows:
                        break
                    clean = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                    summary = ", ".join(f"{k}: {v}" for k, v in list(clean.items())[:8] if v)
                    if summary:
                        records.append(
                            {
                                "id": f"kaggle-ecom-{idx + 1:03d}",
                                "title": f"Indian E-Commerce Record {idx + 1}",
                                "content": summary,
                                "source": "kaggle_indian_ecommerce",
                                "raw": clean,
                            }
                        )
        except Exception:
            continue
    return records


def load_knowledge_base() -> tuple[list[dict[str, str]], dict[str, int]]:
    """Build unified RAG knowledge base combining core policies + real datasets."""
    hf_docs = load_hf_faqs()
    kaggle_records = load_kaggle_ecommerce()
    kaggle_docs = [
        {k: v for k, v in rec.items() if k != "raw"}
        for rec in kaggle_records
    ]

    kb = [*CORE_KNOWLEDGE_BASE, *hf_docs, *kaggle_docs]
    stats = {
        "core_policies": len(CORE_KNOWLEDGE_BASE),
        "hf_maktek_faqs": len(hf_docs),
        "kaggle_indian_ecommerce": len(kaggle_docs),
        "total_documents": len(kb),
    }
    return kb, stats


def load_traffic_questions() -> list[str]:
    """Return real customer questions from Hugging Face FAQs (+ core fallback)."""
    questions = [doc["title"] for doc in load_hf_faqs() if doc["title"]]
    if not questions:
        questions = [
            "Can I get a refund for my recent purchase?",
            "How long does a billing issue take to resolve?",
            "What is included in the Pro pricing plan?",
            "I need help escalating my support ticket.",
        ]
    return questions
