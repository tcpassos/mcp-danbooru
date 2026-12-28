"""Says whether a picture of a character was cut well, for those that nobody looks at (batch.py).

It only knows the shape: whether one character is there, whole and off the ground. What the picture shows, such as
clothes that are too tight or a back that is not one, it does not see.
"""
from __future__ import annotations

#: Of the picture: the least and the most the character can cover, and the part of its height a standing one has.
COVERS, TALL = (.04, .7), .6
#: Of the character: the largest second piece, and the part that is neither in nor out of the cutting.
SECOND, UNSURE = .08, .2
#: The part of a side of the picture that a character going out of it touches. The remover leaves specks there.
TOUCHES = .015


def badly_cut(view: str, mask) -> str:
    """Why this cutting is not to be shown, or nothing. The mask is white on the character."""
    import numpy as np
    from scipy import ndimage as nd

    alpha = np.asarray(mask).astype(np.float32) / 255
    solid = alpha > .5
    covers = solid.mean()
    if view == "face":   # it is cut by the picture on purpose
        return "" if covers >= COVERS[0] else "nobody was found"
    if not COVERS[0] <= covers <= COVERS[1]:
        return f"the character covers {covers:.0%} of the picture"
    rows = np.nonzero(solid.any(1))[0]
    if (tall := (rows[-1] - rows[0] + 1) / len(alpha)) < TALL:
        return f"the character has {tall:.0%} of the height"
    label, _ = nd.label(nd.binary_dilation(solid, iterations=2))
    count = np.bincount(label.ravel())
    count[0] = 0
    body = solid & (label == count.argmax())
    if max(side.mean() for side in (body[1], body[-2], body[:, 1], body[:, -2])) > TOUCHES:
        return "the character goes out of the picture"
    size = np.sort(count)[::-1]
    if size[1] > SECOND * size[0]:
        return f"another piece, {size[1] / size[0]:.0%} of the first"
    if (unsure := ((alpha > .1) & (alpha < .9)).sum() / solid.sum()) > UNSURE:
        return f"the cutting is not sure of {unsure:.0%}"
    return ""
