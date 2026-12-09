"""Text-Bibliothek für die Reels (Corporate Identity Lex Lines).

Jede Einblendung besteht aus
  - einem Leitwort (klein, Lato Light, Buchstaben mit Abstand, z. B. „P R O Z E S S“) und
  - einer kurzen Zeile darunter (Lato Light, normal gesetzt).

Wörter (23) und Zeilen (29) haben teilerfremde Längen. Über einen fortlaufenden Zähler ergibt
das 23 × 29 = 667 verschiedene Paare je Kategorie, bevor sich ein Paar wiederholt. Bei 5
Einblendungen (Reel + Story = 6 pro Tag) sind das rund 110 Tage ohne Wiederholung. Innerhalb eines Reels kommt
kein Wort und keine Zeile doppelt vor.

Regeln für neue Texte: Premium-Ton, keine Rabattsprache, keine Heilversprechen, keine Preise,
maximal ca. 38 Zeichen pro Zeile.
"""
import random

WORDS = {
    "tattoo": [
        "Prozess", "Detail", "Linienführung", "Handwerk", "Schattierung", "Kontur", "Komposition",
        "Fine Line", "Präzision", "Geduld", "Charakter", "Tiefe", "Skizze", "Entwurf", "Haut & Tinte",
        "Balance", "Struktur", "Perspektive", "Kontrast", "Freihand", "Signatur", "Ruhe", "Fokus",
    ],
    "haar": [
        "Prozess", "Dichte", "Natürlich", "Haarlinie", "Schatten", "Struktur", "Präzision",
        "Punkt für Punkt", "Kontur", "Balance", "Selbstbild", "Detail", "Ruhe", "Ergebnis", "Tiefe",
        "Farbton", "Leichtigkeit", "Klarheit", "Zeitlos", "Feinarbeit", "Nähe", "Sicherheit", "Fokus",
    ],
    "pmu": [
        "Präzision", "Brow Design", "Lippen", "Lidstrich", "Symmetrie", "Farbe", "Form", "Powder Brows",
        "Microblading", "Kombi Brows", "Vermessung", "Detail", "Prozess", "Harmonie", "Kontur",
        "Natürlich", "Feinheit", "Balance", "Ergebnis", "Pigment", "Ausdruck", "Leichtigkeit", "Ruhe",
    ],
}

LINES = {
    "tattoo": [
        "Jede Linie mit ruhiger Hand gesetzt.", "Vom ersten Entwurf bis zur Kontur.",
        "Ein Motiv, das zu dir passt.", "Feine Linien, klare Haltung.", "Gestochen in Kornwestheim.",
        "Zeit für jedes Detail.", "Zwischen Stuttgart und Ludwigsburg.", "Design, das mit dir altert.",
        "Schatten, die Tiefe geben.", "Weniger, aber präzise.", "Dein Entwurf. Unsere Handschrift.",
        "Ruhig. Sauber. Durchdacht.", "Kunst, die bleibt.", "Gedacht für ein Leben lang.",
        "Linie für Linie.", "Persönlich beraten, präzise gestochen.", "Feinarbeit braucht Ruhe.",
        "Jedes Motiv ein Unikat.", "Erst die Kontur, dann die Tiefe.", "Für Momente, die bleiben.",
        "Handwerk mit Haltung.", "Klarheit im Detail.", "Vom Gedanken auf die Haut.",
        "Ein Studio. Eine Handschrift.", "Behutsam gestochen.", "Was zählt, ist das Detail.",
        "Hygiene und Präzision als Standard.", "Dein Termin in Kornwestheim.", "Sorgfalt, die man sieht.",
    ],
    "haar": [
        "Punkt für Punkt zu mehr Dichte.", "Eine Haarlinie, die zu dir passt.",
        "Natürlich wirken, nicht gemalt.", "Für Männer und Frauen.", "Farbton exakt abgestimmt.",
        "Dichte, die man nicht erklären muss.", "Präzise gesetzt, unauffällig im Alltag.",
        "Zwischen Stuttgart und Ludwigsburg.", "Ruhige Hände, klarer Plan.",
        "Jede Sitzung baut auf der letzten auf.", "Unauffällig. Natürlich. Du.", "Mehr Fülle im Scheitel.",
        "Diskrete Beratung im Studio.", "Kontur mit Feingefühl.", "Das Ergebnis spricht leise.",
        "Struktur statt Schatten.", "Individuell geplant.", "Haarpigmentierung in Kornwestheim.",
        "Ein neuer Blick in den Spiegel.", "Millimeterarbeit.", "Ohne Haarteil, ohne Perücke.",
        "Natürliche Übergänge.", "Für einen klaren Look.", "Mehr Ruhe beim Styling.",
        "Persönliche Analyse vorab.", "In mehreren Sitzungen aufgebaut.", "Feine Punkte, große Wirkung.",
        "Dein Haaransatz, neu gedacht.", "Seit Jahren unser Spezialgebiet.",
    ],
    "pmu": [
        "Vermessen, bevor pigmentiert wird.", "Eine Form, die dein Gesicht trägt.",
        "Aufwachen und fertig sein.", "Augenbrauen mit Liebe zum Detail.", "Brows, die zu dir gehören.",
        "Farbe exakt abgestimmt.", "Weiche Übergänge, klare Form.", "Lippen mit mehr Definition.",
        "Ein feiner Lidstrich, der hält.", "Permanent Make-up in Kornwestheim.",
        "Zwischen Stuttgart und Ludwigsburg.", "Natürlich betont.", "Symmetrie mit Gefühl.",
        "Jedes Härchen gezeichnet.", "Pudrig weich gesetzt.", "Mehr Zeit am Morgen.",
        "Dein Gesicht, deine Form.", "Erst Beratung, dann Behandlung.", "Ruhige Hände, klare Linien.",
        "Ausdruck ohne Aufwand.", "Wasserfest durch den Tag.", "Definition, die bleibt.",
        "Leicht, nicht künstlich.", "Abgestimmt auf deinen Hauttyp.", "Mit Nachbehandlung zur Form.",
        "Feine Pigmente, feine Arbeit.", "Der Rahmen deines Blicks.", "Eleganz im Detail.",
        "Seit 2017 auf Brauen spezialisiert.",
    ],
}

LABELS = {"tattoo": "Tattoo", "haar": "Haarpigmentierung", "pmu": "Permanent Make-up"}


def spaced(word):
    """„Prozess“ → „P R O Z E S S“ (Wortzwischenräume werden breiter gesetzt)."""
    return "   ".join(" ".join(part) for part in word.upper().split(" "))


def _order(items, salt):
    out = list(items)
    random.Random(salt).shuffle(out)  # feste Mischung, damit die Reihenfolge über Tage stabil bleibt
    return out


def captions(category, start, count):
    """Liefert `count` verschiedene (Leitwort, Zeile)-Paare ab dem fortlaufenden Zähler `start`."""
    words = _order(WORDS[category], "w-" + category)
    lines = _order(LINES[category], "l-" + category)
    assert len(words) == 23 and len(lines) == 29, "Längen müssen teilerfremd bleiben"
    return [(spaced(words[(start + i) % len(words)]), lines[(start + i) % len(lines)]) for i in range(count)]
