"""Measure the search behind suggest_tags: how often a tag that fits is near the top.

Three lists of ideas, each with the tags that would do (any one counts as a hit):

- SCENES: 18 mixed ideas. Two are in Portuguese, as a stress test: the search reads
  English, and agents write English to it.
- FACES_AND_POSES: 40 expressions, poses and gestures. The weights were chosen on this
  list and SCENES.
- HELD_OUT: 40 more, written before the weights were chosen and not used to choose them.

    uv run python scripts/eval_tag_vocab.py            # misses only
    uv run python scripts/eval_tag_vocab.py --all
"""
from __future__ import annotations

import sys

from mcp_danbooru.tag_search import lex_norm, search

SCENES: list[tuple[str, list[str]]] = [
    ("soft god rays streaming through the trees", ["light_rays", "sunbeam", "dappled_sunlight"]),
    ("rim lighting outlining her hair", ["backlighting"]),
    ("warm golden hour glow", ["sunset", "sunlight"]),
    ("a girl peeking around the corner", ["peeking_out", "peeking"]),
    ("camera angled low, looking up at her", ["from_below"]),
    ("shot from a tilted, off-kilter angle", ["dutch_angle"]),
    ("she arches her back", ["arched_back"]),
    ("sitting with both legs folded to one side, japanese style", ["wariza"]),
    ("viewed from behind", ["from_behind"]),
    ("hand resting on her hip", ["hand_on_own_hip"]),
    ("two characters standing back to back", ["back-to-back"]),
    ("she straddles him on top, facing forward", ["cowgirl_position"]),
    ("a blank, emotionless expression", ["expressionless"]),
    ("a sly, knowing half-smile", ["smirk"]),
    ("dreamy out-of-focus background", ["blurry_background", "bokeh", "depth_of_field"]),
    ("tight close-up on her face", ["close-up", "portrait"]),
    ("garota espiando atras da quina", ["peeking_out", "peeking"]),
    ("luz de fundo contornando o cabelo", ["backlighting"]),
]

FACES_AND_POSES: list[tuple[str, list[str]]] = [
    ("smiling while holding back tears", ["sad smile", "happy tears", "crying with eyes open", "tearing up", "teardrop", "forced smile"]),
    ("smug grin", ["smug", "smirk", "doyagao"]),
    ("bored face, resting cheek on hand", ["head rest", "bored", "hand on own cheek", "hand on own face"]),
    ("puffed cheeks, sulking", ["pout", "puffy cheeks", ":t"]),
    ("mouth wide open in shock", ["surprised", "shocked", "open mouth", "wide-eyed", ":o", "shocked eyes"]),
    ("cat-like mouth smile", [":3", "cat mouth"]),
    ("disgusted look", ["disgust", "disdain", "scowl"]),
    ("looking down on someone with contempt", ["disdain", "shaded face", "looking down"]),
    ("winking with tongue out", [";p", "one eye closed"]),
    ("eyes squeezed shut", ["> <", "closed eyes"]),
    ("dead eyes, no emotion", ["empty eyes", "expressionless"]),
    ("embarrassed, whole face red", ["full-face blush", "embarrassed", "blush"]),
    ("gritting teeth in anger", ["clenched teeth", "angry"]),
    ("dizzy swirly eyes", ["@ @"]),
    ("evil villain smile", ["evil smile", "evil grin"]),
    ("sleepy half open eyes", ["half-closed eyes", "sleepy"]),
    ("exhausted, panting", ["exhausted", "heavy breathing", "tired"]),
    ("worried face", ["worried", "nervous", "furrowed brow"]),
    ("sitting with knees pulled to chest", ["knees to chest", "hugging own legs", "knees up"]),
    ("sitting with legs folded to each side like a W", ["wariza"]),
    ("formal japanese kneeling sit", ["seiza"]),
    ("cross-legged on the floor", ["indian style", "crossed legs"]),
    ("hands on hips confidently", ["hand on own hip", "hands on own hips"]),
    ("looking back over her shoulder", ["looking back"]),
    ("leaning against a wall", ["against wall", "leaning"]),
    ("arms crossed behind head", ["arms behind head"]),
    ("standing on one leg", ["standing on one leg"]),
    ("crouching low", ["squatting", "crouching"]),
    ("lying face down", ["on stomach"]),
    ("one hand reaching toward the viewer", ["reaching towards viewer", "reaching", "outstretched hand", "outstretched arm"]),
    ("making a heart with both hands", ["heart hands"]),
    ("finger on lips telling to be quiet", ["shushing", "finger to mouth"]),
    ("peace sign", ["v", "double v"]),
    ("lifting someone like a bride", ["princess carry"]),
    ("fighting stance", ["fighting stance"]),
    ("back arched, stretching", ["stretching", "arched back"]),
    ("pinning someone against the wall with a hand", ["kabedon"]),
    ("hiding her face with her hands", ["covering own face", "covering face"]),
    ("fixing hair behind ear", ["tucking hair", "adjusting hair", "hand in own hair", "hair tucking"]),
    ("bowing in apology", ["bowing", "dogeza", "prostration"]),
]

