import json
import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv
from neo4j import GraphDatabase


load_dotenv()


USER_AGENT = "wikigraph-ai/1.0 (contact: gildasedenakpo@gmail.com)"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"

# Relations choisies pour un premier enrichissement contrôlé.
PROPERTY_LABELS = {
    "P31": "instance of",
    "P279": "subclass of",
    "P361": "part of",
    "P1269": "facet of",
    "P2578": "studies",
    "P921": "main subject",
    "P737": "influenced by",
    "P101": "field of work",
    "P106": "occupation",
    "P135": "movement",
}

MAX_TARGETS_PER_PROPERTY = 20


def api_get(session: requests.Session, endpoint: str, params: dict) -> dict:
    """Effectue un appel GET et renvoie le JSON, avec une erreur explicite."""
    response = session.get(endpoint, params=params, timeout=30)
    response.raise_for_status()
    return response.json()


def batches(items: list[str], size: int = 50):
    """Découpe une liste en groupes de taille maximale donnée."""
    for start in range(0, len(items), size):
        yield items[start : start + size]


def get_wikipedia_items(
    session: requests.Session,
    articles: list[dict],
) -> list[dict]:
    """Associe les articles à leurs éléments Wikidata via pageprops.wikibase_item."""
    title_to_article = {
        article["title"]: article
        for article in articles
        if article.get("title") and article.get("url")
    }

    titles = list(title_to_article)
    mappings = []

    for title_batch in batches(titles, size=50):
        data = api_get(
            session,
            WIKIPEDIA_API,
            {
                "action": "query",
                "prop": "pageprops",
                "titles": "|".join(title_batch),
                "redirects": 1,
                "format": "json",
            },
        )

        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            page_title = page.get("title", "")
            qid = page.get("pageprops", {}).get("wikibase_item")

            if not qid or page_title not in title_to_article:
                continue

            article = title_to_article[page_title]
            mappings.append(
                {
                    "title": article["title"],
                    "url": article["url"],
                    "qid": qid,
                }
            )

        time.sleep(0.1)

    return mappings


def get_entities(
    session: requests.Session,
    qids: list[str],
) -> dict:
    """Charge les libellés et déclarations Wikidata pour une liste d’éléments."""
    entities = {}

    for qid_batch in batches(sorted(set(qids)), size=50):
        data = api_get(
            session,
            WIKIDATA_API,
            {
                "action": "wbgetentities",
                "ids": "|".join(qid_batch),
                "props": "labels|claims",
                "languages": "en",
                "format": "json",
            },
        )
        entities.update(data.get("entities", {}))
        time.sleep(0.1)

    return entities


def entity_label(entity: dict) -> str:
    """Renvoie le libellé anglais d’un élément Wikidata, s’il existe."""
    return (
        entity.get("labels", {})
        .get("en", {})
        .get("value", "")
        .strip()
    )


def extract_statements(
    source_qids: list[str],
    entities: dict,
) -> list[dict]:
    """Extrait les relations sélectionnées entre éléments Wikidata."""
    statements = []

    for source_qid in source_qids:
        source = entities.get(source_qid, {})
        claims = source.get("claims", {})

        for property_id, property_label in PROPERTY_LABELS.items():
            property_claims = claims.get(property_id, [])
            added_for_property = 0

            for claim in property_claims:
                if claim.get("rank") == "deprecated":
                    continue

                mainsnak = claim.get("mainsnak", {})
                if mainsnak.get("snaktype") != "value":
                    continue

                value = mainsnak.get("datavalue", {}).get("value", {})
                target_qid = value.get("id")

                if not target_qid or target_qid == source_qid:
                    continue

                statements.append(
                    {
                        "source_qid": source_qid,
                        "target_qid": target_qid,
                        "property_id": property_id,
                        "property_label": property_label,
                        "source_url": f"https://www.wikidata.org/wiki/{source_qid}",
                    }
                )

                added_for_property += 1
                if added_for_property >= MAX_TARGETS_PER_PROPERTY:
                    break

    return statements


