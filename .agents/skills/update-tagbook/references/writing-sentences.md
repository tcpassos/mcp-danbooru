# Writing the sentences

One line a tag in `tagbook/sentences.txt`, in English, that draws the tag on any of the people of `tagbook/pictures.toml`. The same line serves a young woman and an old man, so it never says who the person is, unless the tag itself does.

```
tag | frame | gives way | who | background | sentence
holding umbrella | C | - | one | green | is holding umbrella, an open red umbrella over one shoulder.
underwater | U | top, legs, feet | one | none | floats underwater in {swim}, in clear blue sea with bubbles and rays of light.
```

The prompt is the person, then the sentence: "A beautiful adult woman ... with long hair ..., wearing a black t-shirt and dark blue jeans, **is holding umbrella, an open red umbrella over one shoulder.**" So the sentence starts with a verb, in small letters, and ends with a period.

## The parts

**tag**: exactly as `missing` lists it.

**frame**: the closest one where the tag is clear.

| | |
|---|---|
| `F` | face |
| `U` | waist up |
| `C` | down to the thighs |
| `B` | whole body, for poses and shoes |
| `L` | legs and feet only |
| `X` | one detail up close |
| `O` | nobody in the picture |

**gives way**: the parts of the person that the tag takes the place of, or `-`: `hair`, `bangs`, `beard`, `eyes`, `face`, `top`, `legs`, `feet`. The person's own is then left out of the prompt, so the sentence has to say what is there. A tag about hair needs `hair, bangs`; a dress needs `top, legs`; a shirt, `top`; shoes, `feet`.

One more can give way: `style`, the usual look of the pictures. Add it when the tag only exists in a simple drawing, such as eyes that are buttons or an X: the usual look draws normal eyes with a detail in the iris. The picture is then a cartoon, of the same person described in fewer words. Say what is there instead: "has two big thick black X marks in place of {their} eyes, with no iris and no eyelashes." It also helps when the tag is a small detail of the mouth, the pupil or the iris that the usual look ignores: try the usual look in `F` first, then `style` in `F`, before the close-up `X`. It is for one person, and never for a sexual tag.

**who**: `one`; `two` (a woman and a man); `same` (two of one sex); `pov` (the drawn person, and only a penis or a hand from the viewer); `group` (a crowd); `object` (nobody). `one:` and who alone can have it, when the tag says who the person is: a sex (`one:f`, `one:m`) or people of `pictures.toml` by name, for an age (`one:old-woman,old-man` for `old`). `missing` says the sex the posts show; the scripts already follow it, so write a sex only to correct it. Ages are never found by the scripts.

Ask it of each tag: would someone who searches it be surprised by this person? A young woman is wrong for `balding`, `groom` or `wrinkled skin`. She is right for what anyone can put on or do, even when the posts are mostly of men: `fake beard`, `suit`, `knight`. A person who does not fit is not drawn, and the page shows the picture of one who does, in grey, as soon as there is one. Until then the tag has only its meaning.

A penis, testicles or another male sex tag that is not about a woman, and does not take her as the target, is `one:m` or `-`. Do not draw it on the young woman. Tags that take her as the target (`penis on face`, `paizuri`, `penis on pussy`) stay on her, with the penis coming from the viewer in a `pov` picture, never from her body, unless the tag is futanari. Two men (`testicles touching`, `penises touching`) have no picture while only a woman is drawn: `-`.

**background**: `green`, which is cut off. `blue` when the subject is green. `white`, which is not cut off, when the subject is green or aqua and stands on the floor (`B`, `L`), since a shadow on blue has the color of clothes. `none` when the place is part of the tag (rain, underwater, a room): the picture then stays whole.

**sentence**: `-` alone for a tag that a picture cannot show. `? ` before the sentence when a picture was drawn and stayed wrong: the sentence is kept, and `draw` does not ask for it. `tagbook sentences fail` puts the mark on, and `tagbook sentences retry` takes it off.

## Slots

What changes from person to person is a slot. "Her hair" is wrong for half of them: write `{their} {hair_color} hair`.

| | |
|---|---|
| `{they}` `{them}` `{their}` | she or he, her or him, her or his |
| `{hair_color}` | the color of the person's hair |
| `{person}` `{other}` | the two of a picture of two: both are needed |
| `{o_they}` `{o_them}` `{o_their}` | the pronouns of the other one |

## Clothes

Everyone wears a t-shirt, jeans and sneakers unless the line says otherwise. Ask two things of each tag.

