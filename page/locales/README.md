# Languages of the page

Every text of the page is in the tables of this folder. The page takes the first language of the browser that has a table: the exact tag first (`pt-BR`), then the same language (`pt` takes `pt-BR`), then `en`. The tags, the groups and their meanings are Danbooru's, and stay in English. So do the names the page adds beside them: No group, Others, Near this group.

To add a language:

1. Copy `en.json` to `<tag>.json`, with a BCP 47 tag such as `es` or `pt-PT`, and translate the values. Leave the keys and each `{placeholder}` as they are.
2. Add the tag to `<meta name="languages">` in `page/index.html`.
3. Run `uv run pytest -q tests/test_page_texts.py`.

A key you leave out shows the English text. A key that ends in `.one` or `.other` is chosen with `Intl.PluralRules`: add the forms your language uses (`.few`, `.many`).
