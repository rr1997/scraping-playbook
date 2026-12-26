---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

scrape every book in the Travel and Mystery categories on books.toscrape.com - title, price as a number in GBP, star rating 1-5, in stock yes/no, and the product url - into books.csv with a category column, then write summary.md with the number of books and the average price for each category
