#!/usr/bin/env python3
"""Sichtvergleich zweier Varianten (16.12.2026, Zauberbuch-Fix): gleiche Ansicht aus mehreren Läufen pixelweise vergleichen.
Aufruf: bildvergleich.py [--box x1,y1,x2,y2] [--diff AUSGABE.png] BILD_A1 [BILD_A2 …] -- BILD_B1 [BILD_B2 …]
Gibt für jedes Paar die mittlere absolute Abweichung (0–255) und den Anteil Pixel mit Abweichung > 24 aus – getrennt
für A–A, B–B (Rauschen durch Animationen/Partikel) und A–B. Ist A–B nicht größer als das Rauschen, sieht man keinen
Unterschied. Mit --diff: verstärktes Differenzbild des ersten A–B-Paars."""
import sys, itertools
from PIL import Image, ImageChops

a = sys.argv[1:]
box = None; diff = None
if '--box' in a: i = a.index('--box'); box = tuple(map(int, a[i + 1].split(','))); del a[i:i + 2]
if '--diff' in a: i = a.index('--diff'); diff = a[i + 1]; del a[i:i + 2]
k = a.index('--'); A, B = a[:k], a[k + 1:]

def lade(f):
    im = Image.open(f).convert('RGB')
    return im.crop(box) if box else im

def dkarte(x, y):
    r, g, b = ImageChops.difference(x, y).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)      # größte Kanalabweichung je Pixel

def abw(x, y):
    h = dkarte(x, y).histogram(); n = sum(h)
    return sum(i * c for i, c in enumerate(h)) / n, sum(h[25:]) / n * 100

bA, bB = [lade(f) for f in A], [lade(f) for f in B]
for name, paare in (('A–A', itertools.combinations(bA, 2)), ('B–B', itertools.combinations(bB, 2)),
                    ('A–B', itertools.product(bA, bB))):
    w = [abw(x, y) for x, y in paare]
    if w:
        print(f'{name}: {len(w):2d} Paare  mittlere Abw. {sum(m for m, _ in w) / len(w):5.2f} (max {max(m for m, _ in w):5.2f})  '
              f'Pixel > 24: {sum(p for _, p in w) / len(w):5.2f} % (max {max(p for _, p in w):5.2f} %)')
if diff and bA and bB:
    dkarte(bA[0], bB[0]).point(lambda v: min(255, v * 4)).save(diff); print('Differenzbild:', diff)
