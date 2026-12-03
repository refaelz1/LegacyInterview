"""
LLM Configuration - Centralized LLM provider management
Supports both OpenAI and Groq with easy switching via environment variables
"""

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from threading import RLock
from typing import Optional
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

_API_KEY_LOCK = RLock()
_LLM_CREDENTIALS: ContextVar[tuple[str, Optional[str]] | None] = ContextVar(
    "llm_credentials", default=None
)


_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)
_PHONE = re.compile(
    r"(?<![\w\d])(?:"
    r"(?:\+972|00972)[ -]?(?:\(0\)[ -]?)?[1-9](?:[ -]?\d){7,8}"
    r"|0(?:5[0-9]|[2-4]|[8-9])(?:[ -]?\d){7}"
    r"|\+1[ -]?(?:\(\d{3}\)|\d{3})[ -]?\d{3}[ -]?\d{4}"
    r"|\(\d{3}\)[ -]?\d{3}[ -]?\d{4}"
    r"|\d{3}[- .]\d{3}[- .]\d{4}"
    r")(?!\d)"
)
_ID_LABEL = re.compile(
    r"(?i:(?:\b(?:israeli\s+)?(?:identity|id)\s*(?:number|no\.?|#)?\b|"
    r"תעודת\s+זהות|מספר\s+זהות|ת\s*[.\"׳״]?\s*ז\.?))"
    r"[ \t]*[:=#-]?[ \t]*[\"']?(\d{5,9})(?!\d)"
)
_NINE_DIGITS = re.compile(r"(?<![\w\d])\d{9}(?![\w\d])")
_NAME = re.compile(
    r"(?i:(?:\b(?:my name is|i am|i'm|student(?:'s)? name|full name|name)\b|"
    r"שמי[ \t]+(?:הוא|היא)|קוראים[ \t]+לי|שמי|השם שלי|שם התלמיד|שם מלא|אני))"
    r"[ \t]*[:=]?[ \t]*[\"']?"
    r"((?:(?:[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?)|[א-ת]{2,})"
    r"(?:[ \t]+(?:(?:[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?)|[א-ת]{2,})){0,1})"
)


def _valid_israeli_id(value: str) -> bool:
    total = 0
    for index, character in enumerate(value):
        product = int(character) * (1 if index % 2 == 0 else 2)
        total += product if product < 10 else product - 9
    return total % 10 == 0


def redact_student_text(text: str) -> str:
    """Best-effort removal of common personal identifiers from outbound text."""
    text = _EMAIL.sub("[REDACTED EMAIL]", text)
    text = _PHONE.sub("[REDACTED PHONE]", text)
    text = _ID_LABEL.sub(lambda match: match.group(0)[:match.start(1) - match.start()] + "[REDACTED ID]", text)
    text = _NINE_DIGITS.sub(
        lambda match: "[REDACTED ID]" if _valid_israeli_id(match.group()) else match.group(), text
    )
    return _NAME.sub(
        lambda match: match.group(0)[:match.start(1) - match.start()] + "[REDACTED NAME]", text
    )


def redact_student_content(content):
    """Redact strings within structured message content without mutating it."""
    if isinstance(content, str):
        return redact_student_text(content)
    if isinstance(content, list):
        return [redact_student_content(item) for item in content]
    if isinstance(content, dict):
        return {key: redact_student_content(value) for key, value in content.items()}
    if content is None or isinstance(content, (bool, int, float)):
        return content
    raise TypeError("Unsupported message content")


class LLMQuotaExceededError(RuntimeError):
    pass


def llm_quota_error_message(error: Exception) -> Optional[str]:
    body = getattr(error, "body", None)
    details = body.get("error", body) if isinstance(body, dict) else {}
    details = details if isinstance(details, dict) else {}
    codes = (getattr(error, "code", None), details.get("code"), details.get("type"))
    exhausted = {"insufficient_quota", "credit_balance_exhausted", "billing_hard_limit_reached"}
    if isinstance(error, LLMQuotaExceededError) or any(code in exhausted for code in codes if isinstance(code, str)) or any(
        marker in str(error).casefold() for marker in (
            "insufficient_quota", "credit_balance_exhausted", "you have no credits remaining",
            "exceeded your current quota",
        )
    ):
        return (
            "The AI provider's API credit balance is exhausted. Add API credits or use a key "
            "with available credit, then try again. A ChatGPT subscription does not include API credits."
        )
    return None


def raise_if_quota_exhausted(error: Exception) -> None:
    message = llm_quota_error_message(error)
    if message:
        raise LLMQuotaExceededError(message) from None