HELD_OUT: list[tuple[str, list[str]]] = [
    ("trying not to laugh", ["holding back laughter", "stifled laugh", "suppressed laughter", "laughing", "wavy mouth"]),
    ("face of someone about to cry", ["tearing up", "teardrop", "tears", "sad", "about to cry"]),
    ("proud, chin up, very self-satisfied", ["smug", "doyagao", "proud", "chin up"]),
    ("shy look away with red cheeks", ["blush", "averting eyes", "shy", "looking away", "embarrassed"]),
    ("jealous pouting", ["pout", "jealous", "yandere"]),
    ("crazy obsessed love stare", ["yandere", "crazy eyes", "crazy smile", "heart-shaped pupils"]),
    ("love struck with hearts in eyes", ["heart-shaped pupils", "heart in eye"]),
    ("sticking tongue out playfully", ["tongue out", ":p"]),
    ("unimpressed flat stare", ["jitome", "unamused", "half-closed eyes", "expressionless", "= ="]),
    ("terrified, pupils tiny", ["constricted pupils", "scared", "horrified", "fear"]),
    ("confused with a question mark", ["confused", "?"]),
    ("sigh of relief", ["sigh", "relieved"]),
    ("biting her lower lip", ["biting own lip", "lip biting"]),
    ("raising one eyebrow", ["raised eyebrow", "raised eyebrows"]),
    ("screaming in rage", ["screaming", "shouting", "angry", "rage", "furious"]),
    ("sparkling excited eyes", ["sparkling eyes", "+ +", "excited"]),
    ("nervous smile with sweat drop", ["nervous smile", "sweatdrop", "nervous"]),
    ("blowing a kiss", ["blowing kiss"]),
    ("yawning", ["yawning"]),
    ("fangs showing in a grin", ["fang", "fangs", "sharp teeth", "grin"]),
    ("sitting on the edge of the bed", ["on bed", "sitting"]),
    ("hugging a pillow", ["hugging object", "pillow hug"]),
    ("lying on her side, head propped on hand", ["on side", "head rest"]),
    ("legs dangling from a ledge", ["dangling legs", "legs over edge", "sitting on ledge", "feet dangling"]),
    ("on all fours", ["all fours"]),
    ("kneeling on one knee to propose", ["on one knee"]),
    ("squat with elbows on knees", ["squatting", "elbows on knees", "elbow on knee"]),
    ("arms spread wide in the wind", ["outstretched arms", "spread arms"]),
    ("military salute", ["salute"]),
    ("holding hands with fingers laced", ["interlocked fingers", "holding hands"]),
    ("resting head on someone's lap", ["lap pillow"]),
    ("patting someone's head", ["headpat"]),
    ("carrying a person on the back", ["piggyback"]),
    ("whispering into someone's ear", ["whispering"]),
    ("back to back standing", ["back-to-back"]),
    ("pointing at the viewer", ["pointing at viewer"]),
    ("thumbs up", ["thumbs up"]),
    ("lifting her skirt slightly to curtsy", ["curtsey", "skirt hold"]),
    ("jumping in the air", ["jumping", "midair"]),
    ("hands in pockets, slouching", ["hands in pockets", "hand in pocket", "slouching"]),
]

#: How many results count, by list.
LISTS = [("scenes", SCENES, 5), ("faces and poses", FACES_AND_POSES, 8), ("held out", HELD_OUT, 8)]


def hits(ideas: list[tuple[str, list[str]]], k: int, show: str | None = None) -> int:
    """How many ideas have a tag that fits in the first `k`. `show`: "all" or "misses"."""
    count = 0
    for concept, fits in ideas:
        got = search(concept, k=k)
        hit = bool({lex_norm(t) for t in got} & {lex_norm(t) for t in fits})
        count += hit
        if show == "all" or (show and not hit):
            print(f"  {'ok  ' if hit else 'miss'} {concept}: {', '.join(got)}")
    return count


def main() -> None:
    show = "all" if "--all" in sys.argv[1:] else "misses"
    for name, ideas, k in LISTS:
        print(f"{name}: {hits(ideas, k, show)}/{len(ideas)} in the first {k}")


if __name__ == "__main__":
    main()
