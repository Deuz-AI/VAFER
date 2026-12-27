# Where VAFER works

Work in the user's current checkout, with one writer at a time and no extra folders. The rest of this page explains that sentence.

## Before the first write

- Look at `git rev-parse --show-toplevel`, `git status --porcelain -uall` and `git worktree list --porcelain`. Note the project root, the branch, the commit and changes that are already there. Those belong to the user and stay as they are.
- A linked worktree the user already works in is the current checkout.
- Without Git, stay inside the given folder. Build needs Git.
- Respect the limits of the host, such as folders it does not let you write to.

## No extra folders

- A new branch needs no second checkout. Neither do parallel readers. Create no sibling folder, clone or worktree for them.
- When the user asks for isolation, the plan names the exact path, the reason, the owner and the starting commit. Use the host's own worktree tool when it has one. Check that the new checkout contains the starting commit, otherwise stop before writing.
- Read another repository through a commit and a relative path, for example `git -C <repo> show <commit>:<file>`. Put no temporary absolute path into a plan.

## Records

- One folder per run, `.vafer/<purpose>/<date>-<name>`, inside the project. Continue a matching run instead of opening a second one.
- Refuse a path that leaves the project through `..` or a link, and a folder that already holds somebody else's files.
- A question that only needs reading gets no run.

## Leave alone

Copy no `.env` files, credentials, dependency folders or user settings. Name every file you are going to write in the plan or in your message. When work ends, vafer:finish lists what is left and deletes nothing on its own.
