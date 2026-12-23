import json
import re
from pathlib import Path

import chromadb
from llama_index.core import StorageContext, VectorStoreIndex
from llama_index.core.schema import TextNode
from llama_index.embeddings.ollama import OllamaEmbedding
from llama_index.vector_stores.chroma import ChromaVectorStore


def main() -> None:
    topic = input("Topic à indexer : ").strip()

    if not topic:
        raise SystemExit("Le topic ne peut pas être vide.")

    filename_topic = topic.replace(" ", "_")
    collection_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", topic)
    collection_name = f"{collection_name.strip('_').lower()}_articles"

    input_file = Path("data") / f"{filename_topic}_chunks.json"
    if not input_file.exists():
        raise SystemExit(f"Fichier introuvable : {input_file}")

    chunks = json.loads(input_file.read_text(encoding="utf-8"))
    if not chunks:
        raise SystemExit("Le fichier ne contient aucun passage.")

    # Chaque passage conserve son titre, son URL et son identifiant.
    nodes = []
    for chunk in chunks:
        text = chunk.get("text", "").strip()
        title = chunk.get("title", "").strip()
        url = chunk.get("url", "").strip()
        chunk_id = chunk.get("id", "").strip()

        if not all([text, title, url, chunk_id]):
            print(f"Passage ignoré : données manquantes (ID : {chunk_id or 'absent'}).")
            continue

        nodes.append(
            TextNode(
                id_=chunk_id,
                text=text,
                metadata={
                    "title": title,
                    "url": url,
                    "chunk_index": int(chunk.get("chunk_index", 0)),
                },
            )
        )

    if not nodes:
        raise SystemExit("Aucun passage valide à indexer.")

    # Base Chroma persistante sur le disque.
    client = chromadb.PersistentClient(path="data/chroma")
    collection = client.get_or_create_collection(name=collection_name)

    # Évite les doublons et ne supprime aucune donnée existante.
    existing_count = collection.count()
    if existing_count > 0:
        raise SystemExit(
            f"La collection '{collection_name}' contient déjà "
            f"{existing_count} passages. Aucune donnée n'a été modifiée."
        )

    # Ollama calcule les embeddings localement.
    embedding_model = OllamaEmbedding(
        model_name="nomic-embed-text",
        base_url="http://localhost:11434",
    )
    vector_store = ChromaVectorStore(chroma_collection=collection)
    storage_context = StorageContext.from_defaults(
        vector_store=vector_store,
    )

    # Indexe les passages et leurs embeddings dans ChromaDB.
    index = VectorStoreIndex(
        nodes=nodes,
        storage_context=storage_context,
        embed_model=embedding_model,
        show_progress=True,
    )

    stored_count = collection.count()
    print(f"\nPassages fournis : {len(nodes)}")
    print(f"Passages réellement enregistrés dans ChromaDB : {stored_count}")
    print(f"Collection : {collection_name}")

    if stored_count == 0:
        raise SystemExit("Aucun passage n'a été enregistré dans ChromaDB.")

    # Inspecter un passage stocké et ses métadonnées.
    sample = collection.get(
        limit=1,
        include=["documents", "metadatas", "embeddings"],
    )

    if sample["ids"]:
        print("\nExemple stocké :")
        print("ID :", sample["ids"][0])
        print("Métadonnées :", sample["metadatas"][0])
        print("Texte :", sample["documents"][0][:500], "...")
        print("Dimension de l'embedding :", len(sample["embeddings"][0]))

    # Tester la recherche vectorielle.
    question = input("\nQuestion de test sur ce topic : ").strip()
    if not question:
        return

    retriever = index.as_retriever(similarity_top_k=3)
    results = retriever.retrieve(question)

    print("\nPassages retrouvés :")
    for number, result in enumerate(results, start=1):
        metadata = result.node.metadata
        print(f"\n--- Résultat {number} ---")
        print("Score :", result.score)
        print("Titre :", metadata.get("title"))
        print("URL :", metadata.get("url"))
        print("Passage :", result.node.text[:700], "...")


if __name__ == "__main__":
    main()
