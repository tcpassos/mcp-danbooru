# mcp-danbooru

An MCP server that gives AI models Danbooru's tag vocabulary and its anime characters, for writing prompts for any image model that takes Danbooru tags.

## What it does

- **Tags:** checks that a tag exists (and gives the canonical spelling of an alias), finds tags by name or by a plain-language concept, and lists tags that often go together.
- **Characters:** given a character name or a set of visual traits, returns structured Danbooru tag strings ready to paste into an image prompt. It understands relationships between character variants, can split appearance from outfit tags, and guides the model when a tag is ambiguous.
- **Tagbook:** opens a page in the conversation where the person sees a picture of each tag, puts the ones they like together into a scene, with what goes with it, and sends the tags to the chat. It is also [public](https://huggingface.co/spaces/tcpassos/tagbook).

This repository was called `mcp-danbooru-characters` until version 0.2.0. Its `master` branch is frozen at 0.1.0 for installs that still name it; new work goes to `main`.

## Dataset

`data/characters.jsonl` has every character Danbooru uses in 20 posts or more, over 69,000: gender, looks, clothes, series and the character each one is a version of. `tagbook tags` counts them over the posts of Danbooru ([how](#the-characters)). A character seldom drawn alone has few looks or none, but always its name.

## Tag vocabulary search (`suggest_tags`)

`suggest_tags` finds the Danbooru tags for an idea said in plain English ("holding back tears", "camera angled low looking up"), and says what each one means and how many posts have it. It adds up three signals: the words of the idea in a tag's name, its Danbooru aliases and its wiki description (BM25), the similarity of the idea to that description (embeddings), and how common the tag is. `kind` (such as `expression` or `pose`) puts the tags filed under it first and leaves out those filed under another; most tags are filed under none, and these stay.

The embeddings and the shortened descriptions are precomputed into `data/tag_vocab/` (by `tagbook tags`, [below](#keeping-it-up-to-date)); at runtime only the query is embedded. `tests/eval_tag_vocab.py` measures the search on 98 ideas; run it before and after changing anything here.

**Credits / attribution**

- Tag descriptions: [**patvessel/danbooru-rag-G-v3**](https://huggingface.co/datasets/patvessel/danbooru-rag-G-v3) (licensed **CC-BY-SA-4.0**, as is the shortened copy in `data/tag_vocab/descriptions.json`), a cleaned form of the Danbooru tag wiki ([patvessel/danbooru-wiki-2606](https://huggingface.co/datasets/patvessel/danbooru-wiki-2606)). The texts of tags that dataset leaves out are read from the wiki itself, through its API, and belong to its contributors.
- Embedding model: [**sentence-transformers/all-MiniLM-L6-v2**](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2).
- Runtime embeddings via [**fastembed**](https://github.com/qdrant/fastembed) (ONNX, no PyTorch).

## Tag index (`check_tags`, `search_tags`)

`data/vocabulary/danbooru/` holds the Danbooru tag index (`tags.json`: general, character and series tags, with their aliases and former names), a taxonomy that files each tag under a kind (`taxonomy.json`), and the index description (`info.json`). They came from the easel plugin, which now leaves everything Danbooru to this server. The taxonomy comes from sections of the wiki's tag-group pages, chosen by hand in `PAGES` of `tools/src/tagbook_tools/taxonomy.py`. When one of those sections is gone from the wiki, the update stops before writing it, and `tagbook tags --only taxonomy --discover` shows what the sections are called now. A tag the wiki dropped is kept while the index still has it.

### Tag groups (`browse_tags`)

`groups.json` holds the tag groups of the Danbooru wiki, in the areas its [index](https://danbooru.donmai.us/wiki_pages/tag_groups) files them under and with the levels of its pages: sections inside sections, and tags listed below another tag (`glaring` below `angry`), which can be kinds of it or details that go with it. A tag is in every group and section that lists it, unlike in the taxonomy, which gives each tag one kind. Asked about one tag, `browse_tags` also says what it means, from `data/tag_vocab/descriptions.json`, which covers the tags of the groups however rare they are.

A group the wiki adds later comes in with the next update, and the report names it.

### Names and dates

The index follows Danbooru as it is today, and every tool answers with today's names. Danbooru renames tags, though, and an image model knows the names of when its training data was made: `china_dress` became `qipao` on 2026-07-22. So the index also has what each tag was called before, with the days, and `check_tags` takes a date:

| | today | `as_of="2025-09-30"` |
|---|---|---|
| `qipao` | `ok` | `alias`, use `china dress` |
| `china dress` | `alias`, use `qipao` | `ok` |
| `very long braid`, made in 2026 | `ok` | `alias`, use `long braid` |
| a tag made later, with no former name | `ok` | `too_new` |
| `night sky`, retired on 2025-12-30 | `retired` | `ok` |

The date belongs to the model, so it is for the model's guide to say, and for the agent to pass when it checks the tags of a prompt, as the last step. A model may follow the new name just as well, so compare a few pictures before asking for the date. Two limits: Danbooru records that a tag was renamed, not that it was split in two; and the post count is always today's.

### Tags used together (`get_related_tags`)

`related.sqlite` holds, for each tag, the tags it shares the most posts with (200 general ones, 40 series and 40 characters), counted over every Danbooru post of the file below. Two tags need only 3 posts in common, so rare tags have related tags too. The posts come from [one file of post metadata](https://huggingface.co/datasets/carterprince/danbooru-metadata) (CC0, 5 GB, downloaded once, pinned and checked); a tag newer than it has no related tags until the file is changed for a newer one. A tag Danbooru retired or emptied keeps the related tags it had.

## Keeping it up to date

One command, `tagbook`, updates the tags, the page and the pictures. Run it from a clone of this repository, with [uv](https://docs.astral.sh/uv/). Start with:

```bash
uv run tagbook status
```

It changes nothing. It says what is out of date, and ends with the next step.

| Command | What it does | It needs | It takes |
|---|---|---|---|
| `tagbook status` | what is out of date, and the next step | nothing; online, it compares with what is published | seconds |
| `tagbook show` | how a tag or a pair stands, such as `show "arms up, smile"`, or all that stand in one way | nothing | seconds |
| `tagbook tags` | reads Danbooru and updates all that comes from it | a home connection, 12 GB of memory | about 40 minutes, and 25 for each month of posts not read yet |
| `tagbook build` | applies the rules and makes the data of the page, without asking Danbooru anything | 9 GB of memory | 2 minutes |
| `tagbook sentences` | lists the tags with no sentence; `add`, `remove`, `check`, `look` and `prompt` work on them | nothing; `look`, the internet | seconds |
| `tagbook draw` | draws the missing pictures | ComfyUI | 9 s a picture on an RTX 3070 |
| `tagbook characters` | `data` makes the list and the filters of the page of the characters, `about` reads in the wiki who they are, `draw`, `views`, `batch` and `cut` its pictures, `serve` opens it, `publish` sends it to Hugging Face | ComfyUI for the pictures | seconds; 9 s a picture on an RTX 3070, and 28 s its views |
| `tagbook publish` | shows what changes on Hugging Face, asks, and sends the pictures and the page | an account that can write there | minutes |

Two more are for now and then: `tagbook pods` rents graphics cards, and `tagbook model` puts the model of the pictures in a ComfyUI. `--help` explains each one. In `tags`, `build`, `draw`, `characters draw`, `characters batch`, `characters publish`, `publish` and `model`, `--dry-run` only says what would change.

- **To update the tags:** `tags`, `build`, `publish`.
- **To change a rule:** edit `tagbook/rules.toml`, look at who enters and leaves with `build --dry-run`, then `build`, `draw`, which also takes the pictures of the tags that left off the list, and `publish`.
- **To draw new tags:** write their sentences, then `draw`, `build` and `publish`.
- **To draw characters:** `characters draw --top 500` draws, of the 500 with the most posts, those with no picture. Stopped, the same command goes on. A name, as in `characters draw "hakurei reimu"`, draws that one again: with `--seed 1` it is another picture, for with the same model and tags the same number gives the same one. The face and the back were of the front before and leave, so draw them again with `views`. `--remove` takes a character's pictures off the page, and only its name draws it again; `publish` then needs `--take-away`. Do none of this while a batch runs: each would write over the list of the other. `characters views` then draws the face and the back of all that lack them, for the sheets. The face is the one of the front drawn over larger; the back is a guess of the model, so look at each: `views "hakurei reimu" --only back --seed 1` tries another, and `--remove` takes it off the page. The backs need the custom node `AnimaRoleRefKVApply` and `anima-role-ref-kv-v2.0.safetensors`, whose license is not for commercial use. `characters serve` opens the page on this computer, with what is in `characters/data`. The ground is taken off each picture as it is drawn, also between locks of hair; `characters cut`, with names or for all, does only that again from the pictures in `build/characters`.
- **To draw many characters:** `characters batch --top 1000 --known-until 2025-09-30` draws the front, the face and the back that are lacking, on several machines at once: each `--url`, or with `--pod` the cards of `tagbook pods`. `--views front face`, or `--views front`, draws only these, and the same command with others adds them another day; what there is stays as it is. `--people` passes over those the data does not know to be a girl or a boy, such as robots and Pokémon, which often come out wrong when they are little known. The face and the back are drawn from the original of the front, in `build/characters`; `characters publish` keeps a copy of the originals in the dataset. Nobody looks at them. Only the cutting is checked (`judge.py`): one where the character is not whole, is not alone or did not come off the ground is drawn again with another seed, up to three times, and then left out. It does not see what the picture shows, such as clothes that are too tight: look at some before publishing, and take off the wrong ones with `characters views NAME --only back --remove`. `build/characters/left out` has what it refused and `build/characters/batch.json` why. Stopped, the same command goes on. To rent the cards: `pods start --community` takes the cheaper machines of other people first, which can stop at any time, and the usual ones when there are no more.
- **From rented cards to the Space**, in order:

  ```
  uv run tagbook pods price --cards 4 --hours 2.5 --community
  uv run tagbook pods start --cards 4 --hours 2.5 --up-to-dollars 10 --community
  uv run tagbook pods status                              # again until all are ready, some 10 minutes
  uv run tagbook characters batch --top 1000 --known-until 2025-09-30 --pod   # stopped, the same command goes on
  uv run tagbook pods stop                                # always, also when something went wrong
  uv run tagbook characters serve                         # look at some of them
  uv run tagbook characters publish --dry-run
  uv run tagbook characters publish                       # asks, and sends the pictures and the page
  ```

  From `start` to `stop` it costs money. `--hours` is when the pods delete themselves, and `--up-to-dollars` the most you accept: when it could cost more, nothing is rented. It needs `RUNPOD_API_KEY`, and the login of Hugging Face to publish.
- **When a model does not know a character:** `characters batch` needs `--known-until`, the day until when the model knows the characters of Danbooru, and passes over those that came later. It has no usual value: the command shows what the model declares, which is in `tagbook/pictures.toml` with the day somebody looked, so that you see whether there is a newer version. A model can know less than it declares. A character that only changed its name is not a new one. One drawn without the model knowing it comes from its tags alone, and the sheet says so. An older character with few posts can be as little known, and no day says that.
- **When a newer model comes:** change the model and `known_until` in `tagbook/pictures.toml`, and `characters batch --top 11000 --known-until <its day> --redraw-recent` draws again only those the model of before did not know and the new one does, with the views they have; `--dry-run` says how many. A picture that comes out badly cut leaves the one of before. `characters/data/made.json` has the day and the model of each front. The Tagbook is drawn with the same model: to change it asks for its pictures again too.
- **To say who the characters are:** `characters about` reads their pages of the Danbooru wiki, in about five minutes, and writes the first sentences of each for the sheets. It keeps what it read in `build/about.json`; `--again` reads all anew. Sentences the wiki marks as spoilers do not enter, nor those with a word of a list (`about.py`) on sex or the body, which is no more than a list. The texts are of the contributors of the wiki, and the sheet has the link to the page of each.
- **To publish the characters:** `characters publish --dry-run` says what changes, and `characters publish` asks and sends `characters/data` to a [dataset](https://huggingface.co/datasets/tcpassos/danbooru-characters) and the page, `characters/`, to a [Space](https://huggingface.co/spaces/tcpassos/danbooru-characters). It makes both the first time. Many new pictures go in parts, before the list that makes the page show them: if it fails, the same command goes on. The originals of what is on the page go last, to `originals/`, and what was left out or taken off does not go. On another computer, `characters fetch` brings all that it lacks and replaces nothing; draw on one computer at a time, for the lists do not join. The pictures are not in git, so send from the computer that has them all: it stops when the dataset has one that is not here.

Three files are written by hand, all in `tagbook/`: `rules.toml` says which tags enter, `sentences.txt` how each one is drawn, and `pictures.toml` who is drawn, with which model and which pairs. The commands write the others, there and in `data/`.

`tags` and `build` use a file with the tags of every post (5 GB, downloaded once). The code is in [`tools/`](tools), a package of its own that installing the server does not bring.

### What `tagbook tags` updates

It brings the index up to today: tags that are new, renamed (the former name becomes an alias, with the day) or retired (the tag stays, with the day). No tag the index had is lost; an alias goes when Danbooru deletes it. Then come, in this order, the groups of the wiki, the kinds of the tags, what they mean, the tags used together and what only the Tagbook uses. Last but one, the characters are described anew.

It starts only when `data/` and `tagbook/` have nothing uncommitted, so that a run that fails can be undone. If it stops halfway, `status` says how to go on or go back. `--only` runs one part (after `index`, all the others have to follow), and `--dry-run` reads the tags and only says what would change. The meanings that only the Tagbook uses are all read again, as the wiki is edited; `--new-meanings` asks only for those never asked for, which is what a change of the rules needs: `tagbook tags --only wiki --new-meanings`. The report stays in `build/tags.md`: read it and the diff before committing, use it as the pull request description, and tag a release after the merge. Run it from a home connection: Danbooru's Cloudflare often turns away cloud servers.

### The characters

`characters.jsonl` is made by the part `cast` of `tagbook tags`, from the posts file and the posts made after it, which it reads from the API, one request a second for 200 posts: about 25 minutes for each month since the file. They stay in the cache folder, so the next run asks only for what is new, and one cut short goes on. Posts of the last seven days wait for another run, for their tags are still being added.

| Field | A tag enters when |
|---|---|
| `characteristics`, `clothing` | it is of the kind appearance or garment in `taxonomy.json`, and 35% (looks) or 15% (clothes) of the posts where the character is alone have it, and at least 3. Alone is with `solo` and no other character tag; when fewer than 10 posts are so, all those with `solo` count |
| `gender` | half of those posts have `1girl` or `1boy`, and not the other too; empty for a robot or an animal |
| `copyright` | half of all the posts of the character have the series; one comes before the wider one it is part of |
| `parents` | Danbooru says the character implies that one, as `yuki_miku` implies `hatsune_miku` |

A look or a garment missing from many characters is a tag without a kind: add its section of the wiki to `PAGES`, or the tag to `CURATED`, in `tools/src/tagbook_tools/taxonomy.py`. What implies a look or a garment is one too, so `white_dress` follows `dress`. The page of the characters shows those with 100 posts or more; the tools know all.

### Tagbook page

`tagbook build` makes the data of a page that shows the tags that involve people by group, with their meaning and what they go with. The same commit gives the same bytes, and the fingerprint it prints tells whether two builds agree.

A new tag shows its meaning and no picture, until one is drawn. A renamed one keeps its picture: `tagbook tags` also gives the sentences and the pictures the name of today.

The page itself is [`page/`](page), plain HTML, CSS and JavaScript with no build step. It reads this data and the pictures from the dataset on Hugging Face that its `<meta name="dataset">` names, and is a static Space there: [Tagbook](https://huggingface.co/spaces/tcpassos/tagbook).

**In a chat**, `open_tagbook` opens the same page as an [MCP App](https://modelcontextprotocol.io/extensions/apps/overview): the package has `page/` inside, and `src/mcp_danbooru/tagbook_page.py` puts its files in one HTML document, with `page/chat.js`, which talks to the chat program. The page takes the chat's language and sends the choice to it. The data and the pictures come from the dataset, which the page's content policy names. Where the program does not let them load, the page gives the link to the public one. `open_characters` does the same with `characters/`, and works once the characters are published.

**Which tags enter the page** is decided by [`tagbook/rules.toml`](tagbook/rules.toml), a list of rules in one format:

```toml
[[rule]]
name = "about people"
include = { in = "people" }
```

A tag goes down the list and the first rule it meets includes or excludes it; one that meets none is left out. The top of the file says what a rule can ask. As it is, a tag has to be used enough, not sexualize children and involve people: "holding laptop" enters, "laptop" does not. Which groups are about people is a list in the same file, with whole areas of the wiki (body, attire, sex) and single groups. A new group in another area stays out until it is added there; the report names the groups in no list. `[hidden]`, in the same file, takes a group off the menu of the page and leaves its tags in the other groups they are in.

After changing the file, `tagbook build --dry-run` says in seconds which tags enter and leave, and by which rule. Three kinds of tags never get this far: characters and series in no group (`Tree` in `page.py`), and artist and meta tags, which the index does not hold (`CATEGORIES` in `index.py`). None of this touches the search tools, which see every tag.

A tag the wiki files nowhere is placed near a wiki group. `[[place]]` in the same file, the first rule it meets, chooses that group: a uniform, a hat, holding something. A kind of that tag follows it. The others take the group whose tags mean the closest, never a group the wiki marks explicit, or stay with no group. A place rule may name an explicit group when the last word of the tag is the one the wiki already files there. A tag about the young is not placed in such a group. A guess of Holding tags counts only when the name starts with holding. The page shows a placed tag in that wiki group, in a section of its own, "Near this group", and leaves the others in "No group". Of the groups a tag is in, the page shows it under the smallest, except Character count when it is also in a group of the body: that group lists breasts and penis to say how to count them.

### Tagbook pictures

A tag is drawn from one sentence, which says what it looks like on anyone. The people, what they wear and the model are in [`tagbook/pictures.toml`](tagbook/pictures.toml); the sentences, one line a tag, in [`tagbook/sentences.txt`](tagbook/sentences.txt). A new person needs no new sentence.

```bash
uv run tagbook sentences                    # the tags with no sentence, the most used first
uv run tagbook sentences look "haramaki"    # what a tag looks like, in posts of Danbooru
uv run tagbook sentences add lines.txt      # checks new lines and puts them in
uv run tagbook draw --dry-run               # what is to be drawn, and why
uv run tagbook draw                         # draws it with ComfyUI
```

A tag or a pair that is better without a picture has `-` for a sentence. To take it off:

```bash
uv run tagbook show --where no-picture --group Hands    # which have it; also --rule, --like and --min-posts
uv run tagbook sentences remove --group Hands           # takes it off them; the same filters, or names: "split, standing"
```

A picture that was drawn and stayed wrong keeps its sentence, marked with `? `. `draw` does not ask for it. To try again later:

```bash
uv run tagbook sentences fail "drop-shaped pupils"      # marks it; the same filters as remove
uv run tagbook show --where failed                      # which have it
uv run tagbook sentences retry "drop-shaped pupils"     # takes the mark off; `draw` asks for the picture again
```

The filters are the group in the page, the name of the rule of `rules.toml` that decided the tag (`--rule "a kind of person"`), the name (`--like standing`, `--like "holding *"`, or `--like ","` for the pairs) and the posts (`--min-posts 1000`). A tag has to pass all that are given, and a pair passes with either of its tags, but needs the posts in both.

To give them a sentence instead, save that list to a file, write the sentences in it and `sentences add` it.

With no line, a tag waits for a sentence and a pair is drawn from the lines of its two tags, when both have one. The other lists of `--where` are `in-page`, `failed`, `to-draw`, `cannot-draw` (suggested pairs that their lines do not let be drawn, and why) and `left-out` (tags the rules leave out, and by which).

The model, with where each file comes from, is in `pictures.toml` too, and `tagbook model <ComfyUI folder>` installs it, with `--characters` also what the pictures of the characters need. For many pictures, `tagbook pods` rents graphics cards on Runpod, up to a price you give, and `draw --pod` and `characters batch --pod` use them.

Only what is missing or changed is drawn: `tagbook/pictures.json`, which `draw` writes, keeps what each picture was made of. The pictures go to `pictures/`, which is not in git, and `tagbook publish` sends the new ones to the [dataset on Hugging Face](https://huggingface.co/datasets/tcpassos/danbooru-tag-pictures). A sexual tag is drawn like any other, with `explicit` in the prompt instead of `safe`. A male sex tag that does not take the woman as its target is left for a man, and has no picture while only she is drawn. When the tag is a penis on her and the man's face is not the tag, the picture is from his eyes: only she is seen, with the penis from the viewer.

**With an AI agent**, ask it to "update the tags and generate the new pictures". The steps, and the guide for writing a sentence, are the skill in [`.agents/skills/update-tagbook`](.agents/skills/update-tagbook/SKILL.md), which Claude Code, Codex, Cursor and others find by themselves.

## Tools

| Tool | Description |
|---|---|
| `get_character_tags(tag)` | Exact lookup by Danbooru tag name. Returns `character_tag` and `prompt_tags`. |
| `search_characters(query, max_results)` | Fuzzy search by name or series. Ranked by relevance and popularity. |
| `find_characters_by_trait(traits, max_results)` | Search by visual traits (e.g. `"1girl, blue hair, twintails"`). Suggests similar tags when a trait is not found. |
| `get_character_appearance(name)` | Returns gender + characteristics only (no outfit). |
| `get_character_outfit(name)` | Returns clothing tags only. |
| `get_character_variants(name, max_results)` | Lists costume/form variants of a character. |
| `list_series_characters(series, max_results)` | Lists all characters from a franchise, sorted by popularity. |
| `check_tags(tags, as_of)` | Checks a list of tags against Danbooru as it is today, or [as it was on a date](#names-and-dates): `ok` with category, kind and post count, `alias` with the tag to write, `retired`, `too_new`, `not_found` with suggestions, or `not_checked` for quality/rating/artist tags. |
| `search_tags(query, kind, limit)` | Finds tags whose names hold the query words, most common first, optionally narrowed to a category or a kind (appearance, garment, pose, expression, framing, lighting, background, ...). |
| `suggest_tags(concept, max_results, kind)` | Finds the tags for an idea in plain English (e.g. `"holding back tears"`), by meaning, optionally preferring one kind. Each comes with its post count and what it means. |
| `open_tagbook(idea, tags)` | Opens the [Tagbook](https://huggingface.co/spaces/tcpassos/tagbook) in the conversation, at the tags for an idea, for the person to see a picture of each and choose. The choice comes back as a message. Without MCP Apps, it gives the link. |
| `open_characters(name, traits, series)` | Opens the page of the characters in the conversation, at the sheet of one or at those with the given traits and series, for the person to choose by looking. The prompt of the chosen one comes back as a message. Without MCP Apps, it gives the link. |
| `browse_tags(group, section, tag)` | Looks through Danbooru's tag groups: every group, the sections of one, the tags of a section with their levels, or what a tag means, where it is filed and the tags below it. |
| `get_related_tags(tags, ...)` | Returns Danbooru tags that co-occur with the input tag(s), most posts in common first. |

## Prompts

| Prompt | Description |
|---|---|
| `generate_image_prompt(character_name, extra_tags)` | Guided workflow to build a finished prompt for a character. |
| `find_character_for_scene(scene_description, preferred_series, max_results)` | Guided workflow to find a character matching a scene description. |

## Installation

### Option A — run directly with `uvx` (recommended)

```bash
uvx --from git+https://github.com/tcpassos/mcp-danbooru@v0.8.0 mcp-danbooru
```

### Option B — install from source

```bash
git clone https://github.com/tcpassos/mcp-danbooru
cd mcp-danbooru
pip install -e .
mcp-danbooru
```

With uv, `uv run --no-dev mcp-danbooru` runs it without installing what [keeps the data up to date](#keeping-it-up-to-date).

## MCP client configuration

Add the server to your MCP client config (e.g. Claude Desktop `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "danbooru": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/tcpassos/mcp-danbooru@v0.8.0",
        "mcp-danbooru"
      ]
    }
  }
}
```

Or if running from a local install:

```json
{
  "mcpServers": {
    "danbooru": {
      "command": "mcp-danbooru"
    }
  }
}
```

### Over HTTP

stdio is the default. To serve the tools to a client in another process or machine (a
chat UI such as Open WebUI, for example), use streamable HTTP:

```bash
DANBOORU_TRANSPORT=http DANBOORU_HTTP_HOST=0.0.0.0 DANBOORU_HTTP_PORT=8766 \
DANBOORU_HTTP_TOKEN=<token> mcp-danbooru
```

The endpoint is `http://<host>:<port>/mcp`, and every request must carry
`Authorization: Bearer <token>`. A server bound to anything other than `127.0.0.1`,
`localhost` or `::1` refuses to start without a token, and a token shorter than 24
characters is refused. Generate one with
`python -c "import secrets; print(secrets.token_urlsafe(32))"`.

| Variable | Default | Meaning |
|---|---|---|
| `DANBOORU_TRANSPORT` | `stdio` | `stdio` or `http` |
| `DANBOORU_HTTP_HOST` | `127.0.0.1` | Bind address |
| `DANBOORU_HTTP_PORT` | `8766` | Port |
| `DANBOORU_HTTP_TOKEN` | — | Bearer token; required unless bound to loopback |

## Usage example

Ask your AI assistant:

> "Generate a prompt for Hatsune Miku"

The model will call `generate_image_prompt("hatsune miku")`, follow the workflow steps, and return:

```
masterpiece, best quality, absurdres, hatsune miku, vocaloid, 1girl, long hair, twintails, aqua hair, aqua eyes, detached sleeves, thighhighs, skirt
```

> "Find me a character with purple hair and purple eyes from the Fate series"

The model will call `find_character_for_scene`, extract traits, call `find_characters_by_trait`, cross-reference with `list_series_characters("fate")`, and present the top matches.

## License

MIT
