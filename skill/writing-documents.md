# Writing documents

For README files, pages under `docs/` and other text people read. The project's own conventions win
where they say something else.

What a table, a list or a diagram can show is not written out as prose. Prose leads in with a
sentence and gives what they cannot: a reason, an exception. What matters comes first.

## Which form

| What you write | Form |
|---|---|
| things with several properties: keys, commands, error codes, options compared | table |
| steps in order | numbered list |
| conditions, limits, notes | list |
| a flow with branches; how parts or files connect | Mermaid flowchart, top to bottom |
| who does what in which order | sequence diagram |
| the states something can be in | state diagram |
| one reason or argument | short paragraph |

- Tables and lists are the usual choice. A diagram is for what the reader would otherwise have to
  picture: branches, several parties, connections. At most one in a section: few and accurate.
- A diagram answers one question, in at most 25 lines, under a line that says what it shows. Arrows
  point one way, with a label where the meaning is not plain, and nothing is told by colour alone.
- What a reader searches for or copies (commands, keys, error codes) is not only in a diagram.
- A change that makes a diagram wrong corrects or removes it.
- Where Mermaid is not shown, a table or a numbered list takes the diagram's place.
- A new feature gets a row, an item or a section of its own, not one more sentence in an existing
  paragraph.
- A page with a list of links to its own sections, such as a README, has the line
  `[Back to top](#<title>)` at its end and after every section over 200 words or longer than a
  screen. A page without such a list has none: it is short enough to scroll.

## How long

| What | Words at most |
|---|---|
| paragraph | 80 |
| list item | 60 |
| table cell | 40 |
| page | 1,500; split it by topic, and leave the old page as the index |

- Code, diagrams, the addresses of links and a `Back to top` line are not counted.
- A Chinese, Japanese or Korean character counts as 0.6 of a word, so a paragraph has room for about
  130 of them.
- The limit for a page does not hold for a README or for files agents read, such as `AGENTS.md`.
- Preflight names text a change puts over these limits. It leaves alone what was there before and did
  not grow, and it never stops a run; `[docs] check = false` in `revali.toml` switches it off.
