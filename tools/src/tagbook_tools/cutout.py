"""Cuts the flat green or blue ground off a picture that was drawn to be cut.

The ground is never one exact color: it gets lighter to a side, darker in a shadow, and shows
between the limbs. So its color is estimated for each pixel, from the pixels that surely are ground."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage as nd

#: Pixels of the subject taken out, in a picture of about a million, from which the cut is not good.
TOO_MUCH = 17000
#: How big a loose piece is, beside the biggest, to belong to the subject.
PIECE = .02


@dataclass
class Cut:
    picture: Image.Image
    #: The sides of the picture that cut the subject, its biggest piece: "" for none, "r" or "lr".
    side: str
    #: How many pixels went away in solid pieces without being the color of the ground: clothes close
    #: to it, or what is seen through a glass.
    lost: int

    @property
    def good(self) -> bool:
        return self.lost < TOO_MUCH


def cut(picture: Image.Image, ground: str, feet: bool) -> Cut:
    """`feet`: the subject stands on the ground, which has its shadow."""
    picture = picture.convert("RGB")
    blue = ground == "blue"
    if blue:   # the rest is worked out for green
        picture = _swapped(picture)
    found = _green(np.asarray(picture).astype(np.float32), feet, blue)
    if blue:
        found.picture = _swapped(found.picture)
    if found.side == "l":   # the page puts a cut side against its right frame
        found.picture, found.side = ImageOps.mirror(found.picture), "r"
    return found


def _swapped(picture: Image.Image) -> Image.Image:
    red, green, blue, *alpha = picture.split()
    return Image.merge(picture.mode, (red, blue, green, *alpha))


def _ground(a: np.ndarray, sure: np.ndarray) -> np.ndarray:
    """The color of the ground at every pixel: a smooth surface over the ones that surely are."""
    h, w = sure.shape
    y, x = np.mgrid[0:h, 0:w]
    y, x = y / h - .5, x / w - .5
    terms = np.stack([np.ones_like(x), x, y, x * x, y * y, x * y], -1)
    some = np.zeros_like(sure)
    some[::6, ::6] = True
    some &= sure
    points, colors = terms[some], a[some]
    for _ in range(4):
        fit = np.linalg.lstsq(points, colors, rcond=None)[0]
        off = np.abs(colors - points @ fit).max(1)
        near = off < max(12, np.percentile(off, 75))
        points, colors = points[near], colors[near]
    return np.clip(terms @ fit, 0, 255)


def _is_gap(off: np.ndarray) -> bool:
    """Whether an island of green is ground seen between the limbs: as green, or in a shadow. The
    shine of dark hair is bluer than the ground."""
    return np.abs(off).max() < 12 or (np.abs(off).max() < 32 and off[2] < 0)


def _green(a: np.ndarray, feet: bool, blue: bool) -> Cut:
    red, green, other = a[..., 0], a[..., 1], a[..., 2]
    greener = green - np.maximum(red, other)
    h, w = green.shape
    rim = np.zeros(green.shape, bool)
    rim[:, [0, -1]] = rim[0] = True

    corners = np.median(np.concatenate([a[:200, :60].reshape(-1, 3), a[:200, -60:].reshape(-1, 3)]), 0)
    sure = nd.binary_propagation(rim & (greener > .1 * green),
                                 mask=(greener > .1 * green) & (green > .7 * corners[1]))
    ground = _ground(a, nd.binary_erosion(sure, iterations=2))
    ratio = (ground[..., 1] - np.maximum(ground[..., 0], ground[..., 2])) / np.maximum(ground[..., 1], 1)
    clear = np.clip(greener / np.maximum(ratio * ground[..., 1], 12), 0, 1)

    # On blue, dark shirts and jeans must not count as ground.
    like = (greener > np.minimum(.13, .45 * ratio) * green) & (green > np.maximum(55, .55 * blue * ground[..., 1]))
    low = np.zeros_like(like)   # a shadow on the floor turns teal: there a weaker green is enough
    low[int(h * .72):] = feet
    # It is far lighter than jeans, which have the hue of a blue one.
    like |= low & (greener > .04 * green) & (green > np.maximum(45, .6 * blue * ground[..., 1])) & (red < .75 * green)

    label, count = nd.label(nd.binary_opening(like, iterations=2))
    size = np.bincount(label.ravel())
    outside = set(np.unique(label[rim]).tolist())
    kept = [i for i in range(1, count + 1) if size[i] > 250
            and (i in outside or low[label == i].mean() > .5 or _is_gap(np.median((a - ground)[label == i], 0)))]
    solid = nd.binary_propagation(np.isin(label, kept), mask=like)
    near = nd.binary_dilation(solid, iterations=3)
    clear = np.where(near, np.clip((clear - .06) / .86, 0, 1), 0)
    clear = np.maximum(clear, nd.gaussian_filter(nd.binary_erosion(solid, iterations=1).astype(np.float32), .7) * near)
    alpha = 1 - clear
    color = np.where(near[..., None], (a - clear[..., None] * ground) / np.maximum(alpha, .15)[..., None], a)

    # The ground's light on hair and clothes goes to the mean of the other two colors.
    much = np.clip(greener / 12, 0, 1)
    if blue:   # only beside the ground: jeans stay blue
        much = (much * np.clip((30 - nd.distance_transform_edt(~solid)) / 18, 0, 1))[..., None]
        color = color * (1 - much) + much * np.minimum(color, .9 * color.mean(-1, keepdims=True))
    else:
        top = np.maximum(color[..., 0], color[..., 2])
        color[..., 1] = np.minimum(color[..., 1], top - much * (top - (color[..., 0] + color[..., 2]) / 2))

    label, _ = nd.label(alpha > .05)
    size = np.bincount(label.ravel())
    size[0] = 0
    # Two legs, a balloon with words or a floating sword are pieces of the subject; sparkles are not.
    biggest = label == size.argmax()
    alpha = np.where((size > PIECE * size.max())[label], alpha, 0)
    if not feet:   # crumbs of loose strands become noise around the head
        label, _ = nd.label(alpha > .35)
        crumb = (np.bincount(label.ravel()) < 900)[label] & (label > 0)
        alpha = np.where(crumb | (nd.binary_dilation(crumb, iterations=2) & (alpha < .35)), 0, alpha)

    # Not the loose hair and the soft edges, which are thin. Nor a shadow, which is the ground darker,
    # and on the floor also of a slightly other hue; but inside the subject it is dark clothes.
    gone = alpha < .3
    whole = nd.binary_closing(np.pad(~gone, 40), iterations=9)[40:-40, 40:-40]
    light = (a * ground).sum(2, keepdims=True) / np.maximum((ground * ground).sum(2, keepdims=True), 1)
    other_hue = np.abs(a - light * ground).max(2) > np.where(low, 40, 15)
    gone &= (np.abs(a - ground).max(2) > 30) & (other_hue | nd.binary_fill_holes(whole))
    lost = int(nd.binary_opening(gone, iterations=8).sum())

    made = Image.fromarray(np.dstack([np.clip(color, 0, 255), alpha * 255]).astype("uint8"), "RGBA")
    made = made.crop(Image.fromarray((alpha > .2).astype("uint8")).getbbox())
    side = "".join(name for name, x in (("l", 0), ("r", w - 1)) if (biggest & (alpha > .5))[:, x].sum() > .03 * h)
    return Cut(made, side, lost)
