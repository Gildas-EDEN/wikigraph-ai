import textwrap
from datetime import datetime

import nltk
import wikipediaapi
from nltk.tokenize import word_tokenize


# Télécharger les ressources utilisées par NLTK
nltk.download("punkt")
nltk.download("punkt_tab")


def nb_tokens(text):
    # Compter les tokens, ponctuation comprise
    tokens = word_tokenize(text)
    return len(tokens)


# Créer une instance de l'API Wikipédia
wiki = wikipediaapi.Wikipedia(
    language="en",
    user_agent="wikigraph-ai/1.0 (gildasedenakpo@gmail.com)",
)


# Demander le topic à l'utilisateur
topic = input("Topic à rechercher sur Wikipédia : ")
filename = topic
maxl = 50

page = wiki.page(topic)

if page.exists():
    print(f"Page - Exists: {page.exists()}")

    summary = page.summary
    nbt = nb_tokens(summary)
    print("Number of tokens:", nbt)

    wrapped_text = textwrap.fill(summary, width=60)
    print(wrapped_text)

    print(page.fullurl)
else:
    print("Page does not exist")
    raise SystemExit


# Récupérer les liens et leurs URLs
links = page.links
urls = []
counter = 0

for link in links:
    try:
        target = wiki.page(link)

        if not target.exists():
            continue

        counter += 1
        print(f"Link {counter}: {link}")

        summary = target.summary
        print(f"Link: {link}")
        print(target.fullurl)
        urls.append(target.fullurl)
        print(f"Summary: {summary}")

        if counter >= maxl:
            break

    except Exception as error:
        print(f"Erreur sur {link}: {error}")
        continue

print(counter)
print(urls)


# Écrire le fichier de citations
links = page.links
fname = filename + "_citations.txt"

with open(fname, "w", encoding="utf-8") as file:
    file.write(
        "Citation. In Wikipedia, The Free Encyclopedia. "
        f"Pages retrieved from the following Wikipedia contributors on {datetime.now()}\n"
    )
    file.write("Root page: " + page.fullurl + "\n")

    counter = 0
    urls = []

    for link in links:
        try:
            target = wiki.page(link)

            if not target.exists():
                continue

            counter += 1
            file.write(f"{counter}. {link}: {target.fullurl}\n")
            urls.append(target.fullurl)

            if counter >= maxl:
                break

        except Exception as error:
            print(f"Erreur sur {link}: {error}")
            continue

print(counter)
print(urls)


# Écrire les URLs dans un fichier
ufname = filename + "_urls.txt"

with open(ufname, "w", encoding="utf-8") as file:
    for url in urls:
        file.write(url + "\n")

print("URLs have been written to", ufname)


# Relire et afficher les URLs
with open(ufname, "r", encoding="utf-8") as file:
    urls = [line.strip() for line in file]

print("Read URLs:")
for url in urls:
    print(url)
