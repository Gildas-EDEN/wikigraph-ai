import os
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from neo4j import GraphDatabase
from pydantic import BaseModel, Field

from wikigraph_ai.rag_service import answer_question, collection_name_for_topic


load_dotenv()

app = FastAPI(title="WikiGraph AI API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


def available_topics() -> list[str]:
    topics_by_key: dict[str, str] = {}
    data_dir = Path("data")
    if data_dir.exists():
        for path in data_dir.glob("*_articles_clean.json"):
            topic = path.name.removesuffix("_articles_clean.json").replace("_", " ")
            topics_by_key.setdefault(topic.casefold(), topic)

    try:
        client = chromadb.PersistentClient(path="data/chroma")
        for collection in client.list_collections():
            name = collection.name if hasattr(collection, "name") else str(collection)
            if name.endswith("_articles"):
                topic = name.removesuffix("_articles").replace("_", " ")
                topics_by_key.setdefault(topic.casefold(), topic)
    except Exception:
        pass

    return sorted(topics_by_key.values(), key=str.casefold)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/topics")
def list_topics() -> dict:
    return {"topics": available_topics()}


@app.post("/api/topics/{topic}/questions")
def ask_topic(topic: str, payload: QuestionRequest) -> dict:
    try:
        return answer_question(topic, payload.question)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail="Échec du service RAG. Vérifie qu'Ollama tourne et que ses modèles sont disponibles.",
        ) from error


@app.get("/api/topics/{topic}/graph")
def get_topic_graph(topic: str) -> dict:
    uri = os.getenv("NEO4J_URI")
    username = os.getenv("NEO4J_USERNAME")
    password = os.getenv("NEO4J_PASSWORD")
    if not all((uri, username, password)):
        raise HTTPException(status_code=503, detail="Configuration Neo4j absente du .env.")

    query = """
    MATCH (t:Topic {name: $topic})-[:HAS_ARTICLE]->(a:Article)
    OPTIONAL MATCH (a)-[:HAS_WIKIDATA_ITEM]->(e:WikidataEntity)
    OPTIONAL MATCH (e)-[r:WIKIDATA_STATEMENT]->(related:WikidataEntity)
    RETURN t.name AS topic,
           a.title AS article_title,
           a.url AS article_url,
           e.qid AS qid,
           e.label AS entity_label,
           r.property_label AS relation,
           r.property_id AS property_id,
           related.qid AS related_qid,
           related.label AS related_label,
           r.source_url AS wikidata_source
    LIMIT 300
    """
    try:
        with GraphDatabase.driver(uri, auth=(username, password)) as driver:
            driver.verify_connectivity()
            with driver.session() as session:
                rows = [record.data() for record in session.run(query, topic=topic)]
    except Exception as error:
        raise HTTPException(status_code=503, detail="Impossible de joindre Neo4j.") from error

    if not rows:
        raise HTTPException(status_code=404, detail=f"Aucun graphe Neo4j trouvé pour « {topic} »." )

    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str, str], dict] = {}

    for row in rows:
        article_id = row["article_url"]
        if article_id:
            nodes[article_id] = {"id": article_id, "label": row["article_title"] or article_id, "kind": "Article", "url": article_id}
        if row["qid"]:
            entity_id = f"wikidata:{row['qid']}"
            nodes[entity_id] = {"id": entity_id, "label": row["entity_label"] or row["qid"], "kind": "WikidataEntity", "url": f"https://www.wikidata.org/wiki/{row['qid']}"}
            if article_id:
                key = (article_id, entity_id, "HAS_WIKIDATA_ITEM")
                edges[key] = {"source": article_id, "target": entity_id, "label": "Wikidata item"}
        if row["related_qid"] and row["qid"]:
            source_id = f"wikidata:{row['qid']}"
            target_id = f"wikidata:{row['related_qid']}"
            nodes[target_id] = {"id": target_id, "label": row["related_label"] or row["related_qid"], "kind": "WikidataEntity", "url": f"https://www.wikidata.org/wiki/{row['related_qid']}"}
            relation = row["relation"] or row["property_id"] or "related"
            key = (source_id, target_id, relation)
            edges[key] = {"source": source_id, "target": target_id, "label": relation, "source_url": row["wikidata_source"]}

    return {
        "topic": topic,
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
    }
