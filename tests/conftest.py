import os

# Never load a developer's real .env during tests -- keep behavior deterministic in CI.
os.environ.setdefault("LLM_API_KEY", "test-key")