**Do the clothes hide it?** Then `top` or `legs` gives way to a slot:

| | |
|---|---|
| `{sleeveless}` | arms, shoulders, armpits |
| `{collared}` | ties, collars, things worn at the neck of a shirt |
| `{open_neck}` | collarbones, necklaces |
| `{short}` | thighs, knees, socks and stockings |

**Would anyone wear them there?** The place decides, even when the tag is not about clothes. Jeans underwater look like a mistake.

| | | |
|---|---|---|
| `{swim}` | sea, pool, underwater, beach games | `top, legs`, and `feet` when barefoot |
| `{sleep}` | in bed, asleep, waking up | `top, legs` |
| `{sport}` | gym, running, ball games, gymnastics | `top, legs` |
| `{warm}` | snow, ice, winter | `top` |
| `{formal}` | weddings, balls, galas | `top, legs` |

In a picture of two, dress both: `{swim}` for one and `{o_swim}` for the other.

When the place has its own outfit (a judo match, an astronaut, a chef) say it in words and let the parts give way. `add` stops at the words of `[places]` in `tagbook/pictures.toml` when the line keeps the everyday clothes. If they are right all the same ("tennis ball", held in one hand), put the tag in its `everyday` list. Add there any other word of a place you come across.

## What makes a good sentence

- **Name the tag, then say what it looks like.** "makes a shaka sign with one hand, thumb and little finger stretched out and the three middle fingers folded." The model may not know the tag, and it knows the description.
- **Describe what is seen**, not what it means or where it comes from. For a character's costume or a game's object, say its shapes and colors.
- **Draw the shape of a mouth in words.** Say its lines, points and curves, not a letter or a number it looks like: "like the number 3" writes a 3 on the face.
- **One subject, 10 to 25 words.** Every extra object takes attention from the tag.
- **Say which one**: which hand, which side, how many, what color. Give a color to everything that has none, and never green on a green background.
- **Hands need a place.** "both hands raised in front of the chest" for gloves, nails and rings.
- **Nothing contradicts the frame.** No shoes in `U`, no whole pose in `F`.
- **Tags that are close need to differ.** Before writing "head tilt", see how the lines of its neighbors are: `grep` them.
- Do not copy the meaning's words when they talk about tagging ("use this tag when").
- Read the meaning. A name can look like another word: `ohogao` is a crossed-eye orgasm face, not a haughty laugh.
- A sex act or a sex position is that act, nude unless the tag is about clothes, with the bodies in the pose. Pajamas, jeans or a hug are not the tag. The prompt of a sexual tag asks for `explicit`, not `safe`.
- In a picture of two, `{person}` is the one drawn, now a young woman, and `{other}` is the man. The penis belongs to `{other}` unless the tag says otherwise. Say both are nude when the clothes would hide the act: the other person then loses the everyday clothes too.
- When the tag is a penis on or at the drawn person, and the other person's face is not the tag, use `pov`: the penis comes from the viewer, and the boy's face stays out of the picture. Sex positions still need both bodies, so they stay `two`.
- `another's` is the other person's body. Name whose hand and whose body: `{person}` squeezes `{other}`'s breast, not `{person}`'s own.

## When in doubt, look

```bash
uv run tagbook sentences look "haramaki"
```

It prints the whole meaning and the tags that go with this one, and leaves a sheet of six posts in `build/look/`. Open the sheet.

- Use it when the meaning does not say what the thing looks like, or when a picture came out with the wrong shape. Most tags do not need it, and each one takes several requests to a public site: never run it over a whole list.
- Take from the posts only what repeats: the shape, where it sits, how it is held, the usual color. Not the character, the clothes, the scene or the style of one of them.
- The sheets are other people's art, only to look at. They stay in `build/`, out of git and of the dataset.
- When the sentence already says the right shape and the picture is still wrong, the model cannot draw it: try other words once, then write `-`.

## Two tags together

A pair, such as `arms up, smile`, is drawn from the lines of both tags, in the wider of their frames. Write a line for it only to correct its picture: the name is both tags in alphabetical order, joined by a comma, and the rest is a line like any other, with its own `style` when one of the tags has it. Say both things in one sentence, with what went wrong said plainly:

```
arms up, crying | C | - | one | green | raises both arms straight above {their} head, with tears running down {their} cheeks.
```

When the two cannot be in one picture, or it came out wrong twice, leave it without one: `:d, closed mouth | - | - | one | none | -`.

## What is not drawn
- No real person, and no text to be read beyond a word or two.
