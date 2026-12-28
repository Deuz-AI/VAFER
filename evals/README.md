# Does the right skill open?

`skill-selection/` holds 39 prompts, three for each of the eleven skills and six that need none, in Turkish and English. A case passes when the session opens the expected skill and no other. vafer:research and vafer:deep-research accept each other. Some cases bring a `project.sh`, which creates the files that the prompt talks about.

Run the suite from the root of the repository with Claude Code, tried with 2.1.358:

```sh
claude plugin eval . --tag selection --runs 1 -j 4 --ablation none --scaffold --no-publish --max-cost-usd 8
```

It is optional and paid: all 39 cases cost 6.84 dollars on Claude Opus 5.6, about 18 cents each. At 8 dollars no new case starts. `--scaffold` runs the project scripts on your machine. Results go to `evals/results/`; keep them out of commits.

`python -m unittest discover -s tests` checks the case files offline, without a session.
