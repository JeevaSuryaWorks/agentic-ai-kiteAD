from pathlib import Path
import re


def parse_doc(path):
    """File-oda header (--- ... ---) la irundhu metadata, appram body return pannum."""
    text = Path(path).read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---"):
        _, header, body = text.split("---", 2)
        for line in header.strip().splitlines():
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return meta, body.strip()


def chunk_text(body, max_chars=500):
    """Paragraphs-ah serthu, max_chars kulla irukkura chunks-ah udaikkum."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    chunks, current = [], ""
    for p in paras:
        if len(current) + len(p) <= max_chars:
            current += ("\n\n" if current else "") + p
        else:
            if current:
                chunks.append(current)
            current = p
    if current:
        chunks.append(current)
    return chunks


def build_chunks(folder, doc_type):
    """Folder-la ulla ella .md files-um chunks + metadata-va maathum."""
    result = []
    for path in Path(folder).glob("*.md"):
        meta, body = parse_doc(path)
        for i, text in enumerate(chunk_text(body)):
            result.append({
                "id": f"{path.stem}_{i}",
                "text": text,
                "metadata": {
                    "feature": meta.get("feature", "unknown"),
                    "page_url": meta.get("page_url", "unknown"),
                    "severity": meta.get("severity", "none"),
                    "status": meta.get("status", "none"),
                    "doc_type": doc_type,
                    "source": path.name,
                },
            })
    return result