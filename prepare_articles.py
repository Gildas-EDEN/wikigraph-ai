import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup


USER_AGENT = "wikigraph-ai/1.0 (gildasedenakpo@gmail.com)"
MIN_ARTICLE_WORDS = 100
CACHE_VERSION = 1  # Increment this if article-cleaning rules change.
CACHE_DIR = Path("data") / "article_cache"
SECTIONS_TO_REMOVE = {
    "references", "bibliography", "external links", "see also", "notes",
    "further reading", "sources", "works cited", "citations",
}
UNWANTED_ELEMENTS = (
    ".reference, .mw-editsection, .navbox, .vertical-navbox, .metadata, "
    ".toc, .hatnote, .shortdescription, .infobox, .sidebar, .portalbox, "
    ".sistersitebox, .authority-control, .mw-indicators, .ambox, .tmbox, "
    ".ombox, .fmbox, .plainlist, figure, figcaption, style, script, "
    "sup.reference, .reflist, .mw-references-wrap, .catlinks, .printfooter"
)
BOILERPLATE_PATTERNS = (
    r"^part of a series on\b", r"^coordinates\s*:", r"^navigation menu\b",
    r"^from wikipedia, the free encyclopedia\b", r"^jump to content\b",
)


def clean_article(html: str, url: str) -> dict | None:
    """Extrait le contenu éditorial principal et retire les éléments Wikipédia parasites."""
    soup = BeautifulSoup(html, "html.parser")
    parser_outputs = soup.select("div.mw-parser-output")
    content = next(
        (
            candidate
            for candidate in parser_outputs
            if candidate.find(["p", "h2", "h3", "h4"])
            and candidate.get_text(" ", strip=True)
        ),
        None,
    )
    if content is None:
        fallback = soup.find("div", id="content")
        if fallback is not None:
            content = next(
                (
                    candidate
                    for candidate in fallback.select("div.mw-parser-output")
                    if candidate.find(["p", "h2", "h3", "h4"])
                ),
                None,
            )
    if content is None:
        return None

    title_element = soup.find("h1", id="firstHeading")
    title = title_element.get_text(" ", strip=True) if title_element else ""

    for element in content.select(UNWANTED_ELEMENTS):
        element.decompose()

    # Supprimer chaque section non éditoriale et ses sous-sections jusqu'au prochain titre de même niveau.
    for heading in list(content.find_all(["h2", "h3", "h4"])):
        heading_text = re.sub(r"\[edit\]", "", heading.get_text(" ", strip=True))
        section_title = re.sub(r"\s+", " ", heading_text).strip().lower()
        if section_title not in SECTIONS_TO_REMOVE:
            continue

        heading_container = heading
        if heading.parent.name == "div" and any(
            name.startswith("mw-heading") for name in heading.parent.get("class", [])
        ):
            heading_container = heading.parent

        level = int(heading.name[1])
        node = heading_container
        while node is not None:
            following = node.find_next_sibling()
            if following is None:
                node.decompose()
                break
            next_heading = following if following.name in {"h2", "h3", "h4", "h5", "h6"} else following.find(["h2", "h3", "h4", "h5", "h6"])
            if next_heading is not None and int(next_heading.name[1]) <= level:
                node.decompose()
                break
            node.decompose()
            node = following

    # Les tables restantes sont généralement des tableaux de données ou de navigation, pas du texte suivi.
    for element in content.select("table, .gallery, .thumb, .thumbinner"):
        element.decompose()

    blocks = []
    for element in content.find_all(["p", "h2", "h3", "h4", "li"], recursive=True):
        # Ne pas dupliquer le texte d'une liste imbriquée dans son élément parent.
        if element.name == "li" and element.find_parent("li") is not None:
            continue
        value = element.get_text(" ", strip=True)
        value = value.replace("\u200b", "").replace("\ufeff", "").replace("\u00ad", "")
        value = re.sub(r"\[\s*\d+\s*\]", "", value)
        value = re.sub(r"\s+", " ", value).strip(" \t\r\n|·")
        if not value:
            continue
        if any(re.search(pattern, value, flags=re.IGNORECASE) for pattern in BOILERPLATE_PATTERNS):
            continue
        blocks.append(value)

    # Éliminer les doublons consécutifs courants dans les infobox converties en texte.
    deduplicated = []
    for block in blocks:
        if not deduplicated or block != deduplicated[-1]:
            deduplicated.append(block)
    text = "\n\n".join(deduplicated)
    text = re.sub(r"[ \t]+([,.;:!?])", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    if not title or not text:
        return None

    return {"title": title, "url": url, "text": text}


def canonicalize_url(url: str) -> str:
    """Normalise une URL pour identifier le même article entre plusieurs topics."""
    parsed = urlsplit(url.strip())
    path = unquote(parsed.path).rstrip("/")
    return urlunsplit(("https", parsed.netloc.lower(), path, "", ""))


def cache_path_for(url: str) -> Path:
    """Construit un chemin de cache stable à partir de l'URL normalisée."""
    canonical_url = canonicalize_url(url)
    url_hash = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{url_hash}.json"


def save_article_to_cache(article: dict) -> None:
    """Enregistre l'article nettoyé dans le cache partagé par tous les topics."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached_article = {
        "cache_version": CACHE_VERSION,
        "cached_at": datetime.now(timezone.utc).isoformat(),
        "title": article["title"],
        "url": canonicalize_url(article["url"]),
        "text": article["text"],
    }
    cache_path_for(article["url"]).write_text(
        json.dumps(cached_article, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_article_from_cache(url: str) -> dict | None:
    """Charge l'article nettoyé du cache, ou renvoie None s'il est absent/invalide."""
    cache_file = cache_path_for(url)
    if not cache_file.exists():
        return None

    try:
        article = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    if article.get("cache_version") != CACHE_VERSION:
        return None
    if not all(article.get(key) for key in ("title", "url", "text")):
        return None

    return {
        "title": article["title"],
        "url": canonicalize_url(url),
        "text": article["text"],
    }


def seed_cache_from_existing_articles() -> int:
    """Remplit le cache avec les articles nettoyés déjà présents dans data/."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    added = 0

    for json_file in Path("data").glob("*_articles_clean.json"):
        try:
            articles = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            print(f"Cache initial ignoré, fichier illisible : {json_file}")
            continue

        for article in articles:
            if not all(article.get(key) for key in ("title", "url", "text")):
                continue
            cache_file = cache_path_for(article["url"])
            if cache_file.exists():
                continue
            save_article_to_cache(article)
            added += 1

    return added


def fetch_article(url: str) -> dict | None:
    """Réutilise l'article du cache; sinon le télécharge, nettoie et met en cache."""
    cached_article = load_article_from_cache(url)
    if cached_article is not None:
        print(f"Réutilisé depuis le cache : {cached_article['title']}")
        return cached_article

    print(f"Téléchargement depuis Wikipédia : {url}")
    try:
        response = requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=20,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        print(f"Échec du téléchargement de {url}: {error}")
        return None

    article = clean_article(response.text, response.url)
    if article is None:
        print(f"Contenu principal introuvable pour {url}")
        return None

    article["url"] = canonicalize_url(response.url)
    save_article_to_cache(article)
    return article


def main() -> None:
    topic = input("Topic déjà collecté : ").strip()

    if not topic:
        raise SystemExit("Le topic ne peut pas être vide.")

    filename_topic = topic.replace(" ", "_")
    output_dir = Path("data")
    output_dir.mkdir(exist_ok=True)
    seeded_count = seed_cache_from_existing_articles()
    print(f"Articles existants ajoutés au cache partagé : {seeded_count}")

    existing_file = output_dir / f"{filename_topic}_articles.json"
    urls_file = Path(f"{filename_topic}_urls.txt")

    # Réutiliser les URLs du JSON existant, sinon lire le fichier d'URLs.
    if existing_file.exists():
        previous_articles = json.loads(existing_file.read_text(encoding="utf-8"))
        urls = [article["url"] for article in previous_articles if article.get("url")]
    elif urls_file.exists():
        urls = [
            line.strip()
            for line in urls_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    else:
        raise SystemExit(f"Aucun fichier trouvé : {existing_file} ou {urls_file}")

    articles = []
    skipped = []
    seen_urls = set()

    for number, url in enumerate(urls, start=1):
        canonical_url = canonicalize_url(url)
        if canonical_url in seen_urls:
            skipped.append((canonical_url, "URL en doublon"))
            continue
        seen_urls.add(canonical_url)
        print(f"Traitement {number}/{len(urls)} : {canonical_url}")
        article = fetch_article(canonical_url)

        if article is None:
            skipped.append((url, "contenu principal ou titre introuvable"))
            continue

        word_count = len(article["text"].split())
        if word_count < MIN_ARTICLE_WORDS:
            skipped.append((article["title"], f"seulement {word_count} mots"))
            continue

        if not article["url"].startswith("https://"):
            skipped.append((article["title"], "URL source invalide"))
            continue

        articles.append(article)

    if not articles:
        raise SystemExit("Aucun article ne passe les critères de qualité; aucun fichier propre n'a été produit.")

    output_file = output_dir / f"{filename_topic}_articles_clean.json"
    rejected_file = output_dir / f"{filename_topic}_articles_rejected.json"
    output_file.write_text(json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    rejected_file.write_text(
        json.dumps([{"item": title, "reason": reason} for title, reason in skipped], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Contrôle final bloquant sur le format, les doublons, les champs et le seuil de taille.
    ids = [(article["title"], article["url"]) for article in articles]
    assert len(ids) == len(set(ids)), "Des doublons subsistent dans le jeu final."
    assert all(article["title"] and article["url"].startswith("https://") for article in articles)
    assert all(len(article["text"].split()) >= MIN_ARTICLE_WORDS for article in articles)
    assert all(not re.search(r"\[\s*\d+\s*\]", article["text"]) for article in articles)

    print(f"\nArticles validés : {len(articles)}")
    print(f"Articles rejetés : {len(skipped)}")
    for title, reason in skipped:
        print(f"- Rejeté : {title} ({reason})")
    print(f"Données propres : {output_file}")
    print(f"Rapport des rejets : {rejected_file}")


if __name__ == "__main__":
    main()
