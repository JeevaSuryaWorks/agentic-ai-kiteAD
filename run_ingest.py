from src.rag.chunker import build_chunks
from src.rag.vector_store import add_chunks, search

chunks = (
    build_chunks("data/prds", "prd")
    + build_chunks("data/user_stories", "story")
    + build_chunks("data/past_bugs", "bug")
)
add_chunks(chunks)
print(f"Stored {len(chunks)} chunks")

result = search("empty password still lets user in", n=2, where={"doc_type": "bug"})
for doc, dist, meta in zip(result["documents"][0], result["distances"][0], result["metadatas"][0]):
    print(f"distance={dist:.3f} | {meta['source']} | {doc[:60]}...")

story = search("user places an order", n=1, where={"doc_type": "story"})
print("Story match:", story["metadatas"][0][0]["source"])
