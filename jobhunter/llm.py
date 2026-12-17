"""
Accès gratuit aux LLM, avec repli automatique.

Ordre : Groq (modèle principal) → Groq (modèle de secours, quota séparé) → Gemini → Claude.
Seules les clés présentes sont utilisées. Groq et Gemini ont un niveau gratuit sans carte.
"""

from __future__ import annotations

import json
import re
import time

import requests

from .config import env

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMError(RuntimeError):
    pass


def _providers() -> list[tuple[str, str]]:
    chain: list[tuple[str, str]] = []
    if env("GROQ_API_KEY"):
        chain.append(("groq", env("GROQ_MODEL", "openai/gpt-oss-120b")))
        chain.append(("groq", env("GROQ_FALLBACK_MODEL", "llama-3.3-70b-versatile")))
    if env("GEMINI_API_KEY"):
        chain.append(("gemini", env("GEMINI_MODEL", "gemini-2.5-flash")))
    if env("ANTHROPIC_API_KEY"):
        chain.append(("anthropic", env("ANTHROPIC_MODEL", "claude-haiku-4-5")))
    return chain


def available() -> bool:
    return bool(_providers())


def complete(prompt: str, system: str = "", max_tokens: int = 1500, temperature: float = 0.3) -> str:
    chain = _providers()
    if not chain:
        raise LLMError("Aucune clé d'IA : définir GROQ_API_KEY (gratuit) ou GEMINI_API_KEY (gratuit).")
    errors = []
    for name, model in chain:
        try:
            if name == "groq":
                return _groq(model, prompt, system, max_tokens, temperature)
            if name == "gemini":
                return _gemini(model, prompt, system, max_tokens, temperature)
            return _anthropic(model, prompt, system, max_tokens, temperature)
        except Exception as exc:  # on passe au fournisseur suivant
            errors.append(f"{name}/{model}: {exc}")
    raise LLMError(" | ".join(errors))


def complete_json(prompt: str, system: str = "", max_tokens: int = 1500) -> dict | list:
    """Demande une réponse JSON et la parse, avec une seconde tentative si besoin."""
    system = (system + "\nRéponds uniquement avec du JSON valide, sans texte autour.").strip()
    text = complete(prompt, system, max_tokens, temperature=0.1)
    try:
        return parse_json(text)
    except ValueError:
        text = complete(prompt + "\n\nTa réponse précédente n'était pas du JSON valide. "
                        "Renvoie UNIQUEMENT le JSON.", system, max_tokens, temperature=0.0)
        return parse_json(text)


def parse_json(text: str) -> dict | list:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass
    raise ValueError(f"JSON illisible : {text[:200]}")


def _groq(model, prompt, system, max_tokens, temperature, retries=4) -> str:
    messages = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}
    ]
    body = {"model": model, "messages": messages, "max_completion_tokens": max_tokens,
            "temperature": temperature}
    if model.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"
        body["include_reasoning"] = False
    headers = {"Authorization": f"Bearer {env('GROQ_API_KEY')}"}
    for attempt in range(retries):
        r = requests.post(GROQ_URL, json=body, headers=headers, timeout=120)
        if r.status_code == 429:
            wait = float(r.headers.get("retry-after", 0) or 0) or 8 * (attempt + 1)
            if wait > 120:  # quota journalier épuisé : inutile d'attendre
                raise LLMError("quota journalier Groq atteint")
            time.sleep(wait)
            continue
        if r.status_code == 400 and "include_reasoning" in body:
            body.pop("include_reasoning", None)
            body.pop("reasoning_effort", None)
            continue
        r.raise_for_status()
        return (r.json()["choices"][0]["message"].get("content") or "").strip()
    raise LLMError("limite de débit Groq")


def _gemini(model, prompt, system, max_tokens, temperature, retries=3) -> str:
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    for attempt in range(retries):
        r = requests.post(GEMINI_URL.format(model=model), json=body, timeout=120,
                          headers={"x-goog-api-key": env("GEMINI_API_KEY")})
        if r.status_code == 429:
            time.sleep(15 * (attempt + 1))
            continue
        r.raise_for_status()
        parts = r.json()["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip()
    raise LLMError("limite de débit Gemini")


def _anthropic(model, prompt, system, max_tokens, temperature) -> str:
    body = {"model": model, "max_tokens": max_tokens, "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}]}
    if system:
        body["system"] = system
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": env("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"},
        json=body,
        timeout=120,
    )
    r.raise_for_status()
    return r.json()["content"][0]["text"].strip()
