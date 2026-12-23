# WikiGraph AI

WikiGraph AI is a local-first Wikipedia question-answering and knowledge-graph application. A user selects a prepared topic, asks a question, receives an answer grounded in retrieved Wikipedia passages, and can inspect the topic's article and Wikidata relationships.

> **Project status:** The Probability workflow and the local Docker Compose deployment have been tested. Topic ingestion is currently performed with Python scripts; the web UI answers questions only for topics that have already been indexed. The application does not yet automatically collect and index an arbitrary new topic from the UI.

## Features

- Collect related Wikipedia article URLs for a selected topic.
- Fetch and clean article text, while keeping titles and source URLs.
- Split articles into passages with stable IDs and source metadata.
- Create local embeddings with Ollama and store passages in ChromaDB.
- Retrieve relevant passages and generate French answers with source links.
- Store topic/article nodes and Wikidata-derived entities and relationships in Neo4j.
- Provide a Streamlit UI backed by a FastAPI API.
- Run the frontend, backend, and Neo4j with Docker Compose.

## Architecture

```text
Browser
  └── Streamlit frontend :8501
        └── FastAPI backend :8000
              ├── ChromaDB data in ./data/chroma
              ├── Ollama on the host :11434
              └── Neo4j service :7687
                    └── named volume neo4j_data
```

The backend handles topic listing, question answering, and graph queries. ChromaDB retrieves passages; Ollama supplies embeddings and generates answers. Neo4j stores the graph. `build_graph.py` creates `Topic` → `HAS_ARTICLE` → `Article`; `enrich_wikidata.py` links articles to Wikidata entities and imports selected Wikidata statements.

## Prerequisites

- Docker Desktop with Docker Compose.
- Ollama installed and running on the host machine.
- The Ollama models `nomic-embed-text` and `qwen2.5:1.5b` available locally.
- A `.env` file in the project root containing the Neo4j credentials:

```dotenv
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=replace-with-your-local-password
```

Keep `.env` private. It is excluded from the Docker build context and Git. Do not publish it, commit it, or include secrets in an image.

## Prepare a topic

The current web app uses an existing ChromaDB collection. Prepare a topic from the project root, for example `Probability`:

```powershell
uv run python -m wikigraph_ai.wikipedia
uv run python prepare_articles.py
uv run python chunk_articles.py
uv run python index_chunks.py
uv run python build_graph.py
uv run python enrich_wikidata.py
```

Enter `Probability` whenever a script asks for the topic. `chunk_articles.py` reuses an existing topic chunks file instead of recreating it. `index_chunks.py` stops if the topic's ChromaDB collection already contains records, preventing accidental duplicate indexing.

The processed data is stored locally:

- `Probability_articles_clean.json`: cleaned article text, titles, and URLs.
- `Probability_articles_rejected.json`: rejected article report.
- `Probability_chunks.json`: passages with source metadata.
- `data/chroma`: local ChromaDB persistence.
- Neo4j named volume `neo4j_data`: graph database files.

## Run the application with Docker Compose

From the project root, validate the Compose configuration and start the services:

```powershell
docker compose config --quiet
docker compose up --pull always -d
```

Open:

- Streamlit UI: <http://localhost:8501>
- FastAPI health endpoint: <http://localhost:8000/api/health>
- FastAPI interactive API docs: <http://localhost:8000/docs>
- Neo4j Browser: <http://localhost:7474>

In Streamlit, select an indexed topic to ask a question or load its graph.

To inspect services and logs:

```powershell
docker compose ps
docker compose logs -f backend frontend neo4j
```

Stop and remove the Compose containers and network while preserving named volumes:

```powershell
docker compose down
```

Do not add `--volumes` unless you intend to remove the persisted Neo4j database.

## Important deployment notes

- The Compose backend connects to Ollama at `host.docker.internal:11434`. For a deployment on another host, Ollama must be made available to the backend through an appropriate network endpoint, or the Compose configuration and application settings must be changed.
- `./data` is a bind mount for the backend's ChromaDB files. A fresh machine does not get the prepared topic index merely by pulling the backend image; copy or generate the topic data and index it.
- Neo4j persists in the `neo4j_data` named volume. A newly deployed machine starts with an empty volume unless graph data is imported.
- The application images do not contain Ollama model weights, the ChromaDB index, or Neo4j volume contents. To reproduce the same results on another machine, provide the same topic corpus, initialize ChromaDB and Neo4j, and use the same model names and settings.
- The UI currently supports topics that have already been prepared and indexed. Automatic collection and indexing for arbitrary topics from the UI is not implemented yet.

## Repository layout

```text
src/wikigraph_ai/api.py       FastAPI endpoints for topics, questions, and graph data
src/wikigraph_ai/rag_service.py ChromaDB retrieval and Ollama answer generation
frontend/app.py               Streamlit user interface
prepare_articles.py           Wikipedia article fetching and cleaning
chunk_articles.py             Article passage splitting
index_chunks.py               Ollama embedding and ChromaDB indexing
build_graph.py                Topic/article graph import into Neo4j
enrich_wikidata.py            Wikidata entity and relationship import
Dockerfile                    FastAPI backend image
frontend/Dockerfile           Streamlit frontend image
compose.yaml                  Local multi-service configuration
```

## Data and attribution

Wikipedia-derived article text and URLs are used as retrieval context and answer sources. Wikidata relationships are imported with their Wikidata entity identifiers and source links. Preserve source attribution when sharing or deploying the dataset.