@contextmanager
def llm_api_key_context(api_key: Optional[str] = None, provider: Optional[str] = None):
    """Make an API key available to LLM construction without exposing it in env."""
    provider = (provider or os.getenv("LLM_PROVIDER", "openai")).lower()
    env_vars = ("OPENAI_API_KEY", "GROQ_API_KEY")

    with _API_KEY_LOCK:
        previous_values = {name: os.environ.pop(name, None) for name in env_vars}
        env_var = "GROQ_API_KEY" if provider == "groq" else "OPENAI_API_KEY"
        selected_key = (api_key or previous_values[env_var] or "").strip() or None
        context_token = _LLM_CREDENTIALS.set((provider, selected_key))
        try:
            yield
        finally:
            _LLM_CREDENTIALS.reset(context_token)
            for name, value in previous_values.items():
                if value is not None:
                    os.environ[name] = value


@contextmanager
def without_llm_credentials():
    """Hide provider credentials while running untrusted challenge code."""
    env_vars = ("OPENAI_API_KEY", "GROQ_API_KEY")
    with _API_KEY_LOCK:
        previous_values = {name: os.environ.pop(name, None) for name in env_vars}
        context_token = _LLM_CREDENTIALS.set(None)
        try:
            yield
        finally:
            _LLM_CREDENTIALS.reset(context_token)
            for name, value in previous_values.items():
                if value is not None:
                    os.environ[name] = value


def get_llm(
    temperature: float = 0.3,
    request_timeout: int = 60,
    max_tokens: Optional[int] = None,
    model: Optional[str] = None
):
    """
    Get configured LLM based on environment variable.
    
    Environment Variables:
        LLM_PROVIDER: "openai" (default) or "groq"
        OPENAI_API_KEY: Required if using OpenAI
        GROQ_API_KEY: Required if using Groq
        LLM_MODEL: Override default model (optional)
    
    Args:
        temperature: Model temperature (0-1)
        request_timeout: Request timeout in seconds
        max_tokens: Maximum tokens (None = no limit)
        model: Override model selection (optional)
    
    Returns:
        Configured LLM instance (ChatOpenAI or ChatGroq)
    """
    credentials = _LLM_CREDENTIALS.get()
    provider = credentials[0] if credentials else os.getenv("LLM_PROVIDER", "openai").lower()
    api_key = credentials[1] if credentials else None
    
    if provider == "groq":
        return _get_groq_llm(temperature, request_timeout, max_tokens, model, api_key)
    else:  # Default to OpenAI
        return _get_openai_llm(temperature, request_timeout, max_tokens, model, api_key)


def _get_openai_llm(temperature, request_timeout, max_tokens, model, api_key=None):
    """Configure OpenAI LLM"""
    from langchain_openai import ChatOpenAI
    
    # Default model: gpt-4o (best for code)
    default_model = os.getenv("LLM_MODEL", "gpt-4o")
    selected_model = model or default_model
    
    kwargs = {
        "model": selected_model,
        "temperature": temperature,
        "request_timeout": request_timeout,
        "api_key": api_key or os.getenv("OPENAI_API_KEY"),
    }
    
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    
    return ChatOpenAI(**kwargs)


def _get_groq_llm(temperature, request_timeout, max_tokens, model, api_key=None):
    """Configure Groq LLM (free!)"""
    from langchain_groq import ChatGroq
    
    # Default model: llama-3.3-70b (best for code, free) - updated Dec 2024
    # Note: llama-3.1-70b-versatile was decommissioned
    default_model = os.getenv("LLM_MODEL", "llama-3.3-70b-versatile")
    selected_model = model or default_model
    
    kwargs = {
        "model": selected_model,
        "temperature": temperature,
        "timeout": request_timeout,
        "groq_api_key": api_key or os.getenv("GROQ_API_KEY"),
    }
    
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    
    return ChatGroq(**kwargs)


def get_provider_name() -> str:
    """Get current LLM provider name"""
    provider = os.getenv("LLM_PROVIDER", "openai").lower()
    return "Groq (Free)" if provider == "groq" else "OpenAI"


def validate_api_key(api_key: str, provider: Optional[str] = None) -> tuple[bool, str]:
    """
    Validate API key by making a test call.
    
    Args:
        api_key: The API key to validate
        provider: "openai" or "groq" (defaults to LLM_PROVIDER env var)
    
    Returns:
        (is_valid, message)
    """
    if not api_key or not api_key.strip():
        return False, "❌ API key cannot be empty"
    
    api_key = api_key.strip()
    provider = provider or os.getenv("LLM_PROVIDER", "openai").lower()
    try:
        with llm_api_key_context(api_key, provider):
            llm = get_llm(temperature=0, request_timeout=5, max_tokens=5)
            llm.invoke("Hi")
        return True, f"✅ {get_provider_name()} API key is valid!"
        
    except Exception as e:
        error_msg = str(e).lower()
        if "auth" in error_msg or "key" in error_msg or "401" in error_msg:
            return False, f"❌ Invalid API key for {get_provider_name()}"
        elif "quota" in error_msg or "limit" in error_msg:
            return False, f"⚠️ API key valid but quota/rate limit exceeded"
        else:
            return False, f"❌ Error: {str(e)[:100]}"
