# -*- coding: utf-8 -*-
"""Operações de imagem usadas pelo editor, só com numpy e GDAL (o QGIS do Windows não traz o OpenCV)."""
import numpy as np
from osgeo import gdal


def ler_rgb(caminho):
    ds = gdal.Open(caminho)
    if ds is None:
        raise RuntimeError(f"não foi possível abrir {caminho}")
    return np.dstack([ds.GetRasterBand(b).ReadAsArray() for b in (1, 2, 3)])


def integral(a):
    """Imagem integral com uma linha e uma coluna de zeros na frente."""
    s = np.zeros((a.shape[0] + 1, a.shape[1] + 1), np.int32)
    np.cumsum(a, axis=0, dtype=np.int32, out=s[1:, 1:])
    np.cumsum(s[1:, 1:], axis=1, out=s[1:, 1:])
    return s


def abertura(a, n):
    """Mantém só as manchas onde cabe um quadrado de n x n."""
    ii = integral(a)
    cabe = (ii[n:, n:] - ii[:-n, n:] - ii[n:, :-n] + ii[:-n, :-n]) == n * n
    ii = integral(np.pad(cabe.astype(np.uint8), n - 1))
    return ((ii[n:, n:] - ii[:-n, n:] - ii[n:, :-n] + ii[:-n, :-n]) > 0).astype(np.uint8)


def dilatar(mascara, r):
    """Alarga a máscara com um disco de raio r pixels."""
    m = mascara.astype(bool)
    H, W = m.shape
    saida = m.copy()
    for dy in range(-r, r + 1):
        meio = int(round(r * (max(0, r * r - dy * dy) ** 0.5) / r))
        for dx in range(-meio, meio + 1):
            saida[max(0, dy):H + min(0, dy), max(0, dx):W + min(0, dx)] |= \
                m[max(0, -dy):H + min(0, -dy), max(0, -dx):W + min(0, -dx)]
    return saida
