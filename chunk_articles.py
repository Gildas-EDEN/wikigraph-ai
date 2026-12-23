import hashlib
import json
from pathlib import Path

from llama_index.core import Document
from llama_index.core.node_parser import SentenceSplitter


def main() -> None:
    topic = input("Topic dont tu veux découper les articles : ").strip()

    if not topic:
        raise SystemExit("Le topic ne peut pas être vide.")

    filename_topic = topic.replace(" ", "_")
    data_dir = Path("data")
    input_file = data_dir / f"{filename_topic}_articles_clean.json"
    output_file = data_dir / f"{filename_topic}_chunks.json"

    # Réutiliser les chunks déjà créés pour ce topic sans les recalculer ni les écraser.
    if output_file.exists():
        try:
            existing_chunks = json.loads(output_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(
                f"Le fichier {output_file} existe mais ne peut pas être lu; "
                "il n'a pas été modifié."
            ) from error

        if not isinstance(existing_chunks, list) or not existing_chunks:
            raise SystemExit(
                f"Le fichier {output_file} existe mais ne contient pas une liste "
                "de chunks valide; il n'a pas été modifié."
            )

        print(f"Chunks déjà présents pour {topic} : {len(existing_chunks)}")
        print(f"Fichier conservé : {output_file}")
        return

    if not input_file.exists():
        raise SystemExit(f"Fichier introuvable : {input_file}")

    articles = json.loads(input_file.read_text(encoding="utf-8"))

    # La taille et le chevauchement sont exprimés en tokens.
    splitter = SentenceSplitter(
        chunk_size=512,
        chunk_overlap=80,
    )

    chunks = []

    for article in articles:
        title = article.get("title", "").strip()
        url = article.get("url", "").strip()
        text = article.get("text", "").strip()

        if not title or not url or not text:
            print(f"Article ignoré, champs manquants : {title or url or 'inconnu'}")
            continue

        # Chaque article devient un Document avec ses métadonnées de source.
        document = Document(
            text=text,
            metadata={
                "title": title,
                "url": url,
            },
        )

        # Découpe le Document en passages en respectant les phrases.
        nodes = splitter.get_nodes_from_documents([document])

        for chunk_index, node in enumerate(nodes):
            chunk_text = node.text.strip()

            if not chunk_text:
                continue

            # Crée un identifiant stable pour ce passage.
            chunk_id_source = f"{url}#{chunk_index}"
            chunk_id = hashlib.sha256(
                chunk_id_source.encode("utf-8")
            ).hexdigest()

            chunks.append(
                {
                    "id": chunk_id,
                    "title": title,
                    "url": url,
                    "chunk_index": chunk_index,
                    "text": chunk_text,
                }
            )

    if not chunks:
        raise SystemExit("Aucun passage n'a été créé.")

    output_file.write_text(
        json.dumps(chunks, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Articles lus : {len(articles)}")
    print(f"Passages créés : {len(chunks)}")
    print(f"Fichier produit : {output_file}")

    # Afficher un exemple pour vérifier le découpage.
    first_chunk = chunks[0]
    print("\nExemple de passage :")
    print(f"Titre : {first_chunk['title']}")
    print(f"URL : {first_chunk['url']}")
    print(f"Passage : {first_chunk['text'][:500]}")


if __name__ == "__main__":
    main()
