import re

import chromadb
from llama_index.core import VectorStoreIndex
from llama_index.core.schema import TextNode
from llama_index.embeddings.ollama import OllamaEmbedding
from llama_index.llms.ollama import Ollama
from llama_index.vector_stores.chroma import ChromaVectorStore


def main() -> None:
    topic = input("Topic : ").strip()

    if not topic:
        raise SystemExit("Le topic ne peut pas être vide.")

    topic_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", topic)
    collection_name = f"{topic_slug.strip('_').lower()}_articles"

    question = input("Ta question : ").strip()

    if not question:
        raise SystemExit("La question ne peut pas être vide.")

    # Se reconnecter à la base ChromaDB créée par index_chunks.py.
    client = chromadb.PersistentClient(path="data/chroma")

    try:
        collection = client.get_collection(name=collection_name)
    except Exception as error:
        raise SystemExit(
            f"Collection introuvable : {collection_name}. "
            "Vérifie le topic et lance d'abord index_chunks.py."
        ) from error

    if collection.count() == 0:
        raise SystemExit(f"La collection {collection_name} est vide.")

    # Réutiliser le même modèle d'embeddings qu'à l'indexation.
    embedding_model = OllamaEmbedding(
        model_name="nomic-embed-text",
        base_url="http://localhost:11434",
    )

    vector_store = ChromaVectorStore(chroma_collection=collection)
    index = VectorStoreIndex.from_vector_store(
        vector_store,
        embed_model=embedding_model,
    )

    # Retrouver les trois passages les plus proches de la question.
    retriever = index.as_retriever(similarity_top_k=3)
    results = retriever.retrieve(question)

    if not results:
        raise SystemExit("Aucun passage pertinent n'a été retrouvé.")

    # Préparer le contexte transmis au modèle de génération.
    context_parts = []
    sources = []

    for number, result in enumerate(results, start=1):
        metadata = result.node.metadata
        title = metadata.get("title", "Titre inconnu")
        url = metadata.get("url", "")
        text = result.node.text

        context_parts.append(
            f"[Source {number}]\n"
            f"Titre : {title}\n"
            f"URL : {url}\n"
            f"Extrait :\n{text}"
        )

        sources.append((number, title, url, result.score))

    context = "\n\n".join(context_parts)

    prompt = f"""
Tu réponds à une question en utilisant uniquement les extraits de sources fournis.
N'ajoute pas de faits qui ne sont pas présents dans ces extraits.
Cite les sources dans ta réponse avec leur numéro, par exemple [Source 1].
Si les extraits ne permettent pas de répondre, dis-le clairement.

Question :
{question}

Extraits Wikipédia :
{context}

Réponse en français :
""".strip()

    # Utiliser qwen2.5:1.5b pour rédiger la réponse localement.
    llm = Ollama(
        model="qwen2.5:1.5b",
        base_url="http://localhost:11434",
        request_timeout=120.0,
    )

    response = llm.complete(prompt)

    print("\nRéponse :")
    print(str(response).strip())

    print("\nSources retrouvées :")
    for number, title, url, score in sources:
        print(f"[Source {number}] {title}")
        print(f"URL : {url}")
        print(f"Score : {score}")


if __name__ == "__main__":
    main()
