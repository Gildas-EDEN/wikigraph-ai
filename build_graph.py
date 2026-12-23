import json
import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase


load_dotenv()


def main() -> None:
    topic = input("Topic à ajouter au graphe : ").strip()

    if not topic:
        raise SystemExit("Le topic ne peut pas être vide.")

    filename_topic = topic.replace(" ", "_")
    input_file = Path("data") / f"{filename_topic}_articles_clean.json"

    if not input_file.exists():
        raise SystemExit(f"Fichier introuvable : {input_file}")

    articles = json.loads(input_file.read_text(encoding="utf-8"))

    if not articles:
        raise SystemExit("Le fichier ne contient aucun article.")

    uri = os.getenv("NEO4J_URI")
    username = os.getenv("NEO4J_USERNAME")
    password = os.getenv("NEO4J_PASSWORD")

    if not all([uri, username, password]):
        raise SystemExit(
            "Définis NEO4J_URI, NEO4J_USERNAME et NEO4J_PASSWORD "
            "dans ton environnement PowerShell."
        )

    # On ne stocke pas le texte intégral dans Neo4j : il est déjà disponible
    # dans les données documentaires et dans ChromaDB.
    query = """
    MERGE (topic:Topic {name: $topic})
    WITH topic
    UNWIND $articles AS article_data
    MERGE (article:Article {url: article_data.url})
    SET article.title = article_data.title
    MERGE (topic)-[:HAS_ARTICLE]->(article)
    RETURN count(article) AS articles_processed
    """

    with GraphDatabase.driver(uri, auth=(username, password)) as driver:
        driver.verify_connectivity()

        with driver.session() as session:
            result = session.run(
                query,
                topic=topic,
                articles=[
                    {
                        "title": article.get("title", "").strip(),
                        "url": article.get("url", "").strip(),
                    }
                    for article in articles
                    if article.get("title", "").strip()
                    and article.get("url", "").strip()
                ],
            )
            record = result.single()
            processed = record["articles_processed"] if record else 0

            check = session.run(
                """
                MATCH (topic:Topic {name: $topic})-[:HAS_ARTICLE]->(article:Article)
                RETURN count(article) AS article_count
                """,
                topic=topic,
            ).single()

    print(f"\nArticles lus depuis le JSON : {len(articles)}")
    print(f"Articles traités par Neo4j : {processed}")
    print(f"Articles liés au topic dans Neo4j : {check['article_count']}")
    print(f"Topic enregistré : {topic}")


if __name__ == "__main__":
    main()
