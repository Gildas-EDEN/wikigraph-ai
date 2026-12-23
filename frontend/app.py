import os

import requests
import streamlit as st


API_URL = os.getenv("API_URL", "http://localhost:8000/api").rstrip("/")

st.set_page_config(
    page_title="WikiGraph AI",
    page_icon="🕸️",
    layout="wide",
)

st.title("WikiGraph AI")
st.caption("Explore un sujet Wikipédia, pose une question et consulte les sources et relations.")


@st.cache_data(ttl=30)
def load_topics() -> list[str]:
    response = requests.get(f"{API_URL}/topics", timeout=10)
    response.raise_for_status()
    return response.json().get("topics", [])


def show_api_error(error: Exception) -> None:
    st.error(
        "Impossible de joindre le backend FastAPI. "
        f"Vérifie que l'API fonctionne à {API_URL}. Détail : {error}"
    )


try:
    topics = load_topics()
except requests.RequestException as error:
    topics = []
    show_api_error(error)

if not topics:
    st.info("Aucun topic n'est encore disponible dans l'index ChromaDB.")
else:
    topic = st.selectbox("Choisis un topic", topics)

    question_tab, graph_tab = st.tabs(["Poser une question", "Explorer le graphe"])

    with question_tab:
        question = st.text_area(
            "Ta question",
            placeholder="Ex. What is conditional probability?",
            height=120,
        )

        if st.button("Obtenir une réponse", type="primary", disabled=not question.strip()):
            with st.spinner("Recherche des passages et génération de la réponse…"):
                try:
                    response = requests.post(
                        f"{API_URL}/topics/{requests.utils.quote(topic, safe='')}/questions",
                        json={"question": question.strip()},
                        timeout=240,
                    )
                    response.raise_for_status()
                    result = response.json()
                    st.subheader("Réponse")
                    st.write(result.get("answer", "Aucune réponse retournée."))

                    sources = result.get("sources", [])
                    if sources:
                        st.subheader("Sources Wikipédia")
                        for source in sources:
                            title = source.get("title", "Article Wikipédia")
                            url = source.get("url", "")
                            score = source.get("score")
                            score_text = f" · score {score:.3f}" if isinstance(score, (int, float)) else ""
                            if url:
                                st.markdown(f"- [{title}]({url}){score_text}")
                            else:
                                st.markdown(f"- {title}{score_text}")
                except requests.HTTPError as error:
                    detail = error.response.text if error.response is not None else str(error)
                    st.error(f"Le backend a refusé la requête : {detail}")
                except requests.RequestException as error:
                    show_api_error(error)

    with graph_tab:
        if st.button("Charger le graphe"):
            with st.spinner("Chargement des relations Neo4j…"):
                try:
                    response = requests.get(
                        f"{API_URL}/topics/{requests.utils.quote(topic, safe='')}/graph",
                        timeout=30,
                    )
                    response.raise_for_status()
                    graph = response.json()
                    st.metric("Nœuds", len(graph.get("nodes", [])))
                    st.metric("Relations", len(graph.get("edges", [])))

                    edges = graph.get("edges", [])
                    if edges:
                        import json

                        dot_lines = [
                            "digraph knowledge_graph {",
                            '  graph [bgcolor="transparent", rankdir="LR", overlap=false, splines=true];',
                            '  node [style="filled", fontname="Arial", fontsize=10, color="#34445a", fontcolor="#eaf1f8"];',
                            '  edge [fontname="Arial", fontsize=8, color="#8293a8", fontcolor="#b8c7d8", arrowsize=0.7];',
                        ]
                        for node in graph.get("nodes", []):
                            node_id = json.dumps(str(node.get("id", "")))
                            node_label = json.dumps(str(node.get("label", "")))
                            color = "#39bda8" if node.get("kind") == "Article" else "#8b72d9"
                            dot_lines.append(
                                f"  {node_id} [label={node_label}, fillcolor=\"{color}\"];"
                            )
                        for edge in edges:
                            source = json.dumps(str(edge.get("source", "")))
                            target = json.dumps(str(edge.get("target", "")))
                            label = json.dumps(str(edge.get("label", "related")))
                            dot_lines.append(
                                f"  {source} -> {target} [label={label}];"
                            )
                        dot_lines.append("}")
                        st.graphviz_chart("\n".join(dot_lines), use_container_width=True)
                        st.caption("Turquoise : articles · Violet : entités Wikidata · Survole les relations pour lire leur type.")
                    else:
                        st.info("Le topic a des nœuds, mais aucune relation à afficher.")
                except requests.HTTPError as error:
                    detail = error.response.text if error.response is not None else str(error)
                    st.error(f"Le backend a refusé la requête : {detail}")
                except requests.RequestException as error:
                    show_api_error(error)
