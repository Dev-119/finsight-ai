from contextvars import ContextVar, Token

_embedding_prompt_tokens: ContextVar[int] = ContextVar("embedding_prompt_tokens", default=0)


def begin_embedding_usage() -> Token[int]:
    return _embedding_prompt_tokens.set(0)


def record_embedding_usage(prompt_tokens: int) -> None:
    _embedding_prompt_tokens.set(_embedding_prompt_tokens.get() + prompt_tokens)


def get_embedding_usage() -> int:
    return _embedding_prompt_tokens.get()


def end_embedding_usage(token: Token[int]) -> None:
    _embedding_prompt_tokens.reset(token)
