import re

SECRET = re.compile(
    r"(?i)(?:\b(?:api[_-]?key|password|client_secret|access_token|authorization)"
    r"\s*[:=]\s*\S+|(?:sk-|ghp_|github_pat_)[a-zA-Z0-9_-]{16,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)


def refuse_secrets(text: str) -> None:
    if SECRET.search(text):
        raise ValueError("Possible credential detected. Remove secrets before saving or sending.")
