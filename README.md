# mcp-danbooru

An MCP server that gives AI models Danbooru's tag vocabulary and its anime characters, for writing prompts for booru-trained image models such as Anima.

## What it does

- **Tags:** checks that a tag exists (and gives the canonical spelling of an alias), finds tags by name or by a plain-language concept, and lists tags that often go together.
- **Characters:** given a character name or a set of visual traits, returns structured Danbooru tag strings ready to paste into an image prompt. It understands relationships between character variants, can split appearance from outfit tags, and guides the model when a tag is ambiguous.

This repository was called `mcp-danbooru-characters` until version 0.2.0. Its `master` branch is frozen at 0.1.0 for installs that still name it; new work goes to `main`.

## Dataset

Character data comes from the [booru-characters](https://huggingface.co/datasets/Sn0w123/booru-characters) dataset by **Sn0w123** on Hugging Face. It contains 21,000+ structured Danbooru character entries with gender, characteristics, clothing, copyright, and relationship graph fields.

## Tag vocabulary search (`suggest_tags`)

`suggest_tags` finds the tags the image model was trained on for an idea said in plain English ("holding back tears", "camera angled low looking up"), and says what each one means and how many posts have it. It adds up three signals: the words of the idea in a tag's name, its Danbooru aliases and its wiki description (BM25), the similarity of the idea to that description (embeddings), and how common the tag is. `kind` (such as `expression` or `pose`) puts the tags filed under it first and leaves out those filed under another; most tags are filed under none, and these stay.

The embeddings and the shortened descriptions are precomputed into `data/tag_vocab/` (regenerate with `scripts/build_tag_vocab.py`); at runtime only the query is embedded. `scripts/eval_tag_vocab.py` measures the search on 98 ideas; run it before and after changing anything here.

**Credits / attribution**

- Tag descriptions: [**patvessel/danbooru-rag-G-v3**](https://huggingface.co/datasets/patvessel/danbooru-rag-G-v3) (licensed **CC-BY-SA-4.0**, as is the shortened copy in `data/tag_vocab/descriptions.json`), a cleaned form of the Danbooru tag wiki ([patvessel/danbooru-wiki-2606](https://huggingface.co/datasets/patvessel/danbooru-wiki-2606)). The texts of tags that dataset leaves out are read from the wiki itself, through its API, and belong to its contributors.
- Embedding model: [**sentence-transformers/all-MiniLM-L6-v2**](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2).
- Runtime embeddings via [**fastembed**](https://github.com/qdrant/fastembed) (ONNX, no PyTorch).

## Tag index (`check_tags`, `search_tags`)

`data/vocabulary/danbooru/` holds the Danbooru tag index (`tags.json`: general, character and series tags in use by the model's cutoff, and aliases), a taxonomy that files each tag under a kind (`taxonomy.json`), and the index description (`info.json`). They came from the easel plugin, which now leaves everything Danbooru to this server. `scripts/build_taxonomy.py` rebuilds `taxonomy.json` from the Danbooru wiki tag-group pages, one request per second (`--discover` prints the pages and subsections); read the diff before committing a rebuild. A tag the wiki renamed or dropped since the last build is kept while the index still has it.

### Tag groups (`browse_tags`)

`groups.json` holds the tag groups of the Danbooru wiki, in the areas its [index](https://danbooru.donmai.us/wiki_pages/tag_groups) files them under and with the levels of its pages: sections inside sections, and tags listed below another tag (`glaring` below `angry`), which can be kinds of it or details that go with it. A tag is in every group and section that lists it, unlike in the taxonomy, which gives each tag one kind. Asked about one tag, `browse_tags` also says what it means, from `data/tag_vocab/descriptions.json`, which covers the tags of the groups however rare they are.

```bash
uv run python scripts/build_groups.py --dry-run   # only the report
uv run python scripts/build_groups.py
```

A group the wiki adds later comes in with the next run, and the report names it. Run `uv run --extra build python scripts/build_tag_vocab.py --descriptions` afterwards, so that its tags have their meanings. Only tags of the index are kept, so run it again after refreshing the snapshot.

### Refreshing the tag snapshot

The index is there to match the tags the image model learned, so it is brought up to the model's training-data cutoff, not to today. `scripts/refresh_snapshot.py --until <cutoff>` reads the Danbooru API and:

- adds every general, series and character tag that existed by the cutoff and is still in use (`--min-posts`, default 1);
- adds the active tag aliases that lead to an indexed tag (an alias made later can only lead to a tag that existed by the cutoff, as `three-tone_hair` to `multicolored_hair`);
- indexes a tag renamed after the cutoff into a name born after it under its old name, the one the model learned, with the new name as its alias (`pokemon_sword_and_shield` leads to `pokemon_swsh`). When both names existed by the cutoff (`china_dress` and `qipao`), both are indexed;
- never removes a tag or an alias. Danbooru keeps renaming and retiring tags (in July 2026 `china_dress` became `qipao`), and a model trained before the change knows the old name.

It rewrites `tags.json`, `danbooru_tags.csv` and the `snapshot` entry of `info.json`, then runs what is built on them: `build_groups.py`, `build_tag_vocab.py` and `build_related.py`. Two files stay as they are: `taxonomy.json`, which is rebuilt on its own with `build_taxonomy.py`, and `characters.jsonl`, whose missing characters the report counts.

```bash
# Anima's anime training data has a September 2025 cutoff
uv run --extra build python scripts/refresh_snapshot.py --until 2025-09-30 --dry-run --report report.md
uv run --extra build python scripts/refresh_snapshot.py --until 2025-09-30 --report report.md
# the same cutoff again, to pick up what changed on the wiki
uv run --extra build python scripts/refresh_snapshot.py
```

Run it when the model it serves changes, with that model's cutoff, and from a home connection: Danbooru's Cloudflare often turns away cloud servers. Use the report as the pull request description, and tag a release after the merge.

### Tags used together (`get_related_tags`)

`related.sqlite` holds, for each tag, the tags it shares the most posts with (200 general ones, 40 series and 40 characters), counted over every Danbooru post up to the cutoff. Two tags need only 3 posts in common, so rare tags have related tags too. `scripts/build_related.py --until <cutoff>` rebuilds it in a few minutes, with about 10 GB of memory. The posts come from [one file of post metadata](https://huggingface.co/datasets/carterprince/danbooru-metadata) (CC0, 5 GB, downloaded once, pinned and checked), and from the Danbooru API for posts newer than it. A renamed tag answers with the posts of the tag that replaced it; a tag Danbooru retired or emptied keeps the related tags it had.

### Tagbook page data

`scripts/build_tagbook.py` builds the data of a page that shows the tags that involve people by group, with their meaning and what they go with. It uses the files of this repository and the posts file above (5 GB, downloaded once), so the same commit gives the same bytes, and the fingerprint it prints tells whether two runs agree. Only a cutoff later than the posts file makes it ask Danbooru for the newer posts. With `--refresh` it first runs `refresh_snapshot.py` (above) and reads again what only the page uses, kept in `tagbook/`: the kinds of each tag, the wiki pages that point to each group, the meanings that `descriptions.json` lacks and the groups closest to the rare tags that are in none.

```bash
uv run --extra build python scripts/build_tagbook.py build/tagbook                               # the same data again
uv run --extra build python scripts/build_tagbook.py build/tagbook --refresh --report report.md  # with what is new on Danbooru
```

It needs about 12 GB of memory. Read the report and the diff of `data/` and `tagbook/` before committing them.

`--refresh` keeps the snapshot's cutoff, so tags created on Danbooru after it do not come in. To add them, move the cutoff first with `refresh_snapshot.py --until <cutoff>`. A new tag shows its meaning and no picture, until one is drawn.

The page itself is [`page/`](page), plain HTML, CSS and JavaScript with no build step. It reads this data and the pictures from the dataset on Hugging Face that its `<meta name="dataset">` names, and is a static Space there: [Tagbook](https://huggingface.co/spaces/tcpassos/tagbook). `scripts/tagbook_publish.py page` sends the data and the page.

**In a chat**, `open_tagbook` opens the same page as an [MCP App](https://modelcontextprotocol.io/extensions/apps/overview): the package has `page/` inside, and `src/mcp_danbooru/tagbook_page.py` puts its files in one HTML document, with `page/chat.js`, which talks to the chat program. The page takes the chat's language and sends the choice to it. The data and the pictures come from the dataset, which the page's content policy names. Where the program does not let them load, the page gives the link to the public one.

**Which tags enter the page** is decided by [`tagbook/rules.toml`](tagbook/rules.toml), a list of rules in one format:

```toml
[[rule]]
name = "about people"
include = { in = "people" }
```

A tag goes down the list and the first rule it meets includes or excludes it; one that meets none is left out. The top of the file says what a rule can ask. As it is, a tag has to be used enough, not sexualize children and involve people: "holding laptop" enters, "laptop" does not. Which groups are about people is a list in the same file, with whole areas of the wiki (body, attire, sex) and single groups. A new group in another area stays out until it is added there; the report names the groups in no list.

Change the file and run the script with `--dry-run` to see, in seconds, which tags enter and leave and by which rule. Three kinds of tags never get this far: characters and series in no group (`Tree` in `scripts/build_tagbook.py`), and artist and meta tags, which the index does not hold (`CATEGORIES` in `scripts/refresh_snapshot.py`). None of this touches the search tools, which see every tag.

### Tagbook pictures

A tag is drawn from one sentence, which says what it looks like on anyone. The people, what they wear and the model are in [`tagbook/pictures.toml`](tagbook/pictures.toml); the sentences, one line a tag, in [`tagbook/sentences.txt`](tagbook/sentences.txt). A new person needs no new sentence.

```bash
uv run python scripts/tagbook_sentences.py missing                  # the tags with no sentence, the most used first
uv run --extra pictures python scripts/tagbook_sentences.py look "haramaki"  # what a tag looks like, in posts of Danbooru
uv run python scripts/tagbook_sentences.py add lines.txt            # checks new lines and puts them in
uv run --extra pictures python scripts/tagbook_pictures.py plan     # what is to be drawn, and why
uv run --extra pictures python scripts/tagbook_pictures.py draw     # draws it with ComfyUI
```

The model, with where each file comes from, is in `pictures.toml` too, and `scripts/comfyui_models.py <ComfyUI folder>` installs it. For many pictures, `scripts/tagbook_pod.py` rents graphics cards on Runpod, up to a price you give, and `draw --pod` uses them.

Only what is missing or changed is drawn: `tagbook/pictures.json`, which `draw` writes, keeps what each picture was made of. The pictures go to `pictures/`, which is not in git, and `scripts/tagbook_publish.py` sends the new ones to the [dataset on Hugging Face](https://huggingface.co/datasets/tcpassos/danbooru-tag-pictures). Tags that Danbooru files as sexual get no sentence and no picture.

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
| `check_tags(tags)` | Checks a list of tags against the Danbooru index: `ok` with category, kind and post count, `alias` with the canonical tag, `not_found` with suggestions, or `not_checked` for quality/rating/artist tags. |
| `search_tags(query, kind, limit)` | Finds tags whose names hold the query words, most common first, optionally narrowed to a category or a kind (appearance, garment, pose, expression, framing, lighting, background, ...). |
| `suggest_tags(concept, max_results, kind)` | Finds the tags for an idea in plain English (e.g. `"holding back tears"`), by meaning, optionally preferring one kind. Each comes with its post count and what it means. |
| `open_tagbook(idea, tags)` | Opens the [Tagbook](https://huggingface.co/spaces/tcpassos/tagbook) in the conversation, at the tags for an idea, for the person to see a picture of each and choose. The choice comes back as a message. Without MCP Apps, it gives the link. |
| `browse_tags(group, section, tag)` | Looks through Danbooru's tag groups: every group, the sections of one, the tags of a section with their levels, or what a tag means, where it is filed and the tags below it. |
| `get_related_tags(tags, ...)` | Returns Danbooru tags that co-occur with the input tag(s), most posts in common first. |

## Prompts

| Prompt | Description |
|---|---|
| `generate_image_prompt(character_name, extra_tags)` | Guided workflow to build a finished Anima prompt for a character. |
| `find_character_for_scene(scene_description, preferred_series, max_results)` | Guided workflow to find a character matching a scene description. |

## Installation

### Option A — run directly with `uvx` (recommended)

```bash
uvx --from git+https://github.com/tcpassos/mcp-danbooru@v0.4.0 mcp-danbooru
```

### Option B — install from source

```bash
git clone https://github.com/tcpassos/mcp-danbooru
cd mcp-danbooru
pip install -e .
mcp-danbooru
```

## MCP client configuration

Add the server to your MCP client config (e.g. Claude Desktop `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "danbooru": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/tcpassos/mcp-danbooru@v0.4.0",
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

> "Generate an Anima prompt for Hatsune Miku"

The model will call `generate_image_prompt("hatsune miku")`, follow the workflow steps, and return:

```
masterpiece, best quality, absurdres, hatsune miku, vocaloid, 1girl, long hair, twintails, aqua hair, aqua eyes, detached sleeves, thighhighs, skirt
```

> "Find me a character with purple hair and purple eyes from the Fate series"

The model will call `find_character_for_scene`, extract traits, call `find_characters_by_trait`, cross-reference with `list_series_characters("fate")`, and present the top matches.

## License

MIT
