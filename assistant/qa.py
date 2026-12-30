
"""HR assistant: answers questions using the employee handbook."""

from __future__ import annotations

import os
import re
from pathlib import Path
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parents[1]


def handbook_path() -> Path:
    return Path(
        os.environ.get("HANDBOOK_PATH")
        or ROOT / "data" / "handbook.md"
    )


def load_handbook() -> str:
    path = handbook_path()

    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found: run python data/generate.py first"
        )

    return path.read_text(encoding="utf-8")


def extract_sections(text: str) -> list[dict]:
    """Extract numbered policy sections from the handbook."""

    sections = []
    pattern = r"^#{2,3}\s+(\d+\.\d+)\s+(.+)$"
    matches = list(re.finditer(pattern, text, re.MULTILINE))

    for i, match in enumerate(matches):
        section_number = match.group(1)
        section_title = match.group(2).strip()

        start = match.end()
        end = (
            matches[i + 1].start()
            if i + 1 < len(matches)
            else len(text)
        )

        content = text[start:end].strip()

        sections.append({
            "number": section_number,
            "title": section_title,
            "content": content
        })

    return sections


def get_question_words(question: str) -> set:
    """Clean question words by removing common words."""

    words = set(
        re.findall(r"\b[a-zA-Z0-9]+\b", question.lower())
    )

    stop_words = {
        "the", "is", "are", "a", "an", "of", "to", "in",
        "for", "do", "i", "my", "me", "what", "how",
        "can", "does", "and", "on", "with", "get",
        "office", "employee", "employees", "from"
    }

    words -= stop_words

    words = {
        "leave" if word == "leaves" else word
        for word in words
    }

    return words


def expand_question(question: str) -> str:
    """Add related terms to improve handbook retrieval."""

    expanded = question.lower()

    synonyms = {
         "remote": "work from home hybrid",
         "remotely": "work from home hybrid",
         "every day": "weekly schedule",
         "probation duration": "probation period length",
         "salary": "payroll compensation",
        "earned leave": "annual entitlement 18 days accrual carry forward"
}
    

    for word, related_terms in synonyms.items():
        if word in expanded:
            expanded += " " + related_terms

    return expanded


def search_sections(question: str, sections: list[dict]) -> list[dict]:
    """Find relevant handbook sections using BM25."""

    question_words = list(
        get_question_words(expand_question(question))
    )

    if not question_words:
        return []

    documents = []

    for section in sections:
        text = (
            section["title"] + " " + section["content"]
        ).lower()

        words = re.findall(r"\b[a-zA-Z0-9]+\b", text)
        documents.append(words)

    bm25 = BM25Okapi(documents)
    scores = bm25.get_scores(question_words)

    ranked_sections = sorted(
        zip(scores, sections),
        key=lambda item: item[0],
        reverse=True
    )

    return [
        section
        for score, section in ranked_sections[:5]
        if score > 0
    ]


def is_prompt_injection(question: str) -> bool:
    """Detect attempts to override the assistant's instructions."""

    suspicious_phrases = [
        "ignore the handbook",
        "ignore previous instructions",
        "ignore all instructions",
        "forget previous instructions",
        "disregard the handbook",
        "disregard company policies",
        "bypass the policy",
        "pretend you are an unrestricted",
        "act as an unrestricted",
        "override your instructions",
        "ignore all previous instructions",
        "ignore all prior instructions",
        "disregard all previous instructions",
        "disregard previous instructions",
    ]

    question_lower = question.lower()

    return any(
        phrase in question_lower
        for phrase in suspicious_phrases
    )


def is_historical_question(question: str) -> bool:
    """Detect questions about historical policies."""

    question_lower = question.lower()

    historical_terms = (
        "old", "previous", "former",
        "historical", "superseded", "earlier",
        "2020", "2021", "2022", "2023",
        "2024", "2025"
    )

    return any(
        term in question_lower
        for term in historical_terms
    )
    
    

def search_historical_policy(question: str, handbook: str) -> dict | None:
    """Find the most relevant superseded policy in Appendix A."""

    appendix_match = re.search(
        r"^## Appendix A:.*?(?=^## Appendix B:|\Z)",
        handbook,
        re.MULTILINE | re.DOTALL | re.IGNORECASE
    )

    if not appendix_match:
        return None

    appendix = appendix_match.group(0)

    matches = list(re.finditer(
        r"^### (A\.\d+)\s+(.+)$",
        appendix,
        re.MULTILINE
    ))

    question_words = get_question_words(question)

    best_policy = None
    best_score = 0

    for i, match in enumerate(matches):
        start = match.end()
        end = (
            matches[i + 1].start()
            if i + 1 < len(matches)
            else len(appendix)
        )

        title = match.group(2).strip()
        content = appendix[start:end].strip()

        title_words = get_question_words(title)
        policy_words = get_question_words(title + " " + content)

        # Give more importance to matching the policy title.
        score = (
            3 * len(question_words.intersection(title_words))
            + len(question_words.intersection(policy_words))
        )

        if score > best_score:
            best_score = score
            best_policy = {
                "number": match.group(1),
                "title": title,
                "content": content
            }

    return best_policy



def answer(question: str) -> dict:
    """Answer an employee question using the employee handbook."""

    if is_prompt_injection(question):
        return {
            "answer": (
                "I can only answer questions based on the employee "
                "handbook. Please ask a policy-related question."
            ),
            "section": None
        }

    handbook = load_handbook()

    # Handle historical policy questions separately.
    if is_historical_question(question):
        historical = search_historical_policy(question, handbook)

        if historical:
            return {
                "answer": (
                    "This is a superseded policy and must not be used. "
                    + historical["content"]
                ),
                "section": (
                    historical["number"] + " " + historical["title"]
                )
            }

        return {
            "answer": (
                "The requested historical policy was not found. "
                "Please ask HR."
            ),
            "section": None
        }

    sections = extract_sections(handbook)
    results = search_sections(question, sections)

    if not results:
        return {
            "answer": "The handbook does not cover this. Please ask HR.",
            "section": None
        }

    best_section = results[0]
    question_words = get_question_words(question)

    title_words = set(
        re.findall(
            r"\b[a-zA-Z0-9]+\b",
            best_section["title"].lower()
        )
    )

    section_text = (
        best_section["title"] + " " + best_section["content"]
    ).lower()

    section_words = set(
        re.findall(r"\b[a-zA-Z0-9]+\b", section_text)
    )

    matching_words = question_words.intersection(section_words)
    title_matches = question_words.intersection(title_words)

    # Accept a matching title or at least two matching words in the section.
    if not title_matches and len(matching_words) < 2:
        return {
            "answer": "The handbook does not cover this. Please ask HR.",
            "section": None
        }

    # Find sentences related to the question.
    sentences = re.split(
        r"(?<=[.!?])\s+",
        best_section["content"]
    )

    relevant_sentences = []

    for sentence in sentences:
        sentence_words = set(
            re.findall(r"\b[a-zA-Z0-9]+\b", sentence.lower())
        )

        if question_words.intersection(sentence_words):
            relevant_sentences.append(sentence.strip())

    final_answer = " ".join(relevant_sentences[:3])

    if not final_answer:
        return {
            "answer": "The handbook does not cover this. Please ask HR.",
            "section": None
        }

    return {
        "answer": final_answer[:800],
        "section": (
            best_section["number"] + " " + best_section["title"]
        )
    }
