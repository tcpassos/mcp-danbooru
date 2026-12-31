---
name: update-tagbook
description: Update the Tagbook of this repository and the pictures of its page of characters. Use when asked to update the Danbooru tags, change which tags enter or stay out, write the missing picture sentences, generate pictures on this computer or on rented graphics cards, or send them to Hugging Face.
---

# Update the Tagbook

The Tagbook shows each Danbooru tag that involves people with a picture. Three things go stale, in this order: the tags, the sentence that describes each one, and the pictures drawn from the sentences. Do the steps asked for; changing which tags enter is [below](#changing-which-tags-enter). "Update the tags and generate the new pictures" is all of them, to the dataset on Hugging Face.

Everything is one command, `tagbook`, run from the root of the repository. Each part explains itself with `--help`. Begin with:

```bash
uv run tagbook status
```

It changes nothing. It says what is out of date and the next step. Run it again whenever you do not know where things stand.

To know how one tag or pair stands, and why it has no picture: `uv run tagbook show "<tag>"`, or `"<tag>, <tag>"`. `show --where in-page|no-picture|failed|to-draw|cannot-draw|left-out` lists all that stand in one way, narrowed with `--group`, `--rule`, `--like` and `--min-posts`. Use it instead of searching the files. `no-picture` is `-`, decided to have no picture. `failed` is `? `, a picture that stayed wrong, with the sentence kept.

## Before starting

- Work on a branch. When beginning at step 1, `git status` has to be clean.
- The steps can run on two machines. To change machine the work has to be committed and pushed to the branch: ask the owner for that.
  - Steps 1 and 4 need about 12 GB of free memory, and a 5 GB download the first time. Step 1 also needs a home connection: Danbooru often turns cloud servers away.
  - Step 3 needs a ComfyUI, here or rented. Step 4 needs the pictures that it left, or can be [done in halves](#4-publish).
- Ask the owner before downloading anything large, renting a machine, sending pictures or the page, or committing.

## 1. Tags

```bash
uv run tagbook tags
uv run tagbook build
```

`tags` takes about 40 minutes, and 25 for each month of posts not read yet. It brings the tags, groups, kinds and meanings up to today, and gives the sentences and pictures of renamed tags their new name. `build` takes two minutes and leaves the list of the Tagbook in `tagbook/tags.json`. To see what Danbooru has that the index does not, without changing anything, run `uv run tagbook tags --dry-run` before.

- Read `build/tags.md`, what changed on Danbooru. When tags in common use lost their kind, the wiki moved them to another section: tell the owner, because the search by kind no longer finds them.
- Read `build/tagbook.md`: it compares with the last commit, and says which rule let each tag in or left it out. Tell the owner what is new and gone, and any group that is in no list of the rules.
- If `tags` stops halfway, `status` says how to go on or go back. If it stops because the wiki has no such section any more, `uv run tagbook tags --only taxonomy --discover` shows what the sections are called now, and `PAGES` in `tools/src/tagbook_tools/taxonomy.py` is where to correct it.

## 2. Sentences

```bash
uv run tagbook sentences missing --min-posts 1000 --limit 100
```

It lists the tags that need a line, the most used first. When it lists none, go to step 3. Below 1000 posts there are thousands more: go lower only if the owner asks.

Read [references/writing-sentences.md](references/writing-sentences.md) before writing the first line. It says when to look a tag up in posts of Danbooru, with `look`. Then, 100 tags at a time:

1. Write the lines to a file such as `build/sentences.txt`.
2. `uv run tagbook sentences add build/sentences.txt`. If any line is wrong it says why and adds none: correct them and run it again.
3. Read two or three whole prompts: `uv run tagbook sentences prompt "<tag>"`. A `pov` prompt has `1girl, pov` and does not describe the man: only his penis, or a hand, comes from the viewer.

When the owner wants pictures for tags or pairs marked `-`, take the list with `uv run tagbook show --where no-picture --group <group>`, write their sentences in it and `add` it. `uv run tagbook sentences remove`, with names or the same filters (try `--dry-run`), only takes the `-` off: a tag then waits for a sentence, and a pair is drawn from the lines of its tags, which is how it may have come out wrong before.

Write each sentence yourself, from the meaning. Do not generate them with a template or paste the wiki's text: that was tried, and it drew about five times as many wrong pictures.

## 3. Pictures

```bash
uv run tagbook draw --dry-run
uv run tagbook draw
```

- `--dry-run` says how many pictures and why: only what has no picture or changed. It needs no ComfyUI. Tell the owner the number and the time before drawing.
- `draw` first checks the ComfyUI and that it has the model. The checkpoint, the LoRA and the rest are in `tagbook/pictures.toml`: do not draw with others, or the people come out different. For what is missing, `uv run tagbook model <ComfyUI folder> --dry-run` says the size; ask the owner, then run it without `--dry-run`.
- It refuses more than 300 at once. Go over it, or use `--look` (every picture again), only when the owner agreed to that number.
- If your commands have a time limit, use `--minutes 8` and run it again until nothing is left. It ends with an error code while some are left. Stop when a run draws none, or the same tags fail twice, and tell the owner.
- It can be stopped with Ctrl+C and run again: it goes on from where it was, and each run leaves its own sheets. It uses ComfyUI's queue like anyone else: do not clear the queue or restart ComfyUI.
- It also draws two tags together, on one person: the pairs that the page suggests, under `[pairs]` in `tagbook/pictures.toml`. A pair is called by both names, as in `"arms up, smile"`, and is drawn from the lines of its tags, so there is nothing to write for it. When one comes out wrong, give the pair [a line of its own](references/writing-sentences.md#two-tags-together). A wrong line spoils every pair of its tag: when a tag is new or its line changed, draw it with `--only` and check it before drawing its pairs.
- It cuts the background off by itself, and draws again on the other color when the cut damaged the picture (not on blue for `B` and `L`, whose floor shows). When no color works, as with glass or clothes of both colors, it draws the picture on white and does not cut it. At the end it names those.

The pictures stay in `pictures/`, out of git, and `tagbook/pictures.json` is the list of them. Tell the owner where they are. On another machine `--dry-run` says how many are not there: that is no reason to draw them again.

### Check what was drawn

`draw` sees when the cut takes a big piece of the picture away. It does not see a small one, nor a wrong drawing: only you do. Open every sheet the run left in `pictures/sheets/`, with the lines of its tags beside, and ask of each picture, one by one:

1. **Is it the tag?** Of a pair, both of them. Someone who does not know the tag would learn it from this picture, and not something else with the same name (a hair bow, not a bow and arrows).
2. **Is it who it should be?** The person of the line with their own face and hair, except for what gives way, or for `object` only the thing, with nobody. A print, a code or a sign easily brings in a character of its own.
3. **Is the body right?** Count the arms and the legs, and the people when the tag says how many. Look at the hands when the tag is about them.
4. **Is it well cut?** No clothes, legs or glass through which the purple of the sheet shows, no green or blue of the ground left, and the thing the tag names is not cut by the edge.
5. **Of a sexual tag:** the act or the part is visible, clothes do not hide it unless the tag is about clothes, a penis does not come from the woman unless the tag is futanari, and `another's` is on the other person. Of a `pov` line, only the drawn person is in the picture, with the penis or a hand from the viewer.

When a sheet is too small to tell, open the picture: `pictures/<person>/<first letter>/` has it cut, and `pictures/<person>/original/` as it was drawn. Things and groups are of the person `anyone`. A detail that takes nothing from the tag, such as a finger in the back, is not a mistake.

For each wrong one, `look` at the tag if its shape is the mistake, rewrite the line to say what went wrong ("both legs straight and close together", "a white sticker with only the code"), `add` it and `draw` again: the changed line is enough. When only the cut is wrong, change its background: the other color, or `white`, the only other one for `B` and `L`. Check the new one the same way. If it is still wrong, `tagbook sentences fail` the tag: the sentence stays, marked with `? `, the next `draw` takes its picture off the list, and no picture is better than a wrong one. `-` stays for a tag that a picture cannot show, or that was decided to have none. `tagbook sentences retry` takes the `? ` off when it is worth drawing again.

Tell the owner how many you checked, which ones you changed and which ones you gave up on. Only publish what was checked. If there are too many to check, ask the owner before drawing: they may choose to go without it, and then say so again before publishing.

### On rented cards

About 9 s a picture on an RTX 3070, 2.5 s on an RTX 4090. For some hundred pictures the computer of the owner is enough. For more, or when it has no card, rent on Runpod. It is the owner's money:

1. `uv run tagbook pods price --cards 1 --hours 1`. Several cards cost the same for the same work, and end sooner. Add 10 minutes for each to get ready.
2. Show the owner the number of pictures and the highest price, and wait for a yes. A yes is for that amount, once.
3. `uv run tagbook pods start --cards <cards> --hours <hours> --up-to-dollars <what the owner agreed to>`, with the cards and hours of the price. Then `uv run tagbook pods status`, once a minute, until they are ready. Where the network only lets some addresses through, as in a cloud session, the address of each pod, `<id>-8000.proxy.runpod.net`, has to be allowed first, and taken off the list at the end. If one failed, if it lists none, or if they are not ready after 15 minutes: stop them, and tell the owner what it showed.
4. `uv run tagbook draw --pod`, with `--minutes` and `--up-to` as above. The pictures come to this computer as they are drawn.
5. `uv run tagbook pods stop`, always, also when something went wrong. Tell the owner what it says is left and the balance.

**The characters** use the same steps, with these differences:

- Before the price, `uv run tagbook characters batch --top <N> --known-until <day> --dry-run --cards <cards>` says how many are lacking and how long they take. `--views front face`, or `--views front`, in both, draws only these: the others can be added later, from the originals in `build/characters`. On a computer without them, `uv run tagbook characters fetch` comes first. `--people`, in both, passes over robots, creatures and others not known to be a girl or a boy. `--known-until`, needed in both, is until when the model knows the characters, and passes over who came to Danbooru later. The owner chooses the day: without it, the command says what the model declares, and you look whether it has a newer version. With one, `--redraw-recent` draws only those again. `--community` in `price` and `start` rents cheaper machines of other people first.
- The fourth step is `uv run tagbook characters batch --top <N> --known-until <day> --pod`. Stopped, the same command goes on. Only the cutting is checked, and not what the pictures show: tell the owner.
- After `pods stop`, look at some of them (`characters serve`), show the owner what `uv run tagbook characters publish --dry-run` says, and wait for a yes. Then `uv run tagbook characters publish --yes` sends the pictures and the page. The part about publishing below is for the Tagbook.

The pods delete themselves when the hours are over and after 20 minutes with nobody using them, but that is for accidents. The key goes in the variable `RUNPOD_API_KEY`: the owner sets it, and it is never written in the chat or in a file.

## 4. Publish

The pictures and the data of the page are public on Hugging Face, in the dataset that `tagbook/pictures.toml` names, and the page is the Space it names. On the machine that has the pictures:

```bash
uv run tagbook build
uv run tagbook publish --dry-run
uv run tagbook publish --yes
```

- `build` first, because the pictures that were drawn change the page. Its report is part of what the owner sees.
- `--dry-run` says which pictures are new, drawn again or to be taken away, and how many files of the data and the page change, by comparing what is here with what is there. It needs no account. If it says that another branch sent pictures, stop: find that branch and merge it with this one. `--undo-others` loses its pictures, so only the owner decides that.
- Show the owner those counts and the sheets, and wait for a yes before running it with `--yes`. What is sent is public, and stays in the history of the dataset even when it is replaced. Without `--yes` it asks in the terminal, and where there is nobody to answer it sends nothing.
- It sends the pictures first and then the page. With `--yes` it refuses a page that is behind. Not while `draw` is running. Over 300 pictures it needs `--up-to`, with the number the owner agreed to.
- With two machines, `publish pictures` on the one of step 3 and then `build` and `publish page` on the one of step 1, with the `tagbook/pictures.json` of step 3.
- It leaves the mark of what was sent in `tagbook/published.txt`, which has to be committed with `tagbook/pictures.json` and reach the main branch soon.
- The account comes from `hf auth login`, or the variable `HF_TOKEN`: the owner sets it, and it is never written in the chat or in a file. Where the network only lets huggingface.co through, set `HF_HUB_DISABLE_XET=1`.
- The versions of mcp-danbooru already installed have their own copy of the page and read this same data: a file or field may be added, but a change the older page cannot read goes to a new folder of the dataset, and the old one stays. The same holds for `pictures.json`.

Open the Space when it ends, and look for a tag that came in and a picture that was drawn.

## 5. Finish

```bash
uv run tagbook status
uv run pytest -q
```

Show the owner the counts, the sheets and `git diff --stat`, and ask before committing. `data/` and `tagbook/` go in the commit, and nothing from `build/` or `pictures/`.

## Changing which tags enter

The rules are in `tagbook/rules.toml`, whose top explains them: a tag goes down the list, and the first rule it meets lets it in or leaves it out. They decide what the Tagbook shows. The search tools of the MCP see every tag, whatever the rules say.

1. Change the rule, or the list of words or groups it uses. Prefer one that says what the tags have in common to a list of tags. Do not loosen the ones about children.
2. `uv run tagbook build --dry-run`. It takes seconds, changes nothing but its report, `build/tagbook.md`, and lists every tag that enters or leaves with the rule that decided it. When it asks for the wiki, the rules now reach tags that nobody read about: `uv run tagbook tags --only wiki --new-meanings`, from a home connection, reads what those mean and leaves the others as they are. Then run it again.
3. Look through the lists for what should not be there, and show the owner the counts with some examples.
4. When the owner agrees, `uv run tagbook build` makes it so. Go on to step 2 for the tags that came in. A tag that left keeps its sentence, for when it comes back; its picture leaves the list at the next `draw`.
