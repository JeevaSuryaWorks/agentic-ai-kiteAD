import tempfile
import unittest
from pathlib import Path

from src.rag.store import SQLiteRAGStore, chunk_text


class RAGStoreTests(unittest.TestCase):
    def test_indexes_chunks_retrieves_with_metadata_and_finds_duplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SQLiteRAGStore(Path(directory) / "knowledge.sqlite3")
            source = (
                "The checkout page returns HTTP 500 when a required phone field is empty. "
                "Expected behavior is inline validation that prevents submission."
            )
            count = store.index_text(
                "bug-1",
                source,
                {"kind": "bug_report", "feature": "checkout", "status": "verified"},
                chunk_size=80,
                overlap=10,
            )

            results = store.retrieve(
                "checkout required phone HTTP 500",
                filters={"kind": "bug_report", "feature": "checkout"},
            )
            duplicate = store.find_duplicate(
                "Checkout returns HTTP 500",
                "Required phone field empty",
                threshold=0.3,
                filters={"kind": "bug_report"},
            )

            self.assertGreater(count, 1)
            self.assertTrue(results)
            self.assertEqual(results[0].metadata["feature"], "checkout")
            self.assertIsNotNone(duplicate)
            self.assertEqual(duplicate.document_id, "bug-1#chunk-0")

    def test_reindex_removes_old_chunks_and_invalid_metadata_filters_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SQLiteRAGStore(Path(directory) / "knowledge.sqlite3")
            store.index_text("doc", "old information " * 40, {"feature": "old"}, chunk_size=40, overlap=5)

            store.index_text("doc", "new information", {"feature": "new"})

            results = store.retrieve("new information")
            self.assertEqual(len(results), 1)
            with self.assertRaises(ValueError):
                store.retrieve("new", filters={"unknown": "value"})

    def test_chunking_handles_long_tokens_and_rejects_bad_overlap(self):
        chunks = chunk_text("x" * 500, chunk_size=50, overlap=40)

        self.assertTrue(chunks)
        self.assertTrue(all(chunks))
        with self.assertRaises(ValueError):
            chunk_text("text", chunk_size=10, overlap=10)


if __name__ == "__main__":
    unittest.main()
