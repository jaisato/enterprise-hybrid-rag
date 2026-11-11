"""Fetch only pinned official PDFs; local copies are never committed or redistributed."""

import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
import pypdfium2

manifest = json.loads(Path("/manifest.json").read_text())
directory = Path("/corpus")
allowed_hosts = {"www.telefonica.com", "www.repsol.com"}
with httpx2.Client(timeout=60, trust_env=False, follow_redirects=False) as client:
    for doc in manifest["documents"]:
        path = directory / doc["file"]
        if path.name != doc["file"] or path.is_symlink():
            raise ValueError("Corpus filenames must be plain files, not links")
        if not path.exists():
            if "derived_from" in doc:
                source = next(d for d in manifest["documents"] if d["id"] == doc["derived_from"])
                with pypdfium2.PdfDocument(directory / source["file"]) as pdf:
                    image = pdf[0].render(scale=2).to_pil()
                    image.save(
                        path,
                        format="PDF",
                        resolution=144.0,
                        creationDate=time.gmtime(0),
                        modDate=time.gmtime(0),
                        title="Controlled OCR fixture",
                        author="Enterprise RAG validation",
                    )
            else:
                url = doc["url"]
                for _attempt in range(4):
                    parsed = urlsplit(url)
                    if parsed.scheme != "https" or parsed.hostname not in allowed_hosts:
                        raise ValueError("Only reviewed official HTTPS sources are allowed")
                    with client.stream("GET", url) as response:
                        if response.is_redirect:
                            url = str(response.url.join(response.headers["location"]))
                            continue
                        response.raise_for_status()
                        content = bytearray()
                        for part in response.iter_bytes(chunk_size=65536):
                            content.extend(part)
                            if len(content) > doc["bytes"]:
                                raise ValueError(
                                    "Public PDF changed size; review a new corpus version"
                                )
                    break
                else:
                    raise ValueError("Too many source redirects")
                if hashlib.sha256(content).hexdigest() != doc["sha256"]:
                    raise ValueError("Public PDF changed; review a new corpus version")
                with path.open("xb") as output:
                    output.write(content)
        content = path.read_bytes()
        if len(content) != doc["bytes"] or hashlib.sha256(content).hexdigest() != doc["sha256"]:
            raise ValueError("Corpus digest mismatch")
        print(doc["id"], "verified", flush=True)