def main() -> None:
    topic = input("Topic à enrichir : ").strip()

    if not topic:
        raise SystemExit("Le topic ne peut pas être vide.")

    filename_topic = topic.replace(" ", "_")
    input_file = Path("data") / f"{filename_topic}_articles_clean.json"

    if not input_file.exists():
        raise SystemExit(f"Fichier introuvable : {input_file}")

    articles = json.loads(input_file.read_text(encoding="utf-8"))
    if not articles:
        raise SystemExit("Le fichier ne contient aucun article.")

    neo4j_uri = os.getenv("NEO4J_URI")
    neo4j_username = os.getenv("NEO4J_USERNAME")
    neo4j_password = os.getenv("NEO4J_PASSWORD")

    if not all([neo4j_uri, neo4j_username, neo4j_password]):
        raise SystemExit(
            "Les variables NEO4J_URI, NEO4J_USERNAME et "
            "NEO4J_PASSWORD doivent être définies dans PowerShell."
        )

    http = requests.Session()
    http.headers.update({"User-Agent": USER_AGENT})

    print("Recherche des éléments Wikidata associés aux articles...")
    mappings = get_wikipedia_items(http, articles)

    if not mappings:
        raise SystemExit(
            "Aucun article n’a pu être associé à un élément Wikidata."
        )

    source_qids = sorted({mapping["qid"] for mapping in mappings})

    print(f"Articles avec élément Wikidata : {len(mappings)}")
    print("Chargement des déclarations Wikidata...")
    source_entities = get_entities(http, source_qids)

    statements = extract_statements(source_qids, source_entities)
    target_qids = sorted(
        {statement["target_qid"] for statement in statements}
    )
    target_entities = get_entities(http, target_qids)

    # Garder uniquement les relations dont la cible a un libellé anglais.
    statements = [
        statement
        for statement in statements
        if entity_label(target_entities.get(statement["target_qid"], {}))
    ]

    entity_rows = []
    seen_qids = set()

    for mapping in mappings:
        qid = mapping["qid"]
        entity = source_entities.get(qid, {})
        label = entity_label(entity)

        if qid not in seen_qids and label:
            entity_rows.append(
                {
                    "qid": qid,
                    "label": label,
                    "wikidata_url": f"https://www.wikidata.org/wiki/{qid}",
                }
            )
            seen_qids.add(qid)

    for qid in target_qids:
        entity = target_entities.get(qid, {})
        label = entity_label(entity)

        if qid not in seen_qids and label:
            entity_rows.append(
                {
                    "qid": qid,
                    "label": label,
                    "wikidata_url": f"https://www.wikidata.org/wiki/{qid}",
                }
            )
            seen_qids.add(qid)

    mapping_rows = [
        {
            "article_url": mapping["url"],
            "qid": mapping["qid"],
        }
        for mapping in mappings
    ]

    cypher_map_articles = """
    UNWIND $rows AS row
    MATCH (article:Article {url: row.article_url})
    MATCH (entity:WikidataEntity {qid: row.qid})
    MERGE (article)-[:HAS_WIKIDATA_ITEM]->(entity)
    RETURN count(*) AS linked_articles
    """

    cypher_upsert_entities = """
    UNWIND $rows AS row
    MERGE (entity:WikidataEntity {qid: row.qid})
    SET entity.label = row.label,
        entity.wikidata_url = row.wikidata_url
    RETURN count(entity) AS entities_processed
    """

    cypher_upsert_statements = """
    UNWIND $rows AS row
    MATCH (source:WikidataEntity {qid: row.source_qid})
    MATCH (target:WikidataEntity {qid: row.target_qid})
    MERGE (source)-[relation:WIKIDATA_STATEMENT {
        property_id: row.property_id,
        target_qid: row.target_qid
    }]->(target)
    SET relation.property_label = row.property_label,
        relation.source_url = row.source_url
    RETURN count(relation) AS statements_processed
    """

    with GraphDatabase.driver(
        neo4j_uri,
        auth=(neo4j_username, neo4j_password),
    ) as driver:
        driver.verify_connectivity()

        with driver.session() as session:
            session.run(cypher_upsert_entities, rows=entity_rows).consume()

            linked_record = session.run(
                cypher_map_articles,
                rows=mapping_rows,
            ).single()
            linked_count = linked_record["linked_articles"]

            statement_count = 0
            if statements:
                statement_record = session.run(
                    cypher_upsert_statements,
                    rows=statements,
                ).single()
                statement_count = statement_record["statements_processed"]

            graph_record = session.run(
                """
                MATCH (topic:Topic {name: $topic})-[:HAS_ARTICLE]->(article:Article)
                      -[:HAS_WIKIDATA_ITEM]->(entity:WikidataEntity)
                OPTIONAL MATCH (entity)-[relation:WIKIDATA_STATEMENT]->()
                RETURN count(DISTINCT entity) AS wikidata_entities,
                       count(relation) AS wikidata_relations
                """,
                topic=topic,
            ).single()

    print("\nWikidata import terminé.")
    print(f"Articles associés à un élément Wikidata : {linked_count}")
    print(f"Éléments Wikidata créés ou mis à jour : {len(entity_rows)}")
    print(f"Relations Wikidata sélectionnées : {statement_count}")
    print(f"Entités Wikidata sous {topic} : {graph_record['wikidata_entities']}")
    print(f"Relations sortantes comptées : {graph_record['wikidata_relations']}")


if __name__ == "__main__":
    main()
