---
name: update-tagbook
description: Update the Tagbook of this repository. Use when asked to update the Danbooru tags, change which tags enter or stay out, write the missing picture sentences, generate pictures on this computer or on rented graphics cards, or send them to Hugging Face.
---

# Update the Tagbook

The Tagbook shows each Danbooru tag that involves people with a picture. Three things go stale, in this order: the tags, the sentence that describes each one, and the pictures drawn from the sentences. Do the steps asked for; changing which tags enter is [below](#changing-which-tags-enter). "Update the tags and generate the new pictures" is all of them, to the dataset on Hugging Face.

Run everything from the root of the repository, with `uv run`. Each script explains itself with `--help`.

## Before starting

- Work on a branch. When beginning at step 1, `git status` has to be clean.
- The steps can run on two machines. To change machine the work has to be committed and pushed to the branch: ask the owner for that.
  - Steps 1 and 5 need about 12 GB of free memory, and a 5 GB download the first time. Step 1 also needs a home connection: Danbooru often turns cloud servers away.
  - Step 3 needs a ComfyUI, here or rented. Step 4 needs the pictures that it left.
- Ask the owner before downloading anything large, renting a machine, sending pictures or the page, or committing.

## 1. Tags

```bash
uv run --extra build python scripts/build_tagbook.py build/tagbook --refresh --report build/report.md
```

This takes about half an hour. It reads the tags, groups and meanings again, and leaves the list of the Tagbook in `tagbook/tags.json`. It keeps the cutoff date of the index, which is the one of the image model's training data. Move it only when the owner asks, or changes the model: run `scripts/refresh_snapshot.py --until <date>` first.

To see what Danbooru has that the index does not, without changing anything, run `uv run --extra build python scripts/refresh_snapshot.py --dry-run --report build/index.md` before.

Read `build/report.md`: it compares with the last commit, and says which rule let each tag in or left it out. Tell the owner what is new and gone, and any group that is in no list of the rules. If it stops halfway, its error says how to go back.

## 2. Sentences

```bash
uv run python scripts/tagbook_sentences.py missing --min-posts 1000 --limit 100
```

It lists the tags that need a line, the most used first. When it lists none, go to step 3. Below 1000 posts there are thousands more: go lower only if the owner asks.

Read [references/writing-sentences.md](references/writing-sentences.md) before writing the first line. It says when to look a tag up in posts of Danbooru, with `look`. Then, 100 tags at a time:

1. Write the lines to a file such as `build/sentences.txt`.
2. `uv run python scripts/tagbook_sentences.py add build/sentences.txt`. If any line is wrong it says why and adds none: correct them and run it again.
3. Read two or three whole prompts: `uv run python scripts/tagbook_sentences.py prompt "<tag>"`.

Write each sentence yourself, from the meaning. Do not generate them with a template or paste the wiki's text: that was tried, and it drew about five times as many wrong pictures.

## 3. Pictures

```bash
uv run --extra pictures python scripts/tagbook_pictures.py plan
uv run --extra pictures python scripts/tagbook_pictures.py preflight
uv run --extra pictures python scripts/tagbook_pictures.py draw
```

- `plan` says how many pictures and why: only what has no picture or changed. It needs no ComfyUI. Tell the owner the number and the time before drawing.
- `preflight` checks the ComfyUI and that it has the model. The checkpoint, the LoRA and the rest are in `tagbook/pictures.toml`: do not draw with others, or the people come out different. For what is missing, `uv run python scripts/comfyui_models.py <ComfyUI folder> --dry-run` says the size; ask the owner, then run it without `--dry-run`.
- `draw` refuses more than 300 at once. Go over it, or use `--look` (every picture again), only when the owner agreed to that number.
- If your commands have a time limit, use `--minutes 8` and run it again until nothing is left. It ends with an error code while some are left. Stop when a run draws none, or the same tags fail twice, and tell the owner.
- It can be stopped with Ctrl+C and run again: it goes on from where it was, and each run leaves its own sheets. It uses ComfyUI's queue like anyone else: do not clear the queue or restart ComfyUI.
- It cuts the background off by itself, and draws again on the other color when the cut damaged the picture. At the end it names the ones that stayed whole, with the colored background: give those another background color or other clothes in the line.
- Look at the sheets it leaves in `pictures/sheets/`. For a wrong picture, `look` at the tag if its shape is the mistake, rewrite the line, `add` it and `draw` again: the changed line is enough for it to be redrawn. A tag that turns out not to be drawable gets `-`, and the next `draw` takes its picture off the list.

The pictures stay in `pictures/`, out of git, and `tagbook/pictures.json` is the list of them. Tell the owner where they are. On another machine `plan` says how many are not there: that is no reason to draw them again.

### On rented cards

About 9 s a picture on an RTX 3070, 2.5 s on an RTX 4090. For some hundred pictures the computer of the owner is enough. For more, or when it has no card, rent on Runpod. It is the owner's money:

1. `uv run python scripts/tagbook_pod.py price --cards 1 --hours 1`. Several cards cost the same for the same work, and end sooner. Add 10 minutes for each to get ready.
2. Show the owner the number of pictures and the highest price, and wait for a yes. A yes is for that amount, once.
3. `uv run python scripts/tagbook_pod.py start --cards <cards> --hours <hours> --up-to-dollars <what the owner agreed to>`, with the cards and hours of the price. Then `status`, once a minute, until they are ready. If one failed, if `status` lists none, or if they are not ready after 15 minutes: `stop`, and tell the owner what it showed.
4. `uv run --extra pictures python scripts/tagbook_pictures.py draw --pod`, with `--minutes` and `--up-to` as above. The pictures come to this computer as they are drawn.
5. `uv run python scripts/tagbook_pod.py stop`, always, also when something went wrong. Tell the owner what it says is left and the balance.

The pods delete themselves when the hours are over and after 20 minutes with nobody using them, but that is for accidents. The key goes in the variable `RUNPOD_API_KEY`: the owner sets it, and it is never written in the chat or in a file.

## 4. Dataset

The pictures are public on Hugging Face, in the dataset that `tagbook/pictures.toml` names. On the machine of step 3, which has them:

```bash
uv run --extra pictures python scripts/tagbook_publish.py plan
uv run --extra pictures python scripts/tagbook_publish.py send
```

- `plan` says which pictures are new, drawn again or to be taken away, by comparing the list here with the one there. It needs no account. If it says that another branch sent pictures, stop: find that branch and merge it with this one. `--undo-others` loses its pictures, so only the owner decides that.
- Show the owner those counts and the sheets, and wait for a yes before `send`. What is sent is public, and stays in the history of the dataset even when it is replaced.
- `send` makes one commit with the pictures and the list, or changes nothing. Not while `draw` is running. It leaves the mark of what was sent in `tagbook/published.txt`, which has to be committed with `tagbook/pictures.json` and reach the main branch soon. Over 300 pictures it needs `--up-to`, with the number the owner agreed to.
- The account comes from `hf auth login`, or the variable `HF_TOKEN`: the owner sets it, and it is never written in the chat or in a file. Where the network only lets huggingface.co through, set `HF_HUB_DISABLE_XET=1`.

## 5. Finish

On the machine of step 1, with the `tagbook/pictures.json` of step 3:

```bash
uv run --extra build python scripts/build_tagbook.py build/tagbook
uv run --extra build --extra dev --extra pictures python -m pytest -q
```

Then the page, after step 4 is done, so that the pictures it asks for are there:

```bash
uv run --extra pictures python scripts/tagbook_publish.py page
```

It refuses when the dataset does not have the pictures of this branch. Run it right after the build above, never with a `build/tagbook` left from before. It sends `build/tagbook` to the dataset and `page/` to the Space that `tagbook/pictures.toml` names. Both are public: ask the owner first, or in the same question as step 4. The account is the one of step 4, and it has to be able to write to the Space too. The versions of mcp-danbooru already installed have their own copy of the page and read this same data: a file or field may be added, but a change the older page cannot read goes to a new folder of the dataset, and the old one stays. The same holds for `pictures.json`. Open the Space when it ends, and look for a tag that came in and a picture that was drawn.

Show the owner the counts, the sheets and `git diff --stat`, and ask before committing. `data/` and `tagbook/` go in the commit, and nothing from `build/` or `pictures/`.

## Changing which tags enter

The rules are in `tagbook/rules.toml`, whose top explains them: a tag goes down the list, and the first rule it meets lets it in or leaves it out. They decide what the Tagbook shows. The search tools of the MCP see every tag, whatever the rules say.

1. Change the rule, or the list of words or groups it uses. Prefer one that says what the tags have in common to a list of tags. Do not loosen the ones about children.
2. `uv run --extra build python scripts/build_tagbook.py --dry-run`. It takes seconds, writes nothing, and lists every tag that enters or leaves with the rule that decided it.
3. Look through the lists for what should not be there, and show the owner the counts with some examples.
4. When the owner agrees, `uv run --extra build python scripts/build_tagbook.py build/tagbook` makes it so. Go on to step 2 for the tags that came in. A tag that left keeps its sentence, for when it comes back; its picture leaves the list at the next `draw`.
