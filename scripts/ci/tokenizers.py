"""Seed offline tokenizer tests from the hash-checked npm distribution."""

import hashlib
import json
import os
from pathlib import Path
import sys

# Match the vocabulary bytes and cache keys expected by tiktoken_ext.openai_public.
EXPECTED = {
    "cl100k_base": "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
    "o200k_base": "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
}


def main():
    cache = Path(os.environ["TIKTOKEN_CACHE_DIR"])
    cache.mkdir(parents=True, exist_ok=True)
    for name, digest in EXPECTED.items():
        source = Path(sys.argv[1]) / "encoders" / f"{name}.json"
        ranks = json.loads(source.read_text())["bpe_ranks"].split()
        data = "".join(f"{token} {index}\n" for index, token in enumerate(ranks[2:])).encode()
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"Unexpected {name} vocabulary")
        url = f"https://openaipublic.blob.core.windows.net/encodings/{name}.tiktoken"
        (cache / hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest()).write_bytes(data)
        (cache / f"{name}.tiktoken").write_bytes(data)


if __name__ == "__main__":
    main()
