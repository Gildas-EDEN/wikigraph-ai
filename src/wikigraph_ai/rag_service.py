import os
import re

import chromadb
from llama_index.core import VectorStoreIndex
from llama_index.embeddings.ollama import OllamaEmbedding
from llama_index.llms.ollama import Ollama
from llama_index.vector_stores.chroma import ChromaVectorStore


CHROMA_PATH = os.getenv("CHROMA_PATH", "data/chroma")
EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "qwen2.5:1.5b")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")


def collection_name_for_topic(topic: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", topic).strip("_").lower()
    return f"{slug}_articles"


def answer_question(topic: str, question: str) -> dict:
    topic = topic.strip()
    question = question.strip()
    if not topic or not question:
        raise ValueError("Le topic et la question sont obligatoires.")

    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection_name = collection_name_for_topic(topic)
    try:
        collection = client.get_collection(name=collection_name)
    except Exception as error:
        raise LookupError(f"Aucun index ChromaDB trouvé pour le topic « {topic} ».") from error

    if collection.count() == 0:
        raise LookupError(f"L'index ChromaDB du topic « {topic} » est vide.")

    embedding_model = OllamaEmbedding(
        model_name=EMBED_MODEL,
        base_url=OLLAMA_URL,
    )
    vector_store = ChromaVectorStore(chroma_collection=collection)
    index = VectorStoreIndex.from_vector_store(
        vector_store,
        embed_model=embedding_model,
    )
    results = index.as_retriever(similarity_top_k=3).retrieve(question)
    if not results:
        raise LookupError("Aucun passage pertinent n'a été retrouvé.")

    context_parts = []
    sources = []
    for number, result in enumerate(results, start=1):
        metadata = result.node.metadata
        title = metadata.get("title", "Titre inconnu")
        url = metadata.get("url", "")
        context_parts.append(
            f"[Source {number}]\nTitre : {title}\nURL : {url}\n"
            f"Extrait :\n{result.node.text}"
        )
        sources.append({
            "number": number,
            "title": title,
            "url": url,
            "score": result.score,
        })

    prompt = f"""
Tu réponds en français à la question en utilisant uniquement les extraits fournis.
N'invente aucun fait. Cite les sources avec [Source 1], [Source 2], etc.
Si les extraits ne suffisent pas, dis-le clairement.

Question :
{question}

Extraits :
{"\n\n".join(context_parts)}

Réponse :
""".strip()

    llm = Ollama(
        model=CHAT_MODEL,
        base_url=OLLAMA_URL,
        request_timeout=180.0,
    )
    response = llm.complete(prompt)
    return {
        "topic": topic,
        "question": question,
        "answer": str(response).strip(),
        "sources": sources,
    }
