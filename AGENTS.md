# mcp-danbooru

An MCP server for Danbooru tags and characters, and the Tagbook built from the same data. [README.md](README.md) explains the server, the data and how each file is made.

- The command `tagbook` keeps the data and the Tagbook up to date: `uv run tagbook status` says what is behind and the next step. Its code is in `tools/`, with one module a subject.
- To update the tags, write the sentences of the Tagbook or draw its pictures, follow the skill in [.agents/skills/update-tagbook/SKILL.md](.agents/skills/update-tagbook/SKILL.md).
- Run the tests with `uv run pytest -q`.
- `data/` and most of `tagbook/` are written by scripts: change the script, not the file. By hand: `tagbook/rules.toml` and `tagbook/pictures.toml`. `tagbook/sentences.txt` is changed with `tagbook sentences add`.
- `page/` is the page of the Tagbook, written by hand. Its texts are in `page/locales/`, one table a language; the tags are always in English. `page/chat.js` is only for the page inside a chat (`open_tagbook`).
- `characters/` is the page of the characters, written by hand like `page/`; its `data/` is made by `tagbook characters` and is not in git.
- Code, commits and documentation are in English. Ask before committing.
