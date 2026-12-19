from src.rag.vector_store import search

# Distance kammi na romba similar. Idha test panni tune pannalam.
DUPLICATE_THRESHOLD = 0.6


def check_duplicate(bug_description, feature=None, threshold=DUPLICATE_THRESHOLD):
    where = {"doc_type": "bug"}
    if feature:
        where = {"$and": [{"doc_type": "bug"}, {"feature": feature}]}

    result = search(bug_description, n=1, where=where)

    if not result["documents"][0]:
        return {"is_duplicate": False, "matched_bug": None, "distance": None}

    distance = result["distances"][0][0]
    meta = result["metadatas"][0][0]

    return {
        "is_duplicate": distance < threshold,
        "matched_bug": meta["source"],
        "distance": round(distance, 3),
    }