# Extraction with parallel agents

Use this when the data is free text that needs judgement: interview reports, email threads, reviews, forum posts.
It suits anything over about 50 items. Selectors can't read "the second round was an LLD of a parking lot"; an
agent can, and ten agents in parallel finish in minutes.

## 1. Batch

```bash
python3 <skill>/scripts/batch_prep.py data/posts.jsonl --text content --keep title,date,url,companies \
    --min-chars 200 --require "asked|round|design" --sort date --out-dir work
```

- About 110,000 characters per batch, so one agent can read the whole file carefully.
- Long code blocks are cut and images are dropped.
- Check `work/prep_summary.json`: how many items were kept, skipped for being too short or off-topic, or
  duplicated.

## 2. One agent per batch

Start the agents in parallel (background mode). Each gets the same prompt, with only the batch number changed.
Fill this template completely; agents do best with fixed choices and examples:

```text
You are extracting <WHAT> from <SOURCE> (<window>, <scope>).

INPUT FILE: <absolute path>/work/batch_<NN>.jsonl
One JSON object per line: {"id", "date", "title", "text", <other kept fields>}. Read the WHOLE file with the view
tool, in chunks of about 10 lines (lines are long). Do not skip any line.

TASK: for EVERY line, list each <item> that <condition: e.g. "the author says was asked in an interview round">.
- <category A>: <definition with 2 examples>
- <category B>: <definition with 2 examples>
SKIP: <what must not be extracted: generic advice, things only studied, compensation talk, ...>.
A line with nothing relevant gets an empty list.

For each item output an object:
- "<field>": <meaning>; one of <allowed values>
- "topic": a short canonical name. Use EXACTLY one of these when it fits: <list>. Otherwise write a new short name
  in the same style.
- "q": the question in one sentence, as asked
- "details": constraints, scale, follow-ups mentioned (one or two sentences, or "")
- "company": the company that asked it, as named in the text ("" if unclear)

OUTPUT: write <absolute path>/work/result_<NN>.json, a JSON list with ONE entry per input line, in input order:
[{"id": <the line's id>, "items": [ ... ]}, ...]
Then re-open the file, check that it parses and has one entry per input line, and reply with:
lines read, items found, lines with no items.
```

- **Write a few canonical names upfront** (for example "Design a rate limiter", "Design a parking lot"). Grouping
  later depends on agents using the same names.
- **Ask for evidence when it matters.** For contacts, ask for `"line"`, the exact source line.
- **Batches are independent.** If one agent fails, re-run just that batch.

## 3. Merge and check

```bash
python3 <skill>/scripts/merge_results.py work --key topic --carry date,title,url --count-by company \
    --require topic,q --stopwords "design,a,an,the,system,service" --out data/merged
```

- The script exits with an error when a batch has no `result_NN.json` or a result is not valid JSON. Re-run those
  agents.
- `rows_not_answered` lists lines an agent skipped. If there are many, re-run that batch with a note to cover every
  line.
- `unknown_ids` means an agent invented or mistyped an id. Check its result file.

## 4. Second passes that paid off

- **A wider net for a thin category.** When one track was nearly empty (ML system design: almost nothing in 6
  months for the target companies), a second collection ran over 12 months for any company with ML/AI keywords.
  It added 134 posts and 58 questions. Its batches were named `m01`, `m02`... and treated as "any company".
- **A re-check of ambiguous items.** Posts covering several companies were re-read by one agent with a stricter
  prompt: name the company for each round, and empty the post if it is not a real interview report. Its results
  replaced the first ones, and 21 posts turned out not to be interview reports at all.
- **A spot check.** Open 5 random items next to their source text before reporting numbers.
