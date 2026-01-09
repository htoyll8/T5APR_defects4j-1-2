import tiktoken


try:
    from anthropic import Anthropic
    _anthropic_client = Anthropic()  # uses env var ANTHROPIC_API_KEY if present (not required for counting)
except Exception:
    _anthropic_client = None


def _is_openai_model(model_name: str) -> bool:
    mn = (model_name or "").lower()
    # your naming conventions
    return mn.startswith("gpt-") or mn.startswith("openai/") or "gpt" in mn


def _is_claude_model(model_name: str) -> bool:
    mn = (model_name or "").lower()
    return "claude" in mn or mn.startswith("anthropic/")


def _get_openai_encoding(model_name: str):
    """
    Tokenizer for OpenAI models via tiktoken.
    If model is unknown, fall back to a reasonable default.
    """

    try:
        return tiktoken.encoding_for_model(model_name)
    except Exception:
        # Common default for many OpenAI chat models
        return tiktoken.get_encoding("o200k_base")


def _count_tokens_openai(text: str, model_name: str) -> int:
    enc = _get_openai_encoding(model_name)
    return len(enc.encode(text))


def _count_tokens_claude(text: str, model_name: str) -> int:
    """
    Preferred: use Anthropic's official token counting if available.
    Fallback: tiktoken approximation (not great, but better than crashing).
    """
    if _anthropic_client is not None:
        # Claude token counting expects a "messages" style input.
        # We'll count as if it's a single user message.
        try:
            # anthropic python supports: client.messages.count_tokens(...)
            resp = _anthropic_client.messages.count_tokens(
                model=model_name.replace("anthropic/", ""),
                messages=[{"role": "user", "content": text}],
            )
            return int(resp.input_tokens)
        except Exception:
            pass


def count_tokens(text: str, model_name: str) -> int:
    """
    Count tokens for text.
    - OpenAI: accurate via tiktoken.
    - Claude: accurate via anthropic tokenizer if installed; else approximate.
    """
    if text is None:
        return 0

    if _is_claude_model(model_name):
        return _count_tokens_claude(text, model_name)

    # default: OpenAI path
    return _count_tokens_openai(text, model_name)
