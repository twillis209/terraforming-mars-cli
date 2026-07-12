#!/usr/bin/env python3
"""Regenerate cards.json from ssimeonoff's card list.

Source: https://github.com/ssimeonoff/ssimeonoff.github.io (cards-list.html)
Usage:  python3 extract_cards.py [path-to-cards-list.html]
        (downloads the HTML from GitHub if no path is given)

Output: cards.json — project/prelude cards with name, cost, type, expansion,
tags, requirement, VP and full rules text. Corporations/colony tiles/global
events are excluded (their names use bespoke logo markup in the source).

A few cards are drawn icon-only in the source (no description div); their
rules text is hard-coded below, verified against the upstream
terraforming-mars repo (src/server/cards/).
"""
import json
import re
import sys
import urllib.request
from html.parser import HTMLParser

SOURCE_URL = ("https://raw.githubusercontent.com/ssimeonoff/"
              "ssimeonoff.github.io/master/cards-list.html")

TAG_CLASSES = {c: c[:-3].lower() for c in [
    'buildingTag', 'spaceTag', 'scienceTag', 'plantTag', 'microbeTag',
    'animalTag', 'powerTag', 'jovianTag', 'earthTag', 'cityTag', 'eventTag',
    'venusTag', 'wildTag', 'noneTag']}
TAG_CLASSES['spacetag'] = 'space'  # one-off typo in the source
TYPE_CLASSES = {'automated': 'automated', 'active': 'active',
                'events': 'event', 'corporation': 'corporation',
                'prelude-card': 'prelude', 'colony-card': 'colony',
                'global-card': 'global-event'}
EXP_CLASSES = {'standard': 'base', 'corporate': 'corporate', 'promo': 'promo',
               'venusNext': 'venus', 'prelude': 'prelude',
               'prelude2': 'prelude2', 'colonies': 'colonies',
               'coloniess': 'colonies', 'turmoil': 'turmoil'}
TEXT_OVERRIDES = {
    'business contacts': 'Look at the top 4 cards from the deck. Take 2 of '
        'them into hand and discard the other 2.',
    "ceo's favorite project": 'Add 1 resource to a card with at least 1 '
        'resource on it.',
    'corporate archives': 'Look at the top 7 cards from the deck. Take 2 of '
        'them into hand and discard the other 5. Gain 13 MC.',
    'double down': "Copy your other prelude's direct effect.",
    'interstellar colony ship': 'Requires 5 science tags. No other effect.',
    'invention contest': 'Look at the top 3 cards from the deck. Take 1 of '
        'them into hand and discard the other 2.',
    "inventors' guild": 'Action: Look at the top card of the deck. Either '
        'buy it or discard it.',
    'land claim': 'Place your marker on a non-reserved area. Only you may '
        'place a tile there.',
    'luxury foods': 'Requires Venus, Earth and Jovian tags. No other effect.',
    'market manipulation': 'Increase one colony tile track 1 step. Decrease '
        'another colony tile track 1 step.',
    'productive outpost': 'Gain all your colony bonuses.',
    'project inspection': 'Use a card action that has been used this '
        'generation.',
    'protected habitats': 'Effect: Opponents may not remove your plants, '
        'animals or microbes.',
    'research coordination': 'After being played, when you perform an '
        'action, the wild tag counts as any tag of your choice.',
    'trans-neptune probe': 'No effect.',
}


def ws(s):
    return re.sub(r'\s+', ' ', s).strip()


class CardParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.cur = None
        self.stack = []
        self.li_depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get('class') or '').split()
        if tag == 'li' and 'filterDiv' in cls:
            if self.cur is not None:
                self._finish()
            self.cur = {'classes': cls, 'title': '', 'price': '',
                        'number': '', 'requirements': [], 'descriptions': [],
                        'points': '', 'other': []}
            self.li_depth = 1
            self.stack = []
            return
        if self.cur is None:
            return
        if tag == 'li':
            self.li_depth += 1
        kind = 'other'
        if 'title' in cls:
            kind = 'title'
        elif 'price' in cls:
            kind = 'price'
        elif 'number' in cls:
            kind = 'number'
        elif 'requirements' in cls:
            kind = 'requirements'
            self.cur['requirements'].append('')
        elif 'description' in cls:
            kind = 'description'
            self.cur['descriptions'].append('')
        elif 'points' in cls:
            kind = 'points'
        self.stack.append((tag, kind))

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == 'li':
            self.li_depth -= 1
            if self.li_depth <= 0:
                self._finish()
                return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i]
                break

    def handle_data(self, data):
        if self.cur is None:
            return
        kinds = [k for _, k in self.stack]
        if 'description' in kinds:
            self.cur['descriptions'][-1] += data
        elif 'requirements' in kinds:
            self.cur['requirements'][-1] += data
        elif 'title' in kinds:
            self.cur['title'] += data
        elif 'price' in kinds:
            self.cur['price'] += data
        elif 'number' in kinds:
            self.cur['number'] += data
        elif 'points' in kinds:
            self.cur['points'] += data
        elif ws(data):
            self.cur['other'].append(ws(data))

    def _finish(self):
        c, self.cur = self.cur, None
        typ = next((TYPE_CLASSES[x] for x in c['classes'] if x in TYPE_CLASSES),
                   'unknown')
        name = ws(c['title'])
        text = ws(' '.join(d for d in (ws(x) for x in c['descriptions']) if d))
        rec = {
            'name': name,
            'number': ws(c['number']).lstrip('#') or None,
            'cost': ws(c['price']) or None,
            'type': typ,
            'expansion': next((EXP_CLASSES[x] for x in c['classes']
                               if x in EXP_CLASSES), 'unknown'),
            'tags': sorted({TAG_CLASSES[x] for x in c['classes']
                            if x in TAG_CLASSES} - {'none'}),
            'requirement': ws(' '.join(c['requirements'])) or None,
            'vp': ws(c['points']) or None,
            'text': text or TEXT_OVERRIDES.get(name.lower(), ''),
        }
        self.cards.append(rec)


def main():
    if len(sys.argv) > 1:
        html = open(sys.argv[1]).read()
    else:
        html = urllib.request.urlopen(SOURCE_URL).read().decode('utf-8')
    p = CardParser()
    p.feed(html)
    if p.cur is not None:
        p._finish()
    keep = [c for c in p.cards
            if c['name'] and c['type'] in
            ('automated', 'active', 'event', 'prelude')]
    keep.sort(key=lambda c: c['name'].lower())
    dupes = {}
    for c in keep:
        dupes.setdefault((c['name'].lower(), c['type']), []).append(c)
    for k, v in dupes.items():
        if len(v) > 1:
            print(f"note: duplicate entry kept: {k}", file=sys.stderr)
    json.dump(keep, open('cards.json', 'w'), indent=1, ensure_ascii=False)
    from collections import Counter
    print(f"wrote cards.json: {len(keep)} cards",
          dict(Counter(c['type'] for c in keep)))


if __name__ == '__main__':
    main()
